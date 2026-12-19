"""dsh-web-intranet 的 JupyterHub 配置：登录、每人一个容器、请求转发。

部署值全部来自环境变量（deploy/.env 注入，docker compose 隐式读取），不写死。
要换成门户登录：把 authenticator_class 换掉即可，见 docs/deployment.md。
"""

import asyncio
import json
import logging
import os
import sys
import tempfile
import threading
import time
from typing import Any
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import intranet_auth
from intranet_auth import IntranetAuthenticator
import pause_state as _pause_state

c = get_config()  # noqa: F821

PUBLIC_ORIGIN = os.environ["DSH_PUBLIC_ORIGIN"].rstrip("/")
ADMIN_USER = os.environ.get("DSH_ADMIN_USER", "").strip()
INSTANCE_IMAGE = os.environ["DSH_INSTANCE_IMAGE"]
INTERNAL_NETWORK = os.environ["DSH_INTERNAL_NETWORK"]
# 模型网关（平台一侧）：实例拿虚拟密钥访问，真实密钥不进实例
LLM_GATEWAY_URL = os.environ["DSH_LLM_GATEWAY_URL"].rstrip("/")
LLM_MASTER_KEY = os.environ["LITELLM_MASTER_KEY"]
LLM_MODELS = os.environ["LLM_MODELS"]
# 档位清单：实例模型菜单只出逻辑模型池 ID，真实多节点上游与自定义鉴权 Header 由运营后台在网关侧映射
DSH_MODEL_TIERS = os.environ.get("DSH_MODEL_TIERS", "")
_PRODUCT_NAME = os.environ.get("DSH_PRODUCT_NAME", "渝电小信").strip() or "渝电小信"
_DEFAULT_LOGIC_TIERS = [
    {"id": "dsh-fast", "name": f"{_PRODUCT_NAME} · 极速模式", "contextWindow": 128000},
    {"id": "dsh-default", "name": f"{_PRODUCT_NAME} · 思考模式", "contextWindow": 200000},
    {"id": "dsh-memory", "name": f"{_PRODUCT_NAME} · 记忆模型", "contextWindow": 128000},
]
try:
    _tiers = [
        {"id": t["id"], "name": t.get("name", t["id"]),
         "contextWindow": t.get("contextWindow", 200000)}
        for t in json.loads(DSH_MODEL_TIERS) if isinstance(t, dict)
        and t.get("id")]
except ValueError:
    _tiers = []
if _tiers:
    _seen_tier_ids = {t["id"] for t in _tiers}
    for _bt in _DEFAULT_LOGIC_TIERS:
        if _bt["id"] not in _seen_tier_ids:
            _tiers.append(_bt)
            _seen_tier_ids.add(_bt["id"])
DSH_MODEL_LIST = json.dumps(_tiers if _tiers else _DEFAULT_LOGIC_TIERS, ensure_ascii=False)
# 平台后端（P1）：注册为 service 经 /services/platform 代理；
# 实例在内网直连 http://platform:8000 并用 JUPYTERHUB_API_TOKEN 自证
PLATFORM_API_TOKEN = os.environ["DSH_PLATFORM_API_TOKEN"]
PLATFORM_INTERNAL_URL = "http://platform:8000"


def _fetch_service_registry() -> list:
    """服务接入注册表（platform_services）：场景服务的接入登记处。

    hub 启动时拉一次，构建 services、访问 scope 和实例环境；拉不到
    就只接平台自身——场景服务挂了不阻断用户登录。"""
    url = f"{PLATFORM_INTERNAL_URL}/api/services/registry"
    for attempt in range(5):
        try:
            req = urllib.request.Request(
                url,
                headers={"Authorization": f"token {PLATFORM_API_TOKEN}"},
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read())
            return [
                s for s in (data.get("services") or [])
                if s.get("url")
                and s.get("token")
                and "://dsh-app-" not in str(s.get("url") or "")
            ]
        except Exception:
            if attempt == 4:
                print("[hub] 服务注册表拉取失败，仅接平台自身")
                return []
            time.sleep(2)
    return []


_SERVICE_REGISTRY = _fetch_service_registry()
# 实例环境里的服务地址表：iptables 放行 + 插件端点发现共用
DSH_SERVICE_URLS = {s["name"]: s["url"] for s in _SERVICE_REGISTRY}

# ---- 身份：本地用户名密码，可替换层 ----
import nativeauthenticator  # noqa: E402

# 自定义模板目录排在包内之前：同名模板（authorization-area.html）用我们的
c.JupyterHub.template_paths = [
    "/etc/dsh-web/templates",
    os.path.join(os.path.dirname(nativeauthenticator.__file__), "templates"),
]
# DSH_IDP=isc 时登录走 ISC 统一权限平台；否则本地账号。
# 用户名是 ISC 的 iscAdCode（登录账号），改显示名不会换掉数据卷。

if os.environ.get("DSH_IDP", "").strip().lower() == "isc":
    # ISC 统一权限平台：通过 DSH_ISC_MODE 区分协议模式：
    # - oauth2（正式路线 A · 生产首选）：国网重庆官方 ISC_SSO OAuth2.0（向 ISC 申请 CLIENT_ID 并登记
    #   redirect_uri=<PUBLIC_ORIGIN>/hub/oauth_callback；后端零接触口令，固定 response_type=token，
    #   兼容 #access_token 与 ?ticket 两种回跳、302/JSON/文本三种 accessToken 回包及携 iscUserId 单点注销）
    # - cas_direct（过渡路线 B · 未批 CLIENT_ID 临时过渡）：账号密码 CAS 表单直连换票（口令按 aostaritEncrypt/RSA 加密）
    # - cas_sso（CAS 3.0 兼容模式）：标准 Apereo CAS 3.0 跳转 + /hub/cas_callback + p3/serviceValidate
    from isc_cas import build_cas_logout_url

    ISC_BASE = os.environ["DSH_ISC_BASE"].rstrip("/")
    ISC_PUBLIC = os.environ.get("DSH_ISC_PUBLIC_BASE", ISC_BASE).rstrip("/")
    ISC_MODE = os.environ.get("DSH_ISC_MODE", "cas_direct").strip().lower() or "cas_direct"
    ISC_JIT = os.environ.get("DSH_ISC_JIT_PROVISION", "1").strip().lower() not in (
        "0", "false", "off", "no"
    )
    ISC_LOGOUT_PARAM = os.environ.get("DSH_ISC_LOGOUT_PARAM", "service").strip() or "service"
    TRUSTED_HOSTS = [
        h.strip().lower()
        for h in os.environ.get("DSH_TRUSTED_HOSTS", "").split(",")
        if h.strip()
    ]

    if ISC_MODE == "cas_sso":
        from isc_auth import IscCasAuthenticator

        c.JupyterHub.authenticator_class = IscCasAuthenticator
        c.IscCasAuthenticator.cas_base_url = ISC_BASE
        c.IscCasAuthenticator.cas_public_base_url = ISC_PUBLIC
        c.IscCasAuthenticator.cas_callback_url = f"{PUBLIC_ORIGIN}/hub/cas_callback"
        c.IscCasAuthenticator.trusted_hosts = ",".join(TRUSTED_HOSTS)
        c.IscCasAuthenticator.jit_provision = ISC_JIT
        c.IscCasAuthenticator.logout_redirect_url = build_cas_logout_url(
            ISC_PUBLIC, f"{PUBLIC_ORIGIN}/hub/login", param_name=ISC_LOGOUT_PARAM
        )
        c.IscCasAuthenticator.allow_all = True
        c.IscCasAuthenticator.enable_auth_state = True
        c.IscCasAuthenticator.auto_login = True
        c.IscCasAuthenticator.manage_groups = True
    elif ISC_MODE == "cas_direct":
        from isc_auth import IscCasDirectAuthenticator

        VERIFY_SERVICE = (
            os.environ.get("DSH_ISC_VERIFY_SERVICE", "").strip()
            or f"{PUBLIC_ORIGIN}/hub/login"
        )
        c.JupyterHub.authenticator_class = IscCasDirectAuthenticator
        c.IscCasDirectAuthenticator.cas_base_url = ISC_BASE
        c.IscCasDirectAuthenticator.verify_service = VERIFY_SERVICE
        c.IscCasDirectAuthenticator.jit_provision = ISC_JIT
        c.IscCasDirectAuthenticator.logout_redirect_url = f"{PUBLIC_ORIGIN}/hub/login"
        c.IscCasDirectAuthenticator.allow_all = True
        c.IscCasDirectAuthenticator.enable_auth_state = True
        c.IscCasDirectAuthenticator.auto_login = False
        c.IscCasDirectAuthenticator.manage_groups = True
    elif ISC_MODE in ("oauth2", "oauth2_sso"):
        from isc_auth import IscAuthenticator, build_isc_oauth_logout_url

        ISC_CLIENT_ID = os.environ.get("DSH_ISC_CLIENT_ID", "").strip()
        if not ISC_CLIENT_ID:
            raise RuntimeError(
                "DSH_ISC_MODE=oauth2 必须配置由 ISC 统一权限平台颁发的 DSH_ISC_CLIENT_ID"
            )
        ISC_OAUTH_RESPONSE_TYPE = (
            os.environ.get("DSH_ISC_OAUTH_RESPONSE_TYPE", "token").strip() or "token"
        )
        ISC_OAUTH_TOKEN_METHOD = (
            os.environ.get("DSH_ISC_OAUTH_TOKEN_METHOD", "auto").strip().lower() or "auto"
        )
        ISC_OAUTH_LOGOUT_URL = (
            os.environ.get("DSH_ISC_OAUTH_LOGOUT_URL", "").strip()
            or f"{ISC_PUBLIC}/isc_sso/logout"
        )
        _default_oauth_logout_param = (
            "service" if "sgid-sso" in ISC_OAUTH_LOGOUT_URL.lower() else "redirect_uri"
        )
        ISC_OAUTH_LOGOUT_PARAM = (
            os.environ.get("DSH_ISC_OAUTH_LOGOUT_PARAM", "").strip()
            or _default_oauth_logout_param
        )
        ISC_OAUTH_LOGOUT_RETURN = f"{PUBLIC_ORIGIN}/hub/login"

        c.JupyterHub.authenticator_class = IscAuthenticator
        c.IscAuthenticator.authorize_url = (
            f"{ISC_PUBLIC}/isc_sso/oauth2.0/authorize"
        )
        c.IscAuthenticator.token_url = f"{ISC_BASE}/isc_sso/oauth2.0/accessToken"
        c.IscAuthenticator.userdata_url = f"{ISC_BASE}/isc_sso/oauth2.0/profile"
        c.IscAuthenticator.userdata_token_method = "url"
        # 国网重庆 ISC_SSO OAuth2 要求凭证走参数体/查询串，不走 Basic header
        c.IscAuthenticator.basic_auth = False
        c.IscAuthenticator.client_id = ISC_CLIENT_ID
        c.IscAuthenticator.client_secret = os.environ.get(
            "DSH_ISC_CLIENT_SECRET", ""
        ).strip()
        c.IscAuthenticator.oauth_callback_url = (
            f"{PUBLIC_ORIGIN}/hub/oauth_callback"
        )
        c.IscAuthenticator.oauth_response_type = ISC_OAUTH_RESPONSE_TYPE
        c.IscAuthenticator.token_request_method = ISC_OAUTH_TOKEN_METHOD
        c.IscAuthenticator.jit_provision = ISC_JIT
        c.IscAuthenticator.scope = []
        # 重庆 ISC_SSO OAuth2 authorize 参数表无 PKCE，关闭以免发送多余参数
        c.IscAuthenticator.enable_pkce = False
        # 单点注销：IscLogoutHandler 动态附带当前用户 iscUserId（外网 sgid-sso 切 param=service）
        c.IscAuthenticator.isc_logout_base_url = ISC_OAUTH_LOGOUT_URL
        c.IscAuthenticator.isc_logout_return_url = ISC_OAUTH_LOGOUT_RETURN
        c.IscAuthenticator.isc_logout_param = ISC_OAUTH_LOGOUT_PARAM
        c.IscAuthenticator.logout_redirect_url = build_isc_oauth_logout_url(
            ISC_OAUTH_LOGOUT_URL,
            ISC_OAUTH_LOGOUT_RETURN,
            param_name=ISC_OAUTH_LOGOUT_PARAM,
        )
        c.IscAuthenticator.allow_all = True
        c.IscAuthenticator.enable_auth_state = True
        # 跳过 hub 的「Sign in with…」中间页：/hub/login 直接跳 ISC OAuth2 授权页
        c.IscAuthenticator.auto_login = True
        # 角色组名经 /api/idp/user_groups 拿（组名即角色名，platform-admin 等），由 get_user_groups 透传
        c.IscAuthenticator.manage_groups = True
    else:
        raise RuntimeError(
            f"不支持的 DSH_ISC_MODE={ISC_MODE!r}，可选值：oauth2（正式路线 A）| cas_direct（过渡路线 B）| cas_sso"
        )
else:
    c.JupyterHub.authenticator_class = IntranetAuthenticator
# 不用内置 admin 角色：它带 access:servers，管理员能进别人的 DSH。
# platform-admin 只管账号（建号/启停用/改密），没有访问他人服务器的权限。
# （启停用保护也按这个角色判断，见 intranet_auth.py）
ADMIN_ROLE = "platform-admin"
c.Authenticator.admin_users = set()
c.JupyterHub.load_roles = [
    # 重定义默认 user 角色：在 self 之外追加平台服务的访问权——
    # 每个用户都有 user 角色，OAuth 进平台（/services/platform）
    # 需要 access:services 过滤到该服务。已注册的场景服务同样
    # 逐个发放访问 scope，名单来自服务接入注册表。
    {
        "name": "user",
        "scopes": [
            "self",
            "access:services!service=platform",
            "access:services!service=pypi",
        ]
        + [
            f"access:services!service={s['name']}"
            for s in _SERVICE_REGISTRY
        ],
    },
    {
        "name": ADMIN_ROLE,
        "description": "平台管理员：账号与权限管理、实例启停及 front-proxy 服务端只读护栏下的原生轨迹巡检（普通 user 绝不授予 access:servers）",
        "scopes": [
            "admin:users",
            "admin:servers",
            "access:servers",
            "servers",
        ],
        "users": [ADMIN_USER] if ADMIN_USER else [],
        "groups": ["platform-admin"],
    },
    # 平台后端：查用户名单/授权状态（判断停用用户）和用户角色
    # （判断平台管理员）。read:users 覆盖 /api/users/<name>
    # 的 roles 字段和 api-ext 账号表；read:servers 给运维门户看实例状态；
    # delete:servers + admin:users 给 ISC 删除同步踢人（停实例+吊销令牌）；
    # admin:groups + read:groups 供 /ops 实时同步 platform-admin 组成员；
    # users:activity 供跨服务活跃续期与 keep_alive 守护协程上报活跃度
    {
        "name": "platform-api",
        "scopes": [
            "read:users", "list:users", "read:servers",
            "delete:servers", "admin:users", "tokens", "admin:servers",
            "access:servers",
            "read:groups", "admin:groups",
            "users:activity",
        ],
        "services": ["platform"],
    },
    {
        "name": "guardian-api",
        "scopes": [
            "read:users", "list:users", "read:servers",
            "admin:users", "admin:servers", "delete:servers",
            "servers", "users:activity",
        ],
        "services": ["dsh-guardian"],
    },
    # 已注册场景服务：认实例令牌属主、查账号停用状态；只读
    *[
        {
            "name": f"{s['name']}-api",
            "scopes": ["read:users", "list:users"],
            "services": [s["name"]],
        }
        for s in _SERVICE_REGISTRY
    ],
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
# 会话最长 10 分钟，到期回 IdP 重认证——权限回收能生效到人。
# ISC 已删的人换不到 profile，重认证失败即被踢出
c.Authenticator.auth_refresh_age = 600
c.Authenticator.refresh_pre_spawn = True

# ---- 空闲回收：浏览器关了、也没智能体任务在跑，超过时长就停实例 ----
# 浏览器开着 DSH 页面本身算活跃（hub 侧记录），不用插件；
# 任务在跑由实例里的 dsh-web-activity 插件上报（见 deploy/instance/）；
# 员工在平台与业务应用页操作由 platform 节流续期。默认 24 小时（86400s），配合后台热实例预热池实现秒级直入工作台；下限保护 >= 60s。
IDLE_TIMEOUT = int(os.environ.get("DSH_IDLE_TIMEOUT", "86400"))
ACTIVITY_INTERVAL = int(os.environ.get("DSH_ACTIVITY_INTERVAL", "300"))
if IDLE_TIMEOUT < 60:
    raise ValueError(
        f"DSH_IDLE_TIMEOUT({IDLE_TIMEOUT}s) 不能低于 60 秒"
    )
if IDLE_TIMEOUT <= ACTIVITY_INTERVAL:
    raise ValueError(
        f"DSH_IDLE_TIMEOUT({IDLE_TIMEOUT}s) 必须大于活动采样间隔 "
        f"DSH_ACTIVITY_INTERVAL({ACTIVITY_INTERVAL}s)：回收判断用的是"
        "采样到的 last_activity，回收时长不比采样间隔大就会误收活跃实例"
    )
c.JupyterHub.last_activity_interval = ACTIVITY_INTERVAL
# OAuth 访问令牌有效期覆盖空闲回收窗口（至少 16 小时），配合单实例持久 cookie_secret 与多状态池，
# 消除使用中途高频触发 OAuth 重定向风暴；停用/撤权账号由 Hub Admin API 主动即时吊销令牌，不受此有效期影响。
c.JupyterHub.oauth_token_expires_in = max(IDLE_TIMEOUT * 2, 57600)

# 实例已停时，访问 /user/<name> 打开的"server not running"页在 N 秒后
# 自动点 Launch 发起拉起——配合实例页面的恢复看门狗（A6），用户开着
# 页面遇到回收/容器消失不用手动刷新即可回到 DSH
c.JupyterHub.implicit_spawn_seconds = 4

def parse_worker_docker_hosts(raw_hosts: str = "", single_host: str = "") -> list[str]:
    """解析多节点池 DSH_DOCKER_HOSTS（非空时为主权威源，逗号分隔、去尾斜杠去重保序），为空时回退 DSH_DOCKER_HOST。"""
    merged: list[str] = []
    for chunk in (raw_hosts or "").split(","):
        val = chunk.strip().rstrip("/")
        if val and val not in merged:
            merged.append(val)
    if merged:
        return merged
    single = (single_host or "").strip().rstrip("/")
    if single:
        merged.append(single)
    return merged


DOCKER_HOST_URL = os.environ.get("DSH_DOCKER_HOST", "").strip()
WORKER_DOCKER_HOSTS = parse_worker_docker_hosts(
    os.environ.get("DSH_DOCKER_HOSTS", ""),
    DOCKER_HOST_URL,
)
_cull_every = max(10, min(60, IDLE_TIMEOUT // 4))
_CHP_AUTH_TOKEN = _pause_state.chp_auth_token(PLATFORM_API_TOKEN)
_PAUSED_STATE_FILE = _pause_state.paused_state_file()
_GUARDIAN_WAKE_TARGET = _pause_state.wake_target_url()


_HUB_QUOTAS_CACHE_LOCK = threading.Lock()
_HUB_QUOTAS_CACHE: dict[str, Any] = {"ts": 0.0, "fail_ts": 0.0, "data": {}}


def _is_pause_pool_enabled(env_map: dict | None = None, *, quotas: dict | None = None) -> bool:
    if isinstance(quotas, dict) and "pause_enabled" in quotas and quotas["pause_enabled"] is not None:
        return bool(quotas["pause_enabled"])
    return _pause_state.is_pause_pool_enabled(env_map)


def _is_pause_pool_enabled_live() -> bool:
    quotas = _fetch_runtime_quotas_cached()
    return _is_pause_pool_enabled(quotas=quotas)


def _extract_user_from_routespec(routespec: str) -> str:
    return _pause_state.extract_user_from_routespec(routespec)


def _read_paused_users_map(state_file: str = "") -> dict[str, dict]:
    return _pause_state.load_paused_map(state_file or _PAUSED_STATE_FILE)


def _remove_paused_user_from_map(username: str, state_file: str = "") -> None:
    try:
        _pause_state.remove_paused_user(username, state_file or _PAUSED_STATE_FILE)
    except OSError:
        pass


def _build_elastic_pause_proxy_class():
    """包装 ConfigurableHTTPProxy：Hub 定期 check_routes() 期间保留已冻结用户的唤醒代理路由且不刷新 last_activity。"""
    try:
        from jupyterhub.proxy import ConfigurableHTTPProxy
    except Exception:
        return None
    from datetime import datetime as _dt, timezone as _tz

    class ElasticPauseProxy(ConfigurableHTTPProxy):
        async def get_all_routes(self):
            routes = await super().get_all_routes()
            if not isinstance(routes, dict):
                return routes
            # 只要冻结状态清单中仍有该用户，就必须持续保护唤醒路由直至 guardian 完成解冻并清理状态项，
            # 避免 /ops 关闭冻结池后 Hub 先改回直连路由而容器仍处于 paused 态造成 504 窗口。
            paused = _read_paused_users_map()
            if not paused:
                return routes
            adjusted = {}
            for rspec, rdata in routes.items():
                if not isinstance(rdata, dict):
                    adjusted[rspec] = rdata
                    continue
                uname = _extract_user_from_routespec(rspec)
                entry = paused.get(uname) if uname else None
                if (
                    isinstance(entry, dict)
                    and entry.get("orig_target")
                    and str(rdata.get("target") or "").rstrip("/") == _GUARDIAN_WAKE_TARGET
                ):
                    patched = dict(rdata)
                    patched["target"] = str(entry["orig_target"]).rstrip("/")
                    if isinstance(patched.get("data"), dict):
                        pdata = dict(patched["data"])
                        p_at = entry.get("paused_at")
                        if p_at:
                            try:
                                pdata["last_activity"] = (
                                    _dt.fromtimestamp(float(p_at), tz=_tz.utc)
                                    .isoformat()
                                    .replace("+00:00", "Z")
                                )
                            except Exception:
                                pdata.pop("last_activity", None)
                        else:
                            pdata.pop("last_activity", None)
                        patched["data"] = pdata
                    adjusted[rspec] = patched
                else:
                    adjusted[rspec] = rdata
            return adjusted

        async def add_route(self, routespec, target, data):
            uname = _extract_user_from_routespec(routespec)
            if uname:
                paused = _read_paused_users_map()
                if uname in paused and str(target or "").rstrip("/") != _GUARDIAN_WAKE_TARGET:
                    target = _GUARDIAN_WAKE_TARGET
            return await super().add_route(routespec, target, data)

        async def delete_route(self, routespec):
            uname = _extract_user_from_routespec(routespec)
            if uname:
                _remove_paused_user_from_map(uname)
            return await super().delete_route(routespec)

    return ElasticPauseProxy


_ELASTIC_PAUSE_PROXY_CLS = _build_elastic_pause_proxy_class()
if _ELASTIC_PAUSE_PROXY_CLS is not None:
    c.JupyterHub.proxy_class = _ELASTIC_PAUSE_PROXY_CLS
c.ConfigurableHTTPProxy.auth_token = _CHP_AUTH_TOKEN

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
    # 实例守护：崩溃重拉（docker die 事件非 0/143）+ /instances/run-task 自动化执行器
    #（platform 带 Bearer DSH_PLATFORM_API_TOKEN 调 http://hub:8091/instances/run-task）
    {
        "name": "dsh-guardian",
        "command": [sys.executable, "/etc/dsh-web/guardian.py"],
        # JupyterHub 给 service 子进程的 env 只含 JUPYTERHUB_*，
        # 平台令牌与可选远程 Docker 计算节点池地址需显式传入
        "environment": {
            "DSH_PLATFORM_API_TOKEN": PLATFORM_API_TOKEN,
            "DSH_INTERNAL_NETWORK": INTERNAL_NETWORK,
            "DSH_DOCKER_HOST": DOCKER_HOST_URL,
            "DSH_DOCKER_HOSTS": ",".join(WORKER_DOCKER_HOSTS),
            "DSH_APP_PORT_RANGE": os.environ.get("DSH_APP_PORT_RANGE", "32200-32299"),
            "DSH_WORKER_PORT_RANGE": os.environ.get("DSH_WORKER_PORT_RANGE", "32300-32499"),
            "DSH_USER_DATA_ROOT": os.environ.get("DSH_USER_DATA_ROOT", ""),
            "DSH_EXTRA_FONTS_DIR": os.environ.get("DSH_EXTRA_FONTS_DIR", ""),
            "DSH_EGRESS_PROXY_URL": os.environ.get("DSH_EGRESS_PROXY_URL", "http://egress-proxy:3128"),
            "DSH_APP_CPU_LIMIT": os.environ.get("DSH_APP_CPU_LIMIT", "2"),
            "DSH_APP_MEM_LIMIT": os.environ.get("DSH_APP_MEM_LIMIT", "1536m"),
            "DSH_APP_OPEN_API_URL": os.environ.get("DSH_APP_OPEN_API_URL", "http://platform:8000/api/open/v1"),
            "DSH_PLATFORM_URL": PLATFORM_INTERNAL_URL,
            "DSH_DOC_DOCKER_HOST": os.environ.get("DSH_DOC_DOCKER_HOST", "").strip(),
            "DSH_PREWARM_ENABLED": os.environ.get("DSH_PREWARM_ENABLED", "1"),
            "DSH_PREWARM_AUTO": os.environ.get("DSH_PREWARM_AUTO", os.environ.get("DSH_PREWARM_ENABLED", "1")),
            "DSH_PREWARM_INITIAL_DELAY_SEC": os.environ.get("DSH_PREWARM_INITIAL_DELAY_SEC", "8"),
            "DSH_PREWARM_INTERVAL_SEC": os.environ.get("DSH_PREWARM_INTERVAL_SEC", "60"),
            "DSH_PREWARM_MAX_INSTANCES": os.environ.get("DSH_PREWARM_MAX_INSTANCES", "12"),
            "DSH_PREWARM_MAX_PER_WORKER": os.environ.get("DSH_PREWARM_MAX_PER_WORKER", ""),
            "DSH_PREWARM_MIN_FREE_MEM_PCT": os.environ.get("DSH_PREWARM_MIN_FREE_MEM_PCT", "20"),
            "DSH_INSTANCE_MEM_LIMIT": os.environ.get("DSH_INSTANCE_MEM_LIMIT", "4g"),
            "DSH_SCHEDULE_WAKE_ENABLED": os.environ.get("DSH_SCHEDULE_WAKE_ENABLED", "1"),
            "DSH_SCHEDULE_POLL_SEC": os.environ.get("DSH_SCHEDULE_POLL_SEC", "15"),
            "DSH_SCHEDULE_INITIAL_DELAY_SEC": os.environ.get("DSH_SCHEDULE_INITIAL_DELAY_SEC", "5"),
            "CONFIGPROXY_AUTH_TOKEN": _CHP_AUTH_TOKEN,
            "DSH_CHP_API_URL": os.environ.get("DSH_CHP_API_URL", "http://127.0.0.1:8001/api/routes"),
            "DSH_GUARDIAN_WAKE_TARGET": _GUARDIAN_WAKE_TARGET,
            "DSH_PAUSED_STATE_FILE": _PAUSED_STATE_FILE,
            "DSH_PAUSE_ENABLED": os.environ.get("DSH_PAUSE_ENABLED", "1"),
            "DSH_PAUSE_IDLE_SECONDS": os.environ.get("DSH_PAUSE_IDLE_SECONDS", "1800"),
            "DSH_PAUSE_MIN_FREE_MEM_PCT": os.environ.get("DSH_PAUSE_MIN_FREE_MEM_PCT", "20"),
            "DSH_PAUSE_MAX_PAUSED": os.environ.get("DSH_PAUSE_MAX_PAUSED", "0"),
            "DSH_PAUSE_POLL_SEC": os.environ.get("DSH_PAUSE_POLL_SEC", "30"),
            "DSH_PAUSE_INITIAL_DELAY_SEC": os.environ.get("DSH_PAUSE_INITIAL_DELAY_SEC", "20"),
            "DSH_PAUSE_MEMORY_RECLAIM": os.environ.get("DSH_PAUSE_MEMORY_RECLAIM", "1"),
            "DSH_PAUSE_HARD_STOP_SECONDS": os.environ.get("DSH_PAUSE_HARD_STOP_SECONDS", "14400"),
            "DSH_WORKER_CONNECT_IP": os.environ.get("DSH_WORKER_CONNECT_IP", ""),
            "DSH_WAKE_PROXY_MAX_BODY_MB": os.environ.get("DSH_WAKE_PROXY_MAX_BODY_MB", "32"),
            "DSH_WAKE_PROXY_HTTP_TIMEOUT_SEC": os.environ.get("DSH_WAKE_PROXY_HTTP_TIMEOUT_SEC", "120"),
            "DSH_WAKE_PROXY_WS_IDLE_SEC": os.environ.get("DSH_WAKE_PROXY_WS_IDLE_SEC", "1800"),
        },
    },
    # 平台后端。url 让 hub 把 /services/platform/*
    # 代理过去；api_token 是 OAuth client_secret（client_id=service-platform）
    {
        "name": "platform",
        "url": PLATFORM_INTERNAL_URL,
        "api_token": PLATFORM_API_TOKEN,
        "oauth_redirect_uri": f"{PUBLIC_ORIGIN}/services/platform/oauth_callback",
        # 一方内部服务，免"授权此应用"确认页
        "oauth_no_confirm": True,
    },
    # 三合一内网软件与依赖源只读门面（/services/pypi/* 及 extra_routes 同源免密直连）
    {
        "name": "pypi",
        "url": "http://pypi:8080",
    },
    # 已注册场景服务：会话复用平台签发的 cookie，不需要自己的
    # OAuth client；api_token 只用来查 hub 用户/账号状态。
    # 名单来自服务接入注册表（改表后重启 hub 生效）。
    *[
        {
            "name": s["name"],
            "url": s["url"],
            "api_token": s["token"],
        }
        for s in _SERVICE_REGISTRY
    ],
]
c.NativeAuthenticator.enable_signup = False  # 账号只由管理员创建
c.NativeAuthenticator.minimum_password_length = 4
c.NativeAuthenticator.check_common_password = False

# ---- 对外入口与可选一键自签 HTTPS（DSH_TLS_ENABLE=1）----
def resolve_hub_tls_config(env_map: dict | None = None) -> dict:
    """解析门户 TLS 配置与可选 HTTP->HTTPS 308 跳转端口（严禁占用 31082 灰度备口）。"""
    src = os.environ if env_map is None else env_map
    tls_on = str(src.get("DSH_TLS_ENABLE") or "0").strip().lower() in ("1", "true", "yes", "on")
    raw_redir = str(src.get("DSH_HTTP_REDIRECT_PORT") or "").strip()
    redirect_port: int | None = None
    if raw_redir:
        if not raw_redir.isdigit():
            raise ValueError(f"DSH_HTTP_REDIRECT_PORT 非法端口值: {raw_redir!r}")
        redirect_port = int(raw_redir)
        if redirect_port == 31082:
            raise ValueError("DSH_HTTP_REDIRECT_PORT 严禁占用 31082 灰度备口，请改用其他空闲高端口（如 31080）")
        if redirect_port < 1 or redirect_port > 65535:
            raise ValueError(f"DSH_HTTP_REDIRECT_PORT 超出合法端口范围: {redirect_port}")
    if not tls_on:
        return {
            "enabled": False,
            "bind_url": "http://0.0.0.0:8000",
            "ssl_cert": "",
            "ssl_key": "",
            "redirect_port": None,
        }
    cert_file = str(src.get("DSH_TLS_CERT_FILE") or "/etc/dsh-tls/certs/server.crt").strip()
    key_file = str(src.get("DSH_TLS_KEY_FILE") or "/etc/dsh-tls/certs/server.key").strip()
    if not os.path.isfile(cert_file) or not os.path.isfile(key_file):
        raise RuntimeError(
            f"已开启 DSH_TLS_ENABLE=1，但未找到服务端证书或私钥（cert={cert_file}, key={key_file}）；"
            "请先执行 bash deploy/tls/gen-intranet-cert.sh 生成内网证书。"
        )
    return {
        "enabled": True,
        "bind_url": "https://0.0.0.0:8000",
        "ssl_cert": cert_file,
        "ssl_key": key_file,
        "redirect_port": redirect_port,
    }


def build_https_redirect_location(host_header: str, request_target: str, public_origin: str) -> str:
    """构造防开放重定向的 HTTP -> HTTPS 308 Location 地址。"""
    import urllib.parse as _up

    parsed_origin = _up.urlparse(public_origin if "://" in public_origin else f"https://{public_origin}")
    default_netloc = parsed_origin.netloc or "127.0.0.1:31081"
    target_port = parsed_origin.port
    clean_host = str(host_header or "").strip().split("/")[0].strip()
    if clean_host:
        host_only = clean_host.split(":")[0]
        netloc = f"{host_only}:{target_port}" if target_port else host_only
    else:
        netloc = default_netloc
    path = str(request_target or "/").strip()
    if not path.startswith("/") or path.startswith("//"):
        path = "/" + path.lstrip("/")
    return f"https://{netloc}{path}"


def _start_http_to_https_redirect_daemon(redirect_port: int, public_origin: str) -> None:
    """在独立守护事件循环启动零依赖异步 HTTP -> HTTPS 308 跳转监听器（不占用 31082 备口）。"""
    import asyncio as _aio
    import threading as _th

    async def _handle_client(reader: _aio.StreamReader, writer: _aio.StreamWriter) -> None:
        try:
            raw = await _aio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5.0)
        except Exception:
            writer.close()
            return
        try:
            lines = raw.decode("latin-1", errors="replace").split("\r\n")
            req_parts = (lines[0] if lines else "").split(" ")
            req_target = req_parts[1] if len(req_parts) >= 2 else "/"
            host_hdr = ""
            for ln in lines[1:]:
                if ln.lower().startswith("host:"):
                    host_hdr = ln.split(":", 1)[1].strip()
                    break
            loc = build_https_redirect_location(host_hdr, req_target, public_origin)
            resp = (
                "HTTP/1.1 308 Permanent Redirect\r\n"
                f"Location: {loc}\r\n"
                "Content-Length: 0\r\n"
                "Connection: close\r\n\r\n"
            ).encode("latin-1", errors="replace")
            writer.write(resp)
            await writer.drain()
        except Exception:
            pass
        finally:
            writer.close()

    def _runner() -> None:
        loop = _aio.new_event_loop()
        _aio.set_event_loop(loop)
        try:
            srv = loop.run_until_complete(_aio.start_server(_handle_client, "0.0.0.0", redirect_port))
            print(f"[hub] HTTP->HTTPS 308 跳转协程已监听 0.0.0.0:{redirect_port}", flush=True)
            loop.run_forever()
            srv.close()
        except Exception as exc:
            print(f"[hub] 启动 HTTP->HTTPS 308 跳转监听失败(port={redirect_port}): {exc}", file=sys.stderr)

    _th.Thread(target=_runner, name="dsh-https-redirect", daemon=True).start()


_HUB_TLS = resolve_hub_tls_config()
c.JupyterHub.bind_url = _HUB_TLS["bind_url"]
if _HUB_TLS["enabled"]:
    c.JupyterHub.ssl_cert = _HUB_TLS["ssl_cert"]
    c.JupyterHub.ssl_key = _HUB_TLS["ssl_key"]
    if _HUB_TLS["redirect_port"] and os.environ.get("DSH_SKIP_REDIRECT_DAEMON") != "1":
        _start_http_to_https_redirect_daemon(int(_HUB_TLS["redirect_port"]), PUBLIC_ORIGIN)
c.JupyterHub.hub_ip = "0.0.0.0"
c.JupyterHub.hub_bind_url = "http://:8081"
# 实例容器里访问 hub API 用的地址（同一张 internal 网）
c.JupyterHub.hub_connect_ip = "hub"

# 登录后直接进自己的 DSH，不停留在 hub 首页
c.JupyterHub.redirect_to_server = True
c.Spawner.default_url = "/"
# 抬高 /hub/api/users 分页上限，防止 200+ 员工规模时用户目录与实例状态被默认 200 截断
try:
    _HUB_API_PAGE_LIMIT = max(200, int(os.environ.get("DSH_HUB_API_PAGE_LIMIT", "2000") or 2000))
except ValueError:
    _HUB_API_PAGE_LIMIT = 2000
try:
    _HUB_API_PAGE_MAX = max(_HUB_API_PAGE_LIMIT, int(os.environ.get("DSH_HUB_API_PAGE_MAX_LIMIT", "5000") or 5000))
except ValueError:
    _HUB_API_PAGE_MAX = max(_HUB_API_PAGE_LIMIT, 5000)
c.JupyterHub.api_page_default_limit = _HUB_API_PAGE_LIMIT
c.JupyterHub.api_page_max_limit = _HUB_API_PAGE_MAX

# ---- 实例：DockerSpawner ----
import re as _re
import urllib.parse
import zlib as _zlib
import docker as _docker_sdk
import docker.errors as docker_errors
from dockerspawner import DockerSpawner


def parse_port_range(raw_range: str, default: tuple[int, int] = (32300, 32499)) -> tuple[int, int]:
    """解析确定性高端口区间（如 32300-32499，严格限制在 30000~32767 内避免撞上 Linux 临时端口）。"""
    m = _re.match(r"^\s*(\d{4,5})\s*-\s*(\d{4,5})\s*$", str(raw_range or ""))
    if not m:
        return default
    lo, hi = int(m.group(1)), int(m.group(2))
    if lo < 10000 or hi > 65535 or lo > hi:
        return default
    return lo, hi


_PORT_ALLOC_LOCK = threading.Lock()
_PORT_RESERVATIONS: dict[tuple[str, int], tuple[str, float]] = {}
try:
    _PORT_RESERVATION_TTL_SEC = max(10.0, float(os.environ.get("DSH_PORT_RESERVATION_TTL_SEC", "60") or 60))
except ValueError:
    _PORT_RESERVATION_TTL_SEC = 60.0


def allocate_worker_host_port(
    client,
    username: str,
    port_range: tuple[int, int] = (32300, 32499),
    node_key: str = "",
) -> int:
    """在目标 Worker Docker 节点上为员工实例分配确定性高端口（加锁 + 短时在途预留防并发登录撞端口）。"""
    lo, hi = port_range
    span = hi - lo + 1
    cname = f"dsh-web-{username}"
    eff_node = str(node_key or getattr(client, "base_url", "") or "local").strip() or "local"
    now_mono = time.monotonic()

    with _PORT_ALLOC_LOCK:
        stale_keys = [k for k, (_, exp) in _PORT_RESERVATIONS.items() if exp <= now_mono]
        for sk in stale_keys:
            _PORT_RESERVATIONS.pop(sk, None)

        used: set[int] = set()
        try:
            for item in client.containers(all=True):
                names = [(n or "").lstrip("/") for n in (item.get("Names") or [])]
                ports = item.get("Ports") or []
                for p in ports:
                    pub = p.get("PublicPort")
                    if isinstance(pub, int) and lo <= pub <= hi:
                        if cname in names:
                            _PORT_RESERVATIONS[(eff_node, pub)] = (username, now_mono + _PORT_RESERVATION_TTL_SEC)
                            return pub
                        used.add(pub)
        except Exception:
            pass

        existing_reserved: int | None = None
        for (rk_node, rk_port), (rk_user, _) in _PORT_RESERVATIONS.items():
            if rk_node != eff_node or not (lo <= rk_port <= hi):
                continue
            if rk_user == username and rk_port not in used:
                existing_reserved = rk_port
            else:
                used.add(rk_port)

        if existing_reserved is not None:
            _PORT_RESERVATIONS[(eff_node, existing_reserved)] = (username, now_mono + _PORT_RESERVATION_TTL_SEC)
            return existing_reserved

        offset = _zlib.crc32(username.encode("utf-8")) % span
        for i in range(span):
            cand = lo + ((offset + i) % span)
            if cand not in used:
                _PORT_RESERVATIONS[(eff_node, cand)] = (username, now_mono + _PORT_RESERVATION_TTL_SEC)
                return cand
    raise RuntimeError(f"Worker 节点高端口池 {lo}-{hi} 已满，无法分配空闲端口")


WORKER_PORT_RANGE = parse_port_range(
    os.environ.get("DSH_WORKER_PORT_RANGE", "32300-32499"),
    default=(32300, 32499),
)
USER_DATA_ROOT = os.environ.get("DSH_USER_DATA_ROOT", "").strip().rstrip("/")
EXTRA_FONTS_DIR = os.environ.get("DSH_EXTRA_FONTS_DIR", "").strip().rstrip("/")


_WORKER_CLIENT_POOL_LOCK = threading.Lock()
_WORKER_CLIENT_POOL: dict[str, Any] = {}


def _get_pooled_worker_client(worker_url: str) -> Any:
    """按 Worker URL 维护线程安全的独立 APIClient 池，彻底规避 DockerSpawner.client 类级单例串台。"""
    clean_url = (worker_url or "").strip().rstrip("/")
    with _WORKER_CLIENT_POOL_LOCK:
        cli = _WORKER_CLIENT_POOL.get(clean_url)
        if cli is None:
            try:
                timeout_sec = max(5, int(os.environ.get("DSH_DOCKER_CLIENT_TIMEOUT", "30") or 30))
            except ValueError:
                timeout_sec = 30
            try:
                cli = _docker_sdk.APIClient(base_url=clean_url, timeout=timeout_sec)
            except TypeError:
                cli = _docker_sdk.APIClient(base_url=clean_url)
            _WORKER_CLIENT_POOL[clean_url] = cli
        return cli


def _locate_existing_worker_sync(
    username: str,
    worker_hosts: list[str],
    preferred_url: str = "",
) -> str:
    """只读探测用户既有容器所在 Worker（优先运行态；严禁写入 30s 在途调度预留，供 poll/stop 安全复用）。"""
    if not worker_hosts:
        return ""
    if len(worker_hosts) == 1:
        return worker_hosts[0]
    cname = f"dsh-web-{username}"
    fallback_host = ""
    ordered = list(worker_hosts)
    if preferred_url and preferred_url in ordered:
        ordered.remove(preferred_url)
        ordered.insert(0, preferred_url)
    for host_url in ordered:
        cli = None
        try:
            cli = _docker_sdk.APIClient(base_url=host_url, timeout=4)
            for item in cli.containers(all=True):
                names = [(n or "").lstrip("/") for n in (item.get("Names") or [])]
                if cname not in names:
                    continue
                if item.get("State") in ("running", "paused"):
                    return host_url
                if not fallback_host:
                    fallback_host = host_url
        except Exception:
            continue
        finally:
            if cli is not None and hasattr(cli, "close"):
                try:
                    cli.close()
                except Exception:
                    pass
    return fallback_host


def _cleanup_stale_containers_on_other_workers(
    username: str,
    target_worker_url: str,
    worker_hosts: list[str],
    logger=None,
) -> int:
    """共享 NFS 模式下在目标 Worker 创建新容器前，顺手清理其他 Worker 上同用户的非运行态残留容器。"""
    if not target_worker_url or len(worker_hosts) <= 1:
        return 0
    cname = f"dsh-web-{username}"
    removed = 0
    for host_url in worker_hosts:
        if host_url == target_worker_url:
            continue
        cli = None
        try:
            cli = _docker_sdk.APIClient(base_url=host_url, timeout=4)
            for item in cli.containers(all=True):
                names = [(n or "").lstrip("/") for n in (item.get("Names") or [])]
                if cname in names and item.get("State") not in ("running", "paused"):
                    cid = item.get("Id") or cname
                    cli.remove_container(cid, force=True)
                    removed += 1
        except Exception as exc:
            if logger is not None:
                logger.debug("[hub] 清理其他 Worker(%s) 残留容器 %s 跳过: %s", host_url, cname, exc)
        finally:
            if cli is not None and hasattr(cli, "close"):
                try:
                    cli.close()
                except Exception:
                    pass
    return removed


_WORKER_INFLIGHT_LOCK = threading.Lock()
_WORKER_INFLIGHT_ASSIGNMENTS: dict[str, tuple[str, float]] = {}
try:
    _WORKER_RESERVATION_TTL_SEC = max(5.0, float(os.environ.get("DSH_WORKER_RESERVATION_TTL_SEC", "30") or 30))
except ValueError:
    _WORKER_RESERVATION_TTL_SEC = 30.0


def select_worker_node_for_user(
    username: str,
    worker_hosts: list[str],
    *,
    api_client_factory=None,
    shared_storage: bool | None = None,
    logger=None,
) -> str:
    """在多台 Worker 节点池中按亲和性与负载均衡策略选择目标节点。

    - 共享存储模式（配置了 DSH_USER_DATA_ROOT / shared_storage=True）：
      仅在目标容器已运行（State=running）时保持原地亲和；跳过本机数据卷粘滞，
      叠加短时在途预留计数（防止并发预热/登录风暴瞬间全挤向同一节点），
      按 (running_users + inflight_users, -free_mem_mb_bucket, idx) 均衡调度至全部 Worker。
    - 本机卷模式（shared_storage=False）：
      沿用「既有容器亲和 -> 既有本机数据卷亲和 -> 最少运行实例」保护用户本地数据。
    """
    if not worker_hosts:
        return ""
    if len(worker_hosts) == 1:
        return worker_hosts[0]

    import logging as _logging
    import os as _os
    import threading as _threading
    import time as _time

    inflight_lock = globals().get("_WORKER_INFLIGHT_LOCK")
    if inflight_lock is None:
        inflight_lock = _threading.Lock()
        globals()["_WORKER_INFLIGHT_LOCK"] = inflight_lock
    inflight_map = globals().get("_WORKER_INFLIGHT_ASSIGNMENTS")
    if inflight_map is None:
        inflight_map = {}
        globals()["_WORKER_INFLIGHT_ASSIGNMENTS"] = inflight_map
    try:
        reservation_ttl = float(
            globals().get("_WORKER_RESERVATION_TTL_SEC")
            or _os.environ.get("DSH_WORKER_RESERVATION_TTL_SEC", "30")
            or 30
        )
    except (TypeError, ValueError):
        reservation_ttl = 30.0

    log = logger or _logging.getLogger("JupyterHub")
    if shared_storage is None:
        use_shared = bool(
            globals().get("USER_DATA_ROOT")
            or _os.environ.get("DSH_USER_DATA_ROOT", "").strip()
        )
    else:
        use_shared = bool(shared_storage)

    cname = f"dsh-web-{username}"
    if api_client_factory is not None:
        factory = api_client_factory
    else:
        def _default_factory(url: str):
            sdk = globals().get("_docker_sdk")
            if sdk is None:
                import docker as sdk  # type: ignore[no-redef]
            return sdk.APIClient(base_url=url, timeout=4)

        factory = _default_factory
    volume_match = ""
    probed: list[tuple[int, int, int, str]] = []
    running_by_host: dict[str, set[str]] = {}
    all_running_users: set[str] = set()

    for idx, host_url in enumerate(worker_hosts):
        cli = None
        try:
            cli = factory(host_url)
            all_ctrs = cli.containers(all=True)
            running_users = 0
            host_running_names: set[str] = set()
            for item in all_ctrs:
                names = [(n or "").lstrip("/") for n in (item.get("Names") or [])]
                is_running = item.get("State") in ("running", "paused")
                if cname in names:
                    if is_running or not use_shared:
                        with inflight_lock:
                            inflight_map.pop(username, None)
                        return host_url
                labels = item.get("Labels") or {}
                if (
                    is_running
                    and any(n.startswith("dsh-web-") for n in names)
                    and not labels.get("com.docker.compose.container-number")
                ):
                    running_users += 1
                    for nm in names:
                        if nm.startswith("dsh-web-"):
                            u_key = nm[len("dsh-web-"):]
                            host_running_names.add(u_key)
                            all_running_users.add(u_key)
            running_by_host[host_url] = host_running_names
            if not use_shared and not volume_match:
                vols = (cli.volumes(filters={"name": cname}) or {}).get("Volumes") or []
                if any(v.get("Name") == cname for v in vols):
                    volume_match = host_url

            free_mem_mb_bucket = 0
            info_fn = getattr(cli, "info", None)
            if callable(info_fn):
                try:
                    node_info = info_fn() or {}
                    if isinstance(node_info, dict):
                        raw_avail = node_info.get("MemAvailable") or node_info.get("MemFree") or 0
                        raw_total = node_info.get("MemTotal") or 0
                        if isinstance(raw_avail, (int, float)) and raw_avail > 0:
                            free_mb = int(raw_avail // (1024 * 1024)) if raw_avail > 1_000_000 else int(raw_avail)
                            free_mem_mb_bucket = max(0, free_mb // 512)
                        elif isinstance(raw_total, (int, float)) and raw_total > 0:
                            total_mb = int(raw_total // (1024 * 1024)) if raw_total > 1_000_000 else int(raw_total)
                            est_free_mb = max(0, total_mb - running_users * 2048)
                            free_mem_mb_bucket = est_free_mb // 512
                except Exception:
                    free_mem_mb_bucket = 0

            probed.append((running_users, -free_mem_mb_bucket, idx, host_url))
        except Exception as exc:
            log.warning(
                "[hub] 连接 Worker 节点 %s 失败，已跳过该节点参与本次调度: %s",
                host_url,
                exc,
            )
            continue
        finally:
            if cli is not None and hasattr(cli, "close"):
                try:
                    cli.close()
                except Exception:
                    pass

    if not use_shared and volume_match:
        return volume_match
    if probed:
        reachable_hosts = {t[3] for t in probed}
        now_mono = _time.monotonic()
        with inflight_lock:
            stale_users = [
                u for u, (h, exp) in inflight_map.items()
                if exp <= now_mono or u in all_running_users or h not in reachable_hosts
            ]
            for su in stale_users:
                inflight_map.pop(su, None)

            # 同用户在一次拉起流程内（start -> create_object）复用在途预留，避免中途抖动切节点
            existing = inflight_map.get(username)
            if existing and existing[0] in reachable_hosts:
                return existing[0]

            inflight_counts: dict[str, int] = {}
            for r_user, (r_host, _) in inflight_map.items():
                if r_user != username and r_host in reachable_hosts and r_user not in running_by_host.get(r_host, ()):
                    inflight_counts[r_host] = inflight_counts.get(r_host, 0) + 1

            ranked = [
                (running_u + inflight_counts.get(h_url, 0), neg_mem_bucket, idx_i, h_url)
                for (running_u, neg_mem_bucket, idx_i, h_url) in probed
            ]
            ranked.sort(key=lambda t: (t[0], t[1], t[2]))
            chosen = ranked[0][3]
            inflight_map[username] = (chosen, now_mono + reservation_ttl)
            return chosen
    log.warning(
        "[hub] 所有 Worker 节点 (%s) 均不可达，回退使用首个节点 %s",
        ", ".join(worker_hosts),
        worker_hosts[0],
    )
    return worker_hosts[0]


# Moby/Docker v20.10.18 起默认 seccomp profile 才加入 landlock_create_ruleset / landlock_add_rule / landlock_restrict_self；
# 旧版 Docker Engine（如 20.10.13）默认 seccomp 会对系统调用 444 返回 ENOSYS(errno=38)，导致实例 Landlock 硬检拒启。
_LANDLOCK_DEFAULT_SECCOMP_MIN_DOCKER = (20, 10, 18)
_WORKER_DOCKER_VERSIONS: dict[str, str] = {}
_SECCOMP_WARNED_WORKERS: set[str] = set()


def resolve_instance_seccomp_opt(mode: str, server_version: str = "") -> str | None:
    """按 DSH_INSTANCE_SECCOMP 策略与目标宿主机 Docker 版本决定是否追加 seccomp=unconfined。

    - default:    始终使用 Docker 默认 seccomp（最严，不降级）
    - unconfined: 显式追加 seccomp=unconfined（适用于定制发行版旧 seccomp）
    - auto(默认): Docker Engine < 20.10.18 自动放行以兼容 Landlock 沙箱，>= 20.10.18 保持默认 seccomp
    """
    import re as _re

    norm = (mode or "auto").strip().lower() or "auto"
    if norm == "default":
        return None
    if norm == "unconfined":
        return "seccomp=unconfined"
    if norm != "auto":
        return None
    m = _re.match(r"^\s*v?(\d+)\.(\d+)(?:\.(\d+))?", str(server_version or ""))
    if not m:
        return None
    parsed = (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))
    if parsed < _LANDLOCK_DEFAULT_SECCOMP_MIN_DOCKER:
        return "seccomp=unconfined"
    return None


async def wait_for_http_ready_fast(
    url: str,
    *,
    timeout: float = 180.0,
    ssl_context=None,
    fast_interval: float | None = None,
    fast_window: float | None = None,
    steady_interval: float | None = None,
    fetch_fn=None,
):
    """高频线性就绪探活：前 20s 每 150ms 探测一次，随后 500ms，消除 JupyterHub 默认指数退避造成的 2.5s~4.5s 空睡。"""
    budget = max(0.5, float(timeout or 180.0))
    dt_fast = max(
        0.02,
        float(
            os.environ.get("DSH_SPAWN_WAIT_FAST_INTERVAL", "0.15") or 0.15
            if fast_interval is None
            else fast_interval
        ),
    )
    win_fast = max(
        0.0,
        float(
            os.environ.get("DSH_SPAWN_WAIT_FAST_WINDOW", "20") or 20.0
            if fast_window is None
            else fast_window
        ),
    )
    dt_steady = max(
        0.05,
        float(
            os.environ.get("DSH_SPAWN_WAIT_STEADY_INTERVAL", "0.5") or 0.5
            if steady_interval is None
            else steady_interval
        ),
    )

    if fetch_fn is None:
        from tornado.httpclient import AsyncHTTPClient, HTTPRequest

        http_client = AsyncHTTPClient()

        async def _default_fetch(target_url: str, req_timeout: float):
            req_kwargs: dict = {
                "method": "GET",
                "follow_redirects": False,
                "connect_timeout": min(1.5, max(0.2, req_timeout)),
                "request_timeout": min(2.5, max(0.3, req_timeout)),
            }
            if ssl_context is not None:
                req_kwargs["ssl_options"] = ssl_context
            return await http_client.fetch(HTTPRequest(target_url, **req_kwargs), raise_error=False)

        probe_once = _default_fetch
    else:
        probe_once = fetch_fn

    started = time.monotonic()
    deadline = started + budget
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f"Server at {url} didn't respond in {budget} seconds")
        try:
            resp = await probe_once(url, remaining)
            code = int(getattr(resp, "code", 599) or 599)
            if 100 <= code < 500:
                return resp
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            err_code = int(getattr(exc, "code", 0) or 0)
            if 100 <= err_code < 500:
                return getattr(exc, "response", None) or True
        now = time.monotonic()
        if now >= deadline:
            raise TimeoutError(f"Server at {url} didn't respond in {budget} seconds")
        elapsed = now - started
        step = dt_fast if elapsed < win_fast else dt_steady
        await asyncio.sleep(min(step, max(0.01, deadline - now)))


class IntranetSpawner(DockerSpawner):
    """实例先挂 internal。启动前再接 egress，支持单机 docker.sock 与多节点 DSH_DOCKER_HOSTS 自动调度。"""

    _selected_worker_url: str = ""

    @property
    def client(self):
        if self._selected_worker_url:
            return _get_pooled_worker_client(self._selected_worker_url)
        if WORKER_DOCKER_HOSTS:
            return _get_pooled_worker_client(WORKER_DOCKER_HOSTS[0])
        return super().client

    def _bind_worker_url(self, worker_url: str) -> None:
        clean_url = (worker_url or "").strip().rstrip("/")
        self._selected_worker_url = clean_url
        if not self._selected_worker_url:
            return
        self.client_kwargs = {"base_url": self._selected_worker_url}
        explicit_connect_ip = os.environ.get("DSH_WORKER_CONNECT_IP", "").strip()
        overlay_mode = os.environ.get("DSH_WORKER_OVERLAY", "").strip() == "1"
        parsed = urllib.parse.urlparse(self._selected_worker_url)
        if parsed.scheme in ("tcp", "http", "https") and parsed.hostname and not overlay_mode:
            # 远程 TCP Worker（无论单台还是多台）无 Overlay 网络时，统一经宿主映射高端口回连 Worker 内网 IP
            self.use_internal_ip = False
            self.host_ip = "0.0.0.0"
        if explicit_connect_ip and len(WORKER_DOCKER_HOSTS) == 1:
            self.host_ip = explicit_connect_ip

    def _has_shared_user_data(self) -> bool:
        return bool(USER_DATA_ROOT or os.environ.get("DSH_USER_DATA_ROOT", "").strip())

    async def _locate_existing_worker(self) -> str:
        """只读定位用户既有容器所在 Worker，绝不写入调度在途预留。"""
        if not WORKER_DOCKER_HOSTS:
            return ""
        if len(WORKER_DOCKER_HOSTS) == 1:
            self._bind_worker_url(WORKER_DOCKER_HOSTS[0])
            return WORKER_DOCKER_HOSTS[0]
        found = await asyncio.to_thread(
            _locate_existing_worker_sync,
            self.user.name,
            WORKER_DOCKER_HOSTS,
            self._selected_worker_url,
        )
        if found:
            self._bind_worker_url(found)
        return found

    async def _select_worker_for_spawn(self) -> str:
        """为本次拉起重新评估最佳 Worker 节点；共享 NFS 模式下不盲从陈旧 saved_host 粘滞。"""
        if not WORKER_DOCKER_HOSTS:
            return ""
        if len(WORKER_DOCKER_HOSTS) == 1:
            self._bind_worker_url(WORKER_DOCKER_HOSTS[0])
            return WORKER_DOCKER_HOSTS[0]
        chosen = await asyncio.to_thread(
            select_worker_node_for_user,
            self.user.name,
            WORKER_DOCKER_HOSTS,
            shared_storage=self._has_shared_user_data(),
            logger=getattr(self, "log", None),
        )
        self._bind_worker_url(chosen)
        return chosen

    def get_state(self):
        state = super().get_state()
        if self._selected_worker_url:
            state["worker_docker_host"] = self._selected_worker_url
        return state

    def load_state(self, state):
        super().load_state(state)
        saved_host = str((state or {}).get("worker_docker_host") or "").strip().rstrip("/")
        if saved_host and (not WORKER_DOCKER_HOSTS or saved_host in WORKER_DOCKER_HOSTS):
            self._bind_worker_url(saved_host)

    async def start(self):
        _remove_paused_user_from_map(self.user.name)
        if WORKER_DOCKER_HOSTS and (
            (self._has_shared_user_data() and len(WORKER_DOCKER_HOSTS) > 1)
            or not self._selected_worker_url
        ):
            await self._select_worker_for_spawn()
        try:
            return await super().start()
        except Exception:
            with _WORKER_INFLIGHT_LOCK:
                _WORKER_INFLIGHT_ASSIGNMENTS.pop(self.user.name, None)
            raise

    def _best_effort_unpause_before_stop(self) -> None:
        """Docker Engine 禁止对 Paused 状态容器直接 stop（报 409），停止前必须先尽力 unpause。"""
        target_id = getattr(self, "container_id", "") or getattr(self, "container_name", "")
        if not target_id:
            return
        cli = self.client
        unpause_fn = getattr(cli, "unpause", None) or getattr(cli, "unpause_container", None)
        if not callable(unpause_fn):
            return
        try:
            info = cli.inspect_container(target_id) if hasattr(cli, "inspect_container") else {}
            if isinstance(info, dict) and not ((info.get("State") or {}).get("Paused")):
                return
        except Exception:
            pass
        try:
            unpause_fn(target_id)
        except Exception:
            pass

    async def stop(self, now=False):
        _remove_paused_user_from_map(self.user.name)
        if WORKER_DOCKER_HOSTS:
            found = await self._locate_existing_worker()
            if not found and not self._selected_worker_url:
                with _WORKER_INFLIGHT_LOCK:
                    _WORKER_INFLIGHT_ASSIGNMENTS.pop(self.user.name, None)
                return None
        try:
            await asyncio.to_thread(self._best_effort_unpause_before_stop)
            return await super().stop(now=now)
        finally:
            _remove_paused_user_from_map(self.user.name)
            with _WORKER_INFLIGHT_LOCK:
                _WORKER_INFLIGHT_ASSIGNMENTS.pop(self.user.name, None)

    async def get_ip_and_port(self):
        ip, port = await super().get_ip_and_port()
        if not self.use_internal_ip and ip in ("0.0.0.0", "127.0.0.1", "localhost", "") and self._selected_worker_url:
            explicit_ip = os.environ.get("DSH_WORKER_CONNECT_IP", "").strip() if len(WORKER_DOCKER_HOSTS) == 1 else ""
            parsed_host = urllib.parse.urlparse(self._selected_worker_url).hostname or ""
            target_ip = explicit_ip or parsed_host
            if target_ip:
                return target_ip, port
        return ip, port

    async def get_object(self):
        if WORKER_DOCKER_HOSTS and not self._selected_worker_url:
            found = await self._locate_existing_worker()
            if not found:
                return None
        return await super().get_object()

    def _apply_seccomp_compat(self) -> None:
        mode = (os.environ.get("DSH_INSTANCE_SECCOMP") or "auto").strip().lower() or "auto"
        worker_key = self._selected_worker_url or "local"
        ver = _WORKER_DOCKER_VERSIONS.get(worker_key, "")
        if mode == "auto" and not ver:
            try:
                ver = str((self.client.version() or {}).get("Version") or "").strip()
                if ver:
                    _WORKER_DOCKER_VERSIONS[worker_key] = ver
            except Exception:
                ver = ""
        seccomp_opt = resolve_instance_seccomp_opt(mode, ver)
        hc = dict(self.extra_host_config or {})
        existing = [
            str(x) for x in (hc.get("security_opt") or []) if str(x) != "seccomp=unconfined"
        ]
        if seccomp_opt:
            existing.append(seccomp_opt)
            hc["security_opt"] = existing
            if worker_key not in _SECCOMP_WARNED_WORKERS:
                _SECCOMP_WARNED_WORKERS.add(worker_key)
                self.log.warning(
                    "[hub] Worker(%s) Docker=%s 启用 %s（DSH_INSTANCE_SECCOMP=%s）以放行内核 Landlock 沙箱；"
                    "Docker < 20.10.18 建议后续升级宿主机 Docker Engine 至 20.10.18+",
                    worker_key,
                    ver or "unknown",
                    seccomp_opt,
                    mode,
                )
        elif existing:
            hc["security_opt"] = existing
        else:
            hc.pop("security_opt", None)
        self.extra_host_config = hc

    async def create_object(self):
        if WORKER_DOCKER_HOSTS and not self._selected_worker_url:
            await self._select_worker_for_spawn()
        if self._has_shared_user_data() and len(WORKER_DOCKER_HOSTS) > 1 and self._selected_worker_url:
            await asyncio.to_thread(
                _cleanup_stale_containers_on_other_workers,
                self.user.name,
                self._selected_worker_url,
                WORKER_DOCKER_HOSTS,
                getattr(self, "log", None),
            )
        if self.environment is None:
            self.environment = {}
        # 目标 Worker 已绑定，此时再查询该 Worker 本地的 dsh-web-egress 网关 IP，彻底避免跨节点错配 CCE01 网关
        self.environment["DSH_EGRESS_GATEWAY"] = await asyncio.to_thread(
            _egress_gateway, self
        )
        safe_u = _re.sub(r"[^a-zA-Z0-9._-]", "_", self.user.name) or "user"
        vols: dict = {f"dsh-web-{self.user.name}": "/home/dsh"}
        if USER_DATA_ROOT:
            # 热冷存储分置：仅将工作空间与轻量会话状态绑定至共享存储（如 NFSv4），node_modules 与浏览器锁保留在本机卷
            vols[f"{USER_DATA_ROOT}/{safe_u}/workspace"] = {"bind": "/home/dsh/工作空间", "mode": "rw"}
            vols[f"{USER_DATA_ROOT}/{safe_u}/state"] = {"bind": "/home/dsh/.dsh-persist", "mode": "rw"}
            self.environment["DSH_PERSIST_STATE_DIR"] = "/home/dsh/.dsh-persist"
        if EXTRA_FONTS_DIR:
            vols[EXTRA_FONTS_DIR] = {"bind": "/opt/dsh-fonts", "mode": "ro"}
        self.volumes = vols

        if not self.use_internal_ip:
            alloc_port = await asyncio.to_thread(
                allocate_worker_host_port,
                self.client,
                self.user.name,
                WORKER_PORT_RANGE,
                self._selected_worker_url or "local",
            )
            hc = dict(self.extra_host_config or {})
            hc["port_bindings"] = {self.port: (self.host_ip or "0.0.0.0", alloc_port)}
            self.extra_host_config = hc
        ck = dict(getattr(self, "extra_create_kwargs", None) or {})
        lbls = dict(ck.get("labels") or {})
        lbls["dsh.username"] = self.user.name
        ck["labels"] = lbls
        self.extra_create_kwargs = ck
        await asyncio.to_thread(self._apply_seccomp_compat)
        # 回收（stop+remove）还没走完名字仍占用时撞上重建：等尸体被清
        # 或自己强删（同名只会是本实例的旧容器），不能让页面吃 500。
        for attempt in range(15):
            try:
                return await super().create_object()
            except docker_errors.APIError as exc:
                if exc.status_code != 409:
                    raise
                try:
                    await asyncio.to_thread(
                        self.client.remove_container,
                        self.container_name,
                        force=True,
                    )
                except Exception:
                    pass
                await asyncio.sleep(2)
        return await super().create_object()

    async def start_object(self):
        network = os.environ.get("DSH_EGRESS_NETWORK", "dsh-web-egress")
        try:
            await asyncio.to_thread(
                self.client.connect_container_to_network,
                self.container_id,
                network,
            )
        except Exception as exc:
            err_low = str(exc).lower()
            if "already" in err_low:
                pass
            else:
                not_found_cls = getattr(docker_errors, "NotFound", ())
                is_not_found = (
                    getattr(exc, "status_code", None) == 404
                    or (isinstance(not_found_cls, type) and isinstance(exc, not_found_cls))
                    or "not found" in err_low
                )
                if not self.use_internal_ip and is_not_found:
                    self.log.warning(
                        "[hub] Worker(%s) 缺少出站网络 %s，正在自动创建并重挂",
                        self._selected_worker_url or "local",
                        network,
                    )
                    await asyncio.to_thread(
                        self.client.create_network,
                        network,
                        driver="bridge",
                    )
                    try:
                        await asyncio.to_thread(
                            self.client.connect_container_to_network,
                            self.container_id,
                            network,
                        )
                    except Exception as exc2:
                        if "already" not in str(exc2).lower():
                            raise
                else:
                    raise
        return await super().start_object()

    async def wait_up(self, http=False, *args, **kwargs):
        if args:
            return await super().wait_up(http, *args, **kwargs)
        if kwargs or not http:
            return await super().wait_up(http=http, **kwargs)
        server = getattr(self, "server", None)
        url = str(getattr(server, "url", "") or "").strip() if server is not None else ""
        if not url:
            return await super().wait_up(http=http)
        get_ssl = getattr(self, "get_ssl_context", None)
        ssl_ctx = get_ssl() if callable(get_ssl) else None
        timeout_sec = float(getattr(self, "http_timeout", 180) or 180)
        return await wait_for_http_ready_fast(
            url,
            timeout=timeout_sec,
            ssl_context=ssl_ctx,
        )


c.JupyterHub.spawner_class = IntranetSpawner
try:
    _CONCURRENT_SPAWN_LIMIT = max(1, int(os.environ.get("DSH_CONCURRENT_SPAWN_LIMIT", "12") or 12))
except ValueError:
    _CONCURRENT_SPAWN_LIMIT = 12
c.JupyterHub.concurrent_spawn_limit = _CONCURRENT_SPAWN_LIMIT
c.DockerSpawner.image = INSTANCE_IMAGE
c.DockerSpawner.network_name = INTERNAL_NETWORK
c.DockerSpawner.use_internal_ip = True
if len(WORKER_DOCKER_HOSTS) == 1:
    c.DockerSpawner.client_kwargs = {"base_url": WORKER_DOCKER_HOSTS[0]}
    _w0_parsed = urllib.parse.urlparse(WORKER_DOCKER_HOSTS[0])
    _w0_overlay = os.environ.get("DSH_WORKER_OVERLAY", "").strip() == "1"
    if _w0_parsed.scheme in ("tcp", "http", "https") and _w0_parsed.hostname and not _w0_overlay:
        c.DockerSpawner.use_internal_ip = False
        c.DockerSpawner.host_ip = "0.0.0.0"
    _worker_connect_ip = os.environ.get("DSH_WORKER_CONNECT_IP", "").strip()
    if _worker_connect_ip:
        c.DockerSpawner.host_ip = _worker_connect_ip
c.DockerSpawner.remove = True
c.DockerSpawner.name_template = "dsh-web-{username}"
# 每用户一个持久卷：DSH 数据目录（含 cookie 签名密钥、会话历史）和工作区都在里面
c.DockerSpawner.volumes = {"dsh-web-{username}": "/home/dsh"}
c.Spawner.port = 8888
c.Spawner.poll_interval = int(os.environ.get("DSH_SPAWN_POLL_INTERVAL", "2"))
# 并发拉起风暴里实例就绪慢于单发起：90s 在 A9 满载时不够；
# 冷环境（CI runner、低配机）更慢，部署可用 DSH_SPAWN_HTTP_TIMEOUT 加预算
c.Spawner.http_timeout = int(os.environ.get("DSH_SPAWN_HTTP_TIMEOUT", "180"))
c.Spawner.cmd = ["/opt/dsh-web/start.sh"]
# NET_ADMIN 只给实例自己的 netns 配 iptables（internal 分段），非特权模式；默认 pids_limit=512 防 fork 炸弹
try:
    _INSTANCE_PIDS_LIMIT = max(64, int(os.environ.get("DSH_INSTANCE_PIDS_LIMIT", "512") or 512))
except ValueError:
    _INSTANCE_PIDS_LIMIT = 512
c.DockerSpawner.extra_host_config = {
    "cap_add": ["NET_ADMIN"],
    "pids_limit": _INSTANCE_PIDS_LIMIT,
}

def normalize_hub_connect_url(raw_url: str) -> str:
    """规范化实例回连 Hub API 的源地址：去除尾部斜杠及误填的 /hub/api 或 /hub 后缀。

    JupyterHub Spawner.hub_connect_url 仅接收源地址（如 http://<CORE_HOST_IP>:32101），
    并在注入 JUPYTERHUB_API_URL 时自动追加 /hub/api；若误带 /hub/api 会拼出 /hub/api/hub/api 导致 OAuth 404/500。
    """
    cleaned = str(raw_url or "").strip().rstrip("/")
    while cleaned:
        lower = cleaned.lower()
        if lower.endswith("/hub/api"):
            cleaned = cleaned[:-8].rstrip("/")
        elif lower.endswith("/hub"):
            cleaned = cleaned[:-4].rstrip("/")
        else:
            break
    return cleaned


_inst_hub_api_url = normalize_hub_connect_url(os.environ.get("DSH_INSTANCE_HUB_API_URL", ""))
if _inst_hub_api_url:
    c.Spawner.hub_connect_url = _inst_hub_api_url

_inst_platform_url = (
    os.environ.get("DSH_INSTANCE_PLATFORM_URL", "").strip().rstrip("/")
    or PLATFORM_INTERNAL_URL
)
_inst_egress_proxy_url = (
    os.environ.get("DSH_INSTANCE_EGRESS_PROXY_URL", "").strip()
    or os.environ.get("DSH_EGRESS_PROXY_URL", "http://egress-proxy:3128")
)
for _svc_def in c.JupyterHub.services:
    if isinstance(_svc_def, dict) and _svc_def.get("name") == "dsh-guardian":
        _svc_env = _svc_def.setdefault("environment", {})
        _svc_env["DSH_INSTANCE_EGRESS_PROXY_URL"] = _inst_egress_proxy_url
        _svc_env["DSH_EGRESS_PROXY_URL"] = _inst_egress_proxy_url
        _svc_env["DSH_INSTANCE_PLATFORM_URL"] = _inst_platform_url
        _svc_env["DSH_INSTANCE_HUB_API_URL"] = _inst_hub_api_url
        break
def resolve_instance_llm_base_url(base_url_env: str = "", legacy_gateway_env: str = "") -> str:
    """解析个人工作台实例默认大模型接口地址。

    默认统一走容器本机回环 http://127.0.0.1:18935/api/open/v1/llm/v1（经 DSH_PLATFORM_URL 转发至平台开放能力网关），
    从而在单机与跨节点部署下均完整享受前置快速决策路由、思考参数透传、非标准完整路径模型直连均衡与统一审计。
    仅当显式配置 DSH_INSTANCE_LLM_BASE_URL，或 DSH_INSTANCE_LLM_GATEWAY_URL 本身已指向 /api/open/v1/llm 时才覆盖；
    历史跨机配置若残留直连 LiteLLM 的 DSH_INSTANCE_LLM_GATEWAY_URL=http://<IP>:32104/v1，自动收敛回本机回环避免绕过网关。
    """
    explicit = str(base_url_env or "").strip().rstrip("/")
    if explicit:
        return explicit
    legacy = str(legacy_gateway_env or "").strip().rstrip("/")
    if legacy and "/api/open/v1/llm" in legacy.lower():
        return legacy
    if legacy:
        logging.getLogger("JupyterHub").info(
            "检测到历史直连模型网关配置 DSH_INSTANCE_LLM_GATEWAY_URL=%s，实例已自动收敛至本机回环 "
            "http://127.0.0.1:18935/api/open/v1/llm/v1（经平台开放能力网关支持非标准完整路径模型与前置路由；"
            "如需强制直连请显式设置 DSH_INSTANCE_LLM_BASE_URL）",
            legacy,
        )
    return "http://127.0.0.1:18935/api/open/v1/llm/v1"


_inst_llm_gateway_url = resolve_instance_llm_base_url(
    os.environ.get("DSH_INSTANCE_LLM_BASE_URL", ""),
    os.environ.get("DSH_INSTANCE_LLM_GATEWAY_URL", ""),
)
_inst_model_list = DSH_MODEL_LIST
try:
    with urllib.request.urlopen(f"{PLATFORM_INTERNAL_URL}/api/public/config", timeout=2) as _pub_resp:
        _pub_cfg = json.loads(_pub_resp.read())
    _merged_models = list(json.loads(DSH_MODEL_LIST))
    _by_id = {m["id"]: m for m in _merged_models if isinstance(m, dict) and m.get("id")}
    for _ct in (_pub_cfg.get("chat_model_tiers") or []) + (_pub_cfg.get("all_enabled_model_tiers") or []):
        if isinstance(_ct, dict) and _ct.get("id"):
            _cid = str(_ct["id"])
            _cwin = int(_ct.get("contextWindow") or _ct.get("context_window") or 128000)
            _cname = str(_ct.get("full_name") or _ct.get("name") or _cid)
            if _cid in _by_id:
                if _cwin >= 4096:
                    _by_id[_cid]["contextWindow"] = _cwin
                if _cname:
                    _by_id[_cid]["name"] = _cname
            else:
                _item = {"id": _cid, "name": _cname, "contextWindow": _cwin}
                _merged_models.append(_item)
                _by_id[_cid] = _item
    for _tid in (_pub_cfg.get("all_enabled_model_tier_ids") or []):
        _clean_tid = str(_tid or "").strip()
        if _clean_tid and _clean_tid not in _by_id:
            _item = {"id": _clean_tid, "name": _clean_tid, "contextWindow": 128000}
            _merged_models.append(_item)
            _by_id[_clean_tid] = _item
    _inst_model_list = json.dumps(_merged_models, ensure_ascii=False)
except Exception:
    _inst_model_list = DSH_MODEL_LIST
_inst_npm_registry = (
    os.environ.get("DSH_INSTANCE_NPM_REGISTRY", "").strip().rstrip("/")
    or os.environ.get("DSH_NPM_REGISTRY", "http://verdaccio:4873").rstrip("/")
)
_inst_pypi_url = (
    os.environ.get("DSH_INSTANCE_PYPI_URL", "").strip().rstrip("/")
    or os.environ.get("DSH_PYPI_INTERNAL_URL", "http://pypi:8080").rstrip("/")
)
_inst_plugin_index_url = (
    os.environ.get("DSH_INSTANCE_PLUGIN_INDEX_URL", "").strip()
    or (
        f"{_inst_platform_url}/plugin-index.json"
        if os.environ.get("DSH_INSTANCE_PLATFORM_URL", "").strip()
        else os.environ.get("DSH_PLUGIN_INDEX_URL", "")
    )
)

# 传给实例的环境：对外来源（实例据此算 --public-url / --trusted-host）
c.DockerSpawner.environment = {
    "DSH_PUBLIC_ORIGIN": PUBLIC_ORIGIN,
    "DSH_TRUSTED_HOSTS": os.environ.get("DSH_TRUSTED_HOSTS", ""),
    "DSH_MODEL_BASE_URL": _inst_llm_gateway_url,
    "DSH_MODEL_LIST": _inst_model_list,
    # 平台后端内网地址（单机走容器网，跨机 Worker 可设 DSH_INSTANCE_PLATFORM_URL）
    "DSH_PLATFORM_URL": _inst_platform_url,
    # 受控双模出站代理网关地址（供容器与受控浏览器统一走代理出站）
    "DSH_EGRESS_PROXY_URL": _inst_egress_proxy_url,
    # 已注册服务的地址表：实例用它放行 internal + 插件发现端点
    "DSH_SERVICE_URLS": json.dumps(DSH_SERVICE_URLS, ensure_ascii=False),
    # 场景插件等 headless 补位插入表（通用机制，底座不写死任何场景名）
    "DSH_HEADLESS_INSERTS": os.environ.get("DSH_HEADLESS_INSERTS", ""),
    # 系统必须件预装名单（平台骨架：对话/资料库/工具箱/受控浏览器实况/个人设置/默认模型）
    "DSH_PLUGINS": os.environ.get("DSH_PLUGINS", "dsh-web-nav dsh-web-library dsh-web-market dsh-web-browser-sidebar dsh-web-entry-menu dsh-web-default-model"),
    "DSH_PLUGIN_INDEX_URL": _inst_plugin_index_url,
    # pnpm / pip 默认内网离线源（跨机 Worker 支持 DSH_INSTANCE_* 寻址）
    "DSH_NPM_REGISTRY": _inst_npm_registry,
    "DSH_PYPI_INTERNAL_URL": _inst_pypi_url,
    # 官方 ISC_SSO 源地址（供实例内统一认证识别，不含任何口令凭据）
    "DSH_IDP": os.environ.get("DSH_IDP", ""),
    "DSH_ISC_BASE": os.environ.get("DSH_ISC_BASE", ""),
    "DSH_ISC_PUBLIC_BASE": os.environ.get("DSH_ISC_PUBLIC_BASE", ""),
    # 运行配置随部署 .env 定死
    "DSH_PRODUCT_NAME": os.environ.get("DSH_PRODUCT_NAME", "渝电小信"),
    "DSH_WELCOME_NOTICE_VERSION": os.environ.get(
        "DSH_WELCOME_NOTICE_VERSION", "2026-09-28.1"),
    "DSH_DEFAULT_MODEL": os.environ.get("DSH_DEFAULT_MODEL", "dsh-fast"),
    # 受控无头浏览器无任务闲置多久自动停（ms），默认 120000（2 分钟），0=不回收
    "DSH_BROWSER_IDLE_MS": os.environ.get("DSH_BROWSER_IDLE_MS", "120000"),
    # 旧内核（<5.13 无 Landlock，如华为云 EulerOS 2.0 5.10）显式兼容降级开关（默认 0 保持硬门禁）
    "DSH_ALLOW_NO_LANDLOCK": os.environ.get("DSH_ALLOW_NO_LANDLOCK", "0"),
    # 受限内核无 iptables/xt_conntrack 模块时显式降级开关（默认 0 保持默认拒绝硬门禁）
    "DSH_ALLOW_NO_IPTABLES": os.environ.get("DSH_ALLOW_NO_IPTABLES", "0"),
}

# 每个用户一把虚拟密钥：首次启动实例时向网关签发，存持久卷复用。
# 实例环境只有这把虚拟密钥；真实上游密钥只在 model-gateway 容器里。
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

    with _KEYS_LOCK:
        try:
            with open(_KEYS_PATH) as f:
                keys = json.load(f)
        except (OSError, ValueError):
            keys = {}
        if username in keys:
            return keys[username]
        keys[username] = key
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(_KEYS_PATH))
        with os.fdopen(fd, "w") as f:
            json.dump(keys, f)
        os.replace(tmp, _KEYS_PATH)
        return key


def _post_audit(action, actor, target="account"):
    """记到平台审计。平台暂时不可达时不挡登录和启停。"""
    try:
        req = urllib.request.Request(
            f"{PLATFORM_INTERNAL_URL}/api/audit",
            data=json.dumps(
                {"action": action, "actor": actor, "target": target, "detail": {}}
            ).encode(),
            headers={
                "Authorization": f"token {PLATFORM_API_TOKEN}",
                "Content-Type": "application/json",
            },
        )
        urllib.request.urlopen(req, timeout=5).read()
    except Exception as exc:
        print(f"[dsh-web] 审计 {action} 没记上: {exc}", file=sys.stderr)


def _post_audit_async(action, actor, target="account"):
    """非阻塞异步投递审计请求，绝不让平台慢响应拖住 Tornado 主事件循环。"""
    try:
        from tornado.ioloop import IOLoop

        loop = IOLoop.current(instance=False)
        if loop is not None:
            loop.spawn_callback(asyncio.to_thread, _post_audit, action, actor, target)
            return
    except Exception:
        pass
    threading.Thread(
        target=_post_audit,
        args=(action, actor, target),
        name=f"dsh-audit-{action}",
        daemon=True,
    ).start()


intranet_auth.AUDIT_HOOK = lambda action, actor: _post_audit_async(action, actor)

# ISC 模式同款：登录成功记一行 login。两种认证只激活一个，
# 钩子都挂无妨——IscCasAuthenticator / IscCasDirectAuthenticator 仅在 ISC 模式被走到。
import isc_auth  # noqa: E402

isc_auth.AUDIT_HOOK = lambda action, actor: _post_audit_async(action, actor)


def _install_logout_audit():
    from jupyterhub.handlers.login import LogoutHandler

    if getattr(LogoutHandler.get, "_dsh_audit", False):
        return
    orig = LogoutHandler.get

    async def get(self, *args, **kwargs):
        user = self.current_user
        if user is not None:
            _post_audit_async("logout", user.name)
        # 登出清平台会话 cookie（名字与 platform app main.py 的
        # SESSION_COOKIE 同一枚，全平台服务共用）。不清的话同一
        # 浏览器换人登录，服务侧还顶着上一人的身份（24h 残留）。
        self.clear_cookie("dsh-platform-session", path="/")
        return await orig(self, *args, **kwargs)

    get._dsh_audit = True
    LogoutHandler.get = get


_install_logout_audit()

_KEEP_ALIVE_CACHE = {"ts": 0.0, "users": set()}
_KEEP_ALIVE_LOCK = threading.Lock()


def _fetch_keep_alive_users() -> set[str]:
    """向平台后端读取开启了「常驻保活」且有效准入的用户名单（缓存 15s），防止 idle-culler 误停保活实例。"""
    now = time.monotonic()
    with _KEEP_ALIVE_LOCK:
        if now - _KEEP_ALIVE_CACHE["ts"] < 15.0:
            return set(_KEEP_ALIVE_CACHE["users"])
    try:
        req = urllib.request.Request(
            f"{PLATFORM_INTERNAL_URL}/api/internal/keep-alive",
            headers={"Authorization": f"token {PLATFORM_API_TOKEN}"},
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read())
        users = {
            str(u).strip()
            for u in (data.get("usernames") or [])
            if str(u).strip()
        }
        with _KEEP_ALIVE_LOCK:
            _KEEP_ALIVE_CACHE["ts"] = now
            _KEEP_ALIVE_CACHE["users"] = users
        return set(users)
    except Exception:
        with _KEEP_ALIVE_LOCK:
            return set(_KEEP_ALIVE_CACHE["users"])


def _install_keep_alive_cull_guard():
    try:
        from jupyterhub.apihandlers.users import UserServerAPIHandler
    except Exception:
        return
    if getattr(UserServerAPIHandler.delete, "_dsh_keep_alive_guard", False):
        return
    orig_delete = UserServerAPIHandler.delete

    async def delete(self, user_name, server_name="", *args, **kwargs):
        caller = getattr(self.current_user, "name", "") or ""
        if caller == "dsh-idle-culler":
            keep_set = await asyncio.to_thread(_fetch_keep_alive_users)
            if user_name in keep_set:
                self.set_status(204)
                self.finish()
                return
            if user_name in _read_paused_users_map() or await asyncio.to_thread(_is_pause_pool_enabled_live):
                # 弹性冻结池启用或目标容器仍处于待解冻冻结态时，由 guardian 统一管控，避免 idle-culler 冲突误杀
                self.set_status(204)
                self.finish()
                return
        return await orig_delete(self, user_name, server_name, *args, **kwargs)

    delete._dsh_keep_alive_guard = True
    UserServerAPIHandler.delete = delete


_install_keep_alive_cull_guard()


_HUB_SERVICE_API_PATH_RE = _re.compile(r"^/(?:hub/)?services/[^/]+/(?:api(?:/|$)|healthz$)", _re.I)


def is_hub_service_api_request(path_or_uri: str, accept_header: str = "") -> bool:
    """识别打到 Hub 层但属于 /services/<svc>/api/*（或 /healthz）的接口请求，避免回落渲染 HTML 门户错误页。"""
    clean_path = str(path_or_uri or "").split("?", 1)[0].strip()
    if _HUB_SERVICE_API_PATH_RE.match(clean_path):
        return True
    if clean_path.startswith(("/services/", "/hub/services/")) and "application/json" in str(accept_header or "").lower():
        return True
    return False


def _install_service_api_json_error_guard():
    """当场景服务尚未挂载进 CHP 或发生代理异常时，对 /services/<svc>/api/* 严格返回结构化 JSON 而非 HTML 页面。"""
    try:
        from jupyterhub.handlers.base import BaseHandler
    except Exception:
        return
    if getattr(BaseHandler.write_error, "_dsh_json_api_guard", False):
        return
    orig_write_error = BaseHandler.write_error

    def write_error(self, status_code, **kwargs):
        req = getattr(self, "request", None)
        req_path = getattr(req, "path", "") or getattr(req, "uri", "") if req is not None else ""
        accept_hdr = (req.headers.get("Accept") if req is not None and getattr(req, "headers", None) else "") or ""
        if is_hub_service_api_request(req_path, accept_hdr):
            self.set_header("Content-Type", "application/json; charset=utf-8")
            self.set_header("Cache-Control", "no-store")
            msg = f"业务服务接口暂未挂载或不可达（HTTP {status_code}），请稍后重试或切换同源应用网关"
            self.finish(json.dumps({"error": msg, "status_code": int(status_code)}, ensure_ascii=False))
            return
        return orig_write_error(self, status_code, **kwargs)

    write_error._dsh_json_api_guard = True
    BaseHandler.write_error = write_error


_install_service_api_json_error_guard()


def is_internal_oauth_rbac_authorized(handler, user, oauth_client, requested_scopes=None) -> bool:
    """判断内部 OAuth 客户端是否已通过 JupyterHub RBAC 范围校验并可免除英文 Authorize 二次确认页。

    安全边界（绝不放宽跨实例访问红线）：
    1. 仅限 Hub 内部受控客户端：`jupyterhub-user-*`（绑定 spawner）或 `service-*`（绑定 service）；
       任何未知或外部第三方客户端一律返回 False（保留确认页）。
    2. 必须二次调用 `handler.get_scope_filter` 核验当前登录用户确实持有目标实例 `access:servers`
       （本人实例或持 `platform-admin` 角色的只读巡检员）或目标服务 `access:services` 权限；
       普通员工访问他人 `/user/<other>/` 因无 `access:servers` 范围，在 `OAuthAuthorizeHandler.get`
       前置校验即返回 HTTP 403，且本函数亦严格返回 False。
    3. 若存在 ORM 上下文，进一步复核 `requested_scopes` 无任何超出当前用户 RBAC 角色的越权 scope。
    """
    if user is None or oauth_client is None:
        return False
    client_id = str(getattr(oauth_client, "identifier", "") or "").strip()
    spawner = getattr(oauth_client, "spawner", None)
    service = getattr(oauth_client, "service", None)
    get_filter = getattr(handler, "get_scope_filter", None)
    if not callable(get_filter):
        return False

    if client_id.startswith("jupyterhub-user-") and spawner is not None:
        scope_filter = get_filter("access:servers")
        if not callable(scope_filter) or not scope_filter(spawner, kind="server"):
            return False
    elif client_id.startswith("service-") and service is not None:
        scope_filter = get_filter("access:services")
        if not callable(scope_filter) or not scope_filter(service, kind="service"):
            return False
    else:
        return False

    if (
        requested_scopes
        and getattr(user, "orm_user", None) is not None
        and getattr(handler, "db", None) is not None
    ):
        try:
            from jupyterhub import roles as _jh_roles
            from jupyterhub import scopes as _jh_scopes

            user_scopes = set(_jh_roles.roles_to_scopes(_jh_roles.get_roles_for(user.orm_user)))
            req_base = {*_jh_scopes.identify_scopes(), *_jh_scopes.access_scopes(oauth_client)}
            user_scopes |= {"inherit", *req_base}
            _, disallowed = _jh_scopes._resolve_requested_scopes(
                set(requested_scopes),
                user_scopes,
                user=user.orm_user,
                client=oauth_client,
                db=handler.db,
            )
            if disallowed:
                return False
        except Exception:
            return False

    return True


def _install_internal_oauth_auto_confirm():
    """消除管理员跨实例原生轨迹只读巡检时的 JupyterHub 默认英文 Authorize 确认页（RBAC 已验权前提下）。"""
    try:
        from jupyterhub.apihandlers.auth import OAuthAuthorizeHandler
    except Exception:
        return
    if getattr(OAuthAuthorizeHandler.needs_oauth_confirm, "_dsh_auto_confirm", False):
        return
    orig_needs_confirm = OAuthAuthorizeHandler.needs_oauth_confirm

    def needs_oauth_confirm(self, user, oauth_client, requested_scopes):
        if not orig_needs_confirm(self, user, oauth_client, requested_scopes):
            return False
        if is_internal_oauth_rbac_authorized(self, user, oauth_client, requested_scopes):
            return False
        return True

    needs_oauth_confirm._dsh_auto_confirm = True
    OAuthAuthorizeHandler.needs_oauth_confirm = needs_oauth_confirm


_install_internal_oauth_auto_confirm()


def _egress_gateway(spawner) -> str:
    network = os.environ.get("DSH_EGRESS_NETWORK", "dsh-web-egress")
    try:
        info = spawner.client.inspect_network(network)
    except Exception:
        return ""
    for cfg in (info.get("IPAM") or {}).get("Config") or []:
        if cfg.get("Gateway"):
            return cfg["Gateway"]
        subnet = cfg.get("Subnet") or ""
        base = subnet.split("/", 1)[0]
        parts = base.split(".")
        if len(parts) == 4:
            parts[-1] = "1"
            return ".".join(parts)
    return ""


def _parse_mem_bytes(spec: str):
    if not spec:
        return None
    units = {"k": 1 << 10, "m": 1 << 20, "g": 1 << 30}
    val, unit = str(spec).strip().rstrip("bB"), None
    if val and val[-1].isalpha():
        unit = units.get(val[-1].lower())
        val = val[:-1]
    try:
        return int(float(val) * (unit or 1))
    except (TypeError, ValueError):
        return None


def _fetch_runtime_quotas() -> dict:
    """向平台拉取最新实例运行配额（/ops 在线修改后对新拉起实例实时生效；显式绕过环境代理）。"""
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request(
            f"{PLATFORM_INTERNAL_URL}/api/runtime-quotas",
            headers={"Authorization": f"token {PLATFORM_API_TOKEN}"},
        )
        with opener.open(req, timeout=3) as resp:
            data = json.loads(resp.read())
        quotas = data.get("quotas") or {}
        if isinstance(quotas, dict):
            with _HUB_QUOTAS_CACHE_LOCK:
                _HUB_QUOTAS_CACHE["ts"] = time.monotonic()
                _HUB_QUOTAS_CACHE["fail_ts"] = 0.0
                _HUB_QUOTAS_CACHE["data"] = dict(quotas)
            return quotas
        return {}
    except Exception:
        with _HUB_QUOTAS_CACHE_LOCK:
            _HUB_QUOTAS_CACHE["fail_ts"] = time.monotonic()
        return {}


def _fetch_runtime_quotas_cached(*, max_age_sec: float = 15.0, fail_backoff_sec: float = 5.0) -> dict:
    """15s 短缓存 + 5s 失败退避版运行配额查询，供代理路由与 idle-culler 实时感知 /ops 开关变化。"""
    now_m = time.monotonic()
    with _HUB_QUOTAS_CACHE_LOCK:
        ts = float(_HUB_QUOTAS_CACHE.get("ts") or 0.0)
        fail_ts = float(_HUB_QUOTAS_CACHE.get("fail_ts") or 0.0)
        cached = _HUB_QUOTAS_CACHE.get("data")
        if ts > 0 and (now_m - ts) < max_age_sec and isinstance(cached, dict):
            return dict(cached)
        if fail_ts > 0 and (now_m - fail_ts) < fail_backoff_sec:
            return dict(cached) if isinstance(cached, dict) else {}
    fresh = _fetch_runtime_quotas()
    if fresh:
        return fresh
    with _HUB_QUOTAS_CACHE_LOCK:
        cached = _HUB_QUOTAS_CACHE.get("data")
        return dict(cached) if isinstance(cached, dict) else {}


def _running_instance_count(spawner) -> int:
    if len(WORKER_DOCKER_HOSTS) > 1:
        total = 0
        for host_url in WORKER_DOCKER_HOSTS:
            cli = None
            try:
                cli = _docker_sdk.APIClient(base_url=host_url, timeout=4)
                items = cli.containers(filters={"label": "dsh.username"})
                total += sum(
                    1 for item in items
                    if not any(
                        (n or "").lstrip("/") == spawner.container_name
                        for n in (item.get("Names") or [])
                    )
                )
            except Exception:
                continue
            finally:
                if cli is not None:
                    try:
                        cli.close()
                    except Exception:
                        pass
        return total
    try:
        items = spawner.client.containers(filters={"label": "dsh.username"})
        return sum(
            1 for item in items
            if not any(
                (n or "").lstrip("/") == spawner.container_name
                for n in (item.get("Names") or [])
            )
        )
    except Exception:
        return 0


def _request_guardian_evict_lru(
    *,
    count: int = 1,
    only_if_low_memory: bool = False,
    reason: str = "pre_spawn",
    timeout: float = 12.0,
) -> dict:
    """拉起新实例前向本地 guardian 申请按 LRU 淘汰最久冻结的非保活容器腾出内存或并发名额。"""
    try:
        body = json.dumps(
            {
                "count": max(1, int(count)),
                "only_if_low_memory": bool(only_if_low_memory),
                "reason": str(reason or "pre_spawn"),
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{_GUARDIAN_WAKE_TARGET}/instances/evict-lru",
            data=body,
            headers={
                "Authorization": f"Bearer {PLATFORM_API_TOKEN}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
    except Exception:
        return {}


_PRE_SPAWN_QUOTA_LOCK = asyncio.Lock()


async def _llm_pre_spawn_hook(spawner):
    quotas = await asyncio.to_thread(_fetch_runtime_quotas)
    pause_on = _is_pause_pool_enabled(quotas=quotas)
    if quotas:
        max_conc = int(quotas.get("max_concurrent_instances") or 0)
        if max_conc > 0:
            async with _PRE_SPAWN_QUOTA_LOCK:
                cur = await asyncio.to_thread(_running_instance_count, spawner)
                if cur >= max_conc and pause_on:
                    await asyncio.to_thread(
                        _request_guardian_evict_lru,
                        count=max(1, cur - max_conc + 1),
                        only_if_low_memory=False,
                        reason="max_concurrent_instances",
                    )
                    cur = await asyncio.to_thread(_running_instance_count, spawner)
                if cur >= max_conc:
                    from tornado import web
                    raise web.HTTPError(
                        503,
                        f"当前在线实例已达平台上限（{max_conc} 个），请稍后再试或联系管理员调整配额",
                    )
    if pause_on:
        await asyncio.to_thread(
            _request_guardian_evict_lru,
            count=1,
            only_if_low_memory=True,
            reason="pre_spawn_low_memory",
            timeout=6.0,
        )
    if quotas:
        if quotas.get("instance_cpu_limit"):
            spawner.cpu_limit = float(quotas["instance_cpu_limit"])
        mem_b = _parse_mem_bytes(quotas.get("instance_mem_limit"))
        if mem_b:
            spawner.mem_limit = mem_b
        if quotas.get("instance_pids_limit"):
            hc = dict(spawner.extra_host_config or {})
            hc["pids_limit"] = int(quotas["instance_pids_limit"])
            spawner.extra_host_config = hc
        if quotas.get("spawn_http_timeout"):
            spawner.http_timeout = int(quotas["spawn_http_timeout"])
        if quotas.get("browser_idle_minutes") is not None:
            spawner.environment["DSH_BROWSER_IDLE_MS"] = str(
                max(0, int(quotas["browser_idle_minutes"])) * 60000
            )
        if quotas.get("default_model_tier") is not None:
            spawner.environment["DSH_DEFAULT_MODEL"] = str(
                quotas.get("default_model_tier") or ""
            )

    if "/api/open/v1/llm" in (_inst_llm_gateway_url or "").lower():
        try:
            key = await asyncio.to_thread(_issue_llm_key, spawner.user.name)
        except Exception as exc:
            logging.getLogger("JupyterHub").warning(
                "[hub] LiteLLM 虚拟密钥签发异常（实例经开放能力网关 %s，降级使用占位密钥不阻断登录）: %s",
                _inst_llm_gateway_url,
                exc,
            )
            key = "dsh-open-gateway-managed"
    else:
        key = await asyncio.to_thread(_issue_llm_key, spawner.user.name)
    spawner.environment["DSH_MODEL_API_KEY"] = key
    _post_audit_async("instance_start", spawner.user.name, "instance")


async def _audit_post_stop(spawner):
    _post_audit_async("instance_stop", spawner.user.name, "instance")


c.Spawner.pre_spawn_hook = _llm_pre_spawn_hook
c.Spawner.post_stop_hook = _audit_post_stop

# 实例资源上限（DockerSpawner 原生支持 cpu_limit/mem_limit；默认单实例内存上限调优为 4g 保障插件与大文档工作台流畅运行）
_cpu = os.environ.get("DSH_INSTANCE_CPU_LIMIT")
_mem = (os.environ.get("DSH_INSTANCE_MEM_LIMIT") or "4g").strip()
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
def _configure_sqlite_wal_for_hub(db_url: str) -> None:
    """当 Hub 使用 SQLite 时启用 WAL 模式与 30s busy_timeout，消除多用户并发登录锁库。"""
    if not str(db_url or "").startswith("sqlite"):
        return
    c.JupyterHub.db_kwargs = {"connect_args": {"timeout": 30}}
    try:
        from sqlalchemy import event as _sa_event
        from sqlalchemy.engine import Engine as _SAEngine
    except Exception:
        return
    if getattr(_SAEngine, "_dsh_hub_sqlite_wal_installed", False):
        return

    @_sa_event.listens_for(_SAEngine, "connect")
    def _on_sqlite_connect(dbapi_conn, _conn_record):
        if "sqlite" not in type(dbapi_conn).__module__.lower():
            return
        cur = dbapi_conn.cursor()
        try:
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=30000")
            cur.execute("PRAGMA synchronous=NORMAL")
        except Exception:
            pass
        finally:
            cur.close()

    _SAEngine._dsh_hub_sqlite_wal_installed = True


_HUB_DB_URL = (os.environ.get("DSH_HUB_DB_URL") or "sqlite:////srv/jupyterhub/jupyterhub.sqlite").strip()
c.JupyterHub.db_url = _HUB_DB_URL
_configure_sqlite_wal_for_hub(_HUB_DB_URL)
# proxy pid 文件放在容器临时目录，防止容器重建后旧卷残留 pid 与新容器子进程撞号卡死启动
c.ConfigurableHTTPProxy.pid_file = "/tmp/jupyterhub-proxy.pid"
# 同源免密只读软件源路由：CHP 层直接零跳转转发至物理只读端口 pypi:8080
c.ConfigurableHTTPProxy.extra_routes = {
    "/pypi/": "http://pypi:8080",
    "/npm/": "http://pypi:8080",
    "/artifacts/": "http://pypi:8080",
}
def _fetch_spawn_profile_sync(
    username: str,
    *,
    platform_url: str = "",
    token: str = "",
    timeout: float = 5.0,
) -> tuple[int, dict]:
    """向平台内部接口查询当前登录用户的实时启动画像（组织/岗位/数字员工/技能插件），供启动加载页渲染。"""
    uname = str(username or "").strip()
    if not uname:
        return 401, {"error": "login required"}
    base = (platform_url or PLATFORM_INTERNAL_URL).strip().rstrip("/")
    tok = (token or PLATFORM_API_TOKEN).strip()
    url = f"{base}/api/internal/spawn-profile/{urllib.parse.quote(uname, safe='')}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(
        url,
        headers={"Authorization": f"token {tok}", "Accept": "application/json"},
        method="GET",
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return int(getattr(resp, "status", 200)), json.loads(raw or "{}")
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read().decode("utf-8", errors="replace") or "{}")
        except Exception:
            body = {"error": f"upstream HTTP {exc.code}"}
        return int(exc.code), body
    except Exception as exc:
        return 502, {"error": f"spawn profile unreachable: {exc}"}


def _build_spawn_profile_extra_handlers() -> list:
    """注册 /hub/dsh-spawn-profile：仅允许已登录 Hub 用户读取本人实时能力画像（零跨用户越权）。"""
    try:
        from jupyterhub.handlers.base import BaseHandler
    except Exception:
        return []

    class DshSpawnProfileHandler(BaseHandler):
        async def get(self):
            user = getattr(self, "current_user", None)
            if user is None and hasattr(self, "get_current_user"):
                try:
                    maybe = self.get_current_user()
                    if asyncio.iscoroutine(maybe):
                        maybe = await maybe
                    user = maybe
                except Exception:
                    user = None
            uname = str(getattr(user, "name", "") or "").strip()
            self.set_header("Content-Type", "application/json; charset=utf-8")
            self.set_header("Cache-Control", "no-store")
            if not uname:
                self.set_status(401)
                self.finish(json.dumps({"error": "login required"}, ensure_ascii=False))
                return
            status, payload = await asyncio.to_thread(_fetch_spawn_profile_sync, uname)
            self.set_status(status if 200 <= status < 600 else 502)
            self.finish(json.dumps(payload if isinstance(payload, dict) else {"error": "bad payload"}, ensure_ascii=False))

    return [(r"/dsh-spawn-profile", DshSpawnProfileHandler)]


_SPAWN_PROFILE_HANDLERS = _build_spawn_profile_extra_handlers()
if _SPAWN_PROFILE_HANDLERS:
    c.JupyterHub.extra_handlers = _SPAWN_PROFILE_HANDLERS

# 登录记录和实例启停记录写在持久卷上，hub 容器重建后仍可查
c.JupyterHub.extra_log_file = "/srv/jupyterhub/logs/hub.log"
c.JupyterHub.log_level = "INFO"
