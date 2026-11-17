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
# 模型网关（平台一侧）：实例拿虚拟密钥访问，真实密钥不进实例
LLM_GATEWAY_URL = os.environ["DSH_LLM_GATEWAY_URL"].rstrip("/")
LLM_MASTER_KEY = os.environ["LITELLM_MASTER_KEY"]
LLM_MODELS = os.environ["LLM_MODELS"]
# 平台后端（P1）：注册为 service 经 /services/platform 代理；
# 实例在内网直连 http://platform:8000 并用 JUPYTERHUB_API_TOKEN 自证
PLATFORM_API_TOKEN = os.environ["DSH_PLATFORM_API_TOKEN"]
PLATFORM_INTERNAL_URL = "http://platform:8000"

# ---- 身份：本地用户名密码，可替换层 ----
import nativeauthenticator  # noqa: E402

# 自定义模板目录排在包内之前：同名模板（authorization-area.html）用我们的
c.JupyterHub.template_paths = [
    "/etc/dsh-web/templates",
    os.path.join(os.path.dirname(nativeauthenticator.__file__), "templates"),
]
c.JupyterHub.authenticator_class = IntranetAuthenticator
# 不用内置 admin 角色：它带 access:servers，管理员能进别人的 DSH。
# intranet-admin 只管账号（建号/启停用/改密），没有访问他人服务器的权限。
# （启停用保护也按这个角色判断，见 intranet_auth.py）
ADMIN_ROLE = "intranet-admin"
c.Authenticator.admin_users = set()
c.JupyterHub.load_roles = [
    # 重定义默认 user 角色：在 self 之外追加平台服务的访问权——
    # 每个用户都有 user 角色，OAuth 进平台（/services/platform）
    # 需要 access:services 过滤到该服务
    {
        "name": "user",
        "scopes": ["self", "access:services!service=platform"],
    },
    {
        "name": ADMIN_ROLE,
        "description": "账号管理员：建号、启停用、改密；"
        "看不到别人的对话和文件",
        "scopes": [
            # 账号管理页（authorize/create-user/change-password）只需
            # admin:users；停实例走 hub 内部 API 不经 scope；管理员管
            # 他人实例生命周期不在本票范围
            "admin:users",
        ],
        "users": [ADMIN_USER],
    },
    # 平台后端：查用户名单/授权状态（判断停用用户）和用户角色
    # （判断平台管理员）；只读。read:users 覆盖 /api/users/<name>
    # 的 roles 字段和 api-ext 账号表
    {
        "name": "platform-api",
        "scopes": ["read:users"],
        "services": ["platform"],
    },
    # 空闲回收服务：只读用户/活动/实例状态 + 停实例
    {
        "name": "idle-culler",
        "scopes": [
            "list:users",
            "read:users:activity",
            "read:servers",
            "delete:servers",
        ],
        "services": ["dsh-idle-culler"],
    },
]
# JupyterHub 5 里 allowed_users 为空集会拒绝所有人；账号准入由
# NativeAuthenticator 的 is_authorized 把关，故放开这一层
c.Authenticator.allow_all = True

# ---- 空闲回收：浏览器关了、也没智能体任务在跑，超过时长就停实例 ----
# 浏览器开着 DSH 页面本身算活跃（hub 侧记录），不用插件；
# 任务在跑由实例里的 dsh-web-activity 插件上报（见 deploy/instance/）。
IDLE_TIMEOUT = int(os.environ.get("DSH_IDLE_TIMEOUT", "1800"))
ACTIVITY_INTERVAL = int(os.environ.get("DSH_ACTIVITY_INTERVAL", "300"))
if IDLE_TIMEOUT <= ACTIVITY_INTERVAL:
    raise ValueError(
        f"DSH_IDLE_TIMEOUT({IDLE_TIMEOUT}s) 必须大于活动采样间隔 "
        f"DSH_ACTIVITY_INTERVAL({ACTIVITY_INTERVAL}s)：回收判断用的是"
        "采样到的 last_activity，回收时长不比采样间隔大就会误收活跃实例"
    )
c.JupyterHub.last_activity_interval = ACTIVITY_INTERVAL

# 实例已停时，访问 /user/<name> 打开的"server not running"页在 N 秒后
# 自动点 Launch 发起拉起——配合实例页面的恢复看门狗（A6），用户开着
# 页面遇到回收/容器消失不用手动刷新即可回到 DSH
c.JupyterHub.implicit_spawn_seconds = 4

_cull_every = max(10, min(60, IDLE_TIMEOUT // 4))
c.JupyterHub.services = [
    {
        "name": "dsh-idle-culler",
        "command": [
            sys.executable,
            "-m",
            "jupyterhub_idle_culler",
            f"--timeout={IDLE_TIMEOUT}",
            f"--cull-every={_cull_every}",
            "--concurrency=5",
        ],
    },
    # 平台后端：知识库/督办共用。url 让 hub 把 /services/platform/*
    # 代理过去；api_token 是 OAuth client_secret（client_id=service-platform）
    {
        "name": "platform",
        "url": PLATFORM_INTERNAL_URL,
        "api_token": PLATFORM_API_TOKEN,
        "oauth_redirect_uri": f"{PUBLIC_ORIGIN}/services/platform/oauth_callback",
        # 一方内部服务，免"授权此应用"确认页
        "oauth_no_confirm": True,
    },
]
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
# NET_ADMIN 只给实例自己的 netns 配 iptables（出网放行名单），非特权模式
c.DockerSpawner.extra_host_config = {"cap_add": ["NET_ADMIN"]}

# 传给实例的环境：对外来源（实例据此算 --public-url / --trusted-host）
c.DockerSpawner.environment = {
    "DSH_PUBLIC_ORIGIN": PUBLIC_ORIGIN,
    "PLATFORM_LLM_BASE_URL": LLM_GATEWAY_URL,
    "PLATFORM_LLM_MODELS": LLM_MODELS,
    # 平台后端内网地址（实例直连并用自身令牌自证身份）
    "DSH_PLATFORM_URL": PLATFORM_INTERNAL_URL,
    # 实例出网放行名单（空格分隔的主机名/IP）；默认只有 hub 和网关可达
    "DSH_NET_ALLOW": os.environ.get("DSH_NET_ALLOW", ""),
    # 预装插件名单（空格分隔，对应镜像 /opt/dsh-plugins 下的目录名）
    "DSH_PLUGINS": os.environ.get("DSH_PLUGINS", "dsh-web-sample dsh-web-supervision"),
}

# 每个用户一把虚拟密钥：首次启动实例时向网关签发，存持久卷复用。
# 实例环境只有这把虚拟密钥；真实上游密钥只在 model-gateway 容器里。
import asyncio
import json
import os
import tempfile
import threading
import urllib.request

_KEYS_PATH = "/srv/jupyterhub/llm-keys.json"
_GATEWAY_ADMIN = LLM_GATEWAY_URL.removesuffix("/v1")
# 签发和写文件放到线程里做：hub 事件循环上不能做阻塞网络 I/O；
# 并发 spawn 时 llm-keys.json 的读-改-写也要串行，避免互相覆盖
_KEYS_LOCK = threading.Lock()


def _issue_llm_key(username: str) -> str:
    with _KEYS_LOCK:
        try:
            with open(_KEYS_PATH) as f:
                keys = json.load(f)
        except (OSError, ValueError):
            keys = {}
        if username in keys:
            return keys[username]
        req = urllib.request.Request(
            f"{_GATEWAY_ADMIN}/key/generate",
            data=json.dumps(
                {"key_alias": f"dsh-web-{username}", "metadata": {"user": username}}
            ).encode(),
            headers={
                "Authorization": f"Bearer {LLM_MASTER_KEY}",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            key = json.load(resp)["key"]
        keys[username] = key
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(_KEYS_PATH))
        with os.fdopen(fd, "w") as f:
            json.dump(keys, f)
        os.replace(tmp, _KEYS_PATH)
        return key


async def _llm_pre_spawn_hook(spawner):
    key = await asyncio.to_thread(_issue_llm_key, spawner.user.name)
    spawner.environment["PLATFORM_LLM_KEY"] = key


c.Spawner.pre_spawn_hook = _llm_pre_spawn_hook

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
