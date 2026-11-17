#!/bin/sh
# 先迁移再起服务：每次启动把库升到最新版本（无新版本时 no-op）
set -e
alembic upgrade head
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
