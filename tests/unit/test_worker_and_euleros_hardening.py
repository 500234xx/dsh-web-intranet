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
        def __init__(self):
            self.client_kwargs = {}
            self.host_ip = ""
            self.use_internal_ip = True
            self._client = None
            self.state_loaded = {}
            self.start_seen_worker_urls = []
            self.log = logging.getLogger("JupyterHub")

        def get_state(self):
            return {}

        def load_state(self, state):
            self.state_loaded = dict(state or {})

        async def start(self):
            self.start_seen_worker_urls.append(self.client_kwargs.get("base_url", ""))
            return ("10.0.0.1", 32300)

        async def get_object(self):
            return None

        async def create_object(self):
            return {"Id": "fake-ctr"}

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

    # 3) bob 在 Worker0 仅残留 exited 容器 + 本地卷 -> NFS 模式下重新均衡到更空闲的 Worker2
    assert select_fn("bob", workers, api_client_factory=_FakeApiClient, shared_storage=True) == workers[2]

    # 4) IntranetSpawner.start()：即使 sqlite load_state 残留陈旧 saved_host=Worker0 且曾缓存 _client，
    #    重新拉起已停止用户时也必须重新均衡至最空闲节点，并关闭/重置旧 _client
    closed_stale_client = []

    class _StaleDockerClient:
        def close(self):
            closed_stale_client.append(True)

    cluster_state[workers[1]]["containers"] = []  # Worker1 0 运行实例（最空闲）
    monkeypatch.setattr(ns["_docker_sdk"], "APIClient", lambda base_url, timeout=4: _FakeApiClient(base_url))

    sp = spawner_cls()
    sp.user = types.SimpleNamespace(name="dave")
    sp.load_state({"worker_docker_host": workers[0]})
    assert sp._selected_worker_url == workers[0]
    sp._client = _StaleDockerClient()

    asyncio.run(sp.start())
    assert sp._selected_worker_url == workers[1]
    assert sp.client_kwargs == {"base_url": workers[1]}
    assert sp.start_seen_worker_urls == [workers[1]]
    assert closed_stale_client == [True]
    assert sp._client is None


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
