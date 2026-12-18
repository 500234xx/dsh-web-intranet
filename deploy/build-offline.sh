#!/usr/bin/env bash
# 在 macOS (Apple Silicon / Intel) 或 Linux 构建机上一键构建并导出内网离线部署包（linux/amd64 单平台镜像）。
# 支持按五节点集群不同用途分包构建（split / control / doc / worker / core），同时保留单包全量模式（all）。
#
# 用法：
#   ROLE=split bash deploy/build-offline.sh                     # 生产推荐：一次构建镜像，同时产出 control / doc / worker 三套分角色包
#   ROLE=control bash deploy/build-offline.sh                   # 仅打节点 1 主控与网关包（10 镜像，不含本地 doc-service）
#   ROLE=doc bash deploy/build-offline.sh                       # 仅打节点 2 公共文档引擎包（1 镜像：dsh-web-doc-service）
#   ROLE=worker bash deploy/build-offline.sh                    # 仅打节点 3~5 员工隔离容器计算包（1 镜像：dsh-web-instance）
#   ROLE=core bash deploy/build-offline.sh                      # 仅打节点 1 控制面轻量热更包（4 镜像：hub + platform + univer-collab + egress-proxy）
#   bash deploy/build-offline.sh                                # 默认 ROLE=all：打 11 镜像合一全量包（兼容单机演练与归档）
#   SKIP_BUILD=1 ROLE=split bash deploy/build-offline.sh        # 本地镜像已就绪时跳过构建，直接按角色分包导出
#   EXTRA_BUNDLES_DIR=/path/to/bundles ROLE=split bash deploy/build-offline.sh
#   IDP=isc ISC_MODE=cas_direct ACCESS_MODE=open ROLE=split bash deploy/build-offline.sh
#
# 产物（输出至 OUT_DIR，默认 deploy/offline-dist/）：
#   ROLE=split   -> dsh-web-offline-{control,doc,worker}-<VERSION>-amd64.tar
#   ROLE=control -> dsh-web-offline-control-<VERSION>-amd64.tar
#   ROLE=doc     -> dsh-web-offline-doc-<VERSION>-amd64.tar
#   ROLE=worker  -> dsh-web-offline-worker-<VERSION>-amd64.tar
#   ROLE=core    -> dsh-web-offline-core-<VERSION>-amd64.tar
#   ROLE=all     -> dsh-web-offline-<VERSION>-amd64.tar
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

ROLE="${ROLE:-all}"
while [ $# -gt 0 ]; do
  case "$1" in
    --role)
      [ $# -ge 2 ] || { echo "[ERROR] --role 需要参数 (all|split|control|doc|worker|core)" >&2; exit 2; }
      ROLE="$2"
      shift 2
      ;;
    --role=*)
      ROLE="${1#--role=}"
      shift
      ;;
    --skip-build)
      SKIP_BUILD=1
      shift
      ;;
    --version)
      [ $# -ge 2 ] || { echo "[ERROR] --version 需要版本号参数" >&2; exit 2; }
      VERSION="$2"
      shift 2
      ;;
    --version=*)
      VERSION="${1#--version=}"
      shift
      ;;
    --out-dir)
      [ $# -ge 2 ] || { echo "[ERROR] --out-dir 需要目录参数" >&2; exit 2; }
      OUT_DIR="$2"
      shift 2
      ;;
    --out-dir=*)
      OUT_DIR="${1#--out-dir=}"
      shift
      ;;
    -h|--help)
      sed -n '2,23p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *)
      echo "[ERROR] 未知参数: $1（支持 --role all|split|control|doc|worker|core, --skip-build, --version, --out-dir）" >&2
      exit 2
      ;;
  esac
done

case "${ROLE}" in
  all|split|control|doc|worker|core) ;;
  *)
    echo "[ERROR] 非法 ROLE='${ROLE}'（可选: all | split | control | doc | worker | core）" >&2
    exit 2
    ;;
esac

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

IDP="${IDP:-isc}"
ISC_MODE="${ISC_MODE:-cas_direct}"
ISC_BASE="${ISC_BASE:-http://cas.cq.sgcc.com.cn}"
PORTAL_BASE="${PORTAL_BASE:-http://portalnew.cq.sgcc.com.cn}"
VERIFY_SERVICE="${VERIFY_SERVICE:-http://tbbb.cq.sgcc.com.cn:80/report_main}"
ACCESS_MODE="${ACCESS_MODE:-all}"
PLATFORM_ADMINS="${PLATFORM_ADMINS:-}"

export COPYFILE_DISABLE=1

ALL_IMAGES=(
  "postgres:16-alpine"
  "verdaccio/verdaccio:6"
  "dsh-web-pypi:local"
  "dsh-web-model-gateway:local"
  "dsh-web-hub:local"
  "dsh-web-platform:local"
  "dsh-web-univer-collab:local"
  "dsh-web-doc-service:local"
  "dsh-web-egress-proxy:local"
  "dsh-web-mock-isc:local"
  "${INSTANCE_IMAGE}"
)

CONTROL_IMAGES=(
  "postgres:16-alpine"
  "verdaccio/verdaccio:6"
  "dsh-web-pypi:local"
  "dsh-web-model-gateway:local"
  "dsh-web-hub:local"
  "dsh-web-platform:local"
  "dsh-web-univer-collab:local"
  "dsh-web-egress-proxy:local"
  "dsh-web-mock-isc:local"
  "${INSTANCE_IMAGE}"
)

DOC_IMAGES=(
  "dsh-web-doc-service:local"
)

WORKER_IMAGES=(
  "${INSTANCE_IMAGE}"
)

CORE_IMAGES=(
  "dsh-web-hub:local"
  "dsh-web-platform:local"
  "dsh-web-univer-collab:local"
  "dsh-web-egress-proxy:local"
)

case "${ROLE}" in
  all|split) REQUIRED_IMAGES=("${ALL_IMAGES[@]}") ;;
  control)   REQUIRED_IMAGES=("${CONTROL_IMAGES[@]}") ;;
  doc)       REQUIRED_IMAGES=("${DOC_IMAGES[@]}") ;;
  worker)    REQUIRED_IMAGES=("${WORKER_IMAGES[@]}") ;;
  core)      REQUIRED_IMAGES=("${CORE_IMAGES[@]}") ;;
esac

if [ "${ROLE}" = "split" ]; then
  TARGET_ROLES=("control" "doc" "worker")
else
  TARGET_ROLES=("${ROLE}")
fi

PY_BIN="${PY_BIN:-${REPO_ROOT}/.venv/bin/python}"
if [ ! -x "${PY_BIN}" ]; then
  PY_BIN="$(command -v python3 || command -v python)"
fi

needs_image() {
  local needle="$1"
  local item
  for item in "${REQUIRED_IMAGES[@]}"; do
    if [ "${item}" = "${needle}" ]; then
      return 0
    fi
  done
  return 1
}

if [ "${SKIP_BUILD:-0}" = "1" ]; then
  echo "==> [0/5] 已设置 SKIP_BUILD=1，跳过前端插件编译"
elif needs_image "${INSTANCE_IMAGE}"; then
  echo "==> [0/5] 编译前端青衡组件库与内置工作台插件"
  node "${SCRIPT_DIR}/instance/ui-kit/build.mjs"
  node "${SCRIPT_DIR}/instance/plugins/build.mjs"
else
  echo "==> [0/5] 当前角色 (${ROLE}) 不含工作台实例镜像，跳过前端插件编译"
fi

build_amd64() {
  local tag="$1"
  local ctx="$2"
  shift 2
  local attempt
  echo "    -> build ${tag} (linux/amd64)"
  for attempt in 1 2 3; do
    if docker buildx build \
      --platform linux/amd64 \
      --provenance=false \
      --sbom=false \
      --load \
      -t "${tag}" \
      "$@" \
      "${ctx}"; then
      return 0
    fi
    if [ "${attempt}" -lt 3 ]; then
      echo "    [WARN] ${tag} 构建遇到瞬时错误（第 ${attempt}/3 次），4 秒后重试..." >&2
      sleep 4
    fi
  done
  return 1
}

echo "==> [1/5] 准备与构建目标角色 (${ROLE}) 所需的 ${#REQUIRED_IMAGES[@]} 个 linux/amd64 单平台镜像"
if [ "${SKIP_BUILD:-0}" = "1" ]; then
  for img in "${REQUIRED_IMAGES[@]}"; do
    if ! docker image inspect "${img}" >/dev/null 2>&1; then
      echo "[ERROR] 镜像 ${img} 不存在，请去掉 SKIP_BUILD=1 重跑。" >&2
      exit 1
    fi
  done
  echo "    已跳过构建（本地 ${#REQUIRED_IMAGES[@]} 个目标镜像全部存在）"
else
  for base_img in "postgres:16-alpine" "verdaccio/verdaccio:6"; do
    if needs_image "${base_img}"; then
      echo "    -> pull ${base_img} (linux/amd64)"
      docker pull --platform linux/amd64 "${base_img}"
    fi
  done

  needs_image "dsh-web-pypi:local"          && build_amd64 "dsh-web-pypi:local"          "${SCRIPT_DIR}/pypi"
  needs_image "dsh-web-model-gateway:local" && build_amd64 "dsh-web-model-gateway:local" "${SCRIPT_DIR}/model-gateway"
  needs_image "dsh-web-hub:local"           && build_amd64 "dsh-web-hub:local"           "${SCRIPT_DIR}/hub"
  needs_image "dsh-web-platform:local"      && build_amd64 "dsh-web-platform:local"      "${SCRIPT_DIR}/platform"
  needs_image "dsh-web-univer-collab:local" && build_amd64 "dsh-web-univer-collab:local" "${SCRIPT_DIR}/univer-collab"
  needs_image "dsh-web-doc-service:local"   && build_amd64 "dsh-web-doc-service:local"   "${SCRIPT_DIR}/doc-service" --build-context "deploy_root=${SCRIPT_DIR}"
  needs_image "dsh-web-egress-proxy:local"  && build_amd64 "dsh-web-egress-proxy:local"  "${SCRIPT_DIR}/egress-proxy"
  needs_image "dsh-web-mock-isc:local"      && build_amd64 "dsh-web-mock-isc:local"      "${SCRIPT_DIR}/mock-isc" --build-context "deploy_root=${SCRIPT_DIR}"
  needs_image "${INSTANCE_IMAGE}"           && build_amd64 "${INSTANCE_IMAGE}"           "${SCRIPT_DIR}/instance"    --build-context "deploy_root=${SCRIPT_DIR}"
fi

BUILT_BUNDLES=()

package_one_role() {
  local cur_role="$1"
  local pkg stage bundle
  local -a role_images=()

  case "${cur_role}" in
    all)
      pkg="dsh-web-offline-${VERSION}-amd64"
      role_images=("${ALL_IMAGES[@]}")
      ;;
    control)
      pkg="dsh-web-offline-control-${VERSION}-amd64"
      role_images=("${CONTROL_IMAGES[@]}")
      ;;
    doc)
      pkg="dsh-web-offline-doc-${VERSION}-amd64"
      role_images=("${DOC_IMAGES[@]}")
      ;;
    worker)
      pkg="dsh-web-offline-worker-${VERSION}-amd64"
      role_images=("${WORKER_IMAGES[@]}")
      ;;
    core)
      pkg="dsh-web-offline-core-${VERSION}-amd64"
      role_images=("${CORE_IMAGES[@]}")
      ;;
  esac

  stage="${OUT_DIR}/${pkg}"
  bundle="${OUT_DIR}/${pkg}.tar"

  echo ""
  echo "==> [2/5] (${cur_role}) 导出并压缩 ${#role_images[@]} 个镜像 -> ${pkg}/dsh-web-images.tar.gz"
  rm -rf "${stage}"
  mkdir -p "${stage}" "${OUT_DIR}"
  if command -v pigz >/dev/null 2>&1; then
    docker save "${role_images[@]}" | pigz -1 > "${stage}/dsh-web-images.tar.gz"
  else
    docker save "${role_images[@]}" | gzip -1 > "${stage}/dsh-web-images.tar.gz"
  fi
  ls -lh "${stage}/dsh-web-images.tar.gz"

  echo "==> [3/5] (${cur_role}) 组装角色专属编排文件、安装脚本与说明文档"
  printf '%s\n' "${cur_role}" > "${stage}/ROLE.txt"
  printf '%s\n' "${role_images[@]}" > "${stage}/images.txt"
  sed "s/-1\.0\.0-amd64/-${VERSION}-amd64/g" "${SCRIPT_DIR}/offline/部署说明.md" | tr -d '\r' > "${stage}/部署说明.md"

  case "${cur_role}" in
    all|control|core)
      mkdir -p "${stage}/deploy/verdaccio" "${stage}/bundles" "${stage}/preload"
      cp "${SCRIPT_DIR}/offline/preload/README.md" "${stage}/preload/README.md" 2>/dev/null || true
      for f in .env.example dshctl.sh docker-compose.yml plugins-manifest.json migration-tool.py snapshot-tool.py preload-tool.py; do
        cp "${SCRIPT_DIR}/${f}" "${stage}/deploy/${f}"
      done
      if grep -qE '^DSH_INSTANCE_IMAGE=' "${stage}/deploy/.env.example" 2>/dev/null; then
        awk -v v="${INSTANCE_IMAGE}" '
          index($0, "DSH_INSTANCE_IMAGE=") == 1 { print "DSH_INSTANCE_IMAGE=" v; next }
          { print }
        ' "${stage}/deploy/.env.example" > "${stage}/deploy/.env.example.tmp"
        mv "${stage}/deploy/.env.example.tmp" "${stage}/deploy/.env.example"
      fi
      cp "${SCRIPT_DIR}/verdaccio/config.yaml" "${stage}/deploy/verdaccio/config.yaml"
      cp -R "${SCRIPT_DIR}/fonts" "${stage}/deploy/fonts"
      if [ -d "${SCRIPT_DIR}/tls" ]; then
        mkdir -p "${stage}/deploy/tls"
        cp -f "${SCRIPT_DIR}/tls/"*.sh "${stage}/deploy/tls/" 2>/dev/null || true
      fi
      cp -R "${SCRIPT_DIR}/stacks" "${stage}/deploy/stacks"

      "${PY_BIN}" - "${stage}" "${cur_role}" <<'PY'
import pathlib, sys, yaml

stage = pathlib.Path(sys.argv[1])
cur_role = sys.argv[2]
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
        # 跨节点 control / core 包不含本地 doc-service 镜像（文档转换由节点 2 双副本池承接），
        # 将本地 doc-service 归入可选 profile，并将联调模拟 mock-isc 归入 dev-mock profile，
        # 避免节点 1 执行 dshctl.sh up core 时报错或拉起不必要的模拟认证容器。
        if svc_name == 'doc-service' and cur_role in ('control', 'core'):
            svc['profiles'] = ['local-doc']
        if svc_name == 'mock-isc' and cur_role in ('control', 'core'):
            svc['profiles'] = ['dev-mock']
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

deps_yml = stacks / 'single-host-deps.yml'
if cur_role in ('control', 'core') and deps_yml.is_file():
    deps_data = yaml.safe_load(deps_yml.read_text(encoding='utf-8')) or {}
    pf_deps = ((deps_data.get('services') or {}).get('platform') or {}).get('depends_on')
    if isinstance(pf_deps, dict):
        pf_deps.pop('doc-service', None)
    elif isinstance(pf_deps, list):
        deps_data['services']['platform']['depends_on'] = [x for x in pf_deps if x != 'doc-service']
    deps_yml.write_text(
        yaml.safe_dump(deps_data, allow_unicode=True, sort_keys=False),
        encoding='utf-8',
        newline='\n',
    )

for rel in ('deploy/dshctl.sh', 'deploy/migration-tool.py', 'deploy/snapshot-tool.py', 'deploy/preload-tool.py', 'deploy/.env.example', 'deploy/docker-compose.yml'):
    p = stage / rel
    if p.is_file():
        p.write_bytes(p.read_bytes().replace(b'\r\n', b'\n'))
print(f'    Offline compose stacks sanitized OK (role={cur_role})')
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
        } >> "${stage}/deploy/.env.example"
      fi

      if [ -n "${EXTRA_BUNDLES_DIR:-}" ] && [ -d "${EXTRA_BUNDLES_DIR}" ]; then
        for b_tgz in "${EXTRA_BUNDLES_DIR}"/*.tgz; do
          [ -f "${b_tgz}" ] || continue
          cp "${b_tgz}" "${stage}/bundles/"
          echo "    已随包附带扩展一体包: $(basename "${b_tgz}")"
        done
      fi

      sed "s/-1\.0\.0-amd64/-${VERSION}-amd64/g" "${SCRIPT_DIR}/offline/install.sh" | tr -d '\r' > "${stage}/install.sh"
      chmod +x "${stage}/install.sh" "${stage}/deploy/dshctl.sh"
      ;;

    doc)
      tr -d '\r' < "${SCRIPT_DIR}/offline/doc-compose.yml" > "${stage}/docker-compose.yml"
      tr -d '\r' < "${SCRIPT_DIR}/offline/doc.env.example" > "${stage}/.env.example"
      sed "s/-1\.0\.0-amd64/-${VERSION}-amd64/g" "${SCRIPT_DIR}/offline/install-doc.sh" | tr -d '\r' > "${stage}/install.sh"
      chmod +x "${stage}/install.sh"
      ;;

    worker)
      sed "s/-1\.0\.0-amd64/-${VERSION}-amd64/g" "${SCRIPT_DIR}/offline/install-worker.sh" | tr -d '\r' > "${stage}/install.sh"
      chmod +x "${stage}/install.sh"
      ;;
  esac

  echo "==> [4/5] (${cur_role}) 生成 SHA256SUMS.txt 完整性清单"
  "${PY_BIN}" - "${stage}" "${cur_role}" <<'PY'
import hashlib, pathlib, sys

stage = pathlib.Path(sys.argv[1])
cur_role = sys.argv[2]
if cur_role in ('all', 'control', 'core'):
    base_rels = ('dsh-web-images.tar.gz', 'images.txt', 'install.sh', 'deploy/plugins-manifest.json')
elif cur_role == 'doc':
    base_rels = ('dsh-web-images.tar.gz', 'images.txt', 'install.sh', 'docker-compose.yml', '.env.example')
else:
    base_rels = ('dsh-web-images.tar.gz', 'images.txt', 'install.sh')

lines = []
for rel in base_rels:
    h = hashlib.sha256((stage / rel).read_bytes()).hexdigest()
    lines.append(f'{h}  {rel}')
bundles_dir = stage / 'bundles'
if bundles_dir.is_dir():
    for bdl in sorted(bundles_dir.glob('*.tgz')):
        h = hashlib.sha256(bdl.read_bytes()).hexdigest()
        lines.append(f'{h}  bundles/{bdl.name}')
(stage / 'SHA256SUMS.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
PY

  echo "==> [5/5] (${cur_role}) 封装最终分发包 ${bundle}（PAX UTF-8 + 标准 Unix 权限）"
  rm -f "${bundle}"
  "${PY_BIN}" - "${stage}" "${bundle}" <<'PY'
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
  rm -rf "${stage}"
  ls -lh "${bundle}"
  BUILT_BUNDLES+=("${cur_role}:${bundle}")
}

for _target_role in "${TARGET_ROLES[@]}"; do
  package_one_role "${_target_role}"
done

echo ""
echo "============================================================"
echo " 离线部署包构建完成 (模式: ${ROLE}, 版本: ${VERSION})"
echo "============================================================"
for _entry in "${BUILT_BUNDLES[@]}"; do
  _r="${_entry%%:*}"
  _b="${_entry#*:}"
  _base="$(basename "${_b}" .tar)"
  case "${_r}" in
    control) echo " [节点 1 主控与网关包]   ${_b}  (tar -xf ${_base}.tar && cd ${_base} && PREPARE_ONLY=1 bash install.sh)" ;;
    doc)     echo " [节点 2 公共文档引擎包] ${_b}  (tar -xf ${_base}.tar && cd ${_base} && DOC_TOKEN=<令牌> bash install.sh)" ;;
    worker)  echo " [节点 3~5 计算节点包]   ${_b}  (tar -xf ${_base}.tar && cd ${_base} && bash install.sh)" ;;
    core)    echo " [节点 1 控制面热更包]   ${_b}  (tar -xf ${_base}.tar && cd ${_base} && cp <旧目录>/deploy/.env ./deploy/.env && bash install.sh)" ;;
    all)     echo " [单包全量合包]          ${_b}  (tar -xf ${_base}.tar && cd ${_base} && bash install.sh)" ;;
  esac
done
echo "============================================================"
