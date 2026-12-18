"""ISC_SSO 统一权限平台认证层（正式路线 A：ISC_SSO OAuth2.0；过渡路线 B：CAS 表单直连；兼容 CAS 3.0）。

协议模式由 `DSH_IDP=isc` + `DSH_ISC_MODE` 控制：
- `oauth2`（生产首选 · 正式路线 A）：完全遵循国网重庆《ISC_SSO OAuth2 认证集成指导》——
  `/isc_sso/oauth2.0/authorize`（固定 `response_type=token` + `client_id` + `redirect_uri` + `state`）
  → 兼容回跳 `#access_token=...`（隐式片段前端桥接 POST）与 `?ticket=ST-...` / `?code=...` 换票
  → `/isc_sso/oauth2.0/accessToken`（兼容 302 Location 片段、JSON、表单纯文本三种回包）
  → `/isc_sso/oauth2.0/profile?access_token=...`（强制剥离敏感键、JIT 幂等建档、准入核验）
  → `/isc_sso/logout?iscUserId=...&redirect_uri=...`（携用户 ID 单点注销，亦支持外网 `sgid-sso` `service=`）；
- `cas_direct`（无 `client_id` 过渡 · 路线 B）：Hub 页面收集 ISC 域账号口令，在单次请求内存内按前端
  `aostaritEncrypt` 规则（真实重庆 ISC 为 RSA，非 IE8 回退国密 SM2）加密口令后单表单 `POST /isc_sso/login`
  换 `ST` 并验票脱敏，零口令落盘、零日志泄露、命中 `L-100514`..`L-100517`/验证码立即停手并叠加防锁号限流；
- `cas_sso`（CAS 3.0 兼容模式）：标准 Apereo CAS 3.0 三步（`/isc_sso/login` → `/hub/cas_callback?ticket=ST`
  → `p3/serviceValidate`）及受信任 `Host` 动态回调地址对齐，供仍以 CAS `service` 白名单接入的局点复用。

三种模式统一闭环：
  验票脱敏 →（可选）`POST /api/idp/jit_upsert` 幂等建档（含未同步部门占位组织自动补建）
  → Fail-Closed `GET /api/idp/user_groups/{username}`
  → 未获准入/停用一律 403 中文受限页且零容器唤醒；通过则仅清旧 `dsh-platform-session`、记录 `login` 审计。
"""

from __future__ import annotations

import asyncio
import importlib.util
import inspect
import json as _json
import os
import re
import sys
import time
import urllib.parse
from collections import deque
from pathlib import Path

try:
    from tornado import web
except ImportError:  # pragma: no cover - 宿主机纯单测环境无 tornado 安装时的安全桩
    class _WebStub:
        class HTTPError(Exception):
            def __init__(self, status_code: int = 500, log_message: str = "", *args):
                super().__init__(log_message)
                self.status_code = status_code
                self.log_message = log_message

    web = _WebStub()  # type: ignore[assignment]

try:
    import oauthenticator.oauth2 as _oauthenticator_oauth2
    from oauthenticator.oauth2 import (
        STATE_COOKIE_NAME,
        OAuthCallbackHandler,
        OAuthenticator,
        OAuthLoginHandler,
        _deserialize_state,
        _serialize_state,
    )
    _OAuthLogoutHandler = getattr(_oauthenticator_oauth2, "OAuthLogoutHandler", None)
except ImportError:  # pragma: no cover - 宿主机纯单测环境无 oauthenticator 安装时的安全桩
    import base64 as _b64

    STATE_COOKIE_NAME = "oauthenticator-state"

    class OAuthLoginHandler:  # type: ignore[no-redef]
        pass

    class OAuthCallbackHandler:  # type: ignore[no-redef]
        pass

    class OAuthenticator:  # type: ignore[no-redef]
        allow_all = True
        auto_login = True
        manage_groups = True
        enable_auth_state = True
        custom_403_message = "当前账号暂未开通平台使用权限"

        def __init__(self, **kwargs):
            for k, v in kwargs.items():
                setattr(self, k, v)

    def _serialize_state(state: dict) -> str:  # type: ignore[no-redef]
        return _b64.urlsafe_b64encode(_json.dumps(state).encode("utf-8")).decode("ascii")

    def _deserialize_state(raw: str) -> dict:  # type: ignore[no-redef]
        try:
            return _json.loads(_b64.urlsafe_b64decode(raw.encode("ascii")).decode("utf-8"))
        except Exception:
            return {}

    _OAuthLogoutHandler = None


def _load_hub_isc_cas():
    mod_name = "_dsh_hub_isc_cas"
    cached = sys.modules.get(mod_name)
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location(mod_name, Path(__file__).with_name("isc_cas.py"))
    if spec is None or spec.loader is None:
        raise ImportError("Unable to locate deploy/hub/isc_cas.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


_isc_cas = _load_hub_isc_cas()
CasDirectError = _isc_cas.CasDirectError
CasMfaRequiredError = _isc_cas.CasMfaRequiredError
CasValidationError = _isc_cas.CasValidationError
authenticate_cas_direct = _isc_cas.authenticate_cas_direct
cas_direct_send_sms = _isc_cas.cas_direct_send_sms
cas_direct_verify_sms_and_login = _isc_cas.cas_direct_verify_sms_and_login
build_cas_login_url = _isc_cas.build_cas_login_url
build_cas_logout_url = _isc_cas.build_cas_logout_url
build_cas_validate_url = _isc_cas.build_cas_validate_url
parse_cas_validate_xml = _isc_cas.parse_cas_validate_xml
scrub_cas_profile = _isc_cas.scrub_cas_profile

try:
    from jupyterhub.auth import Authenticator as _JHubAuthenticator
    from jupyterhub.handlers import BaseHandler as _JHubBaseHandler
    from jupyterhub.utils import url_path_join as _url_path_join
    from traitlets import Bool as _T_Bool
    from traitlets import Int as _T_Int
    from traitlets import Unicode as _T_Unicode
except ImportError:  # pragma: no cover - 宿主机纯单测环境无 jupyterhub 安装时的安全桩
    class _JHubAuthenticator:  # type: ignore[no-redef]
        allow_all = True
        auto_login = False
        manage_groups = True
        enable_auth_state = True
        custom_403_message = "当前账号暂未开通平台使用权限"
        logout_redirect_url = ""

        def __init__(self, **kwargs):
            for k, v in kwargs.items():
                setattr(self, k, v)

    class _JHubBaseHandler:  # type: ignore[no-redef]
        pass

    def _url_path_join(*pieces: str) -> str:  # type: ignore[no-redef]
        cleaned = [str(p).strip("/") for p in pieces if str(p or "").strip("/")]
        return "/" + "/".join(cleaned)

    def _T_Unicode(default="", **kwargs):  # type: ignore[no-redef]
        return default

    def _T_Bool(default=False, **kwargs):  # type: ignore[no-redef]
        return default

    def _T_Int(default=0, **kwargs):  # type: ignore[no-redef]
        return default


# jupyterhub_config 在登录成功后挂上审计回调。未挂上时登录照常（与 intranet_auth 同一模式）。
AUDIT_HOOK = None
_MAX_CONCURRENT_STATES = 12
_USER_PATH_RE = re.compile(r"^/(?:hub/)?user/([^/]+)(?:/|$)")


def _decode_cookie_states(raw_cookie: str) -> dict[str, dict]:
    """解析 Cookie 中保存的多标签页并发 OAuth state 池（兼容旧单值格式）。"""
    if not raw_cookie:
        return {}
    data = _deserialize_state(raw_cookie)
    if not isinstance(data, dict):
        return {}
    pool: dict[str, dict] = {}
    raw_states = data.get("states")
    if isinstance(raw_states, dict):
        for sid, entry in raw_states.items():
            if isinstance(sid, str) and sid and isinstance(entry, dict):
                pool[sid] = entry
    sid = data.get("state_id")
    if isinstance(sid, str) and sid and sid not in pool:
        pool[sid] = {"state_id": sid, "next_url": data.get("next_url")}
    return pool


def _normalize_next_url_for_user(next_url: str | None, username: str | None) -> str | None:
    """换号登录时，若残留的 next_url 指向前一位用户的 /user/<旧号>/，自动纠正为新登录人本人工作台。"""
    if not next_url or not username:
        return next_url
    m = _USER_PATH_RE.match(next_url)
    if m and m.group(1) != username:
        return f"/user/{username}/"
    return next_url


class IscLoginHandler(OAuthLoginHandler):
    """正式路线 A（ISC_SSO OAuth2.0）登录跳转：固定 response_type=token、干净 state 并发池（防多标签互相覆盖）。"""

    def get(self):
        redirect_uri = self.authenticator.get_callback_url(self)
        token_params = dict(getattr(self.authenticator, "extra_authorize_params", {}) or {})
        self.log.info(f"OAuth redirect: {redirect_uri}")

        state_id = self._generate_state_id()
        next_url = self._get_next_url()
        entry = {"state_id": state_id, "next_url": next_url}

        if getattr(self.authenticator, "enable_pkce", False):
            code_verifier, code_challenge = self._generate_pkce_params()
            entry["code_verifier"] = code_verifier
            token_params["code_challenge"] = code_challenge
            token_params["code_challenge_method"] = "S256"

        raw_prev = (self.get_secure_cookie(STATE_COOKIE_NAME) or b"").decode("utf8", "replace")
        states = _decode_cookie_states(raw_prev)
        states[state_id] = entry
        if len(states) > _MAX_CONCURRENT_STATES:
            for old_key in list(states.keys())[: len(states) - _MAX_CONCURRENT_STATES]:
                states.pop(old_key, None)

        cookie_payload = {
            "state_id": state_id,
            "next_url": next_url,
            "states": states,
        }
        self.set_state_cookie(_serialize_state(cookie_payload))
        # 国网重庆 ISC_SSO OAuth2 要求干净 URL-safe state（如 UUID/hex），不发送带 = 填充的 base64 JSON
        token_params["state"] = state_id

        response_type = (
            str(getattr(self.authenticator, "oauth_response_type", "token") or "token").strip()
            or "token"
        )
        self.authorize_redirect(
            redirect_uri=redirect_uri,
            client_id=self.authenticator.client_id,
            scope=getattr(self.authenticator, "scope", []),
            extra_params=token_params,
            response_type=response_type,
        )


def extract_isc_oauth_state_id(
    raw_state: str | None,
    active_states: dict[str, dict] | None = None,
) -> str:
    """提取回调 state 对应的 state_id：优先直匹干净 UUID/hex，兼容旧版 base64 JSON 序列化格式。"""
    cleaned = str(raw_state or "").strip()
    if not cleaned:
        return ""
    if active_states and cleaned in active_states:
        return cleaned
    try:
        decoded = _deserialize_state(cleaned)
    except Exception:
        decoded = None
    if isinstance(decoded, dict):
        sid = str(decoded.get("state_id") or "").strip()
        if sid:
            return sid
    return cleaned


def _parse_kv_query(raw: str) -> dict[str, str]:
    parsed = urllib.parse.parse_qs(raw, keep_blank_values=False)
    out: dict[str, str] = {}
    for k, vals in parsed.items():
        if vals:
            out[str(k).strip()] = str(vals[0]).strip()
    return out


def _normalize_token_dict(raw: dict[str, object]) -> dict[str, object]:
    err = str(raw.get("error_description") or raw.get("error") or "").strip()
    token = str(raw.get("access_token") or "").strip()
    if err and not token:
        raise web.HTTPError(403, f"ISC 换取访问令牌失败：{err}")
    if not token:
        raise web.HTTPError(502, "ISC accessToken 响应缺少 access_token")
    out: dict[str, object] = dict(raw)
    out["access_token"] = token
    out["token_type"] = str(raw.get("token_type") or "").strip() or "bearer"
    for exp_key in ("expires", "expires_in"):
        if exp_key in out and isinstance(out[exp_key], str) and str(out[exp_key]).isdigit():
            out[exp_key] = int(str(out[exp_key]))
    return out


def parse_isc_oauth_token_response(
    status_code: int,
    headers: dict[str, str] | None,
    body: bytes | str,
) -> dict[str, object]:
    """解析国网 ISC /isc_sso/oauth2.0/accessToken 的全部三种实网返回格式：

    1. 301/302/303/307/308 重定向：Location 携带 `#access_token=...&state=...&expires=7200&token_type=bearer`
       或 `?access_token=...`（重庆集成指导手册实示行为）；
    2. 200 JSON 报文：`{"access_token":"AT-...","expires":7200,"token_type":"bearer"}`；
    3. 200 表单纯文本（经典 Apereo CAS OAuth2）：`access_token=AT-...&expires=7200`。
    """
    hdr_lower = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    code = int(status_code or 0)

    if code in (301, 302, 303, 307, 308):
        loc = hdr_lower.get("location", "").strip()
        if not loc:
            raise web.HTTPError(502, "ISC accessToken 重定向缺少 Location 头")
        parts = urllib.parse.urlsplit(loc)
        merged: dict[str, object] = {}
        if parts.query:
            merged.update(_parse_kv_query(parts.query))
        if parts.fragment:
            merged.update(_parse_kv_query(parts.fragment))
        if not merged.get("access_token") and not merged.get("error") and not merged.get("error_description"):
            raise web.HTTPError(400, "ISC 授权票据已失效或未通过校验，请重新登录")
        return _normalize_token_dict(merged)

    text = body.decode("utf-8", "replace") if isinstance(body, (bytes, bytearray)) else str(body or "")
    stripped = text.strip()

    if code == 400:
        detail = ""
        if stripped.startswith("{"):
            try:
                err_obj = _json.loads(stripped)
                if isinstance(err_obj, dict):
                    detail = str(err_obj.get("error_description") or err_obj.get("error") or "").strip()
            except Exception:
                detail = ""
        elif "=" in stripped:
            kv = _parse_kv_query(stripped)
            detail = kv.get("error_description") or kv.get("error") or ""
        raise web.HTTPError(400, f"ISC 票据换取令牌失败（HTTP 400）{('：' + detail) if detail else ''}")

    if code in (401, 403):
        raise web.HTTPError(
            403,
            f"ISC accessToken 客户端鉴权未通过（HTTP {code}），请检查 DSH_ISC_CLIENT_ID 与回调地址配置",
        )

    if code != 200:
        raise web.HTTPError(502, f"ISC accessToken 接口返回异常状态（HTTP {code}）")

    if not stripped:
        raise web.HTTPError(502, "ISC accessToken 返回空响应")

    if stripped.startswith("{"):
        try:
            data = _json.loads(stripped)
        except Exception as exc:
            raise web.HTTPError(502, "ISC accessToken 返回非法 JSON") from exc
        if not isinstance(data, dict):
            raise web.HTTPError(502, "ISC accessToken 返回非对象 JSON")
        return _normalize_token_dict(data)

    if stripped.startswith(("http://", "https://")) or "#" in stripped:
        parts = urllib.parse.urlsplit(stripped)
        merged_url: dict[str, object] = {}
        if parts.query:
            merged_url.update(_parse_kv_query(parts.query))
        if parts.fragment:
            merged_url.update(_parse_kv_query(parts.fragment))
        if merged_url.get("access_token") or merged_url.get("error"):
            return _normalize_token_dict(merged_url)

    if "=" in stripped:
        kv_body = _parse_kv_query(stripped)
        if kv_body.get("access_token") or kv_body.get("error") or kv_body.get("error_description"):
            return _normalize_token_dict(kv_body)

    raise web.HTTPError(502, "ISC accessToken 返回非预期响应格式")


def normalize_isc_oauth_profile(raw_profile: object) -> dict:
    """归一化并强制脱敏 ISC /isc_sso/oauth2.0/profile 用户档案。

    兼容重庆平铺 JSON（含 iscAdCode/iscUserSourceId/username/iscUserId/id/name/baseOrgId/state/logintime）
    及 Apereo CAS 嵌套 attributes 结构，第一时间剥离任何含 password/pwd 的敏感键。
    """
    if not isinstance(raw_profile, dict):
        raise web.HTTPError(502, "ISC profile 返回格式异常（非 JSON 对象）")
    merged: dict = dict(raw_profile)
    attrs = merged.get("attributes")
    if isinstance(attrs, dict):
        for k, v in attrs.items():
            if k not in merged or merged[k] in (None, ""):
                if isinstance(v, list) and v:
                    merged[k] = v[0]
                else:
                    merged[k] = v
    clean = scrub_cas_profile(merged)
    has_identity = any(
        str(clean.get(k) or "").strip()
        for k in ("iscAdCode", "iscUserSourceId", "username")
    )
    if clean.get("error") and not has_identity:
        err_msg = str(clean.get("error_description") or clean.get("error") or "invalid_token").strip()
        raise web.HTTPError(401, f"ISC 访问令牌校验失败：{err_msg}")
    if not str(clean.get("iscUserId") or "").strip() and str(clean.get("id") or "").strip():
        clean["iscUserId"] = str(clean["id"]).strip()
    return clean


def extract_isc_user_id_from_auth_state(auth_state: dict | None) -> str:
    """从 JupyterHub auth_state 中提取 ISC_SSO 注销所需的 iscUserId。"""
    if not isinstance(auth_state, dict):
        return ""
    for key in ("oauth_user", "cas_profile"):
        prof = auth_state.get(key)
        if isinstance(prof, dict):
            uid = str(prof.get("iscUserId") or prof.get("id") or prof.get("USER_ID") or "").strip()
            if uid:
                return uid
    return str(auth_state.get("iscUserId") or "").strip()


def build_isc_oauth_logout_url(
    logout_base_url: str,
    return_url: str,
    *,
    isc_user_id: str = "",
    param_name: str = "redirect_uri",
) -> str:
    """构造 ISC 单点注销跳转地址。

    - 内网 `isc_sso`（默认 `param_name="redirect_uri"`）：
      `{base}?iscUserId=<uid>&redirect_uri=<urlencode(return_url)>`（缺 uid 时仅带 redirect_uri）；
    - 外网 `sgid-sso`（`param_name="service"`）：
      `{base}?service=<urlencode(return_url)>`。
    """
    base = str(logout_base_url or "").strip().rstrip("?&")
    if not base:
        return ""
    pname = str(param_name or "redirect_uri").strip() or "redirect_uri"
    q_pairs: list[tuple[str, str]] = []
    uid = str(isc_user_id or "").strip()
    if uid and pname != "service":
        q_pairs.append(("iscUserId", uid))
    ret = str(return_url or "").strip()
    if ret:
        q_pairs.append((pname, ret))
    if not q_pairs:
        return base
    sep = "&" if "?" in base else "?"
    return f"{base}{sep}{urllib.parse.urlencode(q_pairs)}"


def platform_session_bootstrap_url(next_url: str | None) -> str:
    """登录成功后先签发平台会话，再进入工作台，避免业务应用在 Cookie 就绪前打出 401。
    若原始 next 已处于 service-platform OAuth 授权链中，直接放行以保留原 oauth_state，防止二次覆写报 bad oauth state。
    """
    nxt = _safe_next_url(next_url) or "/hub/home"
    if nxt.startswith("/services/platform/oauth_"):
        return nxt
    parsed = urllib.parse.urlsplit(nxt)
    if parsed.path.rstrip("/") == "/hub/api/oauth2/authorize":
        cid = (urllib.parse.parse_qs(parsed.query).get("client_id") or [""])[0]
        if cid == "service-platform":
            return nxt
    return "/services/platform/oauth_login?next=" + urllib.parse.quote(nxt, safe="")


def _safe_next_url(raw_next: str | None) -> str:
    """只接受同源相对路径，阻断开放重定向（//evil、http://evil、反斜杠）。"""
    nxt = str(raw_next or "").strip()
    if not nxt or not nxt.startswith("/") or nxt.startswith("//") or "\\" in nxt:
        return ""
    if "\r" in nxt or "\n" in nxt:
        return ""
    return nxt


def _clear_stale_platform_cookie(handler) -> None:
    """换号重登时仅清理旧平台会话 Cookie，严禁清除进行中的平台 OAuth state Cookie。"""
    if handler is None:
        return
    try:
        handler.clear_cookie("dsh-platform-session", path="/")
    except Exception:
        pass


def _emit_login_audit(actor: str, logger=None) -> None:
    if AUDIT_HOOK and actor:
        try:
            AUDIT_HOOK("login", actor)
        except Exception:
            if logger is not None:
                logger.warning("登录审计失败", exc_info=True)


async def _emit_login_audit_async(actor: str, logger=None) -> None:
    """将登录审计卸载至线程池执行，确保即便外部注入阻塞型 AUDIT_HOOK 也绝不卡住 Tornado 事件循环。"""
    if AUDIT_HOOK and actor:
        await asyncio.to_thread(_emit_login_audit, actor, logger)


def is_spawner_idle_for_eager_spawn(spawner) -> bool:
    """判断 JupyterHub 5 用户 Spawner 是否处于完全空闲态（严防与进行中的 spawn/stop 并发冲突）。"""
    if spawner is None:
        return False
    if (
        getattr(spawner, "ready", False)
        or getattr(spawner, "active", False)
        or getattr(spawner, "pending", None)
        or getattr(spawner, "_spawn_pending", False)
        or getattr(spawner, "_start_pending", False)
        or getattr(spawner, "_stop_pending", False)
    ):
        return False
    return True


def schedule_eager_login_spawn(handler, user_or_name, *, delay_sec: float = 0.0) -> bool:
    """已获准入用户登录成功后非阻塞预触发实例拉起，与浏览器 OAuth 重定向 RTT 并行，任何异常绝不阻断登录。"""
    if os.environ.get("DSH_EAGER_LOGIN_SPAWN", "1").strip().lower() in ("0", "false", "no", "off"):
        return False
    if handler is None or not user_or_name:
        return False
    spawn_fn = getattr(handler, "spawn_single_user", None)
    if not callable(spawn_fn):
        return False

    async def _kickoff() -> None:
        try:
            if delay_sec > 0:
                await asyncio.sleep(delay_sec)
            target_user = user_or_name
            if isinstance(target_user, str):
                users_map = getattr(handler, "users", None)
                resolved = users_map.get(target_user) if hasattr(users_map, "get") else None
                if resolved is None and callable(getattr(handler, "find_user", None)):
                    resolved = handler.find_user(target_user)
                    if inspect.isawaitable(resolved):
                        resolved = await resolved
                target_user = resolved
            if target_user is None:
                return
            spawner = getattr(target_user, "spawner", None)
            if not is_spawner_idle_for_eager_spawn(spawner):
                return
            res = spawn_fn(target_user)
            if inspect.isawaitable(res):
                await res
        except Exception:
            pass

    try:
        from tornado.ioloop import IOLoop

        IOLoop.current().spawn_callback(_kickoff)
        return True
    except Exception:
        pass
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(_kickoff())
        return True
    except Exception:
        return False


async def _platform_user_auth_request(username: str) -> tuple[list, bool, bool, str]:
    """Fail-Closed 查询平台实时角色组、启停熔断与平台准入状态。"""
    from tornado.httpclient import AsyncHTTPClient, HTTPRequest

    fail_closed = ([], False, False, "平台准入服务暂不可用，请稍后重试")
    base = os.environ.get("DSH_PLATFORM_INTERNAL_URL", "http://platform:8000").rstrip("/")
    token = os.environ.get("DSH_PLATFORM_API_TOKEN", "").strip()
    if not token:
        return fail_closed
    try:
        resp = await AsyncHTTPClient().fetch(
            HTTPRequest(
                f"{base}/api/idp/user_groups/" + urllib.parse.quote(username, safe=""),
                headers={"Authorization": f"token {token}"},
                request_timeout=8,
            )
        )
        if getattr(resp, "code", 200) != 200:
            return fail_closed
        payload = _json.loads(resp.body.decode("utf-8"))
        if not isinstance(payload, dict):
            return fail_closed
        enabled = bool(payload.get("enabled", False))
        platform_allowed = bool(payload.get("platform_allowed", False))
        deny_reason = str(payload.get("deny_reason") or "")
        return (
            list(payload.get("groups") or []),
            enabled,
            platform_allowed,
            deny_reason,
        )
    except Exception:
        return fail_closed


async def _platform_jit_upsert_request(profile: dict, *, logger=None) -> bool:
    """将脱敏后的 ISC 用户档案幂等同步至平台 POST /api/idp/jit_upsert。"""
    from tornado.httpclient import AsyncHTTPClient, HTTPRequest

    base = os.environ.get("DSH_PLATFORM_INTERNAL_URL", "http://platform:8000").rstrip("/")
    token = os.environ.get("DSH_PLATFORM_API_TOKEN", "").strip()
    if not token:
        return False
    clean = scrub_cas_profile(profile if isinstance(profile, dict) else {})
    try:
        resp = await AsyncHTTPClient().fetch(
            HTTPRequest(
                f"{base}/api/idp/jit_upsert",
                method="POST",
                headers={
                    "Authorization": f"token {token}",
                    "Content-Type": "application/json",
                },
                body=_json.dumps(clean, ensure_ascii=False).encode("utf-8"),
                request_timeout=8,
            )
        )
        return getattr(resp, "code", 200) == 200
    except Exception:
        if logger is not None:
            logger.warning("ISC JIT 建档请求失败，继续执行 Fail-Closed 准入核验")
        return False


def _product_brand_name() -> str:
    return (os.environ.get("DSH_PRODUCT_NAME") or "渝电小信").strip() or "渝电小信"


def _enforce_platform_access(
    groups: list,
    enabled: bool,
    platform_allowed: bool,
    deny_reason: str,
) -> list:
    if not enabled:
        if deny_reason and deny_reason != "disabled":
            raise web.HTTPError(403, deny_reason)
        raise web.HTTPError(403, "当前账号已被平台管理员停用，请联系管理员恢复")
    if not platform_allowed:
        brand = _product_brand_name()
        raise web.HTTPError(
            403,
            f"当前账号暂未开通『{brand}』平台使用权限，请联系管理员在运营管理台开通授权",
        )
    return groups


async def _render_403_access_denied(handler, message: str = "") -> None:
    _clear_stale_platform_cookie(handler)
    handler.set_status(403)
    brand = _product_brand_name()
    html = await handler.render_template(
        "error.html",
        status_code=403,
        status_message="Forbidden",
        message=message
        or f"当前账号暂未开通『{brand}』平台使用权限，请联系管理员在运营管理台开通授权",
        access_denied=True,
    )
    handler.finish(html)


async def _render_oauth_error_page(handler, status_code: int, message: str) -> None:
    handler.set_status(status_code)
    html = await handler.render_template(
        "error.html",
        status_code=status_code,
        status_message="OAuth Error",
        message=message or "统一身份认证回调校验未通过，请刷新重试",
        access_denied=False,
    )
    handler.finish(html)


class IscCallbackHandler(OAuthCallbackHandler):
    """正式路线 A（ISC_SSO OAuth2.0）回调处理：

    同时承接三种真实 ISC 回调形态：
    1. Query `?ticket=ST-...&state=...` 或 `?code=...&state=...`（标准换票流）；
    2. Fragment `#access_token=AT-...&state=...`（简化模式隐式回跳：GET 返回无缓存桥接页提取 hash 并经 XSRF POST 提交）；
    3. Query `?access_token=AT-...&state=...`（免换票直查 profile）。
    按 state_id 精确匹配并发池并在过期刷新时平滑重发起登录。
    """

    _matched_state: dict | None = None

    def check_code(self):
        has_grant = any(
            str(self.get_argument(k, "") or "").strip()
            for k in ("code", "ticket", "access_token")
        )
        if not has_grant:
            raise web.HTTPError(400, "OAuth callback made without a ticket, code, or access_token")

    def check_state(self):
        raw_cookie = (self.get_secure_cookie(STATE_COOKIE_NAME) or b"").decode("utf8", "replace")
        url_state = str(self.get_argument("state", "") or "").strip()
        if not raw_cookie or not url_state:
            raise web.HTTPError(400, "OAuth state missing")
        states = _decode_cookie_states(raw_cookie)
        url_state_id = extract_isc_oauth_state_id(url_state, states)
        if not url_state_id or url_state_id not in states:
            self.log.warning(
                "OAuth state mismatch: url=%s not in active pool %s",
                url_state_id,
                list(states.keys()),
            )
            raise web.HTTPError(400, "OAuth state mismatch")
        self._matched_state = states.pop(url_state_id)
        if states:
            last_entry = next(reversed(states.values()))
            self._set_cookie(
                STATE_COOKIE_NAME,
                _serialize_state({
                    "state_id": last_entry.get("state_id"),
                    "next_url": last_entry.get("next_url"),
                    "states": states,
                }),
                expires_days=1,
                httponly=True,
            )
        else:
            cookie_path = getattr(getattr(self, "hub", None), "base_url", None)
            if cookie_path:
                self.clear_cookie(STATE_COOKIE_NAME, path=cookie_path)
            else:
                self.clear_cookie(STATE_COOKIE_NAME)

    def get_next_url(self, user=None):
        uname = getattr(user, "name", None) if user is not None else None
        if self._matched_state:
            next_url = _normalize_next_url_for_user(
                self._matched_state.get("next_url"), uname
            )
            if next_url:
                return next_url
        fallback = super().get_next_url(user)
        return _normalize_next_url_for_user(fallback, uname) or fallback

    async def _complete_callback(self):
        oauth_err = str(self.get_argument("error", "") or "").strip()
        if oauth_err:
            desc = str(self.get_argument("error_description", "") or "").strip()
            msg = f"统一身份认证中心返回错误：{desc or oauth_err}"
            await _render_oauth_error_page(self, 400, msg)
            return

        try:
            self.check_arguments()
        except web.HTTPError as exc:
            if exc.status_code == 400:
                if self.current_user:
                    self.redirect(f"/user/{self.current_user.name}/")
                else:
                    self.redirect("/hub/oauth_login")
                return
            raise
        try:
            user = await self.login_user()
        except web.HTTPError as exc:
            if exc.status_code == 400:
                if self.current_user:
                    self.redirect(f"/user/{self.current_user.name}/")
                else:
                    self.redirect("/hub/oauth_login")
                return
            if exc.status_code == 403:
                await _render_403_access_denied(self, exc.log_message or "")
                return
            raise
        if user is None:
            await _render_403_access_denied(
                self, getattr(self.authenticator, "custom_403_message", "")
            )
            return
        schedule_eager_login_spawn(self, user)
        self.redirect(platform_session_bootstrap_url(self.get_next_url(user)))

    async def get(self):
        has_direct_param = any(
            str(self.get_argument(k, "") or "").strip()
            for k in ("error", "code", "ticket", "access_token")
        )
        if not has_direct_param:
            # 浏览器不会把 #access_token=... 发往服务端；渲染无缓存桥接页提取 fragment 后经 XSRF POST 回传
            if hasattr(self, "set_header"):
                self.set_header("Cache-Control", "no-store, no-cache, must-revalidate")
                self.set_header("Pragma", "no-cache")
            fallback_url = (
                f"/user/{self.current_user.name}/"
                if getattr(self, "current_user", None)
                else "/hub/oauth_login"
            )
            req = getattr(self, "request", None)
            cb_path = getattr(req, "path", "") or "/hub/oauth_callback"
            html = await self.render_template(
                "oauth_fragment_callback.html",
                callback_url=cb_path,
                fallback_url=fallback_url,
                product_name=_product_brand_name(),
            )
            self.finish(html)
            return
        await self._complete_callback()

    async def post(self):
        await self._complete_callback()


_OAuthLogoutBase = _OAuthLogoutHandler if _OAuthLogoutHandler is not None else _JHubBaseHandler


class IscLogoutHandler(_OAuthLogoutBase):
    """正式路线 A 单点注销：清理本地会话前提取 iscUserId，按国网规范回跳 /isc_sso/logout?iscUserId=...&redirect_uri=...。"""

    _isc_user_id: str = ""

    async def _capture_isc_user_id(self) -> None:
        if self._isc_user_id:
            return
        user = getattr(self, "current_user", None)
        if user is None and hasattr(self, "get_current_user"):
            try:
                maybe = self.get_current_user()
                user = await maybe if inspect.isawaitable(maybe) else maybe
            except Exception:
                user = None
        if user is None:
            return
        get_auth_state = getattr(user, "get_auth_state", None)
        if callable(get_auth_state):
            try:
                auth_state = await get_auth_state()
            except Exception:
                auth_state = None
            self._isc_user_id = extract_isc_user_id_from_auth_state(auth_state)

    async def default_handle_logout(self):
        await self._capture_isc_user_id()
        parent = getattr(super(), "default_handle_logout", None)
        if callable(parent):
            res = parent()
            if inspect.isawaitable(res):
                await res

    async def handle_logout(self):
        await self._capture_isc_user_id()
        _clear_stale_platform_cookie(self)
        parent = getattr(super(), "handle_logout", None)
        if callable(parent):
            res = parent()
            if inspect.isawaitable(res):
                await res

    async def render_logout_page(self):
        auth = getattr(self, "authenticator", None)
        logout_base = str(getattr(auth, "isc_logout_base_url", "") or "").strip()
        logout_ret = str(getattr(auth, "isc_logout_return_url", "") or "").strip()
        logout_param = str(getattr(auth, "isc_logout_param", "redirect_uri") or "redirect_uri").strip()
        if logout_base:
            target = build_isc_oauth_logout_url(
                logout_base,
                logout_ret,
                isc_user_id=self._isc_user_id,
                param_name=logout_param,
            )
            if target:
                self.redirect(target)
                return
        parent = getattr(super(), "render_logout_page", None)
        if callable(parent):
            res = parent()
            if inspect.isawaitable(res):
                return await res
            return res


_OAUTH_SUPPORTS_TRAITS = hasattr(OAuthenticator, "class_traits")


class IscAuthenticator(OAuthenticator):
    """正式路线 A：国网重庆 ISC_SSO OAuth2.0 认证器（生产首选，平台后端零接触口令）。"""

    login_handler = IscLoginHandler
    callback_handler = IscCallbackHandler
    logout_handler = IscLogoutHandler
    login_service = "ISC_SSO"

    if _OAUTH_SUPPORTS_TRAITS:
        oauth_response_type = _T_Unicode("token", config=True)
        token_request_method = _T_Unicode("auto", config=True)
        jit_provision = _T_Bool(True, config=True)
        isc_logout_base_url = _T_Unicode("", config=True)
        isc_logout_return_url = _T_Unicode("", config=True)
        isc_logout_param = _T_Unicode("redirect_uri", config=True)
    else:
        oauth_response_type = "token"
        token_request_method = "auto"
        jit_provision = True
        isc_logout_base_url = ""
        isc_logout_return_url = ""
        isc_logout_param = "redirect_uri"

    async def authenticate(self, handler, data=None):
        result = await super().authenticate(handler, data)
        if result and handler is not None:
            _clear_stale_platform_cookie(handler)
        if isinstance(result, str):
            actor = result
        elif isinstance(result, dict):
            actor = str(result.get("name") or "")
        else:
            actor = str(getattr(result, "name", "") or "")
        await _emit_login_audit_async(actor, getattr(self, "log", None))
        return result

    def build_access_tokens_request_params(self, handler, data=None):
        direct_token = str(handler.get_argument("access_token", "") or "").strip()
        if direct_token:
            token_type = str(handler.get_argument("token_type", "") or "").strip() or "bearer"
            expires = str(
                handler.get_argument("expires", "") or handler.get_argument("expires_in", "") or ""
            ).strip()
            direct_params: dict[str, object] = {
                "_direct_access_token": direct_token,
                "token_type": token_type,
            }
            if expires:
                direct_params["expires"] = int(expires) if expires.isdigit() else expires
            return direct_params

        ticket = str(
            handler.get_argument("code", "") or handler.get_argument("ticket", "") or ""
        ).strip()
        if not ticket:
            raise web.HTTPError(400, "Authentication Cancelled.")
        params: dict[str, object] = {
            "client_id": self.client_id,
            "code": ticket,
            "redirect_uri": self.get_callback_url(handler),
            "state": str(handler.get_argument("state", "") or "").strip(),
        }
        if getattr(self, "client_secret", ""):
            params["client_secret"] = self.client_secret
        extra_token_params = getattr(self, "token_params", None)
        if isinstance(extra_token_params, dict) and extra_token_params:
            params.update(extra_token_params)
        return params

    async def get_token_info(self, handler, params):
        if isinstance(params, dict) and params.get("_direct_access_token"):
            out: dict[str, object] = {
                "access_token": str(params["_direct_access_token"]).strip(),
                "token_type": str(params.get("token_type") or "bearer").strip() or "bearer",
            }
            if "expires" in params:
                out["expires"] = params["expires"]
            return out

        from tornado.httpclient import AsyncHTTPClient, HTTPRequest

        clean_params = {
            str(k): str(v)
            for k, v in (params or {}).items()
            if not str(k).startswith("_") and v is not None
        }
        headers_fn = getattr(self, "build_token_info_request_headers", None)
        base_headers = dict(headers_fn()) if callable(headers_fn) else {}
        base_headers.setdefault("User-Agent", "JupyterHub")
        base_headers["Accept"] = "application/json, text/plain, */*"

        method_pref = str(getattr(self, "token_request_method", "auto") or "auto").strip().lower()
        validate_cert = bool(getattr(self, "validate_server_cert", True))
        client = AsyncHTTPClient()

        async def _send(method: str):
            if method == "GET":
                sep = "&" if "?" in self.token_url else "?"
                url = f"{self.token_url}{sep}{urllib.parse.urlencode(clean_params)}"
                req_hdrs = {k: v for k, v in base_headers.items() if k.lower() != "content-type"}
                req = HTTPRequest(
                    url,
                    method="GET",
                    headers=req_hdrs,
                    follow_redirects=False,
                    validate_cert=validate_cert,
                    request_timeout=12,
                )
            else:
                req_hdrs = dict(base_headers)
                req_hdrs["Content-Type"] = "application/x-www-form-urlencoded; charset=utf-8"
                req = HTTPRequest(
                    self.token_url,
                    method="POST",
                    headers=req_hdrs,
                    body=urllib.parse.urlencode(clean_params).encode("utf-8"),
                    follow_redirects=False,
                    validate_cert=validate_cert,
                    request_timeout=12,
                )
            try:
                return await client.fetch(req, raise_error=False)
            except Exception as exc:
                raise web.HTTPError(502, "无法连接统一身份认证中心（accessToken 请求异常）") from exc

        if method_pref == "get":
            resp = await _send("GET")
        elif method_pref == "post":
            resp = await _send("POST")
        else:
            resp = await _send("POST")
            if int(getattr(resp, "code", 0) or 0) == 405:
                resp = await _send("GET")

        return parse_isc_oauth_token_response(
            int(getattr(resp, "code", 500) or 500),
            dict(getattr(resp, "headers", {}) or {}),
            getattr(resp, "body", b"") or b"",
        )

    def build_userdata_request_headers(self, access_token, token_type):
        headers = {
            "Accept": "application/json, text/plain, */*",
            "User-Agent": "JupyterHub",
        }
        if getattr(self, "userdata_token_method", "url") != "url":
            tt = str(token_type or "Bearer").strip() or "Bearer"
            auth_type = "Bearer" if tt.lower() == "bearer" else tt
            headers["Authorization"] = f"{auth_type} {access_token}"
        return headers

    def user_info_to_username(self, user_info):
        name = str(
            user_info.get("iscAdCode")
            or user_info.get("iscUserSourceId")
            or user_info.get("username")
            or ""
        ).strip()
        if not name:
            raise web.HTTPError(500, f"ISC profile 缺有效账号字段（iscAdCode/iscUserSourceId/username）: {list(user_info.keys())}")
        return name

    async def token_to_user(self, token_info):
        safe_token_info = dict(token_info or {})
        if not safe_token_info.get("token_type"):
            safe_token_info["token_type"] = "bearer"
        raw_user_info = await super().token_to_user(safe_token_info)
        user_info = normalize_isc_oauth_profile(raw_user_info)
        name = self.user_info_to_username(user_info)
        if getattr(self, "jit_provision", True):
            await self._platform_jit_upsert(user_info)
        groups, enabled, platform_allowed, deny_reason = await self._platform_user_auth(name)
        _enforce_platform_access(groups, enabled, platform_allowed, deny_reason)
        user_info["groups"] = groups
        return user_info

    async def get_user_groups(self, auth_state: dict):
        state_key = getattr(self, "user_auth_state_key", "oauth_user")
        oauth_user = (auth_state or {}).get(state_key) or {}
        groups = oauth_user.get("groups") or []
        return {str(g) for g in groups if g}

    async def refresh_user(self, user, handler=None):
        groups, enabled, platform_allowed, _deny_reason = await self._platform_user_auth(user.name)
        if not enabled or not platform_allowed:
            return False
        return {"name": user.name, "groups": groups}

    async def _platform_jit_upsert(self, profile: dict) -> bool:
        return await _platform_jit_upsert_request(profile, logger=getattr(self, "log", None))

    async def _platform_user_auth(self, username: str) -> tuple[list, bool, bool, str]:
        return await _platform_user_auth_request(username)


# ============================================================================
# CAS 3.0 兼容模式：标准 Apereo CAS 3.0 认证器（DSH_ISC_MODE=cas_sso）
# ============================================================================

_CAS_NEXT_COOKIE = "dsh-cas-next"
_CAS_SERVICE_COOKIE = "dsh-cas-service"


class CasLoginHandler(_JHubBaseHandler):
    """302 跳转至重庆 ISC CAS 3.0 登录页，支持多标签页与受信任 Host 动态回调地址对齐。"""

    async def get(self):
        raw_next = _safe_next_url(self.get_argument("next", ""))
        if raw_next:
            self.set_secure_cookie(
                _CAS_NEXT_COOKIE,
                raw_next,
                expires_days=1,
                httponly=True,
                path="/hub",
            )
        cb_url = self.authenticator.resolve_callback_url(self)
        self.set_secure_cookie(
            _CAS_SERVICE_COOKIE,
            cb_url,
            expires_days=1,
            httponly=True,
            path="/hub",
        )
        target = build_cas_login_url(
            self.authenticator.cas_public_base_url or self.authenticator.cas_base_url,
            cb_url,
        )
        self.redirect(target)


class CasCallbackHandler(_JHubBaseHandler):
    """接收 CAS 3.0 `?ticket=ST-...` 回调，验票脱敏、JIT 落库、双层准入放行或渲染 403 中文页。"""

    async def get(self):
        ticket = str(self.get_argument("ticket", "") or "").strip()
        if not ticket:
            if self.current_user:
                self.redirect(f"/user/{self.current_user.name}/")
            else:
                self.redirect(self.authenticator.login_url(self.hub.base_url))
            return

        saved_service = ""
        try:
            raw_srv = self.get_secure_cookie(_CAS_SERVICE_COOKIE)
            if raw_srv:
                candidate = raw_srv.decode("utf-8", "replace").strip()
                if self.authenticator.is_trusted_callback_url(candidate):
                    saved_service = candidate
            self.clear_cookie(_CAS_SERVICE_COOKIE, path="/hub")
        except Exception:
            saved_service = ""
        service_url = saved_service or self.authenticator.resolve_callback_url(self)

        try:
            user = await self.login_user({"ticket": ticket, "service_url": service_url})
        except web.HTTPError as exc:
            if exc.status_code == 400:
                if self.current_user:
                    self.redirect(f"/user/{self.current_user.name}/")
                else:
                    self.redirect(self.authenticator.login_url(self.hub.base_url))
                return
            if exc.status_code == 403:
                await _render_403_access_denied(self, exc.log_message or "")
                return
            raise

        if user is None:
            await _render_403_access_denied(self, self.authenticator.custom_403_message)
            return

        saved_next = ""
        try:
            raw_cookie = self.get_secure_cookie(_CAS_NEXT_COOKIE)
            if raw_cookie:
                saved_next = _safe_next_url(raw_cookie.decode("utf-8", "replace"))
            self.clear_cookie(_CAS_NEXT_COOKIE, path="/hub")
        except Exception:
            saved_next = ""

        next_url = _normalize_next_url_for_user(saved_next, user.name) or f"/user/{user.name}/"
        schedule_eager_login_spawn(self, user)
        self.redirect(platform_session_bootstrap_url(next_url))


class IscCasAuthenticator(_JHubAuthenticator):
    """路线 A：标准 Apereo CAS 3.0 认证器（后端零接触用户口令，生产首选）。"""

    cas_base_url = _T_Unicode("", config=True)
    cas_public_base_url = _T_Unicode("", config=True)
    cas_callback_url = _T_Unicode("", config=True)
    trusted_hosts = _T_Unicode("", config=True)
    jit_provision = _T_Bool(True, config=True)
    auto_login = True
    manage_groups = True
    allow_all = True
    enable_auth_state = True

    def login_url(self, base_url):
        return _url_path_join(base_url, "cas_login")

    def get_handlers(self, app):
        return [
            (r"/cas_login", CasLoginHandler),
            (r"/cas_callback", CasCallbackHandler),
        ]

    def _trusted_host_set(self) -> set[str]:
        allowed: set[str] = set()
        default_cb = str(self.cas_callback_url or "").strip()
        if default_cb:
            p = urllib.parse.urlsplit(default_cb)
            if p.netloc:
                allowed.add(p.netloc.lower())
        raw_trusted = str(getattr(self, "trusted_hosts", "") or os.environ.get("DSH_TRUSTED_HOSTS", ""))
        for item in raw_trusted.split(","):
            tok = item.strip().lower()
            if not tok:
                continue
            if "://" in tok:
                tok = urllib.parse.urlsplit(tok).netloc.lower()
            if tok:
                allowed.add(tok)
        return allowed

    def is_trusted_callback_url(self, candidate_url: str) -> bool:
        raw = str(candidate_url or "").strip()
        if not raw:
            return False
        p = urllib.parse.urlsplit(raw)
        if p.scheme not in ("http", "https") or not p.netloc:
            return False
        if not p.path.endswith("/cas_callback"):
            return False
        allowed = self._trusted_host_set()
        netloc_l = p.netloc.lower()
        host_only = (p.hostname or "").lower()
        return netloc_l in allowed or (bool(host_only) and host_only in allowed)

    def resolve_callback_url(self, handler=None) -> str:
        default_cb = str(self.cas_callback_url or "").strip()
        if handler is None:
            return default_cb
        req = getattr(handler, "request", None)
        req_host = str(getattr(req, "host", "") or "").strip()
        if not req_host or any(ch in req_host for ch in ("/", "\\", "\r", "\n", " ", "@")):
            return default_cb
        allowed = self._trusted_host_set()
        host_l = req_host.lower()
        bare_host = host_l.split(":", 1)[0]
        if host_l not in allowed and bare_host not in allowed:
            return default_cb
        default_parts = urllib.parse.urlsplit(default_cb) if default_cb else None
        headers = getattr(req, "headers", None) or {}
        fwd_proto = str(headers.get("X-Forwarded-Proto", "") or "").split(",", 1)[0].strip().lower()
        scheme = (
            fwd_proto
            if fwd_proto in ("http", "https")
            else (
                default_parts.scheme
                if default_parts and default_parts.scheme in ("http", "https")
                else (str(getattr(req, "protocol", "http") or "http").lower())
            )
        )
        cb_path = (
            default_parts.path
            if default_parts and default_parts.path
            else "/hub/cas_callback"
        )
        return f"{scheme}://{req_host}{cb_path}"

    async def _validate_ticket(self, ticket: str, service_url: str = "") -> tuple[str, dict]:
        from tornado.httpclient import AsyncHTTPClient, HTTPRequest

        effective_service = (
            service_url
            if (service_url and self.is_trusted_callback_url(service_url))
            else self.cas_callback_url
        )
        val_url = build_cas_validate_url(self.cas_base_url, ticket, effective_service)
        try:
            resp = await AsyncHTTPClient().fetch(
                HTTPRequest(
                    val_url,
                    method="GET",
                    headers={"Accept": "application/xml, text/xml, */*"},
                    request_timeout=12,
                ),
                raise_error=False,
            )
        except Exception as exc:
            raise web.HTTPError(502, "无法连接统一身份认证中心（CAS 验票超时或网络异常）") from exc

        code = int(getattr(resp, "code", 500) or 500)
        body = (getattr(resp, "body", b"") or b"").decode("utf-8", "replace")
        if code == 500 and "未认证授权的服务" in body:
            raise web.HTTPError(
                500,
                "CAS 回调地址未在统一认证中心白名单注册（HTTP 500 未认证授权的服务），"
                "请联系 ISC 运维登记白名单或临时切换 DSH_ISC_MODE=cas_direct",
            )
        if code != 200:
            raise web.HTTPError(502, f"统一身份认证中心验票异常（HTTP {code}）")

        try:
            return parse_cas_validate_xml(body)
        except CasValidationError as exc:
            raise web.HTTPError(exc.status_code, str(exc)) from exc

    async def _platform_jit_upsert(self, profile: dict) -> bool:
        return await _platform_jit_upsert_request(profile, logger=getattr(self, "log", None))

    async def _platform_user_auth(self, username: str) -> tuple[list, bool, bool, str]:
        return await _platform_user_auth_request(username)

    async def authenticate(self, handler, data):
        payload = data or {}
        ticket = str(payload.get("ticket") or "").strip()
        service_url = str(payload.get("service_url") or "").strip()
        if not ticket:
            raise web.HTTPError(400, "缺少 CAS 票据（ticket）")
        if not service_url and handler is not None:
            service_url = self.resolve_callback_url(handler)

        username, clean_profile = await self._validate_ticket(ticket, service_url=service_url)
        if self.jit_provision:
            await self._platform_jit_upsert(clean_profile)

        groups, enabled, platform_allowed, deny_reason = await self._platform_user_auth(username)
        _enforce_platform_access(groups, enabled, platform_allowed, deny_reason)

        _clear_stale_platform_cookie(handler)
        await _emit_login_audit_async(username, getattr(self, "log", None))
        return {
            "name": username,
            "groups": groups,
            "auth_state": {"cas_profile": clean_profile},
        }

    async def refresh_user(self, user, handler=None):
        groups, enabled, platform_allowed, _deny_reason = await self._platform_user_auth(user.name)
        if not enabled or not platform_allowed:
            return False
        return {"name": user.name, "groups": groups}


# ============================================================================
# 路线 B：无白名单过渡 · 账号密码 CAS 表单直连认证器（DSH_ISC_MODE=cas_direct）
# ============================================================================


class _DirectLoginRateLimiter:
    """短窗防锁号限流器：按账号与来源 IP 分别统计失败次数，达阈值直接阻断不碰 ISC。"""

    def __init__(self, max_failures: int = 5, window_seconds: int = 300):
        self.max_failures = max(1, int(max_failures))
        self.window_seconds = max(10, int(window_seconds))
        self._user_fails: dict[str, deque[float]] = {}
        self._ip_fails: dict[str, deque[float]] = {}

    def _prune(self, bucket: deque[float], now: float) -> None:
        cutoff = now - self.window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.popleft()

    def is_blocked(self, username: str, client_ip: str = "", *, now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        u = str(username or "").strip().lower()
        ip = str(client_ip or "").strip()
        if u and u in self._user_fails:
            self._prune(self._user_fails[u], t)
            if len(self._user_fails[u]) >= self.max_failures:
                return True
        ip_limit = max(60, self.max_failures * 12)
        if ip and ip in self._ip_fails:
            self._prune(self._ip_fails[ip], t)
            if len(self._ip_fails[ip]) >= ip_limit:
                return True
        return False

    def record_failure(self, username: str, client_ip: str = "", *, now: float | None = None) -> None:
        t = time.monotonic() if now is None else now
        u = str(username or "").strip().lower()
        ip = str(client_ip or "").strip()
        if u:
            b = self._user_fails.setdefault(u, deque())
            self._prune(b, t)
            b.append(t)
        if ip:
            b = self._ip_fails.setdefault(ip, deque())
            self._prune(b, t)
            b.append(t)

    def reset_user(self, username: str) -> None:
        u = str(username or "").strip().lower()
        if u:
            self._user_fails.pop(u, None)


def _extract_client_ip(handler) -> str:
    """提取真实客户端来源 IP：ELB/反向代理透传 X-Forwarded-For 时取最左侧客户端 IP，否则回退 remote_ip。"""
    if handler is None:
        return ""
    req = getattr(handler, "request", None)
    if req is None:
        return ""
    headers = getattr(req, "headers", None)
    if headers is not None and hasattr(headers, "get"):
        xff = str(headers.get("X-Forwarded-For") or headers.get("x-forwarded-for") or "").strip()
        if xff:
            first_ip = xff.split(",", 1)[0].strip()
            if first_ip:
                return first_ip
    return str(getattr(req, "remote_ip", "") or "").strip()


class _CasMfaPendingStore:
    """短期内存 MFA 断点表（仅存无密码 CAS 预检状态，5 分钟过期，含 55 秒服务端发短信冷却与线程锁）。"""

    def __init__(self, ttl_seconds: int = 300, max_entries: int = 200, sms_cooldown_seconds: int = 55):
        import threading as _threading

        self.ttl_seconds = max(30, int(ttl_seconds))
        self.max_entries = max(16, int(max_entries))
        self.sms_cooldown_seconds = max(1, int(sms_cooldown_seconds))
        self._items: dict[str, dict] = {}
        self._lock = _threading.Lock()

    def _prune_unlocked(self, now: float) -> None:
        cutoff = now - self.ttl_seconds
        expired = [k for k, v in self._items.items() if v.get("created_at", 0.0) < cutoff]
        for k in expired:
            self._items.pop(k, None)
        while len(self._items) > self.max_entries:
            oldest = min(self._items.items(), key=lambda kv: kv[1].get("created_at", 0.0))[0]
            self._items.pop(oldest, None)

    def create(self, *, username: str, tel: str, login_ip: str, pending_state: dict) -> str:
        import secrets as _secrets

        now = time.monotonic()
        with self._lock:
            self._prune_unlocked(now)
            token = _secrets.token_urlsafe(24)
            self._items[token] = {
                "username": username,
                "tel": tel,
                "login_ip": login_ip,
                "pending_state": pending_state,
                "created_at": now,
                "last_sms_sent_at": 0.0,
                "sms_inflight": False,
            }
            return token

    def get(self, token: str) -> dict | None:
        tok = str(token or "").strip()
        if not tok:
            return None
        with self._lock:
            self._prune_unlocked(time.monotonic())
            return self._items.get(tok)

    def try_begin_sms_send(self, token: str) -> tuple[dict | None, int, bool]:
        """原子校验发短信冷却与并发重入；返回 `(state_snapshot, wait_seconds, inflight)`。"""
        tok = str(token or "").strip()
        if not tok:
            return None, 0, False
        now = time.monotonic()
        with self._lock:
            self._prune_unlocked(now)
            entry = self._items.get(tok)
            if not entry:
                return None, 0, False
            if entry.get("sms_inflight"):
                return entry, 1, True
            elapsed = now - float(entry.get("last_sms_sent_at") or 0.0)
            if entry.get("last_sms_sent_at", 0.0) > 0 and elapsed < self.sms_cooldown_seconds:
                wait = max(1, int(self.sms_cooldown_seconds - elapsed + 0.999))
                return entry, wait, False
            entry["sms_inflight"] = True
            snap = dict(entry["pending_state"])
            snap["cookies"] = list(entry["pending_state"].get("cookies") or [])
            return {"username": entry["username"], "pending_state": snap}, 0, False

    def finish_sms_send(self, token: str, *, cookies: list[dict] | None = None, mark_sent: bool = False) -> None:
        tok = str(token or "").strip()
        if not tok:
            return
        with self._lock:
            entry = self._items.get(tok)
            if not entry:
                return
            entry["sms_inflight"] = False
            if mark_sent:
                entry["last_sms_sent_at"] = time.monotonic()
            if cookies is not None:
                entry["pending_state"]["cookies"] = list(cookies)

    def snapshot_state(self, token: str) -> dict | None:
        tok = str(token or "").strip()
        if not tok:
            return None
        with self._lock:
            self._prune_unlocked(time.monotonic())
            entry = self._items.get(tok)
            if not entry:
                return None
            snap = dict(entry["pending_state"])
            snap["cookies"] = list(entry["pending_state"].get("cookies") or [])
            return {
                "username": entry["username"],
                "tel": entry["tel"],
                "login_ip": entry["login_ip"],
                "pending_state": snap,
            }

    def pop(self, token: str) -> dict | None:
        tok = str(token or "").strip()
        if not tok:
            return None
        with self._lock:
            self._prune_unlocked(time.monotonic())
            return self._items.pop(tok, None)


class CasDirectMfaSendHandler(_JHubBaseHandler):
    """POST /hub/isc_mfa_send：路线 B 触发 L-100514 后由用户主动点击下发短信验证码（服务端强制冷却与防滥用）。"""

    async def post(self):
        self.set_header("Content-Type", "application/json; charset=utf-8")
        mfa_token = str(self.get_body_argument("mfa_token", "") or "").strip()
        store = getattr(self.authenticator, "_mfa_store", None)
        limiter = getattr(self.authenticator, "_rate_limiter", None)
        client_ip = _extract_client_ip(self)
        if store is None:
            self.set_status(400)
            self.finish(_json.dumps({"ok": False, "error": "短信验证服务未启用"}, ensure_ascii=False))
            return
        entry, wait_sec, inflight = store.try_begin_sms_send(mfa_token)
        if not entry:
            self.set_status(400)
            self.finish(_json.dumps({"ok": False, "error": "短信验证会话已过期，请返回重新输入账号密码"}, ensure_ascii=False))
            return
        if inflight or wait_sec > 0:
            self.set_status(429)
            self.finish(
                _json.dumps(
                    {
                        "ok": False,
                        "rate_limited": True,
                        "error": f"请勿重复触发短信下发，请在 {wait_sec} 秒后再试",
                    },
                    ensure_ascii=False,
                )
            )
            return
        if limiter is not None and limiter.is_blocked(entry["username"], client_ip):
            store.finish_sms_send(mfa_token, mark_sent=False)
            self.set_status(429)
            self.finish(
                _json.dumps(
                    {
                        "ok": False,
                        "rate_limited": True,
                        "error": "该账号短时间内失败次数过多，已触发防锁号保护（5 分钟后再试）",
                    },
                    ensure_ascii=False,
                )
            )
            return
        pending_snap = entry["pending_state"]
        try:
            res = await asyncio.to_thread(cas_direct_send_sms, pending_snap)
            store.finish_sms_send(
                mfa_token,
                cookies=pending_snap.get("cookies"),
                mark_sent=bool(res.get("ok") or res.get("rate_limited")),
            )
            self.set_status(200 if res.get("ok") else (429 if res.get("rate_limited") else 400))
            self.finish(_json.dumps(res, ensure_ascii=False))
        except CasDirectError as exc:
            store.finish_sms_send(mfa_token, mark_sent=False)
            self.set_status(400)
            self.finish(_json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        except Exception:
            store.finish_sms_send(mfa_token, mark_sent=False)
            self.set_status(502)
            self.finish(_json.dumps({"ok": False, "error": "连接统一身份认证中心下发短信失败，请稍后重试"}, ensure_ascii=False))


class CasDirectLoginHandler(_JHubBaseHandler):
    """青衡风格 ISC 直连登录页（仅路线 B 过渡期启用；密码零落盘、支持 L-100514 原地短信二次认证）。"""

    async def _render_form(
        self,
        *,
        username: str = "",
        error: str = "",
        next_url: str = "",
        mfa_token: str = "",
        mfa_tel: str = "",
        mfa_login_ip: str = "",
    ):
        html = await self.render_template(
            "cas_login.html",
            username=username,
            login_error=error,
            next_url=_safe_next_url(next_url),
            product_name=_product_brand_name(),
            login_notice=os.environ.get("DSH_LOGIN_NOTICE", ""),
            mfa_mode=bool(mfa_token),
            mfa_token=mfa_token,
            mfa_tel=mfa_tel,
            mfa_login_ip=mfa_login_ip,
        )
        self.finish(html)

    async def get(self):
        if self.current_user:
            nxt = _normalize_next_url_for_user(
                _safe_next_url(self.get_argument("next", "")), self.current_user.name
            )
            self.redirect(nxt or f"/user/{self.current_user.name}/")
            return
        await self._render_form(next_url=self.get_argument("next", ""))

    async def post(self):
        username = str(self.get_body_argument("username", "") or "").strip()
        password = str(self.get_body_argument("password", "") or "")
        mfa_token = str(self.get_body_argument("mfa_token", "") or "").strip()
        sms_code = str(self.get_body_argument("sms_code", "") or "").strip()
        raw_next = _safe_next_url(
            self.get_body_argument("next", "") or self.get_argument("next", "")
        )
        if mfa_token:
            store = getattr(self.authenticator, "_mfa_store", None)
            entry = store.get(mfa_token) if store is not None else None
            if not entry:
                self.set_status(400)
                await self._render_form(
                    username=username,
                    error="短信验证会话已过期，请重新输入账号与口令",
                    next_url=raw_next,
                )
                return
            if not sms_code or not password:
                self.set_status(400)
                await self._render_form(
                    username=entry["username"],
                    error="请输入手机收到的短信验证码并确认登录口令",
                    next_url=raw_next,
                    mfa_token=mfa_token,
                    mfa_tel=entry.get("tel", ""),
                    mfa_login_ip=entry.get("login_ip", ""),
                )
                return
        elif not username or not password:
            self.set_status(400)
            await self._render_form(
                username=username,
                error="请输入 ISC 域账号与登录口令",
                next_url=raw_next,
            )
            return

        try:
            user = await self.login_user(
                {
                    "username": username,
                    "password": password,
                    "mfa_token": mfa_token,
                    "sms_code": sms_code,
                }
            )
        except CasMfaRequiredError as mfa_exc:
            store = getattr(self.authenticator, "_mfa_store", None)
            tok = (
                store.create(
                    username=username,
                    tel=mfa_exc.tel,
                    login_ip=mfa_exc.login_ip,
                    pending_state=mfa_exc.pending_state,
                )
                if store is not None
                else ""
            )
            self.set_status(200)
            await self._render_form(
                username=username,
                next_url=raw_next,
                mfa_token=tok,
                mfa_tel=mfa_exc.tel,
                mfa_login_ip=mfa_exc.login_ip,
            )
            return
        except web.HTTPError as exc:
            if exc.status_code == 403:
                await _render_403_access_denied(self, exc.log_message or "")
                return
            self.set_status(exc.status_code if exc.status_code in (400, 401, 429) else 401)
            store = getattr(self.authenticator, "_mfa_store", None)
            still_entry = store.get(mfa_token) if (mfa_token and store is not None) else None
            await self._render_form(
                username=(still_entry["username"] if still_entry else username),
                error=exc.log_message or "ISC 登录未通过，请核对后重试",
                next_url=raw_next,
                mfa_token=(mfa_token if still_entry else ""),
                mfa_tel=(still_entry.get("tel", "") if still_entry else ""),
                mfa_login_ip=(still_entry.get("login_ip", "") if still_entry else ""),
            )
            return
        finally:
            password = ""

        if user is None:
            self.set_status(401)
            await self._render_form(
                username=username,
                error="ISC 登录未通过，请核对账号与口令",
                next_url=raw_next,
            )
            return

        next_url = _normalize_next_url_for_user(raw_next, user.name) or f"/user/{user.name}/"
        schedule_eager_login_spawn(self, user)
        self.redirect(platform_session_bootstrap_url(next_url))


class IscCasDirectAuthenticator(_JHubAuthenticator):
    """路线 B：CAS 账号密码表单直连认证器（无白名单过渡专用；口令仅瞬时内存按前端规则加密提交，支持 L-100514 原地短信二次认证）。"""

    cas_base_url = _T_Unicode("", config=True)
    verify_service = _T_Unicode("", config=True)
    jit_provision = _T_Bool(True, config=True)
    rate_limit_max_failures = _T_Int(5, config=True)
    rate_limit_window_seconds = _T_Int(300, config=True)
    auto_login = False
    manage_groups = True
    allow_all = True
    enable_auth_state = True

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._rate_limiter = _DirectLoginRateLimiter(
            max_failures=int(getattr(self, "rate_limit_max_failures", 5) or 5),
            window_seconds=int(getattr(self, "rate_limit_window_seconds", 300) or 300),
        )
        self._mfa_store = _CasMfaPendingStore(ttl_seconds=300, max_entries=200)

    def get_handlers(self, app):
        return [
            (r"/login", CasDirectLoginHandler),
            (r"/isc_mfa_send", CasDirectMfaSendHandler),
        ]

    async def _run_cas_direct(self, username: str, password: str) -> tuple[str, dict]:
        return await asyncio.to_thread(
            authenticate_cas_direct,
            self.cas_base_url,
            self.verify_service,
            username,
            password,
        )

    async def _run_cas_direct_mfa(self, pending_state: dict, password: str, sms_code: str) -> tuple[str, dict]:
        return await asyncio.to_thread(
            cas_direct_verify_sms_and_login,
            pending_state,
            password,
            sms_code,
        )

    async def _platform_jit_upsert(self, profile: dict) -> bool:
        return await _platform_jit_upsert_request(profile, logger=getattr(self, "log", None))

    async def _platform_user_auth(self, username: str) -> tuple[list, bool, bool, str]:
        return await _platform_user_auth_request(username)

    async def authenticate(self, handler, data):
        payload = data or {}
        username = str(payload.get("username") or "").strip()
        password = str(payload.get("password") or "")
        mfa_token = str(payload.get("mfa_token") or "").strip()
        sms_code = str(payload.get("sms_code") or "").strip()
        client_ip = _extract_client_ip(handler)

        if mfa_token:
            entry = self._mfa_store.snapshot_state(mfa_token)
            if not entry:
                raise web.HTTPError(400, "短信二次认证会话已失效，请重新登录")
            username = str(entry.get("username") or username).strip()
            if not password or not sms_code:
                raise web.HTTPError(400, "请输入短信验证码并确认登录口令")
            if self._rate_limiter.is_blocked(username, client_ip):
                raise web.HTTPError(
                    429,
                    "该账号短时间内登录失败次数过多，已触发防锁号保护（5 分钟后再试）",
                )
            try:
                resolved_user, clean_profile = await self._run_cas_direct_mfa(
                    entry["pending_state"], password, sms_code
                )
            except CasDirectError as exc:
                self._rate_limiter.record_failure(username, client_ip)
                if exc.code != "MFA_VERIFY_FAILED":
                    self._mfa_store.pop(mfa_token)
                raise web.HTTPError(401, str(exc)) from exc
            finally:
                password = ""
            self._mfa_store.pop(mfa_token)
        else:
            if not username or not password:
                raise web.HTTPError(400, "请输入 ISC 域账号与登录口令")

            if self._rate_limiter.is_blocked(username, client_ip):
                raise web.HTTPError(
                    429,
                    "该账号短时间内登录失败次数过多，已触发防锁号保护（5 分钟后再试）",
                )

            try:
                resolved_user, clean_profile = await self._run_cas_direct(username, password)
            except CasMfaRequiredError:
                raise
            except CasDirectError as exc:
                self._rate_limiter.record_failure(username, client_ip)
                raise web.HTTPError(401, str(exc)) from exc
            finally:
                password = ""

        self._rate_limiter.reset_user(username)
        self._rate_limiter.reset_user(resolved_user)

        if self.jit_provision:
            await self._platform_jit_upsert(clean_profile)

        groups, enabled, platform_allowed, deny_reason = await self._platform_user_auth(
            resolved_user
        )
        _enforce_platform_access(groups, enabled, platform_allowed, deny_reason)

        _clear_stale_platform_cookie(handler)
        await _emit_login_audit_async(resolved_user, getattr(self, "log", None))
        return {
            "name": resolved_user,
            "groups": groups,
            "auth_state": {"cas_profile": clean_profile},
        }

    async def refresh_user(self, user, handler=None):
        groups, enabled, platform_allowed, _deny_reason = await self._platform_user_auth(user.name)
        if not enabled or not platform_allowed:
            return False
        return {"name": user.name, "groups": groups}
