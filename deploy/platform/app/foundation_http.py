"""预装和审计的 HTTP 入口。身份由调用方传入，这里不自己认人。"""

import secrets

from fastapi import Request
from fastapi.responses import JSONResponse, RedirectResponse

import os

from app.foundation import (
    INSTANCE_ACTIONS,
    SERVICE_ACTIONS,
    AuditLog,
    PresetStore,
    access,
    casdoor_record,
    plugins_from_casdoor,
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
    rule_groups_of=None,
    casdoor_origin="",
):
    audit = AuditLog(engine)
    presets = PresetStore(engine)
    _record_seq = [0]

    def _mirror_to_casdoor(actor, action, target, detail):
        """审计在 Casdoor 记录页也可见。不可达不挡主流程。"""
        origin = os.environ.get("DSH_CASDOOR_INTERNAL_ORIGIN", "")
        user = os.environ.get("DSH_CASDOOR_ADMIN_USER", "")
        password = os.environ.get("DSH_CASDOOR_ADMIN_PASSWORD", "")
        if not origin or not user or not password:
            return
        try:
            from app.casdoor_groups import post_record

            _record_seq[0] += 1
            post_record(
                origin,
                user,
                password,
                casdoor_record(actor, action, target, detail,
                               f"dsh-audit-{_record_seq[0]}"),
            )
        except Exception:
            pass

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
            "is_admin": "intranet-admin" in roles,
            "can_preset": access("write_preset", "browser", roles) is None,
            "can_audit": access("read_audit", "browser", roles) is None,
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
        _mirror_to_casdoor(actor, action, target, detail)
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
        plugins = presets.plugins_for_profile(profile)
        rules = rule_groups_of() if rule_groups_of else []
        for plugin in plugins_from_casdoor(profile, user_groups, rules):
            if plugin not in plugins:
                plugins.append(plugin)
        return {"plugins": plugins, "profile": profile}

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

    async def foundation_page(request: Request):
        # 管理界面用 Casdoor。这个地址只负责把旧入口送过去。
        name, source = identify(request)
        if not name:
            return RedirectResponse(
                f"{prefix}/oauth_login?next={prefix}/admin/foundation"
            )
        if source != "browser":
            return _json_error(403, "forbidden")
        return RedirectResponse(casdoor_origin or "http://127.0.0.1:8001")

    app.add_api_route(prefix + "/admin/foundation", foundation_page, methods=["GET"])
    app.add_api_route(prefix + "/api/foundation/me", foundation_me, methods=["GET"])
    app.add_api_route(prefix + "/api/audit", post_audit, methods=["POST"])
    app.add_api_route(prefix + "/api/admin/audit", get_audit, methods=["GET"])
    app.add_api_route(prefix + "/api/presets/mine", presets_mine, methods=["GET"])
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
