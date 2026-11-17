#!/bin/bash
# 实例入口：起 DSH → 用启动令牌换登录 cookie → standaloneproxy 注入 cookie 转发。
#
# 浏览器请求路径：CHP → 本容器的 8888（standaloneproxy）→ 127.0.0.1:3080（DSH）。
# 令牌只出现在容器内部，浏览器和地址栏永远看不到。
set -euo pipefail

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
  ], null, 2) + '\n',
);
NODE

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
