#!/usr/bin/env bash
# 在 macOS (Apple Silicon / Intel) 或 Linux 构建机上一键构建并导出内网离线全量部署包（linux/amd64 单平台镜像）。
#
# 用法：
#   bash deploy/build-offline.sh                                # 构建全部 10 个 linux/amd64 镜像并封装离线包
#   SKIP_BUILD=1 bash deploy/build-offline.sh                   # 本地已构建好全部镜像时，跳过构建仅重新封装部署包
#   EXTRA_BUNDLES_DIR=/path/to/bundles bash deploy/build-offline.sh  # 可选：附带已构建好的标准扩展一体包 .tgz 至 bundles/
#   IDP=isc ISC_MODE=cas_direct ACCESS_MODE=open bash deploy/build-offline.sh
#
# 产物：
#   deploy/offline-dist/dsh-web-offline-<VERSION>-amd64.tar
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
if [ -z "${VERSION:-}" ]; then
  VERSION="$(grep -E '^version[[:space:]]*=[[:space:]]*"' "${REPO_ROOT}/pyproject.toml" 2>/dev/null | head -n 1 | cut -d'"' -f2 || true)"
  VERSION="${VERSION:-1.0.0}"
fi
OUT_DIR="${OUT_DIR:-${SCRIPT_DIR}/offline-dist}"
ENV_EXAMPLE_FILE="${ENV_EXAMPLE_FILE:-${SCRIPT_DIR}/.env.example}"
if [ -z "${INSTANCE_IMAGE:-}" ]; then
  INSTANCE_IMAGE="$(grep -E '^DSH_INSTANCE_IMAGE=' "${ENV_EXAMPLE_FILE}" 2>/dev/null | tail -n 1 | cut -d= -f2- | tr -d '\r' | sed 's/^[[:space:]]*//;s/[[:space:]]*$//' || true)"
  INSTANCE_IMAGE="${INSTANCE_IMAGE:-dsh-web-instance:0.2.2-rc.2}"
fi
PKG="dsh-web-offline-${VERSION}-amd64"
STAGE="${OUT_DIR}/${PKG}"
BUNDLE="${OUT_DIR}/${PKG}.tar"

IDP="${IDP:-}"
ISC_MODE="${ISC_MODE:-cas_direct}"
ISC_BASE="${ISC_BASE:-http://isc.cq.sgcc.com.cn/isc_sso}"
PORTAL_BASE="${PORTAL_BASE:-http://portal.cq.sgcc.com.cn}"
VERIFY_SERVICE="${VERIFY_SERVICE:-http://mh.cq.sgcc.com.cn/cris_login.jsp}"
ACCESS_MODE="${ACCESS_MODE:-}"
PLATFORM_ADMINS="${PLATFORM_ADMINS:-}"

export COPYFILE_DISABLE=1

ALL_IMAGES=(
  "postgres:16-alpine"
  "verdaccio/verdaccio:6"
  "dsh-web-pypi:local"
  "dsh-web-model-gateway:local"
  "dsh-web-hub:local"
  "dsh-web-platform:local"
  "dsh-web-doc-service:local"
  "dsh-web-egress-proxy:local"
  "dsh-web-mock-isc:local"
  "${INSTANCE_IMAGE}"
)

PY_BIN="${PY_BIN:-${REPO_ROOT}/.venv/bin/python}"
if [ ! -x "${PY_BIN}" ]; then
  PY_BIN="$(command -v python3 || command -v python)"
fi

echo "==> [0/5] 编译前端青衡组件库与内置工作台插件"
node "${SCRIPT_DIR}/instance/ui-kit/build.mjs"
node "${SCRIPT_DIR}/instance/plugins/build.mjs"

build_amd64() {
  local tag="$1"
  local ctx="$2"
  shift 2
  echo "    -> build ${tag} (linux/amd64)"
  docker buildx build \
    --platform linux/amd64 \
    --provenance=false \
    --sbom=false \
    --load \
    -t "${tag}" \
    "$@" \
    "${ctx}"
}

echo "==> [1/5] 准备与构建全部 ${#ALL_IMAGES[@]} 个 linux/amd64 单平台镜像"
if [ "${SKIP_BUILD:-0}" = "1" ]; then
  for img in "${ALL_IMAGES[@]}"; do
    if ! docker image inspect "${img}" >/dev/null 2>&1; then
      echo "[ERROR] 镜像 ${img} 不存在，请去掉 SKIP_BUILD=1 重跑。" >&2
      exit 1
    fi
  done
  echo "    已跳过构建（本地 ${#ALL_IMAGES[@]} 个镜像全部存在）"
else
  for base_img in "postgres:16-alpine" "verdaccio/verdaccio:6"; do
    echo "    -> pull ${base_img} (linux/amd64)"
    docker pull --platform linux/amd64 "${base_img}"
  done

  build_amd64 "dsh-web-pypi:local"          "${SCRIPT_DIR}/pypi"
  build_amd64 "dsh-web-model-gateway:local" "${SCRIPT_DIR}/model-gateway"
  build_amd64 "dsh-web-hub:local"           "${SCRIPT_DIR}/hub"
  build_amd64 "dsh-web-platform:local"      "${SCRIPT_DIR}/platform"
  build_amd64 "dsh-web-doc-service:local"   "${SCRIPT_DIR}/doc-service" --build-context "deploy_root=${SCRIPT_DIR}"
  build_amd64 "dsh-web-egress-proxy:local"  "${SCRIPT_DIR}/egress-proxy"
  build_amd64 "dsh-web-mock-isc:local"      "${SCRIPT_DIR}/mock-isc"
  build_amd64 "${INSTANCE_IMAGE}"           "${SCRIPT_DIR}/instance"    --build-context "deploy_root=${SCRIPT_DIR}"
fi

echo "==> [2/5] 导出并压缩镜像为 dsh-web-images.tar.gz"
rm -rf "${STAGE}"
mkdir -p "${STAGE}" "${OUT_DIR}"
docker save "${ALL_IMAGES[@]}" | gzip -1 > "${STAGE}/dsh-web-images.tar.gz"
ls -lh "${STAGE}/dsh-web-images.tar.gz"

echo "==> [3/5] 组装离线净化版 deploy/ 配置、公文字体配置、install.sh 与说明文档"
mkdir -p "${STAGE}/deploy/verdaccio" "${STAGE}/bundles"
for f in .env.example dshctl.sh docker-compose.yml plugins-manifest.json migration-tool.py; do
  cp "${SCRIPT_DIR}/${f}" "${STAGE}/deploy/${f}"
done
if grep -qE '^DSH_INSTANCE_IMAGE=' "${STAGE}/deploy/.env.example" 2>/dev/null; then
  awk -v v="${INSTANCE_IMAGE}" '
    index($0, "DSH_INSTANCE_IMAGE=") == 1 { print "DSH_INSTANCE_IMAGE=" v; next }
    { print }
  ' "${STAGE}/deploy/.env.example" > "${STAGE}/deploy/.env.example.tmp"
  mv "${STAGE}/deploy/.env.example.tmp" "${STAGE}/deploy/.env.example"
fi
cp "${SCRIPT_DIR}/verdaccio/config.yaml" "${STAGE}/deploy/verdaccio/config.yaml"
cp -R "${SCRIPT_DIR}/fonts" "${STAGE}/deploy/fonts"
if [ -d "${SCRIPT_DIR}/tls" ]; then
  mkdir -p "${STAGE}/deploy/tls"
  cp -f "${SCRIPT_DIR}/tls/"*.sh "${STAGE}/deploy/tls/" 2>/dev/null || true
fi
cp -R "${SCRIPT_DIR}/stacks" "${STAGE}/deploy/stacks"

"${PY_BIN}" - "${STAGE}" <<'PY'
import pathlib, sys, yaml

stage = pathlib.Path(sys.argv[1])
stacks = stage / 'deploy' / 'stacks'

for yml_path in sorted(stacks.glob('*/compose.yml')):
    data = yaml.safe_load(yml_path.read_text(encoding='utf-8'))
    services = data.get('services') or {}
    services.pop('mock-llm', None)
    services.pop('instance-image', None)
    for svc_name, svc in list(services.items()):
        if not isinstance(svc, dict):
            continue
        svc.pop('build', None)
        svc['pull_policy'] = 'never'
        if svc_name == 'market-sync':
            svc.pop('depends_on', None)
        env = svc.get('environment')
        if isinstance(env, dict):
            env.setdefault('TZ', 'Asia/Shanghai')
        elif env is None:
            svc['environment'] = {'TZ': 'Asia/Shanghai'}
    nets = data.get('networks') or {}
    if 'internal' in nets and isinstance(nets['internal'], dict):
        nets['internal']['name'] = '${DSH_INTERNAL_NETWORK:-dsh-web-internal}'
    if 'egress' in nets and isinstance(nets['egress'], dict):
        nets['egress']['name'] = '${DSH_EGRESS_NETWORK:-dsh-web-egress}'
    yml_path.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
        encoding='utf-8',
        newline='\n',
    )

for rel in ('deploy/dshctl.sh', 'deploy/migration-tool.py', 'deploy/.env.example', 'deploy/docker-compose.yml'):
    p = stage / rel
    if p.is_file():
        p.write_bytes(p.read_bytes().replace(b'\r\n', b'\n'))
print('    Offline compose stacks sanitized OK')
PY

if [ -n "${IDP}${ACCESS_MODE}${PLATFORM_ADMINS}" ]; then
  {
    echo ""
    echo "# ---- 离线交付包预置认证与准入配置（首次 install.sh 自动生效，可按需编辑 deploy/.env） ----"
    if [ -n "${IDP}" ]; then
      echo "DSH_IDP=${IDP}"
      if [ "${IDP}" = "isc" ]; then
        echo "DSH_ISC_MODE=${ISC_MODE}"
        echo "DSH_ISC_BASE=${ISC_BASE}"
        echo "DSH_ISC_PUBLIC_BASE=${ISC_BASE}"
        echo "DSH_PORTAL_BASE=${PORTAL_BASE}"
        echo "DSH_ISC_VERIFY_SERVICE=${VERIFY_SERVICE}"
        echo "DSH_ISC_JIT_PROVISION=1"
        echo "DSH_ISC_LOGOUT_PARAM=service"
      fi
    fi
    [ -n "${ACCESS_MODE}" ] && echo "DSH_DEFAULT_ACCESS_MODE=${ACCESS_MODE}"
    [ -n "${PLATFORM_ADMINS}" ] && echo "DSH_PLATFORM_ADMINS=${PLATFORM_ADMINS}"
  } >> "${STAGE}/deploy/.env.example"
fi

if [ -n "${EXTRA_BUNDLES_DIR:-}" ] && [ -d "${EXTRA_BUNDLES_DIR}" ]; then
  for b_tgz in "${EXTRA_BUNDLES_DIR}"/*.tgz; do
    [ -f "${b_tgz}" ] || continue
    cp "${b_tgz}" "${STAGE}/bundles/"
    echo "    已随包附带扩展一体包: $(basename "${b_tgz}")"
  done
fi

printf '%s\n' "${ALL_IMAGES[@]}" > "${STAGE}/images.txt"
for f in install.sh 部署说明.md; do
  sed "s/dsh-web-offline-1\.0\.0-amd64/${PKG}/g" "${SCRIPT_DIR}/offline/${f}" | tr -d '\r' > "${STAGE}/${f}"
done
chmod +x "${STAGE}/install.sh" "${STAGE}/deploy/dshctl.sh"

echo "==> [4/5] 生成 SHA256SUMS.txt 完整性清单"
"${PY_BIN}" - "${STAGE}" <<'PY'
import hashlib, pathlib, sys

stage = pathlib.Path(sys.argv[1])
lines = []
for rel in ('dsh-web-images.tar.gz', 'images.txt', 'install.sh', 'deploy/plugins-manifest.json'):
    h = hashlib.sha256((stage / rel).read_bytes()).hexdigest()
    lines.append(f'{h}  {rel}')
for bdl in sorted((stage / 'bundles').glob('*.tgz')):
    h = hashlib.sha256(bdl.read_bytes()).hexdigest()
    lines.append(f'{h}  bundles/{bdl.name}')
(stage / 'SHA256SUMS.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
PY

echo "==> [5/5] 封装最终分发包 ${BUNDLE}（PAX UTF-8 + 标准 Unix 权限）"
rm -f "${BUNDLE}"
"${PY_BIN}" - "${STAGE}" "${BUNDLE}" <<'PY'
import pathlib, sys, tarfile

stage = pathlib.Path(sys.argv[1])
bundle = pathlib.Path(sys.argv[2])

def _filter(ti: tarfile.TarInfo) -> tarfile.TarInfo | None:
    if '/._' in ti.name or ti.name.endswith('.DS_Store'):
        return None
    ti.uid = 0
    ti.gid = 0
    ti.uname = 'root'
    ti.gname = 'root'
    if ti.isdir() or ti.name.endswith('.sh'):
        ti.mode = 0o755
    else:
        ti.mode = 0o644
    return ti

with tarfile.open(bundle, 'w', format=tarfile.PAX_FORMAT) as tf:
    tf.add(stage, arcname=stage.name, filter=_filter)
PY
rm -rf "${STAGE}"
ls -lh "${BUNDLE}"
echo "==> 完成！将 ${BUNDLE} 拷入内网服务器后执行：tar -xf ${PKG}.tar && cd ${PKG} && bash install.sh"
