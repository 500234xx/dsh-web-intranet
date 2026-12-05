FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       libpq5 unixodbc libmariadb3 nodejs curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt "pymysql>=1.1.1"
COPY . .
# 启动先跑迁移再起服务（entrypoint 在 start.sh）
ENTRYPOINT ["/app/start.sh"]
