"""平台基座的 HTTP 入口。身份由调用方传入，这里不自己认人。"""

import json
import os
import secrets
import urllib.parse

import httpx

from fastapi import Request
from fastapi.responses import JSONResponse, RedirectResponse

from app import identity
from app.foundation import (
    TaskStore,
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
)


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
    tasks = TaskStore(engine)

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
            audit.record(actor, action, target, detail)
        except ValueError as exc:
            return _json_error(400, str(exc))
        identity.mirror_audit(actor, action, target, detail)
        return {"ok": True}

    # 审计分类：管理动作 vs 用户动作分开看。
    # 用户动作 = 实例 audit-watch 上报的使用行为 + 登录 + 模型调用
    # + 工具箱安装/卸载（用户级声明，见 docs/adr/0001）。
    _USER_ACTIONS = {
        "login", "logout", "command", "file_write",
        "fetch_url", "browser_url", "instance_start", "ai_call",
        "toolbox_install", "toolbox_uninstall",
    }

    async def get_audit(request: Request):
        name, source = identify(request)
        if not name:
            return _json_error(401, "login required")
        if "platform-admin" not in roles_of(name):
            return _json_error(403, "forbidden")
        actor = (request.query_params.get("actor") or "").strip()
        try:
            limit = int(request.query_params.get("limit", "200"))
        except ValueError:
            limit = 200
        category = request.query_params.get("category", "")
        events = audit.list(limit)
        if category == "user":
            events = [e for e in events if e["action"] in _USER_ACTIONS]
        elif category == "admin":
            events = [e for e in events if e["action"] not in _USER_ACTIONS]
        if actor:
            # 按用户看时间线（P5）：该用户在平台通道上的全量行为流水
            events = [e for e in events if e.get("actor") == actor]
        # 每用户「调用记录」（P6）：模型调用是平台通道行为，记录在
        # 网关 spend 日志里——不复制进 action_log，按需合并进时间线。
        if ai_calls is not None:
            for ev in ai_calls(actor, limit):
                if category == "admin":
                    continue
                if actor and ev.get("actor") != actor:
                    continue
                events.append(ev)
            events.sort(key=lambda e: e.get("at", ""), reverse=True)
            events = events[:limit]
        return {"events": events}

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
        """hub 登录时来取这个用户的内部角色组名（组名即角色名，
        如 platform-admin）。服务令牌专用；ISC 的组织/岗位信息
        落 isc_* 表供用户台账直读，不再翻组名。"""
        if not _service(request):
            return _json_error(403, "service token required")
        return {"groups": list(roles_of(username) or [])}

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

    async def post_task(request: Request):
        """建 agent 任务：实例令牌给自己建，浏览器管理员可给任何人建。"""
        name, source = identify(request)
        if not name:
            return _json_error(401, "login required")
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        target = str((body or {}).get("username") or "")
        if source == "instance":
            target = name  # 实例只能给自己排任务
        elif "platform-admin" not in roles_of(name):
            return _json_error(403, "forbidden")
        try:
            task = tasks.create(
                name, target,
                str((body or {}).get("kind") or "interval"),
                str((body or {}).get("spec") or ""),
                str((body or {}).get("prompt") or ""))
        except ValueError as exc:
            return _json_error(400, str(exc))
        audit.record(name, "task_set", target,
                     {"kind": task["kind"], "id": task["id"]})
        return {"ok": True, "task": task}

    async def get_tasks(request: Request):
        """实例看自己；admin 名单走 /api/admin/tasks。"""
        name, source = identify(request)
        if not name or source != "instance":
            return _json_error(403, "forbidden")
        return {"tasks": tasks.list(name)}

    async def admin_list_tasks(request: Request):
        name, err = _guard_admin(request)
        if err:
            return err
        return {"tasks": tasks.list(),
                "runs": tasks.recent_runs()}

    async def admin_revoke_task(request: Request):
        name, err = _guard_admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        if not tasks.disable(int((body or {}).get("id") or 0)):
            return _json_error(404, "not found")
        audit.record(name, "task_revoke",
                     str((body or {}).get("id") or ""), {})
        return {"ok": True}

    async def admin_create_hook(request: Request):
        name, err = _guard_admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        username = str((body or {}).get("username") or "")
        prompt = str((body or {}).get("prompt") or "")
        if not username or not prompt:
            return _json_error(400, "username/prompt required")
        hook = tasks.create_hook(
            name, str((body or {}).get("name") or ""), username, prompt)
        # 令牌只在这一次响应里给；库里存 SHA-256
        return {"ok": True, "hook": hook,
                "url": f"{prefix}/api/hooks/fire/{hook['token']}"}

    async def admin_list_hooks(request: Request):
        name, err = _guard_admin(request)
        if err:
            return err
        return {"hooks": tasks.list_hooks()}

    async def fire_hook(token: str, request: Request):
        """webhook 入站：令牌即凭据。校验后插一条 once 任务，
        调度器下个周期拉起实例执行。"""
        hook = tasks.hook_by_token(token)
        if not hook:
            return _json_error(404, "not found")
        tasks.create("hook:" + hook["name"], hook["username"],
                     "once", "", hook["prompt"])
        audit.record(hook["name"], "webhook_fire", hook["username"], {})
        return {"ok": True, "queued": True}

    async def foundation_page(request: Request):
        # 管理界面在 IdP 那边。这个地址只负责把旧入口送过去。
        name, source = identify(request)
        if not name:
            return RedirectResponse(
                f"{prefix}/oauth_login?next={prefix}/admin/foundation"
            )
        if source != "browser":
            return _json_error(403, "forbidden")
        if request.query_params.get("to") == "records":
            return RedirectResponse(identity.records_url())
        return RedirectResponse(identity.console_url())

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

    app.add_api_route(prefix + "/admin/foundation", foundation_page, methods=["GET"])
    app.add_api_route(prefix + "/api/foundation/me", foundation_me, methods=["GET"])
    app.add_api_route(prefix + "/api/audit", post_audit, methods=["POST"])
    app.add_api_route(prefix + "/api/admin/audit", get_audit, methods=["GET"])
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
        prefix + "/api/tasks", post_task, methods=["POST"]
    )
    app.add_api_route(
        prefix + "/api/tasks", get_tasks, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/tasks", admin_list_tasks, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/tasks", admin_revoke_task,
        methods=["DELETE"],
    )
    app.add_api_route(
        prefix + "/api/admin/hooks", admin_create_hook, methods=["POST"]
    )
    app.add_api_route(
        prefix + "/api/admin/hooks", admin_list_hooks, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/hooks/fire/{token}", fire_hook, methods=["POST"]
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
