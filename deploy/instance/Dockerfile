FROM node:22-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       python3 python3-pip websockify curl ca-certificates iptables procps \
       xvfb x11vnc fluxbox novnc tini \
    && rm -rf /var/lib/apt/lists/*

# jupyter-server-proxy 的 standaloneproxy：把 hub 的登录接到 DSH
RUN pip3 install --no-cache-dir --break-system-packages "jupyter-server-proxy==4.6.1" "jupyterhub==5.4.3"

# DSH 官方版本，锁定 0.2.2-rc.2，不修改
RUN npm install -g @deepseek-ai/dsh@0.2.2-rc.2

# dsh plugin 安装走 pnpm（profile 是 pnpm workspace）。全局装 pnpm：
# corepack 按用户缓存，dsh 用户首次用要联网下载，但实例出网是白名单
RUN npm install -g pnpm@9.15.9 http-proxy@1.18.1 @playwright/mcp@0.0.86 \
    && npx --yes playwright install --with-deps chromium

COPY start.sh preinstall-plugins.sh admin-patch.mjs browser-start.sh browser-stop.sh browser-gate.mjs front-proxy.cjs playwright-mcp.json patch-sidebar-browser.py patch-plugin-catalog.py patch-entry-menu.py dsh-web-activity.mjs dsh-web-recover.mjs dsh-web-branding.mjs dsh-web-mcp.mjs audit-watch.mjs /opt/dsh-web/

# 预装插件目录：start.sh 把每个子目录 add 进实例的 web profile
COPY plugins /opt/dsh-plugins/
# 督办插件的浏览器侧要打包（TanStack Table 等依赖打进 lib/client.js，
# 见 plugins/dsh-web-supervision/build.mjs）；产物随镜像固定
RUN cd /opt/dsh-plugins/dsh-web-supervision \
    && npm install --no-audit --no-fund && npm run build \
    && rm -rf node_modules
RUN chmod +x /opt/dsh-web/start.sh /opt/dsh-web/browser-start.sh /opt/dsh-web/browser-stop.sh

# 入口以 root 起跑：修卷权限 + Landlock 检查 + iptables 出网策略，
# 随即降权到 dsh 用户跑全部服务进程（见 start.sh 顶部）
RUN useradd -m -s /bin/bash dsh && mkdir -p /home/dsh && chown dsh:dsh /home/dsh
WORKDIR /home/dsh

# tini 当 PID1：浏览器栈拉起/停止留下的孤儿进程有人收尸（su 不收，
# 否则每次拉起留一串 <defunct> 把 browser-start 的查活弄瞎）
ENTRYPOINT ["tini", "-g", "--", "/opt/dsh-web/start.sh"]
