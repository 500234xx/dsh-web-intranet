#!/bin/bash
# 闲置回收受控无头 Chromium 进程（CDP 9223），保留轻量常驻 playwright-mcp（8932）。
# 下次智能体发起网页自动化步骤时由 browser-gate.mjs 按需重新拉起。
set -u

pkill -f "remote-debugging-port=9223" 2>/dev/null || true
echo "[dsh-web] 受控无头 Chromium 闲置超时已自动回收（playwright-mcp 保留）"
