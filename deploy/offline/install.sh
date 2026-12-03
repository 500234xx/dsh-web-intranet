#!/usr/bin/env bash
# 渝电光明（dsh-web-intranet）内网离线部署镜像包 —— 一键安装 / 平滑升级脚本
#
# 用法：
#   bash install.sh                                         # 默认高端口 31081，加载全部 10 个镜像并启动五子栈
#   PORT=31082 bash install.sh                              # 指定对外门户端口（灰度备口）
#   PORT=31081 PUBLIC_ORIGIN=http://<ELB_VIP>:31081 bash install.sh
#   SKIP_LOAD=1 bash install.sh                             # 镜像已加载过，跳过 docker load 直接重启/升级
#   PROJECT_NAME=dsh-web bash install.sh                    # 自定义 Compose 项目名（默认 dsh-web）
set -euo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${SCRIPT_DIR}"

IMAGE_TAR="${IMAGE_TAR:-dsh-web-images.tar.gz}"
IMAGES_LIST="${IMAGES_LIST:-images.txt}"
DEPLOY_DIR="${SCRIPT_DIR}/deploy"
ENV_FILE="${DEPLOY_DIR}/.env"
ENV_EXAMPLE="${DEPLOY_DIR}/.env.example"
PROJECT_NAME="${PROJECT_NAME:-${DSH_COMPOSE_PROJECT:-dsh-web}}"
INTERNAL_NET="${INTERNAL_NET:-${DSH_INTERNAL_NETWORK:-${PROJECT_NAME}-internal}}"
EGRESS_NET="${EGRESS_NET:-${DSH_EGRESS_NETWORK:-${PROJECT_NAME}-egress}}"

say() { printf '%s\n' "$*"; }
die() { printf '[失败] %s\n' "$*" >&2; exit 1; }

rand_hex() {
  local bytes="${1:-24}"
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex "${bytes}"
  elif [ -r /dev/urandom ]; then
    od -An -N "${bytes}" -tx1 /dev/urandom | tr -d ' \n'
  else
    date +%s%N | sha256sum | cut -c1-$((bytes * 2))
  fi
}

detect_host_ip() {
  local ip=""
  if command -v hostname >/dev/null 2>&1; then
    ip="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
  fi
  if [ -z "${ip}" ] && command -v ip >/dev/null 2>&1; then
    ip="$(ip route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src") {print $(i+1); exit}}' || true)"
  fi
  printf '%s' "${ip:-127.0.0.1}"
}

set_env_kv() {
  local file="$1"
  local key="$2"
  local val="$3"
  local tmp="${file}.tmp.$$"
  if grep -qE "^${key}=" "${file}" 2>/dev/null; then
    awk -v k="${key}" -v v="${val}" '
      BEGIN { prefix = k "=" }
      index($0, prefix) == 1 { print prefix v; next }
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

# ── 1. 环境检查 ────────────────────────────────────────────────
say "==> [1/6] 检查 Docker 与离线包完整性"
docker version >/dev/null 2>&1 || die "docker 不可用，请确认已安装 Docker 且当前用户具备执行权限"
docker compose version >/dev/null 2>&1 || die "docker compose v2 插件不可用，请先安装 docker-compose-plugin"
[ -d "${DEPLOY_DIR}/stacks" ] || die "缺少 deploy/stacks 目录，请确认在解压后的离线包根目录执行"
[ -f "${ENV_EXAMPLE}" ] || die "缺少 deploy/.env.example"
chmod +x "${DEPLOY_DIR}/dshctl.sh" 2>/dev/null || true
chmod a+r "${DEPLOY_DIR}/verdaccio/config.yaml" "${DEPLOY_DIR}/plugins-manifest.json" "${DEPLOY_DIR}/migration-tool.py" 2>/dev/null || true

ARCH="$(uname -m 2>/dev/null || echo unknown)"
case "${ARCH}" in
  x86_64|amd64) ;;
  *) say "    [警告] 当前宿主机架构为 ${ARCH}，本离线镜像包为 linux/amd64 构建，请确认支持模拟或更换 x86_64 服务器" ;;
esac

# ── 2. 加载离线镜像 ────────────────────────────────────────────
say "==> [2/6] 加载离线镜像包"
if [ "${SKIP_LOAD:-0}" = "1" ]; then
  say "    已设置 SKIP_LOAD=1，跳过 docker load"
else
  [ -f "${IMAGE_TAR}" ] || die "找不到 ${IMAGE_TAR}"
  say "    正在解压并导入 ${IMAGE_TAR}（约需 1~3 分钟）..."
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
  say "    全部 $(grep -c . "${IMAGES_LIST}") 个离线镜像校验通过"
fi

# ── 3. 初始化或保留 deploy/.env ─────────────────────────────────
say "==> [3/6] 检查与初始化 deploy/.env"
IS_FRESH=0
if [ ! -f "${ENV_FILE}" ]; then
  IS_FRESH=1
  cp "${ENV_EXAMPLE}" "${ENV_FILE}"
  chmod 600 "${ENV_FILE}" 2>/dev/null || true

  INIT_PORT="${PORT:-31081}"
  HOST_IP="$(detect_host_ip)"
  INIT_ORIGIN="${PUBLIC_ORIGIN:-http://${HOST_IP}:${INIT_PORT}}"
  INIT_ORIGIN="${INIT_ORIGIN%/}"

  set_env_kv "${ENV_FILE}" "DSH_PUBLIC_PORT" "${INIT_PORT}"
  set_env_kv "${ENV_FILE}" "DSH_PUBLIC_ORIGIN" "${INIT_ORIGIN}"
  set_env_kv "${ENV_FILE}" "DSH_PLATFORM_API_TOKEN" "dsh-pf-$(rand_hex 20)"
  set_env_kv "${ENV_FILE}" "JUPYTERHUB_CRYPT_KEY" "$(rand_hex 32)"
  set_env_kv "${ENV_FILE}" "DSH_PLATFORM_SECRET" "dsh-sec-$(rand_hex 24)"
  set_env_kv "${ENV_FILE}" "DSH_PLATFORM_DB_PASSWORD" "dsh-db-$(rand_hex 16)"
  set_env_kv "${ENV_FILE}" "LITELLM_MASTER_KEY" "sk-dsh-$(rand_hex 20)"
  set_env_kv "${ENV_FILE}" "LITELLM_DB_PASSWORD" "litellm-db-$(rand_hex 16)"
  set_env_kv "${ENV_FILE}" "MARKET_BOT_PASSWORD" "mkt-bot-$(rand_hex 16)"
  say "    首次安装：已自动生成 deploy/.env 并初始化全部随机强密钥"
else
  say "    检测到已有 deploy/.env，保留全部现有密钥与业务配置"
  if [ -n "${PORT:-}" ]; then
    set_env_kv "${ENV_FILE}" "DSH_PUBLIC_PORT" "${PORT}"
  fi
  if [ -n "${PUBLIC_ORIGIN:-}" ]; then
    set_env_kv "${ENV_FILE}" "DSH_PUBLIC_ORIGIN" "${PUBLIC_ORIGIN%/}"
  fi
fi

set_env_kv "${ENV_FILE}" "DSH_COMPOSE_PROJECT" "${PROJECT_NAME}"
set_env_kv "${ENV_FILE}" "DSH_INTERNAL_NETWORK" "${INTERNAL_NET}"
set_env_kv "${ENV_FILE}" "DSH_EGRESS_NETWORK" "${EGRESS_NET}"

FINAL_PORT="$(get_env_val "${ENV_FILE}" "DSH_PUBLIC_PORT")"
FINAL_PORT="${FINAL_PORT:-31081}"
FINAL_ORIGIN="$(get_env_val "${ENV_FILE}" "DSH_PUBLIC_ORIGIN")"
FINAL_ORIGIN="${FINAL_ORIGIN:-http://127.0.0.1:${FINAL_PORT}}"
ADMIN_USER="$(get_env_val "${ENV_FILE}" "DSH_ADMIN_USER")"
ADMIN_USER="${ADMIN_USER:-admin}"
FINAL_IDP="$(get_env_val "${ENV_FILE}" "DSH_IDP")"
FINAL_ISC_MODE="$(get_env_val "${ENV_FILE}" "DSH_ISC_MODE")"
FINAL_ISC_MODE="${FINAL_ISC_MODE:-cas_direct}"
FINAL_ACCESS_MODE="$(get_env_val "${ENV_FILE}" "DSH_DEFAULT_ACCESS_MODE")"
FINAL_ADMINS="$(get_env_val "${ENV_FILE}" "DSH_PLATFORM_ADMINS")"

say "    项目名称: ${PROJECT_NAME}"
say "    对外端口: ${FINAL_PORT}"
say "    对外地址: ${FINAL_ORIGIN}"
if [ "${FINAL_IDP}" = "isc" ]; then
  say "    认证模式: ISC (${FINAL_ISC_MODE}) / 准入策略: ${FINAL_ACCESS_MODE:-scoped} / 管理员: ${FINAL_ADMINS:-未指定}"
fi

# ── 4. 确保共享隔离网络存在 ─────────────────────────────────────
say "==> [4/6] 确保内部隔离网络与受控出站网络就绪"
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

compose_stack() {
  local stack_dir="$1"
  shift
  DSH_COMPOSE_PROJECT="${PROJECT_NAME}" \
  DSH_INTERNAL_NETWORK="${INTERNAL_NET}" \
  DSH_EGRESS_NETWORK="${EGRESS_NET}" \
  docker compose -p "${PROJECT_NAME}" \
    -f "${DEPLOY_DIR}/stacks/${stack_dir}/compose.yml" \
    --env-file "${ENV_FILE}" "$@"
}

# ── 5. 按序离线拉起五子栈（全程 --no-build，零公网访问） ─────────
say "==> [5/6] 按序离线启动五子栈 (data -> mirrors -> llm -> market-sync -> core)"

say "    [5.1] 启动 01-data (platform-db)..."
compose_stack "01-data" up -d --no-build --wait

say "    [5.2] 启动 02-mirrors (verdaccio + pypi)..."
compose_stack "02-mirrors" up -d --no-build --wait

say "    [5.3] 启动 03-llm-gateway (litellm-db + model-gateway)..."
compose_stack "03-llm-gateway" up -d --no-build --wait

say "    [5.4] 同步离线插件与共享 UI 包至内网 verdaccio (market-sync)..."
compose_stack "05-worker" run --rm --no-deps market-sync

say "    [5.5] 启动 04-core (platform + egress-proxy + hub + mock-isc)..."
if ! compose_stack "04-core" up -d --no-build --wait; then
  say ""
  die "04-core 启动失败。若提示端口 ${FINAL_PORT} 被占用，可换端口重试：PORT=<空闲端口> bash install.sh"
fi

# ── 6. 最终就绪探针 ─────────────────────────────────────────────
say "==> [6/6] 验证核心服务健康状态"
READY=0
for _ in $(seq 1 30); do
  if compose_stack "04-core" exec -T platform python3 -c \
      "import urllib.request; r=urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3); assert r.status==200" \
      >/dev/null 2>&1; then
    READY=1
    break
  fi
  sleep 2
done
[ "${READY}" = "1" ] || die "platform /healthz 未就绪，请检查日志：docker compose -p ${PROJECT_NAME} -f deploy/stacks/04-core/compose.yml --env-file deploy/.env logs --tail=80"

CONTAINER_TIME="$(compose_stack "04-core" exec -T platform date '+%Y-%m-%d %H:%M:%S %Z' 2>/dev/null || echo '未知')"

say ""
say "============================================================"
say " 渝电光明（dsh-web-intranet）离线部署完成！"
say "============================================================"
say " 访问地址:   ${FINAL_ORIGIN}"
say " 运营管理台: ${FINAL_ORIGIN}/services/platform/ops"
say " 容器时间:   ${CONTAINER_TIME}"
if [ "${IS_FRESH}" = "1" ]; then
  if [ "${FINAL_IDP}" = "isc" ]; then
    say " 认证模式:   ISC (${FINAL_ISC_MODE}) / 准入策略: ${FINAL_ACCESS_MODE:-scoped}"
    say " 平台管理员: ${FINAL_ADMINS:-未指定}（使用真实内网 ISC 域账号与口令登录；请在 deploy/.env 配置上游模型 LLM_UPSTREAM_BASE_URL / LLM_UPSTREAM_API_KEY 后重跑 SKIP_LOAD=1 bash install.sh）"
  else
    say " 初始管理员: ${ADMIN_USER}（请在 deploy/.env 修改 DSH_ADMIN_PASSWORD 及真实上游模型 LLM_UPSTREAM_BASE_URL / LLM_UPSTREAM_API_KEY 后重启对应子栈）"
  fi
fi
say ""
say " 常用运维："
say "   查看全栈状态:  cd deploy && ./dshctl.sh status all"
say "   导出迁移备份:  cd deploy && ./dshctl.sh export ./backups/backup-\$(date +%Y%m%d).tar.gz"
say "   调整配额/端口: 编辑 deploy/.env 后重跑 SKIP_LOAD=1 bash install.sh"
say "============================================================"
