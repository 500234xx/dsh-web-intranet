#!/bin/bash
# 受控浏览器启动脚本（Persistent Profile + 本机回环 CDP）：
#   ./browser-start.sh mcp  仅拉起 playwright-mcp（127.0.0.1:8932，连接 127.0.0.1:9222）
#   ./browser-start.sh all  按需拉起 Chromium（持久目录 /home/dsh/.dsh/browser-profile）+ playwright-mcp
set -u

UNIT="${1:-all}"
export HOME="${HOME:-/home/dsh}"
export DSH_HOME="${DSH_HOME:-/home/dsh/.dsh}"
PROFILE_DIR="${DSH_BROWSER_PROFILE_DIR:-/home/dsh/.dsh/browser-profile}"
mkdir -p "$PROFILE_DIR" /tmp/dsh-browser/frames

_alive() {
  for _p in $(pgrep -f -- "$1" 2>/dev/null); do
    ps -o stat= -p "$_p" 2>/dev/null | grep -qv '^Z' && return 0
  done
  return 1
}

if [ "$UNIT" != "mcp" ]; then
  CHROME=""
  for _candidate in /root/.cache/ms-playwright/chromium-*/chrome-linux*/chrome; do
    if [ -x "$_candidate" ]; then
      CHROME="$_candidate"
      break
    fi
  done
  if [ -n "$CHROME" ] && ! _alive "remote-debugging-port=9223"; then
    # 清理异常退出残留的单例锁软链接，防止持久会话目录无法再次拉起
    rm -f "$PROFILE_DIR/SingletonLock" \
      "$PROFILE_DIR/SingletonSocket" \
      "$PROFILE_DIR/SingletonCookie"

    _PROXY_URL="${DSH_EGRESS_PROXY_URL:-http://egress-proxy:3128}"
    "$CHROME" \
      --headless=new \
      --no-sandbox --disable-dev-shm-usage --no-first-run \
      --no-default-browser-check --hide-crash-restore-bubble \
      --disable-session-crashed-bubble --disable-infobars --test-type \
      --disable-gpu \
      --disable-background-networking \
      --disable-component-update \
      --disable-default-apps \
      --disable-extensions \
      --disable-sync \
      --ignore-certificate-errors \
      --disable-features=HttpsUpgrades,HttpsFirstBalancedModeAutoEnable,LocalNetworkAccessChecks,AvoidCorsURLLoaderRestartOnRedirect,OptimizationHints,NetworkTimeServiceQuerying,AimEnabled,PreconnectToSearch,MediaRouter,LensOverlay,PaintHolding \
      --proxy-server="${_PROXY_URL}" \
      --proxy-bypass-list="127.0.0.1;localhost;platform;hub;verdaccio;pypi;model-gateway;mock-isc" \
      --lang=zh-CN \
      --user-data-dir="$PROFILE_DIR" \
      --remote-debugging-address=127.0.0.1 \
      --remote-debugging-port=9223 \
      --window-size=1280,800 \
      about:blank \
      > /tmp/dsh-browser/chrome.log 2>&1 &
  elif [ -z "$CHROME" ]; then
    echo "[dsh-web] 未找到 Chromium 可执行文件" >&2
  fi
fi

if command -v playwright-mcp >/dev/null 2>&1; then
  MCP_BIN=playwright-mcp
elif command -v npx >/dev/null 2>&1; then
  MCP_BIN="npx --yes @playwright/mcp"
else
  echo "[dsh-web] 未安装 Playwright MCP" >&2
  exit 0
fi

_alive "--port 8932" || \
  PLAYWRIGHT_MCP_SANDBOX=false \
    $MCP_BIN --port 8932 --host 127.0.0.1 \
    --config /opt/dsh-web/playwright-mcp.json \
    > /tmp/dsh-browser/playwright-mcp.log 2>&1 &

echo "[dsh-web] 受控浏览器单元 $UNIT 已拉起"
