FROM node:22-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       python3 python3-pip python3-venv python-is-python3 \
       git ripgrep file libatomic1 \
       curl ca-certificates iptables procps \
       tini zstd fonts-noto-cjk poppler-utils qpdf jq zip unzip \
       libpq5 unixodbc libmariadb3 \
    && rm -rf /var/lib/apt/lists/*

# jupyter-server-proxy 的 standaloneproxy + 通用办公/数据分析/PDF/图表/HTTP/模板/数据库/Playwright Python 运行库 + 官方本地 MCP 服务
RUN pip3 install --no-cache-dir --break-system-packages \
    "jupyter-server-proxy==4.6.1" \
    "jupyterhub==5.4.3" \
    "requests>=2.32.0" \
    "httpx>=0.27.0" \
    "python-dotenv>=1.0.1" \
    "jinja2>=3.1.4" \
    "chardet>=5.2.0" \
    "xlrd>=2.0.1" \
    "playwright>=1.49.0" \
    "python-docx>=1.1.0" \
    "python-pptx>=1.0.0" \
    "openpyxl>=3.1.0" \
    "XlsxWriter>=3.2.0" \
    "pandas>=2.2.0" \
    "matplotlib>=3.9.0" \
    "pypdf>=5.0.0,<7.0.0" \
    "pdfplumber>=0.11.0" \
    "PyMuPDF>=1.24.0,<2.0.0" \
    "latex2mathml>=3.77.0,<4.0.0" \
    "mathml2omml>=0.0.2,<1.0.0" \
    "pillow>=10.3.0" \
    "reportlab>=4.2.0" \
    "tabulate>=0.9.0" \
    "markdown>=3.6" \
    "pyyaml>=6.0.1" \
    "beautifulsoup4>=4.12.0" \
    "lxml>=5.2.0" \
    "pymysql>=1.1.1" \
    "psycopg2-binary>=2.9.9" \
    "mcp-server-time==2026.8.18" \
    "mcp-server-fetch==2026.8.18" \
    "mcp-server-sqlite==2025.4.25"

# DSH 官方版本，锁定 0.2.2-rc.2，不修改
RUN npm install -g @deepseek-ai/dsh@0.2.2-rc.2

ENV PLAYWRIGHT_BROWSERS_PATH=/root/.cache/ms-playwright

# dsh plugin 安装走 pnpm（profile 是 pnpm workspace）。全局装 pnpm 与官方 PDF MCP 服务；
# 同时复用单份 Chromium 二进制供 Node @playwright/mcp、dsh-univer-office 与 Python playwright 共用（构建期实测验通）。
RUN npm install -g pnpm@9.15.9 http-proxy@1.18.1 @playwright/mcp@0.0.86 @modelcontextprotocol/server-pdf@2.0.4 \
    && /usr/local/lib/node_modules/@playwright/mcp/node_modules/.bin/playwright-core install --with-deps chromium \
    && ln -sfn "$(ls /root/.cache/ms-playwright/chromium-*/chrome-linux*/chrome | head -1)" /usr/bin/chromium \
    && python3 - <<'PY'
import glob, json, os, pathlib, subprocess, sys
import playwright

cache_dir = pathlib.Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"])
browsers_json = pathlib.Path(playwright.__file__).resolve().parent / "driver" / "package" / "browsers.json"
spec = json.loads(browsers_json.read_text("utf-8"))
for entry in spec.get("browsers", []):
    name = entry.get("name")
    rev = entry.get("revision")
    if name not in ("chromium", "chromium-headless-shell") or not rev:
        continue
    prefix = "chromium" if name == "chromium" else "chromium_headless_shell"
    want = cache_dir / f"{prefix}-{rev}"
    if want.exists():
        continue
    existing = sorted(p for p in cache_dir.glob(f"{prefix}-*") if p.is_dir() and not p.is_symlink())
    if existing:
        want.symlink_to(existing[0].name)
        print(f"[playwright-py] 复用已有浏览器: {want.name} -> {existing[0].name}")

def _probe_py_playwright() -> bool:
    code = (
        "from playwright.sync_api import sync_playwright\n"
        "with sync_playwright() as p:\n"
        "    b = p.chromium.launch(headless=True, args=['--no-sandbox'])\n"
        "    pg = b.new_page()\n"
        "    pg.set_content('<h1>dsh-ok</h1>')\n"
        "    assert pg.locator('h1').text_content() == 'dsh-ok'\n"
        "    b.close()\n"
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    if r.returncode != 0:
        print(f"[playwright-py] 复用探活未通过，回退安装匹配版本: {r.stderr.strip()[:300]}", file=sys.stderr)
        return False
    print("[playwright-py] 复用 Chromium 启动探活通过")
    return True

if not _probe_py_playwright():
    for p in list(cache_dir.glob("chromium*-*")):
        if p.is_symlink():
            p.unlink()
    subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)
    if not _probe_py_playwright():
        sys.exit("Python Playwright 启动验证失败")

subprocess.run(["chmod", "o+x", "/root", "/root/.cache", "/root/.cache/ms-playwright"], check=True)
subprocess.run(["chmod", "-R", "a+rX", "/root/.cache/ms-playwright"], check=True)
PY

# 先仅拷入插件清单、ui-kit 与离线打包脚本（与运行期脚本分层，确保改 start.sh / fulfill-plugins.sh 命中缓存秒级构建）
COPY --from=deploy_root plugins-manifest.json /opt/dsh-web/plugins-manifest.json
COPY ui-kit /opt/dsh-ui-kit/
COPY market-bundles.py /opt/dsh-web/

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
names = catalog - hidden
nm_root = Path("/usr/local/lib/node_modules/@deepseek-ai/dsh/node_modules")
for n in sorted(names):
    d = nm_root.joinpath(*n.split("/"))
    if d.is_dir():
        shutil.rmtree(d)
        print(f"[market-bundles] 删官方目录包 {n}")
PY

COPY vendor-plugins /opt/dsh-web/vendor-plugins/
COPY community-bundles.py /opt/dsh-web/
RUN python3 /opt/dsh-web/community-bundles.py

# 官方「按需目录」屏蔽影子包
COPY dsh-official-bundles-shim/ \
    /usr/local/lib/node_modules/@deepseek-ai/dsh/node_modules/@deepseek-ai/dsh-plugin-manager/node_modules/@deepseek-ai/dsh-official-bundles/

# 运行期宿主脚本、内置帮助静态配图、参考模板与平台骨架插件
COPY start.sh run-standaloneproxy.py preinstall-plugins.sh fulfill-plugins.sh admin-patch.mjs host-token.mjs browser-start.sh browser-stop.sh browser-gate.mjs front-proxy.cjs playwright-mcp.json market-publish.py dsh-web-activity.mjs dsh-web-recover.mjs dsh-web-branding.mjs dsh-web-workspace.mjs dsh-web-mcp.mjs audit-watch.mjs /opt/dsh-web/
COPY --from=deploy_root platform/assets/brand-logo.png /opt/dsh-web/brand-logo.png
COPY --from=deploy_root platform/assets/help/ /opt/dsh-web/help-assets/
RUN mkdir -p /services/platform/api/help && ln -sfn /opt/dsh-web/help-assets /services/platform/api/help/assets
COPY templates /opt/dsh-web/templates/
COPY plugins /opt/dsh-plugins/

RUN chmod +x /opt/dsh-web/start.sh /opt/dsh-web/run-standaloneproxy.py /opt/dsh-web/browser-start.sh /opt/dsh-web/browser-stop.sh

RUN useradd -m -s /bin/bash dsh && mkdir -p /home/dsh && chown dsh:dsh /home/dsh
WORKDIR /home/dsh

ENTRYPOINT ["tini", "-g", "--", "/opt/dsh-web/start.sh"]
