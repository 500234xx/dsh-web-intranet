"""内网本地认证：JupyterHub 的可替换身份层。

当前实现 = 用户名 + 加盐哈希密码（NativeAuthenticator），账号由管理员创建。
以后对接门户登录时，整体替换这一层：把 jupyterhub_config.py 里的
`c.JupyterHub.authenticator_class` 换成门户对应的 Authenticator，并保证它返回的
用户名与这里的用户名一致——用户数据卷按用户名命名（dsh-web-<用户名>），用户名
不变则数据不用迁移。详见 docs/deployment.md 的"换成门户登录"一节。
"""

import os

from nativeauthenticator import NativeAuthenticator


class IntranetAuthenticator(NativeAuthenticator):
    """本地用户名密码认证，启动时把部署配置里的第一个管理员建出来。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap_admin()

    def _bootstrap_admin(self):
        admin = os.environ.get("DSH_ADMIN_USER")
        password = os.environ.get("DSH_ADMIN_PASSWORD")
        if not admin or not password:
            self.log.warning(
                "DSH_ADMIN_USER / DSH_ADMIN_PASSWORD 未设置：没有管理员账号，"
                "平台将无法登录"
            )
            return
        if self.user_exists(admin):
            return
        # create_user 在 enable_signup=False 时直接拒绝，这里临时放开建号再恢复
        previous = self.enable_signup
        self.enable_signup = True
        try:
            self.create_user(admin, password)
        finally:
            self.enable_signup = previous
        if self.user_exists(admin):
            user_info = self.get_user(admin)
            if not user_info.is_authorized:
                user_info.is_authorized = True
                self.db.commit()
            self.log.info("已创建初始管理员账号 %s", admin)
        else:
            self.log.error("初始管理员账号创建失败：%s", admin)
