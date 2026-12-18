FROM node:24-slim

# 构建期硬校验 Node >= 24.22.3（@deepseek-ai/dsh@0.3.0-rc.4 engines 最低版本，防止离线机命中过期 node:24-slim 缓存）
RUN node -e 'const [ma,mi,pa]=process.versions.node.split(".").map(Number); if (ma < 24 || (ma === 24 && (mi < 22 || (mi === 22 && pa < 3)))) { console.error("Node >= 24.22.3 required for @deepseek-ai/dsh@0.3.0-rc.4, got " + process.versions.node); process.exit(1); }'

ENV LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    DSH_DOC_RUNTIME_DIR=/opt/dsh-runtime \
    DSH_OPEN_API_URL=http://127.0.0.1:18935/api/open/v1

RUN if [ -f /etc/apt/sources.list.d/debian.sources ]; then \
        sed -i 's/^Components: main$/Components: main contrib non-free non-free-firmware/' /etc/apt/sources.list.d/debian.sources; \
    elif [ -f /etc/apt/sources.list ]; then \
        sed -i 's/ main$/ main contrib non-free non-free-firmware/' /etc/apt/sources.list; \
    fi \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
       python3 python3-pip python3-venv python-is-python3 \
       git ripgrep file libatomic1 \
       curl ca-certificates iptables procps \
       tini zstd fontconfig fonts-noto-cjk fonts-arphic-ukai fonts-arphic-uming fonts-wqy-zenhei \
       fonts-liberation2 fonts-crosextra-carlito fonts-crosextra-caladea \
       poppler-utils qpdf jq zip unzip \
       7zip p7zip-rar \
       libpq5 unixodbc libmariadb3 \
    && mkdir -p /opt/dsh-fonts /opt/dsh-runtime/office/program /opt/dsh-runtime/7zip \
    && ln -sfn /usr/bin/7z /opt/dsh-runtime/7zip/7z \
    && rm -rf /var/lib/apt/lists/*

COPY --from=deploy_root fonts/65-sgcc-doc-aliases.conf /etc/fonts/conf.d/65-sgcc-doc-aliases.conf
RUN fc-cache -f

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
    "olefile>=0.47" \
    "defusedxml>=0.7.1" \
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
    "mcp-server-fetch==2026.8.18"

# DSH 官方版本，锁定 0.3.0-rc.4（Node 24），不修改
RUN npm install -g @deepseek-ai/dsh@0.3.0-rc.4

ENV PLAYWRIGHT_BROWSERS_PATH=/root/.cache/ms-playwright \
    NODE_PATH=/usr/local/lib/node_modules

# dsh plugin 安装走 pnpm（profile 是 pnpm workspace）。全局装 pnpm、固定版本 tsx 与官方 PDF MCP 服务；
# 通过符号链接直接复用 @playwright/mcp@0.0.86 同版本内置 playwright / playwright-core 及单份 Chromium 二进制（零重复下载、零版本漂移，构建期真启动验通）。
RUN npm install -g pnpm@9.15.9 esbuild@0.25.0 http-proxy@1.18.1 tsx@4.19.3 @playwright/mcp@0.0.86 @modelcontextprotocol/server-pdf@2.0.4 \
    && ln -sfn /usr/local/lib/node_modules/@playwright/mcp/node_modules/playwright /usr/local/lib/node_modules/playwright \
    && ln -sfn /usr/local/lib/node_modules/@playwright/mcp/node_modules/playwright-core /usr/local/lib/node_modules/playwright-core \
    && /usr/local/lib/node_modules/@playwright/mcp/node_modules/.bin/playwright-core install --with-deps chromium \
    && ln -sfn "$(ls /root/.cache/ms-playwright/chromium-*/chrome-linux*/chrome | head -1)" /usr/bin/chromium \
    && python3 - <<'PY'
import glob, json, os, pathlib, subprocess, sys
import playwright

cache_dir = pathlib.Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"])

def _link_browsers(browsers_json_paths):
    for browsers_json in browsers_json_paths:
        if not browsers_json.is_file():
            continue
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
                print(f"[playwright] 复用已有浏览器: {want.name} -> {existing[0].name}")

py_bjson = pathlib.Path(playwright.__file__).resolve().parent / "driver" / "package" / "browsers.json"
node_bjson = pathlib.Path("/usr/local/lib/node_modules/playwright-core/browsers.json")
_link_browsers([py_bjson, node_bjson])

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
    _link_browsers([node_bjson])
    if not _probe_py_playwright():
        sys.exit("Python Playwright 启动验证失败")

node_probe = (
    "(async () => { const { chromium } = require('playwright'); "
    "const b = await chromium.launch({ headless: true, args: ['--no-sandbox'] }); "
    "const pg = await b.newPage(); await pg.setContent('<h1>node-ok</h1>'); "
    "const txt = await pg.locator('h1').textContent(); await b.close(); "
    "if (txt !== 'node-ok') process.exit(1); console.log('[playwright-node] 复用 Chromium 启动探活通过'); "
    "})().catch((e) => { console.error(e); process.exit(1); });"
)
r_node = subprocess.run(["node", "-e", node_probe], capture_output=True, text=True)
if r_node.returncode != 0:
    sys.exit(f"Node Playwright 启动验证失败: {r_node.stderr.strip()[:300]}")
print(r_node.stdout.strip())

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

# 离线浏览器兼容包构建（复用官方 core-js-builder@3.51.0 + WHATWG AbortSignal 垫片，产物验证后清理构建依赖零残留）
COPY dsh-web-compat-dom.js build-compat-bundle.mjs /opt/dsh-web/
RUN mkdir -p /tmp/dsh-compat-build \
    && cd /tmp/dsh-compat-build \
    && npm init -y >/dev/null 2>&1 \
    && npm install --no-audit --no-fund core-js-builder@3.51.0 \
    && node /opt/dsh-web/build-compat-bundle.mjs /opt/dsh-web/dsh-web-compat-bundle.js \
    && rm -rf /tmp/dsh-compat-build

# 运行期宿主脚本、开放公共服务 CLI、内置帮助静态配图、参考模板与平台骨架插件
COPY start.sh run-standaloneproxy.py preinstall-plugins.sh fulfill-plugins.sh bake-golden-profile.py admin-patch.mjs compaction-policy.mjs dsh-web-token-meter.mjs ptc-syntax-guard.mjs dsh-web-attachment-guard.mjs trace-export.mjs host-token.mjs host-csrf.mjs browser-start.sh browser-stop.sh browser-gate.mjs front-proxy.cjs playwright-mcp.json market-publish.py dsh-web-compat.mjs dsh-web-activity.mjs dsh-web-recover.mjs dsh-web-branding.mjs dsh-web-workspace.mjs dsh-web-mcp.mjs dsh-web-speech.mjs audit-watch.mjs /opt/dsh-web/
COPY dsh-open.py /usr/local/bin/dsh-open
COPY --from=deploy_root platform/assets/help/ /opt/dsh-web/help-assets/
RUN mkdir -p /services/platform/api/help && ln -sfn /opt/dsh-web/help-assets /services/platform/api/help/assets
COPY templates /opt/dsh-web/templates/
COPY plugins /opt/dsh-plugins/

RUN chmod +x /opt/dsh-web/start.sh /opt/dsh-web/run-standaloneproxy.py /opt/dsh-web/browser-start.sh /opt/dsh-web/browser-stop.sh /usr/local/bin/dsh-open \
    && ln -sfn /usr/local/bin/dsh-open /opt/dsh-runtime/office/program/soffice

ENV NPM_CONFIG_STORE_DIR=/opt/dsh-web/pnpm-store

RUN useradd -m -s /bin/bash dsh && mkdir -p /home/dsh /opt/dsh-web/golden-profile /opt/dsh-web/pnpm-store && chown dsh:dsh /home/dsh /opt/dsh-web/golden-profile /opt/dsh-web/pnpm-store \
    && su -s /bin/bash dsh -c 'NPM_CONFIG_STORE_DIR=/opt/dsh-web/pnpm-store python3 /opt/dsh-web/bake-golden-profile.py' \
    && chmod -R a+rX /opt/dsh-web/golden-profile \
    && chown -R dsh:dsh /opt/dsh-web/pnpm-store \
    && su -s /bin/bash dsh -c 'python3 -' <<'PY'
import base64, os, pathlib, shutil, subprocess, tempfile

rt = pathlib.Path(os.environ["DSH_DOC_RUNTIME_DIR"])
assert str(rt) == "/opt/dsh-runtime", f"unexpected DSH_DOC_RUNTIME_DIR={rt}"
expected_links = {
    rt / "office/program/soffice": "/usr/local/bin/dsh-open",
    rt / "7zip/7z": "/usr/bin/7z",
}
for link_path, target in expected_links.items():
    assert link_path.is_symlink(), f"missing symlink: {link_path}"
    assert os.readlink(link_path) == target, f"symlink {link_path} -> {os.readlink(link_path)} != {target}"
    assert os.access(link_path, os.X_OK), f"target not executable: {link_path}"

ver_out = subprocess.check_output([str(rt / "office/program/soffice"), "--version"], text=True)
assert "dsh-open remote doc-service bridge" in ver_out, ver_out
help_out = subprocess.check_output(["/usr/local/bin/dsh-open", "--help"], text=True)
assert "convert" in help_out and "extract" in help_out, help_out

tmp = pathlib.Path(tempfile.mkdtemp(prefix="dsh-slim-rt-verify-"))
try:
    rar_b64 = (
        "UmFyIRoHAQAzkrXlCgEFBgAFAQGAgACHVkikNgIDC6cABKcApIMCsHlRoYAAARjn"
        "m67lvZVBL+aguOmqjOagt+S+iy50eHQKAxNtlA9rC3bpK+a4neeUteWFieaYjlJB"
        "UuS4reaWh+a1i+ivleWGheWuuS0yMDI2Ch13VlEDBQQA"
    )
    rar_file = tmp / "sample.rar"
    rar_file.write_bytes(base64.b64decode(rar_b64))
    listed = subprocess.check_output(
        [str(rt / "7zip/7z"), "l", "-slt", "-ba", "-sccUTF-8", str(rar_file)],
        text=True,
    )
    assert "Path = 目录A/核验样例.txt" in listed, f"7z RAR list failed: {listed!r}"
    extracted = subprocess.check_output(
        [str(rt / "7zip/7z"), "x", "-so", "-spd", "-y", "--", str(rar_file), "目录A/核验样例.txt"],
        text=True,
    )
    assert extracted.strip() == "渝电光明RAR中文测试内容-2026", f"7z RAR extract failed: {extracted!r}"
    print("[dsh-slim-instance] non-root dsh self-check passed")
finally:
    shutil.rmtree(tmp, ignore_errors=True)
PY
WORKDIR /home/dsh

ENTRYPOINT ["tini", "-g", "--", "/opt/dsh-web/start.sh"]
