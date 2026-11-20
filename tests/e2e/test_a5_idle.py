"""A5 端到端测试：空闲回收。

测试栈把回收时长缩到 60s、活动采样 15s（docker-compose.test.yml），
让"空闲回收"在测试时长内可见。DSH_IDLE_TIMEOUT <= 采样间隔时
hub 启动直接报错。任务在跑由实例里的 dsh-web-activity 插件上报
（fake-llm 用 SLEEP:<秒> 把模型响应拉慢，agent 停在 running）。
"""
import subprocess
import time
import uuid

import pytest  # noqa: F401
from test_a1_stack import (
    ADMIN,
    ADMIN_PW,
    ORIGIN,
    dsh_api,
    docker,
    login,
    open_dsh,
    stack,  # noqa: F401 — 复用同一个会话级栈 fixture
    wait_spawned,
)

INSTANCE = f"dsh-web-{ADMIN}"


def container_running():
    out = subprocess.run(
        ["docker", "ps", "--filter", f"name={INSTANCE}", "--format", "{{.Names}}"],
        capture_output=True, text=True,
    ).stdout.split()
    return INSTANCE in out


def wait_container(timeout=90, want=True):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if container_running() == want:
            return
        time.sleep(2)
    raise AssertionError(f"容器状态没变成 want={want}（{timeout}s 内）")


def test_idle_timeout_must_exceed_activity_interval():
    """DSH_IDLE_TIMEOUT 不大于采样间隔时，hub 启动报错并说明原因。"""
    bad = subprocess.run(
        ["docker", "run", "--rm",
         "-e", "DSH_PUBLIC_ORIGIN=http://127.0.0.1:8000",
         "-e", "DSH_ADMIN_USER=a",
         "-e", "DSH_ADMIN_PASSWORD=p",
         "-e", "DSH_INSTANCE_IMAGE=i",
         "-e", "DSH_INTERNAL_NETWORK=n",
         "-e", "DSH_LLM_GATEWAY_URL=http://x/v1",
         "-e", "DSH_PLATFORM_API_TOKEN=t",
         "-e", "DSH_SUPERVISION_API_TOKEN=t",
         "-e", "LITELLM_MASTER_KEY=k",
         "-e", "LLM_MODELS=[]",
         "-e", "DSH_IDLE_TIMEOUT=10",
         "-e", "DSH_ACTIVITY_INTERVAL=15",
         "dsh-web-hub:local"],
        capture_output=True, text=True, timeout=60,
    )
    assert bad.returncode != 0
    assert "DSH_IDLE_TIMEOUT" in bad.stderr + bad.stdout


def test_open_page_counts_as_active():
    """浏览器开着（哪怕不操作）就算活跃：持续请求 >3 倍回收时长不被收。"""
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    open_dsh(s, ADMIN)
    deadline = time.time() + 190          # >3 × 60s 回收时长
    while time.time() < deadline:
        r = dsh_api(s, ADMIN)             # 页面活着时的典型请求
        assert r.status_code == 200
        assert container_running(), "页面开着却被回收了"
        time.sleep(8)


def test_running_task_holds_then_culled_and_recovers():
    """任务在跑 + 浏览器关了：超回收时长仍在线；任务完后按时回收；
    重新进入自动恢复，任务产物（标记文件）还在。"""
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    open_dsh(s, ADMIN)
    # 关掉"浏览器"：不再发任何请求。同时起一个约 130s 的任务
    # （fake-llm 两轮各 SLEEP:60，期间 agent 一直 running）
    docker("exec", "-d", INSTANCE, "sh", "-c",
           'dsh headless --patch /tmp/dsh-admin.patch.yml '
           '"SLEEP:60 RUN:touch /home/dsh/a5-task-done" > /tmp/a5-task.log 2>&1')
    # 任务期间（~130s，远超 60s 回收时长）实例必须一直在
    for _ in range(10):
        time.sleep(10)
        assert container_running(), "任务在跑却被回收"
    # 任务结束后再过一个回收时长，实例被收（上限放宽到 150s 防抖动）
    wait_container(timeout=150, want=False)
    # 重新进入自动恢复，文件都在
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    open_dsh(s, ADMIN)
    out = docker("exec", INSTANCE, "ls", "/home/dsh/a5-task-done")
    assert "a5-task-done" in out


def test_no_page_no_task_culled():
    """没开页面也没任务：过回收时长后实例被收。"""
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    open_dsh(s, ADMIN)
    # 模拟关掉浏览器：就此不再访问；等到容器消失
    wait_container(timeout=150, want=False)
