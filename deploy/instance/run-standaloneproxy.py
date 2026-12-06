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

import logging
import os
import re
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


def _build_server_class():
    from jupyterhub.services.auth import HubOAuthenticated, HubOAuthCallbackHandler
    from jupyter_server_proxy.standalone.app import StandaloneProxyServer
    from tornado import web
    from tornado.log import app_log
    from tornado.web import HTTPError, RedirectHandler

    class ResilientHubOAuthCallbackHandler(HubOAuthCallbackHandler):
        """严格验证当前 state 签名 Cookie，仅清除当前已消费项，保护并发请求在途 state。"""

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
            cookie_state = self.get_secure_cookie(cookie_name)
            if cookie_state:
                self.hub_auth._clear_cookie(self, cookie_name, path=self.hub_auth.cookie_path)
            else:
                if self.current_user:
                    app_log.info("OAuth state already superseded by authenticated session; redirecting.")
                    self.hub_auth._clear_cookie(self, cookie_name, path=self.hub_auth.cookie_path)
                    next_url = self.hub_auth.get_next_url(arg_state)
                    self.redirect(next_url or self.hub_auth.base_url)
                    return

            if isinstance(cookie_state, bytes):
                cookie_state = cookie_state.decode("ascii", "replace")

            if arg_state != cookie_state:
                app_log.warning(
                    "oauth state argument %r != cookie %s=%r",
                    arg_state,
                    cookie_name,
                    cookie_state,
                )
                raise HTTPError(403, "oauth state does not match. Try logging in again.")

            next_url = self.hub_auth.get_next_url(cookie_state)
            self.hub_auth.clear_oauth_state(cookie_state)

            token = await self.hub_auth.token_for_code(code, sync=False)
            session_id = self.hub_auth.get_session_id(self)
            user_model = await self.hub_auth.user_for_token(
                token, session_id=session_id, sync=False
            )
            if user_model is None:
                raise HTTPError(500, "oauth callback failed to identify a user")

            app_log.info("Logged-in user %s", user_model["name"])
            self.hub_auth.set_cookie(self, token)
            self.redirect(next_url or self.hub_auth.base_url)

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
            hub_auth_cls = getattr(proxy_handler, "hub_auth_class", None)
            if hub_auth_cls is not None and hasattr(hub_auth_cls, "instance"):
                hub_auth = hub_auth_cls.instance(config=self.config)
                hub_auth.cache_max_age = 600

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
