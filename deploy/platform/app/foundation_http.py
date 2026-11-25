"""平台基座的 HTTP 入口。身份由调用方传入，这里不自己认人。"""

from datetime import datetime, timezone
import json
import os
import secrets
import urllib.parse

import httpx

from fastapi import Request
from fastapi.responses import JSONResponse, Response

from app import identity
from app.foundation import (
    CONFIG_KEYS,
    INSTANCE_ACTIONS,
    INTERNAL_ROLES,
    SERVICE_ACTIONS,
    AuditLog,
    ConfigStore,
    IscSyncStore,
    MarketInstallStore,
    RoleStore,
    ServiceStore,
    access,
    directory_snapshot,
)
from app.isc_soap import build_soap_response, parse_soap_request


def register_foundation(
    app,
    prefix,
    engine,
    identify,
    roles_of,
    service_token,
    ai_calls=None,
):
    audit = AuditLog(engine)
    idp_sync = IscSyncStore(engine)
    roles = RoleStore(engine)
    config = ConfigStore(engine)
    services = ServiceStore(engine)
    market = MarketInstallStore(engine)
    market.ensure()

    def _json_error(status, message):
        return JSONResponse({"error": message}, status_code=status)

    def _service(request) -> bool:
        auth = request.headers.get("authorization", "")
        if not auth.lower().startswith("token "):
            return False
        token = auth.split(None, 1)[1].strip()
        if not token or not service_token:
            return False
        return secrets.compare_digest(token, service_token)

    def _any_service(request) -> bool:
        """平台自身令牌或已注册场景服务令牌（platform_services）均放行。"""
        if _service(request):
            return True
        auth = request.headers.get("authorization", "")
        if not auth.lower().startswith("token "):
            return False
        token = auth.split(None, 1)[1].strip()
        if not token:
            return False
        for svc in services.list(with_token=True):
            st = svc.get("token") or ""
            if st and secrets.compare_digest(token, st):
                return True
        return False

    async def foundation_me(request: Request):
        name, source = identify(request)
        if not name or source != "browser":
            return _json_error(401, "login required")
        roles = set(roles_of(name))
        return {
            "username": name,
            "is_admin": "platform-admin" in roles,
            "idp": identity.provider_name(),
        }

    async def post_audit(request: Request):
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        if not isinstance(body, dict):
            return _json_error(400, "bad json")
        action = body.get("action") or ""
        target = body.get("target") or ""
        detail = body.get("detail") or {}
        if _service(request):
            if access("record_service", "service", set()) is not None:
                return _json_error(403, "forbidden")
            if action not in SERVICE_ACTIONS:
                return _json_error(400, "action not allowed")
            actor = str(body.get("actor") or "").strip()
            if not actor:
                return _json_error(400, "actor required")
        else:
            name, source = identify(request)
            if not name:
                return _json_error(401, "login required")
            if access("record_instance", source, set()) is not None:
                return _json_error(403, "forbidden")
            if action not in INSTANCE_ACTIONS:
                return _json_error(400, "action not allowed")
            actor = name
        try:
            audit.record(
                actor,
                action,
                target,
                detail,
                at=str(body.get("at") or ""),
                session_id=str(body.get("session_id") or ""),
                turn=body.get("turn"),
                step=body.get("step"),
                call_id=str(body.get("call_id") or ""),
                tool_name=str(body.get("tool_name") or ""),
                duration_ms=body.get("duration_ms"),
                is_error=bool(body.get("is_error")),
            )
        except ValueError as exc:
            return _json_error(400, str(exc))
        identity.mirror_audit(actor, action, target, detail)
        return {"ok": True}

    # 审计分类：管理动作 vs 用户动作 vs 同步日志分开看。
    _USER_ACTIONS = {
        "login", "logout", "user_input", "assistant_step",
        "command", "file_write", "file_read",
        "workspace_upload", "workspace_download", "workspace_mkdir",
        "fetch_url", "browser_url", "mcp_call", "ptc_call", "tool_call",
        "turn_end", "approval", "subagent", "instance_start", "ai_call",
        "toolbox_install", "toolbox_uninstall",
    }
    _SYNC_ACTIONS = {
        "isc_syncUser", "isc_syncBizOrganization", "isc_syncBizRole",
        "isc_syncBizRoleGroup", "isc_syncBizOrgRole",
        "isc_syncBizRoleOfUser", "isc_syncBizOrgRoleOfUser",
    }

    def _ts_key(at_str: str) -> float:
        s = str(at_str or "").strip()
        if not s:
            return 0.0
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00").replace(" ", "T"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
        except ValueError:
            return 0.0

    async def get_audit(request: Request):
        name, source = identify(request)
        if not name:
            return _json_error(401, "login required")
        if "platform-admin" not in roles_of(name):
            return _json_error(403, "forbidden")
        actor = (request.query_params.get("actor") or "").strip()
        session_id = (request.query_params.get("session_id") or "").strip()
        q = (request.query_params.get("q") or "").strip()
        order = (request.query_params.get("order") or "").strip()
        if not order:
            order = "asc" if session_id else "desc"
        try:
            limit = int(request.query_params.get("limit", "500" if session_id else "200"))
        except ValueError:
            limit = 200
        category = request.query_params.get("category", "")
        inc_actions = None
        exc_actions = None
        if category == "user":
            inc_actions = _USER_ACTIONS
        elif category == "admin":
            exc_actions = _USER_ACTIONS | _SYNC_ACTIONS
        elif category == "sync":
            inc_actions = _SYNC_ACTIONS
        elif category == "default":
            # 默认隐藏定时 ISC 名录同步噪音，聚焦人与智能体行为
            exc_actions = _SYNC_ACTIONS
        events = audit.list(
            limit,
            actor=actor,
            session_id=session_id,
            q=q,
            order=order,
            actions=inc_actions,
            exclude_actions=exc_actions,
        )
        # 每用户「调用记录」（P6）：模型调用记录在网关 spend 日志里，按需合并进时间线。
        if ai_calls is not None and category not in ("admin", "sync") and not session_id:
            for ev in ai_calls(actor, limit):
                if actor and ev.get("actor") != actor:
                    continue
                if q and q.lower() not in json.dumps(ev, ensure_ascii=False).lower():
                    continue
                events.append(ev)
            events.sort(
                key=lambda e: _ts_key(e.get("at", "")),
                reverse=(order.lower() != "asc"),
            )
            events = events[:limit]
        return {"events": events, "actors": audit.list_actors()}

    async def get_audit_sessions(request: Request):
        name, source = identify(request)
        if not name:
            return _json_error(401, "login required")
        if "platform-admin" not in roles_of(name):
            return _json_error(403, "forbidden")
        actor = (request.query_params.get("actor") or "").strip()
        q = (request.query_params.get("q") or "").strip()
        try:
            limit = int(request.query_params.get("limit", "60"))
        except ValueError:
            limit = 60
        return {"sessions": audit.list_sessions(actor=actor, limit=limit, q=q)}

    async def post_idp_soap(request: Request):
        """国网 ISC WebServices 原生 SOAP 同步端点（isc_services_v1.0.wsdl）。"""
        soap_token = os.environ.get("DSH_ISC_SOAP_TOKEN", "").strip()
        auth_ok = _service(request)
        if not auth_ok and soap_token:
            q_tok = request.query_params.get("token", "").strip()
            h_tok = request.headers.get("x-isc-token", "").strip()
            auth_ok = bool(
                (q_tok and secrets.compare_digest(q_tok, soap_token))
                or (h_tok and secrets.compare_digest(h_tok, soap_token))
            )
        if not auth_ok:
            name, _src = identify(request)
            if name and "platform-admin" in roles_of(name):
                auth_ok = True
        if not auth_ok:
            return Response(
                content=build_soap_response("", False, "unauthorized"),
                media_type="text/xml; charset=utf-8",
                status_code=401,
            )
        raw_xml = await request.body()
        try:
            op, records = parse_soap_request(raw_xml)
        except ValueError as exc:
            return Response(
                content=build_soap_response("", False, str(exc)),
                media_type="text/xml; charset=utf-8",
                status_code=400,
            )
        if op in idp_sync.OPS:
            try:
                counts = idp_sync.apply(op, records)
            except ValueError as exc:
                return Response(
                    content=build_soap_response(op, False, str(exc)),
                    media_type="text/xml; charset=utf-8",
                    status_code=400,
                )
            _kick_deleted(counts.pop("deleted", []))
            hub_unreachable = _ensure_hub_users(counts.pop("ensured", []))
            if hub_unreachable:
                return Response(
                    content=build_soap_response(
                        op, False, "hub not ready; retry sync"
                    ),
                    media_type="text/xml; charset=utf-8",
                    status_code=503,
                )
            audit.record(
                "isc", f"isc_{op}", "soap", {k: v for k, v in counts.items()}
            )
        return Response(
            content=build_soap_response(op, True, ""),
            media_type="text/xml; charset=utf-8",
            status_code=200,
        )

    async def get_idp_directory(request: Request):
        """底座标准多公司组织与人员名录接口：供已注册场景服务（如督办）消费。"""
        if not _any_service(request):
            name, _src = identify(request)
            if not name:
                return _json_error(401, "login required")
        snap = directory_snapshot(engine)
        sync_last = ""
        try:
            rows = audit.list(1, actor="isc")
            if rows:
                sync_last = rows[0].get("at", "")
        except Exception:
            pass
        return {
            **snap,
            "idp": os.environ.get("DSH_IDP", ""),
            "idp_sync": {"last": sync_last, "count": len(snap["users"])},
        }

    async def post_idp_sync(request: Request):
        """ISC 同步推送的落点。服务令牌或平台管理员可写。

        载荷照搬 ISC webservices 的报文形态，不自造格式：
        {"op": "syncUser", "records": [{LOGIN_NAME, ...}]}
        ——op 是手册里的操作名，records 是该操作的实体数组，
        字段名、IS_DELETED、UPDATE_DATE 语义全照手册。"""
        if not _service(request):
            name, source = identify(request)
            if not name:
                return _json_error(401, "login required")
            if "platform-admin" not in roles_of(name):
                return _json_error(403, "forbidden")
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        if not isinstance(body, dict):
            return _json_error(400, "bad json")
        try:
            counts = idp_sync.apply(
                str(body.get("op") or ""), body.get("records")
            )
        except ValueError as exc:
            return _json_error(400, str(exc))
        _kick_deleted(counts.pop("deleted", []))
        hub_unreachable = _ensure_hub_users(counts.pop("ensured", []))
        if hub_unreachable:
            # hub 未就绪：DB 行已幂等落库，重推整包无副作用；静默回
            # 200 会让这批人的 hub 建档永久丢失（ISC 推送方有重试循环）
            return _json_error(503, "hub not ready; retry the full sync")
        audit.record("isc", f"isc_{body.get('op')}",
                     "", {k: v for k, v in counts.items()})
        return {"ok": True, **counts}

    async def get_idp_user_groups(username: str, request: Request):
        """hub 登录及已注册场景服务查询用户的内部角色组名（组名即角色名，
        如 platform-admin）。直读 RoleStore（platform_user_roles）唯一事实源。"""
        if not _any_service(request):
            return _json_error(403, "service token required")
        return {"groups": list(roles.roles_of(username) or [])}

    def _kick_deleted(names):
        """ISC 删掉的人当场失效：删 hub 用户实体——实例停、令牌
        废、会话失锚（cookie 认出的用户已不存在）。用户数据卷
        不动，ISC 恢复同名账号后照常登回来。"""
        hub = os.environ.get("JUPYTERHUB_API_URL", "").rstrip("/")
        if not hub or not names:
            return
        headers = {"Authorization": f"token {service_token}"}
        for name in names:
            u = urllib.parse.quote(name, safe="")
            try:
                httpx.delete(
                    f"{hub}/users/{u}", headers=headers, timeout=10
                )
            except httpx.HTTPError:
                pass

    def _ensure_hub_users(names) -> int:
        """ISC 名录里的活跃用户当场在 hub 建档（admin:users）。
        ISC 是唯一账号权威：名录推来的人必须能登录，不能要求
        管理员再去 hub 侧手工建号。已存在（409）视为就位。
        hub 暂时不可达（起栈竞态）不吞错：返回失败数，由调用方回
        503 让 ISC 重推整包——静默放行会让建档永久丢失（实测栽过）。"""
        hub = os.environ.get("JUPYTERHUB_API_URL", "").rstrip("/")
        if not hub or not names:
            return 0
        headers = {"Authorization": f"token {service_token}"}
        unreachable = 0
        for name in names:
            u = urllib.parse.quote(name, safe="")
            try:
                httpx.post(f"{hub}/users/{u}", headers=headers,
                           timeout=10)
            except httpx.HTTPError:
                unreachable += 1
        return unreachable

    def _guard_admin(request: Request):
        name, source = identify(request)
        if not name:
            return None, _json_error(401, "login required")
        if "platform-admin" not in roles_of(name):
            return None, _json_error(403, "forbidden")
        return name, None

    async def list_roles(request: Request):
        name, err = _guard_admin(request)
        if err:
            return err
        return {"roles": roles.list(), "kinds": list(INTERNAL_ROLES)}

    async def grant_role(request: Request):
        name, err = _guard_admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        try:
            roles.grant(
                str((body or {}).get("username") or ""),
                str((body or {}).get("role") or ""),
            )
        except ValueError as exc:
            return _json_error(400, str(exc))
        audit.record(name, "permission_change",
                     str((body or {}).get("username") or ""),
                     {"grant": str((body or {}).get("role") or "")})
        return {"ok": True}

    async def get_public_config(request: Request):
        """免登公开配置：hub 登录/等待页渲染用。配置中心机制退役
        （O1），产品名/登录页文案随部署 .env 定死，这里直接读 env。"""
        return {"config": {
            "product_name": os.environ.get("DSH_PRODUCT_NAME", "DSH"),
            "login_notice": os.environ.get("DSH_LOGIN_NOTICE", ""),
        }}

    async def list_services(request: Request):
        """服务接入名单：实例拿它放行 internal（不含令牌）。"""
        if _service(request):
            return {"services": services.list()}
        name, source = identify(request)
        if not name or source != "instance":
            return _json_error(403, "forbidden")
        return {"services": services.list()}

    async def get_service_registry(request: Request):
        """hub 启动时拉取的服务接线表（含 api_token）。服务令牌专用。"""
        if not _service(request):
            return _json_error(403, "service token required")
        return {"services": services.list(with_token=True)}

    async def admin_list_services(request: Request):
        name, err = _guard_admin(request)
        if err:
            return err
        return {"services": services.list()}

    async def admin_register_service(request: Request):
        name, err = _guard_admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        try:
            svc = services.register(
                name,
                str((body or {}).get("name") or ""),
                str((body or {}).get("url") or ""),
                healthz=str((body or {}).get("healthz") or "/healthz"),
            )
        except ValueError as exc:
            return _json_error(400, str(exc))
        audit.record(name, "service_register", svc["name"],
                     {"url": svc["url"]})
        # 令牌只在这里给一次：管理员拿去配服务容器 env；
        # hub 自己从注册表读，不需要管理员再手抄。
        return {"ok": True, "service": svc}

    async def admin_revoke_service(svc_name: str, request: Request):
        name, err = _guard_admin(request)
        if err:
            return err
        if not services.revoke(svc_name):
            return _json_error(404, "not found")
        audit.record(name, "service_revoke", svc_name, {})
        return {"ok": True}

    async def revoke_role(request: Request):
        name, err = _guard_admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        if not roles.revoke(
            str((body or {}).get("username") or ""),
            str((body or {}).get("role") or ""),
        ):
            return _json_error(404, "not found")
        audit.record(name, "permission_change",
                     str((body or {}).get("username") or ""),
                     {"revoke": str((body or {}).get("role") or "")})
        return {"ok": True}

    async def instance_market(request: Request):
        """实例启动取**本人**的安装声明清单（docs/adr/0001：目录+
        用户声明；上架只进目录不装载，装载由每个用户自己的声明行
        驱动）。"""
        name, source = identify(request)
        if not name or source != "instance":
            return _json_error(403, "instance token required")
        items = []
        for row in market.list_for(name):
            try:
                row["spec"] = json.loads(row["spec"] or "{}")
            except ValueError:
                row["spec"] = {}
            items.append(row)
        return {"items": items}

    async def toolbox_install(request: Request):
        """安装 = 用户声明（docs/adr/0001）：发现页点「安装」落本人
        声明行；装载按声明在实例启动（或插件热装）发生。浏览器会话
        自证身份；item 必须已在目录。"""
        name, source = identify(request)
        if not name or source != "browser":
            return _json_error(403, "login required")
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        item = str(body.get("name") or "").strip()
        catalog = {row["item"]: row for row in market.list_catalog()}
        row = catalog.get(item)
        if not row:
            return _json_error(404, "not in catalog")
        try:
            spec = json.loads(row["spec"] or "{}")
        except ValueError:
            spec = {}
        market.declare(name, row["kind"], item, spec)
        audit.record(name, "toolbox_install", item,
                     {"kind": row["kind"]})
        return {"ok": True, "kind": row["kind"], "name": item}

    async def toolbox_uninstall(request: Request):
        """卸载 = 取消本人声明（docs/adr/0001）：下次启动不再加载；
        页面另行提示生效方式。"""
        name, source = identify(request)
        if not name or source != "browser":
            return _json_error(403, "login required")
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        item = str(body.get("name") or "").strip()
        catalog = {row["item"]: row for row in market.list_catalog()}
        row = catalog.get(item)
        if not row:
            return _json_error(404, "not in catalog")
        market.undeclare(name, row["kind"], item)
        audit.record(name, "toolbox_uninstall", item,
                     {"kind": row["kind"]})
        return {"ok": True, "kind": row["kind"], "name": item}

    app.add_api_route(prefix + "/api/foundation/me", foundation_me, methods=["GET"])
    app.add_api_route(prefix + "/api/audit", post_audit, methods=["POST"])
    app.add_api_route(prefix + "/api/admin/audit", get_audit, methods=["GET"])
    app.add_api_route(
        prefix + "/api/admin/audit/sessions", get_audit_sessions, methods=["GET"]
    )
    app.add_api_route(prefix + "/api/idp/isc/soap", post_idp_soap, methods=["POST"])
    app.add_api_route(prefix + "/api/idp/directory", get_idp_directory, methods=["GET"])
    app.add_api_route(prefix + "/api/instance/market", instance_market, methods=["GET"])
    # 安装/卸载 = 用户级声明（docs/adr/0001）：浏览器会话自证身份
    app.add_api_route(prefix + "/api/toolbox/install", toolbox_install, methods=["POST"])
    app.add_api_route(prefix + "/api/toolbox/uninstall", toolbox_uninstall, methods=["POST"])
    app.add_api_route(
        prefix + "/api/admin/roles", list_roles, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/roles", grant_role, methods=["POST"]
    )
    app.add_api_route(
        prefix + "/api/admin/roles", revoke_role, methods=["DELETE"]
    )
    app.add_api_route(
        prefix + "/api/public/config", get_public_config, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/services", list_services, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/services/registry",
        get_service_registry,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/services", admin_list_services, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/services",
        admin_register_service,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/services/{svc_name}",
        admin_revoke_service,
        methods=["DELETE"],
    )
    app.add_api_route(prefix + "/api/idp/sync", post_idp_sync, methods=["POST"])
    app.add_api_route(
        prefix + "/api/idp/user_groups/{username}",
        get_idp_user_groups,
        methods=["GET"],
    )
