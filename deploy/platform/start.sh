#!/bin/sh
# 先迁移再起服务：每次启动把库升到最新版本（无新版本时 no-op）
set -e

: "${DSH_PLATFORM_DB_DSN:?DSH_PLATFORM_DB_DSN 未配置}"
: "${DSH_PLATFORM_DB_PASSWORD:?DSH_PLATFORM_DB_PASSWORD 未配置}"

# DB 密码可能含 @ # / : % 等字符，转义后再拼进 URI
export DATABASE_URL="$(python3 - <<'PY'
import os, urllib.parse
dsn = os.environ["DSH_PLATFORM_DB_DSN"]
pw = urllib.parse.quote(os.environ["DSH_PLATFORM_DB_PASSWORD"], safe="")
print(dsn.replace("platform@", f"platform:{pw}@", 1))
PY
)"

alembic upgrade head
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --timeout-keep-alive 75
