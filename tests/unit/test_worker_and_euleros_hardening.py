"""5 节点华为云 EulerOS 5.10 + ELB + 3 Worker + 国网安全浏览器（Chrome 109）生产加固回归单测。

覆盖：
1. `normalize_hub_connect_url` 消除跨节点 `/hub/api/hub/api` 二次拼接 404/500 隐患及 `.env.example` 规范；
2. 共享 NFS `DSH_USER_DATA_ROOT` 模式下多 Worker 真正均衡调度（跳过本机卷粘滞、按运行数与内存桶排序、保留运行中亲和、不可达节点 WARNING 日志、破除陈旧 `saved_host` 粘滞并清理缓存 Docker client）；
3. `guardian._worker_capacity_ok` 远程 Worker 节点池内存与单节点上限护栏（不误信主控节点 `/proc/meminfo`）；
4. `dsh-web-recover.mjs` 后台隐藏页签与超过 5 分钟无交互自动暂停轮询（不阻碍空闲回收），并在用户回归交互/切回前台后自动恢复；
5. `native-login.html`、`cas_login.html`、`ops_ui/index.html` 浏览器内核自检对 IE / Chromium < 89 拦截与 Chrome 109（国网安全浏览器）放行；
6. `install-worker.sh` EulerOS 5.10 Landlock 提示与 50G 根分区迁移 `/mnt/paas/docker` 告警，以及 `dshctl.sh doctor` ELB/TLS/Hub API URL 与多 Worker 连通性核验。
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
import types

REPO_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_DIR = REPO_ROOT / "deploy"
HUB_DIR = DEPLOY_DIR / "hub"


def _load_hub_config_isolated(monkeypatch, extra_env: dict[str, str] | None = None):
    """在纯单测环境中安全加载 deploy/hub/jupyterhub_config.py 并返回 (cfg, namespace)。"""
    base_env = {
        "DSH_PUBLIC_ORIGIN": "http://10.185.1.10:31081",
        "DSH_ADMIN_USER": "admin",
        "DSH_INSTANCE_IMAGE": "dsh-web-instance:0.2.2-rc.2",
        "DSH_INTERNAL_NETWORK": "dsh-web-internal",
        "DSH_LLM_GATEWAY_URL": "http://model-gateway:4000/v1",
        "LITELLM_MASTER_KEY": "sk-litellm-test",
        "LLM_MODELS": "[]",
        "DSH_PLATFORM_API_TOKEN": "pf-tok-test",
        "DSH_IDP": "",
    }
    if extra_env:
        base_env.update(extra_env)
    for k, v in base_env.items():
        monkeypatch.setenv(k, v)

    class _CfgNode(dict):
        def __getattr__(self, name):
            if name not in self:
                self[name] = _CfgNode()
            return self[name]

        def __setattr__(self, name, value):
            self[name] = value

    cfg = _CfgNode()

    fake_intranet_auth = types.ModuleType("intranet_auth")
    fake_intranet_auth.AUDIT_HOOK = None
    fake_intranet_auth.IntranetAuthenticator = type("IntranetAuthenticator", (), {})

    fake_isc_auth = types.ModuleType("isc_auth")
    fake_isc_auth.AUDIT_HOOK = None

    fake_native = types.ModuleType("nativeauthenticator")
    fake_native.__file__ = str(HUB_DIR / "intranet_auth.py")

    fake_docker = types.ModuleType("docker")
    fake_docker_errors = types.ModuleType("docker.errors")

    class _FakeAPIError(Exception):
        status_code = 500

    fake_docker_errors.APIError = _FakeAPIError
    fake_docker.errors = fake_docker_errors
    fake_docker.APIClient = lambda *a, **kw: None

    fake_dockerspawner = types.ModuleType("dockerspawner")

    class _FakeDockerSpawner:
        _client = None

        def __init__(self):
            self.client_kwargs = {}
            self.host_ip = ""
            self.use_internal_ip = True
            self.port = 8888
            self.container_id = "fake-cid"
            self.container_name = "dsh-web-user"
            self.environment = {}
            self.extra_host_config = {}
            self.volumes = {}
            self.state_loaded = {}
            self.start_seen_worker_urls = []
            self.log = logging.getLogger("JupyterHub")

        @property
        def client(self):
            # 真实复刻 dockerspawner==14.0.0 的类级单例 cls._client 缓存行为
            cls = type(self)
            if cls._client is None:
                cls._client = types.SimpleNamespace(base_url="unix://local-singleton")
            return cls._client

        def get_state(self):
            return {}

        def load_state(self, state):
            self.state_loaded = dict(state or {})

        async def start(self):
            self.start_seen_worker_urls.append(self.client_kwargs.get("base_url", ""))
            return ("10.0.0.1", 32300)

        async def stop(self, now=False):
            return None

        async def get_object(self):
            return None

        async def create_object(self):
            return {"Id": "fake-ctr"}

        async def start_object(self):
            return None

    fake_dockerspawner.DockerSpawner = _FakeDockerSpawner

    fake_jhub = types.ModuleType("jupyterhub")
    fake_jhub_handlers = types.ModuleType("jupyterhub.handlers")
    fake_jhub_login = types.ModuleType("jupyterhub.handlers.login")
    fake_jhub_login.LogoutHandler = type("LogoutHandler", (), {"get": lambda self, *a, **kw: None})
    fake_jhub_handlers.login = fake_jhub_login
    fake_jhub.handlers = fake_jhub_handlers

    for mod_name, mod_obj in (
        ("intranet_auth", fake_intranet_auth),
        ("isc_auth", fake_isc_auth),
        ("nativeauthenticator", fake_native),
        ("docker", fake_docker),
        ("docker.errors", fake_docker_errors),
        ("dockerspawner", fake_dockerspawner),
        ("jupyterhub", fake_jhub),
        ("jupyterhub.handlers", fake_jhub_handlers),
        ("jupyterhub.handlers.login", fake_jhub_login),
    ):
        monkeypatch.setitem(sys.modules, mod_name, mod_obj)

    monkeypatch.setattr(time, "sleep", lambda *_: None)
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda *a, **kw: (_ for _ in ()).throw(OSError("offline-unit-test")),
    )

    src = (HUB_DIR / "jupyterhub_config.py").read_text("utf-8")
    ns: dict = {
        "__file__": str(HUB_DIR / "jupyterhub_config.py"),
        "__name__": "_test_jhub_euleros_hardening",
        "get_config": lambda: cfg,
    }
    exec(compile(src, str(HUB_DIR / "jupyterhub_config.py"), "exec"), ns)
    return cfg, ns


def _load_guardian_isolated(monkeypatch, module_name: str = "_test_guardian_euleros"):
    if "docker" not in sys.modules:
        monkeypatch.setitem(sys.modules, "docker", types.SimpleNamespace())
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "guardian-test-tok")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "pf-test-tok")
    spec = importlib.util.spec_from_file_location(module_name, HUB_DIR / "guardian.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_normalize_hub_connect_url_and_env_example(monkeypatch):
    """验证 normalize_hub_connect_url 剥离尾部 /hub/api 与 /hub，杜绝 OAuth 404/500 双拼接。"""
    cfg, ns = _load_hub_config_isolated(
        monkeypatch,
        {"DSH_INSTANCE_HUB_API_URL": "http://10.185.1.10:32101/hub/api/"},
    )
    norm = ns["normalize_hub_connect_url"]
    assert cfg.Spawner.hub_connect_url == "http://10.185.1.10:32101"
    assert cfg.JupyterHub.api_page_default_limit >= 2000
    assert cfg.JupyterHub.api_page_max_limit >= 5000

    assert norm("") == ""
    assert norm("   ") == ""
    assert norm("http://10.185.1.10:32101") == "http://10.185.1.10:32101"
    assert norm("http://10.185.1.10:32101/") == "http://10.185.1.10:32101"
    assert norm("http://10.185.1.10:32101/hub/api") == "http://10.185.1.10:32101"
    assert norm("http://10.185.1.10:32101/HUB/API///") == "http://10.185.1.10:32101"
    assert norm("http://10.185.1.10:32101/hub") == "http://10.185.1.10:32101"
    assert norm("http://10.185.1.10:32101/hub/") == "http://10.185.1.10:32101"
    assert norm("http://10.185.1.10:32101/hub/api/hub/api") == "http://10.185.1.10:32101"
    assert norm("https://core.internal:32101/myhub") == "https://core.internal:32101/myhub"

    env_example = (DEPLOY_DIR / ".env.example").read_text(encoding="utf-8")
    assert "# DSH_INSTANCE_HUB_API_URL=http://<CORE_HOST_IP>:32101" in env_example
    assert "# DSH_INSTANCE_HUB_API_URL=http://<CORE_HOST_IP>:32101/hub/api" not in env_example
    assert "# DSH_INSTANCE_LLM_GATEWAY_URL=http://<CORE_HOST_IP>:32104/v1" not in env_example

    # 同步核验 resolve_instance_llm_base_url：历史跨机配置直指 :32104/v1 时必须收敛回本机回环开放能力网关，
    # 保证工作台实例同样享受非标准完整路径模型直连均衡与前置路由，显式 DSH_INSTANCE_LLM_BASE_URL 才允许覆盖。
    resolve_llm = ns["resolve_instance_llm_base_url"]
    assert resolve_llm("", "") == "http://127.0.0.1:18935/api/open/v1/llm/v1"
    assert resolve_llm("", "http://25.64.163.240:32104/v1") == "http://127.0.0.1:18935/api/open/v1/llm/v1"
    assert resolve_llm("", "http://25.64.163.240:32102/api/open/v1/llm/v1/") == "http://25.64.163.240:32102/api/open/v1/llm/v1"
    assert resolve_llm("http://custom-llm.internal/v1/", "http://25.64.163.240:32104/v1") == "http://custom-llm.internal/v1"


def test_nfs_multi_worker_rebalancing_warning_logs_and_stale_saved_host(monkeypatch, caplog):
    """验证 NFS 共享存储下跳过本机卷粘滞、按内存富余度优选、不可达节点打印 WARNING，且破除陈旧 saved_host 粘滞。"""
    workers = [
        "tcp://10.185.1.21:32376",
        "tcp://10.185.1.22:32376",
        "tcp://10.185.1.23:32376",
    ]
    _, ns = _load_hub_config_isolated(
        monkeypatch,
        {
            "DSH_DOCKER_HOSTS": ",".join(workers),
            "DSH_USER_DATA_ROOT": "/data/users",
        },
    )
    select_fn = ns["select_worker_node_for_user"]
    spawner_cls = ns["IntranetSpawner"]

    cluster_state: dict[str, dict] = {
        workers[0]: {
            "containers": [
                {"Names": ["/dsh-web-u1"], "State": "running", "Labels": {}},
                {"Names": ["/dsh-web-u2"], "State": "running", "Labels": {}},
                {"Names": ["/dsh-web-alice"], "State": "running", "Labels": {}},
                {"Names": ["/dsh-web-bob"], "State": "exited", "Labels": {}},
            ],
            "volumes": ["dsh-web-bob", "dsh-web-carol"],
            "info": {"MemTotal": 32 * 1024**3, "MemAvailable": 12 * 1024**3},
        },
        workers[1]: {
            "containers": [
                {"Names": ["/dsh-web-u3"], "State": "running", "Labels": {}},
            ],
            "volumes": [],
            "info": {"MemTotal": 32 * 1024**3, "MemAvailable": 14 * 1024**3},
        },
        workers[2]: {
            "containers": [
                {"Names": ["/dsh-web-u4"], "State": "running", "Labels": {}},
            ],
            "volumes": [],
            "info": {"MemTotal": 32 * 1024**3, "MemAvailable": 24 * 1024**3},
        },
    }

    class _FakeApiClient:
        def __init__(self, url: str):
            if url == "tcp://10.185.1.99:32376":
                raise ConnectionError("connect timed out")
            self.state = cluster_state[url]

        def containers(self, all: bool = False):
            return list(self.state["containers"])

        def volumes(self, filters=None):
            return {"Volumes": [{"Name": v} for v in self.state["volumes"]]}

        def info(self):
            return dict(self.state["info"])

        def close(self):
            pass

    # 1) 不可达 Worker 必须打印 WARNING 日志（严禁静默吞异常）
    with caplog.at_level(logging.WARNING, logger="JupyterHub"):
        chosen_carol = select_fn(
            "carol",
            ["tcp://10.185.1.99:32376", *workers],
            api_client_factory=_FakeApiClient,
            shared_storage=True,
        )
    assert any(
        "10.185.1.99:32376" in rec.message and rec.levelno == logging.WARNING
        for rec in caplog.records
    )
    # carol 在 Worker0 有本地卷，但 NFS 模式下不粘滞回 3 容器的 Worker0；
    # Worker1 与 Worker2 同为 1 运行容器，Worker2 可用内存 24G > Worker1 14G -> 选中 Worker2
    assert chosen_carol == workers[2]

    # 2) alice 正在 Worker0 运行中 -> 保持运行态亲和
    assert select_fn("alice", workers, api_client_factory=_FakeApiClient, shared_storage=True) == workers[0]

    # 3) bob 在 Worker0 仅残留 exited 容器 + 本地卷 -> NFS 模式下重新均衡到更空闲的 Worker1（carol 已在途占去 Worker2 一席）
    assert select_fn("bob", workers, api_client_factory=_FakeApiClient, shared_storage=True) == workers[1]

    # 3b) 并发预热风暴：3 台全空 Worker 同时涌入 12 个新用户（容器尚未进入 running），必须均匀打散为 4 / 4 / 4
    ns["_WORKER_INFLIGHT_ASSIGNMENTS"].clear()
    for w in workers:
        cluster_state[w]["containers"] = []
        cluster_state[w]["info"] = {"MemTotal": 32 * 1024**3, "MemAvailable": 24 * 1024**3}
    burst_counts: dict[str, int] = {w: 0 for w in workers}
    for i in range(12):
        picked = select_fn(f"burst_u{i}", workers, api_client_factory=_FakeApiClient, shared_storage=True)
        burst_counts[picked] += 1
    assert burst_counts == {workers[0]: 4, workers[1]: 4, workers[2]: 4}
    # 同一用户 start -> create_object 连续二次调用复用原预留，不中途抖动切换
    assert select_fn("burst_u0", workers, api_client_factory=_FakeApiClient, shared_storage=True) == workers[0]
    ns["_WORKER_INFLIGHT_ASSIGNMENTS"].clear()

    # 4) IntranetSpawner.start()：即使 sqlite load_state 残留陈旧 saved_host=Worker0 且基类缓存了类级 cls._client，
    #    重新拉起已停止用户时也必须重新均衡至最空闲节点，并通过每 Worker 独立连接池返回隔离客户端（绝不关闭共享类级单例）
    closed_stale_client = []

    class _ClassSingletonClient:
        def close(self):
            closed_stale_client.append(True)

    cluster_state[workers[0]]["containers"] = [
        {"Names": ["/dsh-web-u1"], "State": "running", "Labels": {}},
    ]
    cluster_state[workers[2]]["containers"] = [
        {"Names": ["/dsh-web-u4"], "State": "running", "Labels": {}},
    ]
    cluster_state[workers[1]]["containers"] = []  # Worker1 0 运行实例（最空闲）

    def _pooled_api_factory(base_url, timeout=30):
        cli = _FakeApiClient(base_url)
        cli.base_url = base_url
        return cli

    ns["_WORKER_CLIENT_POOL"].clear()
    monkeypatch.setattr(ns["_docker_sdk"], "APIClient", _pooled_api_factory)

    spawner_cls._client = _ClassSingletonClient()
    sp = spawner_cls()
    sp.user = types.SimpleNamespace(name="dave")
    sp.load_state({"worker_docker_host": workers[0]})
    assert sp._selected_worker_url == workers[0]
    assert sp.client.base_url == workers[0]

    asyncio.run(sp.start())
    assert sp._selected_worker_url == workers[1]
    assert sp.client_kwargs == {"base_url": workers[1]}
    assert sp.start_seen_worker_urls == [workers[1]]
    assert sp.client.base_url == workers[1]
    assert closed_stale_client == []  # 绝不关闭/破坏类级 cls._client 单例


def test_guardian_remote_worker_prewarm_capacity_guard(monkeypatch):
    """验证远程 Worker 模式下 guardian 按各 Worker 容器数/物理内存/单节点上限限流预热，不误信主控节点内存。"""
    g_mod = _load_guardian_isolated(monkeypatch, "_test_guardian_remote_prewarm")
    monkeypatch.setenv("DSH_DOCKER_HOSTS", "tcp://10.185.1.21:32376,tcp://10.185.1.22:32376")
    monkeypatch.setenv("DSH_INSTANCE_MEM_LIMIT", "4g")
    monkeypatch.setenv("DSH_PREWARM_SPAWN_GAP_SEC", "0")
    # 故意让主控节点 /proc/meminfo 看起来非常充裕（95% 空闲），证明远程模式绝不盲信主控节点内存
    monkeypatch.setattr(
        g_mod,
        "_host_memory_summary",
        lambda: {"total_mb": 65536.0, "available_mb": 62000.0, "available_pct": 94.6},
    )

    closed_nodes: list[str] = []

    class _FakeRemoteCli:
        def __init__(self, label: str, names: list[str], mem_total_gb: int):
            self.label = label
            self._names = names
            self._mem_total = mem_total_gb * (1024**3)
            self.containers = types.SimpleNamespace(
                list=lambda **_kw: [types.SimpleNamespace(name=n, labels={}) for n in self._names]
            )

        def info(self):
            return {"MemTotal": self._mem_total}

        def close(self):
            closed_nodes.append(self.label)

    # 场景 1：2 台 16G Worker，min_free_mem_pct=20 -> 每台安全容量 floor(16*0.8/4) = 3；
    # 两台均已跑满 3 个用户容器 -> 即使主控节点有 95% 空闲内存，也必须跳过预热且零 _hub_post 调用
    monkeypatch.setattr(
        g_mod,
        "_worker_docker_clients",
        lambda: [
            ("w1", _FakeRemoteCli("w1", ["dsh-web-u1", "dsh-web-u2", "dsh-web-u3"], 16)),
            ("w2", _FakeRemoteCli("w2", ["dsh-web-u4", "dsh-web-u5", "dsh-web-u6"], 16)),
        ],
    )
    posted: list[str] = []
    monkeypatch.setattr(g_mod, "_hub_post", lambda path, body=None: posted.append(path) or 202)
    monkeypatch.delenv("DSH_PREWARM_MAX_PER_WORKER", raising=False)

    code, res_full = g_mod._trigger_prewarm_for_users(["new_u1", "new_u2"], max_instances=12, sync=True)
    assert code == 200
    assert res_full["skipped_reason"] == "low_memory"
    assert posted == []
    assert sorted(closed_nodes) == ["w1", "w2"]

    # 场景 2：显式设置 DSH_PREWARM_MAX_PER_WORKER=2，w1 已占 2 席（0 余量），w2 已占 1 席（1 余量）
    # -> 仅允许再预热 1 个用户，绝不过载 Worker 节点
    closed_nodes.clear()
    monkeypatch.setenv("DSH_PREWARM_MAX_PER_WORKER", "2")
    monkeypatch.setattr(
        g_mod,
        "_worker_docker_clients",
        lambda: [
            ("w1", _FakeRemoteCli("w1", ["dsh-web-u1", "dsh-web-u2"], 32)),
            ("w2", _FakeRemoteCli("w2", ["dsh-web-u3"], 32)),
        ],
    )
    code2, res_part = g_mod._trigger_prewarm_for_users(["cand1", "cand2", "cand3"], max_instances=12, sync=True)
    assert code2 == 200
    assert res_part["queued"] == ["cand1"]
    assert posted == ["/users/cand1/server"]
    assert "w1" in closed_nodes and "w2" in closed_nodes


def test_dsh_web_recover_pauses_when_hidden_or_idle_and_resumes_on_activity():
    """验证 dsh-web-recover.mjs 在隐藏页签或超过 5 分钟无交互时停止发 /ping，并在用户交互后恢复探测。"""
    recover_url = (DEPLOY_DIR / "instance" / "dsh-web-recover.mjs").as_uri()
    script = f"""
import assert from 'node:assert/strict';
import * as mod from {json.dumps(recover_url)};

assert.equal(mod.DEFAULT_IDLE_PAUSE_MS, 300000);
const injected = mod.buildWatchdogScript({{ idlePauseMs: 300000 }});

function makeWorld(opts = {{}}) {{
  let now = opts.startNow ?? 1_000_000;
  const docListeners = new Map();
  const winListeners = new Map();
  const timers = [];
  let nextId = 1;
  const cleared = new Set();
  const w = {{
    fetchCalls: 0,
    navigatedTo: null,
    advance(ms) {{ now += ms; }},
    emitDoc(ev) {{
      for (const fn of docListeners.get(ev) || []) fn({{ type: ev }});
    }},
    emitWin(ev) {{
      for (const fn of winListeners.get(ev) || []) fn({{ type: ev }});
    }},
    location: {{
      origin: 'https://dsh.cq.sgcc.test',
      pathname: '/user/alice/',
      search: '',
      hash: '',
      set href(v) {{ w.navigatedTo = v; }},
      get href() {{ return w.navigatedTo; }},
    }},
    history: {{ state: null, replaceState() {{}} }},
    document: {{
      hidden: Boolean(opts.hidden),
      visibilityState: opts.hidden ? 'hidden' : 'visible',
      addEventListener(ev, fn) {{
        if (!docListeners.has(ev)) docListeners.set(ev, []);
        docListeners.get(ev).push(fn);
      }},
      body: {{ appendChild() {{}} }},
      createElement: () => ({{ id: '', style: {{}}, textContent: '', innerHTML: '', setAttribute() {{}}, remove() {{}} }}),
    }},
    window: {{
      addEventListener(ev, fn) {{
        if (!winListeners.has(ev)) winListeners.set(ev, []);
        winListeners.get(ev).push(fn);
      }},
    }},
    fetch: async () => {{
      w.fetchCalls += 1;
      if (opts.respond) return opts.respond(w.fetchCalls);
      return {{
        status: 200,
        url: 'https://dsh.cq.sgcc.test/user/alice/api/dsh-web-recover/ping',
        json: async () => ({{ ok: true, alive: true }}),
      }};
    }},
    setTimeout(fn) {{
      const id = nextId++;
      timers.push({{ id, fn }});
      return id;
    }},
    clearTimeout(id) {{
      cleared.add(id);
    }},
    AbortController: class {{
      constructor() {{ this.signal = {{ aborted: false }}; }}
      abort() {{ this.signal.aborted = true; }}
    }},
    async tick(n = 1) {{
      for (let i = 0; i < n; i++) {{
        const batch = timers.splice(0);
        for (const t of batch) {{
          if (!cleared.has(t.id)) t.fn();
        }}
        for (let m = 0; m < 6; m++) await new Promise((r) => setImmediate(r));
      }}
    }},
    getNow: () => now,
  }};
  return w;
}}

function runWorld(w) {{
  globalThis.__DSH_RECOVER_NOW = w.getNow;
  try {{
    new Function(
      'location', 'history', 'document', 'window', 'fetch', 'setTimeout', 'clearTimeout',
      'AbortController', 'URLSearchParams', 'URL',
      injected,
    )(
      w.location, w.history, w.document, w.window, w.fetch, w.setTimeout, w.clearTimeout,
      w.AbortController, URLSearchParams, URL,
    );
  }} finally {{
    // keep __DSH_RECOVER_NOW attached for subsequent ticks
  }}
}}

// 场景 A：document.hidden === true 时完全不发心跳
{{
  const w = makeWorld({{ hidden: true }});
  runWorld(w);
  await w.tick(3);
  assert.equal(w.fetchCalls, 0, '后台隐藏页签不得发送心跳');
}}

// 场景 B：前台打开后正常发心跳；无交互超过 5 分钟（300001ms）自动暂停；随后按键交互立即恢复探测
{{
  const w = makeWorld({{ hidden: false }});
  runWorld(w);
  for (let m = 0; m < 6; m++) await new Promise((r) => setImmediate(r));
  assert.equal(w.fetchCalls, 1, '首次活跃应发出第 1 次心跳');

  // 推进 4 分钟（仍在 5 分钟内）：继续轮询
  w.advance(240_000);
  await w.tick(1);
  assert.equal(w.fetchCalls, 2);

  // 再推进 2 分钟（累计 6 分钟无交互 > 5 分钟）：停止心跳，允许 JupyterHub idle culler 回收
  w.advance(120_000);
  await w.tick(3);
  assert.equal(w.fetchCalls, 2, '超过 5 分钟无交互后必须暂停 /ping 轮询');

  // 用户回来按下键盘：恢复探测
  w.emitDoc('keydown');
  await w.tick(1);
  assert.equal(w.fetchCalls, 3, '用户交互后应恢复心跳探测');
}}

delete globalThis.__DSH_RECOVER_NOW;
console.log(JSON.stringify({{ ok: true }}));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert json.loads(proc.stdout.strip().splitlines()[-1]) == {"ok": True}


def test_browser_selfcheck_blocks_ie_and_old_chromium_allows_sgs_chrome_109():
    """验证三个入口页的浏览器内核自检对 IE / Chromium < 89 展示不支持提示，对国网安全浏览器 Chrome 109 放行。"""
    targets = [
        DEPLOY_DIR / "hub" / "templates" / "native-login.html",
        DEPLOY_DIR / "hub" / "templates" / "cas_login.html",
        DEPLOY_DIR / "platform" / "app" / "ops_ui" / "index.html",
    ]
    scripts_payload: list[dict[str, str]] = []
    for path in targets:
        html = path.read_text(encoding="utf-8")
        assert 'id="dsh-browser-compat-banner"' in html
        assert 'id="dsh-browser-compat-msg"' in html
        assert 'id="dsh-browser-compat-close"' in html
        m = re.search(r'<script id="dsh-browser-selfcheck">([\s\S]*?)</script>', html)
        assert m is not None, f"{path} 缺少 dsh-browser-selfcheck 脚本"
        scripts_payload.append({"file": path.name, "code": m.group(1)})

    node_probe = f"""
import assert from 'node:assert/strict';
import vm from 'node:vm';

const scripts = {json.dumps(scripts_payload, ensure_ascii=False)};
const cases = [
  {{ name: 'ie11', ua: 'Mozilla/5.0 (Windows NT 10.0; WOW64; Trident/7.0; rv:11.0) like Gecko', expectWarn: true }},
  {{ name: 'chrome78', ua: 'Mozilla/5.0 (Windows NT 6.1; Win64; x64) AppleWebKit/537.36 Chrome/78.0.3904.108 Safari/537.36', expectWarn: true }},
  {{ name: 'sgs109_32bit', ua: 'Mozilla/5.0 (Windows NT 10.0; WOW64) AppleWebKit/537.36 Chrome/109.0.5414.120 Safari/537.36 SGSBrowser', expectWarn: false }},
  {{ name: 'edge124', ua: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36 Edg/124.0.0.0', expectWarn: false }},
];

for (const item of scripts) {{
  for (const tc of cases) {{
    const bar = {{ hidden: true, style: {{ display: 'none' }}, removeAttribute() {{ this.hidden = false; }} }};
    const msg = {{ textContent: '' }};
    const closeBtn = {{ onclick: null }};
    const tip = {{ hidden: true, style: {{ display: 'none' }}, removeAttribute() {{}} }};
    const els = {{
      'dsh-browser-compat-banner': bar,
      'dsh-browser-compat-msg': msg,
      'dsh-browser-compat-close': closeBtn,
      'pf-http-tip': tip,
    }};
    const sandbox = vm.createContext({{
      navigator: {{ userAgent: tc.ua }},
      window: {{ location: {{ protocol: 'https:', hostname: 'dsh.cq.sgcc.com.cn' }} }},
      document: {{ getElementById: (id) => els[id] || null }},
    }});
    vm.runInContext(item.code, sandbox);
    if (tc.expectWarn) {{
      assert.equal(bar.hidden, false, item.file + ' ' + tc.name + ' 应展示告警条');
      assert.equal(bar.style.display, 'flex');
      assert.ok(msg.textContent.includes('不支持当前过旧浏览器内核'), msg.textContent);
      assert.ok(msg.textContent.includes('国网安全浏览器（Chrome 109 内核）'), msg.textContent);
      assert.ok(msg.textContent.includes('Chrome / Edge ≥ 100（推荐 64 位版本）'), msg.textContent);
    }} else {{
      assert.equal(bar.hidden, true, item.file + ' ' + tc.name + ' 不应误报不兼容');
      assert.equal(msg.textContent, '');
    }}
  }}
}}
console.log(JSON.stringify({{ ok: true }}));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", node_probe],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert json.loads(proc.stdout.strip().splitlines()[-1]) == {"ok": True}


def test_install_worker_euleros_landlock_and_50g_root_disk_warnings(tmp_path):
    """验证 install-worker.sh 检测 EulerOS 5.10 无 Landlock（提示 DSH_ALLOW_NO_LANDLOCK=1）及 50G 根盘迁移 /mnt/paas/docker 建议。"""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_docker_root = tmp_path / "var_lib_docker"
    fake_mnt_paas = tmp_path / "mnt_paas"
    fake_lsm = tmp_path / "lsm"
    fake_docker_root.mkdir()
    fake_mnt_paas.mkdir()
    fake_lsm.write_text("capability,yama\n", encoding="utf-8")

    # 模拟 EulerOS 5.10 的 uname / docker / df / python3（syscall 444 返回 -1）
    (fake_bin / "uname").write_text(
        "#!/usr/bin/env bash\n"
        'case "${1:-}" in\n'
        '  -m) echo "x86_64" ;;\n'
        '  -s) echo "Linux" ;;\n'
        '  -r) echo "5.10.0-60.18.0.50.h1083.eulerosv2r11.x86_64" ;;\n'
        '  *) echo "Linux" ;;\n'
        "esac\n",
        encoding="utf-8",
    )
    (fake_bin / "docker").write_text(
        "#!/usr/bin/env bash\n"
        'if [ "${1:-}" = "info" ]; then\n'
        f'  echo "{fake_docker_root}"\n'
        "  exit 0\n"
        "fi\n"
        "exit 0\n",
        encoding="utf-8",
    )
    # 50 GiB = 52428800 KiB; 200 GiB = 209715200 KiB
    (fake_bin / "df").write_text(
        "#!/usr/bin/env bash\n"
        'target="${@: -1}"\n'
        'echo "Filesystem 1024-blocks Used Available Capacity Mounted on"\n'
        f'if [ "$target" = "{fake_mnt_paas}" ]; then\n'
        '  echo "/dev/vdb1 314572800 104857600 209715200 34% /mnt/paas"\n'
        "else\n"
        '  echo "/dev/vda1 52428800 36700160 15728640 70% /"\n'
        "fi\n",
        encoding="utf-8",
    )
    (fake_bin / "python3").write_text(
        "#!/usr/bin/env bash\n"
        'echo "-1"\n',
        encoding="utf-8",
    )
    for f in fake_bin.iterdir():
        f.chmod(0o755)

    # 复制脚本到独立临时目录（无 images.txt，SKIP_LOAD=1）
    work_dir = tmp_path / "pkg"
    work_dir.mkdir()
    script_copy = work_dir / "install-worker.sh"
    script_copy.write_text(
        (DEPLOY_DIR / "offline" / "install-worker.sh").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    script_copy.chmod(0o755)

    env = {
        **os.environ,
        "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
        "SKIP_LOAD": "1",
        "LSM_FILE": str(fake_lsm),
        "DOCKER_ROOT_DIR_OVERRIDE": str(fake_docker_root),
        "DOCKER_ALT_DATA_DIRS": str(fake_mnt_paas),
    }
    proc = subprocess.run(
        ["bash", str(script_copy)],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "DSH_ALLOW_NO_LANDLOCK=1" in proc.stdout
    assert "5.10.0-60.18.0.50" in proc.stdout
    assert "< 80 GiB" in proc.stdout
    assert "data-root" in proc.stdout
    assert f"{fake_mnt_paas}/docker" in proc.stdout
    assert "/mnt/paas/docker" in script_copy.read_text(encoding="utf-8")


def test_dshctl_doctor_elb_tls_hub_api_url_and_worker_connectivity(tmp_path):
    """验证 dshctl.sh doctor 检查 TLS/Origin/Hub API URL 后缀及多 Worker :32376 连通性，并保持 7 项输出契约。"""
    # 启动一个临时监听端口模拟健康 Worker，再取一个未监听端口模拟不可达 Worker
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.bind(("127.0.0.1", 0))
        srv.listen(5)
        ok_port = srv.getsockname()[1]

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as dead_sock:
            dead_sock.bind(("127.0.0.1", 0))
            dead_port = dead_sock.getsockname()[1]

        env_file = tmp_path / "cluster.env"
        env_file.write_text(
            "\n".join(
                [
                    "DSH_PUBLIC_ORIGIN=http://10.185.1.10:31081",
                    "DSH_TLS_ENABLE=1",
                    "DSH_INSTANCE_HUB_API_URL=http://10.185.1.10:32101/hub/api",
                    f"DSH_DOCKER_HOSTS=tcp://127.0.0.1:{ok_port},tcp://127.0.0.1:{dead_port}",
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        r_doc = subprocess.run(
            ["bash", str(DEPLOY_DIR / "dshctl.sh"), "doctor"],
            env={**os.environ, "DSH_ENV_FILE": str(env_file)},
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        status_lines = [
            ln for ln in r_doc.stdout.splitlines() if ln.startswith(("[PASS]", "[WARN]", "[FAIL]"))
        ]
        assert len(status_lines) == 7, f"STDOUT:\n{r_doc.stdout}\nSTDERR:\n{r_doc.stderr}"
        assert "DSH_TLS_ENABLE=1 但 DSH_PUBLIC_ORIGIN=http://10.185.1.10:31081" in r_doc.stdout
        assert "DSH_INSTANCE_HUB_API_URL=http://10.185.1.10:32101/hub/api" in r_doc.stdout
        assert "Worker 池 1/2 可达" in r_doc.stdout
        assert f"127.0.0.1:{ok_port}" in r_doc.stdout
        assert f"127.0.0.1:{dead_port}" in r_doc.stdout

        # 验证 ELB HTTPS 卸载模式（DSH_TLS_ENABLE=0 + https:// origin）提示准确
        env_elb = tmp_path / "elb.env"
        env_elb.write_text(
            "\n".join(
                [
                    "DSH_PUBLIC_ORIGIN=https://xiaoxin.cq.sgcc.com.cn:31081",
                    "DSH_TLS_ENABLE=0",
                    "DSH_INSTANCE_HUB_API_URL=http://10.185.1.10:32101",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        r_elb = subprocess.run(
            ["bash", str(DEPLOY_DIR / "dshctl.sh"), "doctor"],
            env={**os.environ, "DSH_ENV_FILE": str(env_elb)},
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        elb_lines = [
            ln for ln in r_elb.stdout.splitlines() if ln.startswith(("[PASS]", "[WARN]", "[FAIL]"))
        ]
        assert len(elb_lines) == 7, r_elb.stdout
        assert "前置 ELB HTTPS 卸载模式" in r_elb.stdout
        assert "含尾部 /hub/api" not in r_elb.stdout


def test_p0_1_multi_worker_client_pool_isolation_egress_gw_readonly_locate_and_llm_resilience(monkeypatch, tmp_path):
    """P0-1 回归：3 Worker 并发 Spawner 客户端池隔离（破除 DockerSpawner 类级 cls._client 单例）、
    egress gateway 移至 create_object 绑节点后计算、get_object/stop 只读探测零预留泄漏、
    NFS 清理其他 Worker 残留非运行容器、单远程 Worker 自动关 use_internal_ip、start_object 404 自动建网与 Fail-Loud、
    pids_limit=512、parse_worker_docker_hosts 权威去斜杠、LiteLLM 宕机不阻断开放网关模式登录。"""
    import pytest

    workers = [
        "tcp://25.64.163.241:32376",
        "tcp://25.64.163.242:32376",
        "tcp://25.64.163.243:32376",
    ]
    cfg, ns = _load_hub_config_isolated(
        monkeypatch,
        {
            "DSH_DOCKER_HOSTS": ",".join(w + "/" for w in workers),
            "DSH_DOCKER_HOST": "tcp://25.64.163.240:2375",
            "DSH_USER_DATA_ROOT": "/data/users",
            "DSH_WORKER_CONNECT_IP": "25.64.163.241",
            "DSH_INSTANCE_EGRESS_PROXY_URL": "http://25.64.163.240:32103",
            "DSH_INSTANCE_PLATFORM_URL": "http://25.64.163.240:32102",
            "DSH_INSTANCE_HUB_API_URL": "http://25.64.163.240:32101/hub/api",
        },
    )

    # 1) parse_worker_docker_hosts 去除尾斜杠且 DSH_DOCKER_HOSTS 非空时为权威源（不混入 DSH_DOCKER_HOST）
    assert ns["WORKER_DOCKER_HOSTS"] == workers
    assert ns["parse_worker_docker_hosts"]("tcp://10.0.0.1:32376/, tcp://10.0.0.1:32376", "tcp://10.0.0.9:2375") == [
        "tcp://10.0.0.1:32376"
    ]
    assert ns["parse_worker_docker_hosts"]("", "tcp://10.0.0.9:2375/") == ["tcp://10.0.0.9:2375"]

    # 2) 默认 pids_limit=512 与 dsh-guardian 继承跨机地址及 DSH_APP_MEM_LIMIT=1536m
    assert cfg.DockerSpawner.extra_host_config["pids_limit"] == 512
    guardian_svc = next(s for s in cfg.JupyterHub.services if s["name"] == "dsh-guardian")
    assert guardian_svc["environment"]["DSH_APP_MEM_LIMIT"] == "1536m"
    assert guardian_svc["environment"]["DSH_INSTANCE_EGRESS_PROXY_URL"] == "http://25.64.163.240:32103"
    assert guardian_svc["environment"]["DSH_INSTANCE_PLATFORM_URL"] == "http://25.64.163.240:32102"
    assert guardian_svc["environment"]["DSH_INSTANCE_HUB_API_URL"] == "http://25.64.163.240:32101"

    # 3) 3 个不同 Worker 的 Spawner 实例共享同一个类级 cls._client，但 .client 必须严格隔离为各自 Worker 的池化客户端
    gw_by_worker = {
        workers[0]: "172.21.0.1",
        workers[1]: "172.22.0.1",
        workers[2]: "172.23.0.1",
    }
    removed_on_worker: list[tuple[str, str]] = []
    created_networks: list[tuple[str, str]] = []
    connect_calls: list[tuple[str, str]] = []

    worker_ctrs = {
        workers[0]: [{"Id": "old-exited-u2", "Names": ["/dsh-web-u2"], "State": "exited", "Labels": {}}],
        workers[1]: [],
        workers[2]: [{"Id": "run-u3", "Names": ["/dsh-web-u3"], "State": "running", "Labels": {}}],
    }

    class _WorkerApiClient:
        def __init__(self, base_url: str, timeout=30):
            self.base_url = base_url
            self.timeout = timeout
            self.missing_egress = False
            self.always_fail_connect = False

        def containers(self, all=False, **_kw):
            return list(worker_ctrs.get(self.base_url, []))

        def volumes(self, **_kw):
            return {"Volumes": []}

        def version(self):
            return {"Version": "24.0.9"}

        def inspect_network(self, net_name):
            return {"IPAM": {"Config": [{"Gateway": gw_by_worker[self.base_url]}]}}

        def remove_container(self, cid, force=False):
            removed_on_worker.append((self.base_url, cid))

        def create_network(self, name, driver="bridge"):
            created_networks.append((self.base_url, name))
            self.missing_egress = False

        def connect_container_to_network(self, cid, net_name):
            connect_calls.append((self.base_url, net_name))
            if self.always_fail_connect:
                raise RuntimeError("network subsystem broken")
            if self.missing_egress:
                err = RuntimeError("404 Client Error: network not found")
                err.status_code = 404
                raise err

        def close(self):
            pass

    ns["_WORKER_CLIENT_POOL"].clear()
    ns["_WORKER_INFLIGHT_ASSIGNMENTS"].clear()
    monkeypatch.setattr(ns["_docker_sdk"], "APIClient", _WorkerApiClient)

    spawner_cls = ns["IntranetSpawner"]
    # 故意在类级缓存一个指向 Worker0 的 _client 单例，复刻 dockerspawner==14.0.0 致命缺陷
    spawner_cls._client = _WorkerApiClient(workers[0])

    sps = []
    for idx, w_url in enumerate(workers):
        sp = spawner_cls()
        sp.user = types.SimpleNamespace(name=f"u{idx + 1}")
        sp.container_name = f"dsh-web-u{idx + 1}"
        sp._bind_worker_url(w_url)
        sps.append(sp)

    # 3 个 Spawner 各自返回对应 Worker 的池化客户端，绝不互相覆盖或回落到类级 cls._client
    assert [sp.client.base_url for sp in sps] == workers
    assert sps[0].client is not sps[1].client
    assert sps[1].client is not sps[2].client
    # 多 Worker 模式下严禁套用 DSH_WORKER_CONNECT_IP 导致跨机串台
    assert all(sp.use_internal_ip is False and sp.host_ip == "0.0.0.0" for sp in sps)

    # 4) create_object() 必须在目标 Worker 绑定后计算 DSH_EGRESS_GATEWAY，并清理其他 Worker 上同用户的非运行态残留容器
    asyncio.run(sps[1].create_object())
    assert sps[1].environment["DSH_EGRESS_GATEWAY"] == "172.22.0.1"
    assert (workers[0], "old-exited-u2") in removed_on_worker

    # 5) get_object() / stop() 只读定位既有容器，绝不写入 _WORKER_INFLIGHT_ASSIGNMENTS
    ns["_WORKER_INFLIGHT_ASSIGNMENTS"].clear()
    sp_poll = spawner_cls()
    sp_poll.user = types.SimpleNamespace(name="ghost_user")
    assert asyncio.run(sp_poll.get_object()) is None
    assert "ghost_user" not in ns["_WORKER_INFLIGHT_ASSIGNMENTS"]

    sp_stop = spawner_cls()
    sp_stop.user = types.SimpleNamespace(name="u3")
    asyncio.run(sp_stop.stop())
    assert sp_stop._selected_worker_url == workers[2]
    assert "u3" not in ns["_WORKER_INFLIGHT_ASSIGNMENTS"]

    # 6) start_object()：404 自动创建 dsh-web-egress 并重连；持久错误 Fail-Loud 抛出
    sps[1].client.missing_egress = True
    asyncio.run(sps[1].start_object())
    assert (workers[1], "dsh-web-egress") in created_networks

    sps[1].client.always_fail_connect = True
    with pytest.raises(RuntimeError, match="network subsystem broken"):
        asyncio.run(sps[1].start_object())
    sps[1].client.always_fail_connect = False

    # 7) 单台远程 TCP Worker（len == 1）同样自动关闭 use_internal_ip 并置 host_ip="0.0.0.0"
    cfg_single, ns_single = _load_hub_config_isolated(
        monkeypatch,
        {
            "DSH_DOCKER_HOSTS": "tcp://25.64.163.241:32376",
            "DSH_DOCKER_HOST": "",
            "DSH_WORKER_CONNECT_IP": "",
        },
    )
    assert cfg_single.DockerSpawner.use_internal_ip is False
    assert cfg_single.DockerSpawner.host_ip == "0.0.0.0"
    sp_single = ns_single["IntranetSpawner"]()
    sp_single._bind_worker_url("tcp://25.64.163.241:32376")
    assert sp_single.use_internal_ip is False and sp_single.host_ip == "0.0.0.0"

    # 8) _issue_llm_key 发起 30s HTTP 时绝不持有 _KEYS_LOCK；_llm_pre_spawn_hook 在开放网关模式下 LiteLLM 宕机降级占位密钥不阻断登录
    ns["_KEYS_PATH"] = str(tmp_path / "llm-keys.json")
    lock_held_during_http = []

    class _FakeKeyResp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"key":"sk-virtual-alice"}'

    def _check_unlock_urlopen(req, timeout=30):
        lock_held_during_http.append(ns["_KEYS_LOCK"].locked())
        return _FakeKeyResp()

    monkeypatch.setattr("urllib.request.urlopen", _check_unlock_urlopen)
    assert ns["_issue_llm_key"]("alice_lock_test") == "sk-virtual-alice"
    assert lock_held_during_http == [False]

    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda *a, **kw: (_ for _ in ()).throw(OSError("litellm-down")),
    )
    sp_hook = spawner_cls()
    sp_hook.user = types.SimpleNamespace(name="hook_user")
    sp_hook.environment = {}
    asyncio.run(ns["_llm_pre_spawn_hook"](sp_hook))
    assert sp_hook.environment["DSH_MODEL_API_KEY"] == "dsh-open-gateway-managed"
    assert "DSH_EGRESS_GATEWAY" not in sp_hook.environment


def test_p0_2_egress_proxy_unconditional_ssrf_denylist(monkeypatch):
    """P0-2 回归：即使处于 open 模式，egress-proxy 仍无条件拦截集群控制端口 (:32376 / 32101-32499)、
    核心内部服务名 (hub/platform/mock-isc 等) 及集群节点 IP/CIDR，同时保留合法业务服务与公网放行。"""
    monkeypatch.setenv("DSH_DOCKER_HOSTS", "tcp://25.64.163.241:32376,tcp://25.64.163.242:32376")
    monkeypatch.setenv("DSH_DOC_SERVICE_URLS", "http://25.64.163.244:32110")
    monkeypatch.setenv("DSH_INSTANCE_HUB_API_URL", "http://25.64.163.240:32101")
    monkeypatch.setenv("DSH_INSTANCE_PLATFORM_URL", "http://25.64.163.240:32102")
    monkeypatch.setenv("DSH_EGRESS_DENY_HOSTS", "10.99.0.0/24")

    spec = importlib.util.spec_from_file_location("egress_proxy_ssrf_test", DEPLOY_DIR / "egress-proxy" / "proxy.py")
    assert spec and spec.loader
    proxy_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(proxy_mod)

    proxy_mod._policy_cache["fetched_at"] = 1e18
    proxy_mod._policy_cache["mode"] = "open"
    proxy_mod._policy_cache["rules"] = []
    proxy_mod._policy_cache["public_hosts"] = set()

    dns_map = {
        "25.64.163.241": "25.64.163.241",
        "25.64.163.240": "25.64.163.240",
        "25.64.163.244": "25.64.163.244",
        "rebind-worker.evil": "25.64.163.241",
        "cidr-hit.evil": "10.99.0.42",
        "hub": "172.18.0.5",
        "platform": "172.18.0.6",
        "mock-isc": "172.18.0.7",
        "supervision": "172.18.0.99",
        "www.example.com": "93.184.216.34",
    }

    async def _fake_getaddrinfo(host, port, **_kw):
        ip = dns_map.get(host, "93.184.216.34")
        return [(2, 1, 6, "", (ip, port))]

    async def _run():
        loop = asyncio.get_running_loop()
        orig = loop.getaddrinfo
        loop.getaddrinfo = _fake_getaddrinfo
        try:
            checks = {
                "worker_docker_rce": await proxy_mod.check_destination("25.64.163.241", 32376),
                "worker_any_port": await proxy_mod.check_destination("25.64.163.241", 80),
                "doc_node": await proxy_mod.check_destination("25.64.163.244", 80),
                "core_hub_port": await proxy_mod.check_destination("25.64.163.240", 32101),
                "hub_guardian": await proxy_mod.check_destination("hub", 8091),
                "platform_svc": await proxy_mod.check_destination("platform", 8000),
                "mock_isc_svc": await proxy_mod.check_destination("mock-isc", 9100),
                "dns_rebind_worker": await proxy_mod.check_destination("rebind-worker.evil", 443),
                "cidr_deny": await proxy_mod.check_destination("cidr-hit.evil", 443),
                "port_range_block": await proxy_mod.check_destination("www.example.com", 32305),
                "docker_2375": await proxy_mod.check_destination("www.example.com", 2375),
                "biz_scenario_svc": await proxy_mod.check_destination("supervision", 8000),
                "public_https": await proxy_mod.check_destination("www.example.com", 443),
            }
            return checks
        finally:
            loop.getaddrinfo = orig

    res = asyncio.run(_run())
    for blocked_k in (
        "worker_docker_rce",
        "worker_any_port",
        "doc_node",
        "core_hub_port",
        "hub_guardian",
        "platform_svc",
        "mock_isc_svc",
        "dns_rebind_worker",
        "cidr_deny",
        "port_range_block",
        "docker_2375",
    ):
        assert res[blocked_k][0] is False, f"{blocked_k} 必须被硬拦截，实际: {res[blocked_k]}"
    assert res["biz_scenario_svc"][0] is True
    assert res["public_https"][0] is True


def test_p0_3_p0_7_p2_7_instance_runtime_supervision_iptables_probe_and_nfs_cursor(tmp_path):
    """P0-3/P1-3/P0-7/P0-8/P2-7 回归：front-proxy 子进程监护与 WS 错误防崩溃、audit-watch NFS 游标路径、start.sh DSH_IPT_PROBE 探测。"""
    # 1) audit-watch.mjs 默认游标随 DSH_PERSIST_STATE_DIR 落入共享状态目录
    audit_src = (DEPLOY_DIR / "instance" / "audit-watch.mjs").read_text(encoding="utf-8")
    assert "process.env.DSH_PERSIST_STATE_DIR || '/home/dsh/.dsh'" in audit_src
    assert "'.audit-cursor.json'" in audit_src

    # 2) front-proxy.cjs 监护 DSH_SUPERVISE_PIDS 并在 ESRCH 时触发自愈退出 + WS upgrade 容错
    fp_path = DEPLOY_DIR / "instance" / "front-proxy.cjs"
    fp_src = fp_path.read_text(encoding="utf-8")
    assert 'socket.on("error"' in fp_src
    assert "socket.destroyed || !socket.writable" in fp_src
    assert 'typeof res.destroy === "function"' in fp_src

    node_check = subprocess.run(
        [
            "node",
            "-e",
            f"""
const assert = require('node:assert/strict');
const fp = require({json.dumps(str(fp_path))});
assert.deepEqual(fp.parseSupervisedPids('123, 456, bad, 1'), [123, 456]);
let deadPid = null;
const timer = fp.startSupervisedPidMonitor('1001,1002', {{
  intervalMs: 200,
  checkPid(pid) {{
    if (pid === 1002) {{
      const err = new Error('ESRCH');
      err.code = 'ESRCH';
      throw err;
    }}
  }},
  onDead(pid) {{ deadPid = pid; }},
}});
setTimeout(() => {{
  clearInterval(timer);
  assert.equal(deadPid, 1002);
  console.log('OK');
}}, 350);
""",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert node_check.returncode == 0, f"STDOUT:{node_check.stdout}\nSTDERR:{node_check.stderr}"
    assert "OK" in node_check.stdout

    # 3) start.sh 真实执行 DSH_IPT_PROBE 候选探测片段：当 iptables(nft) 缺 conntrack/state 而 iptables-legacy 支持时，
    #    必须回退到 iptables-legacy 且在回退前绝不触碰 OUTPUT 链策略！
    start_sh = (DEPLOY_DIR / "instance" / "start.sh").read_text(encoding="utf-8")
    assert 'export DSH_SUPERVISE_PIDS="${DSH_PID},${SP_PID}"' in start_sh
    assert 'setpriv --reuid=dsh --regid=dsh --init-groups test -w "$_top_dir"' in start_sh
    for _sp_line in start_sh.splitlines():
        if "setpriv" in _sp_line and "--reuid" in _sp_line:
            assert any(
                flag in _sp_line for flag in ("--init-groups", "--clear-groups", "--keep-groups")
            ), f"Debian util-linux setpriv 缺少组策略参数必报错退出: {_sp_line}"
    assert "no_root_squash" in start_sh
    assert "curl -fsS -m 5" in start_sh
    assert "for _wl_try in 1 2 3;" in start_sh

    probe_start = start_sh.index('\n    _IPT_BIN=""')
    probe_end = start_sh.index('\n    if [ -n "$_IPT_BIN" ]; then', probe_start)
    probe_snippet = start_sh[probe_start:probe_end]

    fake_bin = tmp_path / "ipt_bin"
    fake_bin.mkdir()
    ipt_log = tmp_path / "ipt.log"
    (fake_bin / "iptables").write_text(
        f"#!/usr/bin/env bash\n"
        f'echo "iptables $*" >> "{ipt_log}"\n'
        f'case "$*" in\n'
        f'  *"-m conntrack"*|*"-m state"*) exit 1 ;;\n'
        f'  *) exit 0 ;;\n'
        f'esac\n',
        encoding="utf-8",
    )
    (fake_bin / "iptables-legacy").write_text(
        f"#!/usr/bin/env bash\n"
        f'echo "iptables-legacy $*" >> "{ipt_log}"\n'
        f'exit 0\n',
        encoding="utf-8",
    )
    for b in fake_bin.iterdir():
        b.chmod(0o755)

    r_ipt = subprocess.run(
        [
            "bash",
            "-c",
            f"set -euo pipefail\n_ALLOW_NO_IPTABLES=0\n{probe_snippet}\necho SELECTED=$_IPT_BIN MODE=$_IPT_CONNTRACK_MODE\n",
        ],
        env={**os.environ, "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_ipt.returncode == 0, f"STDOUT:{r_ipt.stdout}\nSTDERR:{r_ipt.stderr}"
    assert "SELECTED=iptables-legacy MODE=conntrack" in r_ipt.stdout
    log_lines = ipt_log.read_text(encoding="utf-8").splitlines()
    assert not any(ln.startswith("iptables ") and "-P OUTPUT DROP" in ln for ln in log_lines)
    assert any(ln.startswith("iptables-legacy ") and "-P OUTPUT DROP" in ln for ln in log_lines)


def test_p0_6_p1_1_guardian_running_preference_run_task_env_stats_cache_and_reconfigure_rollback(monkeypatch):
    """P0-6/P1-1/P1-5/P2-4 回归：guardian 优先定位运行态容器、run-task 继承目标容器跨机代理与 NO_PROXY、
    /stats 单飞缓存与远程 Worker 内存聚合、_reconfigure_app_with_client 改名 _bak 与失败自动回滚、DSH_EXTRA_FONTS_DIR 挂载。"""
    g_mod = _load_guardian_isolated(monkeypatch, "_test_guardian_audit_fixes")
    monkeypatch.setenv("DSH_DOCKER_HOSTS", "tcp://10.185.1.21:32376,tcp://10.185.1.22:32376")
    monkeypatch.setenv("DSH_EXTRA_FONTS_DIR", "/nonexistent/host/data/fonts")

    # 1) _find_instance_container 跨 Worker 优先返回 Running=True 容器，跳过旧 Exited 容器
    closed = []

    class _FindCli:
        def __init__(self, label, running):
            self.label = label
            self._running = running
            self.containers = types.SimpleNamespace(get=self._get)

        def _get(self, cname):
            return types.SimpleNamespace(
                name=cname,
                status="running" if self._running else "exited",
                client=self,
                attrs={
                    "State": {"Running": self._running},
                    "Config": {
                        "Env": [
                            "DSH_EGRESS_PROXY_URL=http://10.185.1.10:32103",
                            "DSH_PLATFORM_URL=http://10.185.1.10:32102",
                            "JUPYTERHUB_API_URL=http://10.185.1.10:32101/hub/api",
                        ]
                    },
                },
                exec_run=lambda cmd, **kw: types.SimpleNamespace(exit_code=0, output=b"ok"),
            )

        def close(self):
            closed.append(self.label)

    monkeypatch.setattr(
        g_mod,
        "_worker_docker_clients",
        lambda **_kw: [("w1-stale", _FindCli("w1-stale", False)), ("w2-live", _FindCli("w2-live", True))],
    )
    node, ctr = g_mod._find_instance_container("dsh-web-alice")
    assert node == "w2-live" and ctr.status == "running"
    assert closed == ["w1-stale"]

    # 2) /instances/run-task 继承目标容器自身的跨机 DSH_EGRESS_PROXY_URL / DSH_PLATFORM_URL 并将核心 IP 写入 NO_PROXY
    captured_exec = []

    class _ExecCtr:
        name = "dsh-web-alice"
        status = "running"
        client = None
        attrs = {
            "State": {"Running": True},
            "Config": {
                "Env": [
                    "DSH_EGRESS_PROXY_URL=http://10.185.1.10:32103",
                    "DSH_PLATFORM_URL=http://10.185.1.10:32102",
                    "JUPYTERHUB_API_URL=http://10.185.1.10:32101/hub/api",
                ]
            },
        }

        def exec_run(self, cmd, **kw):
            captured_exec.append(kw)
            return types.SimpleNamespace(exit_code=0, output=b"done")

    monkeypatch.setattr(g_mod, "_find_instance_container", lambda _cname: ("w2-live", _ExecCtr()))
    h = g_mod.Handler.__new__(g_mod.Handler)
    st_code, _ = h._run_instance_task({"username": "alice", "prompt": "巡检", "wait": False})
    assert st_code == 200
    env_sent = captured_exec[-1]["environment"]
    assert env_sent["HTTP_PROXY"] == "http://10.185.1.10:32103"
    assert env_sent["DSH_PLATFORM_URL"] == "http://10.185.1.10:32102"
    assert "10.185.1.10" in env_sent["NO_PROXY"]

    # 3) /stats 单飞 8s TTL 缓存 + 远程 Worker 内存总量聚合（不报 CCE01 /proc/meminfo）
    g_mod._STATS_CACHE_STATE.update({"ts": 0.0, "data": None, "inflight": None})
    stats_calls = {"n": 0}

    class _StatsCli:
        def __init__(self, label, mem_gb):
            self.label = label
            self._mem = mem_gb * (1024**3)
            self.containers = types.SimpleNamespace(list=lambda: [])

        def info(self):
            return {"MemTotal": self._mem}

        def close(self):
            pass

    def _stats_clients(**_kw):
        stats_calls["n"] += 1
        return [("w1", _StatsCli("w1", 32)), ("w2", _StatsCli("w2", 32))]

    monkeypatch.setattr(g_mod, "_worker_docker_clients", _stats_clients)
    monkeypatch.setenv("DSH_STATS_CACHE_TTL_SEC", "8")
    s1 = h._stats()
    s2 = h._stats()
    assert stats_calls["n"] == 1
    assert s1["host_memory"]["scope"] == "workers"
    assert s1["host_memory"]["total_mb"] == 65536.0
    assert s2["host_memory"]["total_mb"] == 65536.0

    # 4) _reconfigure_app_with_client：创建前 rename 旧容器为 _bak，失败自动回滚旧容器名并重新拉起，且挂载 DSH_EXTRA_FONTS_DIR
    actions = []
    seen_volumes = []

    class _OldAppCtr:
        name = "dsh-app-demo"
        labels = {"dsh.managed_app": "demo", "dsh.version": "1.0.0", "dsh.host_port": "32210"}
        attrs = {"Config": {"Image": "dsh-app-demo:1.0.0", "Env": []}, "HostConfig": {"PortBindings": {"8000/tcp": [{"HostPort": "32210"}]}}}
        image = types.SimpleNamespace(tags=["dsh-app-demo:1.0.0"])

        def stop(self, timeout=10):
            actions.append("stop")

        def rename(self, new_name):
            actions.append(f"rename:{new_name}")

        def start(self):
            actions.append("start")

        def remove(self, force=False):
            actions.append("remove")

    old_ctr = _OldAppCtr()

    class _FailRunContainers:
        def get(self, name):
            if name == "dsh-app-demo":
                return old_ctr
            raise KeyError(name)

        def run(self, image, **kw):
            seen_volumes.append(kw.get("volumes") or {})
            raise RuntimeError("boom on new container")

    fake_cli = types.SimpleNamespace(containers=_FailRunContainers())
    rc_code, rc_body = h._reconfigure_app_with_client(fake_cli, "demo", {"env": {"FOO": "bar"}})
    assert rc_code == 500 and "回滚" in rc_body["error"]
    assert actions == ["stop", "rename:dsh-app-demo_bak", "rename:dsh-app-demo", "start"]
    assert "/nonexistent/host/data/fonts" in seen_volumes[-1]


def test_p1_4_p2_3_p1_15_isc_auth_xff_cookie_path_and_spawn_pending_stop_loop(monkeypatch):
    """P1-4/P2-3/P1-15 回归：isc_auth 剥离最左 X-Forwarded-For 且单 IP 阈值 >= 60、OAuth state Cookie 按 hub.base_url 清理、spawn_pending 遇到 401/403/404 停止死循环。"""
    spec = importlib.util.spec_from_file_location("_isc_auth_audit_fix", HUB_DIR / "isc_auth.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    # 1) _extract_client_ip 优先取 X-Forwarded-For 最左 IP
    h_xff = types.SimpleNamespace(
        request=types.SimpleNamespace(
            remote_ip="10.0.0.1",
            headers={"X-Forwarded-For": "25.64.10.88, 10.0.0.1"},
        )
    )
    assert mod._extract_client_ip(h_xff) == "25.64.10.88"

    # 2) 单 IP 限流阈值提升至 max(60, max_failures * 12)：同一 ELB IP 下 15 名不同员工输错密码绝不触发全员 429
    limiter = mod._DirectLoginRateLimiter(max_failures=5, window_seconds=300)
    for i in range(15):
        limiter.record_failure(f"user_{i}", "10.0.0.1")
    assert limiter.is_blocked("fresh_user", "10.0.0.1") is False
    for i in range(45):
        limiter.record_failure(f"more_user_{i}", "10.0.0.1")
    assert limiter.is_blocked("fresh_user", "10.0.0.1") is True

    # 3) check_state 清空最后一个 state 时携带 path=self.hub.base_url
    cleared_calls = []

    class _Cb(mod.IscCallbackHandler):
        def __init__(self):
            self.hub = types.SimpleNamespace(base_url="/hub/")
            self.log = logging.getLogger("test")
            self._cookie = mod._serialize_state({"state_id": "s1", "states": {"s1": {"state_id": "s1", "next_url": "/"}}})

        def get_secure_cookie(self, name):
            return self._cookie.encode("utf-8")

        def get_argument(self, name, default=""):
            return "s1" if name == "state" else default

        def clear_cookie(self, name, **kw):
            cleared_calls.append((name, kw))

    cb = _Cb()
    cb.check_state()
    assert cleared_calls == [(mod.STATE_COOKIE_NAME, {"path": "/hub/"})]

    # 4) spawn_pending.html 在 401/403 跳转 /hub/login、404 跳转 /hub/home 并限制最大连续重试次数
    sp_html = (HUB_DIR / "templates" / "spawn_pending.html").read_text(encoding="utf-8")
    assert "maxConsecutiveRetries" in sp_html
    assert "r.status === 401 || r.status === 403" in sp_html
    assert "window.location.replace('/hub/login')" in sp_html
    assert "r.status === 404" in sp_html
    assert "window.location.replace('/hub/home')" in sp_html


def test_p0_4_p0_5_p0_9_packaging_installers_dshctl_and_ci_workflow(tmp_path):
    """P0-4/P0-5/P0-8/P0-9/P1-9/P2-1/P2-5 回归：build-offline 跳过 build.mjs/剔除 doc-service 依赖与 dev-mock profile、
    dshctl doctor 端口 32104 与无 build 自动省 --build、install* 无 1.1.1.1 与 ENVIRON awk、install-worker 保留 ExecStart 与 NFS root_squash 强检、CI fetch-depth: 0。"""
    import tarfile
    import yaml

    # 1) dshctl.sh doctor 使用正确变量名 DSH_PUBLIC_PORT / DSH_PLATFORM_PORT / DSH_LLM_GATEWAY_PORT=32104，且无 build: 自动省 --build
    dshctl_src = (DEPLOY_DIR / "dshctl.sh").read_text(encoding="utf-8")
    assert 'cfg("DSH_PUBLIC_PORT"' in dshctl_src
    assert 'cfg("DSH_PLATFORM_PORT"' in dshctl_src
    assert 'cfg("DSH_LLM_GATEWAY_PORT"' in dshctl_src and '"32104"' in dshctl_src
    assert 'cfg("DSH_PLATFORM_BIND"' in dshctl_src
    assert 'cfg("DSH_LLM_GATEWAY_BIND"' in dshctl_src
    assert "grep -qE '^[[:space:]]+build:'" in dshctl_src

    # 2) build-offline.sh：SKIP_BUILD=1 跳过 node build.mjs；control/core 剥离 single-host-deps.yml 中 doc-service 并给 mock-isc 加 dev-mock profile
    fake_bin = tmp_path / "pack_bin"
    fake_bin.mkdir()
    node_called = tmp_path / "node-called"
    (fake_bin / "node").write_text(f"#!/usr/bin/env bash\necho called > '{node_called}'\nexit 99\n", encoding="utf-8")
    (fake_bin / "docker").write_text(
        "#!/usr/bin/env bash\n"
        'if [ "${1:-}" = "save" ]; then printf "FAKE_TAR"; exit 0; fi\n'
        "exit 0\n",
        encoding="utf-8",
    )
    for b in fake_bin.iterdir():
        b.chmod(0o755)

    out_dir = tmp_path / "dist"
    r_pack = subprocess.run(
        ["bash", str(DEPLOY_DIR / "build-offline.sh"), "--role=core", "--skip-build", "--version=9.9.9", f"--out-dir={out_dir}"],
        env={**os.environ, "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}", "PY_BIN": sys.executable},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_pack.returncode == 0, f"STDOUT:{r_pack.stdout}\nSTDERR:{r_pack.stderr}"
    assert not node_called.exists(), "SKIP_BUILD=1 时不得调用 node build.mjs"
    core_tar = out_dir / "dsh-web-offline-core-9.9.9-amd64.tar"
    with tarfile.open(core_tar, "r") as tf:
        core_comp = yaml.safe_load(tf.extractfile("dsh-web-offline-core-9.9.9-amd64/deploy/stacks/04-core/compose.yml").read().decode("utf-8"))
        deps_comp = yaml.safe_load(tf.extractfile("dsh-web-offline-core-9.9.9-amd64/deploy/stacks/single-host-deps.yml").read().decode("utf-8"))
    assert core_comp["services"]["mock-isc"]["profiles"] == ["dev-mock"]
    assert core_comp["services"]["doc-service"]["profiles"] == ["local-doc"]
    assert "doc-service" not in (deps_comp["services"]["platform"].get("depends_on") or {})

    # 3) install.sh / install-doc.sh / install-worker.sh 零 1.1.1.1 公网探测，使用 ENVIRON awk 与 mkdir -m 0755
    for rel in ("offline/install.sh", "offline/install-doc.sh", "offline/install-worker.sh"):
        src = (DEPLOY_DIR / rel).read_text(encoding="utf-8")
        assert "1.1.1.1" not in src, f"{rel} 仍残留 1.1.1.1 探测"
        assert "ip -4 -o addr" in src
    assert 'mkdir -m 0755 -p "${FINAL_FONTS}"' in (DEPLOY_DIR / "offline/install-doc.sh").read_text(encoding="utf-8")
    assert 'ENVIRON["_DSH_KV_V"]' in (DEPLOY_DIR / "offline/install.sh").read_text(encoding="utf-8")
    assert 'ENVIRON["_DSH_KV_V"]' in (DEPLOY_DIR / "offline/install-doc.sh").read_text(encoding="utf-8")

    # 4) install-worker.sh：保留 docker.service 既有 ExecStart 参数、daemon.json 已有 hosts 时无 -H 冲突、NFS root_squash 失败硬终止
    wk_bin = tmp_path / "wk_bin"
    wk_bin.mkdir()
    (wk_bin / "docker").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    (wk_bin / "chown").write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")
    for b in wk_bin.iterdir():
        b.chmod(0o755)

    fake_users = tmp_path / "nfs_users"
    fake_users.mkdir()
    r_squash = subprocess.run(
        ["bash", str(DEPLOY_DIR / "offline/install-worker.sh")],
        env={
            **os.environ,
            "PATH": f"{wk_bin}:{os.environ.get('PATH', '')}",
            "SKIP_LOAD": "1",
            "USERS_DIR": str(fake_users),
            "FORCE_NFS_CHOWN_PROBE": "1",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_squash.returncode != 0
    assert "no_root_squash" in r_squash.stderr

    # 保留 docker.service --containerd 参数 & daemon.json 已含 hosts 时写入 daemon.json 且 drop-in 不含 -H
    unit_file = tmp_path / "docker.service"
    unit_file.write_text("[Service]\nExecStart=/usr/bin/dockerd -H fd:// --containerd=/run/containerd/containerd.sock\n", encoding="utf-8")
    djson = tmp_path / "daemon.json"
    djson.write_text('{"hosts": ["unix:///var/run/docker.sock"]}\n', encoding="utf-8")
    dropin = tmp_path / "dropin"
    r_dh = subprocess.run(
        ["bash", str(DEPLOY_DIR / "offline/install-worker.sh")],
        env={
            **os.environ,
            "PATH": f"{wk_bin}:{os.environ.get('PATH', '')}",
            "SKIP_LOAD": "1",
            "SKIP_SYSTEMCTL": "1",
            "USERS_DIR": str(tmp_path / "absent_users"),
            "CONFIGURE_DAEMON": "1",
            "NODE_IP": "25.64.163.241",
            "DOCKER_DAEMON_JSON": str(djson),
            "DOCKER_SYSTEMD_DROPIN_DIR": str(dropin),
            "DOCKER_SERVICE_UNIT_FILE": str(unit_file),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_dh.returncode == 0, f"STDOUT:{r_dh.stdout}\nSTDERR:{r_dh.stderr}"
    merged = json.loads(djson.read_text(encoding="utf-8"))
    assert "tcp://25.64.163.241:32376" in merged["hosts"]
    dropin_txt = (dropin / "dsh-worker.conf").read_text(encoding="utf-8")
    assert "--containerd=/run/containerd/containerd.sock" in dropin_txt
    assert "-H" not in dropin_txt

    # 5) offline-packages.yml：fetch-depth: 0、deploy/fonts/ 触发 doc+worker+core、plugins/ui-kit/non-04-core 触发 need_control
    wf_raw = (REPO_ROOT / ".github/workflows/offline-packages.yml").read_text(encoding="utf-8")
    wf = yaml.safe_load(wf_raw)
    checkout_step = wf["jobs"]["build-offline-bundles"]["steps"][0]
    assert checkout_step["with"]["fetch-depth"] == 0
    assert 'f.startswith("deploy/fonts/")' in wf_raw
    assert 'deploy/instance/community-bundles.py' in wf_raw
    assert 'deploy/stacks/04-core/' in wf_raw
