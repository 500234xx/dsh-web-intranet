"""A9 容量检查：10 个实例同时在线，其中 6 个同时在对话。

流程：批量建 10 个用户 → 全部登录 → 并发拉起全部实例（测拉起耗时）
→ 模拟页面开着（周期取 /user/<u>/，和浏览器看门狗一样让 CHP 记活）
→ 前 6 个并发跑一轮 dsh headless 对话（假模型）→ 采集 docker stats。

规模可用环境变量调：A9_USERS（默认 10）、A9_CHATTERS（默认 6）、
A9_SPAWN_WORKERS（并发拉起数，默认 5）。默认规模按单实例空闲
~430MiB、8GiB Docker VM 的实测容量取的。

结果落在 /tmp/dsh-a9-report.json 供 docs/capacity.md 引用。
"""

import concurrent.futures as cf
import json
import os
import subprocess
import threading
import time
import uuid

import pytest  # noqa: F401
import requests

from test_a1_stack import (
    ADMIN, ADMIN_PW, ORIGIN, docker, login, open_dsh, stack, wait_spawned,  # noqa: F401
)
from test_a2_llm import _dsh_headless
from test_a4_admin import create_via_admin_page

USERS = int(os.environ.get("A9_USERS", "10"))
CHATTERS = int(os.environ.get("A9_CHATTERS", "6"))
SPAWN_WORKERS = int(os.environ.get("A9_SPAWN_WORKERS", "5"))
KEEPALIVE_INTERVAL = 10
PW = "e2e-cap-pw-1"
TAG = uuid.uuid4().hex[:4]
NAMES = [f"cap{TAG}u{i:02d}" for i in range(1, USERS + 1)]


def _spawn_one(name):
    s, _ = login(name, PW)
    t0 = time.time()
    wait_spawned(s, name, timeout=420)
    open_dsh(s, name, timeout=420)
    return name, s, time.time() - t0


def _keepalive(sessions, stop):
    """页面开着的等效行为：周期取 /user/<u>/ 让 CHP 记 last_activity。
    sessions 表在拉起阶段边拉边加，每轮取快照遍历。"""
    while not stop.is_set():
        for name, s in list(sessions.items()):
            try:
                s.get(f"{ORIGIN}/user/{name}/", timeout=10)
            except requests.RequestException:
                pass
        stop.wait(KEEPALIVE_INTERVAL)


def _stats():
    out = subprocess.run(
        ["docker", "stats", "--no-stream",
         "--format", "{{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}"],
        capture_output=True, text=True, check=True,
    ).stdout
    rows = {}
    for line in out.splitlines():
        name, mem, cpu = line.split("\t")
        rows[name] = {"mem": mem.split("/")[0].strip(), "cpu": cpu}
    return rows


@pytest.fixture(scope="module")
def capacity(stack):  # noqa: F811
    """建号 + 全量登录 + 并发拉起实例；测试后清掉这批实例和用户。"""
    sa, _ = login(ADMIN, ADMIN_PW)
    for name in NAMES:
        r = create_via_admin_page(sa, name, PW)
        assert r.status_code == 200, f"建号 {name} 失败: {r.status_code}"

    sessions, spawn_secs, failures = {}, {}, []
    # 拉起风暴可能拖过闲置回收窗：keepalive 从拉起阶段就开始，
    # 先起好的实例不会等全量就绪期间被回收
    ka_stop = threading.Event()
    ka = threading.Thread(
        target=_keepalive, args=(sessions, ka_stop), daemon=True)
    ka.start()
    with cf.ThreadPoolExecutor(max_workers=SPAWN_WORKERS) as pool:
        fut = {pool.submit(_spawn_one, n): n for n in NAMES}
        for f in cf.as_completed(fut):
            name = fut[f]
            try:
                name, s, secs = f.result()
            except Exception as e:
                failures.append(f"{name}: {e}")
            else:
                sessions[name], spawn_secs[name] = s, secs
    if failures:
        ka_stop.set()
        ka.join(timeout=5)
        raise AssertionError(f"拉起失败的实例: {failures}")

    yield {"sessions": sessions, "spawn_secs": spawn_secs,
           "_ka_stop": ka_stop}

    # 收尾：停保活、把容量测试的实例停掉，别占着内存
    ka_stop.set()
    ka.join(timeout=5)
    for name in sessions:
        subprocess.run(["docker", "rm", "-f", f"dsh-web-{name}"],
                       capture_output=True)


def test_capacity_online_and_chatting(capacity):
    sessions = capacity["sessions"]
    assert len(sessions) == USERS, f"在线实例数 {len(sessions)} != {USERS}"

    # 保活由 capacity 夹具在拉起阶段就挂着；这里只跑并发对话
    chatters = sorted(sessions)[:CHATTERS]
    t0 = time.time()
    chat_results = {}
    with cf.ThreadPoolExecutor(max_workers=CHATTERS) as pool:
        fut = {
            pool.submit(_dsh_headless, n, "用一句话打个招呼"): n
            for n in chatters
        }
        for f in cf.as_completed(fut):
            name = fut[f]
            try:
                r = f.result()
            except Exception as e:
                chat_results[name] = f"exception: {e}"
            else:
                chat_results[name] = (
                    "ok" if r.returncode == 0 and "假模型" in r.stdout
                    else f"rc={r.returncode} {r.stdout[-200:]} {r.stderr[-200:]}"
                )
    chat_secs = time.time() - t0

    stats = _stats()
    inst_stats = {n: stats.get(f"dsh-web-{n}") for n in sessions}
    report = {
        "users": USERS, "chatters": CHATTERS,
        "spawn_secs": capacity["spawn_secs"],
        "chat_secs": round(chat_secs, 1),
        "chat_results": chat_results,
        "instance_stats": inst_stats,
        "measured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    with open("/tmp/dsh-a9-report.json", "w") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    print("\n== A9 容量报告 ==")
    print(json.dumps(report, ensure_ascii=False, indent=2))

    bad = {n: v for n, v in chat_results.items() if v != "ok"}
    assert not bad, f"并发对话有失败: {bad}"
