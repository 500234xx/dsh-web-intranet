"""统一开放公共能力网关（/api/open/v1/*）、无状态 doc-service、dsh-open CLI 与多节点池（DSH_DOCKER_HOSTS）单测。"""

from __future__ import annotations

import base64
import importlib.util
import io
import os
from pathlib import Path
import sys
import zipfile

from docx import Document
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
import httpx
import openpyxl
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

REPO_ROOT = Path(__file__).resolve().parents[2]
PLATFORM_ROOT = REPO_ROOT / "deploy" / "platform"
if str(PLATFORM_ROOT) not in sys.path:
    sys.path.insert(0, str(PLATFORM_ROOT))

from app.foundation import (  # noqa: E402
    AuditLog,
    AutomationKeyStore,
    IscSyncStore,
    RoleStore,
    ServiceStore,
)
from app.open_gateway import (  # noqa: E402
    OpenCapabilityRegistry,
    UpstreamNodePool,
    register_open_gateway_routes,
    validate_upstream_service_url,
)


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_docx_bytes(heading: str, rows: list[list[str]]) -> bytes:
    doc = Document()
    doc.add_heading(heading, level=1)
    doc.add_paragraph("测试段落正文内容。")
    tbl = doc.add_table(rows=len(rows), cols=len(rows[0]))
    for r_idx, row in enumerate(rows):
        for c_idx, val in enumerate(row):
            tbl.cell(r_idx, c_idx).text = val
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_xlsx_bytes(sheet_title: str, rows: list[list[str]]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_title
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.mark.unit
def test_doc_service_stateless_extract_convert_archive_and_bomb_guard(monkeypatch, tmp_path):
    docsvc = _load_module("dsh_doc_service_app", REPO_ROOT / "deploy/doc-service/app.py")
    monkeypatch.setenv("DSH_DOC_API_TOKEN", "internal-doc-tok")
    monkeypatch.setattr(docsvc, "MAX_EXTRACT_BYTES", 2048)

    # 模拟无头 LibreOffice 转换以在无 soffice 的开发机上确定性验证 /v1/convert 与旧版 .doc 提取链路
    def fake_soffice(src_path: Path, target_fmt: str, work_dir: Path) -> Path:
        out_p = work_dir / f"{src_path.stem}.{target_fmt}"
        if target_fmt == "docx":
            out_p.write_bytes(_make_docx_bytes("旧版DOC自动转DOCX标题", [["字段", "值"], ["转换引擎", "LibreOffice"]]))
        else:
            out_p.write_bytes(b"%PDF-1.4\n%fake-converted-pdf\n")
        return out_p

    monkeypatch.setattr(docsvc, "_soffice_convert", fake_soffice)
    monkeypatch.setattr(
        docsvc,
        "_render_pdf_pages_png",
        lambda pdf_bytes, dpi, pages_spec, work_dir: (
            2,
            [
                {
                    "page": 1,
                    "width": 800,
                    "height": 1100,
                    "mime": "image/png",
                    "size_bytes": 12,
                    "content_base64": base64.b64encode(b"\x89PNG\r\n\x1a\nfake").decode("ascii"),
                }
            ],
        ),
    )

    cli = TestClient(docsvc.app)
    h = cli.get("/healthz")
    assert h.status_code == 200
    assert h.json()["service"] == "doc-service"

    # 未携带内部 Bearer 令牌必须被 401 拦截
    unauth = cli.post("/v1/extract", files={"file": ("a.txt", b"hello", "text/plain")})
    assert unauth.status_code == 401

    hdrs = {"Authorization": "Bearer internal-doc-tok"}

    # 1) 结构化提取：.docx + 旧版 .doc 自动经 soffice 转 .docx + .xlsx 表格提取
    docx_raw = _make_docx_bytes("年度巡检总结", [["项目", "进度"], ["光缆核查", "100%"]])
    r_docx = cli.post("/v1/extract", headers=hdrs, files={"file": ("summary.docx", docx_raw, "application/octet-stream")})
    assert r_docx.status_code == 200
    body_docx = r_docx.json()
    assert "# 年度巡检总结" in body_docx["markdown"]
    assert body_docx["tables"][0]["rows"] == [["项目", "进度"], ["光缆核查", "100%"]]
    assert len(body_docx["chunks"]) >= 1

    r_legacy_doc = cli.post("/v1/extract", headers=hdrs, files={"file": ("old.doc", b"OLE-DOC-BYTES", "application/msword")})
    assert r_legacy_doc.status_code == 200
    assert "旧版DOC自动转DOCX标题" in r_legacy_doc.json()["markdown"]

    xlsx_raw = _make_xlsx_bytes("预算表", [["科目", "金额"], ["运维费", "12000"]])
    r_xlsx = cli.post("/v1/extract", headers=hdrs, files={"file": ("budget.xlsx", xlsx_raw, "application/octet-stream")})
    assert r_xlsx.status_code == 200
    assert r_xlsx.json()["tables"][0]["rows"] == [["科目", "金额"], ["运维费", "12000"]]

    # 损坏或不支持格式严格 Fail-Loud 返回 422
    r_bad = cli.post("/v1/extract", headers=hdrs, files={"file": ("unknown.exe", b"MZ\x90\x00", "application/octet-stream")})
    assert r_bad.status_code == 422

    # 2) 格式转换与逐页 PNG 渲染（binary 与 json 双模式）
    r_conv = cli.post(
        "/v1/convert",
        headers=hdrs,
        data={"target_format": "pdf", "response_mode": "binary"},
        files={"file": ("report.doc", b"OLE-DOC", "application/msword")},
    )
    assert r_conv.status_code == 200
    assert r_conv.content.startswith(b"%PDF-1.4")

    r_png = cli.post(
        "/v1/convert",
        headers=hdrs,
        json={
            "filename": "scan.pdf",
            "content_base64": base64.b64encode(b"%PDF-1.4").decode("ascii"),
            "target_format": "png_pages",
            "dpi": 150,
            "pages": "1",
        },
    )
    assert r_png.status_code == 200
    assert r_png.json()["page_count"] == 2
    assert r_png.json()["pages"][0]["mime"] == "image/png"

    # 3) 归档列表、路径穿越拦截与流式防解压炸弹上限（413）
    monkeypatch.setattr(docsvc, "_resolve_bin", lambda rel, fb: "")  # 强制走纯内置 zip 验证流式限额
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("目录1/说明.txt", "正常小文件内容".encode("utf-8"))
        zf.writestr("目录1/超限炸弹.bin", b"A" * 5000)
    zip_bytes = zbuf.getvalue()

    r_list = cli.post("/v1/archive/list", headers=hdrs, files={"file": ("pack.zip", zip_bytes, "application/zip")})
    assert r_list.status_code == 200
    assert r_list.json()["member_count"] == 2

    r_trav = cli.post(
        "/v1/archive/extract",
        headers=hdrs,
        data={"member": "../etc/passwd"},
        files={"file": ("pack.zip", zip_bytes, "application/zip")},
    )
    assert r_trav.status_code == 400

    r_ok_ext = cli.post(
        "/v1/archive/extract",
        headers=hdrs,
        data={"member": "目录1/说明.txt", "response_mode": "binary"},
        files={"file": ("pack.zip", zip_bytes, "application/zip")},
    )
    assert r_ok_ext.status_code == 200
    assert r_ok_ext.content.decode("utf-8") == "正常小文件内容"

    r_bomb = cli.post(
        "/v1/archive/extract",
        headers=hdrs,
        data={"member": "目录1/超限炸弹.bin"},
        files={"file": ("pack.zip", zip_bytes, "application/zip")},
    )
    assert r_bomb.status_code == 413


@pytest.mark.unit
def test_open_gateway_dual_protocols_scoped_keys_failover_and_dsh_open_cli(monkeypatch, tmp_path):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    audit = AuditLog(engine)
    audit.ensure()
    RoleStore(engine).ensure()
    RoleStore(engine).seed(["admin"])
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS isc_users (user_id TEXT PRIMARY KEY,"
                " login_name TEXT, real_name TEXT, user_status TEXT,"
                " bizorg_id TEXT, position_name TEXT,"
                " position_code TEXT DEFAULT '', duty TEXT DEFAULT '',"
                " employ_no TEXT DEFAULT '', base_org_id TEXT DEFAULT '',"
                " email TEXT DEFAULT '', mobile TEXT DEFAULT '', job TEXT DEFAULT '',"
                " is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS isc_bizorgs (bizorg_id TEXT PRIMARY KEY,"
                " bizorg_name TEXT, parent_bizorg_id TEXT, bizorg_type TEXT,"
                " bizorg_code TEXT DEFAULT '', short_name TEXT DEFAULT '',"
                " bizorg_catlog TEXT DEFAULT '', sort_no TEXT DEFAULT '',"
                " base_org_code TEXT DEFAULT '', bizorg_desc TEXT DEFAULT '',"
                " is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS isc_user_orgs (user_id TEXT, bizorg_id TEXT,"
                " is_primary INTEGER DEFAULT 0, update_date TEXT DEFAULT '',"
                " PRIMARY KEY (user_id, bizorg_id))"
            )
        )
    isc = IscSyncStore(engine)
    isc.apply("syncBizOrganization", [{"BIZORG_ID": "org-1", "BIZORG_NAME": "数字化工作部", "PARENT_BIZORG_ID": ""}])
    isc.apply(
        "syncUser",
        [
            {
                "USER_ID": "u-1",
                "LOGIN_NAME": "zhangsan",
                "REAL_NAME": "张三",
                "BIZORG_ID": "org-1",
                "MOBILE": "13800000000",
                "EMAIL": "zs@intranet.local",
            }
        ],
    )

    services = ServiceStore(engine)
    services.ensure()
    services.seed("supervision", "http://supervision:8010", "dsh-svc-sup-token", title="智能督察督办")
    ak_store = AutomationKeyStore(engine)
    ak_store.ensure()
    registry = OpenCapabilityRegistry(engine)

    monkeypatch.setenv("DSH_DOC_SERVICE_URLS", "http://doc-node-1:8090,http://doc-node-2:8090")
    monkeypatch.setenv("DSH_VISION_SERVICE_URLS", "")

    def identify(request: Request):
        auth = (request.headers.get("authorization") or "").strip()
        if auth.lower().startswith("token inst-"):
            return auth.split("inst-", 1)[1], "instance"
        u = request.headers.get("x-test-admin", "")
        return (u, "browser") if u else (None, None)

    def require_admin(request: Request):
        u, _ = identify(request)
        if u == "admin":
            return "admin", None
        return None, JSONResponse({"error": "forbidden"}, status_code=403)

    def roles_of(u: str):
        return ["platform-admin"] if u == "admin" else []

    triggered_calls: list[tuple[dict, str]] = []

    async def fake_auto_trigger(_req, body: dict, caller_label: str):
        triggered_calls.append((body, caller_label))
        return {"ok": True, "username": body.get("username"), "session_id": "sess-auto-1"}

    gw_app = FastAPI()
    register_open_gateway_routes(
        gw_app,
        "/services/platform",
        engine=engine,
        registry=registry,
        automation_keys=ak_store,
        services=services,
        audit=audit,
        identify=identify,
        require_admin=require_admin,
        roles_of=roles_of,
        service_token="pf-master-tok",
        public_origin="https://dsh.intranet.test",
        llm_gateway_url_fn=lambda: "http://model-gateway:4000/v1",
        primary_model_fn=lambda: "qwen-intranet",
        model_tiers_snapshot_fn=lambda: {"tiers": [{"id": "dsh-default", "name": "深度思考"}]},
        automation_trigger_fn=fake_auto_trigger,
    )

    # 模拟多节点池：doc-node-1 返回 503 故障，验证自动故障转移至 doc-node-2（走真实 httpx 流式 build_request + send）
    node_hits: list[str] = []
    node_headers: list[dict[str, str]] = []
    real_async_client = httpx.AsyncClient

    def _mock_upstream_handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        node_hits.append(url)
        node_headers.append({k.lower(): v for k, v in req.headers.items()})
        if url.startswith("http://doc-node-1:8090"):
            return httpx.Response(503, json={"error": "node-1 overloaded"})
        if url.endswith("/v1/extract"):
            return httpx.Response(
                200,
                json={"ok": True, "markdown": "# 节点2成功提取", "tables": [], "page_count": 1},
            )
        if url.endswith("/v1/convert"):
            return httpx.Response(200, content=b"%PDF-1.4-from-node-2", headers={"content-type": "application/pdf"})
        if url.endswith("/v1/ocr"):
            return httpx.Response(200, json={"ok": True, "text": "增值税专用发票"})
        return httpx.Response(200, json={"ok": True})

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: real_async_client(transport=httpx.MockTransport(_mock_upstream_handler)),
    )
    monkeypatch.setattr(
        "app.open_gateway._probe_node",
        lambda url, hp, tok="": {"url": url, "ok": "node-2" in url or "ocr-node" in url, "ms": 4, "detail": 200},
    )

    cli = TestClient(gw_app)

    # 1) 签发仅含 ['doc'] 范围的分权密钥：调 doc 放行（并触发 node-1 -> node-2 故障转移），调 idp / automation 严格 403
    doc_key_meta, doc_raw_key = ak_store.create_key("admin", "票据文档脚本", scopes=["doc"])
    assert doc_key_meta["scopes"] == ["doc"]

    r_doc_ok = cli.post(
        "/services/platform/api/open/v1/doc/extract",
        headers={"Authorization": f"Bearer {doc_raw_key}"},
        files={"file": ("a.docx", b"fake", "application/octet-stream")},
    )
    assert r_doc_ok.status_code == 200
    assert r_doc_ok.json()["markdown"] == "# 节点2成功提取"
    assert any("doc-node-1" in u for u in node_hits) and any("doc-node-2" in u for u in node_hits)
    import urllib.parse

    assert urllib.parse.unquote(node_headers[-1].get("x-dsh-caller") or "") == "key:票据文档脚本"
    assert node_headers[-1].get("x-dsh-source") == "api_key"

    r_idp_denied = cli.get(
        "/services/platform/api/open/v1/idp/directory",
        headers={"Authorization": f"Bearer {doc_raw_key}"},
    )
    assert r_idp_denied.status_code == 403
    assert r_idp_denied.json()["code"] == "scope_denied"

    r_auto_denied = cli.post(
        "/services/platform/api/open/v1/automation/trigger",
        headers={"Authorization": f"Bearer {doc_raw_key}"},
        json={"username": "zhangsan", "prompt": "hi"},
    )
    assert r_auto_denied.status_code == 403

    # 动态扩容密钥权限至 ['doc', 'idp', 'automation'] 后立即放行
    updated_meta = ak_store.update_key("admin", doc_key_meta["id"], scopes=["doc", "idp", "automation"])
    assert updated_meta is not None and "idp" in updated_meta["scopes"]
    r_idp_ok = cli.get(
        "/services/platform/api/open/v1/idp/directory",
        headers={"Authorization": f"Bearer {doc_raw_key}"},
    )
    assert r_idp_ok.status_code == 200
    assert r_idp_ok.json()["users"][0]["mobile"] == "13800000000"

    # 存量未写 scopes 字段的历史密钥默认仅允许 ['automation']
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE automation_keys SET scopes_json = '[]' WHERE key_id = :kid"),
            {"kid": doc_key_meta["id"]},
        )
    assert ak_store.list_keys()[0]["scopes"] == ["automation"]
    assert cli.post(
        "/services/platform/api/open/v1/automation/trigger",
        headers={"Authorization": f"Bearer {doc_raw_key}"},
        json={"username": "zhangsan", "prompt": "巡检"},
    ).status_code == 200
    assert len(triggered_calls) == 1

    # 2) Web 员工实例令牌（token inst-zhangsan）：免密钥可调 doc/idp（自动脱敏隐私列），但禁止跨人调 automation（403）
    r_inst_idp = cli.get(
        "/services/platform/api/open/v1/idp/directory",
        headers={"Authorization": "token inst-zhangsan"},
    )
    assert r_inst_idp.status_code == 200
    assert "mobile" not in r_inst_idp.json()["users"][0]

    r_inst_auto = cli.post(
        "/services/platform/api/open/v1/automation/trigger",
        headers={"Authorization": "token inst-zhangsan"},
        json={"username": "admin", "prompt": "hack"},
    )
    assert r_inst_auto.status_code == 403

    # 3) 按域独立 Streamable-HTTP MCP（/doc/mcp 暴露 7 个文档转换与工具箱能力）与按需组合 MCP（?services=doc,llm）
    r_mcp_list = cli.post(
        "/services/platform/api/open/v1/doc/mcp",
        headers={"Authorization": "token inst-zhangsan"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert r_mcp_list.status_code == 200
    doc_tools = [t["name"] for t in r_mcp_list.json()["result"]["tools"]]
    assert doc_tools == [
        "doc_convert",
        "doc_extract",
        "doc_archive_list",
        "doc_archive_extract",
        "doc_pdf_watermark",
        "doc_pdf_manipulate",
        "doc_word_clean",
    ]

    r_mcp_call = cli.post(
        "/services/platform/api/open/v1/doc/mcp",
        headers={"Authorization": "token inst-zhangsan"},
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "doc_extract",
                "arguments": {
                    "filename": "note.docx",
                    "content_base64": base64.b64encode(b"docx").decode("ascii"),
                },
            },
        },
    )
    assert r_mcp_call.status_code == 200
    assert r_mcp_call.json()["result"]["isError"] is False
    assert "节点2成功提取" in r_mcp_call.json()["result"]["content"][0]["text"]

    r_combo = cli.post(
        "/services/platform/api/open/v1/mcp?services=doc,llm",
        headers={"Authorization": "token inst-zhangsan"},
        json={"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
    )
    assert r_combo.status_code == 200
    combo_names = {t["name"] for t in r_combo.json()["result"]["tools"]}
    assert "doc_convert" in combo_names and "llm_list_models" in combo_names and "idp_list_orgs" not in combo_names

    # 4) 可插拔视觉 OCR 服务：未挂载时返回明确 503，管理员在 /ops 挂载节点池后立即生效；SSRF 敏感地址硬拦截
    assert (
        cli.post(
            "/services/platform/api/open/v1/vision/ocr",
            headers={"Authorization": "token inst-zhangsan"},
            json={"filename": "inv.png", "content_base64": "AA=="},
        ).status_code
        == 503
    )
    for bad_url in ("http://127.0.0.1:8080", "http://169.254.169.254/latest", "http://hub:8081", "http://10.0.0.5:5432"):
        with pytest.raises(ValueError):
            validate_upstream_service_url(bad_url)

    r_mount_ocr = cli.post(
        "/services/platform/api/admin/open-services",
        headers={"x-test-admin": "admin"},
        json={"id": "vision", "urls": ["http://ocr-node-1:8092"]},
    )
    assert r_mount_ocr.status_code == 200
    r_ocr_ok = cli.post(
        "/services/platform/api/open/v1/vision/ocr",
        headers={"Authorization": "token inst-zhangsan"},
        json={"filename": "inv.png", "content_base64": "AA=="},
    )
    assert r_ocr_ok.status_code == 200
    assert r_ocr_ok.json()["text"] == "增值税专用发票"
    assert node_headers[-1].get("x-dsh-caller") == "zhangsan"
    assert node_headers[-1].get("x-dsh-source") == "instance"

    # 5) dsh-open CLI 与 /opt/dsh-runtime/office/program/soffice 远端桥接验证
    dsh_open = _load_module("dsh_open_cli_mod", REPO_ROOT / "deploy/instance/dsh-open.py")
    src_doc = tmp_path / "legacy.doc"
    src_doc.write_bytes(b"OLE-LEGACY")
    out_dir = tmp_path / "conv_out"

    class CliTransport(httpx.BaseTransport):
        def handle_request(self, request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=b"%PDF-1.4-bridged")

    orig_client = httpx.Client
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kw: orig_client(transport=CliTransport()),
    )
    rc = dsh_open.run_soffice_shim(
        [
            "-env:UserInstallation=file:///tmp/lo",
            "--headless",
            "--convert-to",
            "pdf",
            "--outdir",
            str(out_dir),
            str(src_doc),
        ]
    )
    assert rc == 0
    assert (out_dir / "legacy.pdf").read_bytes() == b"%PDF-1.4-bridged"


@pytest.mark.unit
def test_upstream_pool_least_inflight_and_worker_docker_hosts_affinity(monkeypatch):
    import types

    monkeypatch.setitem(sys.modules, "docker", types.SimpleNamespace())
    monkeypatch.setitem(sys.modules, "docker.errors", types.SimpleNamespace(APIError=Exception))
    monkeypatch.setitem(sys.modules, "dockerspawner", types.SimpleNamespace(DockerSpawner=object))

    # 1) UpstreamNodePool least-inflight 排序与故障冷却验证
    pool = UpstreamNodePool(cooldown_sec=30.0)
    urls = ["http://n1:8090", "http://n2:8090", "http://n3:8090"]
    pool.acquire("http://n1:8090")
    pool.acquire("http://n1:8090")
    pool.acquire("http://n2:8090")
    assert pool.order_candidates(urls) == ["http://n3:8090", "http://n2:8090", "http://n1:8090"]
    pool.acquire("http://n3:8090")
    pool.release("http://n3:8090", failed=True)
    # n3 进入故障冷却队列末尾，最少在途的健康节点 n2 排第一
    assert pool.order_candidates(urls)[0] == "http://n2:8090"
    assert pool.order_candidates(urls)[-1] == "http://n3:8090"

    # 2) 多 Worker 节点池（DSH_DOCKER_HOSTS）：既有容器亲和 -> 既有数据卷亲和 -> 最少实例择优
    import ast as _ast

    guardian_src = (REPO_ROOT / "deploy/hub/guardian.py").read_text(encoding="utf-8")
    g_tree = _ast.parse(guardian_src)
    fn_nodes = [
        n for n in g_tree.body
        if isinstance(n, _ast.FunctionDef) and n.name == "parse_worker_docker_hosts"
    ]
    ns_guard: dict = {"os": os}
    exec(
        compile(_ast.Module(body=fn_nodes, type_ignores=[]), str(REPO_ROOT / "deploy/hub/guardian.py"), "exec"),
        ns_guard,
    )
    parse_hosts = ns_guard["parse_worker_docker_hosts"]
    hosts = parse_hosts(
        {
            "DSH_DOCKER_HOSTS": "tcp://10.0.1.11:2375, tcp://10.0.1.12:2375, tcp://10.0.1.13:2375",
            "DSH_DOCKER_HOST": "tcp://10.0.1.11:2375",
        }
    )
    assert hosts == ["tcp://10.0.1.11:2375", "tcp://10.0.1.12:2375", "tcp://10.0.1.13:2375"]

    # 提取 jupyterhub_config.py 中的 select_worker_node_for_user 纯函数进行多节点调度验真
    jhub_src = (REPO_ROOT / "deploy/hub/jupyterhub_config.py").read_text(encoding="utf-8")
    start_idx = jhub_src.index("def select_worker_node_for_user(")
    end_idx = jhub_src.index("class IntranetSpawner(")
    ns_hub: dict = {}
    exec(compile(jhub_src[start_idx:end_idx], "select_worker_node_for_user", "exec"), ns_hub)
    select_fn = ns_hub["select_worker_node_for_user"]

    fake_cluster = {
        "tcp://10.0.1.11:2375": {
            "containers": [
                {"Names": ["/dsh-web-u1"], "State": "running", "Labels": {}},
                {"Names": ["/dsh-web-u2"], "State": "running", "Labels": {}},
                {"Names": ["/dsh-web-u3"], "State": "running", "Labels": {}},
                {"Names": ["/dsh-web-alice"], "State": "exited", "Labels": {}},
            ],
            "volumes": ["dsh-web-alice"],
        },
        "tcp://10.0.1.12:2375": {
            "containers": [
                {"Names": ["/dsh-web-u4"], "State": "running", "Labels": {}},
            ],
            "volumes": [],
        },
        "tcp://10.0.1.13:2375": {
            "containers": [
                {"Names": ["/dsh-web-u5"], "State": "running", "Labels": {}},
                {"Names": ["/dsh-web-u6"], "State": "running", "Labels": {}},
            ],
            "volumes": ["dsh-web-bob"],
        },
    }

    class FakeDockerApi:
        def __init__(self, url: str):
            if url == "tcp://dead-node:2375":
                raise RuntimeError("node unreachable")
            self.state = fake_cluster[url]

        def containers(self, all: bool = False):
            return self.state["containers"]

        def volumes(self, filters: dict | None = None):
            want = (filters or {}).get("name")
            return {"Volumes": [{"Name": v} for v in self.state["volumes"] if not want or v == want]}

        def close(self):
            pass

    pool_with_dead = ["tcp://dead-node:2375", *hosts]
    # alice 已有容器在 .11 -> 亲和回 .11
    assert select_fn("alice", pool_with_dead, api_client_factory=FakeDockerApi) == "tcp://10.0.1.11:2375"
    # bob 无容器但持久卷在 .13 -> 亲和回 .13 保障个人资料库数据不丢
    assert select_fn("bob", pool_with_dead, api_client_factory=FakeDockerApi) == "tcp://10.0.1.13:2375"
    # 全新员工 carol -> 跳过故障节点并自动选择在线实例最少的 .12（仅 1 个运行容器）
    assert select_fn("carol", pool_with_dead, api_client_factory=FakeDockerApi) == "tcp://10.0.1.12:2375"


@pytest.mark.unit
def test_doc_service_pdf_watermark_manipulate_and_word_clean(monkeypatch):
    from pypdf import PdfReader, PdfWriter

    docsvc = _load_module("dsh_doc_service_toolbox", REPO_ROOT / "deploy/doc-service/app.py")
    monkeypatch.setenv("DSH_DOC_API_TOKEN", "internal-doc-tok")
    cli = TestClient(docsvc.app)
    hdrs = {"Authorization": "Bearer internal-doc-tok"}

    def _make_blank_pdf(num_pages: int) -> bytes:
        writer = PdfWriter()
        for _ in range(num_pages):
            writer.add_blank_page(width=595, height=842)
        buf = io.BytesIO()
        writer.write(buf)
        return buf.getvalue()

    pdf3 = _make_blank_pdf(3)
    pdf2 = _make_blank_pdf(2)

    # 1) PDF 斜向文字水印
    r_wm = cli.post(
        "/v1/pdf/watermark",
        headers=hdrs,
        json={
            "filename": "plan.pdf",
            "content_base64": base64.b64encode(pdf3).decode("ascii"),
            "watermark_text": "内部工作材料 严禁外传",
            "opacity": 0.22,
            "response_mode": "json",
        },
    )
    assert r_wm.status_code == 200
    wm_body = r_wm.json()
    assert wm_body["page_count"] == 3
    wm_pdf_bytes = base64.b64decode(wm_body["content_base64"])
    assert len(PdfReader(io.BytesIO(wm_pdf_bytes)).pages) == 3

    # 2) PDF 多份混排合并、拆分、删页与旋转
    r_merge = cli.post(
        "/v1/pdf/manipulate",
        headers=hdrs,
        json={
            "operation": "merge",
            "files": [
                {"filename": "a.pdf", "content_base64": base64.b64encode(pdf3).decode("ascii")},
                {"filename": "b.pdf", "content_base64": base64.b64encode(pdf2).decode("ascii")},
            ],
            "output_filename": "merged.pdf",
        },
    )
    assert r_merge.status_code == 200
    assert r_merge.json()["page_count"] == 5

    r_split = cli.post(
        "/v1/pdf/manipulate",
        headers=hdrs,
        json={
            "operation": "split",
            "files": [{"filename": "a.pdf", "content_base64": base64.b64encode(pdf3).decode("ascii")}],
            "pages": "1,3",
        },
    )
    assert r_split.status_code == 200
    assert r_split.json()["page_count"] == 2

    r_del = cli.post(
        "/v1/pdf/manipulate",
        headers=hdrs,
        json={
            "operation": "delete_pages",
            "files": [{"filename": "a.pdf", "content_base64": base64.b64encode(pdf3).decode("ascii")}],
            "pages": "2",
        },
    )
    assert r_del.status_code == 200
    assert r_del.json()["page_count"] == 2

    r_rot = cli.post(
        "/v1/pdf/manipulate",
        headers=hdrs,
        json={
            "operation": "rotate",
            "files": [{"filename": "a.pdf", "content_base64": base64.b64encode(pdf3).decode("ascii")}],
            "pages": "1-2",
            "angle": 90,
        },
    )
    assert r_rot.status_code == 200
    assert r_rot.json()["page_count"] == 3

    # 3) Word GB/T 9704 公文版式规范清洗与多份排序合册
    doc1 = _make_docx_bytes("关于开展春季巡检的通知", [["序号", "单位"], ["1", "信通公司"]])
    doc2 = _make_docx_bytes("附件：设备隐患核查清单", [["设备", "状态"], ["核心交换机", "正常"]])

    r_clean = cli.post(
        "/v1/word/clean",
        headers=hdrs,
        json={
            "operation": "gbt9704_clean",
            "files": [{"filename": "draft.docx", "content_base64": base64.b64encode(doc1).decode("ascii")}],
        },
    )
    assert r_clean.status_code == 200
    from docx.oxml.ns import qn

    cleaned_doc = Document(io.BytesIO(base64.b64decode(r_clean.json()["content_base64"])))
    assert any("春季巡检" in p.text for p in cleaned_doc.paragraphs)
    c_sec = cleaned_doc.sections[0]
    assert abs(c_sec.top_margin.mm - 37.0) < 0.5
    assert abs(c_sec.bottom_margin.mm - 35.0) < 0.5
    assert abs(c_sec.left_margin.mm - 28.0) < 0.5
    assert abs(c_sec.right_margin.mm - 26.0) < 0.5
    assert abs(c_sec.header_distance.mm - 15.0) < 0.5
    assert abs(c_sec.footer_distance.mm - 25.0) < 0.5
    assert cleaned_doc.paragraphs[0].runs[0]._r.rPr.rFonts.get(qn("w:eastAsia")) == "方正小标宋_GBK"
    assert cleaned_doc.tables[0].rows[0].cells[0]._tc.tcPr.find(qn("w:shd")).get(qn("w:fill")).upper() == "D7D7D7"
    assert cleaned_doc.tables[0].rows[0].cells[0].paragraphs[0].runs[0].font.size.pt == 14.0
    assert cleaned_doc.tables[0].rows[0].cells[0].paragraphs[0].runs[0].bold is True

    r_wmerge = cli.post(
        "/v1/word/clean",
        headers=hdrs,
        json={
            "operation": "merge_docx",
            "title": "春季巡检工作综合汇编",
            "files": [
                {"filename": "通知正文.docx", "content_base64": base64.b64encode(doc1).decode("ascii")},
                {"filename": "核查附件.docx", "content_base64": base64.b64encode(doc2).decode("ascii")},
            ],
        },
    )
    assert r_wmerge.status_code == 200
    merged_doc = Document(io.BytesIO(base64.b64decode(r_wmerge.json()["content_base64"])))
    merged_text = "\n".join(p.text for p in merged_doc.paragraphs)
    assert "春季巡检工作综合汇编" in merged_text
    assert "通知正文" in merged_text
    assert "核查附件" in merged_text
    assert abs(merged_doc.sections[0].footer_distance.mm - 25.0) < 0.5
    assert merged_doc.tables[0].rows[0].cells[0]._tc.tcPr.find(qn("w:shd")).get(qn("w:fill")).upper() == "D7D7D7"

    # 盲审回归：非对象 files 项返回 422（Fail-Loud），超限 Base64 返回 413
    r_bad_merge = cli.post(
        "/v1/word/clean",
        headers=hdrs,
        json={"operation": "merge_docx", "files": [None, None]},
    )
    assert r_bad_merge.status_code == 422

    monkeypatch.setattr(docsvc, "MAX_FILE_BYTES", 128)
    r_oversize = cli.post(
        "/v1/word/clean",
        headers=hdrs,
        json={
            "operation": "gbt9704_clean",
            "files": [{"filename": "big.docx", "content_base64": base64.b64encode(doc1).decode("ascii")}],
        },
    )
    assert r_oversize.status_code == 413

