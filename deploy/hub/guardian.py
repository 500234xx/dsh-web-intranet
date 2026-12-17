"""实例守护、实时容器指标采集、全栈应用编排器与受控自动化任务执行器（hub 内托管 service）。

职责：
1. 盯 docker die 事件：用户实例容器异常退出（非 0/143）时按指数退避
   重新 spawn；10 分钟内超过 5 次熔断，30 分钟后自动复位。
2. /stats HTTP 端点：并发采集运行中用户实例容器的实时 CPU / 内存 / PIDs 指标供 /ops 监测。
3. /apps/deploy | /apps/remove | /apps/logs | /apps/status：全栈一体包（.tgz）隔离后端容器构建、启动、日志查看与下架清理。
4. /instances/run-task：在指定用户运行中实例容器内以非 root（user="dsh"）参数列表安全调用 `dsh headless`。
"""

import base64
from datetime import datetime, timezone
import hmac
import http.client
import io
import json
import os
import re
import selectors
import shutil
import socket
import sys
import tarfile
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo

_GUARDIAN_DIR = os.path.dirname(os.path.abspath(__file__))
if _GUARDIAN_DIR not in sys.path:
    sys.path.insert(0, _GUARDIAN_DIR)

import docker
import pause_state as _pause_state

_SH_TZ = ZoneInfo("Asia/Shanghai")


def _fmt_started_at(raw_val) -> str:
    """将 Docker State.StartedAt（UTC 纳秒 ISO）统一转换为带显式 +08:00 偏移量的北京时间 ISO 串。"""
    s = str(raw_val or "").strip()
    if not s or s.startswith("0001-"):
        return ""
    norm = s.replace("Z", "+00:00")
    norm = re.sub(r"\.(\d{6})\d+([+-]\d{2}:\d{2})?$", lambda m: f".{m.group(1)}{m.group(2) or ''}", norm)
    try:
        dt = datetime.fromisoformat(norm)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(_SH_TZ).strftime("%Y-%m-%dT%H:%M:%S+08:00")
    except ValueError:
        return s[:19]


def parse_worker_docker_hosts(env_map: dict | None = None) -> list[str]:
    """解析多节点池 DSH_DOCKER_HOSTS（非空时为主权威源，逗号分隔、去尾斜杠去重保序），为空时回退 DSH_DOCKER_HOST。"""
    src = os.environ if env_map is None else env_map
    merged: list[str] = []
    for chunk in str(src.get("DSH_DOCKER_HOSTS") or "").split(","):
        val = chunk.strip().rstrip("/")
        if val and val not in merged:
            merged.append(val)
    if merged:
        return merged
    single = str(src.get("DSH_DOCKER_HOST") or "").strip().rstrip("/")
    if single:
        merged.append(single)
    return merged


_CORE_LOG_SERVICES = {"hub", "platform", "model-gateway", "doc-service", "egress-proxy", "pypi", "verdaccio", "platform-db", "litellm-db"}
_SCENARIO_SVC_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{1,63}$")


def parse_port_range(raw_range: str, default: tuple[int, int] = (32200, 32299)) -> tuple[int, int]:
    """解析确定性高端口区间（默认托管应用 32200-32299）。"""
    m = re.match(r"^\s*(\d{4,5})\s*-\s*(\d{4,5})\s*$", str(raw_range or ""))
    if not m:
        return default
    lo, hi = int(m.group(1)), int(m.group(2))
    if lo < 10000 or hi > 65535 or lo > hi:
        return default
    return lo, hi


def allocate_app_host_port(cli, svc_name: str, port_range: tuple[int, int] = (32200, 32299)) -> int:
    """在 32200-32299 端口池中为全栈托管应用分配确定性宿主机高端口（同服务升级优先保持原端口）。"""
    lo, hi = port_range
    span = hi - lo + 1
    cname = f"dsh-app-{svc_name}"
    used: set[int] = set()
    try:
        for c in cli.containers.list(all=True):
            labels = c.labels or {}
            raw_hp = labels.get("dsh.host_port")
            hp = int(raw_hp) if str(raw_hp or "").isdigit() else None
            if hp is None:
                p_map = ((c.attrs or {}).get("HostConfig") or {}).get("PortBindings") or {}
                for binds in p_map.values():
                    for b in binds or []:
                        raw_bp = b.get("HostPort") if isinstance(b, dict) else None
                        if str(raw_bp or "").isdigit():
                            cand_p = int(raw_bp)
                            if lo <= cand_p <= hi:
                                hp = cand_p
                                break
            if hp is not None and lo <= hp <= hi:
                if c.name == cname or labels.get("dsh.managed_app") == svc_name:
                    return hp
                used.add(hp)
    except Exception:
        pass
    offset = zlib.crc32(svc_name.encode("utf-8")) % span
    for i in range(span):
        cand = lo + ((offset + i) % span)
        if cand not in used:
            return cand
    raise RuntimeError(f"全栈应用高端口池 {lo}-{hi} 已耗尽")


def _close_docker_client(cli) -> None:
    """安全关闭临时 DockerClient，防止长时间运行累积 socket FD 泄漏。"""
    if cli is not None and hasattr(cli, "close"):
        try:
            cli.close()
        except Exception:
            pass


def _docker_client(base_url: str = "", *, timeout: int | None = 5):
    """支持可选远程计算节点 Docker Engine，查询客户端默认 5s 超时（events 长流显式传 timeout=None）。"""
    target = (base_url or "").strip().rstrip("/")
    if not target:
        hosts = parse_worker_docker_hosts()
        if hosts:
            target = hosts[0]
    if target:
        try:
            return docker.DockerClient(base_url=target, timeout=timeout)
        except TypeError:
            return docker.DockerClient(base_url=target)
    try:
        return docker.from_env(timeout=timeout)
    except TypeError:
        return docker.from_env()


def _worker_docker_clients(*, timeout: int | None = 5) -> list[tuple[str, object]]:
    """返回全部配置的 Worker 节点客户端列表 [(node_label, client), ...]。"""
    hosts = parse_worker_docker_hosts()
    if not hosts:
        return [("local", _docker_client(timeout=timeout))]
    clients: list[tuple[str, object]] = []
    for h in hosts:
        label = urllib.parse.urlparse(h).hostname or h
        try:
            clients.append((label, _docker_client(h, timeout=timeout)))
        except Exception:
            continue
    return clients


def _core_docker_client(*, timeout: int | None = 5):
    """核心控制面本地 Docker 客户端（始终连接 04-core 所在宿主机 docker.sock，查询默认 5s 超时）。"""
    try:
        return docker.from_env(timeout=timeout)
    except TypeError:
        return docker.from_env()


def _find_instance_container(cname: str):
    """跨全部 Worker 节点池定位指定用户的 dsh-web-<username> 容器（优先返回运行态容器，无运行态再回退最近非运行态）。"""
    clients = _worker_docker_clients()
    running_match = (None, None, None)   # (node_label, ctr, cli)
    fallback_match = (None, None, None)  # (node_label, ctr, cli)
    closed_ids: set[int] = set()

    def _close_once(cli_obj) -> None:
        if cli_obj is None:
            return
        cid = id(cli_obj)
        if cid in closed_ids:
            return
        closed_ids.add(cid)
        _close_docker_client(cli_obj)

    for node_label, cli in clients:
        try:
            ctr = cli.containers.get(cname)
        except Exception:
            _close_once(cli)
            continue
        st = (getattr(ctr, "attrs", None) or {}).get("State") or {}
        is_running = bool(st.get("Running")) or getattr(ctr, "status", "") == "running"
        if is_running:
            running_match = (node_label, ctr, cli)
            break
        if fallback_match[1] is None:
            fallback_match = (node_label, ctr, cli)
        else:
            _close_once(cli)

    chosen = running_match if running_match[1] is not None else fallback_match
    matched_cli = chosen[2]
    for _, cli in clients:
        if cli is not matched_cli:
            _close_once(cli)
    return chosen[0], chosen[1]


API = os.environ["JUPYTERHUB_API_URL"].rstrip("/")
TOKEN = os.environ["JUPYTERHUB_API_TOKEN"]
RUNNER_TOKEN = os.environ.get("DSH_PLATFORM_API_TOKEN", "")
PLATFORM_URL = (
    os.environ.get("DSH_PLATFORM_URL")
    or os.environ.get("DSH_PLATFORM_INTERNAL_URL")
    or "http://platform:8000"
).strip().rstrip("/")
INTERNAL_NET = os.environ.get("DSH_INTERNAL_NETWORK", "dsh-web-internal")
_APP_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,28}$")
_USERNAME_RE = re.compile(r"^[a-zA-Z0-9._-]{1,64}$")
_RESERVED_APPS = {
    "platform", "hub", "verdaccio", "model-gateway",
    "egress-proxy", "doc-service", "mock-isc", "litellm-db", "platform-db",
    "mock-llm", "market-sync", "instance-image",
    "pypi", "npm", "artifacts",
}
_FORBIDDEN_ENV_KEYS = {
    "LD_PRELOAD", "LD_LIBRARY_PATH", "PYTHONPATH", "PYTHONSTARTUP",
    "NODE_OPTIONS", "BASH_ENV", "ENV", "DOCKER_HOST", "PATH",
}
_MAX_SINGLE_FILE_BYTES = 20 * 1024 * 1024
_MAX_TOTAL_TAR_BYTES = 64 * 1024 * 1024
BIND = ("0.0.0.0", 8091)
WINDOW = 600          # 熔断窗口（秒）
MAX_RESPAWN = 5       # 窗口内最多重拉次数
COOLDOWN = 1800       # 熔断后冷却
IGNORE_EXIT = {0, 143}  # 0=干净退出；143=SIGTERM（docker stop/idle 回收）
NO_RESPAWN_EXIT = {137}  # 137=SIGKILL/OOMKilled（禁止自动重拉引发 OOM 崩溃风暴）


def _should_respawn_exit(code: int, attrs: dict | None = None) -> tuple[bool, str]:
    """判断异常退出容器是否允许自动重拉，返回 (should_respawn, reason)。"""
    if code in IGNORE_EXIT:
        return False, "graceful"
    if code in NO_RESPAWN_EXIT or str((attrs or {}).get("oomKilled") or "").strip().lower() == "true":
        return False, "oom_killed"
    return True, "crash"

_attempts = {}   # user -> [ts, ...]
_circuit = {}    # user -> cooldown_until
_lock = threading.Lock()


def _hub_post(path, body: bytes | None = None):
    headers = {"Authorization": f"token {TOKEN}"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(API + path, data=body, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status
    except Exception as exc:
        return getattr(exc, "code", -1)


def _hub_get_json(path: str, timeout: float = 15.0):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(
        API + path,
        method="GET",
        headers={"Authorization": f"token {TOKEN}", "Accept": "application/json"},
    )
    try:
        with opener.open(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", errors="replace") or "{}"
            return int(getattr(r, "status", 200)), json.loads(raw)
    except Exception as exc:
        return getattr(exc, "code", -1), None


def _hub_delete(path: str, timeout: float = 30.0) -> int:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(
        API + path,
        method="DELETE",
        headers={"Authorization": f"token {TOKEN}"},
    )
    try:
        with opener.open(req, timeout=timeout) as r:
            return int(getattr(r, "status", 200))
    except Exception as exc:
        return getattr(exc, "code", -1)


def _respawn(user):
    now = time.time()
    with _lock:
        if _circuit.get(user, 0) > now:
            return
        hits = [t for t in _attempts.get(user, []) if now - t < WINDOW]
        if len(hits) >= MAX_RESPAWN:
            _circuit[user] = now + COOLDOWN
            _attempts[user] = []
            print(f"[guardian] {user} 熔断：{MAX_RESPAWN} 次重拉均失败，"
                  f"冷却 {COOLDOWN}s", flush=True)
            return
        hits.append(now)
        _attempts[user] = hits
        delay = 15 * (2 ** (len(hits) - 1))
    time.sleep(min(delay, 240))
    code = _hub_post(f"/users/{user}/server")
    print(f"[guardian] {user} 崩溃重拉 → spawn HTTP {code}", flush=True)


def _watch_node_events(host_url: str = ""):
    while True:
        cli = None
        try:
            cli = _docker_client(host_url, timeout=None)
            for ev in cli.events(decode=True,
                                 filters={"type": "container", "event": "die"}):
                attrs = (ev.get("Actor") or {}).get("Attributes", {})
                name = attrs.get("name", "")
                if not name.startswith("dsh-web-"):
                    continue
                # compose 基础设施容器（dsh-web-platform-1 等）带 container-number 标签；
                # DockerSpawner 拉起的用户实例只继承了镜像层的 service=instance-image，无 container-number
                if attrs.get("com.docker.compose.container-number"):
                    continue
                user = name.removeprefix("dsh-web-")
                _remove_paused_user(user)
                _clear_recent_unpaused_target(user)
                try:
                    code = int((ev.get("Actor") or {}).get("Attributes", {})
                               .get("exitCode", "0"))
                except ValueError:
                    code = 0
                should_respawn, reason = _should_respawn_exit(code, attrs)
                if not should_respawn:
                    if reason == "oom_killed":
                        print(
                            f"[guardian] 警告：{user} 实例因 OOM/SIGKILL 退出 code={code} (node={host_url or 'local'})，"
                            "跳过自动重拉以防止 OOM 崩溃风暴",
                            flush=True,
                        )
                    continue
                print(f"[guardian] {user} 实例异常退出 code={code} (node={host_url or 'local'})", flush=True)
                threading.Thread(target=_respawn, args=(user,),
                                 daemon=True).start()
        except Exception as exc:
            print(f"[guardian] docker events ({host_url or 'local'}) 断流，5s 重连: {exc}", flush=True)
            time.sleep(5)
        finally:
            _close_docker_client(cli)


def _watch_events():
    hosts = parse_worker_docker_hosts()
    if len(hosts) <= 1:
        _watch_node_events(hosts[0] if hosts else "")
        return
    for h in hosts[1:]:
        threading.Thread(target=_watch_node_events, args=(h,), daemon=True).start()
    _watch_node_events(hosts[0])


def _normalize_workspace_rel_path(raw_path: str, workspace_root: str = "/home/dsh/工作空间") -> str:
    """将工具输出的绝对或相对路径规整为工作空间内安全相对路径；排除隐藏系统目录。"""
    p = str(raw_path or "").strip().replace("\\", "/")
    if not p:
        return ""
    ws_norm = workspace_root.rstrip("/")
    if p.startswith(ws_norm + "/"):
        p = p[len(ws_norm) + 1 :]
    elif p == ws_norm:
        return ""
    elif p.startswith("/"):
        return ""
    while p.startswith("./"):
        p = p[2:]
    p = p.strip("/")
    if not p:
        return ""
    parts = [seg for seg in p.split("/") if seg]
    if not parts or any(seg in (".", "..") for seg in parts):
        return ""
    if parts[0] in (".dsh", ".sgcc-sso-state", ".trash") or parts[0].startswith("."):
        return ""
    return "/".join(parts)


def parse_headless_json_stream(
    raw_text: str,
    *,
    workspace_root: str = "/home/dsh/工作空间",
) -> dict:
    """解析 `dsh headless --json` JSONL 结构化输出流（兼容纯文本测试桩回退）。

    无损提取：
    - `reply`：完整最终回复正文（不受 action_log 2200 字截断）；
    - `session_id`：流内上报的会话标识；
    - `deliverables`：`tool_name == 'present'` 显式交付物路径列表（去重保序）。
    """
    text = str(raw_text or "")
    parsed_events: list[dict] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            evt = json.loads(line)
        except Exception:
            continue
        if isinstance(evt, dict):
            parsed_events.append(evt)

    if not parsed_events:
        return {
            "is_json_stream": False,
            "session_id": "",
            "reply": text.strip(),
            "deliverables": [],
        }

    session_id = ""
    final_reply = ""
    last_assistant_msg = ""
    delta_chunks: list[str] = []
    deliverables: list[str] = []

    def _add_deliverable(cand: object) -> None:
        if isinstance(cand, str):
            norm = _normalize_workspace_rel_path(cand, workspace_root)
            if norm and norm not in deliverables:
                deliverables.append(norm)
        elif isinstance(cand, list):
            for item in cand:
                _add_deliverable(item)
        elif isinstance(cand, dict):
            for k in ("file_path", "path", "filepath", "file", "files", "paths"):
                if k in cand:
                    _add_deliverable(cand[k])

    def _extract_content_text(val: object) -> str:
        if isinstance(val, str):
            return val
        if isinstance(val, list):
            parts: list[str] = []
            for blk in val:
                if isinstance(blk, str):
                    parts.append(blk)
                elif isinstance(blk, dict):
                    btype = str(blk.get("type") or "text").lower()
                    if btype in ("text", "output_text", "markdown") and isinstance(blk.get("text"), str):
                        parts.append(blk["text"])
                    elif btype in ("tool_use", "tool_call") and str(blk.get("name") or blk.get("tool_name") or "") == "present":
                        _add_deliverable(blk.get("input") or blk.get("arguments") or blk.get("args") or {})
            return "".join(parts)
        if isinstance(val, dict):
            if isinstance(val.get("text"), str):
                return val["text"]
            if "content" in val:
                return _extract_content_text(val.get("content"))
        return ""

    for evt in parsed_events:
        sid_cand = (
            evt.get("session_id")
            or evt.get("sessionId")
            or ((evt.get("session") or {}).get("id") if isinstance(evt.get("session"), dict) else "")
        )
        if isinstance(sid_cand, str) and sid_cand.strip():
            session_id = sid_cand.strip()

        if "deliverables" in evt:
            _add_deliverable(evt.get("deliverables"))

        tname = str(evt.get("tool_name") or evt.get("tool") or evt.get("name") or "").strip()
        etype = str(evt.get("type") or evt.get("event") or "").strip().lower()
        if tname == "present":
            _add_deliverable(evt.get("arguments") or evt.get("input") or evt.get("args") or evt)
            _add_deliverable(evt.get("file_path") or evt.get("path") or evt.get("files"))

        for tc in (evt.get("tool_calls") or []) if isinstance(evt.get("tool_calls"), list) else []:
            if isinstance(tc, dict):
                fn = tc.get("function") if isinstance(tc.get("function"), dict) else tc
                fn_name = str(fn.get("name") or tc.get("tool_name") or "").strip()
                if fn_name == "present":
                    raw_args = fn.get("arguments") if "arguments" in fn else tc.get("input")
                    if isinstance(raw_args, str):
                        try:
                            raw_args = json.loads(raw_args)
                        except Exception:
                            raw_args = {"path": raw_args}
                    _add_deliverable(raw_args)

        if etype in ("text_delta", "assistant_delta", "content_block_delta", "delta"):
            delta_val = evt.get("delta")
            if isinstance(delta_val, dict):
                delta_txt = str(delta_val.get("text") or delta_val.get("content") or "")
            elif isinstance(delta_val, str):
                delta_txt = delta_val
            else:
                delta_txt = str(evt.get("text") or "")
            if delta_txt:
                delta_chunks.append(delta_txt)
            continue

        if etype in ("final", "result", "turn_complete", "done"):
            cand_final = (
                evt.get("reply")
                if isinstance(evt.get("reply"), str)
                else (
                    evt.get("final")
                    if isinstance(evt.get("final"), str)
                    else _extract_content_text(evt.get("result") or evt.get("message") or evt.get("content") or evt.get("text") or "")
                )
            )
            if cand_final.strip():
                final_reply = cand_final.strip()
            continue

        role = str(evt.get("role") or ((evt.get("message") or {}).get("role") if isinstance(evt.get("message"), dict) else "")).lower()
        if role == "assistant" or etype in ("assistant", "assistant_message", "message"):
            msg_obj = evt.get("message") if isinstance(evt.get("message"), dict) else evt
            txt_blk = _extract_content_text(msg_obj.get("content") if "content" in msg_obj else msg_obj.get("text") or "")
            if txt_blk.strip():
                last_assistant_msg = txt_blk.strip()
                delta_chunks.clear()

    resolved_reply = final_reply or last_assistant_msg or "".join(delta_chunks).strip()
    return {
        "is_json_stream": True,
        "session_id": session_id,
        "reply": resolved_reply,
        "deliverables": deliverables,
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _auth(self) -> bool:
        expected = str(os.environ.get("DSH_PLATFORM_API_TOKEN", RUNNER_TOKEN) or "").strip()
        if not expected:
            return False
        auth_hdr = str(self.headers.get("Authorization") or "")
        if not auth_hdr.startswith("Bearer "):
            return False
        provided = auth_hdr[7:].strip()
        return bool(provided) and hmac.compare_digest(provided, expected)

    def _json(self, status: int, obj: dict):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path.startswith("/user/"):
            self._handle_wake_proxy()
            return
        if not self._auth():
            self.send_response(403); self.end_headers(); return
        if parsed.path == "/stats":
            self._json(200, self._stats())
            return
        if parsed.path == "/instances/paused":
            self._json(200, {"ok": True, "paused": _load_paused_map()})
            return
        if parsed.path == "/apps/status":
            self._json(200, self._apps_status())
            return
        if parsed.path == "/apps/logs":
            qs = urllib.parse.parse_qs(parsed.query)
            svc = (qs.get("service_name") or [""])[0].strip().lower()
            if not _APP_NAME_RE.match(svc) or svc in _RESERVED_APPS:
                self._json(400, {"error": "invalid service_name"})
                return
            try:
                tail = max(10, min(int((qs.get("tail") or ["120"])[0]), 500))
            except ValueError:
                tail = 120
            cli = _core_docker_client()
            try:
                c = cli.containers.get(f"dsh-app-{svc}")
                attrs = c.attrs or {}
                st = attrs.get("State") or {}
                hc = attrs.get("HostConfig") or {}
                cfg = attrs.get("Config") or {}
                logs = c.logs(tail=tail).decode("utf-8", errors="replace")
                mem_lim = int(hc.get("Memory") or 0)
                self._json(
                    200,
                    {
                        "ok": True,
                        "service_name": svc,
                        "container": c.name,
                        "status": str(st.get("Status") or "unknown"),
                        "running": bool(st.get("Running")),
                        "started_at": _fmt_started_at(st.get("StartedAt")),
                        "restart_count": int(attrs.get("RestartCount") or 0),
                        "image": str(cfg.get("Image") or ""),
                        "mem_limit_mb": round(mem_lim / (1024 * 1024), 1) if mem_lim > 0 else 1536.0,
                        "logs": logs,
                    },
                )
            except Exception as exc:
                self._json(404, {"error": str(exc)})
            finally:
                _close_docker_client(cli)
            return
        if parsed.path == "/logs/core":
            qs = urllib.parse.parse_qs(parsed.query)
            svc = (qs.get("service") or [""])[0].strip().lower()
            try:
                tail = max(20, min(int((qs.get("tail") or ["200"])[0]), 800))
            except ValueError:
                tail = 200
            if svc in _CORE_LOG_SERVICES:
                self._json(*self._core_service_logs(svc, tail))
                return
            if _SCENARIO_SVC_RE.fullmatch(svc) and svc not in _RESERVED_APPS:
                hint = (qs.get("container_hint") or [""])[0].strip().lower()
                self._json(*self._external_service_logs(svc, tail, container_hint=hint))
                return
            self._json(400, {"error": f"不支持的核心服务标识: {svc}"})
            return
        if parsed.path == "/logs/service":
            qs = urllib.parse.parse_qs(parsed.query)
            svc = (qs.get("service") or [""])[0].strip().lower()
            hint = (qs.get("container_hint") or [""])[0].strip().lower()
            if not _SCENARIO_SVC_RE.fullmatch(svc) or svc in _RESERVED_APPS:
                self._json(400, {"error": f"非法或受保留的外部服务标识: {svc}"})
                return
            if hint and not _SCENARIO_SVC_RE.fullmatch(hint):
                self._json(400, {"error": "非法 container_hint 格式"})
                return
            try:
                tail = max(20, min(int((qs.get("tail") or ["200"])[0]), 800))
            except ValueError:
                tail = 200
            self._json(*self._external_service_logs(svc, tail, container_hint=hint))
            return
        if parsed.path == "/logs/instance":
            qs = urllib.parse.parse_qs(parsed.query)
            username = (qs.get("username") or [""])[0].strip()
            if not _USERNAME_RE.fullmatch(username):
                self._json(400, {"error": "非法用户名格式"})
                return
            try:
                tail = max(20, min(int((qs.get("tail") or ["200"])[0]), 800))
            except ValueError:
                tail = 200
            self._json(*self._instance_logs(username, tail))
            return
        self.send_response(404); self.end_headers()

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path.startswith("/user/"):
            self._handle_wake_proxy()
            return
        if not self._auth():
            self.send_response(403); self.end_headers(); return
        length = int(self.headers.get("Content-Length") or "0")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            self._json(400, {"error": "bad json"})
            return
        if not isinstance(body, dict):
            self._json(400, {"error": "bad json"})
            return

        if parsed.path == "/apps/deploy":
            res_code, res_obj = self._deploy_app(body)
            self._json(res_code, res_obj)
            return
        if parsed.path == "/apps/reconfigure":
            res_code, res_obj = self._reconfigure_app(body)
            self._json(res_code, res_obj)
            return
        if parsed.path == "/apps/remove":
            res_code, res_obj = self._remove_app(body)
            self._json(res_code, res_obj)
            return
        if parsed.path == "/instances/run-task":
            res_code, res_obj = self._run_instance_task(body)
            self._json(res_code, res_obj)
            return
        if parsed.path == "/instances/reset-plugins":
            res_code, res_obj = self._reset_instance_plugins(body)
            self._json(res_code, res_obj)
            return
        if parsed.path == "/instances/prewarm":
            res_code, res_obj = self._prewarm_instances(body)
            self._json(res_code, res_obj)
            return
        if parsed.path == "/instances/pause":
            uname = str(body.get("username") or "").strip()
            reason = str(body.get("reason") or "manual").strip() or "manual"
            res_code, res_obj = _pause_user_instance(uname, reason=reason)
            self._json(res_code, res_obj)
            return
        if parsed.path == "/instances/unpause":
            uname = str(body.get("username") or "").strip()
            reason = str(body.get("reason") or "manual").strip() or "manual"
            res_code, res_obj = _unpause_user_instance(uname, reason=reason)
            self._json(res_code, res_obj)
            return
        if parsed.path == "/instances/evict-lru":
            try:
                cnt = max(1, min(20, int(body.get("count") or 1)))
            except (TypeError, ValueError):
                cnt = 1
            worker_f = str(body.get("worker") or "").strip()
            only_low = bool(body.get("only_if_low_memory", False))
            reason = str(body.get("reason") or "memory_pressure").strip() or "memory_pressure"
            res_code, res_obj = _evict_lru_paused(
                count=cnt,
                worker_filter=worker_f,
                only_if_low_memory=only_low,
                reason=reason,
            )
            self._json(res_code, res_obj)
            return
        if parsed.path == "/quotas/refresh":
            _invalidate_runtime_quotas_cache()
            # 平台在 /ops 变更冻结/预热配额后立即失效缓存；若已关闭冻结池，立刻在后台触发解冻消除 504 窗口
            reconcile_triggered = False
            if bool(body.get("unpause_if_disabled", True)) and _load_paused_map():
                reconcile_triggered = True
                threading.Thread(
                    target=_pause_and_lru_once,
                    name="dsh-quotas-refresh-pause",
                    daemon=True,
                ).start()
            self._json(200, {"ok": True, "cache_cleared": True, "reconcile_triggered": reconcile_triggered})
            return
        self.send_response(404); self.end_headers()

    def do_PUT(self):
        if urllib.parse.urlparse(self.path).path.startswith("/user/"):
            self._handle_wake_proxy()
            return
        self.send_response(405); self.end_headers()

    def do_PATCH(self):
        if urllib.parse.urlparse(self.path).path.startswith("/user/"):
            self._handle_wake_proxy()
            return
        self.send_response(405); self.end_headers()

    def do_DELETE(self):
        if urllib.parse.urlparse(self.path).path.startswith("/user/"):
            self._handle_wake_proxy()
            return
        self.send_response(405); self.end_headers()

    def do_HEAD(self):
        if urllib.parse.urlparse(self.path).path.startswith("/user/"):
            self._handle_wake_proxy()
            return
        self.send_response(405); self.end_headers()

    def do_OPTIONS(self):
        if urllib.parse.urlparse(self.path).path.startswith("/user/"):
            self._handle_wake_proxy()
            return
        self.send_response(405); self.end_headers()

    def _read_request_body_for_proxy(self) -> tuple[bytes | None, bool]:
        """读取请求体并强制执行 DSH_WAKE_PROXY_MAX_BODY_MB 上限，防止超大请求 OOM 击穿 hub 容器。"""
        max_bytes = _pause_state.wake_proxy_max_body_bytes()
        if str(self.headers.get("Expect") or "").strip().lower() == "100-continue":
            try:
                self.send_response_only(100, "Continue")
                self.end_headers()
            except Exception:
                pass
        te = str(self.headers.get("Transfer-Encoding") or "").lower()
        if "chunked" in te:
            chunks: list[bytes] = []
            total = 0
            while True:
                size_line = self.rfile.readline()
                if not size_line:
                    break
                size_token = size_line.split(b";", 1)[0].strip()
                try:
                    chunk_size = int(size_token, 16)
                except ValueError:
                    break
                if chunk_size <= 0:
                    while True:
                        trailer = self.rfile.readline()
                        if not trailer or trailer in (b"\r\n", b"\n"):
                            break
                    break
                total += chunk_size
                if total > max_bytes:
                    return None, True
                chunks.append(self.rfile.read(chunk_size))
                self.rfile.read(2)  # trailing CRLF
            return b"".join(chunks), False
        raw_len = self.headers.get("Content-Length")
        if raw_len and raw_len.isdigit():
            length = int(raw_len)
            if length > max_bytes:
                return None, True
            if length > 0:
                return self.rfile.read(length), False
        return b"", False

    def _has_user_session_credentials(self) -> bool:
        """校验唤醒请求携带会话 Cookie 或 Authorization 头，阻止匿名请求随意解冻他人实例并污染审计日志。"""
        if str(self.headers.get("Authorization") or "").strip():
            return True
        cookies = "; ".join(self.headers.get_all("Cookie") or [])
        if not cookies:
            return False
        low = cookies.lower()
        return any(tok in low for tok in ("jupyterhub-", "dsh-platform-session", "dsh-"))

    def _is_loopback_client(self) -> bool:
        ip = str((getattr(self, "client_address", None) or ("",))[0] or "").strip()
        return ip in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

    def _normalized_proxy_path(self) -> str:
        parsed = urllib.parse.urlsplit(self.path)
        norm_p = parsed.path if parsed.path.startswith("/") else "/" + parsed.path.lstrip("/")
        return f"{norm_p}?{parsed.query}" if parsed.query else norm_p

    def _handle_wake_proxy(self) -> None:
        """透明唤醒代理：仅接受本机 CHP 回环路由的 /user/<u >/* 请求，<1s 解冻、恢复 CHP 路由并直通转发。"""
        if not self._is_loopback_client():
            self._json(403, {"error": "wake proxy only accepts loopback CHP traffic"})
            return
        username = _extract_proxy_username(self.path)
        if not username:
            self._json(404, {"error": "invalid user path"})
            return
        safe_req_path = self._normalized_proxy_path()
        if not self._has_user_session_credentials():
            # 匿名请求直接引导至统一登录页，不解冻目标容器、不记解冻审计
            self.close_connection = True
            if self.command in ("GET", "HEAD"):
                loc = f"/hub/login?next={urllib.parse.quote(safe_req_path, safe='/?=&%')}"
                self.send_response(302)
                self.send_header("Location", loc)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", "0")
                self.send_header("Connection", "close")
                self.end_headers()
            else:
                self._json(401, {"error": "authentication required"})
            return
        target_url, err_msg = _ensure_user_unpaused_for_proxy(username)
        if not target_url:
            self._json(503, {"error": err_msg or "实例唤醒失败，请刷新页面重试"})
            return
        if _is_self_proxy_target(target_url):
            self._json(502, {"error": "invalid wake proxy target"})
            return
        parsed_target = urllib.parse.urlparse(target_url)
        host = parsed_target.hostname or ""
        port = parsed_target.port or (443 if parsed_target.scheme == "https" else 80)
        if not host:
            self._json(502, {"error": "invalid wake proxy target"})
            return

        upgrade_hdr = str(self.headers.get("Upgrade") or "").strip().lower()
        conn_hdr = str(self.headers.get("Connection") or "").strip().lower()
        if upgrade_hdr == "websocket" or ("upgrade" in conn_hdr and upgrade_hdr):
            self._proxy_websocket_raw(host, port, safe_req_path)
            return
        self._proxy_http_forward(host, port, safe_req_path)

    def _proxy_websocket_raw(self, host: str, port: int, req_path: str) -> None:
        """WebSocket 升级透传：先排空 rfile 预读缓冲，再经 selectors.DefaultSelector 在客户端与实例间双向中继。"""
        self.close_connection = True
        upstream = None
        tunnel_started = False
        sel = None
        ws_idle_sec = _pause_state.wake_proxy_ws_idle_sec()
        ws_connect_sec = min(15.0, max(2.0, _pause_state.wake_proxy_tcp_ready_sec() * 5.0))
        try:
            upstream = socket.create_connection((host, port), timeout=ws_connect_sec)
            upstream.settimeout(None)
            req_lines = [f"{self.command} {req_path} HTTP/1.1"]
            for k, v in self.headers.items():
                if k.lower() in ("proxy-connection",):
                    continue
                req_lines.append(f"{k}: {v}")
            raw_head = ("\r\n".join(req_lines) + "\r\n\r\n").encode("latin-1", errors="replace")
            upstream.sendall(raw_head)

            client_sock = self.connection
            # 非阻塞排空 BaseHTTPRequestHandler.rfile 中可能紧随握手包预读到的首帧字节（严禁阻塞等客户端先发帧）
            if hasattr(self.rfile, "read1"):
                try:
                    client_sock.setblocking(False)
                    while True:
                        drained = self.rfile.read1(65536)
                        if not drained:
                            break
                        upstream.sendall(drained)
                except (BlockingIOError, InterruptedError, OSError):
                    pass
                finally:
                    try:
                        client_sock.setblocking(True)
                        client_sock.settimeout(None)
                    except OSError:
                        pass

            tunnel_started = True
            sel = selectors.DefaultSelector()
            sel.register(client_sock, selectors.EVENT_READ, data=upstream)
            sel.register(upstream, selectors.EVENT_READ, data=client_sock)
            while True:
                events = sel.select(timeout=ws_idle_sec)
                if not events:
                    break
                for key, _ in events:
                    src = key.fileobj
                    dst = key.data
                    try:
                        data = src.recv(65536)
                    except OSError:
                        return
                    if not data:
                        return
                    try:
                        dst.sendall(data)
                    except OSError:
                        return
        except Exception as exc:
            if not tunnel_started:
                try:
                    self._json(502, {"error": f"wake websocket proxy error: {exc}"})
                except Exception:
                    pass
        finally:
            if sel is not None:
                try:
                    sel.close()
                except Exception:
                    pass
            if upstream is not None:
                try:
                    upstream.close()
                except Exception:
                    pass

    def _proxy_http_forward(self, host: str, port: int, req_path: str) -> None:
        """标准 HTTP/SSE 请求转发：保留多值头、防响应头后注错，返回 Connection: close 使后续流量直落 CHP 直连路由。"""
        self.close_connection = True
        body, too_large = self._read_request_body_for_proxy()
        if too_large or body is None:
            self._json(413, {"error": "唤醒请求体超过安全上限，请稍后重试上传"})
            return
        hop_by_hop = {
            "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
            "te", "trailers", "transfer-encoding", "upgrade", "proxy-connection",
            "content-length", "expect",
        }
        # 聚合多值头（如多枚 Cookie 或 X-Forwarded-For），不丢弃重复头
        header_buckets: dict[str, tuple[str, list[str]]] = {}
        for k, v in self.headers.items():
            kl = k.lower()
            if kl in hop_by_hop:
                continue
            if kl not in header_buckets:
                header_buckets[kl] = (k, [v])
            else:
                header_buckets[kl][1].append(v)
        fwd_headers: dict[str, str] = {}
        for kl, (orig_k, vals) in header_buckets.items():
            sep = "; " if kl == "cookie" else ", "
            fwd_headers[orig_k] = sep.join(vals)
        if body or self.command in ("POST", "PUT", "PATCH"):
            fwd_headers["Content-Length"] = str(len(body))
        fwd_headers["Connection"] = "close"

        conn = None
        headers_sent = False
        http_timeout = _pause_state.wake_proxy_http_timeout_sec()
        try:
            conn = http.client.HTTPConnection(host, port, timeout=http_timeout)
            conn.request(self.command, req_path, body=body if body else None, headers=fwd_headers)
            resp = conn.getresponse()
            self.send_response(resp.status, resp.reason)
            resp_hop = {
                "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
                "te", "trailers", "transfer-encoding", "upgrade", "proxy-connection",
            }
            for hk, hv in resp.getheaders():
                if hk.lower() in resp_hop:
                    continue
                self.send_header(hk, hv)
            self.send_header("Connection", "close")
            self.end_headers()
            headers_sent = True
            if self.command != "HEAD":
                while True:
                    chunk = resp.read1(16384) if hasattr(resp, "read1") else resp.read(16384)
                    if not chunk:
                        break
                    try:
                        self.wfile.write(chunk)
                        self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        break
        except Exception as exc:
            if not headers_sent:
                try:
                    self._json(502, {"error": f"wake http proxy error: {exc}"})
                except Exception:
                    pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def _core_service_logs(self, svc: str, tail: int) -> tuple[int, dict]:
        doc_host = os.environ.get("DSH_DOC_DOCKER_HOST", "").strip() if svc == "doc-service" else ""
        cli = _docker_client(doc_host) if doc_host else _core_docker_client()
        matched = None
        try:
            try:
                ctrs = cli.containers.list(all=True, filters={"label": f"com.docker.compose.service={svc}"})
                if ctrs:
                    matched = ctrs[0]
                else:
                    cands = (
                        (f"dsh-{svc}-1", f"dsh-{svc}-2", f"dsh-web-{svc}-1", svc)
                        if svc == "doc-service"
                        else (f"dsh-web-{svc}-1", svc)
                    )
                    for cand in cands:
                        try:
                            matched = cli.containers.get(cand)
                            break
                        except Exception:
                            continue
            except Exception as exc:
                return 502, {"error": f"读取核心 Docker 守护进程失败: {exc}"}
            if matched is None:
                return 404, {"error": f"未在当前主控节点找到核心服务容器: {svc}"}
            attrs = matched.attrs or {}
            st = attrs.get("State") or {}
            cfg = attrs.get("Config") or {}
            logs = matched.logs(tail=tail).decode("utf-8", errors="replace")
            return 200, {
                "ok": True,
                "service": svc,
                "container": matched.name,
                "status": str(st.get("Status") or "unknown"),
                "running": bool(st.get("Running")),
                "started_at": _fmt_started_at(st.get("StartedAt")),
                "restart_count": int(attrs.get("RestartCount") or 0),
                "image": str(cfg.get("Image") or ""),
                "logs": logs,
            }
        finally:
            _close_docker_client(cli)

    def _external_service_logs(
        self, svc: str, tail: int, *, container_hint: str = ""
    ) -> tuple[int, dict]:
        """读取已接入外部场景后端容器（如 supervision / dsh-supervision*）日志，严格阻断无关宿主机容器。"""
        if not _SCENARIO_SVC_RE.fullmatch(svc) or svc in _RESERVED_APPS:
            return 400, {"error": f"非法或受保护的外部场景服务标识: {svc}"}
        clean_hint = (container_hint or "").strip().lower()
        if clean_hint and not _SCENARIO_SVC_RE.fullmatch(clean_hint):
            return 400, {"error": "非法 container_hint 格式"}

        cli = _core_docker_client()
        try:
            try:
                all_ctrs = cli.containers.list(all=True)
            except Exception as exc:
                return 502, {"error": f"读取核心 Docker 守护进程失败: {exc}"}

            slug_variants = {svc}
            if svc.startswith("dsh-"):
                slug_variants.add(svc.removeprefix("dsh-"))
            else:
                slug_variants.add(f"dsh-{svc}")
            if clean_hint:
                slug_variants.add(clean_hint)

            exact_names: set[str] = set()
            dsh_prefixes: tuple[str, ...] = tuple(
                sorted({f"dsh-{s}" for s in slug_variants} | {f"dsh-web-{s}" for s in slug_variants})
            )
            for s in slug_variants:
                exact_names.update(
                    {
                        s,
                        f"{s}-1",
                        f"{s}-backend",
                        f"{s}-backend-1",
                        f"dsh-{s}",
                        f"dsh-{s}-1",
                        f"dsh-{s}-backend-1",
                        f"dsh-web-{s}",
                        f"dsh-web-{s}-1",
                        f"dsh-app-{s}",
                    }
                )

            matched = None
            for c in all_ctrs:
                cname = str(getattr(c, "name", "") or "").lstrip("/").lower()
                if not cname:
                    continue
                # 严禁通过外部服务日志入口越界读取员工个人工作台容器或底座核心容器
                labels = getattr(c, "labels", None) or {}
                compose_svc = str(labels.get("com.docker.compose.service") or "").strip().lower()
                if compose_svc in _CORE_LOG_SERVICES or cname in _CORE_LOG_SERVICES:
                    continue
                if cname.startswith("dsh-web-") and not labels.get("com.docker.compose.container-number") and cname not in exact_names:
                    continue

                attrs = getattr(c, "attrs", None) or {}
                networks = ((attrs.get("NetworkSettings") or {}).get("Networks")) or {}
                on_internal_net = INTERNAL_NET in networks or any(
                    "dsh" in str(net_k).lower() for net_k in networks.keys()
                )
                net_aliases: set[str] = set()
                for net_cfg in networks.values():
                    if isinstance(net_cfg, dict):
                        for al in net_cfg.get("Aliases") or []:
                            if al:
                                net_aliases.add(str(al).strip().lower())

                name_matched = (
                    cname in exact_names
                    or cname.startswith(tuple(f"{p}-" for p in dsh_prefixes))
                    or compose_svc in slug_variants
                    or bool(net_aliases & slug_variants)
                )
                if not name_matched:
                    continue

                # 安全硬门禁：仅允许 `dsh-` 命名前缀容器或挂载在平台内部隔离网络上的已登记场景容器
                if not (cname.startswith("dsh-") or on_internal_net):
                    continue

                matched = c
                st = attrs.get("State") or {}
                if st.get("Running"):
                    break

            if matched is None:
                return 404, {"error": f"未找到已接入场景服务容器: {svc}（请确认场景容器已启动并接入内部网络）"}

            attrs = getattr(matched, "attrs", None) or {}
            st = attrs.get("State") or {}
            cfg = attrs.get("Config") or {}
            logs = matched.logs(tail=tail).decode("utf-8", errors="replace")
            return 200, {
                "ok": True,
                "service": svc,
                "container": matched.name,
                "status": str(st.get("Status") or "unknown"),
                "running": bool(st.get("Running")),
                "started_at": _fmt_started_at(st.get("StartedAt")),
                "restart_count": int(attrs.get("RestartCount") or 0),
                "image": str(cfg.get("Image") or ""),
                "logs": logs,
            }
        finally:
            _close_docker_client(cli)

    def _instance_logs(self, username: str, tail: int) -> tuple[int, dict]:
        cname = f"dsh-web-{username}"
        node_label, container = _find_instance_container(cname)
        if container is None:
            return 404, {"error": f"用户 {username} 当前无运行或残留实例容器", "status": "no_instance"}
        try:
            attrs = getattr(container, "attrs", None) or {}
            st = attrs.get("State") or {}
            running = (
                (bool(st.get("Running")) or getattr(container, "status", "") == "running")
                and not bool(st.get("Paused"))
                and getattr(container, "status", "") != "paused"
            )
            try:
                ctr_logs = container.logs(tail=tail).decode("utf-8", errors="replace")
            except Exception as exc:
                ctr_logs = f"[读取容器日志失败: {exc}]"
            boot_logs: dict[str, str] = {}
            if running:
                read_py = (
                    "import json, pathlib, sys; n = int(sys.argv[1]); out = {}; "
                    "paths = ['/tmp/dsh-preinstall.log', '/tmp/dsh-fulfill.log', '/tmp/dsh-web.log', '/tmp/dsh-boot-timing.log']; "
                    "[out.__setitem__(pathlib.Path(p).name, '\\n'.join(pathlib.Path(p).read_text('utf-8','replace').splitlines()[-n:])) "
                    " for p in paths if pathlib.Path(p).is_file()]; "
                    "print(json.dumps(out, ensure_ascii=False))"
                )
                try:
                    res = container.exec_run(["python3", "-c", read_py, str(min(tail, 300))], user="dsh", detach=False)
                    out = res.output if hasattr(res, "output") else res[1]
                    raw_txt = out.decode("utf-8", errors="replace").strip() if isinstance(out, (bytes, bytearray)) else str(out or "").strip()
                    if raw_txt.startswith("{"):
                        boot_logs = json.loads(raw_txt)
                except Exception:
                    pass
            return 200, {
                "ok": True,
                "username": username,
                "node": node_label or "local",
                "container": cname,
                "status": str(st.get("Status") or ("running" if running else "stopped")),
                "running": running,
                "started_at": _fmt_started_at(st.get("StartedAt")),
                "logs": ctr_logs,
                "boot_logs": boot_logs,
            }
        finally:
            _close_docker_client(getattr(container, "client", None))

    def _reset_instance_plugins(self, body: dict) -> tuple[int, dict]:
        username = str(body.get("username") or "").strip()
        if not _USERNAME_RE.fullmatch(username):
            return 400, {"error": "非法用户名格式"}
        cname = f"dsh-web-{username}"
        node_label, container = _find_instance_container(cname)
        cleaned_live = False
        try:
            if container is not None:
                st = ((getattr(container, "attrs", None) or {}).get("State") or {})
                is_paused_ctr = bool(st.get("Paused")) or getattr(container, "status", "") == "paused"
                if (bool(st.get("Running")) or getattr(container, "status", "") == "running") and not is_paused_ctr:
                    try:
                        container.exec_run(
                            [
                                "python3",
                                "-c",
                                "import pathlib, shutil; p = pathlib.Path('/home/dsh/.dsh/profiles/web'); "
                                "shutil.rmtree(p, ignore_errors=True); "
                                "f = pathlib.Path('/home/dsh/.dsh/.reset-golden-profile'); "
                                "f.parent.mkdir(parents=True, exist_ok=True); f.write_text('1', 'utf-8')",
                            ],
                            user="dsh",
                            detach=False,
                        )
                        cleaned_live = True
                    except Exception:
                        pass
            return 200, {
                "ok": True,
                "username": username,
                "node": node_label or "",
                "cleaned_live": cleaned_live,
            }
        finally:
            _close_docker_client(getattr(container, "client", None))

    def _run_instance_task(self, body: dict) -> tuple[int, dict]:
        """在指定用户的运行中实例容器内以 user="dsh"、参数列表 cmd=[...] 安全执行 dsh headless --json 任务。"""
        username = str(body.get("username") or "").strip()
        if not _USERNAME_RE.fullmatch(username):
            return 400, {"error": "非法用户名格式"}
        prompt = str(body.get("prompt") or "").strip()
        if not prompt:
            return 400, {"error": "prompt 不能为空"}
        if len(prompt) > 32000:
            return 400, {"error": "prompt 长度超出上限"}

        raw_preset = body.get("preset_id")
        preset_id: str | None = None
        if raw_preset is not None and str(raw_preset).strip():
            preset_id = str(raw_preset).strip()
            if not _USERNAME_RE.fullmatch(preset_id):
                return 400, {"error": "非法 preset_id 格式"}

        raw_sid = body.get("session_id")
        session_id: str | None = None
        if raw_sid is not None and str(raw_sid).strip():
            session_id = str(raw_sid).strip()
            if not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", session_id):
                return 400, {"error": "非法 session_id 格式"}

        wait = bool(body.get("wait", False))
        try:
            timeout_sec = max(5, min(int(body.get("timeout_sec") or 120), 3600))
        except (TypeError, ValueError):
            return 400, {"error": "invalid timeout_sec"}

        cname = f"dsh-web-{username}"
        _, container = _find_instance_container(cname)
        if container is None:
            return 404, {"error": f"实例容器不存在: {cname}", "status": "no_instance"}

        st = ((getattr(container, "attrs", None) or {}).get("State") or {})
        is_paused = bool(st.get("Paused")) or getattr(container, "status", "") == "paused"
        if is_paused or username in _load_paused_map():
            _close_docker_client(getattr(container, "client", None))
            unp_code, unp_obj = _unpause_user_instance(username, reason="run_task")
            if unp_code != 200:
                return 503, {"error": f"唤醒已冻结实例失败: {unp_obj.get('error', '')}", "status": "unpause_failed"}
            _, container = _find_instance_container(cname)
            if container is None:
                return 404, {"error": f"实例容器不存在: {cname}", "status": "no_instance"}
            st = ((getattr(container, "attrs", None) or {}).get("State") or {})
        is_running = bool(st.get("Running")) or getattr(container, "status", "") == "running"
        if not is_running:
            _close_docker_client(getattr(container, "client", None))
            return 409, {"error": f"实例容器未处于运行态: {cname}", "status": "not_running"}

        safe_prompt = (" " + prompt) if prompt.startswith("-") else prompt
        cmd = ["dsh", "headless", "--json", "--patch", "/tmp/dsh-headless.patch.yml"]
        if session_id:
            cmd.extend(["--session-id", session_id])
        cmd.append(safe_prompt)

        ctr_env: dict[str, str] = {}
        ctr_cfg = (getattr(container, "attrs", None) or {}).get("Config") or {}
        for env_item in ctr_cfg.get("Env") or []:
            if isinstance(env_item, str) and "=" in env_item:
                ek, ev = env_item.split("=", 1)
                if ek:
                    ctr_env[ek] = ev

        egress_proxy = (
            ctr_env.get("DSH_EGRESS_PROXY_URL", "").strip()
            or os.environ.get("DSH_INSTANCE_EGRESS_PROXY_URL", "").strip()
            or os.environ.get("DSH_EGRESS_PROXY_URL", "http://egress-proxy:3128").strip()
        )
        inst_platform_url = (
            ctr_env.get("DSH_PLATFORM_URL", "").strip()
            or os.environ.get("DSH_INSTANCE_PLATFORM_URL", "").strip()
            or PLATFORM_URL
        )
        no_proxy_hosts: list[str] = [
            "127.0.0.1", "localhost", "platform", "hub", "verdaccio",
            "pypi", "model-gateway", "mock-isc", "egress-proxy",
        ]

        def _append_no_proxy_host(raw_val: str) -> None:
            v = str(raw_val or "").strip()
            if not v:
                return
            if "://" in v:
                h = (urllib.parse.urlparse(v).hostname or "").strip()
                if h and h not in no_proxy_hosts:
                    no_proxy_hosts.append(h)
                return
            for part in v.split(","):
                p = part.strip()
                if p and p not in no_proxy_hosts:
                    no_proxy_hosts.append(p)

        _append_no_proxy_host(ctr_env.get("NO_PROXY") or ctr_env.get("no_proxy") or "")
        for _url_cand in (
            inst_platform_url,
            egress_proxy,
            ctr_env.get("JUPYTERHUB_API_URL", ""),
            ctr_env.get("DSH_MODEL_BASE_URL", ""),
            ctr_env.get("DSH_NPM_REGISTRY", ""),
            ctr_env.get("DSH_PYPI_INTERNAL_URL", ""),
            os.environ.get("DSH_INSTANCE_PLATFORM_URL", ""),
            os.environ.get("DSH_INSTANCE_HUB_API_URL", ""),
            os.environ.get("DSH_INSTANCE_EGRESS_PROXY_URL", ""),
        ):
            _append_no_proxy_host(_url_cand)
        no_proxy = ",".join(no_proxy_hosts)

        exec_env = {
            "HOME": "/home/dsh",
            "DSH_HOME": "/home/dsh/.dsh",
            "DSH_DOC_RUNTIME_DIR": "/opt/dsh-runtime",
            "DSH_OPEN_API_URL": "http://127.0.0.1:18935/api/open/v1",
            "DSH_PLATFORM_URL": inst_platform_url,
            "DSH_EGRESS_PROXY_URL": egress_proxy,
            "DSH_TELEMETRY_DISABLED": "1",
            "PATH": "/home/dsh/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
            "HTTP_PROXY": egress_proxy,
            "HTTPS_PROXY": egress_proxy,
            "http_proxy": egress_proxy,
            "https_proxy": egress_proxy,
            "NO_PROXY": no_proxy,
            "no_proxy": no_proxy,
        }
        if preset_id:
            exec_env["DSH_PRESET_ID"] = preset_id

        if not wait:
            try:
                container.exec_run(
                    cmd,
                    user="dsh",
                    workdir="/home/dsh/工作空间",
                    environment=exec_env,
                    detach=True,
                )
            except Exception as exc:
                return 500, {"error": f"投递后台任务失败: {exc}", "status": "exec_error"}
            finally:
                _close_docker_client(getattr(container, "client", None))
            return 200, {
                "ok": True,
                "username": username,
                "preset_id": preset_id,
                "session_id": session_id,
                "wait": False,
                "status": "dispatched",
            }

        box: dict = {}
        started_ts = time.time()
        probe_py = (
            "import json, os, pathlib, sys; "
            "root = pathlib.Path('/home/dsh/.dsh/sessions'); "
            "ws = pathlib.Path('/home/dsh/工作空间'); "
            "mode = sys.argv[1]; "
            "dirs = ([p for p in root.glob('*/session-*') if p.is_dir()] + [p for p in root.glob('session-*') if p.is_dir()]) if root.is_dir() else []; "
            "if mode == 'list': "
            "  print(json.dumps([p.name for p in dirs])); "
            "else: "
            "  before = set(json.loads(sys.argv[2])); t0 = float(sys.argv[3]); "
            "  cands = [(1 if p.name not in before else 0, max([p.stat().st_mtime] + [c.stat().st_mtime for c in p.iterdir()]), p.name) "
            "    for p in dirs if p.name not in before or max([p.stat().st_mtime] + [c.stat().st_mtime for c in p.iterdir()]) >= t0]; "
            "  cands.sort(reverse=True); sid = cands[0][2] if cands else ''; "
            "  files = []; "
            "  if ws.is_dir(): "
            "    for r, dnames, fnames in os.walk(ws): "
            "      dnames[:] = [d for d in dnames if not d.startswith('.') and d not in ('node_modules', '__pycache__')]; "
            "      for fn in fnames: "
            "        if fn.startswith('.'): continue; "
            "        fp = pathlib.Path(r) / fn; "
            "        try: "
            "          if fp.stat().st_mtime >= t0: files.append(fp.relative_to(ws).as_posix()); "
            "        except Exception: pass; "
            "  print(json.dumps({'session_id': sid, 'files': sorted(files)[:40]}, ensure_ascii=False))"
        )

        def _exec_sync():
            try:
                before_json = "[]"
                if not session_id:
                    try:
                        pre = container.exec_run(
                            ["python3", "-c", probe_py, "list"],
                            user="dsh",
                            detach=False,
                            demux=False,
                        )
                        pre_out = pre.output if hasattr(pre, "output") else pre[1]
                        raw_pre = pre_out.decode("utf-8", errors="replace").strip() if isinstance(pre_out, (bytes, bytearray)) else str(pre_out or "").strip()
                        if raw_pre.startswith("["):
                            before_json = raw_pre
                    except Exception:
                        pass

                res = container.exec_run(
                    cmd,
                    user="dsh",
                    workdir="/home/dsh/工作空间",
                    environment=exec_env,
                    detach=False,
                    demux=False,
                )
                rc = res.exit_code if hasattr(res, "exit_code") else res[0]
                out = res.output if hasattr(res, "output") else res[1]
                raw_txt = out.decode("utf-8", errors="replace") if isinstance(out, (bytes, bytearray)) else str(out or "")
                # 兼容旧版未支持 --json 的测试桩二进制平滑回退
                if int(rc if rc is not None else 0) != 0 and "--json" in raw_txt and any(
                    tok in raw_txt.lower() for tok in ("unknown option", "unrecognized", "unknown argument")
                ):
                    fallback_cmd = [arg for arg in cmd if arg != "--json"]
                    res = container.exec_run(
                        fallback_cmd,
                        user="dsh",
                        workdir="/home/dsh/工作空间",
                        environment=exec_env,
                        detach=False,
                        demux=False,
                    )
                    rc = res.exit_code if hasattr(res, "exit_code") else res[0]
                    out = res.output if hasattr(res, "output") else res[1]
                    raw_txt = out.decode("utf-8", errors="replace") if isinstance(out, (bytes, bytearray)) else str(out or "")

                box["rc"] = int(rc if rc is not None else 0)
                box["text"] = raw_txt
                parsed_stream = parse_headless_json_stream(raw_txt)
                box["reply"] = parsed_stream["reply"]
                box["deliverables"] = list(parsed_stream["deliverables"])
                if parsed_stream["session_id"] and re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", parsed_stream["session_id"]):
                    box["session_id"] = parsed_stream["session_id"]

                try:
                    post_probe = container.exec_run(
                        [
                            "python3",
                            "-c",
                            probe_py,
                            "pick",
                            before_json,
                            str(started_ts - 1.0),
                        ],
                        user="dsh",
                        detach=False,
                        demux=False,
                    )
                    post_out = post_probe.output if hasattr(post_probe, "output") else post_probe[1]
                    post_str = (
                        post_out.decode("utf-8", errors="replace").strip()
                        if isinstance(post_out, (bytes, bytearray))
                        else str(post_out or "").strip()
                    )
                    if post_str.startswith("{"):
                        post_obj = json.loads(post_str)
                        cand_sid = str(post_obj.get("session_id") or "").strip()
                        if not session_id and not box.get("session_id") and cand_sid and re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", cand_sid):
                            box["session_id"] = cand_sid
                        for wf in post_obj.get("files") or []:
                            norm_wf = _normalize_workspace_rel_path(str(wf))
                            if norm_wf and norm_wf not in box["deliverables"]:
                                box["deliverables"].append(norm_wf)
                    elif not session_id and not box.get("session_id") and post_str and re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", post_str):
                        box["session_id"] = post_str
                except Exception:
                    pass
            except Exception as exc:
                box["error"] = str(exc)
            finally:
                _close_docker_client(getattr(container, "client", None))

        worker = threading.Thread(target=_exec_sync, daemon=True)
        worker.start()
        worker.join(timeout_sec)
        resolved_sid = session_id or box.get("session_id")
        if worker.is_alive():
            return 200, {
                "ok": False,
                "username": username,
                "preset_id": preset_id,
                "session_id": resolved_sid,
                "wait": True,
                "status": "timeout",
                "exit_code": None,
                "reply": str(box.get("reply") or ""),
                "deliverables": list(box.get("deliverables") or []),
                "output": str(box.get("text") or "")[-8000:],
            }
        if "error" in box:
            return 500, {
                "ok": False,
                "error": box["error"],
                "status": "exec_error",
            }
        rc = box.get("rc", 1)
        return 200, {
            "ok": rc == 0,
            "username": username,
            "preset_id": preset_id,
            "session_id": resolved_sid,
            "wait": True,
            "status": "completed" if rc == 0 else "failed",
            "exit_code": rc,
            "reply": str(box.get("reply") or ""),
            "deliverables": list(box.get("deliverables") or []),
            "output": str(box.get("text") or "")[-8000:],
        }

    def _deploy_app(self, body: dict) -> tuple[int, dict]:
        svc = str(body.get("service_name") or "").strip().lower()
        if not _APP_NAME_RE.match(svc) or svc in _RESERVED_APPS:
            return 400, {"error": f"非法或受保护的服务标识: {svc}"}
        ver = re.sub(r"[^a-zA-Z0-9._-]+", "-", str(body.get("version") or "1.0.0"))[:32] or "1.0.0"
        try:
            port = int(body.get("port") or 8000)
        except (TypeError, ValueError):
            return 400, {"error": "invalid port"}
        if port < 1 or port > 65535:
            return 400, {"error": "invalid port"}
        tar_b64 = str(body.get("service_tar_b64") or "").strip()
        if not tar_b64:
            return 400, {"error": "missing service_tar_b64"}
        raw_env = body.get("env") if isinstance(body.get("env"), dict) else {}
        safe_env = {
            str(k): str(v)
            for k, v in raw_env.items()
            if re.match(r"^[A-Z_][A-Z0-9_]*$", str(k)) and str(k) not in _FORBIDDEN_ENV_KEYS
        }

        tmpdir = tempfile.mkdtemp(prefix=f"dsh-app-build-{svc}-")
        tmpdir_real = os.path.realpath(tmpdir)
        cli = None
        try:
            tar_bytes = base64.b64decode(tar_b64)
            total_extracted = 0
            with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:gz") as tf:
                for m in tf.getmembers():
                    rel = m.name.strip().replace("\\", "/").lstrip("/")
                    if (
                        not rel
                        or "\x00" in rel
                        or ":" in rel.split("/")[0]
                        or ".." in rel.split("/")
                        or m.issym()
                        or m.islnk()
                        or m.isdev()
                        or m.isfifo()
                    ):
                        return 400, {"error": f"后端目录存在非法路径或符号链接: {m.name}"}
                    dest = os.path.realpath(os.path.join(tmpdir_real, rel))
                    if dest != tmpdir_real and not dest.startswith(tmpdir_real + os.sep):
                        return 400, {"error": f"后端目录路径越界: {m.name}"}
                    if m.isdir():
                        os.makedirs(dest, exist_ok=True)
                    elif m.isfile():
                        if m.size > _MAX_SINGLE_FILE_BYTES:
                            return 400, {"error": f"单文件超出 20MB 限制: {rel}"}
                        fp = tf.extractfile(m)
                        chunk = fp.read(_MAX_SINGLE_FILE_BYTES + 1) if fp is not None else b""
                        if len(chunk) > _MAX_SINGLE_FILE_BYTES:
                            return 400, {"error": f"单文件解压体积超出 20MB 限制: {rel}"}
                        total_extracted += len(chunk)
                        if total_extracted > _MAX_TOTAL_TAR_BYTES:
                            return 400, {"error": "后端构建包解压总体积超出 64MB 安全上限"}
                        os.makedirs(os.path.dirname(dest), exist_ok=True)
                        with open(dest, "wb") as f_out:
                            f_out.write(chunk)
                        if m.mode & 0o111:
                            os.chmod(dest, 0o755)

            dockerfile_path = os.path.join(tmpdir_real, "Dockerfile")
            if not os.path.isfile(dockerfile_path):
                base_img = os.environ.get("DSH_APP_BASE_IMAGE", "dsh-web-platform:local").strip() or "dsh-web-platform:local"
                entry_mod = "app:app" if os.path.isfile(os.path.join(tmpdir_real, "app.py")) else "server:app"
                has_req = os.path.isfile(os.path.join(tmpdir_real, "requirements.txt"))
                pip_line = (
                    "RUN pip install --no-cache-dir -i http://pypi:8080/simple/ --trusted-host pypi -r requirements.txt\n"
                    if has_req
                    else ""
                )
                with open(dockerfile_path, "w", encoding="utf-8") as df:
                    df.write(
                        f"FROM {base_img}\n"
                        "WORKDIR /srv/app\n"
                        "COPY . /srv/app\n"
                        f"{pip_line}"
                        f"EXPOSE {port}\n"
                        "ENTRYPOINT []\n"
                        f'CMD ["uvicorn", "{entry_mod}", "--host", "0.0.0.0", "--port", "{port}"]\n'
                    )

            cli = _core_docker_client()
            app_port_range = parse_port_range(
                os.environ.get("DSH_APP_PORT_RANGE", "32200-32299"),
                default=(32200, 32299),
            )
            host_port = allocate_app_host_port(cli, svc, app_port_range)
            img_tag = f"dsh-app-{svc}:{ver}"
            cli.images.build(
                path=tmpdir_real,
                tag=img_tag,
                rm=True,
                network_mode=INTERNAL_NET,
                buildargs={
                    "PIP_INDEX_URL": "http://pypi:8080/simple/",
                    "PIP_TRUSTED_HOST": "pypi",
                },
            )

            cname = f"dsh-app-{svc}"
            try:
                old = cli.containers.get(cname)
                old.remove(force=True)
            except Exception:
                pass

            vol_name = f"dsh-app-data-{svc}"
            app_volumes = {vol_name: {"bind": "/data", "mode": "rw"}}
            extra_fonts = os.environ.get("DSH_EXTRA_FONTS_DIR", "").strip().rstrip("/")
            if extra_fonts:
                app_volumes[extra_fonts] = {"bind": "/opt/dsh-fonts", "mode": "ro"}
            app_bind_ip = os.environ.get("DSH_APP_PORT_BIND", "127.0.0.1").strip() or "127.0.0.1"
            default_open_api_url = (
                os.environ.get("DSH_APP_OPEN_API_URL", "http://platform:8000/api/open/v1").strip()
                or "http://platform:8000/api/open/v1"
            )
            mem_limit_val = str(body.get("mem_limit") or os.environ.get("DSH_APP_MEM_LIMIT") or "512m").strip() or "512m"
            raw_cpu_lim = body.get("cpu_limit") if body.get("cpu_limit") is not None else os.environ.get("DSH_APP_CPU_LIMIT", "2")
            try:
                cpu_float = max(0.25, min(float(raw_cpu_lim), 32.0))
            except (TypeError, ValueError):
                cpu_float = 2.0
            nano_cpus_val = int(cpu_float * 1_000_000_000)

            cli.containers.run(
                img_tag,
                name=cname,
                detach=True,
                network=INTERNAL_NET,
                ports={f"{port}/tcp": (app_bind_ip, host_port)},
                volumes=app_volumes,
                environment={
                    "TZ": "Asia/Shanghai",
                    "DSH_APP_NAME": svc,
                    "DSH_APP_DATA_DIR": "/data",
                    "DSH_APP_HOST_PORT": str(host_port),
                    "DSH_OPEN_API_URL": default_open_api_url,
                    **safe_env,
                },
                privileged=False,
                security_opt=["no-new-privileges:true"],
                cap_drop=[
                    "SYS_ADMIN", "SYS_MODULE", "SYS_RAWIO", "SYS_PTRACE",
                    "SYS_BOOT", "MAC_ADMIN", "MAC_OVERRIDE", "MKNOD",
                    "AUDIT_CONTROL", "NET_ADMIN",
                ],
                mem_limit=mem_limit_val,
                nano_cpus=nano_cpus_val,
                pids_limit=256,
                labels={
                    "dsh.managed_app": svc,
                    "dsh.version": ver,
                    "dsh.host_port": str(host_port),
                    "com.docker.compose.project": "",
                    "com.docker.compose.service": "",
                },
                restart_policy={"Name": "unless-stopped"},
                log_config={
                    "Type": "json-file",
                    "Config": {"max-size": "50m", "max-file": "3"},
                },
            )
            print(f"[guardian] 全栈应用后端已启动: {cname} ({img_tag}, host_port={host_port})", flush=True)
            return 200, {"ok": True, "container": cname, "url": f"http://{cname}:{port}", "host_port": host_port}
        except Exception as exc:
            return 500, {"error": f"构建或启动应用后端容器失败: {exc}"}
        finally:
            _close_docker_client(cli)
            shutil.rmtree(tmpdir, ignore_errors=True)

    def _reconfigure_app(self, body: dict) -> tuple[int, dict]:
        """免重编镜像秒级热更新全栈托管业务应用（dsh-app-<svc>）运行环境变量、模型档位与 CPU/内存配额。"""
        svc = str(body.get("service_name") or "").strip().lower()
        if not _APP_NAME_RE.match(svc) or svc in _RESERVED_APPS:
            return 400, {"error": "invalid service_name"}
        cli = _core_docker_client()
        try:
            return self._reconfigure_app_with_client(cli, svc, body)
        finally:
            _close_docker_client(cli)

    def _reconfigure_app_with_client(self, cli, svc: str, body: dict) -> tuple[int, dict]:
        cname = f"dsh-app-{svc}"
        try:
            old = cli.containers.get(cname)
        except Exception:
            return 404, {"error": f"未找到已部署的托管应用容器 {cname}，请先重新上架一体包"}

        labels = old.labels or {}
        if labels.get("dsh.managed_app") != svc:
            return 403, {"error": f"目标容器 {cname} 非受管业务应用"}

        attrs = old.attrs or {}
        cfg = attrs.get("Config") or {}
        host_cfg = attrs.get("HostConfig") or {}
        img_ref = ""
        try:
            if getattr(old, "image", None) and getattr(old.image, "tags", None):
                img_ref = str(old.image.tags[0] or "")
            elif getattr(old, "image", None) and getattr(old.image, "id", None):
                img_ref = str(old.image.id or "")
        except Exception:
            img_ref = ""
        if not img_ref:
            img_ref = str(cfg.get("Image") or "").strip()
        if not img_ref:
            return 500, {"error": f"无法解析容器 {cname} 的现有镜像引用"}

        ver = str(labels.get("dsh.version") or body.get("version") or "latest").strip()[:64] or "latest"
        app_port_range = parse_port_range(
            os.environ.get("DSH_APP_PORT_RANGE", "32200-32299"),
            default=(32200, 32299),
        )
        raw_hp = labels.get("dsh.host_port")
        host_port = int(raw_hp) if str(raw_hp or "").isdigit() else allocate_app_host_port(cli, svc, app_port_range)

        port = 0
        if body.get("port") is not None:
            try:
                port = int(body.get("port") or 0)
            except (TypeError, ValueError):
                return 400, {"error": "invalid port"}
        if port < 1 or port > 65535:
            port = 8000
            p_bindings = host_cfg.get("PortBindings") or {}
            for k in p_bindings.keys():
                m = re.match(r"^(\d+)/", str(k))
                if m:
                    cand_p = int(m.group(1))
                    if 1 <= cand_p <= 65535:
                        port = cand_p
                        break

        prev_env_map: dict[str, str] = {}
        for item in cfg.get("Env") or []:
            if isinstance(item, str) and "=" in item:
                ek, ev = item.split("=", 1)
                if ek:
                    prev_env_map[ek] = ev

        raw_env = body.get("env") if isinstance(body.get("env"), dict) else {}
        replace_user_env = bool(body.get("replace_user_env", True))
        _SYSTEM_MANAGED_KEYS = {
            "PATH", "HOME", "HOSTNAME", "LANG", "LC_ALL", "PYTHONUNBUFFERED",
            "PYTHONDONTWRITEBYTECODE", "TZ",
            "DSH_APP_NAME", "DSH_APP_DATA_DIR", "DSH_APP_HOST_PORT",
            "DSH_OPEN_API_URL", "DSH_PLATFORM_URL", "DSH_SERVICE_TOKEN",
            "DSH_APP_DB_URL", "DSH_PUBLIC_ORIGIN", "DSH_LLM_BASE_URL", "DSH_LLM_API_KEY",
        }
        merged_env = (
            {k: v for k, v in prev_env_map.items() if k in _SYSTEM_MANAGED_KEYS}
            if replace_user_env
            else dict(prev_env_map)
        )
        for k, v in raw_env.items():
            sk = str(k).strip()
            if re.match(r"^[A-Z_][A-Z0-9_]*$", sk) and sk not in _FORBIDDEN_ENV_KEYS:
                merged_env[sk] = str(v)

        mem_limit_val = str(body.get("mem_limit") or os.environ.get("DSH_APP_MEM_LIMIT") or "1536m").strip().lower() or "1536m"
        if not re.fullmatch(r"\d+(?:\.\d+)?[bkmg]?", mem_limit_val):
            return 400, {"error": f"非法的内存配额格式: {mem_limit_val}（示例：512m、1536m、2g）"}
        raw_cpu_lim = body.get("cpu_limit") if body.get("cpu_limit") is not None else os.environ.get("DSH_APP_CPU_LIMIT", "2")
        try:
            cpu_float = max(0.25, min(float(raw_cpu_lim), 32.0))
        except (TypeError, ValueError):
            return 400, {"error": f"非法的 CPU 核数配额: {raw_cpu_lim}"}
        nano_cpus_val = int(cpu_float * 1_000_000_000)

        vol_name = f"dsh-app-data-{svc}"
        app_volumes = {vol_name: {"bind": "/data", "mode": "rw"}}
        extra_fonts = os.environ.get("DSH_EXTRA_FONTS_DIR", "").strip().rstrip("/")
        if extra_fonts:
            app_volumes[extra_fonts] = {"bind": "/opt/dsh-fonts", "mode": "ro"}
        app_bind_ip = os.environ.get("DSH_APP_PORT_BIND", "127.0.0.1").strip() or "127.0.0.1"
        default_open_api_url = (
            os.environ.get("DSH_APP_OPEN_API_URL", "http://platform:8000/api/open/v1").strip()
            or "http://platform:8000/api/open/v1"
        )
        merged_env.update(
            {
                "TZ": "Asia/Shanghai",
                "DSH_APP_NAME": svc,
                "DSH_APP_DATA_DIR": "/data",
                "DSH_APP_HOST_PORT": str(host_port),
                "DSH_OPEN_API_URL": merged_env.get("DSH_OPEN_API_URL") or default_open_api_url,
            }
        )

        bak_name = f"{cname}_bak"
        renamed_old = False
        stopped_old = False
        try:
            try:
                stale_bak = cli.containers.get(bak_name)
                stale_bak.remove(force=True)
            except Exception:
                pass
            if hasattr(old, "stop"):
                try:
                    old.stop(timeout=10)
                    stopped_old = True
                except Exception:
                    pass
            old.rename(bak_name)
            renamed_old = True
            cli.containers.run(
                img_ref,
                name=cname,
                detach=True,
                network=INTERNAL_NET,
                ports={f"{port}/tcp": (app_bind_ip, host_port)},
                volumes=app_volumes,
                environment=merged_env,
                privileged=False,
                security_opt=["no-new-privileges:true"],
                cap_drop=[
                    "SYS_ADMIN", "SYS_MODULE", "SYS_RAWIO", "SYS_PTRACE",
                    "SYS_BOOT", "MAC_ADMIN", "MAC_OVERRIDE", "MKNOD",
                    "AUDIT_CONTROL", "NET_ADMIN",
                ],
                mem_limit=mem_limit_val,
                nano_cpus=nano_cpus_val,
                pids_limit=256,
                labels={
                    "dsh.managed_app": svc,
                    "dsh.version": ver,
                    "dsh.host_port": str(host_port),
                    "com.docker.compose.project": "",
                    "com.docker.compose.service": "",
                },
                restart_policy={"Name": "unless-stopped"},
                log_config={
                    "Type": "json-file",
                    "Config": {"max-size": "50m", "max-file": "3"},
                },
            )
            try:
                old.remove(force=True)
            except Exception:
                pass
            print(f"[guardian] 已热更新托管应用配置: {cname} (mem={mem_limit_val}, cpu={cpu_float})", flush=True)
            return 200, {
                "ok": True,
                "container": cname,
                "url": f"http://{cname}:{port}",
                "host_port": host_port,
                "mem_limit": mem_limit_val,
                "cpu_limit": cpu_float,
            }
        except Exception as exc:
            try:
                failed_new = cli.containers.get(cname)
                if failed_new is not old:
                    failed_new.remove(force=True)
            except Exception:
                pass
            if renamed_old:
                try:
                    old.rename(cname)
                except Exception as rb_rename_exc:
                    print(f"[guardian] 回滚重命名托管应用 {cname} 失败: {rb_rename_exc}", flush=True)
            if stopped_old and hasattr(old, "start"):
                try:
                    old.start()
                except Exception as rb_start_exc:
                    print(f"[guardian] 回滚拉起托管应用 {cname} 失败: {rb_start_exc}", flush=True)
            return 500, {"error": f"热更新托管应用容器失败（已回滚旧容器）: {exc}"}

    def _remove_app(self, body: dict) -> tuple[int, dict]:
        svc = str(body.get("service_name") or "").strip().lower()
        if not _APP_NAME_RE.match(svc) or svc in _RESERVED_APPS:
            return 400, {"error": "invalid service_name"}
        cli = _core_docker_client()
        cname = f"dsh-app-{svc}"
        try:
            c = cli.containers.get(cname)
            if (c.labels or {}).get("dsh.managed_app") == svc:
                c.remove(force=True)
                print(f"[guardian] 已下架清理应用容器: {cname}", flush=True)
        except Exception:
            pass
        finally:
            _close_docker_client(cli)
        return 200, {"ok": True}

    def _apps_status(self) -> dict:
        """汇总全部全栈托管业务应用容器（dsh.managed_app）运行态，供 /ops 应用与能力中心一眼观测。"""
        cli = _core_docker_client()
        apps = {}
        try:
            for c in cli.containers.list(all=True, filters={"label": "dsh.managed_app"}):
                labels = c.labels or {}
                svc = str(labels.get("dsh.managed_app") or "").strip()
                if not svc:
                    continue
                st = (c.attrs or {}).get("State") or {}
                hcfg = (c.attrs or {}).get("HostConfig") or {}
                mem_bytes = int(hcfg.get("Memory") or 0)
                nano_cpus = int(hcfg.get("NanoCpus") or 0)
                apps[svc] = {
                    "container": c.name,
                    "status": str(st.get("Status") or "unknown"),
                    "running": bool(st.get("Running")),
                    "started_at": _fmt_started_at(st.get("StartedAt")),
                    "version": str(labels.get("dsh.version") or ""),
                    "host_port": int(labels["dsh.host_port"]) if str(labels.get("dsh.host_port") or "").isdigit() else None,
                    "mem_limit_mb": round(mem_bytes / (1024 * 1024)) if mem_bytes > 0 else 1536,
                    "cpu_limit": round(nano_cpus / 1_000_000_000, 2) if nano_cpus > 0 else 2.0,
                }
        except Exception:
            pass
        finally:
            _close_docker_client(cli)
        return {"apps": apps}

    def _stats(self, *, force_refresh: bool = False):
        """并发采集全部 Worker 节点运行中用户实例容器的实时 CPU/内存/PIDs（含 8s 单飞 TTL 缓存与远程 Worker 内存聚合）。"""
        try:
            ttl_sec = max(0.0, float(os.environ.get("DSH_STATS_CACHE_TTL_SEC", "8") or 8))
        except ValueError:
            ttl_sec = 8.0

        wait_evt = None
        if not force_refresh and ttl_sec > 0:
            now_m = time.monotonic()
            with _STATS_CACHE_LOCK:
                cached = _STATS_CACHE_STATE.get("data")
                cached_ts = float(_STATS_CACHE_STATE.get("ts") or 0.0)
                if cached is not None and (now_m - cached_ts) < ttl_sec:
                    return dict(cached)
                inflight = _STATS_CACHE_STATE.get("inflight")
                if inflight is not None:
                    wait_evt = inflight
                else:
                    my_evt = threading.Event()
                    _STATS_CACHE_STATE["inflight"] = my_evt
        else:
            my_evt = None

        if wait_evt is not None:
            wait_evt.wait(timeout=15.0)
            with _STATS_CACHE_LOCK:
                cached = _STATS_CACHE_STATE.get("data")
                if cached is not None:
                    return dict(cached)
            return self._collect_stats_uncached()

        try:
            result = self._collect_stats_uncached()
            if ttl_sec > 0:
                with _STATS_CACHE_LOCK:
                    _STATS_CACHE_STATE["data"] = result
                    _STATS_CACHE_STATE["ts"] = time.monotonic()
            return dict(result)
        finally:
            if not force_refresh and ttl_sec > 0:
                with _STATS_CACHE_LOCK:
                    evt = _STATS_CACHE_STATE.get("inflight")
                    _STATS_CACHE_STATE["inflight"] = None
                    if evt is not None:
                        evt.set()

    def _collect_stats_uncached(self) -> dict:
        from concurrent.futures import ThreadPoolExecutor

        remote_mode = bool(parse_worker_docker_hosts())
        worker_clients = _worker_docker_clients()
        targets = []
        worker_mem_raw: dict[str, tuple[float, float | None]] = {}
        try:
            for node_label, cli in worker_clients:
                try:
                    for c in cli.containers.list():
                        name = c.name or ""
                        if not name.startswith("dsh-web-"):
                            continue
                        if (c.labels or {}).get("com.docker.compose.container-number"):
                            continue
                        targets.append((name.removeprefix("dsh-web-"), c, node_label))
                except Exception:
                    continue
                if remote_mode:
                    info_fn = getattr(cli, "info", None)
                    if callable(info_fn):
                        try:
                            ninfo = info_fn() or {}
                            if isinstance(ninfo, dict):
                                raw_tot = ninfo.get("MemTotal") or 0
                                raw_av = ninfo.get("MemAvailable") or ninfo.get("MemFree") or 0
                                if isinstance(raw_tot, (int, float)) and raw_tot > 0:
                                    tot_mb = float(raw_tot) / (1024.0 * 1024.0)
                                    av_mb = (
                                        float(raw_av) / (1024.0 * 1024.0)
                                        if isinstance(raw_av, (int, float)) and raw_av > 0
                                        else None
                                    )
                                    worker_mem_raw[node_label] = (tot_mb, av_mb)
                        except Exception:
                            pass

            paused_map_snapshot = _load_paused_map()

            def _one(item):
                user, c, node_label = item
                try:
                    c_state = (c.attrs or {}).get("State") or {}
                    is_paused = bool(c_state.get("Paused")) or getattr(c, "status", "") == "paused"
                    st = c.stats(stream=False)
                    cpu_st = st.get("cpu_stats") or {}
                    pre_st = st.get("precpu_stats") or {}
                    cpu_d = (cpu_st.get("cpu_usage") or {}).get("total_usage", 0) - (
                        (pre_st.get("cpu_usage") or {}).get("total_usage", 0)
                    )
                    sys_d = (cpu_st.get("system_cpu_usage") or 0) - (
                        pre_st.get("system_cpu_usage") or 0
                    )
                    online = cpu_st.get("online_cpus") or len(
                        (cpu_st.get("cpu_usage") or {}).get("percpu_usage") or [1]
                    )
                    cpu_pct = 0.0 if is_paused else (
                        round((cpu_d / sys_d) * online * 100.0, 1) if sys_d > 0 and cpu_d > 0 else 0.0
                    )
                    mem_st = st.get("memory_stats") or {}
                    mem_u = mem_st.get("usage") or 0
                    cache = ((mem_st.get("stats") or {}).get("inactive_file")
                             or (mem_st.get("stats") or {}).get("cache") or 0)
                    mem_used = max(0, mem_u - cache)
                    mem_lim = mem_st.get("limit") or 0
                    mem_mb = round(mem_used / (1024 * 1024), 1)
                    lim_mb = round(mem_lim / (1024 * 1024), 1)
                    mem_pct = round((mem_used / mem_lim) * 100.0, 1) if mem_lim > 0 else 0.0
                    pids = (st.get("pids_stats") or {}).get("current") or 0
                    started = _fmt_started_at(c_state.get("StartedAt", ""))
                    p_meta = paused_map_snapshot.get(user) or {}
                    paused_at_iso = ""
                    if is_paused and p_meta.get("paused_at"):
                        try:
                            paused_at_iso = datetime.fromtimestamp(
                                float(p_meta["paused_at"]), tz=_SH_TZ
                            ).strftime("%Y-%m-%dT%H:%M:%S+08:00")
                        except Exception:
                            paused_at_iso = ""
                    return user, {
                        "cpu_pct": cpu_pct,
                        "mem_mb": mem_mb,
                        "mem_limit_mb": lim_mb,
                        "mem_pct": mem_pct,
                        "pids": int(pids),
                        "started_at": started,
                        "node": node_label,
                        "paused": is_paused,
                        "paused_at": paused_at_iso,
                    }
                except Exception:
                    return user, {}

            out = {}
            if targets:
                with ThreadPoolExecutor(max_workers=min(24, len(targets))) as ex:
                    for user, val in ex.map(_one, targets):
                        if val:
                            out[user] = val

            if remote_mode and worker_mem_raw:
                used_by_node: dict[str, float] = {}
                for stat_val in out.values():
                    nd = str(stat_val.get("node") or "")
                    used_by_node[nd] = used_by_node.get(nd, 0.0) + float(stat_val.get("mem_mb") or 0.0)
                agg_total_mb = 0.0
                agg_avail_mb = 0.0
                workers_mem_list: list[dict] = []
                for nd_label, (tot_mb, av_mb) in worker_mem_raw.items():
                    agg_total_mb += tot_mb
                    est_av = av_mb if av_mb is not None else max(0.0, tot_mb - used_by_node.get(nd_label, 0.0))
                    agg_avail_mb += est_av
                    workers_mem_list.append(
                        {
                            "node": nd_label,
                            "total_mb": round(tot_mb, 1),
                            "available_mb": round(est_av, 1),
                            "available_pct": round((est_av / tot_mb) * 100.0, 1) if tot_mb > 0 else 0.0,
                        }
                    )
                host_mem = {
                    "total_mb": round(agg_total_mb, 1),
                    "available_mb": round(agg_avail_mb, 1),
                    "available_pct": round((agg_avail_mb / agg_total_mb) * 100.0, 1) if agg_total_mb > 0 else 0.0,
                    "scope": "workers",
                    "workers": workers_mem_list,
                }
            else:
                host_mem = _host_memory_summary()

            paused_users_out = sorted(
                u for u, v in out.items() if isinstance(v, dict) and v.get("paused")
            )
            return {"stats": out, "host_memory": host_mem, "paused_users": paused_users_out}
        finally:
            for _, cli in worker_clients:
                _close_docker_client(cli)

    def _prewarm_instances(self, body: dict) -> tuple[int, dict]:
        """按需将已获准入成员的个人工作台实例在后台静默预热拉起（自动遵守宿主机/Worker 池可用内存水位与上限）。"""
        return _trigger_prewarm_for_users(
            body.get("usernames"),
            max_instances=body.get("max_instances"),
            max_per_worker=body.get("max_per_worker"),
            min_free_mem_pct=body.get("min_free_mem_pct"),
            sync=False,
        )


_STATS_CACHE_LOCK = threading.Lock()
_STATS_CACHE_STATE: dict[str, object] = {"ts": 0.0, "data": None, "inflight": None}
_prewarm_inflight: set[str] = set()
_prewarm_lock = threading.Lock()
_RUNTIME_QUOTAS_CACHE_LOCK = threading.Lock()
_RUNTIME_QUOTAS_CACHE: dict[str, object] = {"ts": 0.0, "fail_ts": 0.0, "data": {}}


def _invalidate_runtime_quotas_cache() -> None:
    with _RUNTIME_QUOTAS_CACHE_LOCK:
        _RUNTIME_QUOTAS_CACHE["ts"] = 0.0
        _RUNTIME_QUOTAS_CACHE["fail_ts"] = 0.0
        _RUNTIME_QUOTAS_CACHE["data"] = {}


def _fetch_runtime_quotas_cached(*, max_age_sec: float = 15.0, fail_backoff_sec: float = 5.0) -> dict:
    """带 15s 短缓存与 5s 失败退避拉取平台 /api/runtime-quotas 显式配置（不可达时优雅回退空字典，由部署环境变量兜底）。"""
    base = (
        os.environ.get("DSH_PLATFORM_URL")
        or os.environ.get("DSH_PLATFORM_INTERNAL_URL")
        or PLATFORM_URL
    ).strip().rstrip("/")
    tok = (os.environ.get("DSH_PLATFORM_API_TOKEN", RUNNER_TOKEN) or "").strip()
    if not base or not tok:
        return {}
    if os.environ.get("PYTEST_CURRENT_TEST") and not base.startswith(("http://127.0.0.1", "http://localhost")):
        return {}
    now_m = time.monotonic()
    with _RUNTIME_QUOTAS_CACHE_LOCK:
        ts = float(_RUNTIME_QUOTAS_CACHE.get("ts") or 0.0)
        fail_ts = float(_RUNTIME_QUOTAS_CACHE.get("fail_ts") or 0.0)
        cached = _RUNTIME_QUOTAS_CACHE.get("data")
        if ts > 0 and (now_m - ts) < max_age_sec and isinstance(cached, dict):
            return dict(cached)
        if fail_ts > 0 and (now_m - fail_ts) < fail_backoff_sec:
            return dict(cached) if isinstance(cached, dict) else {}
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(
        f"{base}/api/runtime-quotas",
        headers={"Authorization": f"token {tok}", "Accept": "application/json"},
        method="GET",
    )
    try:
        with opener.open(req, timeout=2.5) as resp:
            if getattr(resp, "status", 200) == 200:
                payload = json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
                quotas = payload.get("quotas") if isinstance(payload, dict) else {}
                if isinstance(quotas, dict):
                    with _RUNTIME_QUOTAS_CACHE_LOCK:
                        _RUNTIME_QUOTAS_CACHE["ts"] = time.monotonic()
                        _RUNTIME_QUOTAS_CACHE["fail_ts"] = 0.0
                        _RUNTIME_QUOTAS_CACHE["data"] = dict(quotas)
                    return dict(quotas)
    except Exception:
        with _RUNTIME_QUOTAS_CACHE_LOCK:
            _RUNTIME_QUOTAS_CACHE["fail_ts"] = time.monotonic()
    with _RUNTIME_QUOTAS_CACHE_LOCK:
        cached = _RUNTIME_QUOTAS_CACHE.get("data")
        return dict(cached) if isinstance(cached, dict) else {}


def _is_auto_prewarm_enabled(env_map: dict | None = None) -> bool:
    if env_map is None:
        q = _fetch_runtime_quotas_cached()
        if "prewarm_enabled" in q and q["prewarm_enabled"] is not None:
            return bool(q["prewarm_enabled"])
    src = os.environ if env_map is None else env_map
    for key in ("DSH_PREWARM_ENABLED", "DSH_PREWARM_AUTO"):
        if key in src and str(src.get(key) or "").strip() != "":
            if str(src.get(key)).strip().lower() in ("0", "false", "no", "off"):
                return False
    return True


def _fetch_prewarm_candidates(platform_url: str = "", token: str = "") -> list[str]:
    """从平台控制面获取当前准入且活跃的热实例预热候选账号列表（排除未授权或已停用账号）。"""
    base = (
        platform_url
        or os.environ.get("DSH_PLATFORM_URL")
        or os.environ.get("DSH_PLATFORM_INTERNAL_URL")
        or PLATFORM_URL
    ).strip().rstrip("/")
    tok = (token or os.environ.get("DSH_PLATFORM_API_TOKEN", RUNNER_TOKEN) or "").strip()
    if not base or not tok:
        return []
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(
        f"{base}/api/internal/prewarm-candidates",
        headers={"Authorization": f"token {tok}", "Accept": "application/json"},
        method="GET",
    )
    try:
        with opener.open(req, timeout=6.0) as resp:
            if getattr(resp, "status", 200) != 200:
                return []
            payload = json.loads(resp.read().decode("utf-8") or "{}")
    except Exception:
        return []
    raw_list = payload.get("usernames") if isinstance(payload, dict) else None
    if not isinstance(raw_list, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw_list:
        u = str(item or "").strip()
        if u and u not in seen and _USERNAME_RE.fullmatch(u):
            seen.add(u)
            out.append(u)
    return out


def _parse_mem_mb(spec: str, default_mb: float = 4096.0) -> float:
    raw = str(spec or "").strip().lower().rstrip("b")
    if not raw:
        return default_mb
    mult = 1.0 / (1024.0 * 1024.0)
    if raw[-1] == "k":
        mult, raw = 1.0 / 1024.0, raw[:-1]
    elif raw[-1] == "m":
        mult, raw = 1.0, raw[:-1]
    elif raw[-1] == "g":
        mult, raw = 1024.0, raw[:-1]
    try:
        val = float(raw) * mult
        return val if val > 0 else default_mb
    except ValueError:
        return default_mb


def _resolve_prewarm_max_per_worker(override=None) -> int:
    if override is not None:
        raw = override
    else:
        q = _fetch_runtime_quotas_cached()
        if "prewarm_max_per_worker" in q and q["prewarm_max_per_worker"] is not None:
            raw = q["prewarm_max_per_worker"]
        else:
            raw = os.environ.get("DSH_PREWARM_MAX_PER_WORKER", "")
    raw_str = str(raw if raw is not None else "").strip()
    if not raw_str:
        return 0
    try:
        return max(0, min(int(raw_str), 200))
    except (TypeError, ValueError):
        return 0


def _worker_capacity_ok(
    *,
    min_free_mem_pct: float = 20.0,
    max_per_worker: int | None = None,
    max_total_instances: int | None = None,
    inflight_count: int = 0,
    worker_clients: list[tuple[str, object]] | None = None,
) -> tuple[bool, dict]:
    """核验 Worker 池剩余预热容量，避免远程多 Worker 部署时仅看主控节点 /proc/meminfo 导致 Worker 过载。

    - 本地单机模式（未配置 DSH_DOCKER_HOSTS / DSH_DOCKER_HOST 且未传入 worker_clients）：
      沿用 _host_memory_summary() 检查本机 /proc/meminfo 可用内存百分比。
    - 远程 Worker 节点池模式：
      遍历全部 Worker 统计运行中用户实例数，结合 docker info MemTotal、DSH_INSTANCE_MEM_LIMIT、
      DSH_PREWARM_MAX_PER_WORKER 与总上限 DSH_PREWARM_MAX_INSTANCES 核算全池剩余安全预热槽位。
    """
    remote_hosts = parse_worker_docker_hosts()
    if worker_clients is None and not remote_hosts:
        host_mem = _host_memory_summary()
        avail_pct = host_mem.get("available_pct")
        if isinstance(avail_pct, (int, float)) and avail_pct < min_free_mem_pct:
            return False, {
                "mode": "local",
                "reason": "low_memory",
                "host_memory": host_mem,
                "remaining_slots": 0,
            }
        return True, {
            "mode": "local",
            "reason": "ok",
            "host_memory": host_mem,
            "remaining_slots": None,
        }

    owned_clients = worker_clients is None
    clients = _worker_docker_clients() if owned_clients else list(worker_clients)
    per_worker_cap = _resolve_prewarm_max_per_worker(max_per_worker)
    q_mem_spec = _fetch_runtime_quotas_cached().get("instance_mem_limit")
    inst_mem_mb = _parse_mem_mb(str(q_mem_spec or os.environ.get("DSH_INSTANCE_MEM_LIMIT", "4g")), 4096.0)

    workers_info: list[dict] = []
    running_users: set[str] = set()
    reachable_count = 0
    mem_constrained_any = False

    try:
        for node_label, cli in clients:
            try:
                ctrs = cli.containers.list()
            except Exception as exc:
                workers_info.append({"node": node_label, "reachable": False, "error": str(exc)})
                continue

            reachable_count += 1
            node_running = 0
            for c in ctrs:
                nm = c.name or ""
                if nm.startswith("dsh-web-") and not (c.labels or {}).get("com.docker.compose.container-number"):
                    node_running += 1
                    running_users.add(nm.removeprefix("dsh-web-"))

            mem_total_mb: float | None = None
            mem_avail_mb: float | None = None
            info_fn = getattr(cli, "info", None)
            if callable(info_fn):
                try:
                    ninfo = info_fn() or {}
                    if isinstance(ninfo, dict):
                        raw_tot = ninfo.get("MemTotal") or 0
                        if isinstance(raw_tot, (int, float)) and raw_tot > 0:
                            mem_total_mb = round(raw_tot / (1024.0 * 1024.0), 1)
                        raw_av = ninfo.get("MemAvailable") or ninfo.get("MemFree") or 0
                        if isinstance(raw_av, (int, float)) and raw_av > 0:
                            mem_avail_mb = round(raw_av / (1024.0 * 1024.0), 1)
                except Exception:
                    pass

            caps: list[int] = []
            mem_cap: int | None = None
            if mem_total_mb and mem_total_mb > 0:
                if mem_avail_mb is not None and (mem_avail_mb / mem_total_mb * 100.0) < min_free_mem_pct:
                    mem_cap = node_running
                    mem_constrained_any = True
                else:
                    usable_mb = mem_total_mb * max(0.0, (100.0 - min_free_mem_pct) / 100.0)
                    mem_cap = max(0, int(usable_mb // inst_mem_mb))
                    if node_running >= mem_cap:
                        mem_constrained_any = True
                caps.append(mem_cap)
            if per_worker_cap > 0:
                caps.append(per_worker_cap)

            node_cap = min(caps) if caps else None
            free_slots = max(0, node_cap - node_running) if node_cap is not None else None
            workers_info.append(
                {
                    "node": node_label,
                    "reachable": True,
                    "running": node_running,
                    "mem_total_mb": mem_total_mb,
                    "mem_available_mb": mem_avail_mb,
                    "mem_cap": mem_cap,
                    "effective_cap": node_cap,
                    "free_slots": free_slots,
                }
            )
    finally:
        if owned_clients:
            for _, cli in clients:
                _close_docker_client(cli)

    if reachable_count == 0:
        return False, {
            "mode": "remote",
            "reason": "no_reachable_workers",
            "workers": workers_info,
            "running_users": [],
            "total_running": 0,
            "remaining_slots": 0,
        }

    total_running = len(running_users)
    slot_values = [
        w["free_slots"] for w in workers_info if w.get("reachable") and w.get("free_slots") is not None
    ]
    remaining: int | None = (
        max(0, sum(slot_values) - max(0, int(inflight_count or 0))) if slot_values else None
    )

    if max_total_instances is not None and max_total_instances > 0:
        total_rem = max(0, int(max_total_instances) - total_running - max(0, int(inflight_count or 0)))
        remaining = total_rem if remaining is None else min(remaining, total_rem)

    if remaining is not None and remaining <= 0:
        hit_mem_cap = mem_constrained_any and any(
            w.get("reachable") and w.get("mem_cap") is not None and w["running"] >= w["mem_cap"]
            for w in workers_info
        )
        reason = "low_memory" if hit_mem_cap else "worker_pool_full"
        return False, {
            "mode": "remote",
            "reason": reason,
            "workers": workers_info,
            "running_users": sorted(running_users),
            "total_running": total_running,
            "remaining_slots": 0,
        }

    return True, {
        "mode": "remote",
        "reason": "ok",
        "workers": workers_info,
        "running_users": sorted(running_users),
        "total_running": total_running,
        "remaining_slots": remaining,
    }


def _trigger_prewarm_for_users(
    raw_users,
    *,
    max_instances=None,
    max_per_worker=None,
    min_free_mem_pct=None,
    sync: bool = False,
) -> tuple[int, dict]:
    """共享热实例预热执行器：支持手动 POST /instances/prewarm 与后台定时巡检共用。"""
    if raw_users is None:
        raw_users = []
    if not isinstance(raw_users, list):
        return 400, {"error": "usernames must be a list"}
    clean_users: list[str] = []
    seen_u: set[str] = set()
    for u in raw_users:
        su = str(u or "").strip()
        if su and su not in seen_u and _USERNAME_RE.fullmatch(su):
            seen_u.add(su)
            clean_users.append(su)
    q_live = _fetch_runtime_quotas_cached() if (max_instances is None or min_free_mem_pct is None) else {}
    try:
        if max_instances is not None:
            raw_max = max_instances
        elif q_live.get("prewarm_max_instances") is not None:
            raw_max = q_live["prewarm_max_instances"]
        else:
            raw_max = os.environ.get("DSH_PREWARM_MAX_INSTANCES", "12") or 12
        max_inst = max(0, min(int(raw_max), 200))
    except (TypeError, ValueError):
        max_inst = 12
    try:
        if min_free_mem_pct is not None:
            raw_mem = min_free_mem_pct
        elif q_live.get("pause_min_free_mem_pct") is not None:
            raw_mem = q_live["pause_min_free_mem_pct"]
        else:
            raw_mem = os.environ.get("DSH_PREWARM_MIN_FREE_MEM_PCT", "20") or 20
        min_free_pct = max(5.0, min(float(raw_mem), 90.0))
    except (TypeError, ValueError):
        min_free_pct = 20.0

    remote_mode = bool(parse_worker_docker_hosts())
    host_mem = _host_memory_summary() if not remote_mode else {}
    with _prewarm_lock:
        inflight_now = len(_prewarm_inflight)

    cap_ok, cap_info = _worker_capacity_ok(
        min_free_mem_pct=min_free_pct,
        max_per_worker=max_per_worker,
        max_total_instances=max_inst,
        inflight_count=inflight_now,
    )
    if not remote_mode:
        host_mem = cap_info.get("host_memory") or host_mem
    if not cap_ok:
        resp_skip = {
            "ok": True,
            "spawned": [],
            "skipped_reason": cap_info.get("reason") or "low_memory",
            "host_memory": host_mem,
        }
        if remote_mode:
            resp_skip["running_count"] = cap_info.get("total_running", 0)
            resp_skip["worker_capacity"] = cap_info
        return 200, resp_skip

    if remote_mode:
        running_users: set[str] = set(cap_info.get("running_users") or [])
    else:
        running_users = set()
        for _, cli in _worker_docker_clients():
            try:
                for c in cli.containers.list():
                    nm = c.name or ""
                    if nm.startswith("dsh-web-") and not (c.labels or {}).get("com.docker.compose.container-number"):
                        running_users.add(nm.removeprefix("dsh-web-"))
            except Exception:
                continue
            finally:
                _close_docker_client(cli)

    remaining_cap = cap_info.get("remaining_slots") if remote_mode else None

    with _prewarm_lock:
        active_set = running_users | _prewarm_inflight
        if max_inst > 0 and len(active_set) >= max_inst:
            return 200, {
                "ok": True,
                "spawned": [],
                "running_count": len(running_users),
                "skipped_reason": "pool_full",
                "host_memory": host_mem,
            }
        to_spawn: list[str] = []
        for u in clean_users:
            if u in active_set:
                continue
            if max_inst > 0 and (len(active_set) + len(to_spawn)) >= max_inst:
                break
            if isinstance(remaining_cap, int) and len(to_spawn) >= remaining_cap:
                break
            to_spawn.append(u)
        _prewarm_inflight.update(to_spawn)

    try:
        gap_sec = max(0.0, float(os.environ.get("DSH_PREWARM_SPAWN_GAP_SEC", "1.5") or 1.5))
    except ValueError:
        gap_sec = 1.5

    def _bg_warm(targets: list[str]) -> None:
        try:
            for idx, u in enumerate(targets):
                if remote_mode:
                    ok_now, _ = _worker_capacity_ok(
                        min_free_mem_pct=min_free_pct,
                        max_per_worker=max_per_worker,
                        max_total_instances=max_inst,
                    )
                    if not ok_now:
                        print(f"[guardian] 远程 Worker 节点容量达上限，暂停后续预热（已停于 {u}）", flush=True)
                        break
                else:
                    mem_now = _host_memory_summary()
                    ap = mem_now.get("available_pct")
                    if isinstance(ap, (int, float)) and ap < min_free_pct:
                        break
                q_u = urllib.parse.quote(u, safe="")
                code = _hub_post(f"/users/{q_u}/server")
                if code == 404:
                    _hub_post(f"/users/{q_u}", b"{}")
                    code = _hub_post(f"/users/{q_u}/server")
                print(f"[guardian] 热实例池后台预热 {u} -> HTTP {code}", flush=True)
                with _prewarm_lock:
                    _prewarm_inflight.discard(u)
                if gap_sec > 0 and idx + 1 < len(targets):
                    time.sleep(gap_sec)
        finally:
            with _prewarm_lock:
                for u in targets:
                    _prewarm_inflight.discard(u)

    if to_spawn:
        if sync:
            _bg_warm(to_spawn)
        else:
            threading.Thread(target=_bg_warm, args=(to_spawn,), daemon=True).start()

    result_obj: dict = {
        "ok": True,
        "queued": to_spawn,
        "running_count": len(running_users),
        "host_memory": host_mem,
    }
    if remote_mode:
        result_obj["worker_capacity"] = cap_info
    return 200, result_obj


def _auto_prewarm_once() -> dict:
    candidates = _fetch_prewarm_candidates()
    if not candidates:
        return {"ok": True, "queued": [], "candidates": []}
    _, result = _trigger_prewarm_for_users(candidates, sync=True)
    return {**result, "candidates": candidates}


def _auto_prewarm_loop(stop_event: threading.Event | None = None) -> None:
    """后台常驻热实例池维持线程：默认启动 8s 后首轮补热，随后每 60s 按 /ops 实时开关自动为活跃准入员工保持实例热态。"""
    try:
        init_delay = max(0.05, float(os.environ.get("DSH_PREWARM_INITIAL_DELAY_SEC", "8") or 8))
    except ValueError:
        init_delay = 8.0
    if stop_event is not None:
        if stop_event.wait(init_delay):
            return
    else:
        time.sleep(init_delay)

    while stop_event is None or not stop_event.is_set():
        if _is_auto_prewarm_enabled():
            try:
                _auto_prewarm_once()
            except Exception as exc:
                print(f"[guardian] 自动热实例池巡检异常: {exc}", flush=True)
        try:
            interval = max(5.0, float(os.environ.get("DSH_PREWARM_INTERVAL_SEC", "60") or 60))
        except ValueError:
            interval = 60.0
        if stop_event is not None:
            if stop_event.wait(interval):
                return
        else:
            time.sleep(interval)


def _host_memory_summary() -> dict:
    """读取当前节点 /proc/meminfo 内存水位，为热实例预热池提供免超卖保护。"""
    try:
        total_kb = 0
        avail_kb = 0
        with open("/proc/meminfo", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    total_kb = int(line.split()[1])
                elif line.startswith("MemAvailable:"):
                    avail_kb = int(line.split()[1])
                if total_kb and avail_kb:
                    break
        if total_kb > 0:
            return {
                "total_mb": round(total_kb / 1024.0, 1),
                "available_mb": round(avail_kb / 1024.0, 1),
                "available_pct": round((avail_kb / total_kb) * 100.0, 1),
            }
    except Exception:
        pass
    return {}


def _is_schedule_wake_enabled(env_map: dict | None = None) -> bool:
    """是否启用定时任务休眠按时唤醒与任务后自动关闭循环（默认开启，可由 DSH_SCHEDULE_WAKE_ENABLED 动态开关）。"""
    src = os.environ if env_map is None else env_map
    raw = str(src.get("DSH_SCHEDULE_WAKE_ENABLED", "1") or "1").strip().lower()
    return raw not in ("0", "false", "no", "off")


def _list_hub_server_states() -> tuple[set[str], set[str]] | None:
    """分页查询 Hub 运行中与启动中的用户实例集合，供定时任务按时唤醒与自动回收决策使用。"""
    running_users: set[str] = set()
    pending_users: set[str] = set()
    limit = 500
    offset = 0
    for _ in range(20):
        status, payload = _hub_get_json(f"/users?limit={limit}&offset={offset}")
        if status != 200 or payload is None:
            return None
        if isinstance(payload, list):
            items = payload
        elif isinstance(payload, dict) and isinstance(payload.get("items"), list):
            items = payload["items"]
        else:
            break
        for u in items:
            if not isinstance(u, dict):
                continue
            uname = str(u.get("name") or "").strip()
            if not uname:
                continue
            srv = (u.get("servers") or {}).get("") or {}
            if srv.get("ready"):
                running_users.add(uname)
            if srv.get("pending"):
                pending_users.add(uname)
        if len(items) < limit:
            break
        offset += len(items)
    return running_users, pending_users


def _fetch_schedule_plan(
    running_users: set[str],
    pending_users: set[str],
    *,
    platform_url: str = "",
    token: str = "",
) -> dict:
    """向平台查询当前周期需要按时唤醒的休眠用户及定时任务完成后待回收的唤醒实例。"""
    base = (
        platform_url
        or os.environ.get("DSH_PLATFORM_URL")
        or os.environ.get("DSH_PLATFORM_INTERNAL_URL")
        or PLATFORM_URL
    ).strip().rstrip("/")
    tok = (token or os.environ.get("DSH_PLATFORM_API_TOKEN", RUNNER_TOKEN) or "").strip()
    if not base or not tok:
        return {}
    qs = urllib.parse.urlencode(
        {
            "running": ",".join(sorted(running_users)),
            "pending": ",".join(sorted(pending_users)),
        }
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(
        f"{base}/api/internal/schedule-plan?{qs}",
        headers={"Authorization": f"token {tok}", "Accept": "application/json"},
        method="GET",
    )
    try:
        with opener.open(req, timeout=8.0) as resp:
            if getattr(resp, "status", 200) != 200:
                return {}
            data = json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _ack_schedule_action(
    username: str,
    action: str,
    *,
    platform_url: str = "",
    token: str = "",
) -> bool:
    """将按时唤醒（woke）或任务后自动回收（stopped）回执上报给平台记录与审计。"""
    base = (
        platform_url
        or os.environ.get("DSH_PLATFORM_URL")
        or os.environ.get("DSH_PLATFORM_INTERNAL_URL")
        or PLATFORM_URL
    ).strip().rstrip("/")
    tok = (token or os.environ.get("DSH_PLATFORM_API_TOKEN", RUNNER_TOKEN) or "").strip()
    if not base or not tok:
        return False
    body = json.dumps({"username": username, "action": action}, ensure_ascii=False).encode("utf-8")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(
        f"{base}/api/internal/schedule-wake-ack",
        data=body,
        headers={
            "Authorization": f"token {tok}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with opener.open(req, timeout=6.0) as resp:
            return 200 <= getattr(resp, "status", 500) < 300
    except Exception:
        return False


def _schedule_wake_once() -> dict:
    """单轮定时任务唤醒与任务后自动关闭巡检（若目标用户处于弹性冻结池，优先 <100ms 秒级解冻）。"""
    states = _list_hub_server_states()
    if states is None:
        return {"ok": False, "reason": "hub_unreachable", "woke": [], "stopped": []}
    running_users, pending_users = states
    paused_users = set(_load_paused_map().keys())
    active_awake_users = running_users - paused_users
    plan = _fetch_schedule_plan(active_awake_users, pending_users)
    if not plan:
        return {"ok": False, "reason": "plan_unavailable", "woke": [], "stopped": []}

    woke: list[str] = []
    stopped: list[str] = []

    for raw_u in plan.get("wake_users") or []:
        u = str(raw_u or "").strip()
        if not u or not _USERNAME_RE.fullmatch(u) or u in pending_users:
            continue
        if u in paused_users:
            unp_code, _ = _unpause_user_instance(u, reason="schedule")
            if unp_code == 200:
                _ack_schedule_action(u, "woke")
                woke.append(u)
            print(f"[guardian] 定时任务秒级解冻 {u} -> HTTP {unp_code}", flush=True)
            continue
        if u in running_users:
            continue
        q_u = urllib.parse.quote(u, safe="")
        code = _hub_post(f"/users/{q_u}/server")
        if code == 404:
            _hub_post(f"/users/{q_u}", b"{}")
            code = _hub_post(f"/users/{q_u}/server")
        if code in (200, 201, 202):
            _ack_schedule_action(u, "woke")
            woke.append(u)
        print(f"[guardian] 定时任务按时唤醒 {u} -> HTTP {code}", flush=True)

    for raw_u in plan.get("stop_users") or []:
        u = str(raw_u or "").strip()
        if not u or not _USERNAME_RE.fullmatch(u) or u not in running_users or u in pending_users:
            continue
        if u in paused_users:
            _unpause_user_instance(u, reason="schedule_stop")
        q_u = urllib.parse.quote(u, safe="")
        code = _hub_delete(f"/users/{q_u}/server")
        if code in (200, 202, 204, 404):
            _ack_schedule_action(u, "stopped")
            stopped.append(u)
        print(f"[guardian] 定时任务完成后自动回收 {u} -> HTTP {code}", flush=True)

    return {"ok": True, "woke": woke, "stopped": stopped}


def _schedule_wake_loop(stop_event: threading.Event | None = None) -> None:
    """后台常驻定时任务唤醒/自动回收循环：默认每 15s 轮询平台定时任务计划。"""
    if not _is_schedule_wake_enabled():
        return
    try:
        init_delay = max(0.05, float(os.environ.get("DSH_SCHEDULE_INITIAL_DELAY_SEC", "5") or 5))
    except ValueError:
        init_delay = 5.0
    if stop_event is not None:
        if stop_event.wait(init_delay):
            return
    else:
        time.sleep(init_delay)

    while stop_event is None or not stop_event.is_set():
        if _is_schedule_wake_enabled():
            try:
                _schedule_wake_once()
            except Exception as exc:
                print(f"[guardian] 定时任务按时唤醒巡检异常: {exc}", flush=True)
        try:
            interval = max(5.0, min(120.0, float(os.environ.get("DSH_SCHEDULE_POLL_SEC", "15") or 15)))
        except ValueError:
            interval = 15.0
        if stop_event is not None:
            if stop_event.wait(interval):
                return
        else:
            time.sleep(interval)


# ---- 弹性容器冻结池（docker pause 秒醒 + 内存水位 LRU 淘汰 + 透明唤醒代理） ----

_PAUSE_USER_LOCKS_GUARD = threading.Lock()
_PAUSE_USER_LOCKS: dict[str, threading.Lock] = {}
_RECENT_UNPAUSED_LOCK = threading.Lock()
_RECENT_UNPAUSED_TARGETS: dict[str, tuple[str, float]] = {}
_KEEP_ALIVE_CACHE_LOCK = threading.Lock()
_KEEP_ALIVE_CACHE: dict[str, object] = {"ts": 0.0, "users": set(), "loaded": False}


def _get_user_pause_lock(username: str) -> threading.Lock:
    with _PAUSE_USER_LOCKS_GUARD:
        lk = _PAUSE_USER_LOCKS.get(username)
        if lk is None:
            lk = threading.Lock()
            _PAUSE_USER_LOCKS[username] = lk
        return lk


def _is_pause_pool_enabled(env_map: dict | None = None) -> bool:
    if env_map is None:
        q = _fetch_runtime_quotas_cached()
        if "pause_enabled" in q and q["pause_enabled"] is not None:
            return bool(q["pause_enabled"])
    return _pause_state.is_pause_pool_enabled(env_map)


def _pause_idle_seconds(env_map: dict | None = None) -> int:
    if env_map is None:
        q = _fetch_runtime_quotas_cached()
        if q.get("pause_idle_minutes") is not None:
            try:
                return max(60, min(int(q["pause_idle_minutes"]) * 60, 43200))
            except (TypeError, ValueError):
                pass
    return _pause_state.pause_idle_seconds(env_map)


def _pause_min_free_mem_pct(env_map: dict | None = None) -> float:
    if env_map is None:
        q = _fetch_runtime_quotas_cached()
        if q.get("pause_min_free_mem_pct") is not None:
            try:
                return max(5.0, min(float(q["pause_min_free_mem_pct"]), 85.0))
            except (TypeError, ValueError):
                pass
    return _pause_state.pause_min_free_mem_pct(env_map)


def _pause_max_paused(env_map: dict | None = None) -> int:
    if env_map is None:
        q = _fetch_runtime_quotas_cached()
        if q.get("pause_max_paused") is not None:
            try:
                return max(0, min(int(q["pause_max_paused"]), 500))
            except (TypeError, ValueError):
                pass
    return _pause_state.pause_max_paused(env_map)


def _pause_poll_sec(env_map: dict | None = None) -> float:
    return _pause_state.pause_poll_sec(env_map)


def _pause_memory_reclaim_enabled(env_map: dict | None = None) -> bool:
    return _pause_state.pause_memory_reclaim_enabled(env_map)


def _pause_hard_stop_seconds(env_map: dict | None = None) -> int:
    if env_map is None:
        q = _fetch_runtime_quotas_cached()
        if q.get("pause_hard_stop_minutes") is not None:
            try:
                mins = int(q["pause_hard_stop_minutes"])
                return 0 if mins <= 0 else max(60, min(mins * 60, 86400))
            except (TypeError, ValueError):
                pass
    return _pause_state.pause_hard_stop_seconds(env_map)


def _paused_state_file(env_map: dict | None = None) -> str:
    return _pause_state.paused_state_file(env_map)


def _chp_api_url(env_map: dict | None = None) -> str:
    return _pause_state.chp_api_url(env_map)


def _chp_auth_token(env_map: dict | None = None) -> str:
    return _pause_state.chp_auth_token(RUNNER_TOKEN, env_map)


def _wake_target_url(env_map: dict | None = None) -> str:
    return _pause_state.wake_target_url(env_map)


def _extract_proxy_username(raw_path: str) -> str:
    path_only = urllib.parse.urlparse(str(raw_path or "")).path
    parts = [p for p in path_only.split("/") if p]
    if len(parts) >= 2 and parts[0] == "user":
        uname = urllib.parse.unquote(parts[1]).strip()
        if uname not in (".", "..") and _USERNAME_RE.fullmatch(uname):
            return uname
    return ""


def _is_self_proxy_target(target_url: str) -> bool:
    parsed = urllib.parse.urlparse(str(target_url or "").strip())
    host = (parsed.hostname or "").lower()
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if not host:
        return True
    wake_parsed = urllib.parse.urlparse(_wake_target_url())
    wake_host = (wake_parsed.hostname or "").lower()
    wake_port = wake_parsed.port or (443 if wake_parsed.scheme == "https" else 80)
    if host == wake_host and port == wake_port:
        return True
    if port == BIND[1] and host in ("127.0.0.1", "::1", "localhost", "0.0.0.0", "hub"):
        return True
    return False


def _set_recent_unpaused_target(username: str, target: str) -> None:
    now_m = time.monotonic()
    ttl = _pause_state.wake_proxy_recent_ttl_sec()
    with _RECENT_UNPAUSED_LOCK:
        stale = [k for k, (_, exp) in _RECENT_UNPAUSED_TARGETS.items() if exp <= now_m]
        for k in stale:
            _RECENT_UNPAUSED_TARGETS.pop(k, None)
        _RECENT_UNPAUSED_TARGETS[username] = (target, now_m + ttl)


def _get_recent_unpaused_target(username: str) -> str:
    now_m = time.monotonic()
    with _RECENT_UNPAUSED_LOCK:
        val = _RECENT_UNPAUSED_TARGETS.get(username)
        if not val:
            return ""
        if val[1] <= now_m:
            _RECENT_UNPAUSED_TARGETS.pop(username, None)
            return ""
        return val[0]


def _clear_recent_unpaused_target(username: str) -> None:
    with _RECENT_UNPAUSED_LOCK:
        _RECENT_UNPAUSED_TARGETS.pop(username, None)


def _load_paused_map(state_file: str = "") -> dict[str, dict]:
    return _pause_state.load_paused_map(state_file)


def _save_paused_map_atomic(data: dict[str, dict], state_file: str = "") -> None:
    _pause_state.save_paused_map_atomic(data, state_file)


def _set_paused_user(username: str, entry: dict) -> None:
    _pause_state.set_paused_user(username, entry)


def _remove_paused_user(username: str) -> dict | None:
    try:
        return _pause_state.remove_paused_user(username)
    except OSError:
        return None


def _chp_get_routes(timeout: float = 5.0) -> dict:
    tok = _chp_auth_token()
    if not tok:
        return {}
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(
        _chp_api_url(),
        headers={"Authorization": f"token {tok}", "Accept": "application/json"},
        method="GET",
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace") or "{}"
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _chp_set_route(routespec: str, target: str, data: dict | None = None, timeout: float = 5.0) -> bool:
    tok = _chp_auth_token()
    if not tok or not routespec or not target:
        return False
    spec = "/" + str(routespec).lstrip("/")
    payload = {}
    if isinstance(data, dict):
        for k, v in data.items():
            if k not in ("target", "last_activity"):
                payload[k] = v
    payload["target"] = str(target).rstrip("/")
    payload.setdefault("jupyterhub", True)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(
        f"{_chp_api_url()}{spec}",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"token {tok}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            return 200 <= int(getattr(resp, "status", 500)) < 300
    except Exception:
        return False


def _find_user_chp_route(username: str, routes: dict | None = None) -> tuple[str, dict]:
    all_routes = routes if isinstance(routes, dict) else _chp_get_routes()
    q_u = urllib.parse.quote(username, safe="")
    for cand in (f"/user/{q_u}/", f"/user/{q_u}", f"/user/{username}/", f"/user/{username}"):
        if cand in all_routes and isinstance(all_routes[cand], dict):
            return cand, dict(all_routes[cand])
    return f"/user/{q_u}/", {}


def _resolve_container_http_target(container, node_label: str = "") -> str:
    """当 CHP 路由暂缺时，从容器网络或远程 Worker 映射端口反推实例直连 HTTP 目标地址。"""
    attrs = getattr(container, "attrs", None) or {}
    net_settings = attrs.get("NetworkSettings") or {}
    is_local = (not node_label) or node_label == "local"
    networks = net_settings.get("Networks") or {}
    # 本机模式下优先走内部容器网 IP（hub 容器内 127.0.0.1 指向自身，不能回连宿主机映射端口）
    if is_local:
        if INTERNAL_NET in networks and isinstance(networks[INTERNAL_NET], dict):
            ip = str(networks[INTERNAL_NET].get("IPAddress") or "").strip()
            if ip:
                return f"http://{ip}:8888"
        for net_obj in networks.values():
            if isinstance(net_obj, dict):
                ip = str(net_obj.get("IPAddress") or "").strip()
                if ip:
                    return f"http://{ip}:8888"
        return ""

    ports = net_settings.get("Ports") or {}
    explicit_ip = os.environ.get("DSH_WORKER_CONNECT_IP", "").strip()
    remote_hosts = parse_worker_docker_hosts()
    host_ip = (explicit_ip if explicit_ip and len(remote_hosts) == 1 else node_label)
    for p_key in ("8888/tcp", "8888"):
        binds = ports.get(p_key) or []
        for b in binds:
            hp = b.get("HostPort") if isinstance(b, dict) else ""
            if str(hp or "").isdigit() and host_ip:
                return f"http://{host_ip}:{hp}"
    if INTERNAL_NET in networks and isinstance(networks[INTERNAL_NET], dict):
        ip = str(networks[INTERNAL_NET].get("IPAddress") or "").strip()
        if ip:
            return f"http://{ip}:8888"
    return ""


def _host_has_active_swap() -> bool:
    try:
        with open("/proc/meminfo", encoding="utf-8") as f:
            for line in f:
                if line.startswith("SwapTotal:"):
                    return int(line.split()[1]) > 0
    except Exception:
        pass
    return False


def _best_effort_cgroup_memory_reclaim(container_id: str, *, reclaim_bytes: int | None = None) -> bool:
    """宿主机有 Swap/zram 且 cgroup v2 可写时，对刚冻结容器异步触发一次冷页换出，失败静默忽略。"""
    if not container_id or not _pause_memory_reclaim_enabled() or not _host_has_active_swap():
        return False
    nbytes = int(reclaim_bytes if reclaim_bytes is not None else _pause_state.pause_reclaim_bytes())
    cands = (
        f"/sys/fs/cgroup/system.slice/docker-{container_id}.scope/memory.reclaim",
        f"/sys/fs/cgroup/docker/{container_id}/memory.reclaim",
    )
    for cg_path in cands:
        if not os.path.exists(cg_path):
            continue
        try:
            with open(cg_path, "w", encoding="utf-8") as f:
                f.write(str(nbytes))
            return True
        except OSError:
            continue
    return False


def _post_platform_audit_async(action: str, actor: str, target: str = "instance", detail: dict | None = None) -> None:
    def _send() -> None:
        base = (
            os.environ.get("DSH_PLATFORM_URL")
            or os.environ.get("DSH_PLATFORM_INTERNAL_URL")
            or PLATFORM_URL
        ).strip().rstrip("/")
        tok = (os.environ.get("DSH_PLATFORM_API_TOKEN", RUNNER_TOKEN) or "").strip()
        if not base or not tok:
            return
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            req = urllib.request.Request(
                f"{base}/api/audit",
                data=json.dumps(
                    {"action": action, "actor": actor, "target": target, "detail": detail or {}},
                    ensure_ascii=False,
                ).encode("utf-8"),
                headers={
                    "Authorization": f"token {tok}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            with opener.open(req, timeout=4.0) as r:
                r.read()
        except Exception:
            pass

    threading.Thread(target=_send, name=f"dsh-paudit-{action}", daemon=True).start()


def _bump_hub_activity_async(username: str) -> None:
    """解冻后刷新 Hub 用户活跃时间，防止紧随其后的下一次巡检因旧时间戳立刻再冻结。"""
    def _send() -> None:
        q_u = urllib.parse.quote(username, safe="")
        now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        body = json.dumps({"last_activity": now_iso, "servers": {"": {"last_activity": now_iso}}}).encode("utf-8")
        _hub_post(f"/users/{q_u}/activity", body)

    threading.Thread(target=_send, name=f"dsh-hbump-{username[:16]}", daemon=True).start()


def _fetch_keep_alive_users_checked(*, max_stale_sec: float = 300.0) -> tuple[bool, set[str]]:
    """查询平台常驻保活名单（带最近成功缓存）；若平台不可达且无新鲜缓存则返回 (False, set()) 以 Fail-Closed。"""
    base = (
        os.environ.get("DSH_PLATFORM_URL")
        or os.environ.get("DSH_PLATFORM_INTERNAL_URL")
        or PLATFORM_URL
    ).strip().rstrip("/")
    tok = (os.environ.get("DSH_PLATFORM_API_TOKEN", RUNNER_TOKEN) or "").strip()
    if not base or not tok:
        return False, set()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(
        f"{base}/api/internal/keep-alive",
        headers={"Authorization": f"token {tok}", "Accept": "application/json"},
        method="GET",
    )
    try:
        with opener.open(req, timeout=5.0) as resp:
            if getattr(resp, "status", 200) == 200:
                data = json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
                users = {str(u).strip() for u in (data.get("usernames") or []) if str(u).strip()}
                with _KEEP_ALIVE_CACHE_LOCK:
                    _KEEP_ALIVE_CACHE["ts"] = time.monotonic()
                    _KEEP_ALIVE_CACHE["users"] = set(users)
                    _KEEP_ALIVE_CACHE["loaded"] = True
                return True, users
    except Exception:
        pass
    with _KEEP_ALIVE_CACHE_LOCK:
        if _KEEP_ALIVE_CACHE["loaded"] and (time.monotonic() - float(_KEEP_ALIVE_CACHE["ts"] or 0.0)) <= max_stale_sec:
            return True, set(_KEEP_ALIVE_CACHE["users"])
    return False, set()


def _fetch_keep_alive_users_set() -> set[str]:
    ok, users = _fetch_keep_alive_users_checked()
    return users if ok else set()


def _parse_iso_epoch(raw_ts: str | None) -> float | None:
    s = str(raw_ts or "").strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def _wait_tcp_ready(target_url: str, timeout_sec: float | None = None) -> bool:
    parsed = urllib.parse.urlparse(target_url)
    host = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if not host:
        return False
    wait_s = _pause_state.wake_proxy_tcp_ready_sec() if timeout_sec is None else timeout_sec
    deadline = time.monotonic() + max(0.1, wait_s)
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.4):
                return True
        except OSError:
            time.sleep(0.03)
    return False


def _default_route_data(username: str, route_obj: dict | None = None) -> dict:
    out = {}
    if isinstance(route_obj, dict):
        for k, v in route_obj.items():
            if k not in ("target", "last_activity"):
                out[k] = v
    out.setdefault("user", username)
    out.setdefault("server_name", "")
    out.setdefault("jupyterhub", True)
    return out


def _pause_user_instance(username: str, *, reason: str = "idle") -> tuple[int, dict]:
    """冻结指定用户运行中实例容器（0% CPU）：先切 CHP 唤醒路由再 pause 容器，任意异常完整回滚，彻底消除 504 窗口。"""
    uname = str(username or "").strip()
    if uname in (".", "..") or not _USERNAME_RE.fullmatch(uname):
        return 400, {"error": "非法用户名格式"}
    wake_target = _wake_target_url()
    reclaim_cid = ""
    with _get_user_pause_lock(uname):
        existing = _load_paused_map().get(uname)
        cname = f"dsh-web-{uname}"
        node_label, ctr = _find_instance_container(cname)
        if ctr is None:
            _remove_paused_user(uname)
            return 404, {"error": f"实例容器不存在: {cname}"}
        state_written = False
        chp_switched = False
        paused_by_us = False
        routespec = ""
        orig_target = ""
        route_data: dict = {}
        try:
            st = (getattr(ctr, "attrs", None) or {}).get("State") or {}
            is_paused = bool(st.get("Paused")) or getattr(ctr, "status", "") == "paused"
            is_running = bool(st.get("Running")) or getattr(ctr, "status", "") in ("running", "paused")
            if not is_running:
                return 409, {"error": f"实例容器未处于运行态: {cname}"}

            routespec, route_obj = _find_user_chp_route(uname)
            orig_target = str(route_obj.get("target") or "").strip().rstrip("/")
            if not orig_target or _is_self_proxy_target(orig_target):
                orig_target = str((existing or {}).get("orig_target") or "").strip().rstrip("/")
            if not orig_target or _is_self_proxy_target(orig_target):
                orig_target = _resolve_container_http_target(ctr, node_label or "")
            if not orig_target or _is_self_proxy_target(orig_target):
                return 409, {"error": f"无法解析实例上游直连目标，放弃冻结以保障连通性: {cname}"}

            if is_paused and existing and str(existing.get("orig_target") or "").rstrip("/") == orig_target:
                return 200, {"ok": True, "username": uname, "already_paused": True, "orig_target": orig_target}

            route_data = _default_route_data(uname, route_obj)
            entry = {
                "username": uname,
                "paused_at": time.time(),
                "orig_target": orig_target,
                "routespec": routespec,
                "route_data": route_data,
                "node": node_label or "local",
                "container": cname,
                "reason": reason,
            }
            # 1. 先落盘状态并把 CHP 切至唤醒代理（此时仍持有每用户锁，若有首包进来会在锁上排队等待）
            _set_paused_user(uname, entry)
            state_written = True
            chp_ok = _chp_set_route(routespec, wake_target, route_data)
            if not chp_ok:
                _remove_paused_user(uname)
                return 502, {"error": f"切换 CHP 唤醒路由失败，放弃冻结: {cname}"}
            chp_switched = True

            # 2. 再冻结容器（0 毫秒 504 窗口！）
            if not is_paused:
                ctr.pause()
                paused_by_us = True

            if (node_label or "local") == "local":
                reclaim_cid = str(getattr(ctr, "id", "") or "")

            _clear_recent_unpaused_target(uname)
            _post_platform_audit_async(
                "instance_pause",
                uname,
                "instance",
                {"reason": reason, "node": node_label or "local"},
            )
            print(
                f"[guardian] 弹性冻结实例 {cname} (node={node_label or 'local'}, reason={reason})",
                flush=True,
            )
        except Exception as exc:
            if paused_by_us:
                try:
                    ctr.unpause()
                except Exception:
                    pass
            if state_written:
                _remove_paused_user(uname)
            if chp_switched and routespec and orig_target:
                try:
                    _chp_set_route(routespec, orig_target, route_data)
                except Exception:
                    pass
            return 500, {"error": f"冻结实例失败（已完整回滚）: {exc}"}
        finally:
            _close_docker_client(getattr(ctr, "client", None))

    # 3. 释放每用户锁后再异步尽力执行 cgroup v2 memory.reclaim，绝不阻塞唤醒首包
    if reclaim_cid and _pause_memory_reclaim_enabled():
        threading.Thread(
            target=_best_effort_cgroup_memory_reclaim,
            args=(reclaim_cid,),
            name=f"dsh-reclaim-{uname[:16]}",
            daemon=True,
        ).start()
    return 200, {
        "ok": True,
        "username": uname,
        "paused": True,
        "orig_target": orig_target,
        "node": node_label or "local",
    }


def _unpause_user_instance(username: str, *, reason: str = "traffic") -> tuple[int, dict]:
    """<1s 解冻指定用户实例容器、恢复 CHP 直连路由并刷新 Hub 活跃时间（同用户并发请求自动锁合并）。"""
    uname = str(username or "").strip()
    if uname in (".", "..") or not _USERNAME_RE.fullmatch(uname):
        return 400, {"error": "非法用户名格式"}
    t0 = time.monotonic()
    with _get_user_pause_lock(uname):
        entry = _load_paused_map().get(uname)
        if entry is None:
            cached_t = _get_recent_unpaused_target(uname)
            if cached_t and not _is_self_proxy_target(cached_t):
                return 200, {
                    "ok": True,
                    "username": uname,
                    "unpaused": False,
                    "target": cached_t,
                    "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 1),
                }
        cname = f"dsh-web-{uname}"
        node_label, ctr = _find_instance_container(cname)
        if ctr is None:
            _remove_paused_user(uname)
            return 404, {"error": f"实例容器不存在: {cname}"}
        try:
            st = (getattr(ctr, "attrs", None) or {}).get("State") or {}
            is_paused = bool(st.get("Paused")) or getattr(ctr, "status", "") == "paused"
            if is_paused:
                try:
                    ctr.unpause()
                except Exception as exc:
                    if "not paused" not in str(exc).lower():
                        raise
            orig_target = str((entry or {}).get("orig_target") or "").strip().rstrip("/")
            if not orig_target or _is_self_proxy_target(orig_target):
                orig_target = _resolve_container_http_target(ctr, node_label or "")
            routespec = str((entry or {}).get("routespec") or f"/user/{urllib.parse.quote(uname, safe='')}/")
            route_data = _default_route_data(uname, (entry or {}).get("route_data"))

            was_paused = bool(is_paused or entry is not None)
            _remove_paused_user(uname)
            if orig_target and not _is_self_proxy_target(orig_target):
                _set_recent_unpaused_target(uname, orig_target)
                # 仅当容器确实曾冻结/处于唤醒代理态时才写回 CHP，绝不覆写正常在线实例的 CHP 元数据
                if was_paused:
                    _chp_set_route(routespec, orig_target, route_data)
                    _wait_tcp_ready(orig_target)

            elapsed_ms = round((time.monotonic() - t0) * 1000.0, 1)
            if was_paused:
                _bump_hub_activity_async(uname)
                _post_platform_audit_async(
                    "instance_unpause",
                    uname,
                    "instance",
                    {"reason": reason, "elapsed_ms": elapsed_ms, "node": node_label or "local"},
                )
                print(
                    f"[guardian] 秒级解冻实例 {cname} (reason={reason}, elapsed={elapsed_ms}ms)",
                    flush=True,
                )
            return 200, {
                "ok": True,
                "username": uname,
                "unpaused": was_paused,
                "target": orig_target,
                "elapsed_ms": elapsed_ms,
            }
        except Exception as exc:
            return 500, {"error": f"解冻实例失败: {exc}"}
        finally:
            _close_docker_client(getattr(ctr, "client", None))


def _ensure_user_unpaused_for_proxy(username: str) -> tuple[str, str]:
    """供透明唤醒代理调用：同用户并发首包合并解冻并返回直连目标 URL。"""
    uname = str(username or "").strip()
    if uname in _load_paused_map():
        code, obj = _unpause_user_instance(uname, reason="traffic")
        tgt = str(obj.get("target") or "").rstrip("/")
        if code == 200 and tgt and not _is_self_proxy_target(tgt):
            return tgt, ""
        return "", str(obj.get("error") or "解冻失败")
    cached = _get_recent_unpaused_target(uname)
    if cached and not _is_self_proxy_target(cached):
        return cached, ""
    code, obj = _unpause_user_instance(uname, reason="traffic_fallback")
    tgt = str(obj.get("target") or "").rstrip("/")
    if code == 200 and tgt and not _is_self_proxy_target(tgt):
        return tgt, ""
    return "", str(obj.get("error") or "未找到目标实例")


def _evict_single_paused_user(username: str, *, reason: str = "memory_pressure") -> bool:
    """优雅淘汰单个已冻结用户：先 unpause 再清状态与调 Hub DELETE，unpause 失败时绝不删记录以免制造 504。"""
    u = str(username or "").strip()
    if not u:
        return False
    with _get_user_pause_lock(u):
        _, ctr = _find_instance_container(f"dsh-web-{u}")
        if ctr is not None:
            try:
                st = (getattr(ctr, "attrs", None) or {}).get("State") or {}
                if bool(st.get("Paused")) or getattr(ctr, "status", "") == "paused":
                    ctr.unpause()
            except Exception as exc:
                if "not paused" not in str(exc).lower():
                    print(f"[guardian] 淘汰前解冻 {u} 失败，保留冻结态等待重试: {exc}", flush=True)
                    return False
            finally:
                _close_docker_client(getattr(ctr, "client", None))
        _remove_paused_user(u)
        _clear_recent_unpaused_target(u)
    q_u = urllib.parse.quote(u, safe="")
    code = _hub_delete(f"/users/{q_u}/server")
    if code in (200, 202, 204, 404):
        print(f"[guardian] 内存/并发水位 LRU 淘汰已冻结实例 {u} (reason={reason}) -> Hub HTTP {code}", flush=True)
        return True
    return False


def _evict_lru_paused(
    *,
    count: int = 1,
    worker_filter: str = "",
    only_if_low_memory: bool = False,
    reason: str = "memory_pressure",
    keep_alive_override: set[str] | None = None,
    protected_users: set[str] | None = None,
) -> tuple[int, dict]:
    """按最久冻结顺序（LRU）优雅淘汰非保活已冻结实例（平台不可达且无新鲜保活缓存时 Fail-Closed 跳过）。"""
    paused_map = _load_paused_map()
    if not paused_map:
        return 200, {"ok": True, "evicted": [], "skipped": "no_paused"}

    min_free_pct = _pause_min_free_mem_pct()
    target_workers: set[str] = {worker_filter} if worker_filter else set()
    if only_if_low_memory:
        remote_mode = bool(parse_worker_docker_hosts())
        if not remote_mode:
            hm = _host_memory_summary()
            ap = hm.get("available_pct")
            if isinstance(ap, (int, float)) and ap >= min_free_pct:
                return 200, {"ok": True, "evicted": [], "skipped": "memory_ok", "available_pct": ap}
        else:
            # 逐台 Worker 独立核查内存水位，不传入 prewarm 上限，防止某台 Worker 濒临 OOM 被总池掩盖
            _, cap_info = _worker_capacity_ok(min_free_mem_pct=min_free_pct, max_per_worker=0)
            low_nodes = set()
            for w in cap_info.get("workers") or []:
                if not isinstance(w, dict) or not w.get("reachable"):
                    continue
                w_tot = w.get("mem_total_mb") or 0
                w_av = w.get("mem_available_mb")
                if w_tot > 0 and isinstance(w_av, (int, float)) and (w_av / w_tot * 100.0) < min_free_pct:
                    if w.get("node"):
                        low_nodes.add(str(w["node"]))
            if worker_filter:
                low_nodes &= {worker_filter}
            if not low_nodes:
                return 200, {"ok": True, "evicted": [], "skipped": "memory_ok"}
            target_workers = low_nodes

    if keep_alive_override is not None:
        keep_alive = set(keep_alive_override)
    else:
        ka_ok, keep_alive = _fetch_keep_alive_users_checked()
        if not ka_ok:
            return 200, {"ok": True, "evicted": [], "skipped": "keep_alive_unavailable"}

    prot = set(protected_users or ())
    candidates: list[tuple[float, str, dict]] = []
    for u, meta in paused_map.items():
        if not isinstance(meta, dict) or u in keep_alive or u in prot:
            continue
        if target_workers and str(meta.get("node") or "") not in target_workers:
            continue
        candidates.append((float(meta.get("paused_at") or 0.0), u, meta))
    candidates.sort(key=lambda t: (t[0], t[1]))

    evicted: list[str] = []
    for _, u, _ in candidates[: max(1, int(count))]:
        if _evict_single_paused_user(u, reason=reason):
            evicted.append(u)
    return 200, {"ok": True, "evicted": evicted, "reason": reason}


def _reconcile_paused_on_startup() -> dict:
    """Hub 重启后核对实际容器冻结状态：禁用冻结池时全量解冻防 504；启用时解冻孤儿并为有效记录补齐 CHP 唤醒路由。"""
    enabled = _is_pause_pool_enabled()
    tracked = _load_paused_map()
    unpaused_orphans: list[str] = []
    cleaned_stale: list[str] = []
    reasserted_routes: list[str] = []
    actual_paused: set[str] = set()
    wake_target = _wake_target_url()

    for _, cli in _worker_docker_clients():
        try:
            for c in cli.containers.list():
                nm = c.name or ""
                if not nm.startswith("dsh-web-") or (c.labels or {}).get("com.docker.compose.container-number"):
                    continue
                u = nm.removeprefix("dsh-web-")
                st = (getattr(c, "attrs", None) or {}).get("State") or {}
                if bool(st.get("Paused")) or getattr(c, "status", "") == "paused":
                    actual_paused.add(u)
                    if (not enabled) or (u not in tracked):
                        try:
                            c.unpause()
                            unpaused_orphans.append(u)
                            print(f"[guardian] 启动核对：自动解冻容器 {nm} (enabled={enabled})", flush=True)
                        except Exception:
                            pass
        except Exception:
            continue
        finally:
            _close_docker_client(cli)

    if not enabled:
        if tracked:
            _pause_state.clear_paused_map()
            cleaned_stale = list(tracked.keys())
        return {"unpaused_orphans": unpaused_orphans, "cleaned_stale": cleaned_stale, "reasserted_routes": []}

    for u, meta in list(tracked.items()):
        if u not in actual_paused:
            _remove_paused_user(u)
            cleaned_stale.append(u)
        elif isinstance(meta, dict):
            rspec = str(meta.get("routespec") or f"/user/{urllib.parse.quote(u, safe='')}/")
            rdata = _default_route_data(u, meta.get("route_data"))
            if _chp_set_route(rspec, wake_target, rdata):
                reasserted_routes.append(u)
    return {
        "unpaused_orphans": unpaused_orphans,
        "cleaned_stale": cleaned_stale,
        "reasserted_routes": reasserted_routes,
    }


def _list_hub_users_activity() -> list[dict] | None:
    """分页读取 Hub 用户实例运行态与最后活跃时间。"""
    out: list[dict] = []
    limit = 500
    offset = 0
    for _ in range(20):
        status, payload = _hub_get_json(f"/users?limit={limit}&offset={offset}")
        if status != 200 or payload is None:
            return None
        items = payload if isinstance(payload, list) else (payload.get("items") if isinstance(payload, dict) else [])
        if not isinstance(items, list):
            break
        for u in items:
            if isinstance(u, dict) and u.get("name"):
                out.append(u)
        if len(items) < limit:
            break
        offset += len(items)
    return out


def _pause_and_lru_once() -> dict:
    """单轮弹性冻结与内存水位 LRU 淘汰巡检（平台不可达时 Fail-Closed 绝不误冻/误杀保活或定时任务实例）。"""
    if not _is_pause_pool_enabled():
        unpaused_on_disable: list[str] = []
        for pu in list(_load_paused_map().keys()):
            code, _ = _unpause_user_instance(pu, reason="pause_disabled_in_ops")
            if code == 200:
                unpaused_on_disable.append(pu)
        return {"ok": True, "disabled": True, "paused": [], "evicted": [], "unpaused": unpaused_on_disable}

    users = _list_hub_users_activity()
    if users is None:
        return {"ok": False, "reason": "hub_unreachable", "paused": [], "evicted": []}

    ka_ok, keep_alive = _fetch_keep_alive_users_checked()
    if not ka_ok:
        return {"ok": False, "reason": "keep_alive_unavailable", "paused": [], "evicted": []}

    now_ts = time.time()
    idle_sec = _pause_idle_seconds()
    hard_stop_sec = _pause_hard_stop_seconds()
    max_paused = _pause_max_paused()
    min_free_pct = _pause_min_free_mem_pct()

    paused_map = _load_paused_map()
    chp_routes = _chp_get_routes()

    running_users: set[str] = set()
    pending_users: set[str] = set()
    for u in users:
        uname = str(u.get("name") or "").strip()
        srv = (u.get("servers") or {}).get("") or {}
        if srv.get("ready"):
            running_users.add(uname)
        if srv.get("pending"):
            pending_users.add(uname)

    # 若管理员刚为已冻结用户开启「常驻保活」，立即秒级解冻
    for pu in list(paused_map.keys()):
        if pu not in running_users:
            _remove_paused_user(pu)
            paused_map.pop(pu, None)
        elif pu in keep_alive:
            _unpause_user_instance(pu, reason="keep_alive")
            paused_map.pop(pu, None)

    # 避让即将执行或正在执行定时任务的实例；若定时计划不可达则本轮跳过新冻结（Fail-Closed）
    sched_plan = _fetch_schedule_plan(running_users - set(paused_map.keys()), pending_users)
    sched_ok = bool(sched_plan)
    protected_users = {
        str(x).strip()
        for x in (
            (sched_plan.get("protected_users") or [])
            + (sched_plan.get("wake_users") or [])
        )
        if str(x).strip()
    }

    newly_paused: list[str] = []
    if sched_ok:
        for u in users:
            uname = str(u.get("name") or "").strip()
            if (
                not uname
                or uname not in running_users
                or uname in pending_users
                or uname in paused_map
                or uname in keep_alive
                or uname in protected_users
            ):
                continue
            srv = (u.get("servers") or {}).get("") or {}
            candidates_ts: list[float] = []
            for raw_t in (srv.get("last_activity"), u.get("last_activity"), srv.get("started")):
                ep = _parse_iso_epoch(raw_t)
                if ep is not None:
                    candidates_ts.append(ep)
            _, r_obj = _find_user_chp_route(uname, chp_routes)
            chp_ep = _parse_iso_epoch(r_obj.get("last_activity"))
            if chp_ep is not None:
                candidates_ts.append(chp_ep)
            if not candidates_ts:
                continue
            latest_act = max(candidates_ts)
            if (now_ts - latest_act) >= idle_sec:
                code, _ = _pause_user_instance(uname, reason="idle")
                if code == 200:
                    newly_paused.append(uname)

    evicted: list[str] = []
    paused_map = _load_paused_map()

    # 1. 可选硬回收兜底时长（精确淘汰超时的具体用户，避让保活与定时保护）
    if hard_stop_sec > 0:
        for u, meta in list(paused_map.items()):
            if u in keep_alive or u in protected_users or not isinstance(meta, dict):
                continue
            if (now_ts - float(meta.get("paused_at") or now_ts)) >= hard_stop_sec:
                if _evict_single_paused_user(u, reason="hard_stop_timeout"):
                    evicted.append(u)

    # 2. 最大冻结数量上限（默认 0=不限，交由内存水位自动控制）
    paused_map = _load_paused_map()
    non_ka_paused = [u for u in paused_map if u not in keep_alive and u not in protected_users]
    if max_paused > 0 and len(non_ka_paused) > max_paused:
        excess = len(non_ka_paused) - max_paused
        _, res = _evict_lru_paused(
            count=excess,
            reason="max_paused_limit",
            keep_alive_override=keep_alive,
            protected_users=protected_users,
        )
        evicted.extend(res.get("evicted") or [])

    # 3. 宿主机 / 逐台 Worker 独立内存水位保护（低于 DSH_PAUSE_MIN_FREE_MEM_PCT 时按 LRU 淘汰）
    paused_map = _load_paused_map()
    if paused_map:
        remote_mode = bool(parse_worker_docker_hosts())
        if not remote_mode:
            hm = _host_memory_summary()
            ap = hm.get("available_pct")
            if isinstance(ap, (int, float)) and ap < min_free_pct:
                _, res = _evict_lru_paused(
                    count=2,
                    reason=f"host_mem_{ap:.1f}pct",
                    keep_alive_override=keep_alive,
                    protected_users=protected_users,
                )
                evicted.extend(res.get("evicted") or [])
        else:
            # 逐台检查各 Worker 实际内存占比，不受总池剩余槽位或 prewarm 配额干扰
            _, cap_info = _worker_capacity_ok(min_free_mem_pct=min_free_pct, max_per_worker=0)
            for w in cap_info.get("workers") or []:
                if not isinstance(w, dict) or not w.get("reachable"):
                    continue
                w_tot = w.get("mem_total_mb") or 0
                w_av = w.get("mem_available_mb")
                low_mem = (
                    w_tot > 0
                    and isinstance(w_av, (int, float))
                    and (w_av / w_tot * 100.0) < min_free_pct
                )
                if low_mem and w.get("node"):
                    _, res = _evict_lru_paused(
                        count=1,
                        worker_filter=str(w["node"]),
                        reason=f"worker_mem_{w['node']}",
                        keep_alive_override=keep_alive,
                        protected_users=protected_users,
                    )
                    evicted.extend(res.get("evicted") or [])

    return {"ok": True, "paused": newly_paused, "evicted": evicted}


def _pause_and_lru_loop(stop_event: threading.Event | None = None) -> None:
    """后台弹性容器冻结与内存水位保护循环（支持 /ops 在线热启停，关闭时自动解冻已冻结实例）。"""
    init_delay = _pause_state.pause_initial_delay_sec()
    if stop_event is not None:
        if stop_event.wait(init_delay):
            return
    else:
        time.sleep(init_delay)

    while stop_event is None or not stop_event.is_set():
        try:
            _pause_and_lru_once()
        except Exception as exc:
            print(f"[guardian] 弹性容器冻结池巡检异常: {exc}", flush=True)
        interval = _pause_poll_sec()
        if stop_event is not None:
            if stop_event.wait(interval):
                return
        else:
            time.sleep(interval)


def main():
    _reconcile_paused_on_startup()
    threading.Thread(target=_watch_events, daemon=True).start()
    threading.Thread(target=_auto_prewarm_loop, name="dsh-auto-prewarm", daemon=True).start()
    if _is_schedule_wake_enabled():
        threading.Thread(target=_schedule_wake_loop, name="dsh-schedule-wake", daemon=True).start()
    threading.Thread(target=_pause_and_lru_loop, name="dsh-pause-pool", daemon=True).start()
    print(f"[guardian] 启动：docker events + auto-prewarm + schedule-wake + pause-pool + /stats + /instances/run-task :{BIND[1]}", flush=True)
    ThreadingHTTPServer(BIND, Handler).serve_forever()


if __name__ == "__main__":
    main()
