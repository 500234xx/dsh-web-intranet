"""「资料库 → 我的空间」全渠道个人文件归集与跨空间「我创建的」聚合契约单测。"""

from __future__ import annotations

import base64
import json
from pathlib import Path
import subprocess

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from app.foundation import AuditLog, IscSyncStore, RoleStore
from app.library import LibraryStore, register_library_routes

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture()
def lib_env(monkeypatch):
    monkeypatch.setenv("DSH_IDP", "isc")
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

    isc = IscSyncStore(engine)
    isc.apply(
        "syncBizOrganization",
        [
            {"BIZORG_ID": "o1", "BIZORG_CODE": "XT01", "BIZORG_NAME": "信息通信分公司", "BIZORG_CATLOG": "1", "PARENT_BIZORG_ID": ""},
            {"BIZORG_ID": "d_dp", "BIZORG_NAME": "数字平台架构中心", "BIZORG_CATLOG": "2", "PARENT_BIZORG_ID": "o1"},
        ],
    )
    isc.apply(
        "syncUser",
        [
            {"USER_ID": "u_admin", "LOGIN_NAME": "admin", "REAL_NAME": "系统管理员", "USER_STATUS": "1", "BIZORG_ID": "d_dp"},
            {"USER_ID": "u_alice", "LOGIN_NAME": "alice", "REAL_NAME": "张工", "USER_STATUS": "1", "BIZORG_ID": "d_dp"},
            {"USER_ID": "u_bob", "LOGIN_NAME": "bob", "REAL_NAME": "李工", "USER_STATUS": "1", "BIZORG_ID": "d_dp"},
        ],
    )

    audit = AuditLog(engine)
    audit.ensure()
    RoleStore(engine).ensure()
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
    return {"client": TestClient(app), "library": library, "audit": audit}


def test_chat_upload_sync_extensions_idempotency_and_no_home_path_leak(lib_env):
    """验证对话框 `＋` 上传附件（source='chat_upload'）与新增后缀（.txt/.jpg/.jpeg/.webp/.svg/.json/.py）同步、幂等更新及底层路径清洗。"""
    client: TestClient = lib_env["client"]
    alice_brw = {"x-test-user": "alice", "x-test-source": "browser"}
    alice_inst = {"x-test-user": "alice", "x-test-source": "instance"}

    raw_json = json.dumps({"project": "信通千问", "budget_wan": 128}, ensure_ascii=False).encode("utf-8")
    r1 = client.post(
        "/api/instance/library/sync-artifact",
        headers=alice_inst,
        json={
            "artifact_path": "/home/dsh/.dsh/attachments/v1/files/8a9b0c1d/立项参数配置.json",
            "title": "/home/dsh/.dsh/attachments/v1/files/8a9b0c1d/立项参数配置.json",
            "source": "chat_upload",
            "blob_b64": base64.b64encode(raw_json).decode("ascii"),
        },
    )
    assert r1.status_code == 200, r1.text
    doc1 = r1.json()["doc"]
    assert doc1["title"] == "立项参数配置.json"
    assert doc1["ext"] == ".json"
    assert doc1["source"] == "chat_upload"
    assert doc1["is_artifact"] is False
    assert doc1["space_type"] == "personal"
    assert doc1["artifact_path"] == ".chat_attachments/8a9b0c1d/立项参数配置.json"
    assert "/home/dsh" not in json.dumps(doc1, ensure_ascii=False)

    # 幂等重扫同内容不刷版本号
    r1_dup = client.post(
        "/api/instance/library/sync-artifact",
        headers=alice_inst,
        json={
            "artifact_path": ".chat_attachments/8a9b0c1d/立项参数配置.json",
            "title": "立项参数配置.json",
            "source": "chat_upload",
            "blob_b64": base64.b64encode(raw_json).decode("ascii"),
        },
    )
    assert r1_dup.status_code == 200
    assert r1_dup.json()["doc"]["id"] == doc1["id"]
    assert r1_dup.json()["doc"]["version_no"] == 1

    # JSON 与 Python 脚本、TXT 文本可全文检索并生成安全预览
    for fname, payload_bytes in [
        ("巡检汇总脚本.py", "def check_cluster():\n    return '核心交换机状态正常'\n".encode("utf-8")),
        ("现场踏勘记录.txt", "踏勘结论：二楼机房双路UPS供电正常。".encode("utf-8")),
        ("架构拓扑简图.svg", b'<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"><rect width="40" height="20"/></svg>'),
        ("现场铭牌照片.jpg", b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"),
        ("巡检截图.jpeg", b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"),
        ("大屏看板快照.webp", b"RIFF$\x00\x00\x00WEBPVP8 \x18\x00\x00\x000\x01\x00\x9d\x01*\x01\x00\x01\x00\x00"),
    ]:
        resp = client.post(
            "/api/instance/library/sync-artifact",
            headers=alice_inst,
            json={
                "artifact_path": f".home_root/{fname}",
                "title": fname,
                "source": "ai_artifact",
                "blob_b64": base64.b64encode(payload_bytes).decode("ascii"),
            },
        )
        assert resp.status_code == 200, f"{fname}: {resp.text}"
        synced = resp.json()["doc"]
        assert synced["source"] == "ai_artifact"
        assert synced["is_artifact"] is True
        prev = client.get(f"/api/library/docs/{synced['id']}/preview", headers=alice_brw)
        assert prev.status_code == 200

    hits_py = client.get("/api/library/search?q=核心交换机状态正常", headers=alice_brw).json()["hits"]
    assert any(h["doc_title"] == "巡检汇总脚本.py" for h in hits_py)

    hits_json = client.get("/api/library/search?q=budget_wan", headers=alice_brw).json()["hits"]
    assert any(h["doc_title"] == "立项参数配置.json" for h in hits_json)

    # 非法 source 被严格拒绝
    bad_src = client.post(
        "/api/instance/library/sync-artifact",
        headers=alice_inst,
        json={
            "artifact_path": "a.txt",
            "title": "a.txt",
            "source": "forged_source",
            "blob_b64": base64.b64encode(b"hi").decode("ascii"),
        },
    )
    assert bad_src.status_code == 400


def test_personal_space_mine_cross_space_aggregation_and_filter_isolation(lib_env):
    """验证「我的空间」下 全部 / 我创建的 / AI 对话产出 三档筛选与跨共享空间本人创建文档聚合展示。"""
    client: TestClient = lib_env["client"]
    alice_brw = {"x-test-user": "alice", "x-test-source": "browser"}
    alice_inst = {"x-test-user": "alice", "x-test-source": "instance"}
    bob_brw = {"x-test-user": "bob", "x-test-source": "browser"}

    spaces = client.get("/api/library/spaces", headers=alice_brw).json()["spaces"]
    personal_id = next(s["id"] for s in spaces if s["kind"] == "personal")
    dept_sp = next(s for s in spaces if s["kind"] == "dept")

    # 新建跨部门项目团队知识库，并将 bob 加入协作者
    team_sp = client.post(
        "/api/library/spaces",
        headers=alice_brw,
        json={
            "name": "数字平台中心库",
            "description": "跨处室联调共享库",
            "members": [{"username": "bob", "role": "can_edit"}],
        },
    ).json()["space"]

    # 1. alice 在个人空间的 5 类文档：在线新建、本地上传、模板副本、对话框上传附件、AI 对话产出
    client.post(
        "/api/library/docs",
        headers=alice_brw,
        json={"space_id": personal_id, "title": "个人周会纪要", "ext": ".md", "content_text": "# 纪要"},
    )
    client.post(
        f"/api/library/docs?space_id={personal_id}&title=本地上传方案.txt",
        headers={**alice_brw, "Content-Type": "text/plain"},
        content="本地直传正文".encode("utf-8"),
    )
    copied_tpl = client.post("/api/library/docs/doc-tpl-guide/copy", headers=alice_brw, json={}).json()["doc"]
    client.post(
        "/api/instance/library/sync-artifact",
        headers=alice_inst,
        json={
            "artifact_path": ".chat_attachments/ff01/对话输入框附件.txt",
            "title": "对话输入框附件.txt",
            "source": "chat_upload",
            "blob_b64": base64.b64encode("通过对话框加号上传".encode("utf-8")).decode("ascii"),
        },
    )
    client.post(
        "/api/instance/library/sync-artifact",
        headers=alice_inst,
        json={
            "artifact_path": "2026-11/月报/AI自动生成报告.md",
            "title": "AI自动生成报告.md",
            "source": "ai_artifact",
            "blob_b64": base64.b64encode("# AI 报告".encode("utf-8")).decode("ascii"),
        },
    )

    # 2. alice 在部门空间与项目知识库中亲手上传/新建的文档（含子文件夹内的文档与已删除文档）
    team_folder = client.post(
        "/api/library/docs",
        headers=alice_brw,
        json={"space_id": team_sp["id"], "is_folder": True, "title": "阶段归档目录"},
    ).json()["doc"]
    alice_dept_doc = client.post(
        "/api/library/docs",
        headers=alice_brw,
        json={"space_id": dept_sp["id"], "title": "中心季度台账汇总", "ext": ".md", "content_text": "# 部门台账"},
    ).json()["doc"]
    alice_team_doc = client.post(
        "/api/library/docs",
        headers=alice_brw,
        json={
            "space_id": team_sp["id"],
            "parent_id": team_folder["id"],
            "title": "接口联调评审结论",
            "ext": ".md",
            "content_text": "# 联调结论",
        },
    ).json()["doc"]
    alice_deleted_team_doc = client.post(
        "/api/library/docs",
        headers=alice_brw,
        json={"space_id": team_sp["id"], "title": "已废弃草稿", "ext": ".md", "content_text": "废弃"},
    ).json()["doc"]
    client.delete(f"/api/library/docs/{alice_deleted_team_doc['id']}", headers=alice_brw)

    # 3. bob 在同一共享空间创建的文档（绝不能混入 alice 的「我创建的」）
    client.post(
        "/api/library/docs",
        headers=bob_brw,
        json={"space_id": team_sp["id"], "title": "李工提交材料", "ext": ".md", "content_text": "# 他人文档"},
    )

    # 校验 A：「我的空间 → 全部」包含个人空间全部渠道文件（含 chat_upload 与 ai_artifact），不含共享空间文件
    all_docs = client.get(
        f"/api/library/docs?view=space&space_id={personal_id}&parent_id=&source_filter=all",
        headers=alice_brw,
    ).json()["docs"]
    all_titles = {d["title"] for d in all_docs}
    assert {
        "个人周会纪要.md",
        "本地上传方案.txt",
        copied_tpl["title"],
        "对话输入框附件.txt",
        "AI自动生成报告.md",
    }.issubset(all_titles)
    assert "接口联调评审结论.md" not in all_titles
    assert "李工提交材料.md" not in all_titles

    # 校验 B：「我的空间 → 我创建的」包含个人非 AI 文档（含 chat_upload）+ 各共享团队空间本人创建的未删除文档
    mine_docs = client.get(
        f"/api/library/docs?view=space&space_id={personal_id}&parent_id=&source_filter=mine",
        headers=alice_brw,
    ).json()["docs"]
    mine_by_title = {d["title"]: d for d in mine_docs}
    assert "个人周会纪要.md" in mine_by_title
    assert "本地上传方案.txt" in mine_by_title
    assert copied_tpl["title"] in mine_by_title
    assert "对话输入框附件.txt" in mine_by_title
    assert "中心季度台账汇总.md" in mine_by_title
    assert "接口联调评审结论.md" in mine_by_title

    # 严格排除项：AI 产物、他人创建文档、已删除文档、共享空间的文件夹本身、公共模板系统预置文档
    assert "AI自动生成报告.md" not in mine_by_title
    assert "李工提交材料.md" not in mine_by_title
    assert "已废弃草稿.md" not in mine_by_title
    assert "阶段归档目录" not in mine_by_title
    assert "标准公文母版（GB-T-9704）.docx" not in mine_by_title

    # 共享空间文档必须携带准确的 space_name 与 space_type 字段供前端渲染青衡角标
    team_item = mine_by_title[alice_team_doc["title"]]
    assert team_item["space_name"] == "数字平台中心库"
    assert team_item["space_type"] == "team"
    assert team_item["space_kind"] == "team"

    dept_item = mine_by_title[alice_dept_doc["title"]]
    assert dept_item["space_name"] == dept_sp["name"]
    assert dept_item["space_type"] == "dept"

    # 校验 C：「我的空间 → AI 对话产出」仅包含 AI 产物，不混入对话上传附件与手工文档
    art_docs = client.get(
        f"/api/library/docs?view=space&space_id={personal_id}&parent_id=&source_filter=artifacts",
        headers=alice_brw,
    ).json()["docs"]
    art_titles = {d["title"] for d in art_docs}
    assert art_titles == {"AI自动生成报告.md"}


def test_host_js_scanner_attachments_home_top_and_readme_rules(tmp_path):
    """使用真实 Node 运行 dsh-web-library/host.js 扫描器，验证三路文件扫描、README 精准保留/过滤及幂等缓存。"""
    user_home = tmp_path / "home_dsh"
    dsh_home = user_home / ".dsh"
    ws_root = user_home / "工作空间"
    att_root = dsh_home / "attachments" / "v1" / "files"

    # 1. 对话框 `＋` 上传附件目录（兼容单层 <hash>/<file> 与 DSH 0.2.2+ 两级分片 <shard>/<hash>/<file>；跳过 .meta.json 与隐藏文件）
    att_hash_dir = att_root / "a1b2c3d4e5"
    att_hash_dir.mkdir(parents=True)
    (att_hash_dir / "客户需求原始清单.txt").write_text("需求条目 1..10", encoding="utf-8")
    (att_hash_dir / ".meta.json").write_text('{"mime":"text/plain"}', encoding="utf-8")
    (att_hash_dir / ".DS_Store").write_bytes(b"\x00\x01")
    sharded_hash_dir = att_root / "b1" / "b1e69ea3aab30fa6"
    sharded_hash_dir.mkdir(parents=True)
    (sharded_hash_dir / "预算测算附件.xlsx").write_bytes(b"PK\x03\x04fake-xlsx")
    hidden_hash = att_root / ".staging"
    hidden_hash.mkdir(parents=True)
    (hidden_hash / "should_skip.txt").write_text("skip", encoding="utf-8")

    # 2. /home/dsh 顶层直接生成文件（非递归，排除隐藏文件与系统配置 package.json/package-lock.json）
    (user_home / "baidu-verify.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
    (user_home / "report.docx").write_bytes(b"PK\x03\x04fake-docx")
    (user_home / "summary.json").write_text('{"ok":true}', encoding="utf-8")
    (user_home / "plot_metrics.py").write_text("print('chart')\n", encoding="utf-8")
    (user_home / "snapshot.webp").write_bytes(b"RIFFfakeWEBP")
    (user_home / "photo.jpg").write_bytes(b"\xff\xd8\xff\xd9")
    (user_home / ".bashrc").write_text("export PATH", encoding="utf-8")
    (user_home / "package.json").write_text('{"name":"sys"}', encoding="utf-8")
    (user_home / "package-lock.json").write_text('{"lockfileVersion":3}', encoding="utf-8")
    (user_home / "AGENTS.md").write_text("# root agents", encoding="utf-8")
    other_dir = user_home / "other_cache_dir"
    other_dir.mkdir()
    (other_dir / "nested_not_in_workspace.png").write_bytes(b"\x89PNGnested")

    # 3. /home/dsh/工作空间：排除顶层/知识收件箱引导 README.md、AGENTS.md 与 示例项目/*，保留真实业务项目 README.md
    (ws_root / "知识收件箱").mkdir(parents=True)
    (ws_root / "示例项目").mkdir(parents=True)
    (ws_root / "2026-11" / "示例项目").mkdir(parents=True)
    (ws_root / "2026-11" / "迎峰度冬保电专项").mkdir(parents=True)

    (ws_root / "README.md").write_text("# 工作空间总表", encoding="utf-8")
    (ws_root / "AGENTS.md").write_text("# 个人空间协作约定", encoding="utf-8")
    (ws_root / "知识收件箱" / "README.md").write_text("# 知识收件箱说明", encoding="utf-8")
    (ws_root / "示例项目" / "README.md").write_text("# 示例项目", encoding="utf-8")
    (ws_root / "示例项目" / "demo.txt").write_text("示例样板", encoding="utf-8")
    (ws_root / "2026-11" / "示例项目" / "README.md").write_text("# 示例项目", encoding="utf-8")

    # 真实业务项目 README.md 与交付文件必须被正常归集
    (ws_root / "2026-11" / "迎峰度冬保电专项" / "README.md").write_text(
        "# 迎峰度冬保电专项说明\n\n真实项目概览与交付清单。",
        encoding="utf-8",
    )
    (ws_root / "2026-11" / "迎峰度冬保电专项" / "负荷预测图.jpeg").write_bytes(b"\xff\xd8\xff\xd9")
    (ws_root / "知识收件箱" / "待整理访谈记录.txt").write_text("访谈纪要正文", encoding="utf-8")

    host_js_url = (REPO_ROOT / "deploy/instance/plugins/dsh-web-library/host.js").as_uri()
    state_file = dsh_home / ".library-artifact-sync.json"
    script = f"""
import {{ createArtifactScanner }} from {json.dumps(host_js_url)};

const calls = [];
const scanner = createArtifactScanner({{
  platformUrl: 'http://platform:8000',
  token: 'unit-test-inst-token',
  wsRoot: {json.dumps(str(ws_root))},
  userHome: {json.dumps(str(user_home))},
  attachmentsDir: {json.dumps(str(att_root))},
  stateFile: {json.dumps(str(state_file))},
  fetchImpl: async (url, init) => {{
    const body = JSON.parse(init.body);
    calls.push({{
      url,
      artifact_path: body.artifact_path,
      title: body.title,
      source: body.source,
    }});
    return new Response(JSON.stringify({{ ok: true }}), {{ status: 200 }});
  }},
}});

const first = await scanner();
const countAfterFirst = calls.length;
const second = await scanner();
console.log(JSON.stringify({{ first, second, countAfterFirst, totalCalls: calls.length, calls }}));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
    )
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    assert result["first"]["synced"] == result["countAfterFirst"]
    assert result["second"]["synced"] == 0
    assert result["totalCalls"] == result["countAfterFirst"]

    by_path = {c["artifact_path"]: c for c in result["calls"]}
    # 对话框附件归集为 chat_upload，跳过 .meta.json
    assert by_path[".chat_attachments/a1b2c3d4e5/客户需求原始清单.txt"] == {
        "url": "http://platform:8000/api/instance/library/sync-artifact",
        "artifact_path": ".chat_attachments/a1b2c3d4e5/客户需求原始清单.txt",
        "title": "客户需求原始清单.txt",
        "source": "chat_upload",
    }
    assert by_path[".chat_attachments/b1/b1e69ea3aab30fa6/预算测算附件.xlsx"] == {
        "url": "http://platform:8000/api/instance/library/sync-artifact",
        "artifact_path": ".chat_attachments/b1/b1e69ea3aab30fa6/预算测算附件.xlsx",
        "title": "预算测算附件.xlsx",
        "source": "chat_upload",
    }
    assert not any(".meta.json" in p or "should_skip" in p for p in by_path)

    # /home/dsh 顶层文件归集为 ai_artifact，系统配置与非工作区子目录不混入
    for top_name in ("baidu-verify.png", "report.docx", "summary.json", "plot_metrics.py", "snapshot.webp", "photo.jpg"):
        key = f".home_root/{top_name}"
        assert key in by_path, f"missing top-level artifact {top_name}"
        assert by_path[key]["source"] == "ai_artifact"
        assert by_path[key]["title"] == top_name
    for excluded_name in ("package.json", "package-lock.json", ".bashrc", "AGENTS.md", "nested_not_in_workspace.png"):
        assert not any(excluded_name in p for p in by_path), f"unexpectedly synced {excluded_name}"

    # 真实项目子目录 README.md 保留，引导 README.md / AGENTS.md / 示例项目 排除
    assert "2026-11/迎峰度冬保电专项/README.md" in by_path
    assert by_path["2026-11/迎峰度冬保电专项/README.md"]["source"] == "ai_artifact"
    assert "2026-11/迎峰度冬保电专项/负荷预测图.jpeg" in by_path
    assert "知识收件箱/待整理访谈记录.txt" in by_path

    assert "README.md" not in by_path
    assert "知识收件箱/README.md" not in by_path
    assert not any("示例项目" in p for p in by_path)
    assert not any("/home/dsh" in p or str(tmp_path) in p for p in by_path)


def test_library_frontend_explicit_target_buttons_and_shared_badge():
    """验证资料库前端显式目标空间按钮文案、个人空间落点保底与跨空间共享知识库角标契约。"""
    space_nav_src = (REPO_ROOT / "deploy/instance/plugins/dsh-web-library/src/nav/SpaceNav.jsx").read_text("utf-8")
    lib_page_src = (REPO_ROOT / "deploy/instance/plugins/dsh-web-library/src/LibraryPage.jsx").read_text("utf-8")
    doc_table_src = (REPO_ROOT / "deploy/instance/plugins/dsh-web-library/src/list/DocTable.jsx").read_text("utf-8")
    compiled_bundle = (REPO_ROOT / "deploy/instance/plugins/dsh-web-library/lib/client.js").read_text("utf-8")

    assert "+ 新建 / 上传（我的空间）" in space_nav_src
    assert "+ 新建 / 上传至本库" in space_nav_src
    assert "+ 新建 / 上传（我的空间）" in compiled_bundle
    assert "+ 新建 / 上传至本库" in compiled_bundle
    assert "上传至本库" in lib_page_src

    # 确保模板中心管理员点击主新建/上传按钮时同样落入个人空间（仅 isWritableTeamSpace 才写入团队库）
    assert "if (isWritableTeamSpace && activeSpaceObj) return activeSpaceObj.id;" in lib_page_src

    # 确保个人空间下来自共享团队空间的文档渲染所属知识库青衡角标，且不泄露容器底层路径
    assert "q-lib-space-badge" in doc_table_src
    assert "q-lib-space-badge" in compiled_bundle
    assert "/home/dsh" not in compiled_bundle
