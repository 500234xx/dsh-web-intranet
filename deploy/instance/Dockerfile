FROM node:22-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       python3 python3-pip curl ca-certificates iptables procps \
       tini zstd fonts-noto-cjk poppler-utils qpdf jq zip unzip \
       libpq5 unixodbc libmariadb3 \
    && rm -rf /var/lib/apt/lists/*

# jupyter-server-proxy 的 standaloneproxy + 通用办公/数据分析/PDF/图表/常用数据库 Python 运行库（供公文/PPT/台账/制度比对技能及内网库直连调用）
RUN pip3 install --no-cache-dir --break-system-packages \
    "jupyter-server-proxy==4.6.1" \
    "jupyterhub==5.4.3" \
    "python-docx>=1.1.0" \
    "python-pptx>=1.0.0" \
    "openpyxl>=3.1.0" \
    "XlsxWriter>=3.2.0" \
    "pandas>=2.2.0" \
    "matplotlib>=3.9.0" \
    "pypdf>=4.2.0" \
    "pdfplumber>=0.11.0" \
    "pillow>=10.3.0" \
    "reportlab>=4.2.0" \
    "tabulate>=0.9.0" \
    "markdown>=3.6" \
    "pyyaml>=6.0.1" \
    "beautifulsoup4>=4.12.0" \
    "lxml>=5.2.0" \
    "pymysql>=1.1.1" \
    "psycopg2-binary>=2.9.9"

# DSH 官方版本，锁定 0.2.2-rc.2，不修改
RUN npm install -g @deepseek-ai/dsh@0.2.2-rc.2

# dsh plugin 安装走 pnpm（profile 是 pnpm workspace）。全局装 pnpm：
# corepack 按用户缓存，dsh 用户首次用要联网下载，但实例出网是白名单
RUN npm install -g pnpm@9.15.9 http-proxy@1.18.1 @playwright/mcp@0.0.86 \
    && npx --yes playwright install --with-deps chromium

COPY start.sh preinstall-plugins.sh fulfill-plugins.sh admin-patch.mjs host-token.mjs browser-start.sh browser-stop.sh browser-gate.mjs front-proxy.cjs playwright-mcp.json market-bundles.py market-publish.py dsh-web-activity.mjs dsh-web-recover.mjs dsh-web-branding.mjs dsh-web-workspace.mjs dsh-web-mcp.mjs audit-watch.mjs /opt/dsh-web/
COPY ui-kit /opt/dsh-ui-kit/

# 统一市场货源：内网能用的官方可选 bundle 连依赖闭包打成 tgz 随镜像
# （market-sync 服务部署时发进 verdaccio），然后把官方目录里全部
# 可选 bundle 目录删掉——插件管理页目录区天然为空，装东西只走市场。
# 删除名单 = 上游 dsh-official-bundles 各 *_BUNDLES 数组减去系统件
# （dsh-base/terminal/tool-worktree 保留，它们不显示但功能在树里）。
RUN python3 /opt/dsh-web/market-bundles.py && python3 - <<'PY'
import re, shutil
from pathlib import Path
lib = Path("/usr/local/lib/node_modules/@deepseek-ai/dsh/node_modules"
           "/@deepseek-ai/dsh-official-bundles/lib/index.js").read_text()
arr = re.compile(r"(\w*_BUNDLES)\s*=\s*(?:new\s+Set\s*\(\s*)?\[([^\]]*)\]")
nm = re.compile(r"[`'\"](@deepseek-ai/[^`'\"]+)[`'\"]")
catalog, hidden = set(), set()
for const, body in arr.findall(lib):
    (hidden if const == "HIDDEN_BUNDLES" else catalog).update(
        nm.findall(body))
# 删 = 目录里可见的可选 bundle；系统件（HIDDEN 里的
# base/web-app/headless/sdk/terminal/worktree）保留——
# 不显示但功能在树里，删了整个应用起不来。
names = catalog - hidden
nm_root = Path("/usr/local/lib/node_modules/@deepseek-ai/dsh/node_modules")
for n in sorted(names):
    d = nm_root.joinpath(*n.split("/"))
    if d.is_dir():
        shutil.rmtree(d)
        print(f"[market-bundles] 删官方目录包 {n}")
PY

COPY community-bundles.py /opt/dsh-web/
RUN python3 /opt/dsh-web/community-bundles.py

# 官方「按需目录」屏蔽：在 plugin-manager 的嵌套 node_modules 放同名
# 影子包（node 就近解析），OFFICIAL_ON_DEMAND_CATALOG 置空——指向
# GitHub 的按需安装目录在内网本就走不通，剩的 2 张 missing 死卡消失；
# 其余导出原样转发上游包。不改上游任何文件。
COPY dsh-official-bundles-shim/ \
    /usr/local/lib/node_modules/@deepseek-ai/dsh/node_modules/@deepseek-ai/dsh-plugin-manager/node_modules/@deepseek-ai/dsh-official-bundles/

# 预装插件目录：start.sh 把每个子目录 add 进实例的 web profile
COPY plugins /opt/dsh-plugins/
# 场景插件（如 dsh-web-supervision）不在底座构建——底座镜像零场景。
# 场景部署时把插件目录放进本上下文再 build（见各场景仓库 README）。
RUN chmod +x /opt/dsh-web/start.sh /opt/dsh-web/browser-start.sh /opt/dsh-web/browser-stop.sh

# 入口以 root 起跑：修卷权限 + Landlock 检查 + iptables 出网策略，
# 随即降权到 dsh 用户跑全部服务进程（见 start.sh 顶部）
RUN useradd -m -s /bin/bash dsh && mkdir -p /home/dsh && chown dsh:dsh /home/dsh
WORKDIR /home/dsh

# tini 当 PID1：浏览器栈拉起/停止留下的孤儿进程有人收尸（su 不收，
# 否则每次拉起留一串 <defunct> 把 browser-start 的查活弄瞎）
ENTRYPOINT ["tini", "-g", "--", "/opt/dsh-web/start.sh"]
