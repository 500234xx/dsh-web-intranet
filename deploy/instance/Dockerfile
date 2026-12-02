FROM node:22-slim

ENV LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    DSH_DOC_RUNTIME_DIR=/opt/dsh-runtime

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
       tini zstd fontconfig fonts-noto-cjk poppler-utils qpdf jq zip unzip \
       7zip p7zip-rar \
       libreoffice-core-nogui libreoffice-writer-nogui libreoffice-calc-nogui libreoffice-impress-nogui libreoffice-java-common \
       openjdk-17-jre-headless \
       libpq5 unixodbc libmariadb3 \
    && fc-cache -f \
    && mkdir -p /opt/dsh-runtime/office/program /opt/dsh-runtime/java/bin /opt/dsh-runtime/7zip \
    && ln -sfn /usr/bin/soffice /opt/dsh-runtime/office/program/soffice \
    && ln -sfn /usr/bin/java /opt/dsh-runtime/java/bin/java \
    && ln -sfn /usr/bin/7z /opt/dsh-runtime/7zip/7z \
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

RUN useradd -m -s /bin/bash dsh && mkdir -p /home/dsh && chown dsh:dsh /home/dsh \
    && su -s /bin/bash dsh -c 'python3 - <<'\''PY'\''
import base64, os, pathlib, shutil, subprocess, tempfile
import docx

rt = pathlib.Path(os.environ["DSH_DOC_RUNTIME_DIR"])
assert str(rt) == "/opt/dsh-runtime", f"unexpected DSH_DOC_RUNTIME_DIR={rt}"
expected_links = {
    rt / "office/program/soffice": "/usr/bin/soffice",
    rt / "java/bin/java": "/usr/bin/java",
    rt / "7zip/7z": "/usr/bin/7z",
}
for link_path, target in expected_links.items():
    assert link_path.is_symlink(), f"missing symlink: {link_path}"
    assert os.readlink(link_path) == target, f"symlink {link_path} -> {os.readlink(link_path)} != {target}"
    assert os.access(link_path, os.X_OK), f"target not executable: {link_path}"

tmp = pathlib.Path(tempfile.mkdtemp(prefix="dsh-doc-rt-verify-"))
try:
    # 1) 无头 LibreOffice 非 root 用户独立 UserInstallation 中文排版转 PDF 探活
    doc_in = tmp / "probe.docx"
    d = docx.Document()
    d.add_heading("渝电光明离线文档转换探针", 1)
    tbl = d.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = "检查项"; tbl.cell(0, 1).text = "结论"
    tbl.cell(1, 0).text = "中文表格渲染"; tbl.cell(1, 1).text = "正常通过"
    d.save(str(doc_in))
    lo_prof = tmp / "lo-profile"
    subprocess.run(
        [
            str(rt / "office/program/soffice"),
            f"-env:UserInstallation=file://{lo_prof}",
            "--headless",
            "--convert-to",
            "pdf",
            "--outdir",
            str(tmp),
            str(doc_in),
        ],
        check=True,
    )
    pdf_txt = subprocess.check_output(["pdftotext", str(tmp / "probe.pdf"), "-"], text=True)
    assert "渝电光明离线文档转换探针" in pdf_txt and "中文表格渲染" in pdf_txt, f"LibreOffice PDF CJK check failed: {pdf_txt!r}"

    # 2) 真实 RAR5 归档列表探测（7z l -slt -ba -sccUTF-8）与单成员流式提取（7z x -so -spd -y --）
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

    # 3) 无头 Java 17 java.desktop 模块与 BufferedImage / Graphics2D 中文 PNG 渲染探活
    mods = subprocess.check_output([str(rt / "java/bin/java"), "--list-modules"], text=True)
    assert "java.desktop@" in mods, "openjdk-17-jre-headless missing java.desktop module"
    awt_cls_b64 = (
        "yv66vgAAAD0AmgoAAgADBwAEDAAFAAYBABBqYXZhL2xhbmcvT2JqZWN0AQAGPGluaXQ+AQADKClWCAAIAQARamF2YS5hd3QuaGVhZGxlc3MK"
        "AAoACwcADAwADQAOAQARamF2YS9sYW5nL0Jvb2xlYW4BAApnZXRCb29sZWFuAQAVKExqYXZhL2xhbmcvU3RyaW5nOylaBwAQAQAfamF2YS9s"
        "YW5nL0lsbGVnYWxTdGF0ZUV4Y2VwdGlvbggAEgEAH0V4cGVjdGVkIGphdmEuYXd0LmhlYWRsZXNzPXRydWUKAA8AFAwABQAVAQAVKExqYXZh"
        "L2xhbmcvU3RyaW5nOylWBwAXAQAcamF2YS9hd3QvaW1hZ2UvQnVmZmVyZWRJbWFnZQoAFgAZDAAFABoBAAYoSUlJKVYKABYAHAwAHQAeAQAO"
        "Y3JlYXRlR3JhcGhpY3MBABcoKUxqYXZhL2F3dC9HcmFwaGljczJEOwkAIAAhBwAiDAAjACQBABdqYXZhL2F3dC9SZW5kZXJpbmdIaW50cwEA"
        "FUtFWV9URVhUX0FOVElBTElBU0lORwEAHUxqYXZhL2F3dC9SZW5kZXJpbmdIaW50cyRLZXk7CQAgACYMACcAKAEAF1ZBTFVFX1RFWFRfQU5U"
        "SUFMSUFTX09OAQASTGphdmEvbGFuZy9PYmplY3Q7CgAqACsHACwMAC0ALgEAE2phdmEvYXd0L0dyYXBoaWNzMkQBABBzZXRSZW5kZXJpbmdI"
        "aW50AQAyKExqYXZhL2F3dC9SZW5kZXJpbmdIaW50cyRLZXk7TGphdmEvbGFuZy9PYmplY3Q7KVYJADAAMQcAMgwAMwA0AQAOamF2YS9hd3Qv"
        "Q29sb3IBAAVXSElURQEAEExqYXZhL2F3dC9Db2xvcjsKACoANgwANwA4AQAIc2V0Q29sb3IBABMoTGphdmEvYXd0L0NvbG9yOylWCgAqADoM"
        "ADsAPAEACGZpbGxSZWN0AQAHKElJSUkpVgoAMAAZBwA/AQANamF2YS9hd3QvRm9udAgAQQEACVNhbnNTZXJpZgoAPgBDDAAFAEQBABcoTGph"
        "dmEvbGFuZy9TdHJpbmc7SUkpVgoAKgBGDABHAEgBAAdzZXRGb250AQASKExqYXZhL2F3dC9Gb250OylWCABKAQAd5rid55S15YWJ5piOIE9G"
        "RCDmuLLmn5PmjqLpkogKACoATAwATQBEAQAKZHJhd1N0cmluZwoAKgBPDABQAAYBAAdkaXNwb3NlBwBSAQAdamF2YS9pby9CeXRlQXJyYXlP"
        "dXRwdXRTdHJlYW0KAFEAAwgAVQEAA3BuZwoAVwBYBwBZDABaAFsBABVqYXZheC9pbWFnZWlvL0ltYWdlSU8BAAV3cml0ZQEASShMamF2YS9h"
        "d3QvaW1hZ2UvUmVuZGVyZWRJbWFnZTtMamF2YS9sYW5nL1N0cmluZztMamF2YS9pby9PdXRwdXRTdHJlYW07KVoIAF0BABZQTkcgd3JpdGVy"
        "IHVuYXZhaWxhYmxlCgBRAF8MAGAAYQEAC3RvQnl0ZUFycmF5AQAEKClbQggAYwEAIUludmFsaWQgUE5HIGhlYWRlciBvciBlbXB0eSBpbWFn"
        "ZQkAZQBmBwBnDABoAGkBABBqYXZhL2xhbmcvU3lzdGVtAQADb3V0AQAVTGphdmEvaW8vUHJpbnRTdHJlYW07CgAWAGsMAGwAbQEACGdldFdp"
        "ZHRoAQADKClJCgAWAG8MAHAAbQEACWdldEhlaWdodBIAAAByDABzAHQBABdtYWtlQ29uY2F0V2l0aENvbnN0YW50cwEAFyhJSUkpTGphdmEv"
        "bGFuZy9TdHJpbmc7CgB2AHcHAHgMAHkAFQEAE2phdmEvaW8vUHJpbnRTdHJlYW0BAAdwcmludGxuBwB7AQAOQXd0UmVuZGVyUHJvYmUBAARD"
        "b2RlAQAPTGluZU51bWJlclRhYmxlAQAEbWFpbgEAFihbTGphdmEvbGFuZy9TdHJpbmc7KVYBAA1TdGFja01hcFRhYmxlBwCCAQACW0IBAApF"
        "eGNlcHRpb25zBwCFAQATamF2YS9sYW5nL0V4Y2VwdGlvbgEAClNvdXJjZUZpbGUBABNBd3RSZW5kZXJQcm9iZS5qYXZhAQAQQm9vdHN0cmFw"
        "TWV0aG9kcw8GAIoKAIsAjAcAjQwAcwCOAQAkamF2YS9sYW5nL2ludm9rZS9TdHJpbmdDb25jYXRGYWN0b3J5AQCYKExqYXZhL2xhbmcvaW52"
        "b2tlL01ldGhvZEhhbmRsZXMkTG9va3VwO0xqYXZhL2xhbmcvU3RyaW5nO0xqYXZhL2xhbmcvaW52b2tlL01ldGhvZFR5cGU7TGphdmEvbGFu"
        "Zy9TdHJpbmc7W0xqYXZhL2xhbmcvT2JqZWN0OylMamF2YS9sYW5nL2ludm9rZS9DYWxsU2l0ZTsIAJABAB1BV1RfUkVOREVSX09LIGJ5dGVz"
        "PQEgdz0BIGg9AQEADElubmVyQ2xhc3NlcwcAkwEAG2phdmEvYXd0L1JlbmRlcmluZ0hpbnRzJEtleQEAA0tleQcAlgEAJWphdmEvbGFuZy9p"
        "bnZva2UvTWV0aG9kSGFuZGxlcyRMb29rdXAHAJgBAB5qYXZhL2xhbmcvaW52b2tlL01ldGhvZEhhbmRsZXMBAAZMb29rdXAAIQB6AAIAAAAA"
        "AAIAAQAFAAYAAQB8AAAAHQABAAEAAAAFKrcAAbEAAAABAH0AAAAGAAEAAAAJAAkAfgB/AAIAfAAAAWAABgAFAAAA5BIHuAAJmgANuwAPWRIR"
        "twATv7sAFlkRAPAQQAW3ABhMK7YAG00ssgAfsgAltgApLLIAL7YANSwDAxEA8BBAtgA5LLsAMFkDEGsQW7cAPbYANSy7AD5ZEkAEEBS3AEK2"
        "AEUsEkkQDBAmtgBLLLYATrsAUVm3AFNOKxJULbgAVpoADbsAD1kSXLcAE78ttgBeOgQZBL4RAMihACwZBAMzEQD/fhEAiaAAHhkEBDMQUKAA"
        "FRkEBTMQTqAADBkEBjMQR58ADbsAD1kSYrcAE7+yAGQZBL4rtgBqK7YAbroAcQAAtgB1sQAAAAIAfQAAAE4AEwAAAAsACAAMABIADgAgAA8A"
        "JQAQAC8AEQA2ABIAQQATAFEAFABhABUAawAWAG8AFwB3ABgAgQAZAIsAGwCRABwAwwAdAM0AHwDjACAAgAAAABYABBL+AHgHABYHACoHAFH8"
        "ADcHAIEJAIMAAAAEAAEAhAADAIYAAAACAIcAiAAAAAgAAQCJAAEAjwCRAAAAEgACAJIAIACUBAkAlQCXAJkAGQ=="
    )
    (tmp / "AwtRenderProbe.class").write_bytes(base64.b64decode(awt_cls_b64))
    awt_out = subprocess.check_output(
        [str(rt / "java/bin/java"), "-Djava.awt.headless=true", "-cp", str(tmp), "AwtRenderProbe"],
        text=True,
    )
    assert "AWT_RENDER_OK" in awt_out, f"Java AWT headless probe failed: {awt_out!r}"
    print("[dsh-doc-runtime] non-root dsh self-check passed:", awt_out.strip())
finally:
    shutil.rmtree(tmp, ignore_errors=True)
PY'
WORKDIR /home/dsh

ENTRYPOINT ["tini", "-g", "--", "/opt/dsh-web/start.sh"]
