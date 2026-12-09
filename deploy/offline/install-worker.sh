#!/usr/bin/env bash
# 渝电小信（dsh-web-intranet）节点 3~5 员工隔离容器计算节点（Worker）离线包 —— 一键部署 / 升级脚本
#
# 用法：
#   # 首次初始化 Worker 节点（加载实例镜像 + 建隔离网络 + 配置 :32376 受控监听与日志轮转 + 防火墙白名单）：
#   CONFIGURE_DAEMON=1 APPLY_FIREWALL=1 NODE_IP=<本节点内网IP> CONTROL_IP=<NODE1_IP> bash install.sh
#
#   # 已完成宿主机 :32376 初始化的节点，或日常升级工作台实例镜像：
#   bash install.sh
set -euo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${SCRIPT_DIR}"

IMAGE_TAR="${IMAGE_TAR:-dsh-web-images.tar.gz}"
IMAGES_LIST="${IMAGES_LIST:-images.txt}"
PROJECT_NAME="${PROJECT_NAME:-${DSH_COMPOSE_PROJECT:-dsh-web}}"
INTERNAL_NET="${INTERNAL_NET:-${DSH_INTERNAL_NETWORK:-${PROJECT_NAME}-internal}}"
EGRESS_NET="${EGRESS_NET:-${DSH_EGRESS_NETWORK:-${PROJECT_NAME}-egress}}"
USERS_DIR="${USERS_DIR:-/data/users}"
FONTS_DIR="${FONTS_DIR:-/data/fonts}"
WORKER_PORT="${WORKER_PORT:-32376}"
WORKER_PORT_RANGE="${WORKER_PORT_RANGE:-32300-32499}"

say() { printf '%s\n' "$*"; }
die() { printf '[失败] %s\n' "$*" >&2; exit 1; }

detect_host_ip() {
  local ip=""
  if command -v hostname >/dev/null 2>&1; then
    ip="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
  fi
  if [ -z "${ip}" ] && command -v ip >/dev/null 2>&1; then
    ip="$(ip -4 -o addr show scope global 2>/dev/null | awk '{split($4, a, "/"); if (a[1] !~ /^127\./) {print a[1]; exit}}' || true)"
  fi
  printf '%s' "${ip:-}"
}

file_sha256() {
  local target="$1"
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "${target}" | awk '{print tolower($1)}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "${target}" | awk '{print tolower($1)}'
  elif command -v openssl >/dev/null 2>&1; then
    openssl dgst -sha256 "${target}" | awk '{print tolower($NF)}'
  else
    printf ''
  fi
}

verify_checksum_if_listed() {
  local rel="$1"
  [ -f "${SCRIPT_DIR}/SHA256SUMS.txt" ] || return 0
  [ -f "${SCRIPT_DIR}/${rel}" ] || return 0
  local expected actual
  expected="$(awk -v r="${rel}" '$2 == r {print tolower($1); exit}' "${SCRIPT_DIR}/SHA256SUMS.txt" | tr -d '\r' || true)"
  [ -n "${expected}" ] || return 0
  actual="$(file_sha256 "${SCRIPT_DIR}/${rel}")"
  if [ -n "${actual}" ] && [ "${actual}" != "${expected}" ]; then
    die "离线包文件 ${rel} SHA256 校验失败（期望 ${expected}，实际 ${actual}）"
  fi
}

# ── 1. 内核 Landlock、NFS 挂载与 Docker 环境核验 ───────────────
say "==> [1/5] 检查 Worker 节点架构、Landlock LSM 沙箱与共享目录挂载"
docker version >/dev/null 2>&1 || die "docker 不可用，请确认已安装 Docker 且当前用户具备执行权限"
verify_checksum_if_listed "images.txt"

ARCH="$(uname -m 2>/dev/null || echo unknown)"
case "${ARCH}" in
  x86_64|amd64) ;;
  *) say "    [警告] 当前宿主机架构为 ${ARCH}，本离线镜像包为 linux/amd64 构建" ;;
esac

if [ "$(uname -s 2>/dev/null || echo unknown)" = "Linux" ]; then
  LANDLOCK_OK=0
  KERNEL_REL="$(uname -r 2>/dev/null || echo unknown)"
  KERNEL_LT_513=0
  if printf '%s' "${KERNEL_REL}" | grep -qE '^[0-9]+\.[0-9]+'; then
    K_MAJ="$(printf '%s' "${KERNEL_REL}" | awk -F. '{print $1}')"
    K_MIN="$(printf '%s' "${KERNEL_REL}" | awk -F. '{print $2}' | sed 's/[^0-9].*$//')"
    if [ "${K_MAJ:-0}" -lt 5 ] || { [ "${K_MAJ:-0}" -eq 5 ] && [ "${K_MIN:-0}" -lt 13 ]; }; then
      KERNEL_LT_513=1
    fi
  fi
  LSM_PATH="${LSM_FILE:-/sys/kernel/security/lsm}"
  if [ -f "${LSM_PATH}" ] && grep -qi 'landlock' "${LSM_PATH}" 2>/dev/null; then
    LANDLOCK_OK=1
  fi
  if command -v python3 >/dev/null 2>&1; then
    ABI_VER="$(python3 -c 'import ctypes; print(int(ctypes.CDLL(None, use_errno=True).syscall(444, None, 0, 1)))' 2>/dev/null || echo -1)"
    if [ "${ABI_VER:-0}" -ge 1 ] 2>/dev/null; then
      LANDLOCK_OK=1
      say "    内核 Landlock LSM 校验通过 (ABI v${ABI_VER})"
    fi
  fi
  if [ "${LANDLOCK_OK}" != "1" ] || [ "${KERNEL_LT_513}" = "1" ]; then
    if [ "${STRICT_LANDLOCK:-0}" = "1" ] && [ "${LANDLOCK_OK}" != "1" ]; then
      die "当前内核 ${KERNEL_REL} 未启用 Landlock LSM（需 Linux 5.13+ 且开启 lsm=landlock）"
    fi
    say "    [警告] 当前宿主机内核 ${KERNEL_REL} 低于 5.13 或 ${LSM_PATH} 未启用 Landlock（如华为云 EulerOS 5.10）"
    say "           请在主控节点 deploy/.env 中确认配置 DSH_ALLOW_NO_LANDLOCK=1，否则工作台实例启动将被硬门禁拦截"
  fi
fi

# 检查 Docker Root Dir 所在分区容量，防止 50G 根分区打满（推荐迁移至 /mnt/paas/docker）
check_docker_root_partition() {
  local docker_root="${DOCKER_ROOT_DIR_OVERRIDE:-$(docker info --format '{{.DockerRootDir}}' 2>/dev/null || true)}"
  docker_root="${docker_root:-/var/lib/docker}"
  local probe_dir="${docker_root}"
  while [ ! -e "${probe_dir}" ] && [ "${probe_dir}" != "/" ]; do
    probe_dir="$(dirname "${probe_dir}")"
  done
  local root_total_kb root_avail_kb root_total_gib root_avail_gib
  root_total_kb="$(df -kP "${probe_dir}" 2>/dev/null | awk 'NR==2 {print $2}' || echo 0)"
  root_avail_kb="$(df -kP "${probe_dir}" 2>/dev/null | awk 'NR==2 {print $4}' || echo 0)"
  [ "${root_total_kb:-0}" -gt 0 ] 2>/dev/null || return 0
  root_total_gib="$(( root_total_kb / 1048576 ))"
  root_avail_gib="$(( root_avail_kb / 1048576 ))"
  say "    Docker 数据目录: ${docker_root}（分区总容量 ${root_total_gib} GiB，可用 ${root_avail_gib} GiB）"

  # 80 GiB = 83886080 KiB
  if [ "${root_total_kb}" -lt 83886080 ]; then
    local alt_dir="" alt_avail_gib=0 cand cand_kb
    for cand in ${DOCKER_ALT_DATA_DIRS:-/mnt/paas /data}; do
      [ -d "${cand}" ] || continue
      cand_kb="$(df -kP "${cand}" 2>/dev/null | awk 'NR==2 {print $4}' || echo 0)"
      if [ "${cand_kb:-0}" -ge 83886080 ] 2>/dev/null; then
        alt_dir="${cand}"
        alt_avail_gib="$(( cand_kb / 1048576 ))"
        break
      fi
    done
    if [ -n "${alt_dir}" ]; then
      local target_data_root="/mnt/paas/docker"
      if [ "${alt_dir}" != "/mnt/paas" ]; then
        target_data_root="${alt_dir}/docker"
      fi
      say "    [警告] Docker Root Dir (${docker_root}) 所在分区总容量仅 ${root_total_gib} GiB (< 80 GiB)，加载镜像与运行多用户实例极易打满 50G 根盘！"
      say "           检测到 ${alt_dir} 仍有 ${alt_avail_gib} GiB 可用空间，强烈建议迁移 Docker data-root 至 ${target_data_root}："
      say "           1) systemctl stop docker"
      say "           2) mkdir -p ${target_data_root} && rsync -aP ${docker_root}/ ${target_data_root}/"
      say "           3) 在 /etc/docker/daemon.json 中添加 \"data-root\": \"${target_data_root}\""
      say "           4) systemctl start docker && docker info --format '{{.DockerRootDir}}'"
    else
      say "    [警告] Docker Root Dir (${docker_root}) 所在分区总容量仅 ${root_total_gib} GiB (< 80 GiB)，建议迁移 Docker data-root 至大容量数据盘（如 /mnt/paas/docker）"
    fi
  fi
}
check_docker_root_partition

if [ -d "${USERS_DIR}" ]; then
  say "    个人工作空间共享根已就绪: ${USERS_DIR}"
  if [ "${SKIP_NFS_PROBE:-0}" != "1" ] && { [ "$(id -u)" = "0" ] || [ "${FORCE_NFS_CHOWN_PROBE:-0}" = "1" ]; }; then
    _nfs_probe_dir="${USERS_DIR}/.dsh-nfs-probe-$$"
    if ! mkdir -p "${_nfs_probe_dir}" 2>/dev/null; then
      die "${USERS_DIR} 不可写（mkdir 失败），请确认 NFS 已按 rw 挂载且服务端配置了 no_root_squash"
    fi
    if ! chown 1001:1001 "${_nfs_probe_dir}" 2>/dev/null; then
      rmdir "${_nfs_probe_dir}" 2>/dev/null || true
      die "${USERS_DIR} 执行 chown 1001:1001 失败（疑似 NFS 启用了 root_squash），请在服务端 /etc/exports 配置 no_root_squash 后重新挂载"
    fi
    rmdir "${_nfs_probe_dir}" 2>/dev/null || true
    say "    NFS 写权限与 chown 1001:1001 (no_root_squash) 实测通过: ${USERS_DIR}"
  fi
else
  say "    [提示] 尚未检测到 ${USERS_DIR}，投产前请挂载节点 1 NFSv4: mount -t nfs4 -o rw,nfsvers=4.1 <NODE1_IP>:/data/users ${USERS_DIR}"
fi
if [ -d "${FONTS_DIR}" ]; then
  FONT_COUNT="$(find "${FONTS_DIR}" -type f \( -iname '*.ttf' -o -iname '*.otf' -o -iname '*.ttc' \) 2>/dev/null | wc -l | tr -d ' ' || echo 0)"
  say "    公文字库目录已就绪: ${FONTS_DIR} (${FONT_COUNT} 款字体)"
else
  say "    [提示] 尚未检测到 ${FONTS_DIR}，投产前请只读挂载节点 1 NFSv4: mount -t nfs4 -o ro,nfsvers=4.1 <NODE1_IP>:/data/fonts ${FONTS_DIR}"
fi

# ── 2. 可选配置 Docker 日志轮转与内网受控 TCP :32376 监听 ─────────
RESOLVED_NODE_IP="${NODE_IP:-$(detect_host_ip)}"
if [ "${CONFIGURE_DAEMON:-0}" = "1" ]; then
  say "==> [2/5] 配置 Docker 日志轮转与受控内网调度口 (${RESOLVED_NODE_IP:-未指定}:${WORKER_PORT})"
  if [ -z "${RESOLVED_NODE_IP}" ] || [ "${RESOLVED_NODE_IP}" = "0.0.0.0" ] || [ "${RESOLVED_NODE_IP}" = "::" ] || [ "${RESOLVED_NODE_IP}" = "127.0.0.1" ]; then
    die "严禁将 Worker Docker TCP 端口绑定到 0.0.0.0 或回环地址！请显式传入 NODE_IP=<本节点内网IP>"
  fi
  DAEMON_JSON="${DOCKER_DAEMON_JSON:-/etc/docker/daemon.json}"
  DROPIN_DIR="${DOCKER_SYSTEMD_DROPIN_DIR:-/etc/systemd/system/docker.service.d}"
  mkdir -p "$(dirname "${DAEMON_JSON}")" "${DROPIN_DIR}"
  DOCKERD_BIN="$(command -v dockerd || echo /usr/bin/dockerd)"
  if command -v python3 >/dev/null 2>&1; then
    python3 - "${DAEMON_JSON}" "${DROPIN_DIR}/dsh-worker.conf" "${DOCKERD_BIN}" "${RESOLVED_NODE_IP}" "${WORKER_PORT}" "${DOCKER_SERVICE_UNIT_FILE:-}" "${SKIP_SYSTEMCTL:-0}" <<'PY'
import json, pathlib, shlex, subprocess, sys

daemon_path = pathlib.Path(sys.argv[1])
dropin_path = pathlib.Path(sys.argv[2])
dockerd_bin = sys.argv[3] or "/usr/bin/dockerd"
node_ip = sys.argv[4]
worker_port = sys.argv[5]
unit_override = sys.argv[6].strip()
skip_systemctl = sys.argv[7] == "1"

tcp_host = f"tcp://{node_ip}:{worker_port}"
unix_host = "unix:///var/run/docker.sock"

cfg = {}
if daemon_path.is_file():
    raw = daemon_path.read_text(encoding="utf-8").strip()
    if raw:
        cfg = json.loads(raw)
cfg.setdefault("log-driver", "json-file")
opts = cfg.setdefault("log-opts", {})
if isinstance(opts, dict):
    opts.setdefault("max-size", "50m")
    opts.setdefault("max-file", "3")

has_daemon_hosts = isinstance(cfg.get("hosts"), list)
if has_daemon_hosts:
    hosts = [str(h).strip() for h in cfg["hosts"] if str(h).strip()]
    if unix_host not in hosts and not any(h.startswith("unix://") for h in hosts):
        hosts.insert(0, unix_host)
    if tcp_host not in hosts:
        hosts.append(tcp_host)
    cfg["hosts"] = hosts

daemon_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _read_existing_exec_start() -> str:
    candidates: list[str] = []
    if unit_override:
        p = pathlib.Path(unit_override)
        if p.is_file():
            candidates.append(p.read_text(encoding="utf-8", errors="replace"))
    elif not skip_systemctl:
        try:
            proc = subprocess.run(
                ["systemctl", "cat", "docker.service"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                candidates.append(proc.stdout)
        except Exception:
            pass
    if not candidates:
        for fp in ("/usr/lib/systemd/system/docker.service", "/lib/systemd/system/docker.service"):
            p = pathlib.Path(fp)
            if p.is_file():
                candidates.append(p.read_text(encoding="utf-8", errors="replace"))
                break
    last_exec = ""
    for text in candidates:
        for raw_ln in text.splitlines():
            ln = raw_ln.strip()
            if ln.startswith("ExecStart="):
                val = ln.split("=", 1)[1].strip()
                if val:
                    last_exec = val
    return last_exec


raw_exec = _read_existing_exec_start()
preserved_tokens: list[str] = []
if raw_exec:
    try:
        toks = shlex.split(raw_exec)
    except ValueError:
        toks = raw_exec.split()
    i = 0
    while i < len(toks):
        tok = toks[i]
        if tok in ("-H", "--host"):
            i += 2
            continue
        if tok.startswith("-H=") or tok.startswith("--host="):
            i += 1
            continue
        preserved_tokens.append(tok)
        i += 1

if not preserved_tokens:
    preserved_tokens = [dockerd_bin]

if has_daemon_hosts:
    final_tokens = preserved_tokens
else:
    final_tokens = [*preserved_tokens, "-H", unix_host, "-H", tcp_host]

exec_line = shlex.join(final_tokens)
dropin_path.write_text(
    f"[Service]\nExecStart=\nExecStart={exec_line}\n",
    encoding="utf-8",
)
PY
  else
    if [ ! -f "${DAEMON_JSON}" ]; then
      cat > "${DAEMON_JSON}" <<'EOF'
{
  "log-driver": "json-file",
  "log-opts": { "max-size": "50m", "max-file": "3" }
}
EOF
    fi
    cat > "${DROPIN_DIR}/dsh-worker.conf" <<EOF
[Service]
ExecStart=
ExecStart=${DOCKERD_BIN} -H unix:///var/run/docker.sock -H tcp://${RESOLVED_NODE_IP}:${WORKER_PORT}
EOF
  fi
  if [ "${SKIP_SYSTEMCTL:-0}" != "1" ] && command -v systemctl >/dev/null 2>&1; then
    systemctl daemon-reload
    systemctl restart docker
  fi
  say "    已配置 Docker 监听 tcp://${RESOLVED_NODE_IP}:${WORKER_PORT}"
else
  say "==> [2/5] 保持现有 Docker Daemon 配置（如需自动配置 :${WORKER_PORT} 监听，可传 CONFIGURE_DAEMON=1 NODE_IP=<本节点内网IP>）"
fi

# ── 3. 导入员工工作台实例镜像 ──────────────────────────────────
say "==> [3/5] 加载员工个人工作台黄金实例镜像"
if [ "${SKIP_LOAD:-0}" = "1" ]; then
  say "    已设置 SKIP_LOAD=1，跳过 docker load"
else
  [ -f "${IMAGE_TAR}" ] || die "找不到 ${IMAGE_TAR}"
  verify_checksum_if_listed "${IMAGE_TAR}"
  say "    正在解压并导入 ${IMAGE_TAR}（约需 1~2 分钟）..."
  gzip -dc "${IMAGE_TAR}" | docker load
fi

LOADED_INSTANCE_IMG=""
if [ -f "${IMAGES_LIST}" ]; then
  MISSING_IMGS=""
  while IFS= read -r img || [ -n "${img}" ]; do
    img="$(printf '%s' "${img}" | tr -d '\r')"
    [ -n "${img}" ] || continue
    LOADED_INSTANCE_IMG="${img}"
    if ! docker image inspect "${img}" >/dev/null 2>&1; then
      MISSING_IMGS="${MISSING_IMGS} ${img}"
    fi
  done < "${IMAGES_LIST}"
  if [ -n "${MISSING_IMGS}" ]; then
    die "以下离线镜像未就绪:${MISSING_IMGS}"
  fi
  say "    工作台实例镜像校验通过: ${LOADED_INSTANCE_IMG}"
fi

# ── 4. 创建与主控节点同名的双层隔离网络 ─────────────────────────
say "==> [4/5] 确保内部隔离网络 (${INTERNAL_NET}) 与受控出站网络 (${EGRESS_NET}) 就绪"
if ! docker network inspect "${INTERNAL_NET}" >/dev/null 2>&1; then
  docker network create \
    --driver bridge \
    --internal \
    --label "com.docker.compose.project=${PROJECT_NAME}" \
    --label "com.docker.compose.network=internal" \
    "${INTERNAL_NET}" >/dev/null
fi
if ! docker network inspect "${EGRESS_NET}" >/dev/null 2>&1; then
  docker network create \
    --driver bridge \
    --label "com.docker.compose.project=${PROJECT_NAME}" \
    --label "com.docker.compose.network=egress" \
    "${EGRESS_NET}" >/dev/null
fi

# ── 5. 可选写入宿主机防火墙强白名单 ─────────────────────────────
say "==> [5/5] 核对宿主机防火墙白名单策略"
if [ -n "${CONTROL_IP:-}" ] && [ "${APPLY_FIREWALL:-0}" = "1" ]; then
  if command -v firewall-cmd >/dev/null 2>&1 && systemctl is-active firewalld >/dev/null 2>&1; then
    firewall-cmd --permanent --add-rich-rule="rule family=\"ipv4\" source address=\"${CONTROL_IP}\" port protocol=\"tcp\" port=\"${WORKER_PORT}\" accept" >/dev/null
    firewall-cmd --permanent --add-rich-rule="rule family=\"ipv4\" source address=\"${CONTROL_IP}\" port protocol=\"tcp\" port=\"${WORKER_PORT_RANGE}\" accept" >/dev/null
    firewall-cmd --reload >/dev/null
    say "    已写入 firewalld 强白名单：仅允许节点 1 (${CONTROL_IP}) 访问 :${WORKER_PORT} 与 :${WORKER_PORT_RANGE}"
  elif command -v ufw >/dev/null 2>&1; then
    UFW_RANGE="${WORKER_PORT_RANGE/-/:}"
    ufw allow from "${CONTROL_IP}" to any port "${WORKER_PORT}" proto tcp >/dev/null
    ufw allow from "${CONTROL_IP}" to any port "${UFW_RANGE}" proto tcp >/dev/null
    say "    已写入 ufw 强白名单：仅允许节点 1 (${CONTROL_IP}) 访问 :${WORKER_PORT} 与 :${UFW_RANGE}"
  else
    say "    [提示] 未检测到运行中的 firewalld 或 ufw，请确认宿主机防火墙仅向节点 1 (${CONTROL_IP}) 放行 :${WORKER_PORT} 与 :${WORKER_PORT_RANGE}"
  fi
else
  CTRL_HINT="${CONTROL_IP:-<NODE1_IP>}"
  say "    请确保本节点防火墙仅允许主控节点 (${CTRL_HINT}) 访问 :${WORKER_PORT} 与 :${WORKER_PORT_RANGE}（可传 APPLY_FIREWALL=1 CONTROL_IP=<NODE1_IP> 自动配置）"
fi

SHOW_IP="${RESOLVED_NODE_IP:-<本节点内网IP>}"
say ""
say "============================================================"
say " 渝电小信 —— Worker 员工隔离容器计算节点就绪！"
say "============================================================"
say " 实例镜像:   ${LOADED_INSTANCE_IMG:-已导入}"
say " 隔离网络:   ${INTERNAL_NET} (internal) / ${EGRESS_NET}"
say " 调度端点:   tcp://${SHOW_IP}:${WORKER_PORT}"
say " 请将本节点端点加入节点 1 deploy/.env 的 DSH_DOCKER_HOSTS"
say "============================================================"
