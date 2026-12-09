"""内网本地认证：JupyterHub 的可替换身份层。

当前实现 = 用户名 + 加盐哈希密码（NativeAuthenticator），账号由管理员创建。
以后对接门户登录时，整体替换这一层：把 jupyterhub_config.py 里的
`c.JupyterHub.authenticator_class` 换成门户对应的 Authenticator，并保证它返回的
用户名与这里的用户名一致——用户数据卷按用户名命名（dsh-web-<用户名>），用户名
不变则数据不用迁移。详见 docs/deployment.md 的"换成门户登录"一节。
"""

import asyncio
import os
from pathlib import Path
import sys

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from isc_auth import is_spawner_idle_for_eager_spawn, schedule_eager_login_spawn  # noqa: F401

import bcrypt
from nativeauthenticator import NativeAuthenticator
from nativeauthenticator.handlers import (
    LocalBase,
    ToggleAuthorizationHandler,
    admin_users_scope,
)
from jupyterhub import orm
from jupyterhub.orm import new_token
from jupyterhub.scopes import needs_scope
from nativeauthenticator.orm import UserInfo


# jupyterhub_config 在登录成功后挂上审计回调。未挂上时登录照常。
AUDIT_HOOK = None


class IntranetAuthenticator(NativeAuthenticator):
    """本地用户名密码认证，启动时把部署配置里的第一个管理员建出来。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap_admin()
        self._strip_builtin_admin_role()

    async def authenticate(self, handler, data):
        username = await super().authenticate(handler, data)
        if username and handler is not None:
            try:
                handler.clear_cookie("dsh-platform-session", path="/")
                handler.clear_cookie("dsh-platform-oauth", path="/")
            except Exception:
                pass
        if username:
            actor = username if isinstance(username, str) else getattr(username, "name", "")
            if actor and AUDIT_HOOK:
                def _run_login_audit() -> None:
                    try:
                        AUDIT_HOOK("login", actor)
                    except Exception:
                        self.log.warning("登录审计失败", exc_info=True)

                await asyncio.to_thread(_run_login_audit)
            if actor and handler is not None:
                schedule_eager_login_spawn(handler, actor, delay_sec=0.05)
        return username

    def _strip_builtin_admin_role(self):
        """剥离 JupyterHub 内置 admin 角色与 users.admin 标志位，统一收敛至受控
        platform-admin 角色与分组（跨实例访问由实例 front-proxy 强制施加只读护栏并记审计）。"""
        role = orm.Role.find(self.db, "admin")
        holders = []
        if role is not None:
            holders = [u for u in self.db.query(orm.User).all() if role in u.roles]
            for user in holders:
                user.roles.remove(role)
        # users.admin=True 的账号会在每次启动时被重新授回内置 admin 角色，标志位清零
        flagged = [u for u in self.db.query(orm.User).all() if u.admin]
        for user in flagged:
            user.admin = False

        # 确保 platform-admin 组存在，供 /ops 动态增删本地管理员时实时同步 Hub 组成员关系
        adm_group = orm.Group.find(self.db, name="platform-admin")
        created_grp = False
        if adm_group is None:
            adm_group = orm.Group(name="platform-admin")
            self.db.add(adm_group)
            created_grp = True
        admin_name = (os.environ.get("DSH_ADMIN_USER") or "").strip()
        if admin_name:
            adm_orm = orm.User.find(self.db, name=admin_name)
            if adm_orm is not None and adm_orm not in adm_group.users:
                adm_group.users.append(adm_orm)
                created_grp = True

        if holders or flagged or created_grp:
            self.db.commit()
            if holders:
                self.log.info(
                    "已撤销 %d 个账号的内置 admin 角色（统一收敛至 platform-admin）：%s",
                    len(holders),
                    ", ".join(u.name for u in holders),
                )

    def _create_authorized(self, username, password):
        """建一个立即可用的账号；create_user 在 enable_signup=False 时
        直接拒绝，临时放开建号再恢复。"""
        previous = self.enable_signup
        self.enable_signup = True
        try:
            user_info = self.create_user(username, password)
        finally:
            self.enable_signup = previous
        if user_info is not None and not user_info.is_authorized:
            user_info.is_authorized = True
            self.db.commit()
        return user_info

    def create_managed_user(self, username, password, confirm):
        """管理员建号（管理页表单调用）。返回 (message, alert)。"""
        username = username.strip()
        if password != confirm:
            return "两次输入的密码不一致", "alert-danger"
        if self._create_authorized(username, password) is None:
            minimum = self.minimum_password_length
            return (
                f"建号失败：用户名已存在、含空格/逗号/斜杠，"
                f"或密码不足 {minimum} 位",
                "alert-danger",
            )
        self.log.info("管理员已创建账号 %s", username)
        return f"已创建用户 {username}", "alert-success"

    def _bootstrap_admin(self):
        admin = os.environ.get("DSH_ADMIN_USER")
        password = os.environ.get("DSH_ADMIN_PASSWORD")
        if not admin or not password:
            self.log.warning(
                "DSH_ADMIN_USER / DSH_ADMIN_PASSWORD 未设置：没有管理员账号，"
                "平台将无法登录"
            )
            return
        existing = self.get_user(admin)
        if existing is not None:
            # env 是初始管理员口令的权威来源：口令变了就重哈希同步，
            # 只验存在性会在换口令/换部署时把旧口令留成死锁
            if not existing.is_valid_password(password):
                existing.password = bcrypt.hashpw(
                    password.encode(), bcrypt.gensalt())
                existing.is_authorized = True
                self.db.commit()
                self.log.info("已同步初始管理员 %s 的口令", admin)
            return
        if self._create_authorized(admin, password) is not None:
            self.log.info("已创建初始管理员账号 %s", admin)
        else:
            self.log.error("初始管理员账号创建失败：%s", admin)

    def get_handlers(self, app):
        handlers = []
        for regex, cls in super().get_handlers(app):
            # 停用要同时停实例、吊销会话：换成带收尾动作的版本
            if cls is ToggleAuthorizationHandler:
                cls = AdminToggleAuthorizationHandler
            handlers.append((regex, cls))
        handlers.append((r"/create-user", AdminCreateUserHandler))
        # 平台后端（P2）查"用户存在且未被停用"用的只读名单
        handlers.append((r"/api-ext/users", UsersInfoApiHandler))
        return handlers


class AdminCreateUserHandler(LocalBase):
    """POST /hub/create-user：管理员建号，表单在 authorization-area.html。"""

    @admin_users_scope
    async def post(self):
        username = self.get_body_argument("username", "")
        password = self.get_body_argument("password", strip=False)
        confirm = self.get_body_argument("password_confirm", strip=False)
        message, alert = self.authenticator.create_managed_user(
            username, password, confirm
        )
        if alert == "alert-success":
            self.redirect(self.hub.base_url + "authorize#" + username.strip())
            return
        html = await self.render_template(
            "authorization-area.html",
            ask_email=self.authenticator.ask_email_on_signup,
            users=self.db.query(UserInfo).all(),
            create_message=message,
            create_alert=alert,
        )
        self.finish(html)


class AdminToggleAuthorizationHandler(LocalBase):
    """POST /hub/authorize/<用户>：翻转授权状态。

    停用不是只改标志位——要求"已登录立刻失效、实例立刻停止"，所以
    用户被停用后要停掉 spawner、轮换 cookie_id（浏览器登录态就是
    这个值，换掉所有已发 cookie 全部作废）并删掉 api_tokens。
    管理员的授权不翻转，防止把自己锁在门外。
    用 POST+xsrf 而不是 NativeAuthenticator 自带的 GET：停用是有
    副作用的破坏性动作，GET 可能被预取/csrf 触发。
    """

    @admin_users_scope
    async def post(self, slug):
        # 授权状态记的是 UserInfo；orm.User 只用于管理员角色判断和
        # 停实例/会话。只有 orm.User 没有 UserInfo（API/Add Users 建
        # 的号）没有可翻转的授权记录——404，不拿 orm.User 兜底。
        user_info = self.authenticator.get_user(slug)
        if user_info is None:
            self.send_error(404)
            return
        # 后续统一用归一化用户名（get_user 归一化，URL slug 可能不标准）
        name = user_info.username
        orm_user = self.db.query(orm.User).filter_by(name=name).first()
        if orm_user is not None and any(
            r.name == "platform-admin" for r in orm_user.roles
        ):
            # 管理员不可被停用（防止把自己锁在门外）
            self.set_status(403)
            self.finish("管理员账号不可停用")
            return
        UserInfo.change_authorization(self.db, name)
        user_info = self.authenticator.get_user(name)
        # 未登录过的用户没有 spawner/cookie/token 可清，只翻授权标志
        if user_info is not None and not user_info.is_authorized:
            user = self.users.get(name)
            if user is not None:
                await user.stop()
                user.orm_user.cookie_id = new_token()
                for token in list(user.orm_user.api_tokens):
                    self.db.delete(token)
                self.db.commit()
        self.redirect(self.hub.base_url + "authorize#" + name)


class UsersInfoApiHandler(LocalBase):
    """GET/POST /hub/api-ext/users：本地认证账号的授权状态查询与服务令牌口令同步。

    JupyterHub 自带的 /api/users 只含建过 orm.User 的人，也没有
    is_authorized；平台后端判断"停用用户不能再选角色"及 /ops 一步建号设密走此接口。
    调用方是平台 service 的 api_token——页面级 handler 默认只认
    cookie，这里显式开 token 认证并在 token 鉴权时豁免浏览器 _xsrf 校验。
    """

    _accept_token_auth = True

    def check_xsrf_cookie(self):
        if self.get_auth_token():
            return
        super().check_xsrf_cookie()

    @needs_scope("read:users")
    def get(self):
        rows = self.db.query(UserInfo).all()
        self.finish(
            {
                "users": [
                    {
                        "username": r.username,
                        "authorized": bool(r.is_authorized),
                    }
                    for r in rows
                ]
            }
        )

    @needs_scope("admin:users")
    def post(self):
        import json as _json

        try:
            body = _json.loads(self.request.body.decode("utf-8") or "{}")
        except Exception:
            self.set_status(400)
            self.finish({"error": "invalid json"})
            return
        if not isinstance(body, dict):
            self.set_status(400)
            self.finish({"error": "invalid json"})
            return
        username = str(body.get("username") or "").strip()
        raw_pwd = str(body.get("password") or "")
        body.pop("password", None)
        try:
            if not username:
                self.set_status(400)
                self.finish({"error": "username required"})
                return
            min_len = getattr(self.authenticator, "minimum_password_length", 8) or 8
            if raw_pwd and len(raw_pwd) < min_len:
                self.set_status(400)
                self.finish({"error": f"口令长度至少需要 {min_len} 位"})
                return
            existing = self.authenticator.get_user(username)
            want_auth = body.get("authorized")
            if existing is not None:
                if raw_pwd:
                    existing.password = bcrypt.hashpw(raw_pwd.encode("utf-8"), bcrypt.gensalt())
                if want_auth is not None:
                    orm_user = self.db.query(orm.User).filter_by(name=existing.username).first()
                    is_adm = orm_user is not None and any(
                        r.name == "platform-admin" for r in orm_user.roles
                    )
                    if not (is_adm and not bool(want_auth)):
                        existing.is_authorized = bool(want_auth)
                self.db.commit()
                self.finish(
                    {
                        "ok": True,
                        "username": existing.username,
                        "created": False,
                        "authorized": bool(existing.is_authorized),
                    }
                )
                return
            if not raw_pwd:
                self.set_status(400)
                self.finish({"error": "新建本地账号需提供初始登录口令"})
                return
            created_info = self.authenticator._create_authorized(username, raw_pwd)
            if created_info is None:
                self.set_status(400)
                self.finish({"error": f"建号失败：用户名包含非法字符或口令不足 {min_len} 位"})
                return
            if want_auth is False:
                created_info.is_authorized = False
                self.db.commit()
            self.finish(
                {
                    "ok": True,
                    "username": created_info.username,
                    "created": True,
                    "authorized": bool(created_info.is_authorized),
                }
            )
        finally:
            raw_pwd = ""
