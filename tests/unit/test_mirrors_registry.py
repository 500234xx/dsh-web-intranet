"""三合一「内网软件与依赖源中心」（Python pip + Node npm + 通用驱动与离线工具库）真服务级全闭环单测。"""

from __future__ import annotations

import base64
import hashlib
import importlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tarfile
import types
import urllib.parse
import zipfile

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from app.catalog import (
    _VERDACCIO_TOKEN_CACHE,
    CatalogStore,
    publish_tgz_to_registry,
    register_catalog_routes,
    verdaccio_auth_headers,
)
from app.foundation import AuditLog, RoleStore, ServiceStore
from app.foundation_http import register_foundation
from app.mirrors import register_mirrors_routes
from app.security import BrowserFrameStore, EgressWhitelistStore, VaultStore

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_module_from_path(mod_name: str, file_path: Path):
    spec = importlib.util.spec_from_file_location(mod_name, str(file_path))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_wheel(
    dist_name: str = "PyMySQL",
    version: str = "1.1.1",
    *,
    summary: str = "Pure Python MySQL Driver",
    requires_python: str = ">=3.8",
    filename: str | None = None,
    include_metadata: bool = True,
    extra_entries: list[tuple[str, bytes]] | None = None,
) -> tuple[str, bytes]:
    wheel_fn = filename or f"{dist_name}-{version}-py3-none-any.whl"
    dist_info = f"{dist_name}-{version}.dist-info"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{dist_name.lower()}/__init__.py", f'__version__ = "{version}"\n')
        if include_metadata:
            meta_lines = [
                "Metadata-Version: 2.1",
                f"Name: {dist_name}",
                f"Version: {version}",
                f"Summary: {summary}",
            ]
            if requires_python:
                meta_lines.append(f"Requires-Python: {requires_python}")
            meta_lines.append("")
            zf.writestr(f"{dist_info}/METADATA", "\n".join(meta_lines))
        zf.writestr(f"{dist_info}/WHEEL", "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        for arc, content in extra_entries or []:
            zf.writestr(arc, content)
    return wheel_fn, buf.getvalue()


def _make_sdist(
    name: str = "demo_helper",
    version: str = "0.4.2",
    *,
    summary: str = "Internal helper sdist",
    requires_python: str = ">=3.10",
    add_symlink: bool = False,
) -> tuple[str, bytes]:
    sdist_fn = f"{name}-{version}.tar.gz"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        pkg_info = (
            "Metadata-Version: 2.1\n"
            f"Name: {name}\n"
            f"Version: {version}\n"
            f"Summary: {summary}\n"
            f"Requires-Python: {requires_python}\n"
        ).encode("utf-8")
        ti = tarfile.TarInfo(f"{name}-{version}/PKG-INFO")
        ti.size = len(pkg_info)
        tf.addfile(ti, io.BytesIO(pkg_info))
        if add_symlink:
            si = tarfile.TarInfo(f"{name}-{version}/evil_link")
            si.type = tarfile.SYMTYPE
            si.linkname = "/etc/passwd"
            tf.addfile(si)
    return sdist_fn, buf.getvalue()


def _make_npm_tgz(name: str, version: str, *, description: str = "", dsh: dict | None = None) -> bytes:
    manifest = {
        "name": name,
        "version": version,
        "description": description,
        **({"dsh": dsh} if dsh is not None else {}),
    }
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        raw_pkg = json.dumps(manifest, ensure_ascii=False).encode("utf-8")
        ti = tarfile.TarInfo("package/package.json")
        ti.size = len(raw_pkg)
        tf.addfile(ti, io.BytesIO(raw_pkg))
        raw_js = b"export const ok = true;\n"
        ji = tarfile.TarInfo("package/index.js")
        ji.size = len(raw_js)
        tf.addfile(ji, io.BytesIO(raw_js))
    return buf.getvalue()


def test_pypi_dual_port_pep503_readonly_auth_and_npm_proxy(tmp_path):
    """验证 deploy/pypi/app.py：
    1) 启动自动播种 .seeded_v1（Python 轮子 + 离线工具包）与 /healthz；
    2) PEP 503 HTML 归一化名称、相对链接（含无前缀 /simple、CHP /pypi/simple、/services/pypi/simple）与 #sha256 精确一致；
    3) :8080 物理只读（POST/PUT/DELETE/PATCH 全路径返回 403）；
    4) :8081 Bearer 常量时间鉴权、非法 wheel / 非法版本 / 越界路径 / 符号链接源码包拦截；
    5) /npm/* 只读反向代理（保留 @scope%2fname 编码、JSON 重写 tarball 地址与 Content-Length、二进制 .tgz 流式透传、写方法 403 拦截）。
    """
    pypi_mod = _load_module_from_path("dsh_pypi_service", REPO_ROOT / "deploy/pypi/app.py")

    seed_pypi = tmp_path / "seed-pypi"
    seed_art = tmp_path / "seed-artifacts"
    (seed_art / "cli-tools").mkdir(parents=True)
    seed_pypi.mkdir(parents=True)

    whl_fn, whl_bytes = _make_wheel("et_xmlfile", "2.0.0", summary="XML writer", requires_python=">=3.8")
    (seed_pypi / whl_fn).write_bytes(whl_bytes)
    helper_bytes = b"offline-helper-tarball-binary-payload"
    (seed_art / "cli-tools" / "dsh-offline-helper-1.0.0.tar.gz").write_bytes(helper_bytes)

    seen_upstream_requests: list[tuple[str, bytes]] = []
    fake_tgz_bytes = b"\x1f\x8b\x08\x00fake-ui-kit-tarball-stream-bytes" * 40

    async def fake_verdaccio_handler(request: httpx.Request) -> httpx.Response:
        seen_upstream_requests.append((request.method, request.url.raw_path))
        raw_p = request.url.raw_path.decode("latin-1")
        if raw_p.startswith("/@dsh-web%2fui"):
            doc = {
                "name": "@dsh-web/ui",
                "dist-tags": {"latest": "1.0.0"},
                "versions": {
                    "1.0.0": {
                        "name": "@dsh-web/ui",
                        "version": "1.0.0",
                        "dist": {
                            "tarball": "http://verdaccio:4873/@dsh-web/ui/-/ui-1.0.0.tgz",
                        },
                    }
                },
            }
            return httpx.Response(
                200,
                headers={"Content-Type": "application/vnd.npm.install-v1+json; charset=utf-8"},
                content=json.dumps(doc).encode("utf-8"),
            )
        if raw_p == "/@dsh-web/ui/-/ui-1.0.0.tgz":
            return httpx.Response(
                200,
                headers={
                    "Content-Type": "application/octet-stream",
                    "Content-Length": str(len(fake_tgz_bytes)),
                },
                content=fake_tgz_bytes,
            )
        return httpx.Response(404, json={"error": "not_found"})

    data_dir = tmp_path / "data"
    pub_app, adm_app, _storage = pypi_mod.create_apps(
        data_dir=data_dir,
        seed_pypi_dir=seed_pypi,
        seed_artifacts_dir=seed_art,
        npm_registry="http://verdaccio:4873",
        admin_token="super-secret-platform-token-2026",
        public_origin="https://dsh.intranet.local",
        npm_transport=httpx.MockTransport(fake_verdaccio_handler),
    )

    pub_client = TestClient(pub_app)
    adm_client = TestClient(adm_app)
    adm_hdr = {"Authorization": "Bearer super-secret-platform-token-2026"}

    # 1. 启动播种标记与健康探针
    assert (data_dir / "packages" / ".seeded_v1").is_file()
    assert (data_dir / "artifacts" / ".seeded_v1").is_file()
    for hp in ("/healthz", "/pypi/healthz", "/services/pypi/healthz"):
        hr = pub_client.get(hp)
        assert hr.status_code == 200
        assert hr.json() == {"ok": True, "packages": 1, "artifacts": 1}

    # 2. PEP 503 根索引与项目页相对路径解析（覆盖无尾斜杠、带尾斜杠及三类前缀）
    expected_sha = hashlib.sha256(whl_bytes).hexdigest()
    for root_path in ("/simple/", "/simple", "/pypi/simple/", "/pypi/simple", "/services/pypi/simple/"):
        r_idx = pub_client.get(root_path)
        assert r_idx.status_code == 200
        assert 'href="' in r_idx.text and ">et-xmlfile<" in r_idx.text
        href = r_idx.text.split('href="', 1)[1].split('"', 1)[0]
        proj_url = urllib.parse.urljoin("https://dsh.intranet.local" + root_path, href)
        proj_path = urllib.parse.urlparse(proj_url).path
        assert proj_path.endswith("/simple/et-xmlfile/")

        r_proj = pub_client.get(proj_path)
        assert r_proj.status_code == 200
        assert f"#sha256={expected_sha}" in r_proj.text
        assert 'data-requires-python="&gt;=3.8"' in r_proj.text
        pkg_href = r_proj.text.split('href="', 1)[1].split('"', 1)[0]
        dl_url = urllib.parse.urljoin("https://dsh.intranet.local" + proj_path, pkg_href)
        dl_parsed = urllib.parse.urlparse(dl_url)
        assert dl_parsed.fragment == f"sha256={expected_sha}"

        r_dl = pub_client.get(dl_parsed.path)
        assert r_dl.status_code == 200
        assert hashlib.sha256(r_dl.content).hexdigest() == expected_sha

    # 非归一化请求 /pypi/simple/ET_XmlFile/ 同样命中
    assert pub_client.get("/pypi/simple/ET_XmlFile/").status_code == 200
    assert pub_client.get("/pypi/simple/nonexistent-pkg/").status_code == 404

    # 3. :8080 物理只读：一切非 GET/HEAD 请求均返回 403
    for method in ("POST", "PUT", "DELETE", "PATCH"):
        for path in (
            "/simple/",
            f"/packages/{whl_fn}",
            "/npm/-/user/org.couchdb.user:attacker",
            "/npm/@dsh-web%2fui",
            "/artifacts/cli-tools/evil.sh",
        ):
            r_wr = pub_client.request(method, path, content=b"payload")
            assert r_wr.status_code == 403, f"{method} {path} expected 403, got {r_wr.status_code}"
            assert "只读制品源端口禁止写入" in r_wr.json()["error"]
    # 确保写操作在 :8080 层即被拦截，从未穿透到 verdaccio
    assert all(m in ("GET", "HEAD") for m, _ in seen_upstream_requests)

    # 4. /npm/* 只读反代：保留 @dsh-web%2fui 编码、重写 tarball 地址为同源 /npm/...、二进制 .tgz 原样流式返回
    r_npm_meta = pub_client.get("/npm/@dsh-web%2fui?write=false")
    assert r_npm_meta.status_code == 200
    assert ("GET", b"/@dsh-web%2fui?write=false") in seen_upstream_requests
    rewritten_doc = r_npm_meta.json()
    tar_url = rewritten_doc["versions"]["1.0.0"]["dist"]["tarball"]
    assert tar_url == "https://dsh.intranet.local/npm/@dsh-web/ui/-/ui-1.0.0.tgz"
    assert int(r_npm_meta.headers["content-length"]) == len(r_npm_meta.content)

    r_npm_tgz = pub_client.get("/npm/@dsh-web/ui/-/ui-1.0.0.tgz")
    assert r_npm_tgz.status_code == 200
    assert r_npm_tgz.content == fake_tgz_bytes

    # 验证未配 DSH_PUBLIC_ORIGIN 时自动按 X-Forwarded-Proto + Host 推导同源地址
    pub_app_dyn, _, _ = pypi_mod.create_apps(
        data_dir=data_dir,
        npm_registry="http://verdaccio:4873",
        admin_token="super-secret-platform-token-2026",
        public_origin="",
        npm_transport=httpx.MockTransport(fake_verdaccio_handler),
    )
    r_dyn = TestClient(pub_app_dyn).get(
        "/npm/@dsh-web%2fui",
        headers={"X-Forwarded-Proto": "https", "Host": "mirror.corp.cn:8443"},
    )
    assert r_dyn.status_code == 200
    assert (
        r_dyn.json()["versions"]["1.0.0"]["dist"]["tarball"]
        == "https://mirror.corp.cn:8443/npm/@dsh-web/ui/-/ui-1.0.0.tgz"
    )

    # 5. :8080 路径穿越拦截与 /artifacts 直链下载
    assert pub_client.get("/packages/..%2fmetadata.json").status_code == 400
    assert pub_client.get("/artifacts/cli-tools/..%2f..%2fetc%2fpasswd").status_code == 400
    assert pub_client.get("/artifacts/invalid-cat/file.zip").status_code == 400
    r_seed_art = pub_client.get("/artifacts/cli-tools/dsh-offline-helper-1.0.0.tar.gz")
    assert r_seed_art.status_code == 200
    assert r_seed_art.content == helper_bytes
    assert "attachment;" in r_seed_art.headers.get("content-disposition", "")

    # 6. :8081 管理口强制 Bearer 鉴权与包合法性校验
    assert adm_client.get("/internal/pypi/packages").status_code == 403
    assert adm_client.get("/internal/pypi/packages", headers={"Authorization": "Bearer wrong-token"}).status_code == 403
    assert adm_client.get("/internal/pypi/packages", headers={"Authorization": "token super-secret-platform-token-2026"}).status_code == 403
    assert adm_client.get("/internal/pypi/packages", headers=adm_hdr).status_code == 200

    # 损坏的 wheel、缺失 METADATA、非法 PEP 440 版本、文件名前缀伪造、含符号链接的 tar.gz 均返回 400
    assert (
        adm_client.post(
            "/internal/pypi/packages",
            headers=adm_hdr,
            files=[("files", ("broken-1.0.0-py3-none-any.whl", b"not-a-zip", "application/octet-stream"))],
        ).status_code
        == 400
    )
    no_meta_fn, no_meta_bytes = _make_wheel("badpkg", "1.0.0", include_metadata=False)
    assert (
        adm_client.post(
            "/internal/pypi/packages",
            headers=adm_hdr,
            files=[("files", (no_meta_fn, no_meta_bytes, "application/octet-stream"))],
        ).status_code
        == 400
    )
    bad_ver_fn, bad_ver_bytes = _make_wheel("badver", "not_a_pep440_ver", filename="badver-1.0.0-py3-none-any.whl")
    assert (
        adm_client.post(
            "/internal/pypi/packages",
            headers=adm_hdr,
            files=[("files", (bad_ver_fn, bad_ver_bytes, "application/octet-stream"))],
        ).status_code
        == 400
    )
    mismatch_fn, mismatch_bytes = _make_wheel("real_pkg", "1.0.0", filename="spoofed_pkg-1.0.0-py3-none-any.whl")
    assert (
        adm_client.post(
            "/internal/pypi/packages",
            headers=adm_hdr,
            files=[("files", (mismatch_fn, mismatch_bytes, "application/octet-stream"))],
        ).status_code
        == 400
    )
    sym_fn, sym_bytes = _make_sdist("evil_sdist", "0.1.0", add_symlink=True)
    assert (
        adm_client.post(
            "/internal/pypi/packages",
            headers=adm_hdr,
            files=[("files", (sym_fn, sym_bytes, "application/octet-stream"))],
        ).status_code
        == 400
    )

    # 同名 wheel 内容完全一致幂等 200，内容篡改返回 409 拒绝覆盖
    assert (
        adm_client.post(
            "/internal/pypi/packages",
            headers=adm_hdr,
            files=[("files", (whl_fn, whl_bytes, "application/octet-stream"))],
        ).status_code
        == 200
    )
    _, tampered_whl = _make_wheel("et_xmlfile", "2.0.0", summary="Tampered content")
    assert (
        adm_client.post(
            "/internal/pypi/packages",
            headers=adm_hdr,
            files=[("files", (whl_fn, tampered_whl, "application/octet-stream"))],
        ).status_code
        == 409
    )


def test_verdaccio_authenticated_config_and_existing_market_bot_relogin(monkeypatch):
    """验证 verdaccio/config.yaml 收紧写权限及老账号 market-bot 二次取 token 与令牌轮换重试逻辑。"""
    cfg_text = (REPO_ROOT / "deploy/verdaccio/config.yaml").read_text(encoding="utf-8")
    assert "uplinks: {}" in cfg_text
    assert "access: $all" in cfg_text
    assert "publish: $authenticated" in cfg_text
    assert "unpublish: $authenticated" in cfg_text
    assert "publish: $all" not in cfg_text

    _VERDACCIO_TOKEN_CACHE.clear()
    monkeypatch.setenv("MARKET_BOT_PASSWORD", "bot-pass-secure")

    state = {
        "existing_users": {"market-bot": "bot-pass-secure"},  # 模拟 market-sync 已提前创建过老账号
        "active_token": "verdaccio-jwt-gen-1",
        "login_calls": 0,
        "docs": {},
    }

    class FakeResp:
        def __init__(self, status_code: int, body: dict | None = None):
            self.status_code = status_code
            self._body = body or {}
            self.text = json.dumps(self._body)
            self.headers = {"content-type": "application/json"}

        def json(self):
            return self._body

    def fake_put(url, json=None, headers=None, timeout=30):
        if "/-/user/org.couchdb.user:" in url:
            state["login_calls"] += 1
            uname = (json or {}).get("name")
            pw = (json or {}).get("password")
            if state["existing_users"].get(uname) == pw:
                # Verdaccio 6 对已存在账号带正确密码 PUT 返回 201 {"token": "..."}
                return FakeResp(201, {"ok": f"you are authenticated as '{uname}'", "token": state["active_token"]})
            return FakeResp(401, {"error": "unauthorized"})

        auth = (headers or {}).get("Authorization", "")
        if auth != f"Bearer {state['active_token']}":
            return FakeResp(401, {"error": "authentication required"})

        pkg = (json or {})["name"]
        state["docs"][pkg] = {**(json or {}), "_rev": "1-ok"}
        return FakeResp(201, {"ok": True})

    monkeypatch.setattr(httpx, "put", fake_put)
    monkeypatch.setattr(
        httpx,
        "get",
        lambda url, **kw: next(
            (FakeResp(200, d) for k, d in state["docs"].items() if url.endswith("/" + urllib.parse.quote(k, safe="@/"))),
            FakeResp(404),
        ),
    )

    tgz1 = _make_npm_tgz("@corp/grid-table", "1.0.0", description="内网表格组件")
    ok1, msg1 = publish_tgz_to_registry(
        tgz1,
        {"name": "@corp/grid-table", "version": "1.0.0", "description": "内网表格组件"},
        "http://verdaccio:4873",
    )
    assert ok1 is True and msg1 == "published"
    assert state["login_calls"] == 1

    # 第二次发包命中内存缓存，不重复登录
    tgz2 = _make_npm_tgz("@corp/date-kit", "1.0.0", description="日期工具")
    ok2, _ = publish_tgz_to_registry(
        tgz2,
        {"name": "@corp/date-kit", "version": "1.0.0", "description": "日期工具"},
        "http://verdaccio:4873",
    )
    assert ok2 is True
    assert state["login_calls"] == 1

    # 模拟 Verdaccio 重启导致旧 JWT 失效返回 401 -> 自动强制重新登录换取新 token 并重试成功
    state["active_token"] = "verdaccio-jwt-gen-2"
    tgz3 = _make_npm_tgz("@corp/chart-theme", "1.0.0", description="青衡图表主题")
    ok3, _ = publish_tgz_to_registry(
        tgz3,
        {"name": "@corp/chart-theme", "version": "1.0.0", "description": "青衡图表主题"},
        "http://verdaccio:4873",
    )
    assert ok3 is True
    assert state["login_calls"] == 2
    assert "@corp/chart-theme" in state["docs"]

    # 额外验证真实 Verdaccio 6 老用户 409 -> PUT /-rev/undefined 携带 Basic 换取 Bearer token
    _VERDACCIO_TOKEN_CACHE.clear()
    relogin_seen = []

    def fake_put_v6_409(url, json=None, headers=None, timeout=30):
        relogin_seen.append((url, dict(headers or {})))
        if url.endswith("/-rev/undefined"):
            assert (headers or {}).get("Authorization", "").startswith("Basic ")
            return FakeResp(201, {"ok": "authenticated", "token": "v6-relogin-bearer-tok"})
        return FakeResp(409, {"error": "username is already registered"})

    monkeypatch.setattr(httpx, "put", fake_put_v6_409)
    hdrs_v6 = verdaccio_auth_headers("http://verdaccio:4873")
    assert hdrs_v6 == {"Authorization": "Bearer v6-relogin-bearer-tok"}
    assert any(u.endswith("/-rev/undefined") for u, _ in relogin_seen)

    # 额外验证严格 CouchDB 返回 409 时自动走 POST /_session 取 token
    _VERDACCIO_TOKEN_CACHE.clear()
    monkeypatch.setattr(httpx, "put", lambda url, **kw: FakeResp(409, {"error": "conflict"}))
    monkeypatch.setattr(httpx, "post", lambda url, **kw: FakeResp(200, {"token": "couch-sess-tok"}))
    hdrs = verdaccio_auth_headers("http://verdaccio:4873")
    assert hdrs == {"Authorization": "Bearer couch-sess-tok"}
    _VERDACCIO_TOKEN_CACHE.clear()


def test_platform_mirrors_api_permissions_csrf_and_audit_loop(tmp_path, monkeypatch):
    """验证 platform 统一软件源 API（/api/pypi/packages、/api/mirrors/*、/api/admin/mirrors/*）：
    - 未登录 401、普通员工与实例通道只读可读但禁写 403、跨源 Origin/null 403 拦截；
    - Python 多文件上传/下载链接/删除与 pypi_upload/pypi_delete 审计；
    - Node npm 通用 .tgz 入库不污染能力广场、保护系统预置包（@deepseek-ai/* 与 @dsh-web/ui）、普通包可删与 npm_upload/npm_delete 审计；
    - 通用驱动与工具包（含中文文件名）上传/直链下载/删除与 artifact_upload/artifact_delete 审计。
    """
    pypi_mod = _load_module_from_path("dsh_pypi_svc_e2e", REPO_ROOT / "deploy/pypi/app.py")
    pf_token = "pf-internal-token-xyz"
    pub_origin = "https://dsh.intranet.local"

    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", pub_origin)
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", pf_token)
    monkeypatch.setenv("DSH_PYPI_ADMIN_URL", "http://pypi:8081")
    monkeypatch.setenv("DSH_PYPI_PUBLIC_URL", "http://pypi:8080")
    monkeypatch.setenv("DSH_NPM_REGISTRY", "http://verdaccio:4873")
    monkeypatch.setenv("MARKET_BOT_PASSWORD", "bot-pw-test")
    _VERDACCIO_TOKEN_CACHE.clear()

    pypi_pub_app, pypi_adm_app, _ = pypi_mod.create_apps(
        data_dir=tmp_path / "pypi-vol",
        seed_pypi_dir=tmp_path / "empty-seed-p",
        seed_artifacts_dir=tmp_path / "empty-seed-a",
        admin_token=pf_token,
        public_origin=pub_origin,
    )
    pypi_pub_client = TestClient(pypi_pub_app)

    # 构建内存态受控 Verdaccio 6 模拟源（验证认证写、包列表查询、单包详情与删除）
    npm_docs: dict[str, dict] = {
        "@deepseek-ai/dsh-tool-bash": {
            "_id": "@deepseek-ai/dsh-tool-bash",
            "_rev": "1-sys",
            "name": "@deepseek-ai/dsh-tool-bash",
            "description": "DSH built-in bash bundle",
            "dist-tags": {"latest": "0.2.2"},
            "versions": {"0.2.2": {"name": "@deepseek-ai/dsh-tool-bash", "version": "0.2.2"}},
        },
        "@dsh-web/ui": {
            "_id": "@dsh-web/ui",
            "_rev": "1-ui",
            "name": "@dsh-web/ui",
            "description": "青衡共享设计系统组件库",
            "dist-tags": {"latest": "2.0.0"},
            "versions": {"2.0.0": {"name": "@dsh-web/ui", "version": "2.0.0"}},
        },
    }

    class FakeNpmResp:
        def __init__(self, status_code: int, payload=None):
            self.status_code = status_code
            self._payload = payload if payload is not None else {}
            self.text = json.dumps(self._payload, ensure_ascii=False)
            self.headers = {"content-type": "application/json"}

        def json(self):
            return self._payload

    def fake_npm_get(url: str, timeout: float = 10.0, **kw):
        if url.endswith("/-/verdaccio/data/packages"):
            summary = [
                {
                    "name": doc["name"],
                    "version": (doc.get("dist-tags") or {}).get("latest", "1.0.0"),
                    "description": doc.get("description", ""),
                    "time": "2026-11-29T10:00:00Z",
                }
                for doc in npm_docs.values()
            ]
            return FakeNpmResp(200, summary)
        tail = urllib.parse.unquote(url.removeprefix("http://verdaccio:4873/"))
        if tail in npm_docs:
            return FakeNpmResp(200, npm_docs[tail])
        return FakeNpmResp(404, {"error": "not_found"})

    def fake_npm_put(url: str, json=None, headers=None, timeout: float = 30.0):
        if "/-/user/org.couchdb.user:" in url:
            return FakeNpmResp(201, {"ok": True, "token": "valid-bot-jwt"})
        if (headers or {}).get("Authorization") != "Bearer valid-bot-jwt":
            return FakeNpmResp(401, {"error": "unauthorized"})
        if "/-rev/" in url:
            pkg_key = urllib.parse.unquote(url.removeprefix("http://verdaccio:4873/").split("/-rev/", 1)[0])
            npm_docs[pkg_key] = {**(json or {}), "_rev": "2-upd"}
            return FakeNpmResp(201, {"ok": True})
        pkg_name = (json or {})["name"]
        if pkg_name in npm_docs and "_rev" not in (json or {}):
            return FakeNpmResp(409, {"error": "conflict"})
        npm_docs[pkg_name] = {**(json or {}), "_rev": "2-pub"}
        return FakeNpmResp(201, {"ok": True})

    def fake_npm_req(method: str, url: str, headers=None, **kw):
        if (headers or {}).get("Authorization") != "Bearer valid-bot-jwt":
            return FakeNpmResp(401, {"error": "unauthorized"})
        if method.upper() == "DELETE":
            raw_rel = url.removeprefix("http://verdaccio:4873/")
            if "/-/" in raw_rel:
                return FakeNpmResp(200, {"ok": True})
            pkg_key = urllib.parse.unquote(raw_rel.split("/-rev/", 1)[0])
            if pkg_key in npm_docs:
                npm_docs.pop(pkg_key, None)
                return FakeNpmResp(200, {"ok": True})
            return FakeNpmResp(404, {"error": "not_found"})
        return FakeNpmResp(405)

    monkeypatch.setattr(httpx, "get", fake_npm_get)
    monkeypatch.setattr(httpx, "put", fake_npm_put)
    monkeypatch.setattr(httpx, "request", fake_npm_req)

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    audit = AuditLog(engine)
    audit.ensure()
    RoleStore(engine).ensure()
    services = ServiceStore(engine)
    services.ensure()
    egress = EgressWhitelistStore(engine)
    egress.ensure()
    vault = VaultStore(engine, "test-secret-32-bytes-long-enough!!")
    vault.ensure()
    frames = BrowserFrameStore(engine)
    frames.ensure()
    catalog = CatalogStore(engine)
    catalog.ensure()
    catalog.seed_builtins()

    def identify(request: Request):
        u = request.headers.get("x-test-user", "")
        src = request.headers.get("x-test-source", "browser")
        return (u, src) if u else (None, None)

    def roles_of(username: str):
        return {"platform-admin"} if username == "admin" else set()

    pf_app = FastAPI()
    register_foundation(pf_app, "", engine, identify, roles_of, pf_token)
    register_catalog_routes(
        pf_app,
        "",
        catalog=catalog,
        egress=egress,
        services=services,
        audit=audit,
        identify=identify,
        roles_of=roles_of,
        service_token=pf_token,
    )
    register_mirrors_routes(
        pf_app,
        "",
        catalog=catalog,
        services=services,
        audit=audit,
        identify=identify,
        roles_of=roles_of,
        service_token=pf_token,
        public_origin=pub_origin,
        pypi_admin_transport=httpx.ASGITransport(app=pypi_adm_app),
    )
    client = TestClient(pf_app)

    alice_brw = {"x-test-user": "alice", "x-test-source": "browser"}
    alice_inst = {"x-test-user": "alice", "x-test-source": "instance"}
    adm_inst = {"x-test-user": "admin", "x-test-source": "instance"}
    adm_brw = {"x-test-user": "admin", "x-test-source": "browser", "Origin": pub_origin}

    # 1. 权限与同源 CSRF 门禁校验
    for ep in ("/api/pypi/packages", "/api/mirrors/pypi", "/api/mirrors/npm", "/api/mirrors/artifacts"):
        assert client.get(ep).status_code == 401
        assert client.get(ep, headers=alice_brw).status_code == 200
        assert client.get(ep, headers=alice_inst).status_code == 200
        assert client.get(ep, headers={"Authorization": f"token {pf_token}"}).status_code == 200

    whl1_fn, whl1_bytes = _make_wheel("PyMySQL", "1.1.1", summary="Pure Python MySQL Client", requires_python=">=3.8")
    whl2_fn, whl2_bytes = _make_sdist("dm_helper", "1.0.2", summary="Dameng DB helper", requires_python=">=3.10")

    # 普通员工、管理员实例令牌、跨源 Origin 或 Origin: null 一律 403 拒绝写入
    assert (
        client.post(
            "/api/admin/pypi/packages",
            headers=alice_brw,
            files=[("files", (whl1_fn, whl1_bytes, "application/octet-stream"))],
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/admin/pypi/packages",
            headers=adm_inst,
            files=[("files", (whl1_fn, whl1_bytes, "application/octet-stream"))],
        ).status_code
        == 403
    )
    for bad_origin in ("https://evil.attacker.example", "null"):
        r_csrf = client.post(
            "/api/admin/pypi/packages",
            headers={"x-test-user": "admin", "x-test-source": "browser", "Origin": bad_origin},
            files=[("files", (whl1_fn, whl1_bytes, "application/octet-stream"))],
        )
        assert r_csrf.status_code == 403

    # 2. Python 批量多文件上传、列表契约字段与删除闭环
    r_up_py = client.post(
        "/api/admin/pypi/packages",
        headers=adm_brw,
        files=[
            ("files", (whl1_fn, whl1_bytes, "application/octet-stream")),
            ("files", (whl2_fn, whl2_bytes, "application/octet-stream")),
        ],
    )
    assert r_up_py.status_code == 200, r_up_py.text
    assert r_up_py.json()["count"] == 2

    py_list = client.get("/api/pypi/packages", headers=alice_brw).json()
    assert py_list["public_index_url"] == f"{pub_origin}/pypi/simple/"
    assert py_list["internal_index_url"] == "http://pypi:8080/simple/"
    assert py_list["trusted_host"] == "dsh.intranet.local"
    assert py_list["stats"]["project_count"] == 2
    assert py_list["stats"]["file_count"] == 2
    pymysql_proj = next(p for p in py_list["projects"] if p["normalized_name"] == "pymysql")
    assert pymysql_proj["latest_version"] == "1.1.1"
    assert pymysql_proj["files"][0]["sha256"] == hashlib.sha256(whl1_bytes).hexdigest()

    # 别名路由 /api/mirrors/pypi 一致返回
    assert client.get("/api/mirrors/pypi", headers=alice_brw).json()["stats"]["project_count"] == 2

    r_del_py = client.delete(f"/api/admin/pypi/packages/{whl2_fn}", headers=adm_brw)
    assert r_del_py.status_code == 200
    assert client.get("/api/pypi/packages", headers=alice_brw).json()["stats"]["project_count"] == 1

    # 3. Node (npm) 通用前端包上传、不污染能力广场、系统核心件防删保护与普通包删除
    plain_npm_tgz = _make_npm_tgz("@corp/echarts-helper", "1.3.0", description="内网大屏图表工具函数")
    r_up_npm = client.post(
        "/api/admin/mirrors/npm",
        headers=adm_brw,
        files=[("files", ("corp-echarts-helper-1.3.0.tgz", plain_npm_tgz, "application/gzip"))],
    )
    assert r_up_npm.status_code == 200, r_up_npm.text

    npm_list = client.get("/api/mirrors/npm", headers=alice_brw).json()
    assert npm_list["public_registry_url"] == f"{pub_origin}/npm/"
    assert npm_list["stats"]["package_count"] == 3
    # @dsh-web/ui 置顶且受保护，@corp/echarts-helper 为非系统包，@deepseek-ai/* 标记系统内置
    assert npm_list["packages"][0]["name"] == "@dsh-web/ui"
    assert npm_list["packages"][0]["is_system"] is True
    corp_pkg = next(p for p in npm_list["packages"] if p["name"] == "@corp/echarts-helper")
    assert corp_pkg["is_system"] is False
    assert corp_pkg["latest_version"] == "1.3.0"

    # 普通 npm 包不含 dsh.kind，绝不混入员工端能力广场
    cat_names = {it["item"] for it in client.get("/api/catalog", headers=alice_brw).json()["items"]}
    assert "@corp/echarts-helper" not in cat_names

    # 禁删系统内置核心包
    assert client.delete("/api/admin/mirrors/npm?name=@deepseek-ai/dsh-tool-bash", headers=adm_brw).status_code == 400
    assert client.delete("/api/admin/mirrors/npm/@dsh-web/ui", headers=adm_brw).status_code == 400

    # 正常移除管理员自传包
    r_del_npm = client.delete("/api/admin/mirrors/npm?name=@corp/echarts-helper", headers=adm_brw)
    assert r_del_npm.status_code == 200
    assert "@corp/echarts-helper" not in npm_docs

    # 4. 通用驱动与离线工具库（含中文文件名）上传、:8080 直链下载与删除闭环
    dm_driver_bytes = b"DM8-ODBC-DRIVER-LINUX-X86_64-BINARY" * 10
    r_up_art = client.post(
        "/api/admin/mirrors/artifacts",
        headers=adm_brw,
        data={
            "category": "db-drivers",
            "version": "8.1.3",
            "description": "达梦 DM8 Linux x86_64 客户端驱动与动态库",
        },
        files=[("files", ("达梦驱动_dm8_linux64.tar.gz", dm_driver_bytes, "application/gzip"))],
    )
    assert r_up_art.status_code == 200, r_up_art.text

    art_list = client.get("/api/mirrors/artifacts", headers=alice_brw).json()
    assert art_list["public_base_url"] == f"{pub_origin}/artifacts"
    assert len(art_list["categories"]) == 4
    assert art_list["stats"]["file_count"] == 1
    art_item = art_list["items"][0]
    assert art_item["category"] == "db-drivers"
    assert art_item["category_label"] == "数据库客户端与驱动"
    assert art_item["filename"] == "达梦驱动_dm8_linux64.tar.gz"
    assert art_item["sha256"] == hashlib.sha256(dm_driver_bytes).hexdigest()

    # 从 :8080 只读口直接免密下载该中文名驱动包
    dl_path = urllib.parse.urlparse(art_item["download_url"]).path
    r_art_dl = pypi_pub_client.get(dl_path)
    assert r_art_dl.status_code == 200
    assert r_art_dl.content == dm_driver_bytes

    r_del_art = client.delete(
        f"/api/admin/mirrors/artifacts/db-drivers/{urllib.parse.quote('达梦驱动_dm8_linux64.tar.gz')}",
        headers=adm_brw,
    )
    assert r_del_art.status_code == 200
    assert client.get("/api/mirrors/artifacts", headers=alice_brw).json()["stats"]["file_count"] == 0

    # 5. 静态审计流水完整记录六类软件源治理动作
    logged_actions = {ev["action"] for ev in audit.list(50)}
    assert {
        "pypi_upload",
        "pypi_delete",
        "npm_upload",
        "npm_delete",
        "artifact_upload",
        "artifact_delete",
    }.issubset(logged_actions)


def test_guardian_pypi_build_injection_hub_extra_routes_and_cli_importer(tmp_path, monkeypatch):
    """验证 guardian 全栈应用离线 pip 源注入、Hub extra_routes 零跳转配置与 tools/pypi-import.py 批量导入器。"""
    # 1. Hub extra_routes 与 pypi 服务注册核验
    hub_cfg_text = (REPO_ROOT / "deploy/hub/jupyterhub_config.py").read_text(encoding="utf-8")
    assert '"access:services!service=pypi"' in hub_cfg_text
    assert '"/pypi/": "http://pypi:8080"' in hub_cfg_text
    assert '"/npm/": "http://pypi:8080"' in hub_cfg_text
    assert '"/artifacts/": "http://pypi:8080"' in hub_cfg_text

    # 2. Guardian 保留名防护与构建期离线 pip 源注入核验
    build_calls: list[dict] = []
    captured_dockerfiles: list[str] = []

    def fake_build(**kw):
        df_path = Path(kw["path"]) / "Dockerfile"
        if df_path.is_file():
            captured_dockerfiles.append(df_path.read_text(encoding="utf-8"))
        build_calls.append(kw)
        return types.SimpleNamespace(id="sha256:app"), []

    fake_docker = types.SimpleNamespace(
        containers=types.SimpleNamespace(
            get=lambda name: (_ for _ in ()).throw(KeyError(name)),
            run=lambda image, **kw: types.SimpleNamespace(name="dsh-app-demo"),
        ),
        images=types.SimpleNamespace(build=fake_build),
    )
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "hub-tok")
    monkeypatch.setenv("DSH_INTERNAL_NETWORK", "dsh-web-internal")
    monkeypatch.setitem(sys.modules, "docker", types.SimpleNamespace(from_env=lambda: fake_docker))
    sys.path.insert(0, str(REPO_ROOT / "deploy/hub"))
    try:
        import guardian as guardian_mod

        importlib.reload(guardian_mod)
        for reserved in ("pypi", "npm", "artifacts"):
            assert reserved in guardian_mod._RESERVED_APPS

        svc_tar = io.BytesIO()
        with tarfile.open(fileobj=svc_tar, mode="w:gz") as tf:
            for arc, raw in [
                ("app.py", b"from fastapi import FastAPI\napp = FastAPI()\n"),
                ("requirements.txt", b"tabulate>=0.9.0\n"),
            ]:
                ti = tarfile.TarInfo(arc)
                ti.size = len(raw)
                tf.addfile(ti, io.BytesIO(raw))

        h = guardian_mod.Handler.__new__(guardian_mod.Handler)
        code, _ = h._deploy_app(
            {
                "service_name": "ledger-svc",
                "version": "1.0.0",
                "port": 8000,
                "service_tar_b64": base64.b64encode(svc_tar.getvalue()).decode("ascii"),
            }
        )
        assert code == 200
        assert "-i http://pypi:8080/simple/ --trusted-host pypi" in captured_dockerfiles[-1]
        assert build_calls[-1]["network_mode"] == "dsh-web-internal"
        assert build_calls[-1]["buildargs"] == {
            "PIP_INDEX_URL": "http://pypi:8080/simple/",
            "PIP_TRUSTED_HOST": "pypi",
        }
    finally:
        sys.path.pop(0)

    # 3. tools/pypi-import.py 本地目录扫描与带同源 Origin 批量导入核验
    imp_mod = _load_module_from_path("dsh_pypi_import_cli", REPO_ROOT / "tools/pypi-import.py")
    wheels_dir = tmp_path / "offline-wheels"
    wheels_dir.mkdir()
    w_fn, w_bytes = _make_wheel("six", "1.16.0")
    (wheels_dir / w_fn).write_bytes(w_bytes)
    (wheels_dir / "README.txt").write_text("ignored non-wheel file", encoding="utf-8")

    collected = imp_mod.collect_package_files([str(wheels_dir)])
    assert [p.name for p in collected] == [w_fn]

    captured_cli_reqs: list[urllib.request.Request] = []

    class FakeHttpResp:
        def __init__(self, url: str, body: bytes):
            self._url = url
            self._body = body

        def geturl(self):
            return self._url

        def read(self):
            return self._body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class FakeOpener:
        def open(self, req_or_url, timeout=20):
            if isinstance(req_or_url, str):
                url = req_or_url
                if url.endswith("/hub/login"):
                    html_form = '<form method="post" action="/hub/login"><input type="hidden" name="_xsrf" value="tok123"></form>'
                    return FakeHttpResp(url, html_form.encode("utf-8"))
                return FakeHttpResp(url, b"{}")
            captured_cli_reqs.append(req_or_url)
            url = req_or_url.full_url
            if url.endswith("/api/whoami"):
                return FakeHttpResp(url, json.dumps({"username": "admin", "is_admin": True}).encode("utf-8"))
            if url.endswith("/api/admin/pypi/packages"):
                return FakeHttpResp(url, json.dumps({"ok": True, "count": 1}).encode("utf-8"))
            return FakeHttpResp(url, b"ok")

    monkeypatch.setattr(imp_mod, "build_opener", lambda: (FakeOpener(), None))
    rc = imp_mod.main([str(wheels_dir), "--origin", "https://dsh.intranet.local", "-u", "admin", "-p", "secret"])
    assert rc == 0
    upload_req = next(r for r in captured_cli_reqs if r.full_url.endswith("/api/admin/pypi/packages"))
    assert upload_req.get_header("Origin") == "https://dsh.intranet.local"
    assert w_fn.encode("utf-8") in upload_req.data


def test_market_plugin_cold_restart_zero_verdaccio_repull(tmp_path):
    """验证用户容器销毁冷重启后，已落入持久卷的静态插件、动态客户端缓存与目录技能均零请求 verdaccio。"""
    import os
    import subprocess

    repo_root = Path(__file__).resolve().parents[2]
    host_js = repo_root / "deploy/instance/plugins/dsh-web-market/host.js"
    hot_mgr = repo_root / "deploy/instance/plugins/dsh-web-market/src/apps/hotAppsManager.jsx"
    bus_js = repo_root / "deploy/instance/plugins/dsh-web-market/src/runtimeBus.js"

    hot_src = hot_mgr.read_text(encoding="utf-8")
    bus_src = bus_js.read_text(encoding="utf-8")
    assert "profilePluginVersions" in hot_src
    assert "staticBootVersion" in hot_src
    assert "matchesPkgOrPrefix" in hot_src
    assert "isAuthorizedStaticSlot" in hot_src
    assert "profilePluginVersions" in bus_src

    uikit_utils = (repo_root / "deploy/instance/ui-kit/src/utils.js").read_text(encoding="utf-8")
    uikit_tokens = (repo_root / "deploy/instance/ui-kit/src/tokens.css").read_text(encoding="utf-8")
    assert "QINGHENG_STYLE_VERSION" in uikit_utils
    assert "el.dataset.qVer" in uikit_utils
    assert '[data-ds-theme-source="dark"]' in uikit_tokens

    dsh_home = tmp_path / ".dsh"
    profile_web = dsh_home / "profiles" / "web"
    sup_nm = profile_web / "node_modules" / "dsh-web-supervision"
    (sup_nm / "lib").mkdir(parents=True)
    (profile_web / "package.json").write_text(
        json.dumps(
            {
                "name": "dsh-profile-web",
                "dependencies": {
                    "dsh-web-market": "file:/opt/dsh-plugins/dsh-web-market/",
                    "dsh-web-supervision": "1.0.4",
                },
            }
        ),
        encoding="utf-8",
    )
    (sup_nm / "package.json").write_text(
        json.dumps({"name": "dsh-web-supervision", "version": "1.0.4", "exports": {"./client": "./lib/client.js"}}),
        encoding="utf-8",
    )
    (sup_nm / "lib" / "client.js").write_text("window.__ModuleLoader__.load({factory:()=>({apply(){}})});", encoding="utf-8")

    # 预置目录 .tgz 技能于持久卷 ~/.dsh/skills/demo-skill
    sk_dir = dsh_home / "skills" / "demo-skill"
    sk_dir.mkdir(parents=True)
    (sk_dir / "package.json").write_text(json.dumps({"name": "demo-skill", "version": "2.1.0"}), encoding="utf-8")
    (sk_dir / "SKILL.md").write_text("---\nname: demo-skill\ndescription: demo\n---\nbody\n", encoding="utf-8")

    # 预置动态热挂载应用落盘缓存 ~/.dsh/.cache/app-clients/
    cache_dir = dsh_home / ".cache" / "app-clients"
    cache_dir.mkdir(parents=True)
    (cache_dir / "dsh-web-equip-ledger@1.0.0.json").write_text(
        json.dumps(
            {
                "version": "1.0.0",
                "code": "/* cached equip client */",
                "manifest": {"name": "dsh-web-equip-ledger", "version": "1.0.0"},
            }
        ),
        encoding="utf-8",
    )

    node_probe = f"""
import {{ pathToFileURL }} from 'node:url';

const verdaccioHits = [];
const origFetch = globalThis.fetch;
globalThis.fetch = async (url, init) => {{
  const u = String(url);
  if (u.includes('verdaccio-forbidden')) {{
    verdaccioHits.push(u);
    throw new Error('Unexpected verdaccio request: ' + u);
  }}
  if (u.endsWith('/api/instance/market')) {{
    return new Response(JSON.stringify({{
      items: [
        {{ item: 'dsh-web-supervision', kind: 'plugin', category: 'app', title: '督办', version: '1.0.4', spec: {{ registry: 'http://verdaccio-forbidden:4873', version: '1.0.4' }} }},
        {{ item: 'dsh-web-equip-ledger', kind: 'plugin', category: 'app', title: '台账', version: '1.0.0', spec: {{ registry: 'http://verdaccio-forbidden:4873', version: '1.0.0' }} }},
        {{ item: 'demo-skill', kind: 'skill', category: 'skill', title: '示例技能', spec: {{ registry: 'http://verdaccio-forbidden:4873', version: '2.1.0' }} }},
      ]
    }}), {{ status: 200, headers: {{ 'content-type': 'application/json' }} }});
  }}
  if (u.endsWith('/api/workshop/items')) {{
    return new Response(JSON.stringify({{ items: [] }}), {{ status: 200, headers: {{ 'content-type': 'application/json' }} }});
  }}
  return origFetch(url, init);
}};

const routes = new Map();
const ctx = {{
  logger: {{ warn() {{}}, info() {{}} }},
  mcpManager: {{ register: () => () => {{}} }},
  pluginManager: {{}},
  effect: (fn) => {{ fn(); }},
  connection: {{
    fetch: {{
      register: (spec) => {{ routes.set(spec.path, spec.fetch); return () => {{}}; }},
    }},
  }},
}};

const mod = await import(pathToFileURL({json.dumps(str(host_js))}).href);
await mod.apply(ctx);
await new Promise((r) => setTimeout(r, 30));

const catRes = await routes.get('/api/dsh-web-market/catalog')(new Request('http://127.0.0.1/api/dsh-web-market/catalog'));
const catJson = await catRes.json();
const supClientRes = await routes.get('/api/dsh-web-market/app-client')(new Request('http://127.0.0.1/api/dsh-web-market/app-client?item=dsh-web-supervision'));
const supClientJson = await supClientRes.json();
const eqClientRes = await routes.get('/api/dsh-web-market/app-client')(new Request('http://127.0.0.1/api/dsh-web-market/app-client?item=dsh-web-equip-ledger'));
const eqClientJson = await eqClientRes.json();

console.log(JSON.stringify({{
  verdaccioHits,
  profilePluginVersions: catJson.profilePluginVersions,
  supStaticVer: catJson.apps.find((a) => a.item === 'dsh-web-supervision')?.staticBootVersion,
  eqStaticVer: catJson.apps.find((a) => a.item === 'dsh-web-equip-ledger')?.staticBootVersion,
  supOk: supClientJson.ok,
  eqCode: eqClientJson.code,
  skillsCount: catJson.skills.length,
}}));
"""
    env = os.environ.copy()
    env.update(
        {
            "DSH_HOME": str(dsh_home),
            "DSH_PLATFORM_URL": "http://platform-mock:8000",
            "DSH_NPM_REGISTRY": "http://verdaccio-forbidden:4873",
            "JUPYTERHUB_API_TOKEN": "unit-test-token",
        }
    )
    proc = subprocess.run(["node", "--input-type=module", "-e", node_probe], env=env, capture_output=True, text=True, check=True)
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["verdaccioHits"] == []
    assert out["profilePluginVersions"] == {"dsh-web-supervision": "1.0.4"}
    assert out["supStaticVer"] == "1.0.4"
    assert out["eqStaticVer"] == ""
    assert out["supOk"] is True
    assert out["eqCode"] == "/* cached equip client */"
    assert out["skillsCount"] == 1

