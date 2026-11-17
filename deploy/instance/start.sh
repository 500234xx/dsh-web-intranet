#!/bin/bash
# 实例入口：起 DSH → 用启动令牌换登录 cookie → standaloneproxy 注入 cookie 转发。
#
# 浏览器请求路径：CHP → 本容器的 8888（standaloneproxy）→ 127.0.0.1:3080（DSH）。
# 令牌只出现在容器内部，浏览器和地址栏永远看不到。
set -euo pipefail

# ============ root 初始化段 ============
# 容器以 root 起跑只为三件事：修卷权限、Landlock 内核检查、iptables 出网
# 策略；随后降权到 dsh 用户重跑本脚本（--as-user），服务进程全非 root。
if [ "$(id -u)" = "0" ] && [ "${1:-}" != "--as-user" ]; then
    # 持久卷可能来自早期 root 运行的版本，或宿主重建后属主漂移；保证 dsh 可写
    chown -R dsh:dsh /home/dsh

    # Landlock 内核支持检查：完全不支持则拒绝启动（命令沙箱是安全边界，
    # 没有它工作区外写限制不成立）；ABI 较旧只告警——工作区外写仍然生效
    python3 - <<'PY'
import ctypes, sys
try:
    abi = ctypes.CDLL(None, use_errno=True).syscall(
        444, None, 0, 1)  # landlock_create_ruleset(NULL,0,VERSION)
except AttributeError:
    print("[dsh-web] Landlock 不支持：内核未提供该系统调用，实例拒绝启动",
          file=sys.stderr)
    sys.exit(1)
if abi < 1:
    err = ctypes.get_errno()
    print(f"[dsh-web] Landlock 不支持（errno={err}）：内核 <5.13 或 LSM 未启用，"
          "实例拒绝启动", file=sys.stderr)
    sys.exit(1)
if abi < 3:
    print(f"[dsh-web] Landlock ABI v{abi} 部分生效（较旧）："
          "工作区写限制生效，其余能力按内核版本降级", file=sys.stderr)
else:
    print(f"[dsh-web] Landlock ABI v{abi}")
PY

    # 出网策略：默认丢，只放行 loopback、已建立的入站应答、docker DNS、
    # hub、模型网关和放行名单。实例因此只能到达平台一侧，够不到宿主、
    # 其他用户的容器和其他内网地址。
    iptables -P OUTPUT DROP
    iptables -A OUTPUT -o lo -j ACCEPT
    iptables -A OUTPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
    iptables -A OUTPUT -d 127.0.0.11 -j ACCEPT  # docker 内置 DNS（先放行才能解析名字）

    _allow_host() {  # 解析主机名/IP 并放行；解析不了告警但不拦启动
        local host="$1" ip
        ip="$(getent hosts "$host" | awk '{print $1; exit}')"
        if [ -n "$ip" ]; then
            iptables -A OUTPUT -d "$ip" -j ACCEPT
            echo "[dsh-web] egress 放行 $host ($ip)"
        else
            echo "[dsh-web] egress 放行名单解析失败: $host（跳过）" >&2
        fi
    }
    _gw_host="$(printf '%s' "${PLATFORM_LLM_BASE_URL:-}" | sed -E 's#^[a-z]+://([^/:]+).*#\1#')"
    for _h in hub "${_gw_host}" ${DSH_NET_ALLOW:-}; do
        [ -n "$_h" ] && _allow_host "$_h"
    done
    unset -f _allow_host

    echo "[dsh-web] root 初始化完成，降权到 dsh 用户"
    exec su -s /bin/bash dsh -c "exec $0 --as-user"
fi

export HOME=/home/dsh
export DSH_HOME="${DSH_HOME:-/home/dsh/.dsh}"
export DSH_TELEMETRY_DISABLED=1
mkdir -p "$DSH_HOME"

# JupyterHub/DockerSpawner 注入：JUPYTERHUB_SERVICE_PREFIX = /user/<用户名>/
PREFIX="${JUPYTERHUB_SERVICE_PREFIX:-/}"
PUBLIC_URL="${DSH_PUBLIC_ORIGIN%/}${PREFIX}"   # 必须以 / 结尾
AUTHORITY="$(printf '%s' "${DSH_PUBLIC_ORIGIN}" | sed -E 's#^https?://([^/]+).*#\1#')"

echo "[dsh-web] public-url: ${PUBLIC_URL} (authority: ${AUTHORITY})"

# 0. 管理员补丁：把平台一侧的模型网关声明成默认提供方。
# PLATFORM_LLM_KEY 是网关签发的虚拟密钥，由 apiKeyEnv 按引用解析，
# 补丁文件和实例里都找不到真实密钥。
# 补丁写到独立文件经 --patch 叠加，不碰 $DSH_HOME/cordis.patch.yml
# （那是用户自己的 patch 层，主题/字号等设置持久化在里面）。
node - <<'NODE'
const fs = require('fs');
const die = (msg) => { console.error(`[dsh-web] ${msg}`); process.exit(1); };
const base = process.env.PLATFORM_LLM_BASE_URL;
if (!base) die('PLATFORM_LLM_BASE_URL 未配置');
let models;
try {
  models = JSON.parse(process.env.PLATFORM_LLM_MODELS || '[]');
} catch (e) {
  die(`PLATFORM_LLM_MODELS 不是合法 JSON: ${e.message}`);
}
if (!Array.isArray(models) || models.length === 0)
  die('PLATFORM_LLM_MODELS 必须是非空 JSON 数组');
for (const m of models)
  if (!m || typeof m.id !== 'string' || !m.id || typeof m.contextWindow !== 'number')
    die(`PLATFORM_LLM_MODELS 条目缺 id/contextWindow: ${JSON.stringify(m)}`);
// JSON 是合法 YAML：整份序列化输出，字段值不需要再转义
fs.writeFileSync(
  '/tmp/dsh-admin.patch.yml',
  JSON.stringify([
    {
      id: 'llm-pi-ai',
      config: {
        providers: {
          intranet: {
            displayName: '内网模型',
            apiKeyEnv: 'PLATFORM_LLM_KEY',
            api: 'openai-completions',
            baseURL: base,
            models: models.map((m) => ({
              id: m.id,
              name: m.name,
              contextWindow: m.contextWindow,
            })),
          },
        },
      },
    },
    {
      id: 'agent-default-model',
      config: { provider: 'intranet', model: models[0].id },
    },
    // 内网版裁剪（A7，逐项依据见 docs/a7-removal-manifest.md）：
    // 账号体系、公网搜索抓取、遥测上报、反馈、插件市场、定时任务、品牌
    ...[
      'deepseek-account', 'llm-deepseek-account', 'llm-deepseek',
      'deepseek-llm-api-extensions', 'ui-settings-account',
      'ui-account-notifications',
      'web-search-deepseek', 'web-deepseek-api', 'web-fetch-http',
      'tool-web', 'ui-settings-web-search',
      'otel', 'session-telemetry-otel', 'session-log-deepseek',
      'message-feedback', 'ui-message-feedback', 'command-feedback',
      'ui-plugin-manager', 'ui-settings-plugins',
      'plugin-package-inventory-deepseek', 'plugin-inventory',
      'ui-settings-plugin-inventory', 'entry-customization',
      'schedule', 'ui-schedule',
      'ui-brand-official',
    ].map((id) => ({ id, disabled: true })),
    // 首次打开的"预览提示"：welcomeNoticeVersion 与当前版本精确相等
    // 才视为已读——写死一个超大版本号反而会一直弹。值必须等于
    // dsh-client-ui-settings-models 的 WELCOME_NOTICE_VERSION，
    // 升 DSH 版本时跟着核对
    {
      id: 'ui-settings-general',
      config: { welcomeNoticeVersion: '2026-09-28.1' },
    },
    // 平台插件：活动上报（A5）、页面恢复看门狗（A6）、内网产品名（A7）
    {
      insert: [
        { id: 'dsh-web-activity', name: '/opt/dsh-web/dsh-web-activity.mjs' },
        { id: 'dsh-web-recover', name: '/opt/dsh-web/dsh-web-recover.mjs' },
        { id: 'dsh-web-branding', name: '/opt/dsh-web/dsh-web-branding.mjs' },
      ],
    },
  ], null, 2) + '\n',
);
NODE

# 0.5 预装插件：部署配置的 DSH_PLUGINS 名单（空格分隔，名字对应
# /opt/dsh-plugins 下的目录）逐项 dsh plugin add 进 web profile，用户
# 实例启动即装好。安装记录写在 $DSH_HOME/.deploy-plugins；名单里移除
# 的插件下次启动按记录卸载。profile 在持久卷上，重复启动是幂等的。
# 注意 pnpm file: 依赖是安装时拷贝的：插件内容变了要重装，否则卷里
# 留着旧拷贝——按安装记录和目录差异决定是否重装。
PLUGIN_LIST="$DSH_HOME/.deploy-plugins"
touch "$PLUGIN_LIST"
: "${DSH_PLUGINS:=dsh-web-sample}"
for _pkg in $DSH_PLUGINS; do
    _d="/opt/dsh-plugins/${_pkg}"
    if [ ! -d "$_d" ]; then
        echo "[dsh-web] 预装插件 ${_pkg} 不在镜像里（跳过）" >&2
        continue
    fi
    _installed="$DSH_HOME/profiles/web/node_modules/${_pkg}"
    if grep -qxF "$_pkg" "$PLUGIN_LIST" \
        && diff -r -q "$_d" "$_installed" >/dev/null 2>&1; then
        continue
    fi
    echo "[dsh-web] 安装/更新预装插件 ${_pkg}"
    if dsh plugin --profile web add -w "file://${_d}/"; then
        grep -qxF "$_pkg" "$PLUGIN_LIST" || echo "$_pkg" >> "$PLUGIN_LIST"
    else
        echo "[dsh-web] 插件 ${_pkg} 安装失败（跳过）" >&2
    fi
done
while IFS= read -r _pkg; do
    [ -n "$_pkg" ] || continue
    case " $DSH_PLUGINS " in *" $_pkg "*) continue;; esac
    echo "[dsh-web] 卸载已移除的插件 ${_pkg}"
    dsh plugin --profile web remove "$_pkg" || true
    # grep 无匹配返回 1：记录里最后一项被移除时也要清空文件
    grep -vxF "$_pkg" "$PLUGIN_LIST" > "$PLUGIN_LIST.tmp" || true
    mv "$PLUGIN_LIST.tmp" "$PLUGIN_LIST"
done < "$PLUGIN_LIST"
unset _d _pkg

# 1. 起 DSH：只监听容器内 127.0.0.1
# --patch 是 dsh 启动器参数，必须放在 web 之后、app 参数之前才会被解析
dsh web --patch /tmp/dsh-admin.patch.yml \
    --no-open --host 127.0.0.1 --port 3080 \
    --public-url "${PUBLIC_URL}" --trusted-host "${AUTHORITY}" \
    > /tmp/dsh.log 2>&1 &
DSH_PID=$!

# 2. 等启动令牌行 "dsh web: http://...?token=..."
TOKEN_URL=""
for _ in $(seq 1 1200); do
    TOKEN_URL="$(grep -oE 'dsh web: https?://[^[:space:]]*' /tmp/dsh.log 2>/dev/null | head -1 || true)"
    TOKEN_URL="${TOKEN_URL#dsh web: }"
    if [ -n "${TOKEN_URL}" ]; then break; fi
    if ! kill -0 "${DSH_PID}" 2>/dev/null; then
        echo "[dsh-web] dsh 启动失败：" >&2
        cat /tmp/dsh.log >&2
        exit 1
    fi
    sleep 0.5
done
if [ -z "${TOKEN_URL}" ]; then
    echo "[dsh-web] 10 分钟内没有等到 dsh 启动令牌" >&2
    cat /tmp/dsh.log >&2
    exit 1
fi

# 3. 令牌换 cookie。DSH 的 browser-trust fence 校验 Host，
#    必须用浏览器看到的外部 authority，不能用 127.0.0.1:3080。
# DSH 打出来的是对外地址；容器内换本地监听口，令牌交换走根路径
TOKEN="${TOKEN_URL##*token=}"
LOCAL_TOKEN_URL="http://127.0.0.1:3080/?token=${TOKEN}"

SET_COOKIE=""
for _ in $(seq 1 20); do
    SET_COOKIE="$(curl -sS -D - -o /dev/null --max-time 10 \
        -H "Host: ${AUTHORITY}" "${LOCAL_TOKEN_URL}" \
        | tr -d '\r' | sed -n 's/^[Ss]et-[Cc]ookie: \([^;]*\).*/\1/p' | head -1 || true)"
    if [ -n "${SET_COOKIE}" ]; then break; fi
    sleep 0.5
done
if [ -z "${SET_COOKIE}" ]; then
    echo "[dsh-web] 令牌换 cookie 失败" >&2
    exit 1
fi
echo "[dsh-web] dsh 就绪，登录 cookie 已取得"

# 4. standaloneproxy：校验 hub 会话、只允许本用户，把 cookie 注入每个转发请求
#    （含 WebSocket）。--activity-interval=0：默认会无条件每 5 分钟上报"活跃"，
#    使空闲回收永不触发；任务在跑时上报由后续票（A5）的 DSH 插件负责。
# Dict trait 不接受命令行 JSON，写进 jupyter 自动加载的配置文件
mkdir -p "${HOME}/.jupyter"
cat > "${HOME}/.jupyter/jupyter_standalone_proxy_config.py" <<EOF
c.StandaloneProxyServer.request_headers_override = {"Cookie": "${SET_COOKIE}"}
EOF

exec jupyter standaloneproxy \
    --address=0.0.0.0 --port=8888 --server-port=3080 \
    --activity-interval=0 \
    -- sleep infinity
