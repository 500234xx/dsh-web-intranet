#!/usr/bin/env bash
# 渝电光明（dsh-web-intranet）五子栈解耦集群统一运维与平滑迁移脚本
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
  ./dshctl.sh export <archive_path> [--db-url <url>] [--skip-volumes]
  ./dshctl.sh import <archive_path> [--db-url <url>] [--skip-volumes]

集群管理命令 (command):
  up        创建共享网络并启动指定子栈（all 按 data -> mirrors -> llm -> worker -> core 顺序拉起）
  down      停止并移除指定子栈容器（分栈操作保留跨栈共享网络与持久卷）
  restart   重启指定子栈服务
  status    查看指定子栈（默认 all）容器运行与健康状态
  logs      查看指定子栈（默认 all）日志（可附 -f --tail=100 等 compose 参数）
  build     构建指定子栈（默认 all）容器镜像

子栈目标 (target):
  all       全部五个子栈（默认）
  data      01-data        (platform-db 业务与组织审计主库)
  mirrors   02-mirrors     (pypi + verdaccio 三合一离线软件与插件源)
  llm       03-llm-gateway (litellm-db + model-gateway 唯一模型路由网关)
  core      04-core        (hub + platform + egress-proxy + mock-isc 核心控制面)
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
    extra_flags+=("--build")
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
