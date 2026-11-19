#!/bin/bash
# 社区浏览器：Playwright MCP 操作同一个有界面的 Chromium，noVNC 把画面送给用户。
# 登录态目录在用户数据卷里。缺显示组件时只记日志，不挡住 DSH。
set -u
export DISPLAY="${DISPLAY:-:99}"
export HOME="${HOME:-/home/dsh}"
export DSH_HOME="${DSH_HOME:-$HOME/.dsh}"
mkdir -p "$DSH_HOME/browser-profile" /tmp/dsh-browser

if ! command -v Xvfb >/dev/null 2>&1; then
  echo "[dsh-web] 未安装 Xvfb，浏览器画面不起" >&2
  exit 0
fi

Xvfb "$DISPLAY" -screen 0 1280x800x24 -ac +extension GLX +render -noreset \
  > /tmp/dsh-browser/xvfb.log 2>&1 &
sleep 0.5
if command -v x11vnc >/dev/null 2>&1; then
  x11vnc -display "$DISPLAY" -nopw -forever -shared -localhost -rfbport 5900 \
    > /tmp/dsh-browser/x11vnc.log 2>&1 &
fi
if command -v websockify >/dev/null 2>&1 && [ -d /usr/share/novnc ]; then
  websockify --web /usr/share/novnc 127.0.0.1:6080 127.0.0.1:5900 \
    > /tmp/dsh-browser/websockify.log 2>&1 &
fi

# 上次容器停掉后，配置目录里的锁还指着旧进程，新的 Chromium 会直接退出。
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
if [ -n "$CHROME" ]; then
  DISPLAY="$DISPLAY" "$CHROME" \
    --no-sandbox --disable-dev-shm-usage --no-first-run \
    --no-default-browser-check --hide-crash-restore-bubble \
    --disable-session-crashed-bubble --disable-infobars --test-type \
    --user-data-dir="$DSH_HOME/browser-profile" \
    --remote-debugging-port=9222 \
    --window-size=1280,800 --window-position=0,0 \
    about:blank \
    > /tmp/dsh-browser/chrome.log 2>&1 &
else
  echo "[dsh-web] 未找到 Chromium，智能体暂时不能附着到这个画面" >&2
fi

if command -v playwright-mcp >/dev/null 2>&1; then
  MCP_BIN=playwright-mcp
elif command -v npx >/dev/null 2>&1; then
  MCP_BIN="npx --yes @playwright/mcp"
else
  echo "[dsh-web] 未安装 Playwright MCP" >&2
  exit 0
fi

DISPLAY="$DISPLAY" PLAYWRIGHT_MCP_SANDBOX=false \
  $MCP_BIN --port 8931 --host 127.0.0.1 \
  --config /opt/dsh-web/playwright-mcp.json \
  > /tmp/dsh-browser/playwright-mcp.log 2>&1 &
echo "[dsh-web] 浏览器画面和 Playwright MCP 已启动"
