"""dsh-web-intranet 的 JupyterHub 配置：登录、每人一个容器、请求转发。

部署值全部来自环境变量（deploy/dsh-web.env 注入），不写死。
要换成门户登录：把 authenticator_class 换掉即可，见 docs/deployment.md。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from intranet_auth import IntranetAuthenticator

c = get_config()  # noqa: F821

PUBLIC_ORIGIN = os.environ["DSH_PUBLIC_ORIGIN"].rstrip("/")
ADMIN_USER = os.environ["DSH_ADMIN_USER"]
INSTANCE_IMAGE = os.environ["DSH_INSTANCE_IMAGE"]
INTERNAL_NETWORK = os.environ["DSH_INTERNAL_NETWORK"]

# ---- 身份：本地用户名密码，可替换层 ----
import nativeauthenticator  # noqa: E402

c.JupyterHub.template_paths = [
    os.path.join(os.path.dirname(nativeauthenticator.__file__), "templates"),
]
c.JupyterHub.authenticator_class = IntranetAuthenticator
c.Authenticator.admin_users = {ADMIN_USER}
# JupyterHub 5 里 allowed_users 为空集会拒绝所有人；账号准入由
# NativeAuthenticator 的 is_authorized 把关，故放开这一层
c.Authenticator.allow_all = True
c.NativeAuthenticator.enable_signup = False  # 账号只由管理员创建
c.NativeAuthenticator.minimum_password_length = 4
c.NativeAuthenticator.check_common_password = False

# ---- 对外入口 ----
# 浏览器只到 8000（可配置端口），CHP 把 /user/<name>/ 转给该用户的容器
c.JupyterHub.bind_url = "http://0.0.0.0:8000"
c.JupyterHub.hub_ip = "0.0.0.0"
c.JupyterHub.hub_bind_url = "http://:8081"
# 实例容器里访问 hub API 用的地址（同一张 internal 网）
c.JupyterHub.hub_connect_ip = "hub"

# 登录后直接进自己的 DSH，不停留在 hub 首页
c.JupyterHub.redirect_to_server = True
c.Spawner.default_url = "/"

# ---- 实例：DockerSpawner ----
c.JupyterHub.spawner_class = "dockerspawner.DockerSpawner"
c.DockerSpawner.image = INSTANCE_IMAGE
c.DockerSpawner.network_name = INTERNAL_NETWORK
c.DockerSpawner.use_internal_ip = True
c.DockerSpawner.remove = True
c.DockerSpawner.name_template = "dsh-web-{username}"
# 每用户一个持久卷：DSH 数据目录（含 cookie 签名密钥、会话历史）和工作区都在里面
c.DockerSpawner.volumes = {"dsh-web-{username}": "/home/dsh"}
c.Spawner.port = 8888
c.Spawner.cmd = ["/opt/dsh-web/start.sh"]

# 传给实例的环境：对外来源（实例据此算 --public-url / --trusted-host）
c.DockerSpawner.environment = {
    "DSH_PUBLIC_ORIGIN": PUBLIC_ORIGIN,
}

# 实例资源上限（DockerSpawner 原生支持 cpu_limit/mem_limit）
_cpu = os.environ.get("DSH_INSTANCE_CPU_LIMIT")
_mem = os.environ.get("DSH_INSTANCE_MEM_LIMIT")
if _cpu:
    c.DockerSpawner.cpu_limit = float(_cpu)
if _mem:
    _units = {"k": 1 << 10, "m": 1 << 20, "g": 1 << 30}
    _val, _unit = _mem.rstrip("bB"), None
    if _val and _val[-1].isalpha():
        _unit = _units[_val[-1].lower()]
        _val = _val[:-1]
    c.DockerSpawner.mem_limit = int(float(_val) * (_unit or 1))

# ---- 持久化与日志 ----
c.JupyterHub.db_url = "sqlite:////srv/jupyterhub/jupyterhub.sqlite"
# 登录记录和实例启停记录写在持久卷上，hub 容器重建后仍可查
c.JupyterHub.extra_log_file = "/srv/jupyterhub/logs/hub.log"
c.JupyterHub.log_level = "INFO"
