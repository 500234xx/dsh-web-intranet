FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir \
    "fastapi==0.115.6" \
    "uvicorn[standard]==0.32.1" \
    "httpx==0.28.1" \
    "python-multipart==0.0.20" \
    "packaging>=24.0"

# 预置「内网黄金标准 Python 包集」（43 款政企高频主包及其依赖闭包，全量覆盖 Python 3.12 与实例容器 Python 3.11 双 ABI 二进制轮子；存量卷启动自动差量补齐，运行期零外网穿透）
RUN set -eux; \
    mkdir -p /opt/pypi-seed /opt/artifacts-seed/cli-tools; \
    printf '%s\n' \
       "python-docx>=1.1.0" \
       "python-pptx>=1.0.0" \
       "openpyxl>=3.1.0" \
       "XlsxWriter>=3.2.0" \
       "xlrd>=2.0.1" \
       "olefile>=0.47" \
       "defusedxml>=0.7.1" \
       "pypdf>=5.0.0,<7.0.0" \
       "pdfplumber>=0.11.0" \
       "PyMuPDF>=1.24.0,<2.0.0" \
       "reportlab>=4.2.0" \
       "pillow>=10.3.0" \
       "markdown>=3.6" \
       "pandas>=2.2.0" \
       "numpy>=1.26.0" \
       "matplotlib>=3.9.0" \
       "tabulate>=0.9.0" \
       "requests>=2.32.0" \
       "httpx>=0.27.0" \
       "playwright>=1.49.0" \
       "fastapi>=0.115.0" \
       "uvicorn>=0.30.0" \
       "pydantic>=2.7.0" \
       "sqlalchemy>=2.0.30" \
       "pymysql>=1.1.1" \
       "psycopg2-binary>=2.9.9" \
       "redis>=5.0.0" \
       "pyyaml>=6.0.1" \
       "beautifulsoup4>=4.12.0" \
       "lxml>=5.2.0" \
       "jinja2>=3.1.4" \
       "python-dotenv>=1.0.1" \
       "pytest>=8.0.0" \
       "loguru>=0.7.2" \
       "orjson>=3.10.0" \
       "chardet>=5.2.0" \
       "tqdm>=4.66.0" \
       "et_xmlfile>=1.1.0" \
       "six>=1.16.0" \
       "typing_extensions>=4.10.0" \
       "iniconfig>=2.0.0" \
       "packaging>=24.0" \
       "apscheduler>=3.10.0,<4.0.0" \
       > /tmp/seed-reqs.txt; \
    pip download --only-binary=:all: -d /opt/pypi-seed -r /tmp/seed-reqs.txt; \
    pip download --only-binary=:all: --python-version 3.11 -d /opt/pypi-seed -r /tmp/seed-reqs.txt; \
    rm -f /tmp/seed-reqs.txt

RUN python3 - <<'PY'
import io
import tarfile
import time

now = int(time.time())
files = {
    "dsh-offline-helper-1.0.0/README.md": (
        "# 渝电小信 · 内网软件源本机配置助手 (v1.0.0)\n\n"
        "本工具包用于在内网办公终端或研发环境一键配置平台内置的 Python (pip) 与 Node (npm) 离线软件源。\n\n"
        "## Windows PowerShell 快速配置\n\n"
        "```powershell\n"
        ".\\setup-mirrors.ps1 -Origin https://<平台域名>\n"
        "```\n\n"
        "## Linux 快速配置\n\n"
        "```bash\n"
        "bash setup-mirrors.sh https://<平台域名>\n"
        "```\n"
    ),
    "dsh-offline-helper-1.0.0/setup-mirrors.sh": (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "ORIGIN=\"${1:-http://127.0.0.1:31081}\"\n"
        "ORIGIN=\"${ORIGIN%/}\"\n"
        "HOST=\"$(echo \"$ORIGIN\" | sed -E 's#^https?://([^/:]+).*#\\1#')\"\n"
        "pip config set global.index-url \"${ORIGIN}/pypi/simple/\"\n"
        "if [[ \"$ORIGIN\" == http://* ]]; then\n"
        "  pip config set global.trusted-host \"$HOST\"\n"
        "fi\n"
        "if command -v npm >/dev/null 2>&1; then\n"
        "  npm config set registry \"${ORIGIN}/npm/\"\n"
        "fi\n"
        "echo \"已绑定内网软件源: ${ORIGIN}\"\n"
    ),
    "dsh-offline-helper-1.0.0/setup-mirrors.ps1": (
        "param([string]$Origin = \"http://127.0.0.1:31081\")\n"
        "$Origin = $Origin.TrimEnd('/')\n"
        "$Uri = [System.Uri]$Origin\n"
        "pip config set global.index-url \"$Origin/pypi/simple/\"\n"
        "if ($Uri.Scheme -eq 'http') {\n"
        "  pip config set global.trusted-host $Uri.Host\n"
        "}\n"
        "if (Get-Command npm -ErrorAction SilentlyContinue) {\n"
        "  npm config set registry \"$Origin/npm/\"\n"
        "}\n"
        "Write-Host \"已绑定内网软件源: $Origin\"\n"
    ),
}

with tarfile.open("/opt/artifacts-seed/cli-tools/dsh-offline-helper-1.0.0.tar.gz", "w:gz") as tf:
    for name, text in files.items():
        raw = text.encode("utf-8")
        ti = tarfile.TarInfo(name)
        ti.size = len(raw)
        ti.mtime = now
        ti.mode = 0o755 if name.endswith(".sh") else 0o644
        tf.addfile(ti, io.BytesIO(raw))
PY

COPY app.py /app/app.py

EXPOSE 8080 8081

CMD ["python3", "/app/app.py"]
