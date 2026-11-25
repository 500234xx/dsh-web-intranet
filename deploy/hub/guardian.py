"""实例守护与实时容器资源采集器（hub 内托管 service）。

两件事：
1. 盯 docker die 事件：用户实例容器异常退出（非 0/143）时按指数退避
   重新 spawn；10 分钟内超过 5 次熔断，30 分钟后自动复位。
   正常停止（idle 回收、/ops 停实例、用户停）走 docker stop，
   退出码 0/143，不触发。
2. /stats HTTP 端点：并发采集运行中用户实例容器的实时 CPU / 内存 / PIDs 指标供 /ops 监测。
"""

import json
import os
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import docker

API = os.environ["JUPYTERHUB_API_URL"].rstrip("/")
TOKEN = os.environ["JUPYTERHUB_API_TOKEN"]
RUNNER_TOKEN = os.environ.get("DSH_PLATFORM_API_TOKEN", "")
BIND = ("0.0.0.0", 8091)
WINDOW = 600          # 熔断窗口（秒）
MAX_RESPAWN = 5       # 窗口内最多重拉次数
COOLDOWN = 1800       # 熔断后冷却
IGNORE_EXIT = {0, 143}  # 0=干净退出；143=SIGTERM（docker stop/idle 回收）

_attempts = {}   # user -> [ts, ...]
_circuit = {}    # user -> cooldown_until
_lock = threading.Lock()


def _hub_post(path):
    req = urllib.request.Request(
        API + path, method="POST",
        headers={"Authorization": f"token {TOKEN}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status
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


def _watch_events():
    cli = docker.from_env()
    while True:
        try:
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
                try:
                    code = int((ev.get("Actor") or {}).get("Attributes", {})
                               .get("exitCode", "0"))
                except ValueError:
                    code = 0
                if code in IGNORE_EXIT:
                    continue
                print(f"[guardian] {user} 实例异常退出 code={code}", flush=True)
                threading.Thread(target=_respawn, args=(user,),
                                 daemon=True).start()
        except Exception as exc:
            print(f"[guardian] docker events 断流，5s 重连: {exc}", flush=True)
            time.sleep(5)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _auth(self):
        return self.headers.get("Authorization") == f"Bearer {RUNNER_TOKEN}" \
            and RUNNER_TOKEN

    def do_GET(self):
        if self.path != "/stats":
            self.send_response(404); self.end_headers(); return
        if not self._auth():
            self.send_response(403); self.end_headers(); return
        data = json.dumps(self._stats()).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _stats(self):
        """并发采集运行中用户实例容器的实时 CPU/内存/PIDs（/ops 监测用）。"""
        from concurrent.futures import ThreadPoolExecutor

        cli = docker.from_env()
        targets = []
        try:
            for c in cli.containers.list():
                name = c.name or ""
                if not name.startswith("dsh-web-"):
                    continue
                if (c.labels or {}).get("com.docker.compose.container-number"):
                    continue
                targets.append((name.removeprefix("dsh-web-"), c))
        except Exception:
            return {"stats": {}}

        def _one(item):
            user, c = item
            try:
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
                cpu_pct = round((cpu_d / sys_d) * online * 100.0, 1) if sys_d > 0 and cpu_d > 0 else 0.0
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
                started = ((c.attrs or {}).get("State") or {}).get("StartedAt", "")[:19]
                return user, {
                    "cpu_pct": cpu_pct,
                    "mem_mb": mem_mb,
                    "mem_limit_mb": lim_mb,
                    "mem_pct": mem_pct,
                    "pids": int(pids),
                    "started_at": started,
                }
            except Exception:
                return user, {}

        out = {}
        if targets:
            with ThreadPoolExecutor(max_workers=min(8, len(targets))) as ex:
                for user, val in ex.map(_one, targets):
                    if val:
                        out[user] = val
        return {"stats": out}


def main():
    threading.Thread(target=_watch_events, daemon=True).start()
    print(f"[guardian] 启动：docker events + /stats :{BIND[1]}", flush=True)
    ThreadingHTTPServer(BIND, Handler).serve_forever()


if __name__ == "__main__":
    main()
