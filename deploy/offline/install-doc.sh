#!/usr/bin/env bash
# 渝电小信（dsh-web-intranet）节点 2 公共文档处理引擎离线包 —— 一键部署 / 平滑升级脚本
#
# 用法：
#   DOC_TOKEN='<节点1 deploy/.env 中的 DSH_PLATFORM_API_TOKEN>' BIND_IP=<NODE2_IP> bash install.sh
#   DOC_TOKEN='<令牌>' BIND_IP=<NODE2_IP> CONTROL_IP=<NODE1_IP> APPLY_FIREWALL=1 bash install.sh
#   SKIP_LOAD=1 bash install.sh                             # 镜像已导入时跳过 docker load 直接重启/升级
set -euo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${SCRIPT_DIR}"

IMAGE_TAR="${IMAGE_TAR:-dsh-web-images.tar.gz}"
IMAGES_LIST="${IMAGES_LIST:-images.txt}"
COMPOSE_FILE="${COMPOSE_FILE:-${SCRIPT_DIR}/docker-compose.yml}"
ENV_FILE="${ENV_FILE:-${SCRIPT_DIR}/.env}"
ENV_EXAMPLE="${ENV_EXAMPLE:-${SCRIPT_DIR}/.env.example}"
PROJECT_NAME="${PROJECT_NAME:-dsh-doc}"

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
  printf '%s' "${ip:-127.0.0.1}"
}

set_env_kv() {
  local file="$1"
  local key="$2"
  local val="$3"
  local tmp="${file}.tmp.$$"
  if grep -qE "^${key}=" "${file}" 2>/dev/null; then
    _DSH_KV_K="${key}" _DSH_KV_V="${val}" awk '
      BEGIN { prefix = ENVIRON["_DSH_KV_K"] "="; val = ENVIRON["_DSH_KV_V"] }
      index($0, prefix) == 1 { print prefix val; next }
      { print }
    ' "${file}" > "${tmp}"
  else
    cat "${file}" > "${tmp}"
    printf '%s=%s\n' "${key}" "${val}" >> "${tmp}"
  fi
  mv "${tmp}" "${file}"
}

get_env_val() {
  local file="$1"
  local key="$2"
  grep -E "^${key}=" "${file}" 2>/dev/null | tail -n 1 | cut -d= -f2- | tr -d '\r' || true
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

# ── 1. 环境与离线包完整性检查 ───────────────────────────────────
say "==> [1/5] 检查节点 2 Docker 环境与文档引擎包完整性"
docker version >/dev/null 2>&1 || die "docker 不可用，请确认已安装 Docker 且当前用户具备执行权限"
docker compose version >/dev/null 2>&1 || die "docker compose v2 插件不可用，请先安装 docker-compose-plugin"
[ -f "${COMPOSE_FILE}" ] || die "缺少 docker-compose.yml，请确认在解压后的 doc 离线包根目录执行"
[ -f "${ENV_EXAMPLE}" ] || die "缺少 .env.example"
verify_checksum_if_listed "docker-compose.yml"
verify_checksum_if_listed "images.txt"

ARCH="$(uname -m 2>/dev/null || echo unknown)"
case "${ARCH}" in
  x86_64|amd64) ;;
  *) say "    [警告] 当前宿主机架构为 ${ARCH}，本离线镜像包为 linux/amd64 构建" ;;
esac

# ── 2. 导入公共文档处理引擎镜像 ─────────────────────────────────
say "==> [2/5] 加载公共文档处理引擎离线镜像 (dsh-web-doc-service)"
if [ "${SKIP_LOAD:-0}" = "1" ]; then
  say "    已设置 SKIP_LOAD=1，跳过 docker load"
else
  [ -f "${IMAGE_TAR}" ] || die "找不到 ${IMAGE_TAR}"
  verify_checksum_if_listed "${IMAGE_TAR}"
  gzip -dc "${IMAGE_TAR}" | docker load
fi

if [ -f "${IMAGES_LIST}" ]; then
  MISSING_IMGS=""
  while IFS= read -r img || [ -n "${img}" ]; do
    img="$(printf '%s' "${img}" | tr -d '\r')"
    [ -n "${img}" ] || continue
    if ! docker image inspect "${img}" >/dev/null 2>&1; then
      MISSING_IMGS="${MISSING_IMGS} ${img}"
    fi
  done < "${IMAGES_LIST}"
  if [ -n "${MISSING_IMGS}" ]; then
    die "以下离线镜像未就绪:${MISSING_IMGS}"
  fi
  say "    全部 $(grep -c . "${IMAGES_LIST}") 个文档服务镜像校验通过"
fi

# ── 3. 初始化或更新节点 2 .env 与公文字库挂载核验 ────────────────
say "==> [3/5] 检查节点 2 .env 配置与只读公文字库目录"
if [ ! -f "${ENV_FILE}" ]; then
  cp "${ENV_EXAMPLE}" "${ENV_FILE}"
  chmod 600 "${ENV_FILE}" 2>/dev/null || true
fi

if [ -n "${DOC_TOKEN:-}" ]; then
  set_env_kv "${ENV_FILE}" "DSH_DOC_API_TOKEN" "${DOC_TOKEN}"
fi
if [ -n "${BIND_IP:-}" ]; then
  set_env_kv "${ENV_FILE}" "DSH_DOC_BIND_IP" "${BIND_IP}"
fi
if [ -n "${PORT_1:-}" ]; then
  set_env_kv "${ENV_FILE}" "DSH_DOC_PORT_1" "${PORT_1}"
fi
if [ -n "${PORT_2:-}" ]; then
  set_env_kv "${ENV_FILE}" "DSH_DOC_PORT_2" "${PORT_2}"
fi
if [ -n "${FONTS_DIR:-}" ]; then
  set_env_kv "${ENV_FILE}" "DSH_FONTS_DIR" "${FONTS_DIR}"
fi

CUR_BIND="$(get_env_val "${ENV_FILE}" "DSH_DOC_BIND_IP")"
if [ -z "${CUR_BIND}" ]; then
  CUR_BIND="$(detect_host_ip)"
  set_env_kv "${ENV_FILE}" "DSH_DOC_BIND_IP" "${CUR_BIND}"
fi

FINAL_TOKEN="$(get_env_val "${ENV_FILE}" "DSH_DOC_API_TOKEN")"
if [ -z "${FINAL_TOKEN}" ]; then
  die "未配置 DSH_DOC_API_TOKEN。请先在节点 1 查看 grep '^DSH_PLATFORM_API_TOKEN=' deploy/.env，再执行：DOC_TOKEN='<该令牌>' BIND_IP=${CUR_BIND} bash install.sh"
fi

FINAL_P1="$(get_env_val "${ENV_FILE}" "DSH_DOC_PORT_1")"
FINAL_P1="${FINAL_P1:-32110}"
FINAL_P2="$(get_env_val "${ENV_FILE}" "DSH_DOC_PORT_2")"
FINAL_P2="${FINAL_P2:-32111}"
FINAL_FONTS="$(get_env_val "${ENV_FILE}" "DSH_FONTS_DIR")"
FINAL_FONTS="${FINAL_FONTS:-/data/fonts}"

if [ ! -d "${FINAL_FONTS}" ]; then
  mkdir -m 0755 -p "${FINAL_FONTS}" 2>/dev/null || say "    [警告] 公文字库目录 ${FINAL_FONTS} 尚未创建，请确认已挂载 <NODE1_IP>:/data/fonts"
fi
if [ -d "${FINAL_FONTS}" ]; then
  FONT_COUNT="$(find "${FINAL_FONTS}" -type f \( -iname '*.ttf' -o -iname '*.otf' -o -iname '*.ttc' \) 2>/dev/null | wc -l | tr -d ' ' || echo 0)"
  if [ "${FONT_COUNT:-0}" -lt 49 ]; then
    say "    [提示] ${FINAL_FONTS} 当前检测到 ${FONT_COUNT:-0} 个字体文件（推荐挂载节点 1 NFS 只读 /data/fonts 共 49 款公文字库）"
  else
    say "    公文字库核验通过: ${FINAL_FONTS} (${FONT_COUNT} 款字体)"
  fi
fi

# ── 4. 启动双副本无状态 doc-service 池与可选防火墙白名单 ─────────
say "==> [4/5] 启动双副本 doc-service 池 (${CUR_BIND}:${FINAL_P1}, ${CUR_BIND}:${FINAL_P2})"
for _old_name in dsh-doc-service-1 dsh-doc-service-2; do
  _proj_lbl="$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "${_old_name}" 2>/dev/null || true)"
  if [ -n "${_proj_lbl}" ] && [ "${_proj_lbl}" != "${PROJECT_NAME}" ]; then
    docker rm -f "${_old_name}" >/dev/null 2>&1 || true
  elif [ -z "${_proj_lbl}" ] && docker inspect "${_old_name}" >/dev/null 2>&1; then
    docker rm -f "${_old_name}" >/dev/null 2>&1 || true
  fi
done

docker compose -p "${PROJECT_NAME}" -f "${COMPOSE_FILE}" --env-file "${ENV_FILE}" up -d --no-build --wait

if [ -n "${CONTROL_IP:-}" ]; then
  if [ "${APPLY_FIREWALL:-0}" = "1" ]; then
    if command -v firewall-cmd >/dev/null 2>&1 && systemctl is-active firewalld >/dev/null 2>&1; then
      firewall-cmd --permanent --add-rich-rule="rule family=\"ipv4\" source address=\"${CONTROL_IP}\" port protocol=\"tcp\" port=\"${FINAL_P1}\" accept" >/dev/null
      firewall-cmd --permanent --add-rich-rule="rule family=\"ipv4\" source address=\"${CONTROL_IP}\" port protocol=\"tcp\" port=\"${FINAL_P2}\" accept" >/dev/null
      firewall-cmd --reload >/dev/null
      say "    已写入 firewalld 白名单：仅放行主控节点 ${CONTROL_IP} 访问 ${FINAL_P1},${FINAL_P2}"
    elif command -v ufw >/dev/null 2>&1; then
      ufw allow from "${CONTROL_IP}" to any port "${FINAL_P1}" proto tcp >/dev/null
      ufw allow from "${CONTROL_IP}" to any port "${FINAL_P2}" proto tcp >/dev/null
      say "    已写入 ufw 白名单：仅放行主控节点 ${CONTROL_IP} 访问 ${FINAL_P1},${FINAL_P2}"
    fi
  else
    say "    [防火墙建议] 仅对主控节点 ${CONTROL_IP} 放行 ${FINAL_P1}/${FINAL_P2}（可重跑附加 APPLY_FIREWALL=1 CONTROL_IP=${CONTROL_IP} 自动写入）"
  fi
fi

# ── 5. 探活校验 ────────────────────────────────────────────────
say "==> [5/5] 验证双副本 /healthz 就绪状态"
probe_doc_port() {
  local p="$1"
  local target_host="${CUR_BIND}"
  [ "${target_host}" = "0.0.0.0" ] && target_host="127.0.0.1"
  local _i
  for _i in $(seq 1 20); do
    if command -v curl >/dev/null 2>&1; then
      if curl -fsS --max-time 3 "http://${target_host}:${p}/healthz" >/dev/null 2>&1; then
        return 0
      fi
    elif command -v python3 >/dev/null 2>&1; then
      if python3 -c "import urllib.request; r=urllib.request.urlopen('http://${target_host}:${p}/healthz', timeout=3); assert r.status==200" >/dev/null 2>&1; then
        return 0
      fi
    else
      return 0
    fi
    sleep 1
  done
  return 1
}

if [ "${SKIP_PROBE:-0}" != "1" ]; then
  probe_doc_port "${FINAL_P1}" || die "doc-service-1 (http://${CUR_BIND}:${FINAL_P1}/healthz) 探活未通过"
  probe_doc_port "${FINAL_P2}" || die "doc-service-2 (http://${CUR_BIND}:${FINAL_P2}/healthz) 探活未通过"
fi

say ""
say "============================================================"
say " 渝电小信 —— 节点 2 公共文档处理引擎双副本部署完成！"
say "============================================================"
say " 监听副本 1: http://${CUR_BIND}:${FINAL_P1}/healthz"
say " 监听副本 2: http://${CUR_BIND}:${FINAL_P2}/healthz"
say " 请确认节点 1 deploy/.env 已填入："
say "   DSH_DOC_SERVICE_URLS=http://${CUR_BIND}:${FINAL_P1},http://${CUR_BIND}:${FINAL_P2}"
say "============================================================"
