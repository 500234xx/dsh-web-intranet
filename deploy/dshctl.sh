#!/usr/bin/env bash
# 渝电小信（dsh-web-intranet）五子栈解耦集群统一运维与平滑迁移脚本
set -euo pipefail

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${DEPLOY_DIR}/.." && pwd)"
PROJECT_NAME="${DSH_COMPOSE_PROJECT:-dsh-web}"
INTERNAL_NET="${DSH_INTERNAL_NETWORK:-dsh-web-internal}"
EGRESS_NET="${DSH_EGRESS_NETWORK:-dsh-web-egress}"

ORDERED_STACKS=("data" "mirrors" "llm" "worker" "core")

usage() {
  cat <<'EOF'
用法:
  ./dshctl.sh <command> [target] [options...]
  ./dshctl.sh rollout [--recycle-all|--keep-running] [--prewarm USER1,USER2] [--skip-worker] [--skip-core]
  ./dshctl.sh doctor
  ./dshctl.sh snapshot [--output FILE] [--format md|json] [--redact-ips] [--no-alerts]
  ./dshctl.sh preload <preload_dir> [--visibility assigned|public] [--dry-run]
  ./dshctl.sh backup-auto [backup_dir] [--keep N]
  ./dshctl.sh export <archive_path> [--db-url <url>] [--skip-volumes] [--exclude-media] [--keep <N>]
  ./dshctl.sh import <archive_path> [--db-url <url>] [--skip-volumes]

集群管理命令 (command):
  up           创建共享网络并启动指定子栈（all 按 data -> mirrors -> llm -> worker -> core 顺序拉起）
  down         停止并移除指定子栈容器（分栈操作保留跨栈共享网络与持久卷）
  restart      重启指定子栈服务
  status       查看指定子栈（默认 all）容器运行与健康状态
  logs         查看指定子栈（默认 all）日志（可附 -f --tail=100 等 compose 参数）
  build        构建指定子栈（默认 all）容器镜像
  rollout      一键滚动发版：重编实例镜像与 market-sync -> 更新 core 控制面 -> 自动优雅回收旧镜像在线用户容器 -> doctor 巡检
  doctor       7 项预检与运行期巡检（动态端口矩阵+K8s撞口 / 磁盘水位 / 内核 Landlock / TLS 证书 / 离线字体 / 主库 / 网关）
  snapshot     一键导出脱敏部署实况快照（零明文密钥、零员工隐私，合并宿主机与 /ops 运行态）
  preload      一键幂等装载离线预装目录（apps/*.tgz、skills/*.zip、mcps/*.json、presets/*.json、services/*.json）
  backup-auto  免媒体膨胀自动轮转逻辑备份（默认输出 ./backups，保留最新 7 份）

子栈目标 (target):
  all       全部五个子栈（默认）
  data      01-data        (platform-db 业务与组织审计主库)
  mirrors   02-mirrors     (pypi + verdaccio 三合一离线软件与插件源)
  llm       03-llm-gateway (litellm-db + model-gateway 唯一模型路由网关)
  core      04-core        (hub + platform + univer-collab + egress-proxy + mock-isc 核心控制面)
  worker    05-worker      (instance-image 实例镜像构建 + market-sync 能力发布)

版本平滑数据迁移命令:
  export <archive_path>   导出核心业务表 JSONL/SQL、持久卷与 SHA256 清单 (manifest.json)
  import <archive_path>   校验 SHA256 与路径安全后，跨版本自适应幂等恢复数据与持久卷

环境变量覆盖:
  DSH_ENV_FILE            指定环境配置文件路径（默认: deploy/.env）
EOF
}

resolve_python() {
  if [[ -x "${REPO_ROOT}/.venv/bin/python" ]]; then
    printf '%s\n' "${REPO_ROOT}/.venv/bin/python"
  elif command -v python3 >/dev/null 2>&1; then
    command -v python3
  else
    echo "[dshctl] 错误: 未找到 python3 运行环境" >&2
    exit 1
  fi
}

resolve_env_file() {
  local mode="${1:-strict}"
  local candidate="${DSH_ENV_FILE:-${DEPLOY_DIR}/.env}"
  if [[ -f "${candidate}" ]]; then
    printf '%s\n' "${candidate}"
    return 0
  fi
  if [[ "${mode}" == "readonly" && -f "${DEPLOY_DIR}/.env.example" ]]; then
    printf '%s\n' "${DEPLOY_DIR}/.env.example"
    return 0
  fi
  echo "[dshctl] 错误: 未找到环境配置文件 ${candidate}，请先执行: cp deploy/.env.example deploy/.env" >&2
  exit 1
}

stack_compose_file() {
  local target="$1"
  case "${target}" in
    data)    printf '%s\n' "${DEPLOY_DIR}/stacks/01-data/compose.yml" ;;
    mirrors) printf '%s\n' "${DEPLOY_DIR}/stacks/02-mirrors/compose.yml" ;;
    llm)     printf '%s\n' "${DEPLOY_DIR}/stacks/03-llm-gateway/compose.yml" ;;
    core)    printf '%s\n' "${DEPLOY_DIR}/stacks/04-core/compose.yml" ;;
    worker)  printf '%s\n' "${DEPLOY_DIR}/stacks/05-worker/compose.yml" ;;
    *)
      echo "[dshctl] 错误: 未知子栈目标 '${target}'（可选: all | data | mirrors | llm | core | worker）" >&2
      exit 2
      ;;
  esac
}

is_valid_target() {
  case "${1:-}" in
    all|data|mirrors|llm|core|worker) return 0 ;;
    *) return 1 ;;
  esac
}

ensure_networks() {
  if ! docker network inspect "${INTERNAL_NET}" >/dev/null 2>&1; then
    echo "==> 创建内部隔离共享网络 ${INTERNAL_NET}"
    docker network create \
      --driver bridge \
      --internal \
      --label "com.docker.compose.project=${PROJECT_NAME}" \
      --label "com.docker.compose.network=internal" \
      "${INTERNAL_NET}" >/dev/null
  fi
  if ! docker network inspect "${EGRESS_NET}" >/dev/null 2>&1; then
    echo "==> 创建受控出站共享网络 ${EGRESS_NET}"
    docker network create \
      --driver bridge \
      --label "com.docker.compose.project=${PROJECT_NAME}" \
      --label "com.docker.compose.network=egress" \
      "${EGRESS_NET}" >/dev/null
  fi
}

has_flag() {
  local needle="$1"
  shift
  local arg
  for arg in "$@"; do
    if [[ "${arg}" == "${needle}" ]]; then
      return 0
    fi
  done
  return 1
}

up_single_stack() {
  local target="$1"
  local env_file="$2"
  shift 2
  local compose_file
  compose_file="$(stack_compose_file "${target}")"

  local -a extra_flags=()
  if ! has_flag "--no-build" "$@" && ! has_flag "--build" "$@"; then
    if grep -qE '^[[:space:]]+build:' "${compose_file}" 2>/dev/null; then
      extra_flags+=("--build")
    fi
  fi

  echo "==> 启动子栈 [${target}] (${compose_file#"${REPO_ROOT}/"})"
  if [[ "${target}" == "worker" ]]; then
    # worker 栈包含一次性镜像构建与离线包同步任务（restart: "no"），前台等待执行成功退出
    docker compose -p "${PROJECT_NAME}" -f "${compose_file}" --env-file "${env_file}" \
      up "${extra_flags[@]+"${extra_flags[@]}"}" "$@"
  else
    if ! has_flag "-d" "$@" && ! has_flag "--detach" "$@"; then
      extra_flags+=("-d")
    fi
    if ! has_flag "--wait" "$@" && ! has_flag "--no-start" "$@"; then
      extra_flags+=("--wait")
    fi
    docker compose -p "${PROJECT_NAME}" -f "${compose_file}" --env-file "${env_file}" \
      up "${extra_flags[@]+"${extra_flags[@]}"}" "$@"
  fi
}

down_single_stack() {
  local target="$1"
  local env_file="$2"
  shift 2
  local compose_file
  compose_file="$(stack_compose_file "${target}")"
  echo "==> 停止子栈 [${target}]"
  docker compose -p "${PROJECT_NAME}" -f "${compose_file}" --env-file "${env_file}" stop "$@"
  docker compose -p "${PROJECT_NAME}" -f "${compose_file}" --env-file "${env_file}" rm -f "$@"
}

backup_auto_usage() {
  cat <<EOF
用法:
  ./dshctl.sh backup-auto [backup_dir] [--keep N]

参数说明:
  backup_dir   归档输出目录（默认: ./backups）
  --keep N     保留最新 N 份 dsh-backup-*.tar.gz 归档（默认: 7，自动启用 --exclude-media）

Crontab 每日凌晨 02:00 定时自动备份安装示例:
  (crontab -l 2>/dev/null; echo "0 2 * * * cd ${DEPLOY_DIR} && ./dshctl.sh backup-auto ${DEPLOY_DIR}/backups --keep 7 >> ${DEPLOY_DIR}/backups/backup-auto.log 2>&1") | crontab -
EOF
}

run_backup_auto() {
  local backup_dir="${DEPLOY_DIR}/backups"
  local dir_set=0
  local keep=7
  local -a passthrough=()

  while [[ $# -gt 0 ]]; do
    case "$1" in
      -h|--help)
        backup_auto_usage
        return 0
        ;;
      --keep)
        if [[ $# -lt 2 ]]; then
          echo "[dshctl] 错误: --keep 需要指定正整数参数" >&2
          return 2
        fi
        keep="$2"
        shift 2
        ;;
      --keep=*)
        keep="${1#--keep=}"
        shift
        ;;
      --*)
        passthrough+=("$1")
        if [[ $# -ge 2 && "${2}" != -* && "$1" == "--db-url" ]]; then
          passthrough+=("$2")
          shift 2
        else
          shift
        fi
        ;;
      *)
        if [[ "${dir_set}" -eq 0 ]]; then
          backup_dir="$1"
          dir_set=1
          shift
        else
          echo "[dshctl] 错误: 未知参数 '$1'" >&2
          backup_auto_usage >&2
          return 2
        fi
        ;;
    esac
  done

  if ! [[ "${keep}" =~ ^[1-9][0-9]*$ ]]; then
    echo "[dshctl] 错误: --keep 必须为 >= 1 的正整数（当前: ${keep}）" >&2
    return 2
  fi

  mkdir -p "${backup_dir}"
  local stamp
  stamp="$(date +%Y%m%d-%H%M%S)"
  local archive_file="${backup_dir%/}/dsh-backup-${stamp}.tar.gz"
  local py_bin
  py_bin="$(resolve_python)"

  echo "==> 执行自动轮转备份 -> ${archive_file} (exclude-media=true, keep=${keep})"
  "${py_bin}" "${DEPLOY_DIR}/migration-tool.py" export \
    --output "${archive_file}" \
    --exclude-media \
    --keep "${keep}" \
    "${passthrough[@]+"${passthrough[@]}"}"
}

run_doctor() {
  if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
    cat <<'EOF'
用法:
  ./dshctl.sh doctor

执行 7 项部署前预检与运行期健康巡检，逐项输出 [PASS] / [WARN] / [FAIL]:
  1) 端口区间 31081 与 32101-32499 监听及冲突检测
  2) 部署目录与 Docker Root 目录磁盘容量水位（>=80% 或 Docker 分区剩余 <20 GiB WARN, >=92% FAIL）
  3) 宿主机内核版本、Landlock LSM ABI 状态与 EulerOS 5.10 兼容开关提示
  4) TLS 证书有效期、DSH_PUBLIC_ORIGIN 与 ELB 协议匹配及 DSH_INSTANCE_HUB_API_URL 规范性
  5) deploy/fonts 离线公文字体数量核验（>=49 个 .ttf/.otf/.ttc 为 PASS）
  6) platform-db 主数据库容器与 pg_isready 探活（栈运行期）
  7) platform (/healthz)、model-gateway 及多节点 Worker (:32376) 连通性汇总
EOF
    return 0
  fi

  local py_bin
  py_bin="$(resolve_python)"
  local env_cand="${DSH_ENV_FILE:-${DEPLOY_DIR}/.env}"
  if [[ ! -f "${env_cand}" && -f "${DEPLOY_DIR}/.env.example" ]]; then
    env_cand="${DEPLOY_DIR}/.env.example"
  fi

  DEPLOY_DIR_ARG="${DEPLOY_DIR}" ENV_FILE_ARG="${env_cand}" PROJECT_NAME_ARG="${PROJECT_NAME}" "${py_bin}" - <<'PY'
from __future__ import annotations

import ctypes
import datetime as dt
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import ssl
import subprocess
import sys
import urllib.parse
import urllib.request

deploy_dir = Path(os.environ["DEPLOY_DIR_ARG"]).resolve()
env_file = Path(os.environ["ENV_FILE_ARG"])
project_name = os.environ.get("PROJECT_NAME_ARG", "dsh-web")

file_env: dict[str, str] = {}
if env_file.is_file():
    for raw_ln in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
        ln = raw_ln.strip()
        if not ln or ln.startswith("#") or "=" not in ln:
            continue
        k, v = ln.split("=", 1)
        file_env[k.strip()] = v.strip().strip('"').strip("'")


def cfg(key: str, default: str = "") -> str:
    return (os.environ.get(key) or file_env.get(key) or default).strip()


fail_count = 0


def emit(status: str, title: str, detail: str) -> None:
    global fail_count
    if status == "FAIL":
        fail_count += 1
    print(f"[{status}] {title}: {detail}")


# 采集运行中 Docker 容器与端口绑定映射
docker_ok = False
running_containers: dict[str, dict[str, str]] = {}
docker_bound_ports: set[int] = set()
try:
    ps_proc = subprocess.run(
        ["docker", "ps", "--format", "{{.Names}}\t{{.Status}}\t{{.Ports}}\t{{.Label \"com.docker.compose.service\"}}"],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    if ps_proc.returncode == 0:
        docker_ok = True
        for line in ps_proc.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) < 4:
                continue
            cname, cstatus, cports, csvc = parts[0].strip(), parts[1].strip(), parts[2].strip(), parts[3].strip()
            running_containers[cname] = {"status": cstatus, "ports": cports, "service": csvc}
            if cname.startswith(("dsh-", f"{project_name}-", f"{project_name}_")):
                for m in re.finditer(r":(\d+)->", cports):
                    docker_bound_ports.add(int(m.group(1)))
except Exception:
    docker_ok = False

# 1) Port matrix listener / conflict status (dynamically follows .env ports + supports IP:PORT bind syntax + scans CCE/K8s KUBE-NODEPORTS)
def parse_bind_port(raw: str, default_port: int, default_host: str = "127.0.0.1") -> tuple[str, int]:
    val = (raw or "").strip()
    if not val:
        return default_host, default_port
    if ":" in val:
        host_part, port_part = val.rsplit(":", 1)
        host_clean = host_part.strip().strip("[]")
        probe_host = "127.0.0.1" if host_clean in ("0.0.0.0", "::", "") else host_clean
        return probe_host, int(port_part.strip() or default_port)
    return default_host, int(val)


pf_bind = cfg("DSH_PLATFORM_BIND", "127.0.0.1") or "127.0.0.1"
gw_bind = cfg("DSH_LLM_GATEWAY_BIND", "127.0.0.1") or "127.0.0.1"
pf_default_host = "127.0.0.1" if pf_bind in ("0.0.0.0", "::", "") else pf_bind
gw_default_host = "127.0.0.1" if gw_bind in ("0.0.0.0", "::", "") else gw_bind

hub_probe_host, hub_port = parse_bind_port(cfg("DSH_PUBLIC_PORT", "") or cfg("DSH_HUB_PORT", "31081"), 31081)
hub_api_probe_host, hub_api_port = parse_bind_port(cfg("DSH_HUB_API_PORT", "32101"), 32101)
pf_probe_host, pf_port = parse_bind_port(cfg("DSH_PLATFORM_PORT", "") or cfg("DSH_PLATFORM_HOST_PORT", "32102"), 32102, pf_default_host)
egress_probe_host, egress_port = parse_bind_port(cfg("DSH_EGRESS_PORT", "32103"), 32103)
gw_probe_host, gw_port = parse_bind_port(cfg("DSH_LLM_GATEWAY_PORT", "") or cfg("DSH_GATEWAY_HOST_PORT", "32104"), 32104, gw_default_host)
worker_rng_raw = cfg("DSH_WORKER_PORT_RANGE", "32300-32499")
m_wrng = re.match(r"^(\d+)-(\d+)$", worker_rng_raw)
default_scan_lo = min(hub_api_port, pf_port, egress_port, gw_port)
default_scan_hi = int(m_wrng.group(2)) if m_wrng else max(default_scan_lo + 398, 32499)
range_raw = cfg("DSH_PORT_SCAN_RANGE", f"{default_scan_lo}-{default_scan_hi}")
m_rng = re.match(r"^(\d+)-(\d+)$", range_raw)
rng_lo, rng_hi = (int(m_rng.group(1)), int(m_rng.group(2))) if m_rng else (default_scan_lo, default_scan_hi)

port_probe_hosts: dict[int, str] = {
    hub_port: hub_probe_host,
    hub_api_port: hub_api_probe_host,
    pf_port: pf_probe_host,
    egress_port: egress_probe_host,
    gw_port: gw_probe_host,
}
conflicts: list[int] = []
active_own: list[int] = []
for p in sorted(port_probe_hosts.keys()):
    probe_ip = port_probe_hosts[p]
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.2)
        in_use = s.connect_ex((probe_ip, p)) == 0
        if not in_use and probe_ip != "127.0.0.1":
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s2:
                s2.settimeout(0.2)
                in_use = s2.connect_ex(("127.0.0.1", p)) == 0
    if in_use:
        if p in docker_bound_ports or any(c.startswith(("dsh-", f"{project_name}-")) for c in running_containers):
            active_own.append(p)
        else:
            conflicts.append(p)

# 额外扫描共享 CCE/K8s 节点 KUBE-NODEPORTS 是否抢占本平台配置端口
k8s_conflicts: list[int] = []
try:
    for ipt_bin in ("iptables-legacy", "iptables"):
        ipt_p = subprocess.run([ipt_bin, "-t", "nat", "-S"], capture_output=True, text=True, timeout=3, check=False)
        if ipt_p.returncode == 0 and ipt_p.stdout:
            k8s_ports = set()
            for raw_r in ipt_p.stdout.splitlines():
                if "KUBE-NODEPORTS" in raw_r:
                    for km in re.finditer(r"--dport\s+(\d+)", raw_r):
                        k8s_ports.add(int(km.group(1)))
            k8s_conflicts = sorted(p for p in port_probe_hosts.keys() if p in k8s_ports)
            break
except Exception:
    k8s_conflicts = []

if k8s_conflicts:
    emit("FAIL", f"端口矩阵检查 ({hub_port} & {rng_lo}-{rng_hi})", f"检测到同节点 K8s KUBE-NODEPORTS 抢占本平台端口 {k8s_conflicts}（建议将全段端口迁至 28xxx 避开 K8s 30000-32767）")
elif conflicts:
    emit("FAIL", f"端口矩阵检查 ({hub_port} & {rng_lo}-{rng_hi})", f"检测到非本集群进程占用关键端口 {conflicts}")
elif active_own:
    emit("PASS", f"端口矩阵检查 ({hub_port} & {rng_lo}-{rng_hi})", f"本集群服务正常监听端口 {active_own}，高端口池无外部及 K8s 冲突")
else:
    emit("PASS", f"端口矩阵检查 ({hub_port} & {rng_lo}-{rng_hi})", "目标端口区间全部空闲可用，无监听及 K8s 冲突")

# 2) Disk usage on deploy dir & Docker Root Dir (WARN >=80% or Docker Root free <20 GiB, FAIL >=92%)
disk_checks: list[tuple[str, Path, bool]] = [("部署目录", deploy_dir, False)]
docker_root_str = cfg("DSH_DOCTOR_DOCKER_ROOT", "")
if not docker_root_str and docker_ok:
    try:
        dr_proc = subprocess.run(
            ["docker", "info", "--format", "{{.DockerRootDir}}"],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )
        if dr_proc.returncode == 0 and dr_proc.stdout.strip():
            docker_root_str = dr_proc.stdout.strip()
    except Exception:
        docker_root_str = ""
docker_root_path = Path(docker_root_str or "/var/lib/docker")
if docker_root_path.exists():
    disk_checks.append((f"Docker目录({docker_root_path})", docker_root_path, True))
elif Path("/var/lib/docker").exists():
    disk_checks.append(("/var/lib/docker", Path("/var/lib/docker"), True))
worst_disk_level = "PASS"
disk_msgs: list[str] = []
for d_name, d_path, is_docker_root in disk_checks:
    try:
        du = shutil.disk_usage(d_path)
        pct = round((du.used / du.total) * 100.0, 1) if du.total > 0 else 0.0
        free_gb = round(du.free / (1024 ** 3), 1)
        total_gb = round(du.total / (1024 ** 3), 1)
        msg = f"{d_name} 已用 {pct}% (剩余 {free_gb} GiB / 总 {total_gb} GiB)"
        if is_docker_root and free_gb < 20.0:
            msg += " [剩余 <20 GiB，建议清理镜像或迁移 Docker data-root 至 /mnt/paas/docker]"
            if worst_disk_level != "FAIL":
                worst_disk_level = "WARN"
        disk_msgs.append(msg)
        if pct >= 92.0:
            worst_disk_level = "FAIL"
        elif pct >= 80.0 and worst_disk_level != "FAIL":
            worst_disk_level = "WARN"
    except OSError as exc:
        disk_msgs.append(f"{d_name} 读取失败 ({exc})")
emit(worst_disk_level, "磁盘容量水位", "；".join(disk_msgs))

# 3) Kernel version & Landlock LSM ABI status
sys_name = platform.system()
rel = platform.release()
allow_no_ll = cfg("DSH_ALLOW_NO_LANDLOCK", "0").lower() in ("1", "true", "yes", "on")
if sys_name == "Linux":
    lsm_path = Path("/sys/kernel/security/lsm")
    lsm_txt = lsm_path.read_text(encoding="utf-8", errors="replace").strip() if lsm_path.is_file() else ""
    abi_ver = -1
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        # __NR_landlock_create_ruleset = 444 on x86_64 / aarch64, LANDLOCK_CREATE_RULESET_VERSION = 1
        abi_ver = int(libc.syscall(444, None, 0, 1))
    except Exception:
        abi_ver = -1
    if "landlock" in lsm_txt or abi_ver >= 1:
        abi_note = f"ABI v{abi_ver}" if abi_ver >= 1 else "LSM=landlock"
        emit("PASS", "内核与 Landlock 沙箱", f"Linux {rel} ({abi_note} 已就绪)")
    elif allow_no_ll:
        emit("WARN", "内核与 Landlock 沙箱", f"Linux {rel}（无 Landlock LSM，已开启 DSH_ALLOW_NO_LANDLOCK=1 容器隔离兼容模式）")
    else:
        emit("WARN", "内核与 Landlock 沙箱", f"Linux {rel}（未检测到 Landlock LSM ABI；如为 EulerOS 5.10 请在 .env 配置 DSH_ALLOW_NO_LANDLOCK=1 或升级内核 >= 5.13）")
else:
    vm_kernel = ""
    if docker_ok:
        kp = subprocess.run(["docker", "info", "--format", "{{.KernelVersion}}"], capture_output=True, text=True, timeout=4, check=False)
        if kp.returncode == 0:
            vm_kernel = kp.stdout.strip()
    emit("PASS" if vm_kernel else "WARN", "内核与 Landlock 沙箱", f"开发宿主 {sys_name} {rel}" + (f"（Docker VM 内核 {vm_kernel}）" if vm_kernel else "（非 Linux 宿主，容器运行期检测 Landlock）"))

# 4) TLS certificate remaining validity days + DSH_PUBLIC_ORIGIN / ELB & DSH_INSTANCE_HUB_API_URL checks
tls_enable = cfg("DSH_TLS_ENABLE", "0").lower() in ("1", "true", "yes", "on")
public_origin = cfg("DSH_PUBLIC_ORIGIN", "")
inst_hub_api_url = cfg("DSH_INSTANCE_HUB_API_URL", "")
cert_env = cfg("DSH_TLS_CERT_FILE", "")
cert_cands = [
    deploy_dir / "tls" / "server.crt",
    deploy_dir / "tls" / "certs" / "server.crt",
]
if cert_env and not cert_env.startswith("/etc/dsh-tls"):
    cert_cands.insert(0, Path(cert_env))
cert_found = next((p for p in cert_cands if p.is_file()), None)
tls_level = "PASS"
tls_details: list[str] = []
if cert_found is not None:
    exp_dt = None
    decode_fn = getattr(getattr(ssl, "_ssl", None), "_test_decode_cert", None)
    if callable(decode_fn):
        try:
            info = decode_fn(str(cert_found)) or {}
            if info.get("notAfter"):
                exp_dt = dt.datetime.fromtimestamp(ssl.cert_time_to_seconds(info["notAfter"]), tz=dt.timezone.utc)
        except Exception:
            exp_dt = None
    if exp_dt is None:
        op = subprocess.run(["openssl", "x509", "-enddate", "-noout", "-in", str(cert_found)], capture_output=True, text=True, timeout=3, check=False)
        if op.returncode == 0 and "=" in op.stdout:
            exp_dt = dt.datetime.fromtimestamp(ssl.cert_time_to_seconds(op.stdout.split("=", 1)[1].strip()), tz=dt.timezone.utc)
    if exp_dt is None:
        tls_level = "WARN"
        tls_details.append(f"无法解析证书到期时间 ({cert_found})")
    else:
        rem_days = (exp_dt - dt.datetime.now(dt.timezone.utc)).total_seconds() / 86400.0
        if rem_days < 0:
            tls_level = "FAIL"
            tls_details.append(f"证书已过期 {abs(int(rem_days))} 天 ({cert_found})")
        elif rem_days < 30:
            tls_level = "WARN"
            tls_details.append(f"证书剩余 {int(rem_days)} 天 (<30 天，请尽快续签: {cert_found})")
        else:
            tls_details.append(f"证书有效，剩余 {int(rem_days)} 天 ({cert_found.relative_to(deploy_dir) if cert_found.is_relative_to(deploy_dir) else cert_found})")
elif tls_enable:
    tls_level = "FAIL"
    tls_details.append("已开启 DSH_TLS_ENABLE=1 但未找到 deploy/tls/server.crt，请先执行 bash deploy/tls/gen-intranet-cert.sh")
else:
    tls_details.append("当前未启用本地 TLS 证书（HTTP 模式或外部 ELB 卸载）")

orig_lower = public_origin.lower()
if tls_enable and orig_lower.startswith("http://"):
    if tls_level != "FAIL":
        tls_level = "WARN"
    tls_details.append(f"DSH_TLS_ENABLE=1 但 DSH_PUBLIC_ORIGIN={public_origin} 为 http://（如由 ELB 卸载 HTTPS 请设 DSH_TLS_ENABLE=0，否则请改为 https://）")
elif (not tls_enable) and orig_lower.startswith("https://"):
    tls_details.append("DSH_PUBLIC_ORIGIN 为 https:// 且本地 TLS 关闭（前置 ELB HTTPS 卸载模式，请确认 ELB 透传 X-Forwarded-Proto 与 WebSocket 升级）")

clean_hub_api = inst_hub_api_url.rstrip("/")
if clean_hub_api.lower().endswith(("/hub/api", "/hub")):
    if tls_level != "FAIL":
        tls_level = "WARN"
    tls_details.append(f"DSH_INSTANCE_HUB_API_URL={inst_hub_api_url} 含尾部 /hub/api 或 /hub（JupyterHub 会自动追加 /hub/api，建议改为纯源地址 http://<CORE_HOST_IP>:32101）")

emit(tls_level, "TLS 证书与入口协议检查", "；".join(tls_details))

# 5) 离线公文字体核验：优先检测 .env 中显式配置的 DSH_EXTRA_FONTS_DIR（如 NFS /data/fonts），再回退 deploy/fonts
extra_fonts_raw = cfg("DSH_EXTRA_FONTS_DIR", "").strip()
extra_fonts_dir = Path(extra_fonts_raw) if extra_fonts_raw else None
if extra_fonts_dir and not extra_fonts_dir.is_absolute():
    extra_fonts_dir = (deploy_dir / extra_fonts_dir).resolve()
local_fonts_dir = deploy_dir / "fonts"
if extra_fonts_dir and extra_fonts_dir.is_dir():
    fonts_dir = extra_fonts_dir
    fonts_label = f"离线字体库核验 ({extra_fonts_dir})"
else:
    fonts_dir = local_fonts_dir
    fonts_label = "离线字体库核验 (deploy/fonts)"
font_files = (
    [p for p in fonts_dir.rglob("*") if p.is_file() and p.suffix.lower() in (".ttf", ".otf", ".ttc")]
    if fonts_dir.is_dir()
    else []
)
min_fonts = int(cfg("DSH_MIN_FONT_COUNT", "49") or "49")
if extra_fonts_dir and not extra_fonts_dir.is_dir():
    emit(
        "WARN",
        f"离线字体库核验 ({extra_fonts_dir})",
        f"已配置 DSH_EXTRA_FONTS_DIR={extra_fonts_dir} 但宿主机目录不存在，已回退检查 deploy/fonts（当前 {len(font_files)} 个字体文件）",
    )
elif len(font_files) >= min_fonts:
    emit("PASS", fonts_label, f"已检测到 {len(font_files)} 个字体文件 (>={min_fonts})")
else:
    emit("WARN", fonts_label, f"当前检测到 {len(font_files)} 个 .ttf/.otf/.ttc 字体文件 (<{min_fonts}，建议补齐离线公文字体包或在 .env 配置 DSH_EXTRA_FONTS_DIR)")

# 6) platform-db PostgreSQL container health / pg_isready (if stack running)
db_ctr = next(
    (name for name, meta in running_containers.items() if meta["service"] == "platform-db" or "platform-db" in name),
    "",
)
if db_ctr:
    pg_proc = subprocess.run(
        ["docker", "exec", db_ctr, "pg_isready", "-U", "platform", "-d", "platform"],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    if pg_proc.returncode == 0:
        emit("PASS", "主数据库健康度 (platform-db)", f"容器 {db_ctr} 运行正常，pg_isready 探活通过")
    else:
        emit("FAIL", "主数据库健康度 (platform-db)", f"容器 {db_ctr} pg_isready 失败: {pg_proc.stderr.strip() or pg_proc.stdout.strip()}")
else:
    emit("WARN", "主数据库健康度 (platform-db)", "数据库子栈当前未运行（起栈后自动执行 pg_isready 实时核验）")

# 7) platform (/healthz) & model-gateway reachability (if stack running)
pf_ctr = next(
    (name for name, meta in running_containers.items() if meta["service"] == "platform" or name.endswith("-platform-1")),
    "",
)
gw_ctr = next(
    (name for name, meta in running_containers.items() if meta["service"] == "model-gateway" or "model-gateway" in name),
    "",
)


def probe_http(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=3) as resp:
            return int(getattr(resp, "status", 200)) < 500
    except Exception:
        return False


worker_hosts_raw: list[str] = []
for chunk in cfg("DSH_DOCKER_HOSTS", "").split(","):
    val = chunk.strip()
    if val and val not in worker_hosts_raw:
        worker_hosts_raw.append(val)
single_worker = cfg("DSH_DOCKER_HOST", "")
if single_worker and single_worker not in worker_hosts_raw:
    worker_hosts_raw.append(single_worker)

worker_summary = ""
worker_unreachable: list[str] = []
if worker_hosts_raw:
    worker_ok_list: list[str] = []
    for wh in worker_hosts_raw:
        parsed_wh = urllib.parse.urlparse(wh if "://" in wh else f"tcp://{wh}")
        w_host = parsed_wh.hostname or ""
        w_port = parsed_wh.port or 32376
        if not w_host:
            worker_unreachable.append(wh)
            continue
        label = f"{w_host}:{w_port}"
        try:
            with socket.create_connection((w_host, w_port), timeout=1.5):
                worker_ok_list.append(label)
        except OSError:
            worker_unreachable.append(label)
    parts_w = [f"Worker 池 {len(worker_ok_list)}/{len(worker_hosts_raw)} 可达"]
    if worker_ok_list:
        parts_w.append(f"可达: {', '.join(worker_ok_list)}")
    if worker_unreachable:
        parts_w.append(f"不可达: {', '.join(worker_unreachable)}")
    worker_summary = "；".join(parts_w)

conn_title = "控制面、模型网关与 Worker 池连通性" if worker_hosts_raw else "控制面与模型网关连通性"
if not pf_ctr and not gw_ctr:
    detail = "核心控制面与模型网关子栈当前未运行（起栈后自动探活）"
    if worker_summary:
        detail = f"{detail}；{worker_summary}"
    emit("WARN", conn_title, detail)
else:
    pf_ok = probe_http(f"http://{pf_probe_host}:{pf_port}/healthz")
    if not pf_ok and pf_ctr:
        p_exec = subprocess.run(
            ["docker", "exec", pf_ctr, "python3", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"],
            capture_output=True,
            timeout=5,
            check=False,
        )
        pf_ok = p_exec.returncode == 0

    gw_ok = probe_http(f"http://{gw_probe_host}:{gw_port}/health/liveliness")
    if not gw_ok and pf_ctr:
        g_exec = subprocess.run(
            ["docker", "exec", pf_ctr, "python3", "-c", "import urllib.request; urllib.request.urlopen('http://model-gateway:4000/health/liveliness', timeout=3)"],
            capture_output=True,
            timeout=5,
            check=False,
        )
        gw_ok = g_exec.returncode == 0

    if pf_ok and gw_ok:
        detail = f"platform({pf_probe_host}:{pf_port}/healthz) 与 model-gateway({gw_probe_host}:{gw_port}) 均响应正常"
        if worker_summary:
            detail = f"{detail}；{worker_summary}"
        emit("WARN" if worker_unreachable else "PASS", conn_title, detail)
    else:
        bad = []
        if not pf_ok:
            bad.append(f"platform(http://{pf_probe_host}:{pf_port}/healthz 不可达)")
        if not gw_ok:
            bad.append(f"model-gateway(http://{gw_probe_host}:{gw_port}/health/liveliness 不可达)")
        if worker_summary:
            bad.append(worker_summary)
        emit("FAIL", conn_title, "；".join(bad))

sys.exit(1 if fail_count > 0 else 0)
PY
}

run_rollout() {
  local recycle_mode="stale"
  local prewarm_users=""
  local skip_worker=0
  local skip_core=0
  local skip_doctor=0

  while [[ $# -gt 0 ]]; do
    case "$1" in
      -h|--help)
        cat <<'EOF'
用法:
  ./dshctl.sh rollout [options...]

一键确定性滚动升级流程（彻底根除发版后在线用户仍停留旧镜像容器的隐患）:
  1) 构建 worker 栈（instance-image 黄金 Profile 实例镜像 + market-sync 离线软件源同步）
  2) 构建并滚动更新 core 核心控制面（platform / doc-service / hub / univer-collab / egress-proxy）并等待健康就绪
  3) 经 Hub API 自动检测并优雅回收仍运行在旧实例镜像上的在线用户容器（保留全部个人数据卷零损失）
  4) 可选按名单预热拉起高频账号热实例，并执行 7 项 doctor 运行期健康巡检

选项:
  --recycle-all          强制优雅回收全部在线用户容器（适用于插件目录或黄金配置变更但镜像 ID 未变的场景）
  --keep-running         跳过在线用户容器回收（仅更新后台服务，不中断当前在线会话）
  --prewarm USER1,USER2  回收完成后立即通过 Hub API 后台预热指定账号列表
  --skip-worker          跳过 instance-image 构建与 market-sync（纯后端控制面快修时使用）
  --skip-core            跳过 core 控制面更新（仅更新实例镜像与插件包时使用）
  --skip-doctor          跳过末尾 doctor 7 项健康巡检
EOF
        return 0
        ;;
      --recycle-all)
        recycle_mode="all"
        shift
        ;;
      --keep-running)
        recycle_mode="none"
        shift
        ;;
      --prewarm)
        if [[ $# -lt 2 ]]; then
          echo "[dshctl] 错误: --prewarm 需要逗号分隔的账号列表（如 user1,user2）" >&2
          return 2
        fi
        prewarm_users="$2"
        shift 2
        ;;
      --prewarm=*)
        prewarm_users="${1#--prewarm=}"
        shift
        ;;
      --skip-worker)
        skip_worker=1
        shift
        ;;
      --skip-core)
        skip_core=1
        shift
        ;;
      --skip-doctor)
        skip_doctor=1
        shift
        ;;
      *)
        echo "[dshctl] 错误: rollout 未知选项 '$1'（执行 ./dshctl.sh rollout --help 查看用法）" >&2
        return 2
        ;;
    esac
  done

  local env_file
  env_file="$(resolve_env_file "strict")"
  ensure_networks

  if [[ "${skip_worker}" -eq 0 ]]; then
    echo "==> [rollout 1/4] 构建最新实例镜像并同步离线插件源 (worker)"
    up_single_stack "worker" "${env_file}"
  else
    echo "==> [rollout 1/4] 已跳过 worker 实例镜像构建 (--skip-worker)"
  fi

  if [[ "${skip_core}" -eq 0 ]]; then
    echo "==> [rollout 2/4] 滚动更新核心控制面并等待健康就绪 (core)"
    up_single_stack "core" "${env_file}"
  else
    echo "==> [rollout 2/4] 已跳过 core 控制面更新 (--skip-core)"
  fi

  if [[ "${recycle_mode}" != "none" || -n "${prewarm_users}" ]]; then
    echo "==> [rollout 3/4] 核对在线用户容器镜像一致性 (mode=${recycle_mode})"
    local hub_ctr
    hub_ctr="$(docker ps --filter "label=com.docker.compose.project=${PROJECT_NAME}" --filter "label=com.docker.compose.service=hub" --format '{{.Names}}' | head -n 1)"
    if [[ -z "${hub_ctr}" ]]; then
      echo "[dshctl] 错误: 未检测到运行中的 hub 容器，无法执行在线用户容器镜像核验与回收" >&2
      return 1
    else
      local inst_image_tag
      inst_image_tag="$(grep -E '^DSH_INSTANCE_IMAGE=' "${env_file}" 2>/dev/null | tail -n 1 | cut -d= -f2- | tr -d '"' | tr -d "'" || true)"
      inst_image_tag="${inst_image_tag:-${DSH_INSTANCE_IMAGE:-dsh-web-instance:0.3.0-rc.4}}"
      local control_img_id=""
      control_img_id="$(docker image inspect "${inst_image_tag}" --format '{{.Id}}' 2>/dev/null || true)"

      docker exec -i \
        -e DSH_ROLLOUT_RECYCLE_MODE="${recycle_mode}" \
        -e DSH_ROLLOUT_PREWARM="${prewarm_users}" \
        -e DSH_ROLLOUT_CONTROL_IMG_ID="${control_img_id}" \
        "${hub_ctr}" python3 - <<'PY'
from __future__ import annotations

import os
import sys
import time
import urllib.parse
import urllib.request
import docker

api_base = "http://127.0.0.1:8081/hub/api"
token = (os.environ.get("DSH_PLATFORM_API_TOKEN") or "").strip()
target_image_tag = (os.environ.get("DSH_INSTANCE_IMAGE") or "dsh-web-instance:0.3.0-rc.4").strip()
control_img_id = (os.environ.get("DSH_ROLLOUT_CONTROL_IMG_ID") or "").strip()
mode = (os.environ.get("DSH_ROLLOUT_RECYCLE_MODE") or "stale").strip()
prewarm_raw = (os.environ.get("DSH_ROLLOUT_PREWARM") or "").strip()

opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
errors: list[str] = []


def hub_req(method: str, path: str, body: bytes | None = None) -> tuple[int, str]:
    headers = {"Authorization": f"token {token}", "Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(api_base + path, data=body, method=method, headers=headers)
    try:
        with opener.open(req, timeout=30) as resp:
            return int(getattr(resp, "status", 200)), resp.read().decode("utf-8", errors="replace")
    except Exception as exc:
        return int(getattr(exc, "code", -1)), str(exc)


raw_hosts = [h.strip() for h in (os.environ.get("DSH_DOCKER_HOSTS") or "").split(",") if h.strip()]
single_host = (os.environ.get("DSH_DOCKER_HOST") or "").strip()
if single_host and single_host not in raw_hosts:
    raw_hosts.append(single_host)

clients: list[tuple[str, docker.DockerClient]] = []
if raw_hosts:
    for h in raw_hosts:
        try:
            clients.append((h, docker.DockerClient(base_url=h, timeout=10)))
        except Exception as exc:
            msg = f"无法连接 Worker Docker 节点 {h}: {exc}"
            print(f"  [FAIL] {msg}", file=sys.stderr)
            errors.append(msg)
else:
    clients.append(("local", docker.from_env(timeout=10)))

import re as _re

def _resolve_hub_username(ctr_obj, cname: str) -> str:
    labels = ctr_obj.labels or {}
    for lk in ("hub.jupyter.org/username", "dsh.username"):
        lv = str(labels.get(lk) or "").strip()
        if lv:
            return lv
    raw_u = cname.removeprefix("dsh-web-")
    # 兼容 JupyterHub escapism 规则（仅大写 -XX 十六进制转义，避免误改 dev-01 等合法小写连字符账号）
    try:
        return _re.sub(r"-([0-9A-F]{2})", lambda m: chr(int(m.group(1), 16)), raw_u)
    except Exception:
        return raw_u

def _unpause_if_paused(ctr_obj, cname: str) -> None:
    try:
        ctr_obj.reload()
    except Exception:
        pass
    attrs = getattr(ctr_obj, "attrs", None) or {}
    is_paused = bool(((attrs.get("State") or {}).get("Paused")) or getattr(ctr_obj, "status", "") == "paused")
    if is_paused:
        try:
            ctr_obj.unpause()
            print(f"  [recycle] 已唤醒暂停态旧容器 {cname} 以允许优雅停止")
        except Exception:
            pass

to_recycle: list[tuple[str, str, str, object, str]] = []
if mode != "none":
    for node_label, cli in clients:
        node_img_id = ""
        try:
            node_img_id = cli.images.get(target_image_tag).id or ""
        except Exception as exc:
            if raw_hosts:
                msg = f"Worker 节点 {node_label} 未找到目标实例镜像 {target_image_tag}: {exc}"
                print(f"  [FAIL] {msg}", file=sys.stderr)
                errors.append(msg)
        if raw_hosts and control_img_id and node_img_id and node_img_id != control_img_id:
            msg = (
                f"Worker 节点 {node_label} 上的 {target_image_tag} ({node_img_id[:19]}) "
                f"与主控最新构建镜像 ({control_img_id[:19]}) 不一致，请先向该 Worker 同步最新实例镜像"
            )
            print(f"  [FAIL] {msg}", file=sys.stderr)
            errors.append(msg)
        expected_img_id = control_img_id or node_img_id
        try:
            ctrs = cli.containers.list()
        except Exception as exc:
            msg = f"枚举节点 {node_label} 运行容器失败: {exc}"
            print(f"  [FAIL] {msg}", file=sys.stderr)
            errors.append(msg)
            continue
        for ctr in ctrs:
            cname = ctr.name or ""
            if not cname.startswith("dsh-web-"):
                continue
            if (ctr.labels or {}).get("com.docker.compose.container-number"):
                continue
            user = _resolve_hub_username(ctr, cname)
            ctr_attrs = getattr(ctr, "attrs", None) or {}
            ctr_img_id = str(ctr_attrs.get("ImageID") or ctr_attrs.get("Image") or "")
            if not ctr_img_id.startswith("sha256:"):
                try:
                    ctr_img_id = getattr(ctr.image, "id", "") or ctr_img_id
                except Exception:
                    pass
            if mode == "all" or (expected_img_id and ctr_img_id != expected_img_id):
                is_paused_ctr = bool(((ctr_attrs.get("State") or {}).get("Paused")) or getattr(ctr, "status", "") == "paused")
                state_tag = " [paused]" if is_paused_ctr else ""
                to_recycle.append((user, cname, node_label, ctr, f"{node_label}:{ctr_img_id[:19] or 'unknown'}{state_tag}"))

seen_cnames: set[str] = set()
recycled_entries: list[tuple[str, str, str, object]] = []
for user, cname, node_label, ctr_obj, reason in to_recycle:
    if cname in seen_cnames:
        continue
    seen_cnames.add(cname)
    _unpause_if_paused(ctr_obj, cname)
    q_u = urllib.parse.quote(user, safe="")
    code, detail = hub_req("DELETE", f"/users/{q_u}/server")
    print(f"  [recycle] 优雅停止旧容器 {cname} (user={user}, {reason}) -> Hub HTTP {code}")
    if code in (400, 404):
        # 孤儿容器、Hub 认为未运行(400)或用户名映射变化(404)：关闭重启策略后直接安全停止并移除，杜绝 RestartPolicy 自动复活
        try:
            ctr_obj.update(restart_policy={"Name": "no"})
        except Exception:
            pass
        try:
            _unpause_if_paused(ctr_obj, cname)
            ctr_obj.stop(timeout=10)
            ctr_obj.remove(force=True)
            print(f"  [recycle] Hub 状态 HTTP {code}，已禁用重启策略并直接清理旧容器 {cname}")
            recycled_entries.append((user, cname, node_label, ctr_obj))
        except Exception as exc:
            errors.append(f"直接清理孤儿容器 {cname} 失败: {exc}")
    elif code not in (200, 202, 204):
        errors.append(f"停止 {cname} 失败 (HTTP {code}: {detail[:160]})")
    else:
        recycled_entries.append((user, cname, node_label, ctr_obj))

if recycled_entries:
    deadline = time.time() + 25.0
    still_alive: list[tuple[str, str, object]] = []
    last_poll_err = ""
    while time.time() < deadline:
        still_alive = []
        alive_by_node: dict[str, set[str]] = {}
        for node_label, cli in clients:
            try:
                alive_by_node[node_label] = {c.name for c in cli.containers.list()}
            except Exception as exc:
                last_poll_err = f"轮询节点 {node_label} 容器退出状态失败: {exc}"
                alive_by_node[node_label] = {cname for _, cname, nl, _ in recycled_entries if nl == node_label}
        for u, cname, node_label, ctr_obj in recycled_entries:
            if cname in alive_by_node.get(node_label, set()):
                still_alive.append((u, cname, ctr_obj))
        if not still_alive:
            break
        time.sleep(1.0)
    if still_alive:
        # 兜底清理：若旧容器含 RestartPolicy 或处于 paused 导致 Hub stop 后仍存活，先唤醒并置 restart_policy=no 再停删
        final_stuck: list[str] = []
        for u, cname, ctr_obj in still_alive:
            try:
                ctr_obj.update(restart_policy={"Name": "no"})
            except Exception:
                pass
            try:
                _unpause_if_paused(ctr_obj, cname)
                ctr_obj.stop(timeout=10)
                ctr_obj.remove(force=True)
                print(f"  [recycle] 已兜底禁用重启策略并强制回收滞留旧容器 {cname}")
            except Exception as exc:
                final_stuck.append(f"{cname}({exc})")
        if final_stuck:
            msg = f"等待旧容器退出超时且兜底清理失败: {', '.join(final_stuck)}"
            if last_poll_err:
                msg = f"{msg}（最近轮询异常: {last_poll_err}）"
            print(f"  [FAIL] {msg}", file=sys.stderr)
            errors.append(msg)
        else:
            print(f"  [recycle] 已完成 {len(recycled_entries)} 个在线用户容器回收: {', '.join(u for u, _, _, _ in recycled_entries)}")
    else:
        print(f"  [recycle] 已完成 {len(recycled_entries)} 个在线用户容器优雅回收: {', '.join(u for u, _, _, _ in recycled_entries)}")
elif mode != "none" and not errors:
    print("  [recycle] 当前所有在线用户容器均已运行在最新实例镜像上，无需回收")

def hub_req_retry(method: str, path: str, body: bytes | None = None, attempts: int = 3) -> tuple[int, str]:
    code, detail = -1, ""
    for _ in range(max(1, attempts)):
        code, detail = hub_req(method, path, body)
        if code not in (-1, 502, 503, 504):
            return code, detail
        time.sleep(2)
    return code, detail


prewarm_list = [u.strip() for u in prewarm_raw.split(",") if u.strip()]
if prewarm_list:
    hub_ready = False
    for _ in range(15):
        c_info, _ = hub_req("GET", "/info")
        if c_info == 200:
            hub_ready = True
            break
        time.sleep(1.5)
    if not hub_ready:
        print("  [prewarm] 等待 Hub API 就绪超时，继续尝试触发预热", file=sys.stderr)
for u in prewarm_list:
    q_u = urllib.parse.quote(u, safe="")
    code, detail = hub_req_retry("POST", f"/users/{q_u}/server")
    if code == 404:
        c_create, d_create = hub_req_retry("POST", f"/users/{q_u}", b"{}")
        if c_create not in (200, 201, 409):
            errors.append(f"预热创建 Hub 用户 {u} 失败 (HTTP {c_create}: {d_create[:120]})")
            continue
        code, detail = hub_req_retry("POST", f"/users/{q_u}/server")
    print(f"  [prewarm] 触发热实例预热 {u} -> Hub HTTP {code}")
    if code not in (201, 202, 400):
        errors.append(f"预热用户 {u} 失败 (HTTP {code}: {detail[:160]})")

if errors:
    sys.exit(1)
PY
    fi
  else
    echo "==> [rollout 3/4] 已保留现有在线用户容器 (--keep-running)"
  fi

  if [[ "${skip_doctor}" -eq 0 ]]; then
    echo "==> [rollout 4/4] 执行 7 项运行期健康巡检 (doctor)"
    run_doctor
  else
    echo "==> [rollout 4/4] 已跳过 doctor 健康巡检 (--skip-doctor)"
  fi
}

main() {
  if [[ $# -eq 0 ]]; then
    usage
    exit 0
  fi

  local cmd="$1"
  shift

  case "${cmd}" in
    -h|--help|help)
      usage
      exit 0
      ;;
    doctor)
      run_doctor "$@"
      exit $?
      ;;
    rollout)
      run_rollout "$@"
      exit $?
      ;;
    snapshot)
      local py_bin
      py_bin="$(resolve_python)"
      local env_arg=""
      if [[ -n "${DSH_ENV_FILE:-}" ]]; then
        env_arg="${DSH_ENV_FILE}"
      elif [[ -f "${DEPLOY_DIR}/.env" ]]; then
        env_arg="${DEPLOY_DIR}/.env"
      fi
      if [[ -n "${env_arg}" ]]; then
        exec "${py_bin}" "${DEPLOY_DIR}/snapshot-tool.py" --env-file "${env_arg}" "$@"
      else
        exec "${py_bin}" "${DEPLOY_DIR}/snapshot-tool.py" "$@"
      fi
      ;;
    preload)
      if [[ $# -lt 1 || "${1}" == -* ]]; then
        echo "[dshctl] 错误: preload 需要指定预装目录路径，例如: ./dshctl.sh preload ../preload" >&2
        exit 2
      fi
      local preload_dir="$1"
      shift
      local py_bin
      py_bin="$(resolve_python)"
      local env_arg=""
      if [[ -n "${DSH_ENV_FILE:-}" ]]; then
        env_arg="${DSH_ENV_FILE}"
      elif [[ -f "${DEPLOY_DIR}/.env" ]]; then
        env_arg="${DEPLOY_DIR}/.env"
      fi
      if [[ -n "${env_arg}" ]]; then
        exec "${py_bin}" "${DEPLOY_DIR}/preload-tool.py" --dir "${preload_dir}" --env-file "${env_arg}" "$@"
      else
        exec "${py_bin}" "${DEPLOY_DIR}/preload-tool.py" --dir "${preload_dir}" "$@"
      fi
      ;;
    backup-auto)
      run_backup_auto "$@"
      exit $?
      ;;
    export)
      if [[ $# -lt 1 || "${1}" == -* ]]; then
        echo "[dshctl] 错误: export 需要指定输出归档路径，例如: ./dshctl.sh export ./backups/mig.tar.gz" >&2
        exit 2
      fi
      local archive_out="$1"
      shift
      local py_bin
      py_bin="$(resolve_python)"
      exec "${py_bin}" "${DEPLOY_DIR}/migration-tool.py" export --output "${archive_out}" "$@"
      ;;
    import)
      if [[ $# -lt 1 || "${1}" == -* ]]; then
        echo "[dshctl] 错误: import 需要指定输入归档路径，例如: ./dshctl.sh import ./backups/mig.tar.gz" >&2
        exit 2
      fi
      local archive_in="$1"
      shift
      local py_bin
      py_bin="$(resolve_python)"
      exec "${py_bin}" "${DEPLOY_DIR}/migration-tool.py" import --input "${archive_in}" "$@"
      ;;
    up|down|restart|status|logs|build)
      local target="all"
      if [[ $# -gt 0 && "${1}" != -* ]]; then
        if is_valid_target "$1"; then
          target="$1"
          shift
        else
          echo "[dshctl] 错误: 未知子栈目标 '$1'（可选: all | data | mirrors | llm | core | worker）" >&2
          exit 2
        fi
      fi

      local env_mode="strict"
      if [[ "${cmd}" == "status" || "${cmd}" == "logs" || "${cmd}" == "down" ]]; then
        env_mode="readonly"
      fi
      local env_file
      env_file="$(resolve_env_file "${env_mode}")"

      case "${cmd}" in
        up)
          ensure_networks
          if [[ "${target}" == "all" ]]; then
            local s
            for s in "${ORDERED_STACKS[@]}"; do
              up_single_stack "${s}" "${env_file}" "$@"
            done
          else
            up_single_stack "${target}" "${env_file}" "$@"
          fi
          ;;
        down)
          if [[ "${target}" == "all" ]]; then
            echo "==> 停止全部五个子栈"
            docker compose -p "${PROJECT_NAME}" -f "${DEPLOY_DIR}/docker-compose.yml" --env-file "${env_file}" down "$@"
          else
            down_single_stack "${target}" "${env_file}" "$@"
          fi
          ;;
        restart)
          if [[ "${target}" == "all" ]]; then
            local s
            for s in data mirrors llm core; do
              local cf
              cf="$(stack_compose_file "${s}")"
              echo "==> 重启子栈 [${s}]"
              docker compose -p "${PROJECT_NAME}" -f "${cf}" --env-file "${env_file}" restart "$@"
            done
          else
            local cf
            cf="$(stack_compose_file "${target}")"
            echo "==> 重启子栈 [${target}]"
            docker compose -p "${PROJECT_NAME}" -f "${cf}" --env-file "${env_file}" restart "$@"
          fi
          ;;
        status)
          if [[ "${target}" == "all" ]]; then
            docker compose -p "${PROJECT_NAME}" -f "${DEPLOY_DIR}/docker-compose.yml" --env-file "${env_file}" ps -a "$@"
          else
            local cf
            cf="$(stack_compose_file "${target}")"
            docker compose -p "${PROJECT_NAME}" -f "${cf}" --env-file "${env_file}" ps -a "$@"
          fi
          ;;
        logs)
          if [[ "${target}" == "all" ]]; then
            docker compose -p "${PROJECT_NAME}" -f "${DEPLOY_DIR}/docker-compose.yml" --env-file "${env_file}" logs "$@"
          else
            local cf
            cf="$(stack_compose_file "${target}")"
            docker compose -p "${PROJECT_NAME}" -f "${cf}" --env-file "${env_file}" logs "$@"
          fi
          ;;
        build)
          if [[ "${target}" == "all" ]]; then
            docker compose -p "${PROJECT_NAME}" -f "${DEPLOY_DIR}/docker-compose.yml" --env-file "${env_file}" build "$@"
          else
            local cf
            cf="$(stack_compose_file "${target}")"
            docker compose -p "${PROJECT_NAME}" -f "${cf}" --env-file "${env_file}" build "$@"
          fi
          ;;
      esac
      ;;
    *)
      echo "[dshctl] 错误: 未知命令 '${cmd}'" >&2
      usage >&2
      exit 2
      ;;
  esac
}

main "$@"
