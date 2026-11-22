"""预装和审计的 HTTP 入口。身份由调用方传入，这里不自己认人。"""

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
    PresetStore,
    RoleStore,
    ServiceStore,
    access,
    profile_from_groups,
    usernames_from_import,
)


def register_foundation(
    app,
    prefix,
    engine,
    identify,
    roles_of,
    groups_of,
    service_token,
):
    audit = AuditLog(engine)
    presets = PresetStore(engine)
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
            "can_preset": access("write_preset", "browser", roles) is None,
            "can_audit": access("read_audit", "browser", roles) is None,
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

    async def get_audit(request: Request):
        name, source = identify(request)
        if not name:
            return _json_error(401, "login required")
        if access("read_audit", source, roles_of(name)) is not None:
            return _json_error(403, "forbidden")
        try:
            limit = int(request.query_params.get("limit", "200"))
        except ValueError:
            limit = 200
        return {"events": audit.list(limit)}

    async def presets_mine(request: Request):
        name, source = identify(request)
        if not name or source != "instance":
            return _json_error(403, "instance token required")
        user_groups = groups_of(name)
        profile = profile_from_groups(name, user_groups)
        return {
            "plugins": presets.plugins_for_profile(profile),
            "profile": profile,
        }

    def _guard_preset(request: Request):
        name, source = identify(request)
        if not name:
            return None, _json_error(401, "login required")
        if access("write_preset", source, roles_of(name)) is not None:
            return None, _json_error(403, "forbidden")
        return name, None

    async def list_presets(request: Request):
        name, err = _guard_preset(request)
        if err:
            return err
        return {"presets": presets.list()}

    async def add_preset(request: Request):
        name, err = _guard_preset(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        try:
            row = presets.add(
                name,
                (body or {}).get("plugin", ""),
                company=(body or {}).get("company", ""),
                dept_path=(body or {}).get("dept_path", ""),
                level=(body or {}).get("level", ""),
                usernames=(body or {}).get("usernames") or [],
            )
        except ValueError as exc:
            return _json_error(400, str(exc))
        audit.record(name, "preset_set", row["plugin"], {
            "company": row["company"],
            "dept_path": row["dept_path"],
            "level": row["level"],
            "users": ",".join(row["usernames"]),
        })
        return row

    async def import_presets(request: Request):
        name, err = _guard_preset(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        body = body or {}
        try:
            names = usernames_from_import(body.get("text") or "")
            row = presets.add(
                name,
                body.get("plugin", ""),
                company=body.get("company", ""),
                dept_path=body.get("dept_path", ""),
                level=body.get("level", ""),
                usernames=names,
            )
        except ValueError as exc:
            return _json_error(400, str(exc))
        audit.record(name, "preset_set", row["plugin"], {
            "users": ",".join(row["usernames"]),
            "imported": len(row["usernames"]),
        })
        return row

    async def delete_preset(preset_id: int, request: Request):
        name, err = _guard_preset(request)
        if err:
            return err
        if not presets.remove(preset_id):
            return _json_error(404, "not found")
        audit.record(name, "preset_remove", str(preset_id), {})
        return {"ok": True}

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
        audit.record("isc", f"isc_{body.get('op')}",
                     "", {k: v for k, v in counts.items()})
        return {"ok": True, **counts}

    async def get_idp_user_groups(username: str, request: Request):
        """hub 登录时来取这个用户的 IdP 侧组名（ISC 模式：
        同步落地表翻译）。服务令牌专用。"""
        if not _service(request):
            return _json_error(403, "service token required")
        return {"groups": groups_of(username)}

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

    async def get_config(request: Request):
        """实例启动时整体拉取的运行配置。实例令牌、服务令牌、
        浏览器会话都可读——配置项不含秘密。"""
        if _service(request):
            return {"config": config.get_all()}
        name, source = identify(request)
        if not name or source not in ("instance", "browser"):
            return _json_error(403, "forbidden")
        return {"config": config.get_all()}

    async def get_public_config(request: Request):
        """免登公开配置：hub 登录/等待页渲染用，只放白名单键。"""
        all_conf = config.get_all()
        return {"config": {
            k: all_conf.get(k, CONFIG_KEYS[k][0])
            for k in ("product_name", "login_notice")
        }}

    async def get_admin_config(request: Request):
        name, err = _guard_admin(request)
        if err:
            return err
        return {
            "config": config.get_all(),
            "keys": [
                {"key": k, "default": d, "doc": doc}
                for k, (d, doc) in CONFIG_KEYS.items()
            ],
        }

    async def put_admin_config(request: Request):
        name, err = _guard_admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        try:
            value = config.set(
                name,
                str((body or {}).get("key") or ""),
                (body or {}).get("value"),
            )
        except ValueError as exc:
            return _json_error(400, str(exc))
        audit.record(name, "config_change",
                     str((body or {}).get("key") or ""),
                     {"value": value})
        return {"ok": True, "value": value}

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
        elif access("write_preset", source, roles_of(name)) is not None:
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

    async def market_mine(request: Request):
        name, source = identify(request)
        if not name or source != "browser":
            return _json_error(403, "browser session required")
        return {"items": market.list_for(name)}

    async def market_install(request: Request):
        name, source = identify(request)
        if not name or source != "browser":
            return _json_error(403, "browser session required")
        body = await request.json()
        kind = body.get("kind")
        item = str(body.get("item") or "").strip()
        if not item:
            return _json_error(400, "missing item")
        try:
            market.install(name, name, kind, item, body.get("spec") or {})
        except ValueError:
            return _json_error(400, "kind must be skill or mcp")
        audit.record(name, "market_install", item, {"kind": kind})
        return {"ok": True}

    async def market_remove(request: Request):
        name, source = identify(request)
        if not name or source != "browser":
            return _json_error(403, "browser session required")
        body = await request.json()
        kind = body.get("kind")
        item = str(body.get("item") or "").strip()
        market.remove(name, kind, item)
        audit.record(name, "market_remove", item, {"kind": kind})
        return {"ok": True}

    async def instance_market(request: Request):
        """实例启动取本用户的市场安装清单（skill/mcp 履约输入）。"""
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

    app.add_api_route(prefix + "/admin/foundation", foundation_page, methods=["GET"])
    app.add_api_route(prefix + "/api/foundation/me", foundation_me, methods=["GET"])
    app.add_api_route(prefix + "/api/audit", post_audit, methods=["POST"])
    app.add_api_route(prefix + "/api/admin/audit", get_audit, methods=["GET"])
    app.add_api_route(prefix + "/api/presets/mine", presets_mine, methods=["GET"])
    app.add_api_route(prefix + "/api/market/mine", market_mine, methods=["GET"])
    app.add_api_route(prefix + "/api/market/install", market_install, methods=["POST"])
    app.add_api_route(prefix + "/api/market/install", market_remove, methods=["DELETE"])
    app.add_api_route(prefix + "/api/instance/market", instance_market, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/presets", list_presets, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/presets", add_preset, methods=["POST"])
    app.add_api_route(
        prefix + "/api/admin/presets/import", import_presets, methods=["POST"]
    )
    app.add_api_route(
        prefix + "/api/admin/presets/{preset_id}",
        delete_preset,
        methods=["DELETE"],
    )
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
        prefix + "/api/config", get_config, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/public/config", get_public_config, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/config", get_admin_config, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/config", put_admin_config, methods=["PUT"]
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
