#!/bin/bash
# 停掉按需拉起的画面栈：Chromium + websockify + x11vnc + Xvfb。
# playwright-mcp 是常驻 MCP 单元不在此列——它的 CDP 走 gate 门面，
# 下次浏览器调用会经 gate 把栈重新拉起。
# 由 browser-gate.mjs 在无连接闲置 DSH_BROWSER_IDLE_MS 后调用。
set -u
export DISPLAY="${DISPLAY:-:99}"

pkill -f "remote-debugging-port=9223" 2>/dev/null || true
pkill -f "websockify" 2>/dev/null || true
pkill -f "x11vnc -display" 2>/dev/null || true
pkill -f "Xvfb $DISPLAY" 2>/dev/null || true
echo "[dsh-web] 浏览器画面栈已停（playwright-mcp 保留）"
