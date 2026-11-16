FROM node:22-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-pip curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# jupyter-server-proxy 的 standaloneproxy：把 hub 的登录接到 DSH
RUN pip3 install --no-cache-dir --break-system-packages "jupyter-server-proxy==4.6.1" "jupyterhub==5.4.3"

# DSH 官方版本，锁定 0.2.2-rc.2，不修改
RUN npm install -g @deepseek-ai/dsh@0.2.2-rc.2

COPY start.sh /opt/dsh-web/start.sh
RUN chmod +x /opt/dsh-web/start.sh

# 非 root 运行；/home/dsh 是每用户持久卷挂载点（DSH 数据 + 工作区）
RUN useradd -m -s /bin/bash dsh && mkdir -p /home/dsh && chown dsh:dsh /home/dsh
USER dsh
WORKDIR /home/dsh

ENTRYPOINT ["/opt/dsh-web/start.sh"]
