"""实例守护：崩溃自动重拉 + agent 执行器（hub 内托管 service）。

两件事：
1. 盯 docker die 事件：用户实例容器异常退出（非 0/143）时按指数退避
   重新 spawn；10 分钟内超过 5 次熔断，30 分钟后自动复位。
   正常停止（idle 回收、/ops 停实例、用户停）走 docker stop，
   退出码 0/143，不触发。
2. /run HTTP 端点：platform 调度器带令牌调进来，在指定用户实例容器里
   跑一次 `dsh --profile headless`。定时任务和 webhook 共用这条通道。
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
                # compose 基础设施（dsh-web-mock-llm-1 等）也叫这前缀，
                # 靠 compose 标签区分：hub 拉的用户实例没有这个标签
                if attrs.get("com.docker.compose.project"):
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

    def do_POST(self):
        if self.path != "/run":
            self.send_response(404); self.end_headers(); return
        if not self._auth():
            self.send_response(403); self.end_headers(); return
        try:
            body = json.loads(
                self.rfile.read(int(self.headers.get("Content-Length", 0))))
        except Exception:
            self.send_response(400); self.end_headers(); return
        user = str(body.get("username") or "")
        prompt = str(body.get("prompt") or "")
        timeout = min(int(body.get("timeout") or 600), 3600)
        if not user or not prompt:
            self.send_response(400); self.end_headers(); return
        result = self._run(user, prompt, timeout)
        data = json.dumps(result).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _run(self, user, prompt, timeout):
        name = f"dsh-web-{user}"
        cli = docker.from_env()
        try:
            c = cli.containers.get(name)
        except docker.errors.NotFound:
            return {"status": "no_instance"}
        if c.status != "running":
            return {"status": "not_running"}
        # --patch 带上实例启动时生成的 headless patch（含模型提供方），
        # 否则只读用户层 patch，默认模型是 UI 哨兵 user-choice → NO_ADAPTER
        cmd = ["dsh", "headless", "--patch", "/tmp/dsh-headless.patch.yml",
               prompt]
        box = {}

        def _exec():
            try:
                box["rc"], out = c.exec_run(
                    cmd, user="dsh", workdir="/home/dsh",
                    environment={"HOME": "/home/dsh"}, demux=False)
                box["text"] = (out or b"").decode("utf-8", "replace")
            except Exception as exc:
                box["error"] = str(exc)

        t = threading.Thread(target=_exec, daemon=True)
        t.start()
        t.join(timeout)
        if t.is_alive():
            # exec 流无法单独杀：标注超时返回，容器里进程会自然跑完
            return {"status": "timeout", "output": box.get("text", "")[-4000:]}
        if "error" in box:
            return {"status": "exec_error", "output": box["error"]}
        return {"status": "ok" if box["rc"] == 0 else f"exit_{box['rc']}",
                "output": box.get("text", "")[-4000:]}


def main():
    threading.Thread(target=_watch_events, daemon=True).start()
    print(f"[guardian] 启动：docker events + /run :{BIND[1]}", flush=True)
    ThreadingHTTPServer(BIND, Handler).serve_forever()


if __name__ == "__main__":
    main()
