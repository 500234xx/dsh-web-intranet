"""三合一「内网软件与依赖源中心」平台治理与只读目录聚合模块（deploy/platform/app/mirrors.py）。

收口三大离线依赖与工具源的统一查询（全员/实例只读）与安全写入（仅 platform-admin + 同源校验 + 审计）：
1. Python (pip)：对接 pypi:8081 受控管理口，暴露 /api/pypi/packages（及 /api/mirrors/pypi）与 /api/admin/pypi/packages；
2. Node (npm)：对接 verdaccio:4873（自动使用受控账号 market-bot 鉴权），暴露 /api/mirrors/npm 与 /api/admin/mirrors/npm；
3. 通用驱动与离线工具库 (artifacts)：对接 pypi:8081，暴露 /api/mirrors/artifacts 与 /api/admin/mirrors/artifacts。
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
    _PKG_NAME_RE,
    _TGZ_MAX,
    extract_tgz_manifest,
    publish_tgz_to_registry,
    unpublish_from_registry,
)

DEFAULT_ARTIFACT_CATEGORIES = [
    {"id": "db-drivers", "label": "数据库客户端与驱动"},
    {"id": "runtimes", "label": "开发运行时与安装包"},
    {"id": "cli-tools", "label": "命令行与编辑器插件"},
    {"id": "fonts-docs", "label": "字体与办公组件"},
]
VALID_ARTIFACT_CATEGORY_IDS = {c["id"] for c in DEFAULT_ARTIFACT_CATEGORIES}

_NPM_VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9._-]+)?$")
_PYPI_SAFE_FN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,180}\.(whl|tar\.gz)$")
_ARTIFACT_SAFE_FN_RE = re.compile(r"^[A-Za-z0-9\u4e00-\u9fa5][A-Za-z0-9._+\u4e00-\u9fa5-]{0,119}$")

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


def is_system_npm_package(pkg_name: str) -> bool:
    """判定是否为平台底座内置/系统级 npm 包（禁止误删）。"""
    clean = str(pkg_name or "").strip().lower()
    if not clean:
        return False
    return clean.startswith("@deepseek-ai/") or clean in _SYSTEM_NPM_EXACT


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
):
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
            detail = r.json().get("error") if "application/json" in (r.headers.get("content-type") or "") else r.text[:160]
            return _err(502, f"读取内网 Python 软件源列表失败: {detail}")

        payload = r.json() if isinstance(r.json(), dict) else {}
        projects = []
        for proj in payload.get("projects") or []:
            files_out = []
            for f in proj.get("files") or []:
                fn = str(f.get("filename") or "")
                files_out.append(
                    {
                        **f,
                        "download_url": f"{pub_orig}/pypi/packages/{urllib.parse.quote(fn, safe='._+-')}",
                    }
                )
            projects.append({**proj, "files": files_out})

        return {
            "public_index_url": f"{pub_orig}/pypi/simple/",
            "internal_index_url": f"{_pypi_public_url()}/simple/",
            "trusted_host": trusted_host,
            "stats": payload.get("stats") or {"project_count": 0, "file_count": 0, "total_bytes": 0},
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

        if "multipart/form-data" in ctype:
            form = await request.form()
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
            return _err(r.status_code if r.status_code in (400, 409, 413) else 502, resp_json.get("error") or r.text[:200])

        saved = resp_json.get("files") or []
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
        if not clean_fn or "/" in clean_fn or "\\" in clean_fn or ".." in clean_fn or not _PYPI_SAFE_FN_RE.match(clean_fn):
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
    # 2. Node (npm) 离线源查询与管理（对接 Verdaccio 6）
    # =========================================================================
    async def list_npm_packages(request: Request):
        _, err = _require_reader(request)
        if err:
            return err
        pub_orig = _pub_origin(request)
        reg = _npm_registry()
        try:
            r = await asyncio.to_thread(httpx.get, f"{reg}/-/verdaccio/data/packages", timeout=10.0)
        except httpx.HTTPError as exc:
            return _err(502, f"内网 npm 制品源暂不可达: {exc}")

        if r.status_code != 200:
            return _err(502, f"读取内网 npm 源列表失败（HTTP {r.status_code}）")

        raw_list = r.json() if isinstance(r.json(), list) else []
        builtin_cat_names = {
            row["item"].lower()
            for row in catalog.list_all()
            if row.get("source") == "builtin"
        }

        def _enrich_one(entry: dict) -> dict | None:
            if not isinstance(entry, dict):
                return None
            pkg_name = str(entry.get("name") or "").strip()
            if not pkg_name:
                return None
            latest_ver = str(
                entry.get("version")
                or ((entry.get("dist-tags") or {}).get("latest") if isinstance(entry.get("dist-tags"), dict) else "")
                or ""
            ).strip()
            desc = str(entry.get("description") or "").strip()
            updated_at = str(entry.get("time") or entry.get("date") or "").strip()
            versions_raw = entry.get("versions")
            if isinstance(versions_raw, list) and versions_raw:
                versions_list = [str(v) for v in versions_raw if v]
            elif isinstance(versions_raw, dict) and versions_raw:
                versions_list = list(versions_raw.keys())
            else:
                versions_list = [latest_ver] if latest_ver else []
                # 向 Verdaccio 单包文档补齐完整历史版本清单（轻量内网调用）
                if not pkg_name.startswith("@deepseek-ai/"):
                    try:
                        quoted = urllib.parse.quote(pkg_name, safe="@")
                        dr = httpx.get(f"{reg}/{quoted}", timeout=4.0)
                        if dr.status_code == 200 and isinstance(dr.json(), dict):
                            djson = dr.json()
                            vdict = djson.get("versions") or {}
                            if isinstance(vdict, dict) and vdict:
                                versions_list = list(vdict.keys())
                            if not latest_ver:
                                latest_ver = str((djson.get("dist-tags") or {}).get("latest") or (versions_list[-1] if versions_list else ""))
                            if not updated_at and isinstance(djson.get("time"), dict):
                                updated_at = str(djson["time"].get("modified") or djson["time"].get(latest_ver) or "")
                            if not desc:
                                desc = str(djson.get("description") or "")
                    except Exception:
                        pass

            is_sys = is_system_npm_package(pkg_name) or (pkg_name.lower() in builtin_cat_names)
            return {
                "name": pkg_name,
                "latest_version": latest_ver,
                "versions": versions_list,
                "description": desc,
                "is_system": is_sys,
                "updated_at": updated_at,
            }

        packages = []
        for ent in raw_list:
            item = await asyncio.to_thread(_enrich_one, ent)
            if item is not None:
                packages.append(item)

        # 排序：@dsh-web/ui 与管理员自传前端包优先置顶展示，@deepseek-ai/* 底层框架包排后，方便研发一眼检索
        packages.sort(
            key=lambda p: (
                0 if p["name"] == "@dsh-web/ui" else (2 if p["name"].startswith("@deepseek-ai/") else 1),
                p["name"].lower(),
            )
        )
        return {
            "public_registry_url": f"{pub_orig}/npm/",
            "internal_registry_url": reg,
            "stats": {"package_count": len(packages)},
            "packages": packages,
        }

    async def admin_upload_npm_packages(request: Request):
        actor, err = _require_admin_write(request)
        if err:
            return err

        ctype = (request.headers.get("content-type") or "").lower()
        tgz_blobs: list[tuple[str, bytes]] = []
        if "multipart/form-data" in ctype:
            form = await request.form()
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
            detail = r.json().get("error") if "application/json" in (r.headers.get("content-type") or "") else r.text[:160]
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
            fn = explicit_fn if (explicit_fn and len(file_objs) == 1 and idx == 0) else str(uf.filename or "").strip()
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
        if not clean_fn or "/" in clean_fn or "\\" in clean_fn or ".." in clean_fn or not _ARTIFACT_SAFE_FN_RE.match(clean_fn):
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
