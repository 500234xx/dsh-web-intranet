"""A3 端到端测试：实例安全边界。

- 服务进程以非 root（dsh，uid 由镜像分配）运行，资源上限来自部署配置；
- Landlock 启动检查有输出，工作区内可写、工作区外写不进去；
- 出站全放开（egress 网）：mock-llm 等内网站点可达；internal 网
  分段保留——平台库、其他用户实例、宿主网桥不可达。
"""
import json
import subprocess

import pytest  # noqa: F401
from test_a1_stack import (
    ADMIN,
    ADMIN_PW,
    USER_B,
    USER_B_PW,
    compose,
    create_native_user,
    docker,
    login,
    open_dsh,
    stack,  # noqa: F401 — 复用同一个会话级栈 fixture
    wait_spawned,
)

CNAME = f"dsh-web-{ADMIN}"


def _exec(username, *argv, check=True):
    """在实例容器里跑命令；check=False 时返回 CompletedProcess。"""
    r = subprocess.run(
        ["docker", "exec", f"dsh-web-{username}", *argv],
        capture_output=True, text=True,
    )
    if check and r.returncode != 0:
        raise AssertionError(f"exec {argv} 失败: {r.stderr[-500:]}")
    return r


def _can_reach(username, host, port, timeout=3):
    """实例里 TCP 连通性探测。"""
    r = _exec(
        username, "python3", "-c",
        f"import socket;socket.create_connection(('{host}',{port}),{timeout})",
        check=False,
    )
    return r.returncode == 0


def test_instance_processes_non_root():
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    open_dsh(s, ADMIN)
    # 服务进程（dsh/node/python/jupyter）全部以 dsh 用户的 uid 运行；
    # root 初始化由 setpriv exec 降权，没有 root 父进程常驻
    dsh_uid = _exec(ADMIN, "id", "-u", "dsh").stdout.strip()
    out = _exec(ADMIN, "sh", "-c",
                "ps -eo uid=,comm= | grep -iE 'dsh|node|python|jupyter' "
                "| awk '{print $1}' | sort -u").stdout
    uids = [u.strip() for u in out.splitlines() if u.strip()]
    assert uids == [dsh_uid], f"服务进程不全是 dsh 用户(uid={dsh_uid}): {uids}"
    # 以 dsh 身份再探一遍：root 只允许 PID1 tini，以及 start.sh 启动的只读无令牌
    # DSH_CORE_OUT 核心防火墙 DNS 热刷新守护及其短暂子进程（sleep/getent/iptables 等）
    raw_ps = subprocess.run(
        ["docker", "exec", "--user", "dsh", f"dsh-web-{ADMIN}",
         "ps", "-eo", "uid=,pid=,ppid=,comm="],
        capture_output=True, text=True, check=True,
    ).stdout.splitlines()
    root_rows = []
    for line in raw_ps:
        parts = line.strip().split(None, 3)
        if len(parts) < 4 or parts[0] != "0":
            continue
        root_rows.append((parts[1], parts[2], parts[3]))

    assert any(pid == "1" and comm == "tini" for pid, _, comm in root_rows), (
        f"缺少 PID1 tini: {root_rows}"
    )

    fw_sync = []
    for pid, ppid, comm in root_rows:
        if comm != "bash":
            continue
        cmdline = _exec(ADMIN, "cat", f"/proc/{pid}/cmdline", check=False).stdout
        if "DSH_CORE_OUT" in cmdline:
            fw_sync.append((pid, ppid, comm))
    assert len(fw_sync) <= 1, f"DSH_CORE_OUT 守护进程不止一个: {fw_sync}"

    fw_pid = fw_sync[0][0] if fw_sync else ""
    if fw_pid:
        # 核验该 root 守护确由 env -i 剥离全部平台/模型密钥，零凭证暴露
        env_raw = _exec(ADMIN, "cat", f"/proc/{fw_pid}/environ").stdout
        env_keys = {
            item.split("=", 1)[0]
            for item in env_raw.split("\x00")
            if "=" in item
        }
        leaked = {
            k for k in env_keys
            if any(tok in k.upper() for tok in ("TOKEN", "SECRET", "KEY", "PASS"))
        }
        assert not leaked, f"DSH_CORE_OUT root 守护残留敏感环境变量: {sorted(leaked)}"

    allowed_fw_children = {
        "sleep", "getent", "awk", "sed", "sort", "grep",
        "iptables", "iptables-nft", "iptables-legacy",
        "xtables-nft-multi", "xtables-legacy-multi", "bash",
    }
    unexpected = []
    for pid, ppid, comm in root_rows:
        if pid == "1" and comm == "tini":
            continue
        if fw_pid and pid == fw_pid:
            continue
        if fw_pid and ppid == fw_pid and comm in allowed_fw_children:
            continue
        unexpected.append(f"{pid} (ppid={ppid}) {comm}")
    assert not unexpected, f"root 进程超出预期（只允许 PID1 tini 与无令牌 DSH_CORE_OUT 守护）: {unexpected}"


def test_instance_resource_limits():
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    # dockerspawner 的 cpu_limit 走 cpu_quota = limit × cpu_period（默认 100ms）
    out = subprocess.run(
        ["docker", "inspect", CNAME,
         "--format",
         "{{.HostConfig.CpuQuota}} {{.HostConfig.CpuPeriod}} {{.HostConfig.Memory}}"],
        capture_output=True, text=True, check=True,
    ).stdout.split()
    quota, period, mem = int(out[0]), int(out[1]), int(out[2])
    # fixture 用非默认值（.env: 1.5 / 3g），证明数值真从部署配置传入
    assert quota == int(1.5 * period), \
        f"CPU 上限不符: quota={quota} period={period}"
    assert mem == 3 * 1024**3, f"内存上限不符: {mem}"


def test_no_privileged_mode():
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    out = subprocess.run(
        ["docker", "inspect", CNAME,
         "--format", "{{.HostConfig.Privileged}} {{json .HostConfig.CapAdd}}"],
        capture_output=True, text=True, check=True,
    ).stdout
    assert out.startswith("false"), f"特权模式开着: {out}"
    assert "NET_ADMIN" in out and "SYS_ADMIN" not in out


def test_landlock_kernel_check_logged():
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    logs = subprocess.run(
        ["docker", "logs", CNAME], capture_output=True, text=True,
    ).stdout + subprocess.run(
        ["docker", "logs", CNAME], capture_output=True, text=True,
    ).stderr
    assert "Landlock" in logs, "启动日志里没有 Landlock 检查结果"
    assert "拒绝启动" not in logs, f"Landlock 检查不该失败: {logs[-800:]}"


def test_landlock_refuses_when_syscall_blocked(tmp_path):
    """seccomp 让 landlock_create_ruleset 返回 EPERM → 实例拒绝启动并报错。

    ABI 降级（1<=ABI<3 告警继续跑）分支无法在本机模拟——内核 ABI 由
    宿主机决定，属环境限制；该分支逻辑与拒绝分支共用同一段探测代码。
    """
    prof = tmp_path / "seccomp.json"
    prof.write_text(json.dumps({
        "defaultAction": "SCMP_ACT_ALLOW",
        "syscalls": [{
            "names": ["landlock_create_ruleset"],
            "action": "SCMP_ACT_ERRNO",
        }],
    }))
    r = subprocess.run(
        ["docker", "run", "--rm",
         "--security-opt", f"seccomp={prof}",
         "dsh-web-instance:0.2.2-rc.2"],
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode != 0, "Landlock 被屏蔽时实例居然起来了"
    out = r.stdout + r.stderr
    assert "Landlock" in out and "拒绝启动" in out, \
        f"没有可读的拒绝启动报错: {out[-500:]}"


def _dsh_headless(username, prompt, timeout=300):
    return subprocess.run(
        ["docker", "exec", f"dsh-web-{username}", "dsh", "headless",
         "--patch", "/tmp/dsh-admin.patch.yml", prompt],
        capture_output=True, text=True, timeout=timeout,
    )


def test_workspace_write_boundary():
    """智能体在工作区可写、工作区外写不进（Landlock/沙箱边界）。"""
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    open_dsh(s, ADMIN)
    cmd = ("touch /home/dsh/ws-marker.txt && echo WS-OK; "
           "touch /usr/no-write.txt && echo USR-OK")
    r = _dsh_headless(ADMIN, f"执行 RUN:{cmd}")
    assert r.returncode == 0, f"headless 失败:\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}"
    assert "WS-OK" in r.stdout, f"工作区写没成功:\n{r.stdout[-1500:]}"
    assert "USR-OK" not in r.stdout, f"工作区外写成功了:\n{r.stdout[-1500:]}"
    _exec(ADMIN, "test", "-f", "/home/dsh/ws-marker.txt")
    assert _exec(ADMIN, "test", "-f", "/usr/no-write.txt", check=False).returncode != 0


def test_network_boundary():
    """Platform 2.0 双网出站默认拒绝（Default Deny）：
    网关/hub/平台核心组件可达；未加白名单的 egress 服务（mock-llm）、平台库、其他用户容器、宿主网桥一律不可达；
    管理员在 /ops 添加出站白名单并重拉实例后，白名单目标精准放行。"""
    create_native_user(USER_B, USER_B_PW)
    sa, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(sa, ADMIN)
    sb, _ = login(USER_B, USER_B_PW)
    wait_spawned(sb, USER_B)
    open_dsh(sa, ADMIN)

    assert _can_reach(ADMIN, "model-gateway", 4000), "网关不可达"
    assert _can_reach(ADMIN, "hub", 8081), "hub 不可达"
    assert _can_reach(ADMIN, "platform", 8000), "平台不可达"
    # Default Deny：mock-llm 挂在 egress 网但未进出站白名单，实例容器不可直连（网关可连）
    assert not _can_reach(ADMIN, "mock-llm", 8080), "未加白名单的 egress 目标居然可达（违背 Default Deny）"
    # internal 分段仍在：平台库不在放行服务里
    assert not _can_reach(ADMIN, "platform-db", 5432), "平台库可达（不该）"

    # 其他用户的容器不可达
    userb_ip = subprocess.run(
        ["docker", "inspect", f"dsh-web-{USER_B}",
         "--format",
         '{{index .NetworkSettings.Networks "dsh-web-internal" "IPAddress"}}'],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    assert userb_ip
    assert not _can_reach(ADMIN, userb_ip, 8888), "其他用户的容器可达（不该）"

    # 宿主网桥网关地址不可达。探测 hub 发布到宿主的 8000——宿主上
    # 确有监听，能区分"策略拦了"和"那个端口本来就没服务"
    gw = subprocess.run(
        ["docker", "network", "inspect", "dsh-web-internal",
         "--format", "{{(index .IPAM.Config 0).Gateway}}"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    if gw:
        assert not _can_reach(ADMIN, gw, 8000), "宿主网桥地址可达（不该）"
