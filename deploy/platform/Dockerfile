FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# 启动先跑迁移再起服务（entrypoint 在 start.sh）
ENTRYPOINT ["/app/start.sh"]
