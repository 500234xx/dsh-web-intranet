#!/bin/bash
# 受控无头浏览器（Controlled Headless Playwright）：
# 彻底退役 Xvfb / x11vnc / websockify / noVNC 远程交互桌面栈，仅按需拉起无头 Chromium + Playwright MCP。
#   ./browser-start.sh mcp  仅拉起 playwright-mcp（127.0.0.1:8932）
#   ./browser-start.sh all  按需拉起无头 Chromium（CDP 127.0.0.1:9223）+ playwright-mcp（8932）
set -u
unset DSH_VAULT_GATE_KEY
UNIT="${1:-all}"
export HOME="${HOME:-/home/dsh}"
export DSH_HOME="${DSH_HOME:-$HOME/.dsh}"
mkdir -p "$DSH_HOME/browser-profile" /tmp/dsh-browser/frames

_alive() {
  for _p in $(pgrep -f -- "$1" 2>/dev/null); do
    ps -o stat= -p "$_p" 2>/dev/null | grep -qv '^Z' && return 0
  done
  return 1
}

if [ "$UNIT" != "mcp" ]; then
  rm -f "$DSH_HOME/browser-profile/SingletonLock" \
    "$DSH_HOME/browser-profile/SingletonCookie" \
    "$DSH_HOME/browser-profile/SingletonSocket"

  CHROME=""
  for _candidate in /root/.cache/ms-playwright/chromium-*/chrome-linux*/chrome; do
    if [ -x "$_candidate" ]; then
      CHROME="$_candidate"
      break
    fi
  done
  if [ -n "$CHROME" ] && ! _alive "remote-debugging-port=9223"; then
    _PROXY_URL="${DSH_EGRESS_PROXY_URL:-http://egress-proxy:3128}"
    "$CHROME" \
      --headless=new \
      --no-sandbox --disable-dev-shm-usage --no-first-run \
      --no-default-browser-check --hide-crash-restore-bubble \
      --disable-session-crashed-bubble --disable-infobars --test-type \
      --disable-gpu \
      --proxy-server="${_PROXY_URL}" \
      --proxy-bypass-list="127.0.0.1;localhost;platform;hub;verdaccio;model-gateway;mock-isc;onlyoffice;supervision" \
      --lang=zh-CN \
      --user-data-dir="$DSH_HOME/browser-profile" \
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

echo "[dsh-web] 受控无头浏览器单元 $UNIT 已拉起"
