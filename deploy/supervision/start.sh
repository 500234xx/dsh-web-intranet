#!/bin/sh
# 表结构由平台侧 alembic 统一管；本服务只拼连接串起服务
set -e

: "${DSH_PLATFORM_DB_DSN:?DSH_PLATFORM_DB_DSN 未配置}"
: "${DSH_PLATFORM_DB_PASSWORD:?DSH_PLATFORM_DB_PASSWORD 未配置}"

export DATABASE_URL="$(python3 - <<'PY'
import os, urllib.parse
dsn = os.environ["DSH_PLATFORM_DB_DSN"]
pw = urllib.parse.quote(os.environ["DSH_PLATFORM_DB_PASSWORD"], safe="")
print(dsn.replace("platform@", f"platform:{pw}@", 1))
PY
)"

exec uvicorn app.main:app --host 0.0.0.0 --port 8000
