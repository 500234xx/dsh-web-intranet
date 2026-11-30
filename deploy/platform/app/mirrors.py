"""三合一「内网软件与依赖源中心」平台治理、分类分层、DSH 隔离与缺包申请模块（deploy/platform/app/mirrors.py）。

收口三大离线依赖与工具源的统一查询（全员/实例只读）与安全写入（仅 platform-admin + 同源校验 + 审计）：
1. Python (pip)：对接 pypi:8081 受控管理口，叠加 6 大业务分类与推荐主包/底层依赖分层，暴露 /api/pypi/packages 与 /api/admin/pypi/packages；
2. Node (npm)：对接 verdaccio:4873（受控账号 market-bot 鉴权），默认严格隔离隐藏 DSH 内部引擎与已纳管工作台插件/业务应用包（@dsh-web/ui 除外），叠加 5+1 分类分层，暴露 /api/mirrors/npm 与 /api/admin/mirrors/npm；
3. 通用驱动与离线工具库 (artifacts)：对接 pypi:8081，暴露 /api/mirrors/artifacts 与 /api/admin/mirrors/artifacts；
4. 包分类元数据治理（PUT /api/admin/mirrors/meta）与员工缺包需求申请闭环（GET/POST /api/mirrors/requests、PATCH /api/admin/mirrors/requests/{req_id}）。
"""

from __future__ import annotations

import asyncio
import io
import os
import re
import secrets
import tarfile
import urllib.parse

import httpx
from fastapi import Request
from fastapi.responses import JSONResponse

from app.catalog import (
    BUILTIN_WORKBENCH_PLUGINS,
    _PKG_NAME_RE,
    _TGZ_MAX,
    extract_tgz_manifest,
    publish_tgz_to_registry,
    unpublish_from_registry,
)
from app.foundation import MirrorGovernanceStore, directory_snapshot

PYPI_CATEGORIES = [
    {"id": "data", "label": "数据分析与表格"},
    {"id": "office", "label": "文档与办公处理"},
    {"id": "web", "label": "Web 与接口开发"},
    {"id": "db", "label": "数据库与存储"},
    {"id": "parse", "label": "网络爬虫与解析"},
    {"id": "deps", "label": "基础依赖库"},
]
PYPI_CATEGORY_MAP = {c["id"]: c["label"] for c in PYPI_CATEGORIES}
VALID_PYPI_CATEGORY_IDS = set(PYPI_CATEGORY_MAP.keys())

NPM_CATEGORIES = [
    {"id": "ui", "label": "UI 组件与图标"},
    {"id": "viz", "label": "图表与可视化"},
    {"id": "office", "label": "文档与表格"},
    {"id": "utils", "label": "网络与工具函数"},
    {"id": "build", "label": "构建与工程化"},
    {"id": "deps", "label": "底层依赖库"},
]
NPM_CATEGORY_MAP = {c["id"]: c["label"] for c in NPM_CATEGORIES}
VALID_NPM_CATEGORY_IDS = set(NPM_CATEGORY_MAP.keys())

DEFAULT_ARTIFACT_CATEGORIES = [
    {"id": "db-drivers", "label": "数据库客户端与驱动"},
    {"id": "runtimes", "label": "开发运行时与安装包"},
    {"id": "cli-tools", "label": "命令行与编辑器插件"},
    {"id": "fonts-docs", "label": "字体与办公组件"},
]
VALID_ARTIFACT_CATEGORY_IDS = {c["id"] for c in DEFAULT_ARTIFACT_CATEGORIES}

# 内网黄金标准 Python 主包字典（键为 PEP 503 归一化包名：覆盖 30 个政企高频主包 + 5 个基础兼容种子）
GOLDEN_PYPI_PACKAGES: dict[str, dict] = {
    # 文档与办公处理 (office)
    "python-docx": {
        "category": "office",
        "summary_zh": "Word（.docx）公文与报告结构化读写排版库",
        "featured": True,
    },
    "python-pptx": {
        "category": "office",
        "summary_zh": "PowerPoint（.pptx）汇报演示文稿自动生成与编辑库",
        "featured": True,
    },
    "openpyxl": {
        "category": "office",
        "summary_zh": "Excel（.xlsx）工作簿读写、单元格样式与公式处理库",
        "featured": True,
    },
    "xlsxwriter": {
        "category": "office",
        "summary_zh": "高性能 Excel 报表生成、条件格式与内嵌图表绘制库",
        "featured": True,
    },
    "pypdf": {
        "category": "office",
        "summary_zh": "纯 Python PDF 文档合并、拆分、加密水印与文本提取库",
        "featured": True,
    },
    "pdfplumber": {
        "category": "office",
        "summary_zh": "PDF 精细表格结构还原与页面版式坐标提取库",
        "featured": True,
    },
    "pillow": {
        "category": "office",
        "summary_zh": "Python 标准图像处理库（裁剪缩放、签章合成与格式转换）",
        "featured": True,
    },
    "markdown": {
        "category": "office",
        "summary_zh": "标准 Markdown 文本转 HTML 文档渲染与扩展解析库",
        "featured": True,
    },
    # 数据分析与表格 (data)
    "pandas": {
        "category": "data",
        "summary_zh": "结构化数据清洗、多维透视汇总与时间序列分析核心库",
        "featured": True,
    },
    "numpy": {
        "category": "data",
        "summary_zh": "高性能多维矩阵数组运算与科学数值计算基础库",
        "featured": True,
    },
    "tabulate": {
        "category": "data",
        "summary_zh": "终端与 Markdown 对齐表格优雅格式化输出工具库",
        "featured": True,
    },
    "orjson": {
        "category": "data",
        "summary_zh": "基于 Rust 内核的高吞吐 JSON 极速序列化与解析库",
        "featured": True,
    },
    # Web 与接口开发 (web)
    "fastapi": {
        "category": "web",
        "summary_zh": "基于类型注解的高性能现代异步 Web API 微服务框架",
        "featured": True,
    },
    "uvicorn": {
        "category": "web",
        "summary_zh": "轻量级高性能 ASGI 异步 Web 应用生产运行容器",
        "featured": True,
    },
    "pydantic": {
        "category": "web",
        "summary_zh": "强类型业务数据模型校验、清洗与配置解析核心库",
        "featured": True,
    },
    "httpx": {
        "category": "web",
        "summary_zh": "支持同步与异步并发调用的现代 HTTP 客户端库",
        "featured": True,
    },
    "jinja2": {
        "category": "web",
        "summary_zh": "高安全性 HTML 页面、通知正文与动态报表模板引擎",
        "featured": True,
    },
    # 数据库与存储 (db)
    "sqlalchemy": {
        "category": "db",
        "summary_zh": "企业级关系型数据库 ORM 映射、连接池与 SQL 构建工具包",
        "featured": True,
    },
    "pymysql": {
        "category": "db",
        "summary_zh": "纯 Python MySQL 与 MariaDB 关系型数据库连接驱动",
        "featured": True,
    },
    "psycopg2-binary": {
        "category": "db",
        "summary_zh": "PostgreSQL（兼容瀚高、人大金仓）高性能数据库客户端驱动",
        "featured": True,
    },
    "redis": {
        "category": "db",
        "summary_zh": "Redis 高速缓存、分布式锁与消息流客户端库",
        "featured": True,
    },
    # 网络爬虫与解析 (parse)
    "requests": {
        "category": "parse",
        "summary_zh": "简洁易用的 HTTP 接口调用与内网门户数据采集客户端",
        "featured": True,
    },
    "beautifulsoup4": {
        "category": "parse",
        "summary_zh": "HTML 与 XML 网页文档树遍历检索及正文抽取解析库",
        "featured": True,
    },
    "lxml": {
        "category": "parse",
        "summary_zh": "基于 libxml2 的高速 XML / HTML 与 XPath 规则解析库",
        "featured": True,
    },
    "pyyaml": {
        "category": "parse",
        "summary_zh": "YAML 工程配置文件安全加载与结构化序列化库",
        "featured": True,
    },
    "chardet": {
        "category": "parse",
        "summary_zh": "文本与网页字节流字符编码（GBK / UTF-8）自动检测库",
        "featured": True,
    },
    # 基础依赖库 (deps)
    "python-dotenv": {
        "category": "deps",
        "summary_zh": "从 .env 文件安全加载应用本地环境变量与配置项工具",
        "featured": True,
    },
    "pytest": {
        "category": "deps",
        "summary_zh": "Python 标准单元测试、参数化夹具与自动化断言框架",
        "featured": True,
    },
    "loguru": {
        "category": "deps",
        "summary_zh": "零配置开箱即用的结构化分级日志记录与文件轮转库",
        "featured": True,
    },
    "tqdm": {
        "category": "deps",
        "summary_zh": "批量数据处理与长耗时任务终端实时进度条工具",
        "featured": True,
    },
    "packaging": {
        "category": "deps",
        "summary_zh": "Python 标准版本号（PEP 440）比较与依赖规范解析基础库",
        "featured": True,
    },
    "typing-extensions": {
        "category": "deps",
        "summary_zh": "Python 跨版本静态类型注解向后兼容扩展基础库",
        "featured": True,
    },
    "six": {
        "category": "deps",
        "summary_zh": "Python 跨版本运行时工具函数兼容基础库",
        "featured": True,
    },
    "iniconfig": {
        "category": "deps",
        "summary_zh": "轻量级 .ini 分段工程配置文件解析基础库",
        "featured": True,
    },
    "et-xmlfile": {
        "category": "deps",
        "summary_zh": "面向大型电子表格的低内存流式 XML 节点写入基础库",
        "featured": True,
    },
}

# 内网黄金标准 Node (npm) 主包字典（键为小写包名：@dsh-web/ui + 11 个通用开发主包）
GOLDEN_NPM_PACKAGES: dict[str, dict] = {
    "@dsh-web/ui": {
        "category": "ui",
        "summary_zh": "信通千问青衡设计系统官方 React 组件库与语义主题令牌",
        "featured": True,
    },
    "lucide-react": {
        "category": "ui",
        "summary_zh": "轻量统一的线性矢量图标 React 组件集",
        "featured": True,
    },
    "clsx": {
        "category": "ui",
        "summary_zh": "极简零依赖的组件动态 CSS 类名条件拼接工具",
        "featured": True,
    },
    "echarts": {
        "category": "viz",
        "summary_zh": "Apache ECharts 企业级交互式统计图表与态势可视化引擎",
        "featured": True,
    },
    "xlsx": {
        "category": "office",
        "summary_zh": "SheetJS 纯前端与 Node 电子表格（.xlsx / .csv）解析与导出库",
        "featured": True,
    },
    "marked": {
        "category": "office",
        "summary_zh": "高性能 Markdown 语法解析与 HTML 编译工具库",
        "featured": True,
    },
    "dompurify": {
        "category": "office",
        "summary_zh": "富文本与 Markdown 页面渲染防 XSS 安全净化过滤库",
        "featured": True,
    },
    "axios": {
        "category": "utils",
        "summary_zh": "支持请求拦截器与超时控制的 Promise HTTP 网络客户端",
        "featured": True,
    },
    "dayjs": {
        "category": "utils",
        "summary_zh": "极简轻量的日期时间解析、时区换算与格式化工具库",
        "featured": True,
    },
    "lodash-es": {
        "category": "utils",
        "summary_zh": "支持按需打包裁剪的模块化数组、对象与防抖工具函数集",
        "featured": True,
    },
    "zustand": {
        "category": "build",
        "summary_zh": "轻量无样板代码的现代 React 响应式状态管理库",
        "featured": True,
    },
    "zod": {
        "category": "build",
        "summary_zh": "TypeScript 优先的运行时数据结构声明与接口表单校验库",
        "featured": True,
    },
}

_NPM_VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9._-]+)?$")
_PYPI_SAFE_FN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,180}\.(whl|tar\.gz)$")
_ARTIFACT_SAFE_FN_RE = re.compile(r"^[A-Za-z0-9\u4e00-\u9fa5][A-Za-z0-9._+\u4e00-\u9fa5-]{0,119}$")
_REQ_PKG_NAME_RE = re.compile(r"^[A-Za-z0-9@\u4e00-\u9fa5][A-Za-z0-9._/@+\u4e00-\u9fa5-]{0,119}$")

_SYSTEM_NPM_EXACT = {
    "@dsh-web/ui",
    "dsh-web-sample",
    "dsh-web-nav",
    "dsh-web-library",
    "dsh-web-market",
    "dsh-web-browser-sidebar",
    "dsh-web-entry-menu",
    "dsh-web-default-model",
}

_BUILTIN_DSH_PLUGIN_NAMES = {
    str(p.get("item") or "").strip().lower()
    for p in BUILTIN_WORKBENCH_PLUGINS
    if str(p.get("item") or "").strip()
}

MAX_PENDING_REQUESTS_PER_USER = 20


def normalize_pep503(name: str) -> str:
    """PEP 503 项目名称归一化：连续的 - / _ / . 折叠为单个 - 并转小写。"""
    return re.sub(r"[-_.]+", "-", str(name or "").strip()).lower().strip("-")


def is_system_npm_package(pkg_name: str) -> bool:
    """判定是否为平台底座内置/系统级 npm 包（禁止误删）。"""
    clean = str(pkg_name or "").strip().lower()
    if not clean:
        return False
    return clean.startswith("@deepseek-ai/") or clean in _SYSTEM_NPM_EXACT


def is_dsh_exclusive(
    pkg_name: str,
    *,
    catalog=None,
    dsh_catalog_names: set[str] | None = None,
) -> bool:
    """判定是否为 DSH 专属引擎件或已在工作台插件/业务应用目录纳管的专属包（@dsh-web/ui 除外）。"""
    clean = str(pkg_name or "").strip().lower()
    if not clean or clean == "@dsh-web/ui":
        return False
    if clean.startswith("@deepseek-ai/") or clean.startswith("dsh-web-"):
        return True
    if clean in _BUILTIN_DSH_PLUGIN_NAMES:
        return True
    if dsh_catalog_names is not None and clean in dsh_catalog_names:
        return True
    if catalog is not None:
        for row in catalog.list_all():
            if row.get("category") in ("plugin", "app") or row.get("kind") == "plugin":
                it = str(row.get("item") or "").strip().lower()
                if it and it != "@dsh-web/ui" and it == clean:
                    return True
    return False


def _parse_optional_bool(raw) -> bool | None:
    if raw is None:
        return None
    if isinstance(raw, bool):
        return raw
    s = str(raw).strip().lower()
    if not s:
        return None
    if s in ("1", "true", "yes", "on"):
        return True
    if s in ("0", "false", "no", "off"):
        return False
    return None


def _validate_npm_tgz_archive(data: bytes) -> dict:
    """校验通用 npm pack .tgz 安全性（防路径穿越/符号链接/炸弹）并提取合法 package.json。"""
    if not data or len(data) > _TGZ_MAX:
        raise ValueError("npm 包体积为空或超过 50MB 上限")
    try:
        manifest = extract_tgz_manifest(data)
    except Exception as exc:
        raise ValueError(f"非法的 npm .tgz 包（无法读取 package/package.json）: {exc}") from exc

    pkg = str(manifest.get("name") or "").strip()
    ver = str(manifest.get("version") or "").strip()
    if not pkg or not _PKG_NAME_RE.match(pkg):
        raise ValueError(f"package.json 中的包名格式非法: {pkg!r}")
    if not ver or not _NPM_VERSION_RE.match(ver):
        raise ValueError(f"package.json 中的版本号不符合 SemVer 规范: {ver!r}")

    total_uncompressed = 0
    max_total = 120 * 1024 * 1024
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        for m in tf.getmembers():
            norm = m.name.replace("\\", "/")
            if (
                "\x00" in norm
                or norm.startswith("/")
                or ".." in norm.split("/")
                or m.issym()
                or m.islnk()
                or m.isdev()
                or m.isfifo()
            ):
                raise ValueError(f"npm 包内存在非法路径或特殊链接文件: {m.name}")
            if m.isfile():
                total_uncompressed += m.size
                if total_uncompressed > max_total:
                    raise ValueError("npm 包解压后总体积超过 120MB 安全上限")
    return manifest


def _parse_pkg_spec(raw_spec: str) -> tuple[str, str]:
    """解析形如 lodash、lodash@4.17.21、@corp/utils 或 @corp/utils@1.2.0 的包规格。"""
    s = urllib.parse.unquote(str(raw_spec or "").strip()).strip("/")
    if not s:
        return "", ""
    if s.startswith("@"):
        slash_idx = s.find("/")
        if slash_idx < 0:
            return s, ""
        at_ver_idx = s.find("@", slash_idx + 1)
        if at_ver_idx > 0:
            return s[:at_ver_idx], s[at_ver_idx + 1 :]
        return s, ""
    if "@" in s:
        name_part, ver_part = s.split("@", 1)
        return name_part, ver_part
    return s, ""


def _resolve_pypi_meta(norm_name: str, db_meta: dict[str, dict]) -> tuple[str, str, bool, bool]:
    """返回 (category, summary_zh, featured, has_custom_meta)。"""
    custom = db_meta.get(norm_name)
    if custom is not None:
        cat = custom.get("category") or "deps"
        if cat not in VALID_PYPI_CATEGORY_IDS:
            cat = "deps"
        summary_zh = str(custom.get("summary_zh") or "").strip()
        if not summary_zh and norm_name in GOLDEN_PYPI_PACKAGES:
            summary_zh = GOLDEN_PYPI_PACKAGES[norm_name]["summary_zh"]
        return cat, summary_zh, bool(custom.get("featured")), True

    preset = GOLDEN_PYPI_PACKAGES.get(norm_name)
    if preset is not None:
        return (
            preset["category"],
            preset["summary_zh"],
            bool(preset.get("featured", True)),
            False,
        )
    return "deps", "", False, False


def _resolve_npm_meta(pkg_name: str, db_meta: dict[str, dict]) -> tuple[str, str, bool, bool]:
    """返回 (category, summary_zh, featured, has_custom_meta)。"""
    key = str(pkg_name or "").strip().lower()
    custom = db_meta.get(key)
    if custom is not None:
        cat = custom.get("category") or "deps"
        if cat not in VALID_NPM_CATEGORY_IDS:
            cat = "deps"
        summary_zh = str(custom.get("summary_zh") or "").strip()
        if not summary_zh and key in GOLDEN_NPM_PACKAGES:
            summary_zh = GOLDEN_NPM_PACKAGES[key]["summary_zh"]
        return cat, summary_zh, bool(custom.get("featured")), True

    preset = GOLDEN_NPM_PACKAGES.get(key)
    if preset is not None:
        return (
            preset["category"],
            preset["summary_zh"],
            bool(preset.get("featured", True)),
            False,
        )
    return "deps", "", False, False


def register_mirrors_routes(
    app,
    prefix: str,
    *,
    catalog,
    services,
    audit,
    identify,
    roles_of,
    service_token: str = "",
    public_origin: str = "",
    pypi_admin_transport: httpx.AsyncBaseTransport | None = None,
    mirror_store: MirrorGovernanceStore | None = None,
):
    store = mirror_store or MirrorGovernanceStore(
        getattr(audit, "engine", None) or getattr(catalog, "engine", None)
    )
    store.ensure()

    def _err(status: int, msg: str):
        return JSONResponse({"error": msg}, status_code=status)

    def _pub_origin(request: Request | None = None) -> str:
        cfg = (public_origin or os.environ.get("DSH_PUBLIC_ORIGIN") or "").strip().rstrip("/")
        if cfg:
            return cfg
        if request is not None:
            proto = (
                request.headers.get("x-forwarded-proto") or request.url.scheme or "http"
            ).split(",")[0].strip()
            host = (
                request.headers.get("x-forwarded-host")
                or request.headers.get("host")
                or request.url.netloc
                or "127.0.0.1:8000"
            ).split(",")[0].strip()
            return f"{proto}://{host}".rstrip("/")
        return "http://127.0.0.1:8000"

    def _pypi_admin_url() -> str:
        return os.environ.get("DSH_PYPI_ADMIN_URL", "http://pypi:8081").strip().rstrip("/")

    def _pypi_public_url() -> str:
        return os.environ.get("DSH_PYPI_PUBLIC_URL", "http://pypi:8080").strip().rstrip("/")

    def _npm_registry() -> str:
        return os.environ.get("DSH_NPM_REGISTRY", "http://verdaccio:4873").strip().rstrip("/")

    def _pf_token() -> str:
        return (service_token or os.environ.get("DSH_PLATFORM_API_TOKEN") or "").strip()

    def _is_service_token(request: Request) -> bool:
        auth = request.headers.get("authorization", "")
        if not auth.lower().startswith("token "):
            return False
        tok = auth.split(None, 1)[1].strip()
        if not tok:
            return False
        expected = _pf_token()
        if expected and secrets.compare_digest(tok, expected):
            return True
        for svc in services.list(with_token=True):
            st = svc.get("token") or ""
            if st and secrets.compare_digest(tok, st):
                return True
        return False

    def _check_same_origin(request: Request) -> JSONResponse | None:
        origin_hdr = (request.headers.get("origin") or "").strip()
        referer_hdr = (request.headers.get("referer") or "").strip()
        if not origin_hdr and not referer_hdr:
            return None

        allowed = set()
        cfg_orig = (public_origin or os.environ.get("DSH_PUBLIC_ORIGIN") or "").strip().rstrip("/").lower()
        if cfg_orig:
            allowed.add(cfg_orig)
        req_proto = (
            request.headers.get("x-forwarded-proto") or request.url.scheme or "http"
        ).split(",")[0].strip().lower()
        req_host = (
            request.headers.get("x-forwarded-host")
            or request.headers.get("host")
            or request.url.netloc
            or ""
        ).split(",")[0].strip().lower()
        if req_host:
            allowed.add(f"{req_proto}://{req_host}")

        if origin_hdr:
            if origin_hdr.lower() == "null" or origin_hdr.rstrip("/").lower() not in allowed:
                return _err(403, "跨源管理请求已被安全策略拦截")
            return None

        parsed_ref = urllib.parse.urlparse(referer_hdr)
        ref_origin = (
            f"{parsed_ref.scheme.lower()}://{parsed_ref.netloc.lower()}"
            if parsed_ref.scheme and parsed_ref.netloc
            else ""
        )
        if not ref_origin or ref_origin not in allowed:
            return _err(403, "跨源管理请求已被安全策略拦截")
        return None

    def _require_reader(request: Request):
        name, source = identify(request)
        if name and source in ("browser", "instance"):
            return name, None
        if _is_service_token(request):
            return "_service", None
        return None, _err(401, "login required")

    def _require_browser_user_write(request: Request):
        name, source = identify(request)
        if not name:
            return None, _err(401, "login required")
        if source != "browser":
            return None, _err(403, "forbidden")
        origin_err = _check_same_origin(request)
        if origin_err is not None:
            return None, origin_err
        return name, None

    def _require_admin_write(request: Request):
        name, source = identify(request)
        if not name:
            return None, _err(401, "login required")
        if source != "browser" or "platform-admin" not in set(roles_of(name) or ()):
            return None, _err(403, "forbidden")
        origin_err = _check_same_origin(request)
        if origin_err is not None:
            return None, origin_err
        return name, None

    def _extract_upload_meta_fields(
        ecosystem: str,
        raw_cat: str | None,
        raw_summary: str | None,
        raw_featured,
    ) -> tuple[dict | None, JSONResponse | None]:
        valid_cats = VALID_PYPI_CATEGORY_IDS if ecosystem == "pypi" else VALID_NPM_CATEGORY_IDS
        cat_str = str(raw_cat or "").strip().lower()
        if cat_str == "auto":
            cat_str = ""
        sum_str = str(raw_summary or "").strip()[:300]
        feat_opt = _parse_optional_bool(raw_featured)

        if not cat_str and not sum_str and feat_opt is None:
            return None, None

        if cat_str and cat_str not in valid_cats:
            return None, _err(400, f"无效的软件包分类: {cat_str!r}")

        return {
            "category": cat_str,
            "summary_zh": sum_str,
            "featured": feat_opt,
        }, None

    def _apply_upload_meta(actor: str, ecosystem: str, pkg_key: str, meta_spec: dict | None) -> None:
        if not meta_spec:
            return
        db_map = store.list_package_meta(ecosystem)
        if ecosystem == "pypi":
            base_cat, base_sum, base_feat, _ = _resolve_pypi_meta(normalize_pep503(pkg_key), db_map)
        else:
            base_cat, base_sum, base_feat, _ = _resolve_npm_meta(pkg_key, db_map)

        explicit_cat = meta_spec["category"]
        final_cat = explicit_cat or base_cat or "deps"
        if meta_spec["featured"] is not None:
            final_feat = bool(meta_spec["featured"])
        elif explicit_cat:
            final_feat = explicit_cat != "deps"
        else:
            final_feat = base_feat

        final_sum = meta_spec["summary_zh"] if meta_spec["summary_zh"] else base_sum
        store.upsert_package_meta(
            actor,
            ecosystem=ecosystem,
            pkg_key=pkg_key,
            category=final_cat,
            summary_zh=final_sum,
            featured=final_feat,
        )

    # =========================================================================
    # 1. Python (pip) 离线源查询与管理
    # =========================================================================
    async def list_pypi_packages(request: Request):
        _, err = _require_reader(request)
        if err:
            return err
        pub_orig = _pub_origin(request)
        trusted_host = urllib.parse.urlparse(pub_orig).hostname or "127.0.0.1"
        adm_url = _pypi_admin_url()
        tok = _pf_token()
        try:
            async with httpx.AsyncClient(timeout=10.0, transport=pypi_admin_transport) as cli:
                r = await cli.get(
                    f"{adm_url}/internal/pypi/packages",
                    headers={"Authorization": f"Bearer {tok}"},
                )
        except httpx.HTTPError as exc:
            return _err(502, f"内网 Python 软件源服务暂不可达: {exc}")

        if r.status_code != 200:
            detail = (
                r.json().get("error")
                if "application/json" in (r.headers.get("content-type") or "")
                else r.text[:160]
            )
            return _err(502, f"读取内网 Python 软件源列表失败: {detail}")

        payload = r.json() if isinstance(r.json(), dict) else {}
        db_pypi_meta = store.list_package_meta("pypi")

        projects = []
        featured_count = 0
        dep_count = 0
        for proj in payload.get("projects") or []:
            norm = proj.get("normalized_name") or normalize_pep503(proj.get("name") or "")
            cat, summary_zh, is_featured, has_custom = _resolve_pypi_meta(norm, db_pypi_meta)
            if is_featured:
                featured_count += 1
            else:
                dep_count += 1
            files_out = []
            for f in proj.get("files") or []:
                fn = str(f.get("filename") or "")
                files_out.append(
                    {
                        **f,
                        "download_url": f"{pub_orig}/pypi/packages/{urllib.parse.quote(fn, safe='._+-')}",
                    }
                )
            orig_summary = str(proj.get("summary") or "").strip()
            projects.append(
                {
                    **proj,
                    "normalized_name": norm,
                    "category": cat,
                    "category_label": PYPI_CATEGORY_MAP.get(cat, "基础依赖库"),
                    "summary_zh": summary_zh,
                    "raw_summary": orig_summary,
                    "summary": summary_zh or orig_summary,
                    "featured": is_featured,
                    "has_custom_meta": has_custom,
                    "latest_download_url": files_out[0]["download_url"] if files_out else "",
                    "files": files_out,
                }
            )

        projects.sort(
            key=lambda p: (
                0 if p.get("featured") else 1,
                str(p.get("normalized_name") or p.get("name") or "").lower(),
            )
        )

        raw_stats = payload.get("stats") or {}
        return {
            "public_index_url": f"{pub_orig}/pypi/simple/",
            "internal_index_url": f"{_pypi_public_url()}/simple/",
            "trusted_host": trusted_host,
            "categories": PYPI_CATEGORIES,
            "stats": {
                "project_count": len(projects),
                "featured_count": featured_count,
                "dep_count": dep_count,
                "file_count": int(raw_stats.get("file_count") or 0),
                "total_bytes": int(raw_stats.get("total_bytes") or 0),
            },
            "projects": projects,
        }

    async def admin_upload_pypi_packages(request: Request):
        actor, err = _require_admin_write(request)
        if err:
            return err

        ctype = (request.headers.get("content-type") or "").lower()
        adm_url = _pypi_admin_url()
        tok = _pf_token()
        files_to_send: list[tuple[str, bytes]] = []
        meta_spec: dict | None = None

        if "multipart/form-data" in ctype:
            form = await request.form()
            meta_spec, meta_err = _extract_upload_meta_fields(
                "pypi",
                form.get("category"),
                form.get("summary_zh"),
                form.get("featured"),
            )
            if meta_err is not None:
                return meta_err
            uploads = [*form.getlist("files"), *form.getlist("file")]
            file_objs = [u for u in uploads if hasattr(u, "read") and getattr(u, "filename", None)]
            if not file_objs:
                return _err(400, "请选择至少一个 .whl 或 .tar.gz 离线包文件")
            for uf in file_objs:
                fn = str(uf.filename or "").strip()
                if not _PYPI_SAFE_FN_RE.match(fn) or ".." in fn or "/" in fn or "\\" in fn:
                    return _err(400, f"非法的 Python 包文件名: {fn}")
                raw = await uf.read(200 * 1024 * 1024 + 1)
                if len(raw) > 200 * 1024 * 1024:
                    return _err(413, f"文件 {fn} 超过 200MB 大小上限")
                files_to_send.append((fn, raw))
        else:
            meta_spec, meta_err = _extract_upload_meta_fields(
                "pypi",
                request.query_params.get("category") or request.headers.get("x-category"),
                request.query_params.get("summary_zh"),
                request.query_params.get("featured") or request.headers.get("x-featured"),
            )
            if meta_err is not None:
                return meta_err
            fn = (
                request.headers.get("x-filename")
                or request.query_params.get("filename")
                or ""
            ).strip()
            if not fn or not _PYPI_SAFE_FN_RE.match(fn) or ".." in fn or "/" in fn or "\\" in fn:
                return _err(400, "缺少合法的 X-Filename（仅支持标准 .whl 或 .tar.gz 文件）")
            raw = await request.body()
            if not raw:
                return _err(400, "上传文件内容为空")
            if len(raw) > 200 * 1024 * 1024:
                return _err(413, f"文件 {fn} 超过 200MB 大小上限")
            files_to_send.append((fn, raw))

        multipart_files = [
            ("files", (fn, raw, "application/octet-stream")) for fn, raw in files_to_send
        ]
        try:
            async with httpx.AsyncClient(timeout=120.0, transport=pypi_admin_transport) as cli:
                r = await cli.post(
                    f"{adm_url}/internal/pypi/packages",
                    headers={"Authorization": f"Bearer {tok}"},
                    data={"uploaded_by": actor},
                    files=multipart_files,
                )
        except httpx.HTTPError as exc:
            return _err(502, f"连接内网 Python 软件源管理口失败: {exc}")

        resp_json = r.json() if "application/json" in (r.headers.get("content-type") or "") else {}
        if r.status_code not in (200, 201):
            return _err(
                r.status_code if r.status_code in (400, 409, 413) else 502,
                resp_json.get("error") or r.text[:200],
            )

        saved = resp_json.get("files") or []
        if meta_spec:
            seen_norms: set[str] = set()
            for x in saved:
                norm_k = normalize_pep503(str(x.get("normalized_name") or x.get("name") or ""))
                if norm_k and norm_k not in seen_norms:
                    seen_norms.add(norm_k)
                    _apply_upload_meta(actor, "pypi", norm_k, meta_spec)

        names = [str(x.get("filename") or "") for x in saved if x.get("filename")]
        total_bytes = sum(int(x.get("size") or 0) for x in saved)
        target = names[0] if len(names) == 1 else f"{names[0]} 等 {len(names)} 个包" if names else "pypi"
        audit.record(
            actor,
            "pypi_upload",
            target[:120],
            {
                "count": len(saved),
                "filenames": ", ".join(names)[:240],
                "total_bytes": total_bytes,
            },
        )
        return {"ok": True, "files": saved, "count": len(saved)}

    async def admin_delete_pypi_package(filename: str, request: Request):
        actor, err = _require_admin_write(request)
        if err:
            return err
        clean_fn = str(filename or "").strip()
        if (
            not clean_fn
            or "/" in clean_fn
            or "\\" in clean_fn
            or ".." in clean_fn
            or not _PYPI_SAFE_FN_RE.match(clean_fn)
        ):
            return _err(400, f"非法的包文件名: {filename}")

        adm_url = _pypi_admin_url()
        tok = _pf_token()
        try:
            async with httpx.AsyncClient(timeout=20.0, transport=pypi_admin_transport) as cli:
                r = await cli.delete(
                    f"{adm_url}/internal/pypi/packages/{urllib.parse.quote(clean_fn, safe='')}",
                    headers={"Authorization": f"Bearer {tok}"},
                )
        except httpx.HTTPError as exc:
            return _err(502, f"连接内网 Python 软件源管理口失败: {exc}")

        resp_json = r.json() if "application/json" in (r.headers.get("content-type") or "") else {}
        if r.status_code == 404:
            return _err(404, resp_json.get("error") or f"未找到包文件: {clean_fn}")
        if r.status_code != 200:
            return _err(502, resp_json.get("error") or f"删除失败（HTTP {r.status_code}）")

        audit.record(actor, "pypi_delete", clean_fn, {"filename": clean_fn})
        return {"ok": True, "removed": clean_fn}

    # =========================================================================
    # 2. Node (npm) 离线源查询与管理（对接 Verdaccio 6 + DSH 隔离）
    # =========================================================================
    async def list_npm_packages(request: Request):
        caller_name, err = _require_reader(request)
        if err:
            return err
        _, caller_src = identify(request)
        is_admin_browser = (
            bool(caller_name)
            and caller_name != "_service"
            and caller_src == "browser"
            and ("platform-admin" in set(roles_of(caller_name) or ()))
        )
        want_include_dsh = _parse_optional_bool(request.query_params.get("include_dsh")) is True
        include_dsh = bool(is_admin_browser and want_include_dsh)

        pub_orig = _pub_origin(request)
        reg = _npm_registry()
        try:
            r = await asyncio.to_thread(httpx.get, f"{reg}/-/verdaccio/data/packages", timeout=10.0)
        except httpx.HTTPError as exc:
            return _err(502, f"内网 npm 制品源暂不可达: {exc}")

        if r.status_code != 200:
            return _err(502, f"读取内网 npm 源列表失败（HTTP {r.status_code}）")

        raw_list = r.json() if isinstance(r.json(), list) else []
        all_cat_rows = catalog.list_all()
        builtin_cat_names = {
            str(row.get("item") or "").strip().lower()
            for row in all_cat_rows
            if row.get("source") == "builtin" and str(row.get("item") or "").strip()
        }
        dsh_catalog_names = {
            str(row.get("item") or "").strip().lower()
            for row in all_cat_rows
            if (row.get("category") in ("plugin", "app") or row.get("kind") == "plugin")
            and str(row.get("item") or "").strip()
            and str(row.get("item") or "").strip().lower() != "@dsh-web/ui"
        }
        db_npm_meta = store.list_package_meta("npm")

        def _fetch_featured_versions(pkg_name: str, fallback_ver: str, fallback_time: str, fallback_desc: str):
            versions_list = [fallback_ver] if fallback_ver else []
            latest_ver = fallback_ver
            updated_at = fallback_time
            desc = fallback_desc
            try:
                quoted = urllib.parse.quote(pkg_name, safe="@")
                dr = httpx.get(f"{reg}/{quoted}", timeout=3.0)
                if dr.status_code == 200 and isinstance(dr.json(), dict):
                    djson = dr.json()
                    vdict = djson.get("versions") or {}
                    if isinstance(vdict, dict) and vdict:
                        versions_list = list(vdict.keys())
                    if not latest_ver:
                        latest_ver = str(
                            (djson.get("dist-tags") or {}).get("latest")
                            or (versions_list[-1] if versions_list else "")
                        )
                    if not updated_at and isinstance(djson.get("time"), dict):
                        updated_at = str(
                            djson["time"].get("modified") or djson["time"].get(latest_ver) or ""
                        )
                    if not desc:
                        desc = str(djson.get("description") or "")
            except Exception:
                pass
            return versions_list, latest_ver, updated_at, desc

        packages = []
        total_dsh_count = 0
        hidden_dsh_count = 0
        featured_count = 0
        dep_count = 0
        to_enrich_featured: list[dict] = []

        for entry in raw_list:
            if not isinstance(entry, dict):
                continue
            pkg_name = str(entry.get("name") or "").strip()
            if not pkg_name:
                continue

            dsh_excl = is_dsh_exclusive(pkg_name, dsh_catalog_names=dsh_catalog_names)
            if dsh_excl:
                total_dsh_count += 1
                if not include_dsh:
                    hidden_dsh_count += 1
                    continue

            latest_ver = str(
                entry.get("version")
                or (
                    (entry.get("dist-tags") or {}).get("latest")
                    if isinstance(entry.get("dist-tags"), dict)
                    else ""
                )
                or ""
            ).strip()
            raw_desc = str(entry.get("description") or "").strip()
            updated_at = str(entry.get("time") or entry.get("date") or "").strip()

            cat, summary_zh, is_featured, has_custom = _resolve_npm_meta(pkg_name, db_npm_meta)
            if dsh_excl and not has_custom:
                cat = "deps"
                is_featured = False

            versions_raw = entry.get("versions")
            needs_doc_fetch = False
            if isinstance(versions_raw, list) and versions_raw:
                versions_list = [str(v) for v in versions_raw if v]
            elif isinstance(versions_raw, dict) and versions_raw:
                versions_list = list(versions_raw.keys())
            else:
                versions_list = [latest_ver] if latest_ver else []
                # 性能优化：底层非主推包与 DSH 专属包直接使用 Verdaccio 列表字段，零额外串行 HTTP 请求
                if is_featured and not dsh_excl:
                    needs_doc_fetch = True

            is_sys = is_system_npm_package(pkg_name) or (pkg_name.lower() in builtin_cat_names)
            if not dsh_excl:
                if is_featured:
                    featured_count += 1
                else:
                    dep_count += 1

            base_tar = pkg_name.split("/")[-1]
            dl_url = (
                f"{pub_orig}/npm/{urllib.parse.quote(pkg_name, safe='@/')}/-/"
                f"{urllib.parse.quote(base_tar, safe='._+-')}-{urllib.parse.quote(latest_ver, safe='._+-')}.tgz"
                if latest_ver
                else ""
            )

            item = {
                "name": pkg_name,
                "latest_version": latest_ver,
                "versions": versions_list,
                "category": cat,
                "category_label": NPM_CATEGORY_MAP.get(cat, "底层依赖库"),
                "summary_zh": summary_zh,
                "raw_description": raw_desc,
                "description": summary_zh or raw_desc,
                "featured": is_featured,
                "has_custom_meta": has_custom,
                "is_system": is_sys,
                "is_dsh_exclusive": dsh_excl,
                "download_url": dl_url,
                "updated_at": updated_at,
            }
            packages.append(item)
            if needs_doc_fetch:
                to_enrich_featured.append(item)

        if to_enrich_featured:
            sem = asyncio.Semaphore(8)

            async def _enrich_task(it: dict) -> None:
                async with sem:
                    v_list, l_ver, u_at, d_txt = await asyncio.to_thread(
                        _fetch_featured_versions,
                        it["name"],
                        it["latest_version"],
                        it["updated_at"],
                        it["raw_description"],
                    )
                    it["versions"] = v_list
                    it["latest_version"] = l_ver
                    it["updated_at"] = u_at
                    it["raw_description"] = d_txt
                    it["description"] = it["summary_zh"] or d_txt
                    if l_ver and not it["download_url"]:
                        base_tar = it["name"].split("/")[-1]
                        it["download_url"] = (
                            f"{pub_orig}/npm/{urllib.parse.quote(it['name'], safe='@/')}/-/"
                            f"{urllib.parse.quote(base_tar, safe='._+-')}-{urllib.parse.quote(l_ver, safe='._+-')}.tgz"
                        )

            await asyncio.gather(*(_enrich_task(it) for it in to_enrich_featured))

        # 排序：@dsh-web/ui 第 1 置顶 -> 推荐通用主包 -> 普通底层依赖 -> DSH 专属件（管理员巡检态）
        packages.sort(
            key=lambda p: (
                0
                if p["name"].lower() == "@dsh-web/ui"
                else (
                    3
                    if p["is_dsh_exclusive"]
                    else (1 if p["featured"] else 2)
                ),
                p["name"].lower(),
            )
        )
        return {
            "public_registry_url": f"{pub_orig}/npm/",
            "internal_registry_url": reg,
            "categories": NPM_CATEGORIES,
            "stats": {
                "package_count": len(packages),
                "featured_count": featured_count,
                "dep_count": dep_count,
                "hidden_dsh_count": hidden_dsh_count,
                "dsh_exclusive_count": total_dsh_count,
            },
            "packages": packages,
        }

    async def admin_upload_npm_packages(request: Request):
        actor, err = _require_admin_write(request)
        if err:
            return err

        ctype = (request.headers.get("content-type") or "").lower()
        tgz_blobs: list[tuple[str, bytes]] = []
        meta_spec: dict | None = None

        if "multipart/form-data" in ctype:
            form = await request.form()
            meta_spec, meta_err = _extract_upload_meta_fields(
                "npm",
                form.get("category"),
                form.get("summary_zh"),
                form.get("featured"),
            )
            if meta_err is not None:
                return meta_err
            uploads = [*form.getlist("files"), *form.getlist("file")]
            file_objs = [u for u in uploads if hasattr(u, "read") and getattr(u, "filename", None)]
            if not file_objs:
                return _err(400, "请选择至少一个标准 npm pack 生成的 .tgz 包文件")
            for uf in file_objs:
                raw = await uf.read(_TGZ_MAX + 1)
                if len(raw) > _TGZ_MAX:
                    return _err(413, f"文件 {uf.filename} 超过 50MB 大小上限")
                tgz_blobs.append((str(uf.filename or "package.tgz"), raw))
        else:
            meta_spec, meta_err = _extract_upload_meta_fields(
                "npm",
                request.query_params.get("category") or request.headers.get("x-category"),
                request.query_params.get("summary_zh"),
                request.query_params.get("featured") or request.headers.get("x-featured"),
            )
            if meta_err is not None:
                return meta_err
            raw = await request.body()
            if not raw:
                return _err(400, "上传的 .tgz 文件内容为空")
            if len(raw) > _TGZ_MAX:
                return _err(413, "单个 npm .tgz 包不能超过 50MB")
            tgz_blobs.append((request.headers.get("x-filename") or "package.tgz", raw))

        reg = _npm_registry()
        uploaded = []
        for orig_fn, raw_bytes in tgz_blobs:
            try:
                manifest = _validate_npm_tgz_archive(raw_bytes)
            except ValueError as exc:
                return _err(400, f"{orig_fn}: {exc}")
            pkg_name = manifest["name"]
            version = manifest["version"]
            ok, msg = await asyncio.to_thread(publish_tgz_to_registry, raw_bytes, manifest, reg)
            if not ok:
                code = 409 if "已在源上且内容不同" in msg else 502
                return _err(code, msg)
            if meta_spec:
                _apply_upload_meta(actor, "npm", pkg_name, meta_spec)
            uploaded.append(
                {
                    "name": pkg_name,
                    "version": version,
                    "description": str(manifest.get("description") or ""),
                    "size": len(raw_bytes),
                    "status": msg,
                }
            )
            audit.record(
                actor,
                "npm_upload",
                f"{pkg_name}@{version}",
                {"name": pkg_name, "version": version, "bytes": len(raw_bytes)},
            )

        return {"ok": True, "uploaded": uploaded, "count": len(uploaded)}

    async def _handle_delete_npm(request: Request, pkg_spec: str = ""):
        actor, err = _require_admin_write(request)
        if err:
            return err

        q_name = (request.query_params.get("name") or "").strip()
        q_ver = (request.query_params.get("version") or "").strip()
        if q_name:
            pkg_name, version = q_name, q_ver
        else:
            pkg_name, parsed_ver = _parse_pkg_spec(pkg_spec)
            version = q_ver or parsed_ver

        if not pkg_name or not _PKG_NAME_RE.match(pkg_name):
            return _err(400, f"非法的 npm 包名称: {pkg_name!r}")
        if version and not _NPM_VERSION_RE.match(version):
            return _err(400, f"非法的版本号格式: {version!r}")

        existing_cat = catalog.get_item(pkg_name)
        if is_system_npm_package(pkg_name) or (existing_cat and existing_cat.get("source") == "builtin"):
            return _err(400, f"系统预置核心包 {pkg_name} 受保护不可删除")

        reg = _npm_registry()
        ok, status_code, detail = await asyncio.to_thread(
            unpublish_from_registry, pkg_name, reg, version=version
        )
        if not ok:
            return _err(status_code, detail)

        target = f"{pkg_name}@{version}" if version else pkg_name
        audit.record(
            actor,
            "npm_delete",
            target,
            {"name": pkg_name, **({"version": version} if version else {})},
        )
        return {"ok": True, "removed": target}

    async def admin_delete_npm_query(request: Request):
        return await _handle_delete_npm(request, "")

    async def admin_delete_npm_path(pkg_spec: str, request: Request):
        return await _handle_delete_npm(request, pkg_spec)

    # =========================================================================
    # 3. 通用驱动与离线工具库 (artifacts) 查询与管理
    # =========================================================================
    async def list_artifacts(request: Request):
        _, err = _require_reader(request)
        if err:
            return err
        pub_orig = _pub_origin(request)
        adm_url = _pypi_admin_url()
        tok = _pf_token()
        try:
            async with httpx.AsyncClient(timeout=10.0, transport=pypi_admin_transport) as cli:
                r = await cli.get(
                    f"{adm_url}/internal/artifacts",
                    headers={"Authorization": f"Bearer {tok}"},
                )
        except httpx.HTTPError as exc:
            return _err(502, f"内网离线驱动工具库暂不可达: {exc}")

        if r.status_code != 200:
            detail = (
                r.json().get("error")
                if "application/json" in (r.headers.get("content-type") or "")
                else r.text[:160]
            )
            return _err(502, f"读取离线驱动工具库列表失败: {detail}")

        payload = r.json() if isinstance(r.json(), dict) else {}
        items_out = []
        for it in payload.get("items") or []:
            cat = str(it.get("category") or "")
            fn = str(it.get("filename") or "")
            items_out.append(
                {
                    **it,
                    "download_url": f"{pub_orig}/artifacts/{urllib.parse.quote(cat, safe='')}/{urllib.parse.quote(fn, safe='')}",
                }
            )
        return {
            "public_base_url": f"{pub_orig}/artifacts",
            "internal_base_url": f"{_pypi_public_url()}/artifacts",
            "categories": payload.get("categories") or DEFAULT_ARTIFACT_CATEGORIES,
            "stats": payload.get("stats") or {"file_count": 0, "total_bytes": 0},
            "items": items_out,
        }

    async def admin_upload_artifacts(request: Request):
        actor, err = _require_admin_write(request)
        if err:
            return err

        ctype = (request.headers.get("content-type") or "").lower()
        if "multipart/form-data" not in ctype:
            return _err(400, "请使用 multipart/form-data 上传驱动或离线工具包")

        form = await request.form()
        category = str(form.get("category") or "").strip()
        if category not in VALID_ARTIFACT_CATEGORY_IDS:
            return _err(400, f"无效的离线工具分类: {category!r}")
        version = str(form.get("version") or "").strip()[:64]
        description = str(form.get("description") or "").strip()[:500]
        explicit_fn = str(form.get("filename") or "").strip()
        uploads = [*form.getlist("files"), *form.getlist("file")]
        file_objs = [u for u in uploads if hasattr(u, "read") and getattr(u, "filename", None)]
        if not file_objs:
            return _err(400, "请选择至少一个驱动或离线工具文件")

        multipart_files = []
        for idx, uf in enumerate(file_objs):
            fn = (
                explicit_fn
                if (explicit_fn and len(file_objs) == 1 and idx == 0)
                else str(uf.filename or "").strip()
            )
            if not fn or "/" in fn or "\\" in fn or ".." in fn or not _ARTIFACT_SAFE_FN_RE.match(fn):
                return _err(400, f"非法的离线工具文件名: {fn!r}")
            raw = await uf.read(300 * 1024 * 1024 + 1)
            if len(raw) > 300 * 1024 * 1024:
                return _err(413, f"文件 {fn} 超过 300MB 大小上限")
            if not raw:
                return _err(400, f"文件 {fn} 内容为空")
            multipart_files.append(("files", (fn, raw, "application/octet-stream")))

        adm_url = _pypi_admin_url()
        tok = _pf_token()
        try:
            async with httpx.AsyncClient(timeout=180.0, transport=pypi_admin_transport) as cli:
                r = await cli.post(
                    f"{adm_url}/internal/artifacts",
                    headers={"Authorization": f"Bearer {tok}"},
                    data={
                        "category": category,
                        "version": version,
                        "description": description,
                        "uploaded_by": actor,
                    },
                    files=multipart_files,
                )
        except httpx.HTTPError as exc:
            return _err(502, f"连接内网离线工具库管理口失败: {exc}")

        resp_json = r.json() if "application/json" in (r.headers.get("content-type") or "") else {}
        if r.status_code not in (200, 201):
            return _err(
                r.status_code if r.status_code in (400, 413) else 502,
                resp_json.get("error") or r.text[:200],
            )

        saved_items = resp_json.get("items") or []
        for it in saved_items:
            fn = str(it.get("filename") or "")
            audit.record(
                actor,
                "artifact_upload",
                f"{category}/{fn}"[:120],
                {
                    "category": category,
                    "filename": fn,
                    "version": version,
                    "size": int(it.get("size") or 0),
                },
            )
        return {"ok": True, "items": saved_items, "count": len(saved_items)}

    async def admin_delete_artifact(category: str, filename: str, request: Request):
        actor, err = _require_admin_write(request)
        if err:
            return err
        cat = str(category or "").strip()
        if cat not in VALID_ARTIFACT_CATEGORY_IDS:
            return _err(400, f"无效的离线工具分类: {cat!r}")
        clean_fn = str(filename or "").strip()
        if (
            not clean_fn
            or "/" in clean_fn
            or "\\" in clean_fn
            or ".." in clean_fn
            or not _ARTIFACT_SAFE_FN_RE.match(clean_fn)
        ):
            return _err(400, f"非法的离线工具文件名: {filename!r}")

        adm_url = _pypi_admin_url()
        tok = _pf_token()
        try:
            async with httpx.AsyncClient(timeout=20.0, transport=pypi_admin_transport) as cli:
                r = await cli.delete(
                    f"{adm_url}/internal/artifacts/{urllib.parse.quote(cat, safe='')}/{urllib.parse.quote(clean_fn, safe='')}",
                    headers={"Authorization": f"Bearer {tok}"},
                )
        except httpx.HTTPError as exc:
            return _err(502, f"连接内网离线工具库管理口失败: {exc}")

        resp_json = r.json() if "application/json" in (r.headers.get("content-type") or "") else {}
        if r.status_code == 404:
            return _err(404, resp_json.get("error") or f"未找到离线工具包: {cat}/{clean_fn}")
        if r.status_code != 200:
            return _err(502, resp_json.get("error") or f"删除失败（HTTP {r.status_code}）")

        target = f"{cat}/{clean_fn}"
        audit.record(
            actor,
            "artifact_delete",
            target[:120],
            {"category": cat, "filename": clean_fn},
        )
        return {"ok": True, "removed": target}

    # =========================================================================
    # 4. 管理端包分类元数据更新（PUT /api/admin/mirrors/meta）
    # =========================================================================
    async def admin_update_mirror_meta(request: Request):
        actor, err = _require_admin_write(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _err(400, "请求体必须为合法的 JSON 对象")
        if not isinstance(body, dict):
            return _err(400, "请求体必须为合法的 JSON 对象")

        eco = str(body.get("ecosystem") or "").strip().lower()
        if eco == "pip":
            eco = "pypi"
        if eco not in ("pypi", "npm"):
            return _err(400, "ecosystem 仅支持 pypi 或 npm")

        raw_key = str(body.get("pkg_key") or body.get("name") or "").strip()
        if not raw_key:
            return _err(400, "pkg_key 不能为空")
        if eco == "npm" and not _PKG_NAME_RE.match(raw_key):
            return _err(400, f"非法的 npm 包名称: {raw_key!r}")
        if eco == "pypi" and not normalize_pep503(raw_key):
            return _err(400, f"非法的 Python 包名称: {raw_key!r}")

        cat = str(body.get("category") or "").strip().lower()
        valid_cats = VALID_PYPI_CATEGORY_IDS if eco == "pypi" else VALID_NPM_CATEGORY_IDS
        if cat not in valid_cats:
            return _err(400, f"无效的分类标识: {cat!r}")

        summary_zh = str(body.get("summary_zh") or "").strip()[:300]
        feat_opt = _parse_optional_bool(body.get("featured"))
        featured = feat_opt if feat_opt is not None else (cat != "deps")

        try:
            saved = store.upsert_package_meta(
                actor,
                ecosystem=eco,
                pkg_key=raw_key,
                category=cat,
                summary_zh=summary_zh,
                featured=featured,
            )
        except ValueError as exc:
            return _err(400, str(exc))

        audit.record(
            actor,
            "mirror_meta_update",
            f"{eco}:{saved['pkg_key']}"[:120],
            {
                "ecosystem": eco,
                "pkg_key": saved["pkg_key"],
                "category": cat,
                "featured": bool(featured),
                "summary_zh": summary_zh[:160],
            },
        )
        return {"ok": True, "meta": saved}

    # =========================================================================
    # 5. 缺包需求申请闭环（GET/POST /api/mirrors/requests & PATCH /api/admin/mirrors/requests/{req_id}）
    # =========================================================================
    async def list_mirror_requests(request: Request):
        caller_name, source = identify(request)
        if not caller_name:
            return _err(401, "login required")
        if source not in ("browser", "instance"):
            return _err(403, "forbidden")

        want_all = _parse_optional_bool(request.query_params.get("all")) is True
        if want_all:
            if source != "browser" or "platform-admin" not in set(roles_of(caller_name) or ()):
                return _err(403, "forbidden")
            reqs, pending_cnt = store.list_requests(requester="")
            snap = directory_snapshot(store.engine)
            umap = {u["username"]: u for u in (snap.get("users") or []) if u.get("username")}
            for item in reqs:
                u = umap.get(item["requester"]) or {}
                if u.get("real_name"):
                    item["requester_name"] = u["real_name"]
                item["dept_path"] = u.get("dept_path") or ""
            return {"requests": reqs, "pending_count": pending_cnt}

        own_reqs, own_pending = store.list_requests(requester=caller_name)
        return {"requests": own_reqs, "pending_count": own_pending}

    async def create_mirror_request(request: Request):
        actor, err = _require_browser_user_write(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _err(400, "请求体必须为合法的 JSON 对象")
        if not isinstance(body, dict):
            return _err(400, "请求体必须为合法的 JSON 对象")

        eco = str(body.get("ecosystem") or "").strip().lower()
        if eco == "pip":
            eco = "pypi"
        if eco not in ("pypi", "npm", "artifacts"):
            return _err(400, "所属软件生态仅支持 pypi、npm 或 artifacts")

        pkg_name = str(body.get("pkg_name") or "").strip()
        if not pkg_name or len(pkg_name) > 120 or not _REQ_PKG_NAME_RE.match(pkg_name):
            return _err(400, "请填写合法的包名或工具名（1～120 个字符，不含特殊控制符）")

        version_hint = str(body.get("version_hint") or "").strip()
        if len(version_hint) > 64 or any(ord(ch) < 32 for ch in version_hint):
            return _err(400, "期望版本号不能超过 64 个字符")

        reason = str(body.get("reason") or "").strip()
        if len(reason) < 2 or len(reason) > 500:
            return _err(400, "请填写简要的业务场景与用途说明（2～500 个字符）")

        if store.has_duplicate_pending(actor, eco, pkg_name):
            return _err(409, f"您已提交过「{pkg_name}」的待处理申请，管理员审核入库后将更新状态")

        if store.count_pending_by_requester(actor) >= MAX_PENDING_REQUESTS_PER_USER:
            return _err(429, "您当前待处理的补包申请已达上限，请等待管理员处理后再提交")

        try:
            created = store.create_request(
                ecosystem=eco,
                pkg_name=pkg_name,
                version_hint=version_hint,
                reason=reason,
                requester=actor,
            )
        except ValueError as exc:
            return _err(400, str(exc))

        audit.record(
            actor,
            "mirror_request_submit",
            f"{eco}:{pkg_name}"[:120],
            {
                "request_id": created["id"],
                "ecosystem": eco,
                "pkg_name": pkg_name,
                "version_hint": version_hint,
                "reason": reason[:200],
            },
        )
        return {"ok": True, "request": created}

    async def admin_resolve_mirror_request(req_id: int, request: Request):
        actor, err = _require_admin_write(request)
        if err:
            return err
        existing = store.get_request(req_id)
        if not existing:
            return _err(404, f"未找到补包申请记录 #{req_id}")

        try:
            body = await request.json()
        except Exception:
            return _err(400, "请求体必须为合法的 JSON 对象")
        if not isinstance(body, dict):
            return _err(400, "请求体必须为合法的 JSON 对象")

        status = str(body.get("status") or "").strip().lower()
        if status not in ("fulfilled", "rejected"):
            return _err(400, "处理状态仅支持 fulfilled（标记已上线）或 rejected（驳回）")
        admin_note = str(body.get("admin_note") or "").strip()
        if len(admin_note) > 500:
            return _err(400, "管理员备注说明不能超过 500 个字符")

        updated = store.resolve_request(
            req_id,
            actor=actor,
            status=status,
            admin_note=admin_note,
        )
        if not updated:
            return _err(404, f"未找到补包申请记录 #{req_id}")

        audit.record(
            actor,
            "mirror_request_handle",
            f"{updated['ecosystem']}:{updated['pkg_name']}"[:120],
            {
                "request_id": updated["id"],
                "status": status,
                "requester": updated["requester"],
                "admin_note": admin_note[:200],
            },
        )
        return {"ok": True, "request": updated}

    # Python (pip) 路由与别名
    app.add_api_route(prefix + "/api/pypi/packages", list_pypi_packages, methods=["GET"])
    app.add_api_route(prefix + "/api/mirrors/pypi", list_pypi_packages, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/pypi/packages", admin_upload_pypi_packages, methods=["POST"])
    app.add_api_route(prefix + "/api/admin/mirrors/pypi", admin_upload_pypi_packages, methods=["POST"])
    app.add_api_route(
        prefix + "/api/admin/pypi/packages/{filename:path}",
        admin_delete_pypi_package,
        methods=["DELETE"],
    )
    app.add_api_route(
        prefix + "/api/admin/mirrors/pypi/{filename:path}",
        admin_delete_pypi_package,
        methods=["DELETE"],
    )

    # Node (npm) 路由
    app.add_api_route(prefix + "/api/mirrors/npm", list_npm_packages, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/mirrors/npm", admin_upload_npm_packages, methods=["POST"])
    app.add_api_route(prefix + "/api/admin/mirrors/npm", admin_delete_npm_query, methods=["DELETE"])
    app.add_api_route(
        prefix + "/api/admin/mirrors/npm/{pkg_spec:path}",
        admin_delete_npm_path,
        methods=["DELETE"],
    )

    # 通用驱动与离线工具库 (artifacts) 路由
    app.add_api_route(prefix + "/api/mirrors/artifacts", list_artifacts, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/mirrors/artifacts", admin_upload_artifacts, methods=["POST"])
    app.add_api_route(
        prefix + "/api/admin/mirrors/artifacts/{category}/{filename:path}",
        admin_delete_artifact,
        methods=["DELETE"],
    )

    # 分类元数据写接口与员工缺包需求申请路由
    app.add_api_route(prefix + "/api/admin/mirrors/meta", admin_update_mirror_meta, methods=["PUT"])
    app.add_api_route(prefix + "/api/mirrors/requests", list_mirror_requests, methods=["GET"])
    app.add_api_route(prefix + "/api/mirrors/requests", create_mirror_request, methods=["POST"])
    app.add_api_route(
        prefix + "/api/admin/mirrors/requests/{req_id}",
        admin_resolve_mirror_request,
        methods=["PATCH"],
    )
