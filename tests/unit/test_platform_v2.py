"""DSH Platform 2.0 核心架构契约全覆盖单测（不依赖外部 Docker，纯内存 SQLite + FastAPI TestClient）。"""

from __future__ import annotations

import base64
import io
import json
import tarfile
import zipfile

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from app.catalog import CatalogStore, register_catalog_routes
from app.foundation import AuditLog, IscSyncStore, RoleStore, ServiceStore
from app.foundation_http import register_foundation
from app.library import (
    LIBRARY_MCP_TOOLS,
    LibraryStore,
    ai_polish_document_text,
    handle_library_mcp_call,
    register_library_routes,
    strip_base64_noise,
)
from app.security import (
    BrowserFrameStore,
    EgressWhitelistStore,
    VaultStore,
    register_security_routes,
)


def _make_tgz(manifest: dict, extra: list[tuple[str, bytes]] | None = None) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        raw_m = json.dumps(manifest, ensure_ascii=False).encode("utf-8")
        ti = tarfile.TarInfo("package/package.json")
        ti.size = len(raw_m)
        tf.addfile(ti, io.BytesIO(raw_m))
        for arcname, content in extra or []:
            ei = tarfile.TarInfo(arcname)
            ei.size = len(content)
            tf.addfile(ei, io.BytesIO(content))
    return buf.getvalue()


@pytest.fixture()
def v2_env(monkeypatch):
    monkeypatch.setenv("DSH_IDP", "isc")
    monkeypatch.setenv("DSH_ISC_BASE", "http://mock-isc:9100")
    monkeypatch.setenv("DSH_ISC_PUBLIC_BASE", "http://127.0.0.1:9100")

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as c:
        c.execute(
            text(
                "CREATE TABLE isc_users (user_id TEXT PRIMARY KEY,"
                " login_name TEXT, real_name TEXT, user_status TEXT,"
                " bizorg_id TEXT, position_name TEXT,"
                " position_code TEXT DEFAULT '', duty TEXT DEFAULT '',"
                " employ_no TEXT DEFAULT '', base_org_id TEXT DEFAULT '',"
                " email TEXT DEFAULT '', mobile TEXT DEFAULT '', job TEXT DEFAULT '',"
                " is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"
            )
        )
        c.execute(
            text(
                "CREATE TABLE isc_bizorgs (bizorg_id TEXT PRIMARY KEY,"
                " bizorg_name TEXT, parent_bizorg_id TEXT, bizorg_type TEXT,"
                " bizorg_code TEXT DEFAULT '', short_name TEXT DEFAULT '',"
                " bizorg_catlog TEXT DEFAULT '', sort_no TEXT DEFAULT '',"
                " base_org_code TEXT DEFAULT '', bizorg_desc TEXT DEFAULT '',"
                " is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"
            )
        )
        c.execute(
            text(
                "CREATE TABLE isc_user_orgs (user_id TEXT, bizorg_id TEXT,"
                " is_primary INTEGER DEFAULT 0, update_date TEXT DEFAULT '',"
                " PRIMARY KEY (user_id, bizorg_id))"
            )
        )

    # 灌入真实 4 级 ISC 组织树：省公司(c1) -> 市供电公司(c1_city) -> 信通部(d_xt) -> 运检班(t_yj)，以及另一部门 营销部(d_yx)
    isc = IscSyncStore(engine)
    isc.apply(
        "syncBizOrganization",
        [
            {"BIZORG_ID": "c1", "BIZORG_CODE": "SG01", "BIZORG_NAME": "省电力公司", "BIZORG_CATLOG": "1", "PARENT_BIZORG_ID": ""},
            {"BIZORG_ID": "c1_city", "BIZORG_NAME": "市供电分公司", "BIZORG_CATLOG": "2", "PARENT_BIZORG_ID": "c1"},
            {"BIZORG_ID": "d_xt", "BIZORG_NAME": "信通部", "BIZORG_CATLOG": "2", "PARENT_BIZORG_ID": "c1_city"},
            {"BIZORG_ID": "t_yj", "BIZORG_NAME": "智能运检班", "BIZORG_CATLOG": "2", "PARENT_BIZORG_ID": "d_xt"},
            {"BIZORG_ID": "d_yx", "BIZORG_NAME": "营销部", "BIZORG_CATLOG": "2", "PARENT_BIZORG_ID": "c1_city"},
        ],
    )
    isc.apply(
        "syncUser",
        [
            {"USER_ID": "u_admin", "LOGIN_NAME": "admin", "REAL_NAME": "系统管理员", "USER_STATUS": "1", "BIZORG_ID": "d_xt"},
            {"USER_ID": "u_alice", "LOGIN_NAME": "alice", "REAL_NAME": "张工(运检班)", "USER_STATUS": "1", "BIZORG_ID": "t_yj"},
            {"USER_ID": "u_bob", "LOGIN_NAME": "bob", "REAL_NAME": "李工(营销部)", "USER_STATUS": "1", "BIZORG_ID": "d_yx"},
        ],
    )

    audit = AuditLog(engine)
    audit.ensure()
    RoleStore(engine).ensure()
    services = ServiceStore(engine)
    services.ensure()
    egress = EgressWhitelistStore(engine)
    egress.ensure()
    vault = VaultStore(engine, "unit-test-platform-secret-32bytes!!")
    vault.ensure()
    frames = BrowserFrameStore(engine)
    frames.ensure()
    catalog = CatalogStore(engine)
    catalog.ensure()
    catalog.seed_builtins()
    library = LibraryStore(engine)
    library.ensure()
    library.seed_company_templates()

    def identify(request: Request):
        u = request.headers.get("x-test-user", "")
        src = request.headers.get("x-test-source", "browser")
        return (u, src) if u else (None, None)

    def roles_of(username: str):
        return {"platform-admin"} if username == "admin" else set()

    app = FastAPI()
    register_foundation(app, "", engine, identify, roles_of, "svc-secret")
    register_catalog_routes(
        app,
        "",
        catalog=catalog,
        egress=egress,
        services=services,
        audit=audit,
        identify=identify,
        roles_of=roles_of,
        service_token="svc-secret",
    )
    register_library_routes(
        app,
        "",
        library=library,
        audit=audit,
        identify=identify,
        roles_of=roles_of,
        gateway_url_fn=lambda: "http://127.0.0.1:1",
        master_key="sk-test",
        default_model_fn=lambda: "dsh-default",
    )
    register_security_routes(
        app,
        "",
        egress=egress,
        vault=vault,
        frames=frames,
        audit=audit,
        identify=identify,
        roles_of=roles_of,
        service_token="svc-secret",
    )

    return {
        "client": TestClient(app),
        "engine": engine,
        "catalog": catalog,
        "library": library,
        "egress": egress,
        "vault": vault,
        "frames": frames,
        "audit": audit,
    }


def test_isc_four_level_subtree_acl_and_business_app_upgrade(v2_env, monkeypatch):
    """验证跨仓业务应用 .tgz 发布/多版本升级与 ISC 4 级组织子树向下继承 ACL。"""
    client = v2_env["client"]
    adm_h = {"x-test-user": "admin", "x-test-source": "browser"}

    # Mock Verdaccio HTTP 交互以验证 v0.1.0 -> v0.2.0 多版本合并升级
    registry_docs: dict[str, dict] = {}

    class FakeResp:
        def __init__(self, status_code: int, body: dict | None = None):
            self.status_code = status_code
            self._body = body or {}
            self.text = json.dumps(self._body)

        def json(self):
            return self._body

    def fake_put(url, json=None, timeout=30):
        pkg = json["name"]
        if pkg in registry_docs and "_rev" not in json:
            return FakeResp(409, {"error": "conflict"})
        registry_docs[pkg] = {**json, "_rev": "2-rev"}
        return FakeResp(201, {"ok": True})

    def fake_get(url, timeout=10):
        for pkg, doc in registry_docs.items():
            if url.endswith("/" + pkg):
                return FakeResp(200, doc)
        return FakeResp(404)

    import httpx

    monkeypatch.setattr(httpx, "put", fake_put)
    monkeypatch.setattr(httpx, "get", fake_get)

    # 0. 验证历史兼容路由 /api/toolbox/* 与 /api/admin/toolbox 已彻底清零（返回 404/405）
    assert client.post("/api/toolbox/install", json={"name": "preset-doc-writer"}, headers=adm_h).status_code == 404
    assert client.post("/api/toolbox/uninstall", json={"name": "preset-doc-writer"}, headers=adm_h).status_code == 404
    assert client.get("/api/admin/toolbox", headers=adm_h).status_code == 404

    # 1. 上传督办业务应用 v0.1.0（走跨仓标准契约 POST /api/admin/catalog）
    sup_v1 = _make_tgz(
        {
            "name": "dsh-web-supervision",
            "version": "0.1.0",
            "description": "重点督办工作台",
            "dsh": {"kind": "plugin", "appKind": "business-app", "title": "督办工作台"},
        }
    )
    r1 = client.post("/api/admin/catalog", content=sup_v1, headers=adm_h)
    assert r1.status_code == 200, r1.text
    assert r1.json()["category"] == "app"
    assert r1.json()["item"]["default_enabled"] is True

    # 2. 管理员将督办工作台授权给第 3 级部门「信通部(d_xt)」
    r_acl = client.patch(
        "/api/admin/catalog/dsh-web-supervision",
        json={"visibility_mode": "orgs", "org_ids": ["d_xt"], "default_enabled": True},
        headers=adm_h,
    )
    assert r_acl.status_code == 200

    # 3. 平滑发布升级 v0.2.0：验证 Verdaccio 合并两个版本且保留管理员配好的信通部 ACL
    sup_v2 = _make_tgz(
        {
            "name": "dsh-web-supervision",
            "version": "0.2.0",
            "description": "重点督办工作台 v2",
            "dsh": {"kind": "plugin", "appKind": "business-app", "title": "督办工作台"},
        }
    )
    r2 = client.post("/api/admin/catalog", content=sup_v2, headers=adm_h)
    assert r2.status_code == 200, r2.text
    assert set(registry_docs["dsh-web-supervision"]["versions"].keys()) == {"0.1.0", "0.2.0"}
    assert r2.json()["item"]["org_ids"] == ["d_xt"]

    # 4. 第 4 级子班组「智能运检班(t_yj)」的 alice 实例启动拉取 /api/instance/market：
    #    因 t_yj 隶属 d_xt 子树，无需手工安装即自动挂载 v0.2.0 业务应用；而营销部 bob 不可见！
    alice_mkt = client.get(
        "/api/instance/market",
        headers={"x-test-user": "alice", "x-test-source": "instance"},
    ).json()["items"]
    bob_mkt = client.get(
        "/api/instance/market",
        headers={"x-test-user": "bob", "x-test-source": "instance"},
    ).json()["items"]
    alice_sup = next((x for x in alice_mkt if x["item"] == "dsh-web-supervision"), None)
    assert alice_sup and alice_sup["spec"]["version"] == "0.2.0"
    assert all(x["item"] != "dsh-web-supervision" for x in bob_mkt)


def test_workshop_egress_guard_publish_review_and_ban(v2_env, monkeypatch):
    """验证个人工坊：ZIP 技能解析、未加白远程 MCP 拦截、0秒数字员工申请上架审批闭环与一键封禁。"""
    import httpx

    reg_store: dict[str, dict] = {}

    class FakeRegResp:
        def __init__(self, status_code: int, payload: dict | None = None):
            self.status_code = status_code
            self._payload = payload or {}
            self.text = json.dumps(self._payload)

        def json(self):
            return self._payload

    monkeypatch.setattr(httpx, "get", lambda url, **kw: FakeRegResp(200, reg_store[url]) if url in reg_store else FakeRegResp(404))
    monkeypatch.setattr(httpx, "put", lambda url, json=None, **kw: (reg_store.__setitem__(url, json or {}), FakeRegResp(201, {"ok": True}))[1])

    client = v2_env["client"]
    alice_h = {"x-test-user": "alice", "x-test-source": "browser"}
    adm_h = {"x-test-user": "admin", "x-test-source": "browser"}

    # 1. 未加入出站白名单的远程 MCP 立即 403 拦截（Fail-Loud）
    r_bad_mcp = client.post(
        "/api/workshop/mcps",
        json={"slug": "ext-api", "title": "未授权系统", "url": "http://10.88.99.10:8080/mcp"},
        headers=alice_h,
    )
    assert r_bad_mcp.status_code == 403
    assert "白名单" in r_bad_mcp.json()["error"]

    # 非法多重通配符 *.*.example.com 返回 400 拒绝，标准子域通配 *.sgcc.local 按 ADR 0005 正常支持
    r_bad_wc = client.post(
        "/api/admin/egress-whitelist",
        json={"target": "*.*.sgcc.local", "port": 8443, "description": "非法通配符测试"},
        headers=adm_h,
    )
    assert r_bad_wc.status_code == 400
    assert "通配符" in r_bad_wc.json()["error"]

    r_wc = client.post(
        "/api/admin/egress-whitelist",
        json={"target": "*.sgcc.local", "port": 8443, "description": "内网子域通配放行"},
        headers=adm_h,
    )
    assert r_wc.status_code == 200

    # 管理员在 /ops 添加 10.88.99.0/24:8080 白名单后，alice 注册成功
    r_wl = client.post(
        "/api/admin/egress-whitelist",
        json={"target": "10.88.99.0/24", "port": 8080, "description": "内网设备台账接口"},
        headers=adm_h,
    )
    assert r_wl.status_code == 200
    r_ok_mcp = client.post(
        "/api/workshop/mcps",
        json={"slug": "ext-api", "title": "设备台账 MCP", "url": "http://10.88.99.10:8080/mcp"},
        headers=alice_h,
    )
    assert r_ok_mcp.status_code == 200

    # 2. 上传 ZIP 格式个人技能包
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.writestr("my-skill/SKILL.md", "---\nname: grid-check\n---\n# 巡检规范技能\n严格核对设备编号。")
        zf.writestr("my-skill/rules.txt", "规则明细")
    r_sk = client.post(
        "/api/workshop/skills",
        json={
            "slug": "grid-check",
            "title": "设备巡检核对技能",
            "archive_b64": base64.b64encode(zbuf.getvalue()).decode("ascii"),
            "filename": "grid-check.zip",
        },
        headers=alice_h,
    )
    assert r_sk.status_code == 200

    # 3. alice 组装个人数字员工（同时绑定多选 Skills 与 MCPs），支持原位编辑更新，并提交「本部门共享」审核申请
    r_pr = client.post(
        "/api/workshop/presets",
        json={
            "slug": "yj-helper",
            "title": "运检班缺陷分析员",
            "description": "辅助整理运检班周度缺陷台账",
            "systemPrompt": "你是运检班缺陷分析专员，严格依据规程输出缺陷分类表。",
            "skills": ["my-grid-check"],
            "mcps": ["platform", "custom-ext-api"],
            "playwright": False,
        },
        headers=alice_h,
    )
    assert r_pr.status_code == 200
    ws_id = r_pr.json()["item"]["id"]
    assert r_pr.json()["item"]["spec"]["skills"] == ["my-grid-check"]
    assert r_pr.json()["item"]["spec"]["mcps"] == ["platform", "custom-ext-api"]

    # 原位编辑更新同一个 (owner, category, slug) 不产生重复行
    r_pr_edit = client.post(
        "/api/workshop/presets",
        json={
            "slug": "yj-helper",
            "title": "运检班缺陷分析员（升级版）",
            "description": "升级绑定公文技能",
            "systemPrompt": "你是升级版运检班缺陷分析专员。",
            "skills": ["my-grid-check", "office-docx"],
            "mcps": ["platform", "custom-ext-api"],
            "playwright": True,
        },
        headers=alice_h,
    )
    assert r_pr_edit.status_code == 200
    assert r_pr_edit.json()["item"]["id"] == ws_id
    assert r_pr_edit.json()["item"]["spec"]["skills"] == ["my-grid-check", "office-docx"]
    assert r_pr_edit.json()["item"]["spec"]["playwright"] is True

    r_sub = client.post(
        "/api/workshop/publish-requests",
        json={"workshop_item_id": ws_id, "target_scope": "dept", "note": "运检班内部试用成熟"},
        headers=alice_h,
    )
    assert r_sub.status_code == 200
    req_id = r_sub.json()["request"]["id"]

    # 4. 管理员审批通过：自动生成 .tgz 并按运检班组织范围上架至能力目录
    r_app = client.post(f"/api/admin/publish-requests/{req_id}/approve", json={}, headers=adm_h)
    assert r_app.status_code == 200, r_app.text
    pub_pkg = r_app.json()["catalog_item"]["item"]
    assert pub_pkg == "@workshop/preset-alice-yj-helper"
    assert r_app.json()["catalog_item"]["org_ids"] == ["t_yj"]

    # 5. 管理员巡检一键封禁后，alice 无法再更新被封禁工坊条目
    r_ban = client.post(
        f"/api/admin/workshop-items/{ws_id}/ban",
        json={"reason": "提示词需补充脱敏条款"},
        headers=adm_h,
    )
    assert r_ban.status_code == 200
    assert r_ban.json()["item"]["status"] == "banned"
    r_re = client.post(
        "/api/workshop/presets",
        json={"slug": "yj-helper", "title": "运检班缺陷分析员", "systemPrompt": "尝试绕过封禁"},
        headers=alice_h,
    )
    assert r_re.status_code == 403


def test_library_templates_coedit_preview_mcp_and_fail_loud_polish(v2_env):
    """验证资料库：标准公文/PPT母版种子、在线协同版本冲突锁、划词评论、回滚、零下载高清预览、MCP 检索与 Fail-Loud 润色。"""
    client = v2_env["client"]
    library = v2_env["library"]
    audit = v2_env["audit"]
    alice_h = {"x-test-user": "alice", "x-test-source": "browser"}

    # 1. 空间自动映射：包含我的资料、公文与 PPT 母版库（只读）、智能运检班 · 部门空间（可编辑）
    spaces = client.get("/api/library/spaces", headers=alice_h).json()["spaces"]
    sp_by_kind = {s["kind"]: s for s in spaces}
    assert "personal" in sp_by_kind and sp_by_kind["personal"]["can_edit"] is True
    assert "company_templates" in sp_by_kind and sp_by_kind["company_templates"]["can_edit"] is False
    assert sp_by_kind["company_templates"]["name"] == "公文与 PPT 母版库"
    assert "dept" in sp_by_kind and "智能运检班" in sp_by_kind["dept"]["name"]

    # 普通员工向只读母版库写文件必须 403
    r_ro = client.post(
        "/api/library/docs",
        json={"space_id": "sp-company-templates", "title": "私改母版.md", "content_text": "nope"},
        headers=alice_h,
    )
    assert r_ro.status_code == 403

    # 2. 母版库去单位化真实 .docx 与 .pptx 零下载 HTML 预览可读，且零绑定特定单位全称
    for tpl_id, keyword in (
        ("doc-tpl-gongwen", "××单位文件"),
        ("doc-tpl-ppt", "幻灯片 1"),
    ):
        prev = client.get(f"/api/library/docs/{tpl_id}/preview", headers=alice_h)
        assert prev.status_code == 200
        assert keyword in prev.text
        assert "国网" not in prev.text and "信通" not in prev.text

    # 3. 部门空间协同文档：创建 -> 保存 v2 -> 旧 base_version 提交触发 409 冲突保护 -> 划词评论 -> 回滚至 v1
    dept_sid = sp_by_kind["dept"]["id"]
    r_doc = client.post(
        "/api/library/docs",
        json={
            "space_id": dept_sid,
            "title": "迎峰度冬通信保障方案.md",
            "ext": ".md",
            "content_text": "# 迎峰度冬通信保障\n\n光缆双路由巡检要求：核心站点每日双巡。",
        },
        headers=alice_h,
    )
    assert r_doc.status_code == 200
    doc_id = r_doc.json()["doc"]["id"]

    r_v2 = client.put(
        f"/api/library/docs/{doc_id}",
        json={"content_text": "# 迎峰度冬通信保障\n\n光缆双路由巡检要求：核心站点每 6 小时巡检一次。", "base_version": 1},
        headers=alice_h,
    )
    assert r_v2.status_code == 200 and r_v2.json()["doc"]["version_no"] == 2

    # 并发旧版本号提交返回 409
    r_conflict = client.put(
        f"/api/library/docs/{doc_id}",
        json={"content_text": "过期覆盖", "base_version": 1},
        headers=alice_h,
    )
    assert r_conflict.status_code == 409

    # 划词评论 + 回滚至 v1（生成 v3）
    r_cm = client.post(
        f"/api/library/docs/{doc_id}/comments",
        json={"quote_text": "每 6 小时巡检一次", "comment_text": "建议恢复为每日双巡"},
        headers=alice_h,
    )
    assert r_cm.status_code == 200
    r_rb = client.post(f"/api/library/docs/{doc_id}/rollback", json={"version_no": 1}, headers=alice_h)
    assert r_rb.status_code == 200
    assert r_rb.json()["doc"]["version_no"] == 3
    assert "每日双巡" in r_rb.json()["doc"]["content_text"]

    # 4. 平台内置资料库 MCP 工具验证（分块检索、全文读取、母版枚举）与权限隔离（营销部 bob 搜不到运检班文档）
    assert {t["name"] for t in LIBRARY_MCP_TOOLS} == {
        "library_search_chunks",
        "library_read_document",
        "library_list_templates",
    }
    alice_search = handle_library_mcp_call(
        library, audit, "alice", "library_search_chunks", {"query": "双路由"}, is_admin=False
    )
    assert alice_search["isError"] is False
    parsed_hits = json.loads(alice_search["content"][0]["text"])["hits"]
    assert len(parsed_hits) >= 1
    assert "双路由" in parsed_hits[0]["snippet"]
    assert parsed_hits[0]["snippet"] == parsed_hits[0]["content"]
    assert "迎峰度冬通信保障方案" in alice_search["content"][0]["text"]

    bob_search = handle_library_mcp_call(
        library, audit, "bob", "library_search_chunks", {"query": "双路由"}
    )
    assert "迎峰度冬通信保障方案" not in bob_search["content"][0]["text"]

    tpl_list = handle_library_mcp_call(library, audit, "alice", "library_list_templates", {})
    assert "doc-tpl-gongwen" in tpl_list["content"][0]["text"]
    assert "doc-tpl-ppt" in tpl_list["content"][0]["text"]

    # 5. 对话产物同步与 Base64 噪音剥离 + AI 润色 Fail-Loud 铁律验证
    cleaned = strip_base64_noise("正常正文\n![img](data:image/png;base64," + "A" * 500 + ")\n尾部结论")
    assert "正常正文" in cleaned and "尾部结论" in cleaned and "AAAA" not in cleaned

    r_polish = client.post(
        "/api/library/ai-polish",
        json={"doc_id": doc_id, "text": "测试段落", "instruction": "精炼"},
        headers=alice_h,
    )
    # 网关指向不可达端口 127.0.0.1:1，必须明确返回 502 错误而非伪造模板文本
    assert r_polish.status_code == 502
    assert "模型网关" in r_polish.json()["error"]
    with pytest.raises(RuntimeError):
        ai_polish_document_text(
            gateway_url="http://127.0.0.1:1",
            master_key="sk-x",
            model_id="dsh-default",
            text_input="正文",
            instruction="润色",
        )


def test_vault_aes256gcm_isolation_and_browser_frame_audit(v2_env):
    """验证个人凭据保险箱（AES-256-GCM 只写不回显 + 唯一官方 ISC_SSO 源校验）与受控浏览器关键帧留痕。"""
    client = v2_env["client"]
    alice_brw = {"x-test-user": "alice", "x-test-source": "browser"}
    alice_inst = {"x-test-user": "alice", "x-test-source": "instance"}
    adm_h = {"x-test-user": "admin", "x-test-source": "browser"}

    # 1. 保存托管凭据后，GET 状态绝不返回明文密码或密文
    r_put = client.put(
        "/api/me/vault/isc",
        json={"isc_username": "alice_isc", "password": "SuperSecret#2026"},
        headers=alice_brw,
    )
    assert r_put.status_code == 200
    r_get = client.get("/api/me/vault/isc", headers=alice_brw)
    assert r_get.status_code == 200
    assert r_get.json()["configured"] is True
    assert "SuperSecret#2026" not in r_get.text
    assert "ciphertext" not in r_get.text

    # 2. 缺少受控 Playwright Runner 头、缺少/伪造独立 HMAC Gate Key、或目标页面为钓鱼非官方源，一律 403 拒绝并记审计异常
    r_no_hdr = client.post(
        "/api/instance/vault/isc-autofill",
        json={"page_url": "http://mock-isc:9100/isc_sso/oauth2.0/authorize"},
        headers=alice_inst,
    )
    assert r_no_hdr.status_code == 403

    r_no_gate_key = client.post(
        "/api/instance/vault/isc-autofill",
        json={"page_url": "http://mock-isc:9100/isc_sso/oauth2.0/authorize"},
        headers={**alice_inst, "X-DSH-Playwright-Runner": "1"},
    )
    assert r_no_gate_key.status_code == 403

    r_bad_gate_key = client.post(
        "/api/instance/vault/isc-autofill",
        json={"page_url": "http://mock-isc:9100/isc_sso/oauth2.0/authorize"},
        headers={**alice_inst, "X-DSH-Playwright-Runner": "1", "X-DSH-Vault-Gate-Key": "forged-key"},
    )
    assert r_bad_gate_key.status_code == 403

    alice_gate_key = v2_env["vault"].compute_gate_key("alice")
    runner_h = {
        **alice_inst,
        "X-DSH-Playwright-Runner": "1",
        "X-DSH-Vault-Gate-Key": alice_gate_key,
    }
    r_phish = client.post(
        "/api/instance/vault/isc-autofill",
        json={"page_url": "http://evil-phish.local:9100/isc_sso/login"},
        headers=runner_h,
    )
    assert r_phish.status_code == 403

    # 3. 唯一官方 ISC_SSO 源 + 受控 Runner 头 + 用户级 HMAC Gate Key，成功解密下发供内核隔离填表
    r_ok = client.post(
        "/api/instance/vault/isc-autofill",
        json={"page_url": "http://mock-isc:9100/isc_sso/oauth2.0/authorize", "session_id": "sess-pw-1"},
        headers=runner_h,
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["isc_username"] == "alice_isc"
    assert r_ok.json()["password"] == "SuperSecret#2026"

    # 4. 上报受控无头浏览器红框高亮 PNG 关键帧，并在管理端静态合规审计中心按会话回放
    tiny_png_b64 = (
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )
    r_fr = client.post(
        "/api/audit/browser-frame",
        json={
            "session_id": "sess-pw-1",
            "step": 1,
            "action_type": "browser_click",
            "target_url": "http://10.88.99.10:8080/report",
            "target_selector": "导出月报按钮",
            "step_summary": "点击导出月报按钮",
            "bbox": {"x": 120, "y": 80, "w": 96, "h": 32},
            "image_b64": tiny_png_b64,
        },
        headers=alice_inst,
    )
    assert r_fr.status_code == 200
    fid = r_fr.json()["frame_id"]

    adm_frames = client.get("/api/admin/audit/sessions/sess-pw-1/frames", headers=adm_h).json()["frames"]
    assert len(adm_frames) == 1
    assert adm_frames[0]["step_summary"] == "点击导出月报按钮"

    png_resp = client.get(f"/api/admin/audit/frames/{fid}.png", headers=adm_h)
    assert png_resp.status_code == 200
    assert png_resp.headers["content-type"] == "image/png"

    # 验证按 ISC 组织子树静态审计导出 CSV 与会话级 tool_filter 下推过滤
    audit = v2_env["audit"]
    audit.record("alice", "user_input", "自动登录门户导出月报", {"user_text": "自动登录门户导出月报"}, session_id="sess-pw-1", preset_id="doc-writer", turn=1)
    audit.record("alice", "library_search", "通信保障", {"hits": 1}, session_id="sess-lib-1", preset_id="kb-advisor", turn=1)

    pw_sessions = client.get("/api/admin/audit/sessions?tool_filter=playwright", headers=adm_h).json()["sessions"]
    assert [s["session_id"] for s in pw_sessions] == ["sess-pw-1"]
    assert pw_sessions[0]["frame_count"] == 1

    lib_sessions = client.get("/api/admin/audit/sessions?tool_filter=library", headers=adm_h).json()["sessions"]
    assert [s["session_id"] for s in lib_sessions] == ["sess-lib-1"]

    csv_resp = client.get("/api/admin/audit/export.csv?org_id=d_xt", headers=adm_h)
    assert csv_resp.status_code == 200
    assert "alice" in csv_resp.text


def test_main_mcp_jsonrpc_and_ops_model_endpoints(tmp_path, monkeypatch):
    """直接对 app.main:app 验证 /services/platform/mcp JSON-RPC 调用与唯一模型网关管理接口（ops_model_test / ops_set_tier / ops_swap_backup）。"""
    import importlib

    db_file = tmp_path / "main_v2_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "http://127.0.0.1:8000")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "svc-tok-main")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "main-secret-key-for-unit-tests-32b!")
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-litellm-master")
    monkeypatch.setenv(
        "LLM_MODELS",
        json.dumps(
            [
                {"id": "doubao-seed-2-0-lite", "name": "豆包主力池", "upstream": "doubao-seed-2-0-lite-260215", "contextWindow": 128000},
                {"id": "qwen-plus-bak", "name": "千问热备池", "upstream": "qwen-plus", "contextWindow": 128000},
            ]
        ),
    )
    monkeypatch.setenv(
        "DSH_MODEL_TIERS",
        json.dumps([{"id": "dsh-default", "name": "信通千问", "default": "doubao-seed-2-0-lite", "contextWindow": 128000}]),
    )

    import app.main as main_mod

    importlib.reload(main_mod)
    with main_mod.engine.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS seen_users (username TEXT PRIMARY KEY, source TEXT, last_seen TEXT)"))
        conn.execute(text("CREATE TABLE IF NOT EXISTS isc_bizorgs (bizorg_id TEXT PRIMARY KEY, bizorg_name TEXT, parent_id TEXT, bizorg_catlog TEXT DEFAULT '2', sort_no INTEGER DEFAULT 0, is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"))
        conn.execute(text("CREATE TABLE IF NOT EXISTS isc_users (user_id TEXT PRIMARY KEY, username TEXT, real_name TEXT, user_status TEXT DEFAULT '1', base_org_id TEXT DEFAULT '', position_name TEXT DEFAULT '', duty TEXT DEFAULT '', employ_no TEXT DEFAULT '', email TEXT DEFAULT '', is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"))
        conn.execute(text("CREATE TABLE IF NOT EXISTS isc_user_orgs (user_id TEXT, bizorg_id TEXT, is_primary INTEGER DEFAULT 0, update_date TEXT DEFAULT '', PRIMARY KEY (user_id, bizorg_id))"))

    main_mod._seed_internal_roles()
    from app.foundation import RoleStore

    rs = RoleStore(main_mod.engine)
    rs.ensure()
    rs.seed(["dengjl4430"])

    monkeypatch.setattr(main_mod, "_user_for_token", lambda tok: "alice" if tok == "inst-alice-tok" else None)
    monkeypatch.setattr(main_mod, "_is_admin", lambda u: u == "dengjl4430")
    monkeypatch.setattr(main_mod, "_check_enabled", lambda u: None)

    admin_cookie = main_mod.signer.dumps({"u": "dengjl4430"})

    chat_calls = []
    litellm_deployments = []

    class DummyResp:
        def __init__(self, status_code: int, body: dict | str):
            self.status_code = status_code
            self._body = body
            self.text = json.dumps(body, ensure_ascii=False) if isinstance(body, dict) else str(body)

        def json(self):
            return self._body if isinstance(self._body, dict) else json.loads(self.text)

    def fake_request(method, url, headers=None, json=None, timeout=15):
        if url.endswith("/model/info"):
            return DummyResp(200, {"data": litellm_deployments})
        if url.endswith("/model/new"):
            litellm_deployments.append({"model_name": json["model_name"], "model_info": {"id": "m-1"}})
            return DummyResp(200, {"status": "success"})
        if url.endswith("/model/delete"):
            return DummyResp(200, {"status": "deleted"})
        return DummyResp(200, {})

    reject_reasoning_once = {"flag": False}

    def fake_post(url, headers=None, json=None, timeout=30):
        chat_calls.append(json)
        if reject_reasoning_once["flag"] and "reasoning_effort" in (json or {}):
            return DummyResp(400, {"error": "Unsupported param: reasoning_effort"})
        return DummyResp(200, {"choices": [{"message": {"content": "ok"}}]})

    async def fake_async_post(self, url, headers=None, json=None, timeout=None):
        return fake_post(url, headers=headers, json=json, timeout=timeout or 30)

    import httpx

    monkeypatch.setattr(httpx, "request", fake_request)
    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr(httpx.AsyncClient, "post", fake_async_post)

    tc = TestClient(main_mod.app)
    inst_headers = {"Authorization": "token inst-alice-tok"}

    # 1. JSON-RPC POST /services/platform/mcp 完整走通 3 个资料库 MCP 工具（验证无 is_admin TypeError）
    for idx, (tool_name, tool_args, expected_kw) in enumerate(
        [
            ("library_list_templates", {}, "doc-tpl-gongwen"),
            ("library_search_chunks", {"query": "行文"}, "GB/T 9704"),
            ("library_read_document", {"doc_id": "doc-tpl-guide"}, "公文版式规范"),
        ],
        start=1,
    ):
        mcp_r = tc.post(
            "/services/platform/mcp",
            headers=inst_headers,
            json={
                "jsonrpc": "2.0",
                "id": idx,
                "method": "tools/call",
                "params": {"name": tool_name, "arguments": tool_args},
            },
        )
        assert mcp_r.status_code == 200, mcp_r.text
        res_obj = mcp_r.json()["result"]
        assert res_obj["isError"] is False, res_obj
        assert expected_kw in res_obj["content"][0]["text"]

    # 2. 验证唯一模型网关 ops_set_tier -> ops_model_test（默认携带 reasoning_effort=minimal + 400 自动回退） -> ops_swap_backup
    tc.cookies.set("dsh-platform-session", admin_cookie)
    r_set = tc.post(
        "/services/platform/api/admin/model-tiers",
        json={"mapping": {"dsh-default": "doubao-seed-2-0-lite"}, "backup_pool": "qwen-plus-bak"},
    )
    assert r_set.status_code == 200, r_set.text
    assert r_set.json()["backup_pool"] == "qwen-plus-bak"

    r_probe = tc.get("/services/platform/api/admin/model-test/dsh-default")
    assert r_probe.status_code == 200
    assert r_probe.json()["ok"] is True
    assert chat_calls[-1]["reasoning_effort"] == "minimal"

    # 若上游模型不支持 reasoning_effort 返回 400，自动去掉该参数重试成功
    reject_reasoning_once["flag"] = True
    r_probe_fallback = tc.get("/services/platform/api/admin/model-test/dsh-default")
    assert r_probe_fallback.status_code == 200
    assert r_probe_fallback.json()["ok"] is True
    assert "reasoning_effort" not in chat_calls[-1]

    r_swap = tc.post("/services/platform/api/admin/model-swap", json={})
    assert r_swap.status_code == 200, r_swap.text
    assert r_swap.json()["primary_pool"] == "qwen-plus-bak"
    assert r_swap.json()["backup_pool"] == "doubao-seed-2-0-lite"


def test_toolkit_mcp_endpoints_and_builtin_general_skills(tmp_path, monkeypatch):
    """验证通用办公工具集 MCP (/services/platform/mcp-toolkit) 全部 4 个工具与新增通用技能/数字员工种子。"""
    import importlib

    db_file = tmp_path / "toolkit_mcp_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "http://127.0.0.1:8000")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "svc-tok-tk")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "tk-secret-key-for-unit-tests-32b!")

    import app.main as main_mod

    importlib.reload(main_mod)
    with main_mod.engine.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS seen_users (username TEXT PRIMARY KEY, source TEXT, last_seen TEXT)"))
    main_mod._seed_internal_roles()
    monkeypatch.setattr(main_mod, "_user_for_token", lambda tok: "alice" if tok == "inst-alice-tok" else None)

    # 核验 CatalogStore 默认种子包含 8 位数字员工、12 项通用技能与 2 个内置连接器
    all_items = {r["item"]: r for r in main_mod.catalog_store.list_all()}
    for expected_item in (
        "preset-doc-writer",
        "preset-ppt-expert",
        "preset-kb-advisor",
        "preset-data-analyst",
        "preset-meeting-sec",
        "preset-compliance-reviewer",
        "preset-tech-architect",
        "preset-portal-inspector",
        "skill-sgcc-gongwen",
        "skill-exec-pptx",
        "skill-excel-ledger",
        "skill-meeting-minutes",
        "skill-pdf-policy-diff",
        "skill-mermaid-diagram",
        "skill-contract-review",
        "skill-tech-proposal",
        "skill-weekly-briefing",
        "skill-emergency-drill",
        "skill-data-quality-audit",
        "skill-speech-summary",
        "mcp-office-toolkit",
        "mcp-enterprise-utils",
    ):
        assert expected_item in all_items, f"missing seeded item: {expected_item}"
        assert all_items[expected_item]["default_enabled"] is True

    tc = TestClient(main_mod.app)
    inst_h = {"Authorization": "token inst-alice-tok"}

    # Streamable-HTTP MCP 端点仅注册 POST，GET 必须返回 405 以防 MCP SDK 将其误判为 SSE 流无限重连
    assert tc.get("/services/platform/mcp-toolkit", headers=inst_h).status_code == 405
    assert tc.get("/services/platform/mcp-enterprise-utils", headers=inst_h).status_code == 405

    r_list = tc.post(
        "/services/platform/mcp-toolkit",
        headers=inst_h,
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
    )
    assert r_list.status_code == 200
    tool_names = {t["name"] for t in r_list.json()["result"]["tools"]}
    assert tool_names == {
        "workday_schedule_calc",
        "gongwen_compliance_check",
        "table_stats_digest",
        "text_diff_matrix",
        "rmb_amount_upper",
        "privacy_desensitize",
    }

    r_rmb = tc.post(
        "/services/platform/mcp-toolkit",
        headers=inst_h,
        json={"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "rmb_amount_upper", "arguments": {"amount": 123456.78, "tax_rate": 0.06}}},
    )
    assert r_rmb.status_code == 200 and not r_rmb.json()["result"]["isError"]
    assert "壹拾贰万叁仟肆佰伍拾陆元柒角捌分" in r_rmb.json()["result"]["content"][0]["text"]

    r_utils = tc.post(
        "/services/platform/mcp-enterprise-utils",
        headers=inst_h,
        json={"jsonrpc": "2.0", "id": 12, "method": "tools/call", "params": {"name": "work_item_code_gen", "arguments": {"prefix": "XT", "count": 3}}},
    )
    assert r_utils.status_code == 200 and not r_utils.json()["result"]["isError"]
    assert "XT-" in r_utils.json()["result"]["content"][0]["text"]

    calls = [
        (
            "workday_schedule_calc",
            {"start_date": "2026-11-26", "workdays": 10},
            "2026-12-10",
        ),
        (
            "gongwen_compliance_check",
            {
                "text": "关于开展迎峰度冬通信网巡检的通知\n渝电信通〔2026〕18号\n一、总体要求\n（一）压实责任\n1. 全面排查光缆隐患。\n2026年11月26日",
            },
            '"compliant": true',
        ),
        (
            "table_stats_digest",
            {
                "table_text": "部门,完成率,耗时\n技发部,98,12\n通信中心,92,15\n安监部,100,9",
            },
            '"row_count": 3',
        ),
        (
            "text_diff_matrix",
            {
                "old_text": "第一条 每周五17:00前报送周报。\n第二条 归档保存三年。",
                "new_text": "第一条 每周四17:00前报送周报。\n第二条 归档保存五年。\n第三条 新增AI质检环节。",
            },
            '"change_blocks":',
        ),
    ]
    for idx, (t_name, t_args, kw) in enumerate(calls, start=10):
        resp = tc.post(
            "/services/platform/mcp-toolkit",
            headers=inst_h,
            json={"jsonrpc": "2.0", "id": idx, "method": "tools/call", "params": {"name": t_name, "arguments": t_args}},
        )
        assert resp.status_code == 200, resp.text
        res = resp.json()["result"]
        assert res["isError"] is False, res
        assert kw in res["content"][0]["text"]


def test_library_recursive_folder_delete_atomic_version_and_corrupt_b64(v2_env):
    """验证文件夹递归软删无幽灵残留、base_version 原子乐观锁防并发覆盖，以及损坏 Base64 返回 400。"""
    client: TestClient = v2_env["client"]
    engine = v2_env["engine"]
    alice_h = {"x-test-user": "alice"}

    spaces = client.get("/api/library/spaces", headers=alice_h).json()["spaces"]
    personal_id = next(s["id"] for s in spaces if s["kind"] == "personal")

    # 1. 创建两层嵌套目录 + 子文档并触发最近浏览与分块索引
    f_root = client.post(
        "/api/library/docs",
        headers=alice_h,
        json={"space_id": personal_id, "is_folder": True, "title": "迎峰度冬归档根目录"},
    ).json()["doc"]
    f_sub = client.post(
        "/api/library/docs",
        headers=alice_h,
        json={"space_id": personal_id, "parent_id": f_root["id"], "is_folder": True, "title": "通信演练子目录"},
    ).json()["doc"]
    leaf = client.post(
        "/api/library/docs",
        headers=alice_h,
        json={
            "space_id": personal_id,
            "parent_id": f_sub["id"],
            "title": "骨干光缆割接应急预案",
            "ext": ".md",
            "content_text": "# 骨干光缆割接应急预案\n\n特种唯一检索词：QIANWEN_GHOST_CHECK_991。",
        },
    ).json()["doc"]

    # 打开浏览一次使其进入「最近」视图，并确认检索命中
    assert client.get(f"/api/library/docs/{leaf['id']}", headers=alice_h).status_code == 200
    hits_before = client.get("/api/library/search?q=QIANWEN_GHOST_CHECK_991", headers=alice_h).json()["hits"]
    assert any(h["doc_id"] == leaf["id"] for h in hits_before)

    # 删除顶层文件夹 f_root -> 子文件夹与叶子文档及分块索引必须全部级联清理
    r_del = client.delete(f"/api/library/docs/{f_root['id']}", headers=alice_h)
    assert r_del.status_code == 200

    assert client.get(f"/api/library/docs/{f_sub['id']}", headers=alice_h).status_code == 404
    assert client.get(f"/api/library/docs/{leaf['id']}", headers=alice_h).status_code == 404
    recent_ids = {d["id"] for d in client.get("/api/library/docs?view=recent", headers=alice_h).json()["docs"]}
    assert leaf["id"] not in recent_ids
    hits_after = client.get("/api/library/search?q=QIANWEN_GHOST_CHECK_991", headers=alice_h).json()["hits"]
    assert hits_after == []

    # 2. 原子乐观锁 base_version 冲突返回 409
    co_doc = client.post(
        "/api/library/docs",
        headers=alice_h,
        json={"space_id": personal_id, "title": "协同周报", "ext": ".md", "content_text": "v1 初始内容"},
    ).json()["doc"]
    r_ok = client.put(
        f"/api/library/docs/{co_doc['id']}",
        headers=alice_h,
        json={"title": "协同周报", "content_text": "v2 新内容", "base_version": 1},
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["doc"]["version_no"] == 2

    r_conflict = client.put(
        f"/api/library/docs/{co_doc['id']}",
        headers=alice_h,
        json={"title": "协同周报", "content_text": "基于旧版 v1 的过期覆盖", "base_version": 1},
    )
    assert r_conflict.status_code == 409
    assert "v2" in r_conflict.json()["error"]

    # 3. 损坏 Base64 在 preview / raw 返回清晰 400 而非 500
    bin_doc = client.post(
        f"/api/library/docs?space_id={personal_id}&title=corrupt.pdf",
        headers=alice_h,
        content=b"%PDF-1.4 sample",
    ).json()["doc"]
    with engine.begin() as c:
        c.execute(text("UPDATE library_docs SET blob_b64 = '!!!NOT_VALID_BASE64===' WHERE id = :id"), {"id": bin_doc["id"]})
    r_prev = client.get(f"/api/library/docs/{bin_doc['id']}/preview", headers=alice_h)
    assert r_prev.status_code == 400
    r_raw = client.get(f"/api/library/docs/{bin_doc['id']}/raw", headers=alice_h)
    assert r_raw.status_code == 400


def test_disabled_user_audit_retention_and_oauth_callback_block(v2_env, tmp_path, monkeypatch):
    """验证停用员工历史审计按部门子树仍可追溯，同时 ACL 排除停用账号且 oauth_callback 拦截已停用员工登录。"""
    from app.catalog import org_subtree_usernames

    client: TestClient = v2_env["client"]
    engine = v2_env["engine"]
    audit = v2_env["audit"]
    isc = IscSyncStore(engine)
    adm_h = {"x-test-user": "admin"}

    # 先录入在职员工 charlie 及其审计轨迹，再将其在 ISC 中停用 (USER_STATUS="0")
    isc.apply(
        "syncUser",
        [{"USER_ID": "u_charlie", "LOGIN_NAME": "charlie", "REAL_NAME": "赵工(运检班)", "USER_STATUS": "1", "BIZORG_ID": "t_yj"}],
    )
    audit.record(
        "charlie",
        "user_input",
        "离岗前历史操作留痕",
        {"user_text": "离岗前历史操作留痕"},
        session_id="sess-charlie-hist",
        preset_id="standard",
        turn=1,
    )
    isc.apply(
        "syncUser",
        [{"USER_ID": "u_charlie", "LOGIN_NAME": "charlie", "REAL_NAME": "赵工(运检班)", "USER_STATUS": "0", "BIZORG_ID": "t_yj"}],
    )

    active_names = org_subtree_usernames(engine, "d_xt", include_disabled=False)
    all_hist_names = org_subtree_usernames(engine, "d_xt", include_disabled=True)
    assert "charlie" not in active_names
    assert "charlie" in all_hist_names

    # 按信通部 (d_xt) 子树筛查审计会话与原子事件，必须保留已停用员工 charlie 的历史记录
    sess_rows = client.get("/api/admin/audit/sessions?org_id=d_xt", headers=adm_h).json()["sessions"]
    assert any(s["session_id"] == "sess-charlie-hist" and s["actor"] == "charlie" for s in sess_rows)
    ev_rows = client.get("/api/admin/audit?org_id=d_xt&category=default", headers=adm_h).json()["events"]
    assert any(e["actor"] == "charlie" for e in ev_rows)

    # 验证 app.main:oauth_callback 拒绝已停用账号建立平台会话
    import importlib
    import httpx

    db_file = tmp_path / "oauth_disabled_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "http://127.0.0.1:8000")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "svc-tok-oauth")
    monkeypatch.setenv("DSH_IDP", "local")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "oauth-secret-key-for-unit-tests-32b!")

    import app.main as main_mod

    importlib.reload(main_mod)

    class DummyTokenResp:
        status_code = 200

        def json(self):
            return {"access_token": "tok-disabled-charlie"}

    monkeypatch.setattr(httpx, "post", lambda *a, **kw: DummyTokenResp())
    monkeypatch.setattr(main_mod, "_user_for_token", lambda tok: "charlie")
    monkeypatch.setattr(main_mod, "_users_directory", lambda: {"charlie": False})

    tc = TestClient(main_mod.app)
    # 缺失 OAUTH_STATE_COOKIE 直接访问 oauth_callback 必须返回 400 而非 500 TypeError
    cb_missing_cookie = tc.get("/services/platform/oauth_callback?code=c1&state=st-123", follow_redirects=False)
    assert cb_missing_cookie.status_code == 400
    assert cb_missing_cookie.json()["error"] == "bad oauth state"

    state_cookie = main_mod.signer.dumps({"s": "st-123", "next": "/"})
    tc.cookies.set(main_mod.OAUTH_STATE_COOKIE, state_cookie)
    cb_resp = tc.get("/services/platform/oauth_callback?code=c1&state=st-123", follow_redirects=False)
    assert cb_resp.status_code == 403
    assert cb_resp.json()["error"] == "account disabled"
    assert main_mod.SESSION_COOKIE not in cb_resp.cookies


def test_phase1_security_hardening_contracts(v2_env, monkeypatch):
    """验证 Phase-1 安全加固契约：
    1) /plugin-index.json 未登录返回 401，浏览器/服务令牌认证返回 200；
    2) 管理端点（含 /api/admin/roles、/api/admin/audit*、/api/admin/catalog、/api/admin/egress-whitelist）严禁管理员实例令牌（source=instance）调用；
    3) 资料库 /raw 下载强制携带 nosniff + CSP，且 .html/.svg 即使带 ?inline=1 也强制转为 attachment 下载；
    4) 工坊远程 MCP headers 在浏览器通道与 /ops 巡检脱敏为 ******、回写保留原密钥、实例履约通道下发真实值、打包发布剥离明文密钥；
    5) 审核流去重、无组织归属申请 400 拦截、Verdaccio 不可达严格 502 Fail-Loud、封禁同步下架已发布能力；
    6) 团队空间协作者管理仅限创建者或平台管理员，且部门空间自动前缀公司简称。
    """
    import httpx

    client: TestClient = v2_env["client"]
    alice_brw = {"x-test-user": "alice", "x-test-source": "browser"}
    alice_inst = {"x-test-user": "alice", "x-test-source": "instance"}
    bob_brw = {"x-test-user": "bob", "x-test-source": "browser"}
    adm_brw = {"x-test-user": "admin", "x-test-source": "browser"}
    adm_inst = {"x-test-user": "admin", "x-test-source": "instance"}

    # 1. /plugin-index.json 未认证必须 401，浏览器/服务令牌认证 200
    assert client.get("/plugin-index.json").status_code == 401
    assert client.get("/plugin-index.json", headers={"Authorization": "token wrong-tok"}).status_code == 401
    assert client.get("/plugin-index.json", headers=alice_brw).status_code == 200
    assert client.get("/plugin-index.json", headers={"Authorization": "token svc-secret"}).status_code == 200

    # 2. 管理员的实例令牌（source=instance）严禁调用任何 /api/admin/* 治理接口
    for adm_path in (
        "/api/admin/roles",
        "/api/admin/services",
        "/api/admin/audit",
        "/api/admin/audit/sessions",
        "/api/admin/catalog",
        "/api/admin/egress-whitelist",
    ):
        assert client.get(adm_path, headers=adm_inst).status_code == 403, f"instance token must be blocked on {adm_path}"
    assert client.get("/api/admin/roles", headers=adm_brw).status_code == 200

    # 3. 资料库 /raw 下载防反射型/存储型 XSS：.html/.svg 强制 attachment + nosniff + CSP，.pdf 允许 inline
    r_html_doc = client.post(
        "/api/library/docs",
        json={
            "space_id": "sp-personal-alice",
            "title": "xss-poc.html",
            "ext": ".html",
            "content_text": "<script>alert(document.cookie)</script>",
        },
        headers=alice_brw,
    )
    assert r_html_doc.status_code == 200
    html_doc_id = r_html_doc.json()["doc"]["id"]
    raw_html = client.get(f"/api/library/docs/{html_doc_id}/raw?inline=1", headers=alice_brw)
    assert raw_html.status_code == 200
    assert raw_html.headers.get("x-content-type-options") == "nosniff"
    assert "sandbox" in (raw_html.headers.get("content-security-policy") or "")
    assert raw_html.headers.get("content-disposition", "").startswith("attachment;")
    assert raw_html.headers.get("content-type", "").startswith("text/plain")

    r_pdf_doc = client.post(
        "/api/library/docs?space_id=sp-personal-alice&title=spec.pdf&ext=.pdf",
        content=b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF",
        headers={**alice_brw, "content-type": "application/pdf"},
    )
    assert r_pdf_doc.status_code == 200
    pdf_doc_id = r_pdf_doc.json()["doc"]["id"]
    raw_pdf = client.get(f"/api/library/docs/{pdf_doc_id}/raw?inline=1", headers=alice_brw)
    assert raw_pdf.status_code == 200
    assert raw_pdf.headers.get("content-disposition", "").startswith("inline;")
    assert raw_pdf.headers.get("x-content-type-options") == "nosniff"

    # 4. 工坊远程 MCP headers 掩码、保留原密钥、实例通道真实值与发布剥离密钥
    client.post(
        "/api/admin/egress-whitelist",
        json={"target": "10.66.77.88", "port": 9000, "protocol": "any", "description": "MCP 鉴权测试"},
        headers=adm_brw,
    )
    rules = client.get("/api/admin/egress-whitelist", headers=adm_brw).json()["rules"]
    assert any(r["host"] == "10.66.77.88" and r["protocol"] == "all" for r in rules)

    r_mcp = client.post(
        "/api/workshop/mcps",
        json={
            "slug": "sec-mcp",
            "title": "加密头测试 MCP",
            "url": "http://10.66.77.88:9000/mcp",
            "headers": {"Authorization": "Bearer RealSecretToken#999"},
        },
        headers=alice_brw,
    )
    assert r_mcp.status_code == 200
    mcp_ws_id = r_mcp.json()["item"]["id"]
    assert r_mcp.json()["item"]["spec"]["headers"]["Authorization"] == "******"

    # 浏览器端与管理员巡检端均只见掩码 ******
    brw_ws = client.get("/api/workshop/items", headers=alice_brw).json()["items"]
    assert next(x for x in brw_ws if x["id"] == mcp_ws_id)["spec"]["headers"]["Authorization"] == "******"
    adm_ws = client.get("/api/admin/workshop-items", headers=adm_brw).json()["items"]
    assert next(x for x in adm_ws if x["id"] == mcp_ws_id)["spec"]["headers"]["Authorization"] == "******"

    # 前端编辑保存时回传 ****** 自动保留原真实密钥
    r_mcp_upd = client.post(
        "/api/workshop/mcps",
        json={
            "slug": "sec-mcp",
            "title": "加密头测试 MCP（改名）",
            "url": "http://10.66.77.88:9000/mcp",
            "headers": {"Authorization": "******"},
        },
        headers=alice_brw,
    )
    assert r_mcp_upd.status_code == 200
    inst_ws = client.get("/api/workshop/items", headers=alice_inst).json()["items"]
    assert next(x for x in inst_ws if x["id"] == mcp_ws_id)["spec"]["headers"]["Authorization"] == "Bearer RealSecretToken#999"

    # 5. 同一工坊项重复提交上架审核自动合并单号；Verdaccio 不可达时严格返回 502（零假放行）；封禁同步下架
    p1 = client.post("/api/workshop/publish-requests", json={"workshop_item_id": mcp_ws_id, "target_scope": "dept"}, headers=alice_brw)
    p2 = client.post("/api/workshop/publish-requests", json={"workshop_item_id": mcp_ws_id, "target_scope": "company", "note": "更新范围"}, headers=alice_brw)
    assert p1.status_code == 200 and p2.status_code == 200
    assert p1.json()["request"]["id"] == p2.json()["request"]["id"]
    req_id = p2.json()["request"]["id"]

    # 模拟 Verdaccio 连接失败 -> 严格 502 Fail-Loud
    def fail_put(*a, **kw):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(httpx, "put", fail_put)
    r_fail_pub = client.post(f"/api/admin/publish-requests/{req_id}/approve", json={}, headers=adm_brw)
    assert r_fail_pub.status_code == 502

    # Mock Verdaccio 成功后审批通过，验证打包 .tgz 内 MCP headers 已剥离明文密钥，且封禁后目录同步下架
    published_blobs: dict[str, dict] = {}

    class OkResp:
        def __init__(self, code: int, data: dict | None = None):
            self.status_code = code
            self._d = data or {}
            self.text = json.dumps(self._d)

        def json(self):
            return self._d

    monkeypatch.setattr(httpx, "get", lambda url, **kw: OkResp(404))
    monkeypatch.setattr(httpx, "put", lambda url, json=None, **kw: (published_blobs.__setitem__(url, json or {}), OkResp(201, {"ok": True}))[1])
    r_ok_pub = client.post(f"/api/admin/publish-requests/{req_id}/approve", json={}, headers=adm_brw)
    assert r_ok_pub.status_code == 200, r_ok_pub.text
    cat_pkg = r_ok_pub.json()["catalog_item"]["item"]
    assert "RealSecretToken#999" not in json.dumps(r_ok_pub.json())
    assert r_ok_pub.json()["catalog_item"]["spec"]["mcp"]["headers"]["Authorization"] == "${MCP_AUTH_TOKEN}"

    # 封禁源工坊项后，已上架到共享目录的条目同步移除
    assert v2_env["catalog"].get_item(cat_pkg) is not None
    client.post(f"/api/admin/workshop-items/{mcp_ws_id}/ban", json={"reason": "合规下线"}, headers=adm_brw)
    assert v2_env["catalog"].get_item(cat_pkg) is None

    # 无组织归属账号申请本部门上架且管理员未指定 org_ids 时返回 400（绝不回退为 public 全员公开）
    orphan_h = {"x-test-user": "orphan_u", "x-test-source": "browser"}
    r_orphan_sk = client.post(
        "/api/workshop/skills",
        json={"slug": "orphan-sk", "title": "无组织技能", "skill_md": "# test"},
        headers=orphan_h,
    )
    orphan_req = client.post(
        "/api/workshop/publish-requests",
        json={"workshop_item_id": r_orphan_sk.json()["item"]["id"], "target_scope": "dept"},
        headers=orphan_h,
    ).json()["request"]["id"]
    r_orphan_app = client.post(f"/api/admin/publish-requests/{orphan_req}/approve", json={}, headers=adm_brw)
    assert r_orphan_app.status_code == 400
    assert "组织" in r_orphan_app.json()["error"]

    # 6. 团队空间协作者仅限创建者或管理员变更（普通可编辑成员 bob 尝试拉人返回 403），且部门空间前缀公司名
    alice_spaces = client.get("/api/library/spaces", headers=alice_brw).json()["spaces"]
    dept_sp = next(s for s in alice_spaces if s["kind"] == "dept")
    assert dept_sp["name"] == "省电力公司 · 智能运检班"

    team_sp = client.post(
        "/api/library/spaces",
        json={"name": "跨部门联合攻关组", "members": [{"username": "bob", "role": "can_edit"}]},
        headers=alice_brw,
    ).json()["space"]
    assert client.post(
        f"/api/library/spaces/{team_sp['id']}/members",
        json={"username": "admin", "role": "view_only"},
        headers=bob_brw,
    ).status_code == 403
    assert client.delete(
        f"/api/library/spaces/{team_sp['id']}/members/alice",
        headers=bob_brw,
    ).status_code == 403
    assert client.post(
        f"/api/library/spaces/{team_sp['id']}/members",
        json={"username": "charlie", "role": "view_only"},
        headers=alice_brw,
    ).status_code == 200


def test_phase2_k3_k4_catalog_and_copy_contracts(v2_env, monkeypatch):
    """验证二期青衡规格：
    1) K3：公文与 PPT 母版库去单位化迁移、外部单位员工只读可见、管理员可写、POST /api/library/docs/{id}/copy 复制到我的资料；
    2) K4：.html / .htm 文档不返回内联 HTML 或源码预览（preview_mode=card_only），保留纯文本检索分块；
    3) 能力目录：内置数字员工单字头像（文/汇/问/数/会）与去单位化可选用母版提示词；新上传业务应用默认 orgs=[]；工坊省去 slug 自动生成与密钥头留空保持。
    """
    import httpx

    client = v2_env["client"]
    engine = v2_env["engine"]
    library = v2_env["library"]
    catalog = v2_env["catalog"]
    audit = v2_env["audit"]

    adm_h = {"x-test-user": "admin", "x-test-source": "browser"}
    ext_h = {"x-test-user": "chengxiao", "x-test-source": "browser"}

    # 模拟旧库残留带「国网信通」字样的母版空间与 v1 母版文档，验证 seed_company_templates 幂等原地升级
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE library_spaces SET name = '公司标准公文与 PPT 母版库'"
                " WHERE id = 'sp-company-templates'"
            )
        )
        conn.execute(
            text(
                "UPDATE library_docs SET title = '国网信通公司标准公文母版（GB-T-9704）.docx'"
                " WHERE id = 'doc-tpl-gongwen' AND version_no = 1"
            )
        )
    library.seed_company_templates()

    # 外部单位账号 chengxiao 同样可读「公文与 PPT 母版库」（can_edit=False），仅管理员 can_edit=True
    ext_spaces = client.get("/api/library/spaces", headers=ext_h).json()["spaces"]
    adm_spaces = client.get("/api/library/spaces", headers=adm_h).json()["spaces"]
    ext_tpl = next(s for s in ext_spaces if s["id"] == "sp-company-templates")
    adm_tpl = next(s for s in adm_spaces if s["id"] == "sp-company-templates")
    assert ext_tpl["name"] == "公文与 PPT 母版库"
    assert ext_tpl["can_edit"] is False
    assert adm_tpl["can_edit"] is True

    tpl_docs = client.get("/api/library/docs?space_id=sp-company-templates", headers=ext_h).json()["docs"]
    titles = {d["id"]: d["title"] for d in tpl_docs}
    assert titles["doc-tpl-gongwen"] == "标准公文母版（GB-T-9704）.docx"
    assert titles["doc-tpl-ppt"] == "专项工作汇报母版.pptx"
    for t in titles.values():
        assert "国网" not in t and "信通" not in t

    # POST /api/library/docs/{id}/copy：复制到个人「我的资料」生成可编辑 v1 副本并写审计日志
    r_copy = client.post("/api/library/docs/doc-tpl-gongwen/copy", json={}, headers=ext_h)
    assert r_copy.status_code == 200, r_copy.text
    copied_doc = r_copy.json()["doc"]
    assert copied_doc["space_id"] == "sp-personal-chengxiao"
    assert copied_doc["can_edit"] is True
    assert copied_doc["version_no"] == 1
    assert copied_doc["size_bytes"] > 1000
    assert any(
        ev["action"] == "library_doc_copy" and ev["actor"] == "chengxiao"
        for ev in audit.list(20)
    )

    # K4：上传 .html 文档，preview_mode 为 card_only 且不渲染 HTML/源码墙，但全文分块检索可命中提取文本
    html_raw = "<html><head><script>alert(1)</script></head><body><h1>季度巡检简报</h1><p>核心路由器运行平稳无告警。</p></body></html>".encode("utf-8")
    r_html = client.post(
        "/api/library/docs?space_id=sp-personal-chengxiao&title=%E5%B7%A1%E6%A3%80%E7%AE%80%E6%8A%A5.html",
        content=html_raw,
        headers={**ext_h, "Content-Type": "text/html"},
    )
    assert r_html.status_code == 200, r_html.text
    hdoc = r_html.json()["doc"]
    assert hdoc["preview_mode"] == "card_only"
    assert hdoc.get("preview_html", "") == ""
    assert "<script>" not in hdoc["content_text"]
    assert "核心路由器运行平稳无告警" in hdoc["content_text"]

    r_hprev = client.get(f"/api/library/docs/{hdoc['id']}/preview", headers=ext_h)
    assert r_hprev.status_code == 200
    assert r_hprev.json() == {"preview_mode": "card_only", "preview_html": ""}

    r_search = client.get("/api/library/search?q=核心路由器运行平稳", headers=ext_h)
    assert r_search.status_code == 200
    assert any(h["doc_id"] == hdoc["id"] for h in r_search.json()["hits"])

    # 内置数字员工：独立单字头像（文/汇/问/数/会）、可选用母版提示词且零「国网信通」与底层库名
    expected_glyphs = {
        "preset-doc-writer": "文",
        "preset-ppt-expert": "汇",
        "preset-kb-advisor": "问",
        "preset-data-analyst": "数",
        "preset-meeting-sec": "会",
    }
    for item_key, expected_char in expected_glyphs.items():
        row = catalog.get_item(item_key)
        assert row is not None
        assert row["spec"]["preset"]["avatarChar"] == expected_char
        assert "python-pptx" not in row["description"]
        assert "MCP" not in row["description"]
        assert "国网信通" not in row["spec"]["systemPrompt"]

    # 新上传业务应用默认 visibility_mode="orgs", org_ids=[]（未经管理员显式授权前任何员工不可见）
    monkeypatch.setattr(httpx, "get", lambda *a, **k: type("R", (), {"status_code": 404, "json": lambda self: {}})())
    monkeypatch.setattr(httpx, "put", lambda *a, **k: type("R", (), {"status_code": 201, "json": lambda self: {"ok": True}, "text": "{}"})())
    new_app_tgz = _make_tgz(
        {
            "name": "dsh-web-knowledge",
            "version": "0.1.0",
            "description": "制度知识问答应用",
            "dsh": {"kind": "plugin", "appKind": "business-app", "title": "知识门户"},
        }
    )
    r_new_app = client.post("/api/admin/catalog", content=new_app_tgz, headers=adm_h)
    assert r_new_app.status_code == 200, r_new_app.text
    assert r_new_app.json()["item"]["visibility_mode"] == "orgs"
    assert r_new_app.json()["item"]["org_ids"] == []
    alice_inst_items = client.get(
        "/api/instance/market",
        headers={"x-test-user": "alice", "x-test-source": "instance"},
    ).json()["items"]
    assert all(x["item"] != "dsh-web-knowledge" for x in alice_inst_items)

    # 工坊省去 slug 时后端自动生成合法 slug，且连接器密钥头留空不覆盖原密文
    client.post(
        "/api/admin/egress-whitelist",
        json={"target": "10.77.0.0/16", "port": 9000, "description": "工坊自动标识测试"},
        headers=adm_h,
    )
    r_auto_emp = client.post(
        "/api/workshop/presets",
        json={"title": "班组日报整理员", "systemPrompt": "按条整理每日巡检简报。"},
        headers=ext_h,
    )
    assert r_auto_emp.status_code == 200, r_auto_emp.text
    assert r_auto_emp.json()["item"]["slug"].startswith("emp-")

    r_auto_mcp = client.post(
        "/api/workshop/mcps",
        json={
            "title": "台账连接器",
            "url": "http://10.77.1.5:9000/mcp",
            "headers": {"Authorization": "Bearer TopSecretValue123"},
        },
        headers=ext_h,
    )
    assert r_auto_mcp.status_code == 200, r_auto_mcp.text
    mcp_item = r_auto_mcp.json()["item"]
    assert mcp_item["spec"]["headers"]["Authorization"] == "******"

    # 编辑连接器时按 id 提交且留空 header value -> 保留已存密钥
    r_edit_mcp = client.post(
        "/api/workshop/mcps",
        json={
            "id": mcp_item["id"],
            "title": "台账连接器（更新说明）",
            "description": "保留原密钥",
            "url": "http://10.77.1.5:9000/mcp",
            "headers": {"Authorization": ""},
        },
        headers=ext_h,
    )
    assert r_edit_mcp.status_code == 200, r_edit_mcp.text
    raw_stored = catalog.get_workshop_item(mcp_item["id"])
    assert raw_stored["spec"]["headers"]["Authorization"] == "Bearer TopSecretValue123"


def test_phase2_ops_ui_quotas_and_token_hygiene(tmp_path, monkeypatch):
    """验证模块化 /ops 静态资源门禁、实例空闲回收 >=60s 校验与容器启动脚本 JUPYTERHUB_API_TOKEN 剥离。"""
    import importlib
    from pathlib import Path

    db_file = tmp_path / "phase2_ops_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "http://127.0.0.1:8000")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "svc-tok-p2")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "p2-secret-key-for-unit-tests-32b!")
    monkeypatch.setenv("DSH_PLATFORM_ADMINS", "admin")

    import app.main as main_mod

    importlib.reload(main_mod)
    with main_mod.engine.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS seen_users (username TEXT PRIMARY KEY, source TEXT, last_seen TEXT)"))
    main_mod._seed_internal_roles()
    monkeypatch.setattr(main_mod, "_check_enabled", lambda u: None)

    admin_cookie = main_mod.signer.dumps({"u": "admin"})
    alice_cookie = main_mod.signer.dumps({"u": "alice"})

    tc = TestClient(main_mod.app)

    # 1. qingheng.css 允许未登录等待页加载，但 /ops-assets/core.js 仅限管理员浏览器会话读取
    r_css = tc.get("/services/platform/ops-assets/qingheng.css")
    assert r_css.status_code == 200
    assert "--q-brand" in r_css.text

    assert tc.get("/services/platform/ops-assets/core.js").status_code == 401
    tc.cookies.set("dsh-platform-session", alice_cookie)
    assert tc.get("/services/platform/ops-assets/core.js").status_code == 403

    tc.cookies.set("dsh-platform-session", admin_cookie)
    r_ops = tc.get("/services/platform/ops")
    assert r_ops.status_code == 200
    assert "no-store" in (r_ops.headers.get("cache-control") or "")
    assert "ops-assets/core.js" in r_ops.text
    assert tc.get("/services/platform/ops-assets/core.js").status_code == 200
    assert tc.get("/services/platform/ops-assets/panels/models.js").status_code == 200
    assert tc.get("/services/platform/ops-assets/../main.py").status_code == 404

    # 2. 空闲回收时长低于 60 秒必须返回 400 中文人话提示（error 字段保持字符串向后兼容）
    r_bad_q = tc.post(
        "/services/platform/api/admin/runtime-quotas",
        json={"idle_timeout_seconds": 45},
    )
    assert r_bad_q.status_code == 400
    assert isinstance(r_bad_q.json()["error"], str)
    assert "60 秒" in r_bad_q.json()["error"]

    r_ok_q = tc.post(
        "/services/platform/api/admin/runtime-quotas",
        json={"idle_timeout_seconds": 600},
    )
    assert r_ok_q.status_code == 200
    assert r_ok_q.json()["quotas"]["idle_timeout_minutes"] == 10

    # 3. 核验 start.sh 与宿主单点令牌模块 host-token.mjs 卫生：dsh web 以 env -u JUPYTERHUB_API_TOKEN 启动
    repo_root = Path(__file__).resolve().parents[2]
    start_sh = (repo_root / "deploy/instance/start.sh").read_text(encoding="utf-8")
    assert "env -u JUPYTERHUB_API_TOKEN dsh web" in start_sh
    assert "chmod 0600 \"$_HOST_HUB_TOK_FILE\"" in start_sh
    assert "exec jupyter standaloneproxy" in start_sh

    host_tok_src = (repo_root / "deploy/instance/host-token.mjs").read_text(encoding="utf-8")
    assert "dsh.hostHubToken" in host_tok_src
    assert "unlinkSync" in host_tok_src

    act_src = (repo_root / "deploy/instance/dsh-web-activity.mjs").read_text(encoding="utf-8")
    assert "dsh.hostHubToken" in act_src
    assert "unlinkSync" in act_src

    for rel in (
        "deploy/instance/dsh-web-mcp.mjs",
        "deploy/instance/dsh-web-workspace.mjs",
        "deploy/instance/audit-watch.mjs",
        "deploy/instance/plugins/dsh-web-library/host.js",
        "deploy/instance/plugins/dsh-web-market/host.js",
        "deploy/instance/plugins/dsh-web-sample/host.js",
    ):
        src = (repo_root / rel).read_text(encoding="utf-8")
        assert "host-token.mjs" in src, f"missing host-token.mjs import in {rel}"
        assert "readHostHubToken" in src, f"missing readHostHubToken call in {rel}"


def test_contract_audit_regressions(v2_env):
    """回归验证全量契约审计修复项：
    1) /api/admin/audit 与 /api/admin/audit/sessions 支持 ?action= 精确筛选；
    2) 工坊 .zip 技能上传后再编辑 skill_md 时，保留原压缩包内的附属脚本文件；
    3) 前端 VaultSection.jsx 使用 PUT /api/me/vault/isc，AccountSection.jsx 读取 me.is_admin。
    """
    import base64
    import io
    import zipfile
    from pathlib import Path

    client: TestClient = v2_env["client"]
    audit = v2_env["audit"]
    alice_brw = {"x-test-user": "alice", "x-test-source": "browser"}
    adm_brw = {"x-test-user": "admin", "x-test-source": "browser"}

    # 1. 行为审计 ?action= 过滤
    audit.record("alice", "user_input", "sess-act-1", {"user_text": "帮我查台账"}, session_id="sess-act-1")
    audit.record("alice", "command", "ls -la", {"command": "ls -la"}, session_id="sess-act-2")

    evs_cmd = client.get("/api/admin/audit?action=command", headers=adm_brw).json()["events"]
    assert len(evs_cmd) >= 1
    assert all(e["action"] == "command" for e in evs_cmd)

    sess_cmd = client.get("/api/admin/audit/sessions?action=command", headers=adm_brw).json()["sessions"]
    sess_ids = {s["session_id"] for s in sess_cmd}
    assert "sess-act-2" in sess_ids
    assert "sess-act-1" not in sess_ids

    # 2. 工坊 .zip 技能二次编辑正文不丢失附属脚本文件
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.writestr("SKILL.md", "---\nname: zip-demo\ndescription: demo\n---\n# 初始版本")
        zf.writestr("scripts/helper.py", "print('ok')\n")
    b64 = base64.b64encode(zbuf.getvalue()).decode("ascii")

    r_up = client.post(
        "/api/workshop/skills",
        headers=alice_brw,
        json={"title": "压缩技能包", "archive_b64": b64, "filename": "zip-demo.zip"},
    )
    assert r_up.status_code == 200
    saved1 = r_up.json()["item"]
    assert len(saved1["spec"]["files"]) == 1

    r_edit = client.post(
        "/api/workshop/skills",
        headers=alice_brw,
        json={
            "id": saved1["id"],
            "slug": saved1["slug"],
            "title": "压缩技能包",
            "skill_md": "---\nname: zip-demo\ndescription: demo\n---\n# 二次编辑版本",
        },
    )
    assert r_edit.status_code == 200
    saved2 = r_edit.json()["item"]
    assert "二次编辑版本" in saved2["spec"]["skill_md"]
    assert len(saved2["spec"]["files"]) == 1
    assert saved2["spec"]["files"][0]["path"] == "scripts/helper.py"

    # 3. 静态核对前端关键契约
    repo_root = Path(__file__).resolve().parents[2]
    vault_jsx = (repo_root / "deploy/instance/plugins/dsh-web-nav/src/VaultSection.jsx").read_text(encoding="utf-8")
    acct_jsx = (repo_root / "deploy/instance/plugins/dsh-web-nav/src/AccountSection.jsx").read_text(encoding="utf-8")
    assert "method: 'PUT'" in vault_jsx
    assert "me.is_admin" in acct_jsx


def test_adr_0005_onlyoffice_dual_egress_and_visual_ops(v2_env):
    """验证 ADR 0005 核心能力：
    1) 联网访问控制双模切换（默认 open 放行外部网页、拦截 deny 黑名单；切换 whitelist 仅放行已登记根域/子域）；
    2) 资料库新建空白 .docx/.xlsx/.pptx 及 OnlyOffice JWT 配置签名、空间汇总接口；
    3) 管理后台网页可视化新建官方数字员工与技能（POST /api/admin/catalog/visual）。
    """
    client: TestClient = v2_env["client"]
    egress = v2_env["egress"]
    alice_brw = {"x-test-user": "alice", "x-test-source": "browser"}
    adm_brw = {"x-test-user": "admin", "x-test-source": "browser"}

    # 1. 默认 open 模式：百度直接允许，云元数据 169.254.169.254 永远阻断，黑名单规则实时拦截
    assert egress.get_mode() == "open"
    ok_bd, _ = egress.is_url_allowed("https://www.baidu.com/s?wd=google")
    assert ok_bd is True
    ok_meta, _ = egress.is_url_allowed("http://169.254.169.254/latest/meta-data/")
    assert ok_meta is False

    r_deny = client.post(
        "/api/admin/egress-whitelist",
        headers=adm_brw,
        json={"target": "bad.example.com", "rule_type": "deny", "description": "测试黑名单"},
    )
    assert r_deny.status_code == 200
    ok_denied, _ = egress.is_url_allowed("https://sub.bad.example.com/path")
    assert ok_denied is False

    # 切换为严格白名单模式后，未登记域名拦截，登记根域 baidu.com 后自动放行 www.baidu.com
    r_mode = client.put("/api/admin/egress-mode", headers=adm_brw, json={"mode": "whitelist"})
    assert r_mode.status_code == 200
    assert egress.get_mode() == "whitelist"
    assert egress.is_url_allowed("https://www.baidu.com")[0] is False
    client.post(
        "/api/admin/egress-whitelist",
        headers=adm_brw,
        json={"target": "baidu.com", "rule_type": "allow", "description": "百度搜索"},
    )
    assert egress.is_url_allowed("https://www.baidu.com/s?wd=test")[0] is True
    client.put("/api/admin/egress-mode", headers=adm_brw, json={"mode": "open"})

    # 2. 资料库新建空白 .docx 并签发 OnlyOffice 配置令牌 + 空间治理汇总
    spaces = client.get("/api/library/spaces", headers=alice_brw).json()["spaces"]
    personal_sp = next(s for s in spaces if s["kind"] == "personal")
    r_docx = client.post(
        "/api/library/docs",
        headers=alice_brw,
        json={"space_id": personal_sp["id"], "title": "在线协同公文测试", "ext": ".docx"},
    )
    assert r_docx.status_code in (200, 201)
    doc_id = r_docx.json()["doc"]["id"]

    r_oo = client.get(f"/api/library/docs/{doc_id}/onlyoffice-config", headers=alice_brw)
    assert r_oo.status_code == 200
    oo_data = r_oo.json()
    assert oo_data["config"]["documentType"] == "word"
    assert oo_data["config"]["editorConfig"]["mode"] == "edit"
    assert oo_data["config"].get("token")

    r_sum = client.get("/api/admin/library/spaces-summary", headers=adm_brw)
    assert r_sum.status_code == 200
    assert len(r_sum.json()["spaces"]) >= 1

    # 3. 管理员可视化新建官方数字员工
    r_vis = client.post(
        "/api/admin/catalog/visual",
        headers=adm_brw,
        json={
            "category": "preset",
            "title": "安全通报核查专员",
            "avatarChar": "安",
            "roleTitle": "安全监察 · 隐患汇总",
            "description": "汇总各部门安全检查隐患并生成整改通知",
            "systemPrompt": "你是安全通报核查专员，按标准列出问题、责任部门与整改期限。",
            "skills": ["office-docx"],
            "visibility_mode": "public",
            "default_enabled": True,
        },
    )
    assert r_vis.status_code == 200
    assert r_vis.json()["item"]["category"] == "preset"

    # 4. 在线多文件脚本技能保存（/api/workshop/skills inline files）与管理后台 .zip 复合技能包上传
    import base64 as _b64
    import io as _io
    import zipfile as _zf

    inline_py = _b64.b64encode(b"print('hello sandbox')\n").decode("ascii")
    r_inline_sk = client.post(
        "/api/workshop/skills",
        headers=alice_brw,
        json={
            "title": "在线编写脚本技能",
            "description": "自带 Python 数据核查脚本",
            "skill_md": "# 步骤\n1. 执行 scripts/check.py",
            "files": [{"path": "scripts/check.py", "content_b64": inline_py}],
        },
    )
    assert r_inline_sk.status_code == 200
    assert r_inline_sk.json()["item"]["spec"]["files"] == [
        {"path": "scripts/check.py", "content_b64": inline_py}
    ]

    adm_zbuf = _io.BytesIO()
    with _zf.ZipFile(adm_zbuf, "w") as az:
        az.writestr("SKILL.md", "---\nname: adm-zip-sk\ndescription: 官方脚本技能\n---\n# 官方巡检步骤")
        az.writestr("scripts/inspect_portal.py", "print('portal ok')\n")
    adm_zb64 = _b64.b64encode(adm_zbuf.getvalue()).decode("ascii")
    r_adm_sk = client.post(
        "/api/admin/catalog/visual",
        headers=adm_brw,
        json={
            "category": "skill",
            "title": "门户网页自动巡检技能",
            "description": "官方复合脚本技能包",
            "archive_b64": adm_zb64,
            "filename": "portal-inspector.zip",
            "visibility_mode": "public",
            "default_enabled": True,
        },
    )
    assert r_adm_sk.status_code == 200, r_adm_sk.text
    adm_saved_sk = r_adm_sk.json()["item"]
    assert adm_saved_sk["category"] == "skill"
    assert len(adm_saved_sk["spec"]["files"]) == 1
    assert adm_saved_sk["spec"]["files"][0]["path"] == "scripts/inspect_portal.py"


def test_fullstack_all_in_one_tgz_deploy_gateway_acl_and_cleanup(v2_env, monkeypatch):
    """验证单个 .tgz 全栈独立业务系统一键上线闭环：
    1) 自动剥离 package/service/* 后端源码（Verdaccio 前端包不含后端代码）；
    2) 自动调用 guardian /apps/deploy、签发平台服务令牌、探活 /healthz 并写入 managedService；
    3) /apps/<service_name>/* 动态网关自动验签、拦截实例写操作(403)、拦截未授权部门(403)、防伪造 X-DSH-User 头并转发；
    4) DELETE /api/admin/catalog/{item} 自动吊销服务注册并调用 guardian /apps/remove 回收容器。
    """
    import base64
    import io
    import tarfile
    import httpx

    client: TestClient = v2_env["client"]
    adm_brw = {"x-test-user": "admin", "x-test-source": "browser"}
    alice_brw = {"x-test-user": "alice", "x-test-source": "browser"}
    alice_inst = {"x-test-user": "alice", "x-test-source": "instance"}
    ext_brw = {"x-test-user": "chengxiao", "x-test-source": "browser"}

    tgz_buf = io.BytesIO()
    with tarfile.open(fileobj=tgz_buf, mode="w:gz") as tf:
        pkg_b = json.dumps({
            "name": "dsh-web-equip-ledger",
            "version": "1.0.0",
            "dsh": {
                "kind": "plugin",
                "appKind": "business-app",
                "title": "设备借用",
                "backend": {"serviceName": "equip-ledger", "port": 8000},
            },
        }).encode("utf-8")
        for arc, raw in [
            ("package/package.json", pkg_b),
            ("package/lib/client.js", b"window.__ModuleLoader__ = 1;"),
            ("package/service/app.py", b"from fastapi import FastAPI\napp = FastAPI()\n"),
        ]:
            ti = tarfile.TarInfo(arc)
            ti.size = len(raw)
            tf.addfile(ti, io.BytesIO(raw))

    guardian_calls: list[tuple[str, dict]] = []
    verdaccio_payloads: list[dict] = []
    forwarded_reqs: list[dict] = []

    class FakeResp:
        def __init__(self, status_code: int, data=None, content: bytes | None = None):
            self.status_code = status_code
            self._data = data if data is not None else {}
            self.content = content if content is not None else json.dumps(self._data).encode("utf-8")
            self.text = self.content.decode("utf-8", errors="replace")
            self.headers = {"content-type": "application/json"}

        def json(self):
            return self._data

    class FakeAsyncClient:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers=None, json=None, **kw):
            if "/apps/deploy" in url or "/apps/remove" in url:
                guardian_calls.append((url, json or {}))
                return FakeResp(200, {"ok": True})
            return FakeResp(200, {"key": "sk-vkey-equip"})

        async def get(self, url, **kw):
            if url.endswith("/healthz"):
                return FakeResp(200, {"ok": True})
            return FakeResp(200, {})

        async def request(self, method, url, headers=None, content=b"", **kw):
            forwarded_reqs.append({"method": method, "url": url, "headers": dict(headers or {})})
            return FakeResp(200, {"echo_user": (headers or {}).get("X-DSH-User"), "method": method})

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(httpx, "get", lambda url, **kw: FakeResp(404))
    monkeypatch.setattr(httpx, "put", lambda url, json=None, **kw: (verdaccio_payloads.append(json or {}), FakeResp(201, {"ok": True}))[1])

    r_pub = client.post("/api/admin/catalog", content=tgz_buf.getvalue(), headers=adm_brw)
    assert r_pub.status_code == 200, r_pub.text
    pub_item = r_pub.json()["item"]
    assert pub_item["spec"]["managedService"] == "equip-ledger"
    svc_names = {s["name"] for s in client.get("/api/admin/services", headers=adm_brw).json()["services"]}
    assert "equip-ledger" in svc_names
    assert any("/apps/deploy" in u and b["service_name"] == "equip-ledger" for u, b in guardian_calls)

    # 验证推入 Verdaccio 的前端 tarball 已彻底剥离 package/service/app.py
    att_b64 = next(iter(verdaccio_payloads[-1]["_attachments"].values()))["data"]
    with tarfile.open(fileobj=io.BytesIO(base64.b64decode(att_b64)), mode="r:gz") as fe_tf:
        fe_names = fe_tf.getnames()
    assert "package/lib/client.js" in fe_names
    assert all(not n.startswith("package/service") for n in fe_names)

    # 默认 org_ids=[] 未授权时任何员工访问网关均返回 403；授权 alice 所在部门 d_xt 后仅 alice 可访问，外单位 chengxiao 仍 403
    assert client.get("/apps/equip-ledger/api/records").status_code == 401
    assert client.get("/apps/equip-ledger/api/records", headers=alice_brw).status_code == 403

    client.patch(
        "/api/admin/catalog/dsh-web-equip-ledger",
        headers=adm_brw,
        json={"visibility_mode": "orgs", "org_ids": ["d_xt"]},
    )
    assert client.get("/apps/equip-ledger/api/records", headers=ext_brw).status_code == 403
    # 实例通道禁止写操作
    assert client.post("/apps/equip-ledger/api/records", headers=alice_inst, json={"x": 1}).status_code == 403

    # 伪造 X-DSH-User: admin 请求头必须被网关剥离并重写为真实登录用户 alice
    r_gw = client.post(
        "/apps/equip-ledger/api/records",
        headers={**alice_brw, "X-DSH-User": "admin"},
        json={"device_name": "红外测温仪"},
    )
    assert r_gw.status_code == 200
    assert r_gw.json()["echo_user"] == "alice"

    # 下架应用自动吊销服务注册并通知 guardian 清理容器
    r_del = client.delete("/api/admin/catalog/dsh-web-equip-ledger", headers=adm_brw)
    assert r_del.status_code == 200
    svc_names_after = {s["name"] for s in client.get("/api/admin/services", headers=adm_brw).json()["services"]}
    assert "equip-ledger" not in svc_names_after
    assert any("/apps/remove" in u and b["service_name"] == "equip-ledger" for u, b in guardian_calls)


def test_builtin_presets_hygiene_and_tgz_ops_hardening(v2_env, monkeypatch):
    """验证内置数字员工零底层路径泄漏、proxy_managed_app 未上架服务默认拒绝、一体包越界拦截与 /ops 前端防重契约。"""
    import io
    from pathlib import Path
    import sys
    import tarfile
    import httpx
    from app.catalog import BUILTIN_DIGITAL_EMPLOYEES, split_tgz_frontend_and_service

    # 1. 全部 8 位内置数字员工严禁出现 /home/dsh 等底层容器路径或生硬黑话
    assert len(BUILTIN_DIGITAL_EMPLOYEES) == 8
    for emp in BUILTIN_DIGITAL_EMPLOYEES:
        sp = emp["spec"]
        combined = "\n".join([
            emp.get("title", ""),
            emp.get("description", ""),
            sp.get("welcomePrompt", ""),
            sp.get("systemPrompt", ""),
            *sp.get("starterPrompts", []),
        ])
        assert "/home/dsh" not in combined, f"container path leaked in {emp['item']}"
        assert "System Prompt" not in combined

    # 2. split_tgz_frontend_and_service 拦截路径穿越、符号链接与非法端口
    bad_port_tgz = _make_tgz(
        {
            "name": "dsh-web-bad-port",
            "version": "1.0.0",
            "dsh": {"kind": "plugin", "appKind": "business-app", "backend": {"port": "not-a-port"}},
        },
        extra=[("package/service/app.py", b"x=1\n")],
    )
    with pytest.raises(ValueError, match="端口"):
        split_tgz_frontend_and_service(bad_port_tgz, "dsh-web-bad-port", {"backend": {"port": "not-a-port"}})

    sym_buf = io.BytesIO()
    with tarfile.open(fileobj=sym_buf, mode="w:gz") as tf:
        si = tarfile.TarInfo("package/service/evil_link")
        si.type = tarfile.SYMTYPE
        si.linkname = "/etc/passwd"
        tf.addfile(si)
    with pytest.raises(ValueError, match="符号链接"):
        split_tgz_frontend_and_service(sym_buf.getvalue(), "dsh-web-sym", {})

    # 3. guardian._deploy_app 端口容错与非法路径 400 校验
    import types

    repo_root = Path(__file__).resolve().parents[2]
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "hub-tok")
    monkeypatch.setitem(sys.modules, "docker", types.SimpleNamespace(from_env=lambda: None))
    sys.path.insert(0, str(repo_root / "deploy/hub"))
    try:
        import guardian as guardian_mod

        dummy_handler = guardian_mod.Handler.__new__(guardian_mod.Handler)
        code_port, obj_port = dummy_handler._deploy_app({"service_name": "demo-svc", "port": "bad"})
        assert code_port == 400 and "port" in obj_port["error"]

        evil_tar_b64 = base64.b64encode(sym_buf.getvalue()).decode("ascii")
        code_sym, obj_sym = dummy_handler._deploy_app(
            {"service_name": "demo-svc", "port": 8000, "service_tar_b64": evil_tar_b64}
        )
        assert code_sym == 400 and "非法" in obj_sym["error"]
    finally:
        sys.path.pop(0)

    # 4. proxy_managed_app 对仅在 platform_services 登记但未在 catalog(category='app') 上架的服务执行默认拒绝（404）
    client: TestClient = v2_env["client"]
    adm_brw = {"x-test-user": "admin", "x-test-source": "browser"}
    alice_brw = {"x-test-user": "alice", "x-test-source": "browser"}
    r_svc = client.post(
        "/api/admin/services",
        headers=adm_brw,
        json={"name": "internal-only-svc", "url": "http://internal-only:8100"},
    )
    assert r_svc.status_code == 200
    assert client.get("/apps/internal-only-svc/api/ping", headers=alice_brw).status_code == 404

    # 5. /ops 前端关键加固契约静态核验 + 一句话智能生成配置 reasoning_effort=minimal / 400 回退 / ReadTimeout 类名兜底单测
    ops_dir = repo_root / "deploy/platform/app/ops_ui"
    core_js = (ops_dir / "core.js").read_text(encoding="utf-8")
    sec_js = (ops_dir / "panels/security.js").read_text(encoding="utf-8")
    know_js = (ops_dir / "panels/knowledge.js").read_text(encoding="utf-8")
    users_js = (ops_dir / "panels/users.js").read_text(encoding="utf-8")
    cat_js = (ops_dir / "panels/catalog.js").read_text(encoding="utf-8")
    assert "q-scrim--modal" in core_js
    assert "switchSeq" in core_js
    assert "networkError: true" in core_js
    assert "stillExists" in cat_js
    assert "api('/admin/egress-mode')" not in sec_js
    assert "method: 'PUT'" in sec_js
    assert "rawData.api_js" in know_js
    assert "/services/onlyoffice/web-apps/apps/api/documents/api.js" in know_js
    assert "/idp/directory" not in users_js

    draft_payloads: list[dict] = []
    draft_mode = {"state": "reject_once"}

    class FakeDraftClient:
        def __init__(self, *a, **kw):
            self.timeout = kw.get("timeout")

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers=None, json=None, **kw):
            draft_payloads.append(dict(json or {}))
            if draft_mode["state"] == "timeout":
                raise httpx.ReadTimeout("")
            if draft_mode["state"] == "reject_once" and "reasoning_effort" in (json or {}):
                return type("R", (), {"status_code": 400, "text": "Unsupported parameter: reasoning_effort", "json": lambda self: {}})()
            content_json = '{"title":"设备台账核查员","avatarChar":"核","roleTitle":"运维管理 · 台账核验","description":"核查每日设备借还台账","systemPrompt":"1. 核对借还记录；2. 严禁编造数据。","skills":["office-xlsx"],"playwright":false,"starterPrompts":["核对本周台账"]}'
            return type(
                "R",
                (),
                {
                    "status_code": 200,
                    "text": content_json,
                    "json": lambda self: {"choices": [{"message": {"content": content_json}}]},
                },
            )()

    monkeypatch.setattr(httpx, "AsyncClient", FakeDraftClient)
    r_draft = client.post("/api/workshop/ai-draft", headers=alice_brw, json={"idea": "每周核对设备借还台账"})
    assert r_draft.status_code == 200, r_draft.text
    assert draft_payloads[0].get("reasoning_effort") == "minimal"
    assert draft_payloads[0].get("max_tokens") == 2400
    assert "reasoning_effort" not in draft_payloads[1]
    assert r_draft.json()["draft"]["title"] == "设备台账核查员"

    draft_mode["state"] = "timeout"
    r_draft_to = client.post("/api/workshop/ai-draft", headers=alice_brw, json={"idea": "测试空异常消息超时"})
    assert r_draft_to.status_code == 502
    assert "ReadTimeout" in r_draft_to.json()["error"]


def test_cloud_doc_content_versions_autosave_merge_rollback_and_png_artifact(v2_env):
    """验证云文档（.md）PUT /api/library/docs/{id}/content 多版本快照、15秒内连续自动保存合并（永不覆盖 v1）、
    无改动幂等、回滚恢复，以及对话产出 .png 图片归集支持。"""
    client: TestClient = v2_env["client"]
    alice_h = {"x-test-user": "alice", "x-test-source": "browser"}
    alice_inst = {"x-test-user": "alice", "x-test-source": "instance"}

    spaces = client.get("/api/library/spaces", headers=alice_h).json()["spaces"]
    personal_id = next(s["id"] for s in spaces if s["kind"] == "personal")

    # 1. 新建云文档 v1
    created = client.post(
        "/api/library/docs",
        headers=alice_h,
        json={"space_id": personal_id, "title": "月度运维总结草稿", "ext": ".md", "content_text": "# 初稿 v1\n\n初始段落。"},
    ).json()["doc"]
    doc_id = created["id"]
    assert created["version_no"] == 1
    assert [v["version_no"] for v in created["versions"]] == [1]

    # 2. 内容未变时重复保存不产生冗余空版本
    same = client.put(
        f"/api/library/docs/{doc_id}/content",
        headers=alice_h,
        json={"content": "# 初稿 v1\n\n初始段落。"},
    ).json()["doc"]
    assert same["version_no"] == 1

    # 3. 首次实质修改（即便是自动保存）也绝不覆盖 v1，必须生成 v2 以便用户随时回滚回初始版本
    v2 = client.put(
        f"/api/library/docs/{doc_id}/content",
        headers=alice_h,
        json={"content": "# 修订稿 v2\n\n第一次补充数据。", "auto_save": True},
    ).json()["doc"]
    assert v2["version_no"] == 2
    assert [v["version_no"] for v in v2["versions"]] == [2, 1]

    # 4. 距 v2 不足 15 秒的连续自动保存自动合并进 v2（不暴涨版本号），而手动保存/采纳润色立即递增为 v3
    v2_merged = client.put(
        f"/api/library/docs/{doc_id}/content",
        headers=alice_h,
        json={"content": "# 修订稿 v2\n\n第一次补充数据（自动保存追加）。", "auto_save": True},
    ).json()["doc"]
    assert v2_merged["version_no"] == 2
    assert "自动保存追加" in v2_merged["content_text"]

    v3_manual = client.put(
        f"/api/library/docs/{doc_id}/content",
        headers=alice_h,
        json={"content": "# 定稿 v3\n\n采纳智能润色后的正式正文。", "note": "采纳智能润色"},
    ).json()["doc"]
    assert v3_manual["version_no"] == 3
    assert [v["version_no"] for v in v3_manual["versions"]] == [3, 2, 1]

    # 5. 回滚至 v1 初始版本 -> 生成 v4 且恢复初始正文
    rb = client.post(f"/api/library/docs/{doc_id}/rollback", headers=alice_h, json={"version_no": 1}).json()["doc"]
    assert rb["version_no"] == 4
    assert rb["content_text"] == "# 初稿 v1\n\n初始段落。"

    # 6. 验证对话生成的 .png 统计图表可经 /api/instance/library/sync-artifact 正常同步入库并预览
    tiny_png = base64.b64encode(
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    ).decode("ascii")
    r_png = client.post(
        "/api/instance/library/sync-artifact",
        headers=alice_inst,
        json={"artifact_path": "2026-11/月度报表/完成率对比图.png", "title": "完成率对比图.png", "blob_b64": tiny_png},
    )
    assert r_png.status_code == 200, r_png.text
    png_doc = r_png.json()["doc"]
    assert png_doc["ext"] == ".png" and png_doc["mime_type"] == "image/png"
    prev_png = client.get(f"/api/library/docs/{png_doc['id']}/preview", headers=alice_h)
    assert prev_png.status_code == 200 and "<img " in prev_png.text







