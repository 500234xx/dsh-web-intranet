#!/usr/bin/env bash
# 渝电小信（dsh-web-intranet）内网离线部署镜像包 —— 一键安装 / 平滑升级脚本
#
# 用法：
#   bash install.sh                                         # 默认高端口 31081，加载包内镜像并按角色启动子栈
#   PREPARE_ONLY=1 bash install.sh                          # 节点 1 跨机首装预备：仅导入镜像、生成 deploy/.env 强密钥并建网络
#   PORT=31082 bash install.sh                              # 指定对外门户端口（灰度备口）
#   PORT=31081 PUBLIC_ORIGIN=https://<ELB_VIP>:31081 bash install.sh
#   SKIP_LOAD=1 bash install.sh                             # 镜像已加载过，跳过 docker load 直接启动/平滑升级
#   SKIP_BUNDLES=1 bash install.sh                          # 跳过 bundles/*.tgz 随包扩展一体包自动上架
#   SKIP_PRELOAD=1 bash install.sh                          # 跳过 preload/ 离线能力与服务目录自动幂等装载
#   PROJECT_NAME=dsh-web bash install.sh                    # 自定义 Compose 项目名（默认 dsh-web）
set -euo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${SCRIPT_DIR}"

IMAGE_TAR="${IMAGE_TAR:-dsh-web-images.tar.gz}"
IMAGES_LIST="${IMAGES_LIST:-images.txt}"
BUNDLES_DIR="${BUNDLES_DIR:-${SCRIPT_DIR}/bundles}"
SKIP_BUNDLES="${SKIP_BUNDLES:-0}"
PRELOAD_DIR="${PRELOAD_DIR:-${SCRIPT_DIR}/preload}"
SKIP_PRELOAD="${SKIP_PRELOAD:-0}"
DEPLOY_DIR="${SCRIPT_DIR}/deploy"
ENV_FILE="${DEPLOY_DIR}/.env"
ENV_EXAMPLE="${DEPLOY_DIR}/.env.example"
_EXPLICIT_PROJECT="${PROJECT_NAME:-${DSH_COMPOSE_PROJECT:-}}"
_EXPLICIT_INTERNAL_NET="${INTERNAL_NET:-${DSH_INTERNAL_NETWORK:-}}"
_EXPLICIT_EGRESS_NET="${EGRESS_NET:-${DSH_EGRESS_NETWORK:-}}"
if [ -z "${PACKAGE_ROLE:-}" ] && [ -f "${SCRIPT_DIR}/ROLE.txt" ]; then
  PACKAGE_ROLE="$(head -n 1 "${SCRIPT_DIR}/ROLE.txt" | tr -d '\r[:space:]' || true)"
fi
PACKAGE_ROLE="${PACKAGE_ROLE:-all}"
if [ "${CORE_ONLY:-0}" = "1" ]; then
  PACKAGE_ROLE="core"
fi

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

if [ -z "${_EXPLICIT_PROJECT}" ] && [ -f "${ENV_FILE}" ]; then
  _env_proj="$(get_env_val "${ENV_FILE}" "DSH_COMPOSE_PROJECT")"
  [ -n "${_env_proj}" ] && _EXPLICIT_PROJECT="${_env_proj}"
fi
PROJECT_NAME="${_EXPLICIT_PROJECT:-dsh-web}"
if [ -z "${_EXPLICIT_INTERNAL_NET}" ] && [ -f "${ENV_FILE}" ]; then
  _env_inet="$(get_env_val "${ENV_FILE}" "DSH_INTERNAL_NETWORK")"
  [ -n "${_env_inet}" ] && _EXPLICIT_INTERNAL_NET="${_env_inet}"
fi
INTERNAL_NET="${_EXPLICIT_INTERNAL_NET:-${PROJECT_NAME}-internal}"
if [ -z "${_EXPLICIT_EGRESS_NET}" ] && [ -f "${ENV_FILE}" ]; then
  _env_enet="$(get_env_val "${ENV_FILE}" "DSH_EGRESS_NETWORK")"
  [ -n "${_env_enet}" ] && _EXPLICIT_EGRESS_NET="${_env_enet}"
fi
EGRESS_NET="${_EXPLICIT_EGRESS_NET:-${PROJECT_NAME}-egress}"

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

# ── 1. 环境检查 ────────────────────────────────────────────────
say "==> [1/6] 检查 Docker 与离线包完整性 (角色包: ${PACKAGE_ROLE})"
docker version >/dev/null 2>&1 || die "docker 不可用，请确认已安装 Docker 且当前用户具备执行权限"
docker compose version >/dev/null 2>&1 || die "docker compose v2 插件不可用，请先安装 docker-compose-plugin"
[ -d "${DEPLOY_DIR}/stacks" ] || die "缺少 deploy/stacks 目录，请确认在解压后的离线包根目录执行"
[ -f "${ENV_EXAMPLE}" ] || die "缺少 deploy/.env.example"
if [ -n "${UPGRADE_FROM:-}" ]; then
  _UPG_SRC="${UPGRADE_FROM%/}"
  if [ -f "${_UPG_SRC}/deploy/.env" ] && [ ! -f "${ENV_FILE}" ]; then
    cp -p "${_UPG_SRC}/deploy/.env" "${ENV_FILE}"
    chmod 600 "${ENV_FILE}" 2>/dev/null || true
    say "    已从旧目录 ${_UPG_SRC} 继承 deploy/.env（完整保留密钥与端口配置）"
  elif [ -f "${_UPG_SRC}/.env" ] && [ ! -f "${ENV_FILE}" ]; then
    cp -p "${_UPG_SRC}/.env" "${ENV_FILE}"
    chmod 600 "${ENV_FILE}" 2>/dev/null || true
    say "    已从旧目录 ${_UPG_SRC} 继承 .env（完整保留密钥与端口配置）"
  fi
  if [ -d "${_UPG_SRC}/deploy/tls" ] && [ ! -f "${DEPLOY_DIR}/tls/server.crt" ] && [ ! -f "${DEPLOY_DIR}/tls/certs/server.crt" ]; then
    mkdir -p "${DEPLOY_DIR}/tls"
    cp -a "${_UPG_SRC}/deploy/tls/." "${DEPLOY_DIR}/tls/" 2>/dev/null || true
    say "    已从旧目录 ${_UPG_SRC} 继承 deploy/tls 证书"
  fi
fi
if [ "${PACKAGE_ROLE}" = "core" ] && [ ! -f "${ENV_FILE}" ] && [ "${ALLOW_FRESH_CORE:-0}" != "1" ]; then
  die "当前为 core 控制面轻量热更包（不含数据库与离线软件源镜像），请先将节点 1 现有 deploy/.env（及 deploy/tls/ 证书）拷入 ./deploy/，或传 UPGRADE_FROM=/opt/dsh-web bash install.sh"
fi
chmod +x "${DEPLOY_DIR}/dshctl.sh" 2>/dev/null || true
chmod a+r "${DEPLOY_DIR}/verdaccio/config.yaml" "${DEPLOY_DIR}/plugins-manifest.json" "${DEPLOY_DIR}/migration-tool.py" "${DEPLOY_DIR}/snapshot-tool.py" "${DEPLOY_DIR}/preload-tool.py" 2>/dev/null || true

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
  if [ -f "${SCRIPT_DIR}/SHA256SUMS.txt" ]; then
    _exp_img_sum="$(awk -v rel="${IMAGE_TAR}" '$2 == rel {print tolower($1); exit}' "${SCRIPT_DIR}/SHA256SUMS.txt" | tr -d '\r' || true)"
    if [ -n "${_exp_img_sum}" ]; then
      _act_img_sum="$(file_sha256 "${IMAGE_TAR}")"
      if [ -n "${_act_img_sum}" ] && [ "${_act_img_sum}" != "${_exp_img_sum}" ]; then
        die "${IMAGE_TAR} SHA256 校验失败（期望 ${_exp_img_sum}，实际 ${_act_img_sum}）"
      fi
    fi
  fi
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
  if [ "${ALLOW_FRESH_ENV:-0}" != "1" ]; then
    _EXISTING_STATE=""
    if docker ps -a --format '{{.Names}}' 2>/dev/null | grep -qx "${PROJECT_NAME}-platform-db-1"; then
      _EXISTING_STATE="容器 ${PROJECT_NAME}-platform-db-1"
    elif docker volume ls --format '{{.Name}}' 2>/dev/null | grep -qE "^(${PROJECT_NAME}_hub-data|dsh-app-data-)"; then
      _EXISTING_STATE="存量持久卷 (${PROJECT_NAME}_hub-data / dsh-app-data-*)"
    elif [ -f "/data/pgdata/PG_VERSION" ] && [ "${PREPARE_ONLY:-0}" != "1" ]; then
      _EXISTING_STATE="存量主库目录 /data/pgdata"
    fi
    if [ -n "${_EXISTING_STATE}" ]; then
      die "安全拦截：检测到宿主机已存在 ${_EXISTING_STATE}，但当前目录缺少 deploy/.env！为防重新生成随机密钥导致旧库密码失效或已加密模型密钥无法解密，请先拷入原 deploy/.env（或执行 UPGRADE_FROM=/opt/dsh-web bash install.sh）；如确认已清盘全新安装请显式传 ALLOW_FRESH_ENV=1"
    fi
  fi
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

if [ "${PREPARE_ONLY:-0}" = "1" ]; then
  _PF_TOK="$(get_env_val "${ENV_FILE}" "DSH_PLATFORM_API_TOKEN")"
  say ""
  say "============================================================"
  say " 节点 1 跨机预备已完成（镜像已导入、网络已就绪、deploy/.env 密钥已初始化）"
  say "============================================================"
  say " 节点 2 文档池共享令牌 (DSH_PLATFORM_API_TOKEN): ${_PF_TOK}"
  say " 下一步："
  say "   1) 编辑 deploy/.env 填入跨机地址 (DSH_DOCKER_HOSTS / DSH_DOC_SERVICE_URLS 等)"
  say "   2) 如开启 HTTPS，执行: bash deploy/tls/gen-intranet-cert.sh"
  say "   3) 待节点 2 (doc 包) 与节点 3~5 (worker 包) 就绪后，执行: SKIP_LOAD=1 bash install.sh"
  say "============================================================"
  exit 0
fi

FINAL_TLS="$(get_env_val "${ENV_FILE}" "DSH_TLS_ENABLE" | tr '[:upper:]' '[:lower:]')"
if [ "${FINAL_TLS}" = "1" ] || [ "${FINAL_TLS}" = "true" ] || [ "${FINAL_TLS}" = "yes" ] || [ "${FINAL_TLS}" = "on" ]; then
  FINAL_CERT="$(get_env_val "${ENV_FILE}" "DSH_TLS_CERT_FILE")"
  if [ -z "${FINAL_CERT}" ] || [ "${FINAL_CERT#/etc/dsh-tls}" != "${FINAL_CERT}" ]; then
    if [ ! -f "${DEPLOY_DIR}/tls/server.crt" ] && [ ! -f "${DEPLOY_DIR}/tls/certs/server.crt" ]; then
      die "deploy/.env 已开启 DSH_TLS_ENABLE=1 但未找到 deploy/tls/server.crt。首次安装请先执行 bash deploy/tls/gen-intranet-cert.sh；版本升级请先执行 cp -a <旧版本目录>/deploy/tls/. ./deploy/tls/"
    fi
  fi
fi

FINAL_PROFILES="${COMPOSE_PROFILES:-$(get_env_val "${ENV_FILE}" "COMPOSE_PROFILES")}"

# 升级前自动保护现有 .env 与平台/托管业务应用逻辑数据（零破坏护栏）
if [ "${IS_FRESH}" = "0" ] && [ "${SKIP_PRE_BACKUP:-0}" != "1" ]; then
  _UPG_TS="$(date +%Y%m%d-%H%M%S)"
  mkdir -p "${DEPLOY_DIR}/backups"
  cp -p "${ENV_FILE}" "${DEPLOY_DIR}/backups/.env.pre-upgrade-${_UPG_TS}" 2>/dev/null || true
  chmod 600 "${DEPLOY_DIR}/backups/.env.pre-upgrade-${_UPG_TS}" 2>/dev/null || true
  if [ -s "${DEPLOY_DIR}/migration-tool.py" ] && command -v python3 >/dev/null 2>&1 \
     && docker ps --format '{{.Names}}' 2>/dev/null | grep -qx "${PROJECT_NAME}-platform-db-1"; then
    _PRE_BAK="${DEPLOY_DIR}/backups/dsh-backup-pre-upgrade-${_UPG_TS}.tar.gz"
    say "    [升级保护] 检测到存量运行库，升级前自动留底逻辑备份: ${_PRE_BAK}"
    if ! DSH_COMPOSE_PROJECT="${PROJECT_NAME}" python3 "${DEPLOY_DIR}/migration-tool.py" export --output "${_PRE_BAK}" --exclude-media --keep 5 >/dev/null 2>&1; then
      say "    [提示] 升级前自动逻辑备份未完成（可随时手动执行 cd deploy && ./dshctl.sh export ./backups/manual.tar.gz），继续保持现有数据盘无损升级"
    fi
  fi
fi

compose_stack() {
  local stack_dir="$1"
  shift
  COMPOSE_PROFILES="${FINAL_PROFILES}" \
  DSH_COMPOSE_PROJECT="${PROJECT_NAME}" \
  DSH_INTERNAL_NETWORK="${INTERNAL_NET}" \
  DSH_EGRESS_NETWORK="${EGRESS_NET}" \
  docker compose -p "${PROJECT_NAME}" \
    -f "${DEPLOY_DIR}/stacks/${stack_dir}/compose.yml" \
    --env-file "${ENV_FILE}" "$@"
}

# ── 5. 按序离线拉起子栈（全程 --no-build，零公网访问） ───────────
if [ "${PACKAGE_ROLE}" = "core" ]; then
  say "==> [5/6] 离线热更新 04-core 核心控制面 (platform + egress-proxy + hub + mock-isc)"
  if ! compose_stack "04-core" up -d --no-build --wait; then
    say ""
    die "04-core 热更新失败。请检查日志：docker compose -p ${PROJECT_NAME} -f deploy/stacks/04-core/compose.yml --env-file deploy/.env logs --tail=80"
  fi
else
  say "==> [5/6] 按序离线启动子栈 (data -> mirrors -> llm -> market-sync -> core)"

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
fi

# ── 6. 最终就绪探针与随包扩展一体包自动上架 ───────────────────────
say "==> [6/6] 验证核心服务健康状态"
wait_platform_healthy() {
  local ok=0
  local _i
  for _i in $(seq 1 30); do
    if compose_stack "04-core" exec -T platform python3 -c \
        "import urllib.request; r=urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3); assert r.status==200" \
        >/dev/null 2>&1; then
      ok=1
      break
    fi
    sleep 2
  done
  [ "${ok}" = "1" ]
}

wait_platform_healthy || die "platform /healthz 未就绪，请检查日志：docker compose -p ${PROJECT_NAME} -f deploy/stacks/04-core/compose.yml --env-file deploy/.env logs --tail=80"

BUNDLE_FILES=()
if [ -d "${BUNDLES_DIR}" ]; then
  for _b_cand in "${BUNDLES_DIR}"/*.tgz; do
    [ -f "${_b_cand}" ] || continue
    BUNDLE_FILES+=("${_b_cand}")
  done
fi

if [ "${#BUNDLE_FILES[@]}" -gt 0 ]; then
  if [ "${SKIP_BUNDLES}" = "1" ]; then
    say "    检测到 ${#BUNDLE_FILES[@]} 个随包扩展一体包，已按 SKIP_BUNDLES=1 跳过自动上架"
  else
    say "==> [6.1] 自动检验并幂等上架随包扩展一体包 (共 ${#BUNDLE_FILES[@]} 个)"
    read -r -d '' BUNDLE_PUBLISH_PY <<'PY' || true
# __DSH_BUNDLE_PUBLISH_BEGIN__
import asyncio
import base64
import hashlib
import os
import sys
import time
import urllib.parse

if not os.environ.get("DATABASE_URL"):
    _dsn = os.environ["DSH_PLATFORM_DB_DSN"]
    _pw = urllib.parse.quote(os.environ["DSH_PLATFORM_DB_PASSWORD"], safe="")
    os.environ["DATABASE_URL"] = _dsn.replace("platform@", f"platform:{_pw}@", 1)

import httpx
from fastapi import FastAPI
import app.main as main_mod
from app.catalog import (
    extract_native_presets_from_tgz,
    extract_tgz_manifest,
    normalize_plugin_tgz_for_intranet,
    register_catalog_routes,
    split_tgz_frontend_and_service,
    unpublish_from_registry,
)


def _fail(msg: str) -> "NoReturn":
    sys.stderr.write(f"{msg}\n")
    sys.exit(1)


bundle_file = sys.argv[1]
init_vis = (sys.argv[2] if len(sys.argv) > 2 else "").strip()
raw_bytes = sys.stdin.buffer.read()
if not raw_bytes:
    _fail(f"{bundle_file} 内容为空")

try:
    manifest = extract_tgz_manifest(raw_bytes)
    pkg = str(manifest.get("name") or "").strip()
    version = str(manifest.get("version") or "").strip()
    dsh = manifest.get("dsh") if isinstance(manifest.get("dsh"), dict) else {}
    frontend_data, service_tar, be_cfg = split_tgz_frontend_and_service(raw_bytes, pkg, dsh)
    norm_frontend, norm_manifest, _ = normalize_plugin_tgz_for_intranet(frontend_data, dict(manifest))
    native_presets = extract_native_presets_from_tgz(norm_frontend, norm_manifest)
except Exception as exc:
    _fail(f"解析扩展包 {bundle_file} 失败: {exc}")

expected_sha256 = hashlib.sha256(norm_frontend).hexdigest()
expected_integrity = "sha512-" + base64.b64encode(hashlib.sha512(norm_frontend).digest()).decode("ascii")

main_mod.audit_store.ensure()
main_mod.egress_store.ensure()
main_mod.service_store.ensure()
main_mod.catalog_store.ensure()

reg = os.environ.get("DSH_NPM_REGISTRY", "http://verdaccio:4873").rstrip("/")
quoted_pkg = urllib.parse.quote(pkg, safe="@/")
existing = main_mod.catalog_store.get_item(pkg)

reg_has_same = False
reg_has_diff_same_ver = False
try:
    r_doc = httpx.get(f"{reg}/{quoted_pkg}", timeout=5.0)
    if r_doc.status_code == 200:
        v_meta = ((r_doc.json().get("versions") or {}).get(version)) or {}
        if v_meta:
            dist_int = str((v_meta.get("dist") or {}).get("integrity") or "")
            if dist_int == expected_integrity:
                reg_has_same = True
            else:
                reg_has_diff_same_ver = True
except httpx.HTTPError:
    pass

svc_ready = True
if service_tar is not None:
    svc_info = main_mod.service_store.get(be_cfg["service_name"])
    svc_ready = False
    if svc_info and svc_info.get("url"):
        try:
            hr = httpx.get(f"{svc_info['url'].rstrip('/')}{be_cfg['healthz']}", timeout=3.0)
            svc_ready = hr.status_code == 200
        except httpx.HTTPError:
            svc_ready = False

presets_ready = True
for np in native_presets:
    pid = str(np.get("presetId") or "").strip()
    if pid and main_mod.catalog_store.get_item(f"preset-{pid}") is None:
        presets_ready = False
        break

if (
    existing is not None
    and existing.get("version") == version
    and str((existing.get("spec") or {}).get("tarballSha256") or "") == expected_sha256
    and reg_has_same
    and svc_ready
    and presets_ready
):
    cat = existing.get("category") or "app"
    print(f"DSH_BUNDLE_RESULT|skipped|{pkg}|{version}||{cat}|{expected_sha256[:12]}", flush=True)
    sys.exit(0)

if service_tar is not None:
    g_url = (
        os.environ.get("DSH_GUARDIAN_URL")
        or os.environ.get("DSH_RUNNER_URL")
        or "http://hub:8091"
    ).rstrip("/")
    pf_tok = main_mod.SERVICE_TOKEN
    g_ok = False
    for _ in range(30):
        try:
            gr = httpx.get(
                f"{g_url}/apps/status",
                headers={"Authorization": f"Bearer {pf_tok}"},
                timeout=2.0,
            )
            if gr.status_code == 200:
                g_ok = True
                break
        except httpx.HTTPError:
            pass
        time.sleep(1.0)
    if not g_ok:
        _fail(f"等待容器编排守护服务 ({g_url}) 就绪超时")

replaced_same_ver = False
if reg_has_diff_same_ver:
    ok_unpub, _, unpub_msg = unpublish_from_registry(pkg, reg, version=version)
    if not ok_unpub:
        _fail(f"清理同版本旧包失败 ({pkg}@{version}): {unpub_msg}")
    replaced_same_ver = True

cli_app = FastAPI()
register_catalog_routes(
    cli_app,
    "",
    catalog=main_mod.catalog_store,
    egress=main_mod.egress_store,
    services=main_mod.service_store,
    audit=main_mod.audit_store,
    identify=lambda _req: ("system", "browser"),
    roles_of=lambda _u: {"platform-admin"},
    service_token=main_mod.SERVICE_TOKEN,
    gateway_url_fn=lambda: main_mod._LITELLM,
    master_key=main_mod._LITELLM_KEY,
    default_model_fn=main_mod._default_chat_model_id,
)

req_url = "/api/admin/catalog"
if existing is None and init_vis:
    req_url = f"/api/admin/catalog?visibility_mode={urllib.parse.quote(init_vis, safe='')}"


async def _do_publish():
    transport = httpx.ASGITransport(app=cli_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://internal.local", timeout=180.0) as client:
        return await client.post(
            req_url,
            content=raw_bytes,
            headers={"Content-Type": "application/gzip"},
        )


resp = asyncio.run(_do_publish())
if resp.status_code != 200:
    try:
        detail = resp.json().get("error") or resp.text[:300]
    except Exception:
        detail = resp.text[:300]
    _fail(f"HTTP {resp.status_code}: {detail}")

body = resp.json()
prev_ver = str(existing.get("version") or "") if existing else ""
if existing is None:
    action = "installed"
elif replaced_same_ver or prev_ver == version:
    action = "refreshed"
else:
    action = "upgraded"
out_pkg = str(body.get("name") or pkg)
out_ver = str(body.get("version") or version)
out_cat = str(body.get("category") or "app")
print(f"DSH_BUNDLE_RESULT|{action}|{out_pkg}|{out_ver}|{prev_ver}|{out_cat}|{expected_sha256[:12]}", flush=True)
# __DSH_BUNDLE_PUBLISH_END__
PY

    CHANGED_BUNDLES=0
    SKIPPED_BUNDLES=0
    for b_tgz in "${BUNDLE_FILES[@]}"; do
      b_name="$(basename "${b_tgz}")"
      if [ -f "${SCRIPT_DIR}/SHA256SUMS.txt" ]; then
        expected_sum="$(awk -v rel="bundles/${b_name}" '$2 == rel {print tolower($1); exit}' "${SCRIPT_DIR}/SHA256SUMS.txt" | tr -d '\r' || true)"
        if [ -n "${expected_sum}" ]; then
          actual_sum="$(file_sha256 "${b_tgz}")"
          if [ -n "${actual_sum}" ] && [ "${actual_sum}" != "${expected_sum}" ]; then
            die "随包扩展一体包 bundles/${b_name} SHA256 校验失败（期望 ${expected_sum}，实际 ${actual_sum}）"
          fi
        fi
      fi
      say "    正在处理随包扩展一体包: ${b_name} ..."
      if ! PUB_OUT="$(compose_stack "04-core" exec -T platform python3 -c "${BUNDLE_PUBLISH_PY}" "${b_name}" "${BUNDLE_VISIBILITY:-}" < "${b_tgz}" 2>&1)"; then
        die "随包扩展一体包 ${b_name} 自动上架失败: ${PUB_OUT}"
      fi
      RES_LINE="$(printf '%s\n' "${PUB_OUT}" | grep '^DSH_BUNDLE_RESULT|' | tail -n 1 || true)"
      if [ -z "${RES_LINE}" ]; then
        die "随包扩展一体包 ${b_name} 未返回有效上架结果: ${PUB_OUT}"
      fi
      IFS='|' read -r _b_tag b_action b_pkg b_ver b_prev b_cat b_sha <<< "${RES_LINE}"
      case "${b_action}" in
        installed)
          say "    -> [首次上架] ${b_pkg}@${b_ver} (分类: ${b_cat}, SHA256: ${b_sha})"
          CHANGED_BUNDLES=$((CHANGED_BUNDLES + 1))
          ;;
        upgraded)
          say "    -> [平滑升级] ${b_pkg}: ${b_prev} -> ${b_ver} (分类: ${b_cat}, 已保留现有人员授权)"
          CHANGED_BUNDLES=$((CHANGED_BUNDLES + 1))
          ;;
        refreshed)
          say "    -> [平滑更新] ${b_pkg}@${b_ver} (SHA256: ${b_sha}, 已保留现有人员授权)"
          CHANGED_BUNDLES=$((CHANGED_BUNDLES + 1))
          ;;
        skipped)
          say "    -> [已就绪/跳过] ${b_pkg}@${b_ver} (SHA256: ${b_sha} 一致，幂等跳过)"
          SKIPPED_BUNDLES=$((SKIPPED_BUNDLES + 1))
          ;;
        *)
          die "随包扩展一体包 ${b_name} 返回未知状态: ${RES_LINE}"
          ;;
      esac
    done

    if [ "${CHANGED_BUNDLES}" -gt 0 ]; then
      compose_stack "04-core" restart platform >/dev/null
      wait_platform_healthy || die "扩展一体包上架后 platform /healthz 复核未就绪"
      say "    随包扩展一体包自动上架完成：新增/更新 ${CHANGED_BUNDLES} 个，幂等跳过 ${SKIPPED_BUNDLES} 个"
    else
      say "    随包扩展一体包核验完成：全部 ${SKIPPED_BUNDLES} 个均已是最新状态（幂等跳过）"
    fi
  fi
fi

if [ -d "${PRELOAD_DIR}" ] && [ -s "${DEPLOY_DIR}/preload-tool.py" ]; then
  PRELOAD_HAS_PAYLOAD=0
  for _psub in apps bundles skills mcps presets services; do
    if [ -d "${PRELOAD_DIR}/${_psub}" ]; then
      for _pf in "${PRELOAD_DIR}/${_psub}"/*; do
        if [ -f "${_pf}" ]; then
          PRELOAD_HAS_PAYLOAD=1
          break 2
        fi
      done
    fi
  done
  if [ "${PRELOAD_HAS_PAYLOAD}" = "1" ]; then
    if [ "${SKIP_PRELOAD}" = "1" ]; then
      say "    检测到待预装目录 ${PRELOAD_DIR}，已按 SKIP_PRELOAD=1 跳过自动装载"
    elif command -v python3 >/dev/null 2>&1; then
      say "==> [6.2] 自动幂等装载离线预装目录 (${PRELOAD_DIR})"
      if ! DSH_COMPOSE_PROJECT="${PROJECT_NAME}" python3 "${DEPLOY_DIR}/preload-tool.py" --dir "${PRELOAD_DIR}" --env-file "${ENV_FILE}" --visibility "${PRELOAD_VISIBILITY:-assigned}"; then
        die "离线预装目录 ${PRELOAD_DIR} 自动装载存在失败项，请检查上方 JSON 报告后可重试: cd deploy && ./dshctl.sh preload ${PRELOAD_DIR}"
      fi
    else
      die "检测到 ${PRELOAD_DIR} 内有待预装项，但宿主机缺少 python3；请安装 python3 后重试: cd deploy && ./dshctl.sh preload ${PRELOAD_DIR}"
    fi
  fi
fi

CONTAINER_TIME="$(compose_stack "04-core" exec -T platform date '+%Y-%m-%d %H:%M:%S %Z' 2>/dev/null || echo '未知')"

say ""
say "============================================================"
say " 渝电小信（dsh-web-intranet）离线部署完成！"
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
