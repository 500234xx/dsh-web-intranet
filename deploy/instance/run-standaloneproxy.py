#!/usr/bin/env python3
"""实例单用户安全反代启动器（基于 jupyter-server-proxy StandaloneProxyServer）。

解决两类生产断流隐患且不削弱任何 CSRF / 会话隔离边界：
1. 持久化个人容器签名密钥（/home/dsh/.dsh/.proxy-cookie-secret，0600），
   避免容器重启后浏览器存量标签页全部签名失效触发并发 OAuth 风暴；
2. 将 HubOAuth.cache_max_age 提升至 600s，并在 /oauth_callback 严格校验当前请求对应
   state Cookie 后仅清理已消费的单个 state Cookie（不调用 clear_oauth_state_cookies 全清），
   彻底消除页面首屏多请求并发续期引发的 `403 oauth state does not match`。
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets
from pathlib import Path


def _load_or_create_cookie_secret() -> bytes:
    persist_dir = os.environ.get("DSH_PERSIST_STATE_DIR", "").strip()
    dsh_home = Path(persist_dir) if persist_dir else Path(os.environ.get("DSH_HOME") or "/home/dsh/.dsh")
    secret_file = dsh_home / ".proxy-cookie-secret"
    try:
        if secret_file.is_file():
            raw = secret_file.read_bytes()
            if len(raw) >= 32:
                return raw[:32]
        dsh_home.mkdir(parents=True, exist_ok=True)
        fresh = os.urandom(32)
        tmp_file = secret_file.with_suffix(".tmp")
        fd = os.open(
            str(tmp_file),
            os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0),
            0o600,
        )
        try:
            os.write(fd, fresh)
        finally:
            os.close(fd)
        os.replace(str(tmp_file), str(secret_file))
        os.chmod(str(secret_file), 0o600)
        return fresh
    except OSError:
        return os.urandom(32)


def _install_concurrent_safe_state_cookies(hub_auth) -> None:
    """确保冷加载首屏多请求并发触发 OAuth 时每次签发独立随机后缀 state Cookie，杜绝同名互相覆盖。"""
    if hub_auth is None or getattr(hub_auth, "_dsh_concurrent_state_patched", False):
        return
    orig_set_state_cookie = getattr(hub_auth, "set_state_cookie", None)
    if not callable(orig_set_state_cookie):
        return

    def _set_unique_state_cookie(handler, next_url=None):
        prefix = f"{hub_auth.state_cookie_name}-"
        req_cookies = getattr(getattr(handler, "request", None), "cookies", None)
        if req_cookies:
            suffixed = [k for k in list(req_cookies.keys()) if k.startswith(prefix)]
            if len(suffixed) > 12:
                for stale_name in suffixed[:-12]:
                    hub_auth._clear_cookie(handler, stale_name, path=hub_auth.cookie_path)

        gen_state = getattr(hub_auth, "generate_state", None)
        set_secure_cookie_fn = getattr(handler, "set_secure_cookie", None)
        if callable(gen_state) and callable(set_secure_cookie_fn):
            suffix = secrets.token_urlsafe(9).replace("-", "").replace("_", "")[:12] or secrets.token_hex(6)
            cookie_name = f"{hub_auth.state_cookie_name}-{suffix}"
            state_id = gen_state(next_url, cookie_name=cookie_name)
            kwargs: dict[str, object] = {
                "path": hub_auth.cookie_path,
                "httponly": True,
                "max_age": 600,
            }
            public_url = (os.getenv("JUPYTERHUB_PUBLIC_URL") or "").strip().lower()
            req = getattr(handler, "request", None)
            xfp = (req.headers.get("X-Forwarded-Proto") if req is not None and getattr(req, "headers", None) else "") or ""
            req_proto = str(xfp.split(",")[0].strip() or getattr(req, "protocol", "") or "").lower()
            if public_url:
                if public_url.startswith("https://"):
                    kwargs["secure"] = True
            elif req_proto == "https":
                kwargs["secure"] = True
            no_override_keys = set(kwargs.keys()) | {"expires_days", "expires"}
            for key, value in (getattr(hub_auth, "cookie_options", None) or {}).items():
                if str(key).lower() not in no_override_keys:
                    kwargs[key] = value
            set_secure_cookie_fn(cookie_name, state_id, **kwargs)
            return state_id

        return orig_set_state_cookie(handler, next_url=next_url)

    hub_auth.set_state_cookie = _set_unique_state_cookie
    hub_auth._dsh_concurrent_state_patched = True


def _safe_local_redirect_url(raw_next: str | None, fallback: str) -> str:
    val = (raw_next or "").strip()
    if val and val.startswith("/") and not val.startswith("//") and "\r" not in val and "\n" not in val:
        return val
    return fallback


def _build_server_class():
    from jupyterhub.services.auth import HubOAuthenticated, HubOAuthCallbackHandler
    from jupyter_server_proxy.standalone.app import StandaloneProxyServer
    from tornado import web
    from tornado.log import app_log
    from tornado.web import HTTPError, RedirectHandler

    _inflight_auth_futures: set[asyncio.Future] = set()

    class ResilientHubOAuthCallbackHandler(HubOAuthCallbackHandler):
        """严格验证当前 state 签名 Cookie，仅在匹配或会话已建立时清除当前单条 Cookie，保护并发在途 state。"""

        def _resolve_authenticated_user(self):
            try:
                get_user_fn = getattr(self.hub_auth, "get_user", None)
                if callable(get_user_fn):
                    user = get_user_fn(self)
                    if user:
                        return user
            except Exception:
                pass
            return self.current_user

        async def get(self):
            error = self.get_argument("error", False)
            if error:
                msg = self.get_argument("error_description", error)
                raise HTTPError(400, f"Error in oauth: {msg}")

            code = self.get_argument("code", False)
            if not code:
                raise HTTPError(400, "OAuth callback made without a token")

            arg_state = self.get_argument("state", None)
            if arg_state is None:
                raise HTTPError(400, "OAuth state is missing. Try logging in again.")

            cookie_name = self.hub_auth.get_state_cookie_name(arg_state)
            raw_cookie_state = self.get_secure_cookie(cookie_name)
            cookie_state = (
                raw_cookie_state.decode("ascii", "replace")
                if isinstance(raw_cookie_state, bytes)
                else raw_cookie_state
            )

            if cookie_state != arg_state:
                if _inflight_auth_futures:
                    await asyncio.wait(list(_inflight_auth_futures), timeout=2.5)
                if self._resolve_authenticated_user():
                    app_log.info("OAuth state already superseded by authenticated session; redirecting.")
                    if cookie_name != self.hub_auth.state_cookie_name:
                        self.hub_auth._clear_cookie(self, cookie_name, path=self.hub_auth.cookie_path)
                    next_url = _safe_local_redirect_url(
                        self.hub_auth.get_next_url(arg_state),
                        self.hub_auth.base_url,
                    )
                    self.redirect(next_url)
                    return

                app_log.warning(
                    "oauth state argument %r != cookie %s=%r",
                    arg_state,
                    cookie_name,
                    cookie_state,
                )
                raise HTTPError(403, "oauth state does not match. Try logging in again.")

            # 仅在 arg_state == cookie_state 校验通过后清除当前单条 state Cookie，绝不提前误删并发回调的同名 Cookie
            next_url = _safe_local_redirect_url(
                self.hub_auth.get_next_url(cookie_state),
                self.hub_auth.base_url,
            )
            self.hub_auth._clear_cookie(self, cookie_name, path=self.hub_auth.cookie_path)
            clear_state_fn = getattr(self.hub_auth, "clear_oauth_state", None)
            if callable(clear_state_fn):
                clear_state_fn(cookie_state)

            loop = asyncio.get_running_loop()
            done_fut = loop.create_future()
            _inflight_auth_futures.add(done_fut)
            try:
                token = await self.hub_auth.token_for_code(code, sync=False)
                session_id = self.hub_auth.get_session_id(self)
                user_model = await self.hub_auth.user_for_token(
                    token, session_id=session_id, sync=False
                )
                if user_model is None:
                    raise HTTPError(500, "oauth callback failed to identify a user")

                app_log.info("Logged-in user %s", user_model["name"])
                self.hub_auth.set_cookie(self, token)
                self.redirect(next_url)
            finally:
                if not done_fut.done():
                    done_fut.set_result(True)
                _inflight_auth_futures.discard(done_fut)

    class StaticManifestHandler(web.RequestHandler):
        """静态直出无敏感信息的 Web Manifest，避免浏览器匿名拉取触发 OAuth/CORS 报错。"""

        @classmethod
        def _body(cls) -> str:
            import json as _json
            prod = (os.environ.get("DSH_PRODUCT_NAME") or "渝电小信").strip() or "渝电小信"
            return (
                _json.dumps(
                    {
                        "name": prod,
                        "short_name": prod,
                        "display": "standalone",
                        "background_color": "#ffffff",
                        "theme_color": "#006B5B",
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )

        def get(self):
            self.set_header("Content-Type", "application/manifest+json; charset=utf-8")
            self.set_header("Cache-Control", "public, max-age=86400")
            self.write(self._body())

        def head(self):
            self.set_header("Content-Type", "application/manifest+json; charset=utf-8")
            self.set_header("Cache-Control", "public, max-age=86400")

    class HubVisitorProbeHandler(HubOAuthenticated, web.RequestHandler):
        """仅向容器内本机 front-proxy 提供当前 Hub OAuth 访客真实身份，辅助跨实例只读巡检核验。"""

        def check_xsrf_cookie(self):
            return None

        def get(self):
            remote_ip = (self.request.remote_ip or "").strip()
            if remote_ip not in ("127.0.0.1", "::1", "localhost"):
                raise HTTPError(403, "local probe only")
            user = self.get_current_user()
            if not user or not isinstance(user, dict):
                self.set_status(401)
                self.set_header("Content-Type", "application/json; charset=utf-8")
                self.finish({"authenticated": False})
                return
            self.set_header("Content-Type", "application/json; charset=utf-8")
            self.finish(
                {
                    "authenticated": True,
                    "username": str(user.get("name") or ""),
                    "admin": bool(user.get("admin")),
                    "roles": list(user.get("roles") or []),
                    "groups": list(user.get("groups") or []),
                }
            )

    class DshStandaloneProxyServer(StandaloneProxyServer):
        def create_app(self) -> web.Application:
            settings = dict(
                debug=self.log_level == logging.DEBUG,
                base_url=self.base_url,
                hub_user=os.environ.get("JUPYTERHUB_USER", ""),
                hub_group=os.environ.get("JUPYTERHUB_GROUP", ""),
                cookie_secret=_load_or_create_cookie_secret(),
                cookie_max_age_days=7,
                websocket_max_message_size=self.websocket_max_message_size or (100 * 1024 * 1024),
                websocket_ping_interval=30,
                websocket_ping_timeout=25,
            )

            proxy_handler, proxy_kwargs = self.make_proxy_handler()
            hub_auth_cls = getattr(proxy_handler, "hub_auth_class", None) or getattr(
                HubOAuthenticated, "hub_auth_class", None
            )
            if hub_auth_cls is not None and hasattr(hub_auth_cls, "instance"):
                hub_auth = hub_auth_cls.instance(config=self.config)
                hub_auth.cache_max_age = 600
                _install_concurrent_safe_state_cookies(hub_auth)

            base_url = re.escape(self.base_url)
            return web.Application(
                [
                    (f"^{base_url}$", RedirectHandler, dict(url=f"{base_url}/")),
                    (f"^{base_url}/manifest\\.webmanifest$", StaticManifestHandler),
                    (f"^{base_url}/__dsh_hub_visitor__$", HubVisitorProbeHandler),
                    (f"^{base_url}/oauth_callback", ResilientHubOAuthCallbackHandler),
                    (f"^{base_url}/(.*)", proxy_handler, proxy_kwargs),
                ],
                **settings,
            )

    return DshStandaloneProxyServer


def main() -> None:
    server_cls = _build_server_class()
    server_cls.launch_instance()


if __name__ == "__main__":
    main()
