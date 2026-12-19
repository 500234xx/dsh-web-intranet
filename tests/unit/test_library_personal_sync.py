"""ADR 0006 纯个人多级层级资料库、5 源自动归整、跨用户硬隔离与 MCP 检索读取全链路单测。"""

from __future__ import annotations

import base64
import io
import json
import os
from pathlib import Path
import subprocess

import docx
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
import openpyxl
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from app.foundation import AuditLog, IscSyncStore, RoleStore
from app.library import (
    LIBRARY_MCP_TOOLS,
    LibraryStore,
    handle_library_mcp_call,
    normalize_personal_rel_path,
    register_library_routes,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _build_sample_docx_bytes(heading: str, paragraph: str) -> bytes:
    doc = docx.Document()
    doc.add_heading(heading, level=1)
    doc.add_paragraph(paragraph)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _build_sample_xlsx_bytes(sheet_title: str, rows: list[list[object]]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_title
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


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

    def identify(request: Request):
        u = request.headers.get("x-test-user", "")
        src = request.headers.get("x-test-source", "browser")
        return (u, src) if u else (None, None)

    app = FastAPI()
    register_library_routes(
        app,
        "",
        library=library,
        audit=audit,
        identify=identify,
    )
    return {"client": TestClient(app), "library": library, "audit": audit}


def test_personal_sync_idempotency_prune_missing_and_rich_extraction(lib_env):
    """验证 /api/library/personal/sync 与 /api/library/personal/search：
    - 多格式同步（.md/.py/.json/.drawio/.docx/.xlsx）、Base64 噪音剥离、幂等更新与 prune_missing 清理；
    - 相对路径穿越拦截（400）、未登录拦截（401）及零 /home/dsh 底层路径泄露；
    - 已退役共享空间/OnlyOffice/sync-artifact 旧接口彻底下线（404）。
    """
    client: TestClient = lib_env["client"]
    audit: AuditLog = lib_env["audit"]
    alice_brw = {"x-test-user": "alice", "x-test-source": "browser"}
    alice_inst = {"x-test-user": "alice", "x-test-source": "instance"}
    bob_inst = {"x-test-user": "bob", "x-test-source": "instance"}

    # 1. 未认证拒绝与废弃共享空间/OnlyOffice 接口 404 核验
    assert client.post("/api/library/personal/sync", json={"items": []}).status_code == 401
    assert client.get("/api/library/personal/search?q=test").status_code == 401
    for retired_ep in (
        "/api/library/spaces",
        "/api/instance/library/sync-artifact",
        "/api/onlyoffice/config",
    ):
        assert client.get(retired_ep, headers=alice_brw).status_code in (404, 405)

    # 2. 路径穿越与空路径严格返回 400
    for bad_rel in ("../etc/passwd", "公文拟稿专员/../../secret.txt", "", "a\x00b.md"):
        with pytest.raises(ValueError):
            normalize_personal_rel_path(bad_rel)
        r_bad = client.post(
            "/api/library/personal/sync",
            headers=alice_inst,
            json={"items": [{"rel_path": bad_rel, "title": "evil.txt", "content_text": "x"}]},
        )
        assert r_bad.status_code == 400

    # 3. 批量同步多级目录与富格式文档（含 content_b64 自动提取与内嵌 Base64 媒体噪音剥离）
    docx_raw = _build_sample_docx_bytes("冬季用电安全专项通知", "二楼核心机房双路UPS巡检须每日签字留痕。")
    xlsx_raw = _build_sample_xlsx_bytes(
        "预算执行表",
        [["项目名称", "年度预算万元"], ["渝电小信二期", "260"]],
    )
    items_batch_1 = [
        {
            "rel_path": "公文拟稿专员/用电安全通知.docx",
            "title": "用电安全通知.docx",
            "ext": ".docx",
            "size_bytes": len(docx_raw),
            "content_b64": base64.b64encode(docx_raw).decode("ascii"),
        },
        {
            "rel_path": "数据分析与图表专家/预算跟踪表.xlsx",
            "title": "预算跟踪表.xlsx",
            "ext": ".xlsx",
            "size_bytes": len(xlsx_raw),
            "content_b64": base64.b64encode(xlsx_raw).decode("ascii"),
        },
        {
            "rel_path": "个人上传与笔记/立项参数配置.json",
            "title": "立项参数配置.json",
            "ext": ".json",
            "size_bytes": 68,
            "content_text": '{"project": "渝电小信", "budget_wan": 128}',
        },
        {
            "rel_path": "技术方案与架构专员/工单审批流.drawio",
            "title": "工单审批流.drawio",
            "ext": ".drawio",
            "size_bytes": 120,
            "content_text": '<mxGraphModel><mxCell value="跨处室联调会签节点"/></mxGraphModel>',
        },
        {
            "rel_path": "重点专项/2026迎峰度冬/现场踏勘纪要.md",
            "title": "现场踏勘纪要.md",
            "ext": ".md",
            "size_bytes": 240,
            "content_text": "# 一、踏勘结论\ndata:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAUA\n变电站通信光缆主备路由切换正常。",
        },
    ]
    r_sync1 = client.post(
        "/api/library/personal/sync",
        headers=alice_inst,
        json={"items": items_batch_1, "prune_missing": True},
    )
    assert r_sync1.status_code == 200, r_sync1.text
    assert r_sync1.json() == {"ok": True, "synced": 5, "pruned": 0}

    # bob 同步自己的文件，后续验证 alice 的 prune_missing 绝不误删 bob 数据
    assert (
        client.post(
            "/api/library/personal/sync",
            headers=bob_inst,
            json={
                "items": [
                    {
                        "rel_path": "通用助手/李工个人笔记.md",
                        "title": "李工个人笔记.md",
                        "content_text": "李工专属双路UPS备份参数",
                    }
                ],
                "prune_missing": True,
            },
        ).status_code
        == 200
    )

    # 4. 全文与分块检索命中、空查询最近列表、Base64 噪音已剥离且零底层路径泄露
    recent_items = client.get("/api/library/personal/search", headers=alice_brw).json()["items"]
    assert len(recent_items) == 5
    assert "/home/dsh" not in json.dumps(recent_items, ensure_ascii=False)

    for query, expected_rel in [
        ("双路UPS巡检", "公文拟稿专员/用电安全通知.docx"),
        ("渝电小信二期", "数据分析与图表专家/预算跟踪表.xlsx"),
        ("budget_wan", "个人上传与笔记/立项参数配置.json"),
        ("跨处室联调会签节点", "技术方案与架构专员/工单审批流.drawio"),
        ("主备路由切换正常", "重点专项/2026迎峰度冬/现场踏勘纪要.md"),
    ]:
        hits = client.get(f"/api/library/personal/search?q={query}", headers=alice_brw).json()["items"]
        assert any(h["rel_path"] == expected_rel for h in hits), f"query={query} missed {expected_rel}: {hits}"

    md_hit = client.get("/api/library/personal/search?q=主备路由切换正常", headers=alice_brw).json()["items"][0]
    assert "iVBORw0KGgo" not in md_hit["snippet"]

    # 5. prune_missing=True 自动清理 alice 已移除的 3 个旧文件及分块，但保留 bob 个人空间不动
    r_sync2 = client.post(
        "/api/library/personal/sync",
        headers=alice_inst,
        json={"items": items_batch_1[:2], "prune_missing": True},
    )
    assert r_sync2.status_code == 200
    assert r_sync2.json() == {"ok": True, "synced": 2, "pruned": 3}
    assert (
        client.get("/api/library/personal/search?q=budget_wan", headers=alice_brw).json()["items"]
        == []
    )
    bob_hits = client.get(
        "/api/library/personal/search?q=李工专属双路UPS",
        headers={"x-test-user": "bob", "x-test-source": "browser"},
    ).json()["items"]
    assert len(bob_hits) == 1 and bob_hits[0]["rel_path"] == "通用助手/李工个人笔记.md"

    logged_actions = {ev["action"] for ev in audit.list(30)}
    assert {"library_sync", "library_search"}.issubset(logged_actions)


def test_personal_library_strict_cross_user_isolation_and_mcp_tools(lib_env):
    """验证平台 MCP 工具集收敛为 3 个正交工具（browse_index / hybrid_search / read_section），已退役旧双轨工具，且严格锁死本人空间（含管理员禁跨读）。"""
    library: LibraryStore = lib_env["library"]
    audit: AuditLog = lib_env["audit"]

    assert [t["name"] for t in LIBRARY_MCP_TOOLS] == [
        "library_browse_index",
        "library_hybrid_search",
        "library_read_section",
    ]

    library.sync_personal_items(
        "alice",
        [
            {
                "rel_path": "公文拟稿专员/核心机房整改方案.md",
                "title": "核心机房整改方案.md",
                "ext": ".md",
                "size_bytes": 512,
                "content_text": (
                    "# 一、建设背景\n解决老旧机房单路供电隐患。\n\n"
                    "## 二、核心整改指标\n新增两台 200kVA 模块化 UPS 主机，切换时延小于 4 毫秒。"
                ),
            }
        ],
        prune_missing=True,
    )
    library.sync_personal_items(
        "bob",
        [
            {
                "rel_path": "通用助手/财务资产盘点说明.md",
                "title": "财务资产盘点说明.md",
                "ext": ".md",
                "size_bytes": 128,
                "content_text": "# 资产盘点\n核对各处室服务器固定资产标签。",
            }
        ],
        prune_missing=True,
    )

    # 1. alice 调用 library_hybrid_search 命中本人章节分块与标准出处格式
    res_search = handle_library_mcp_call(
        library,
        audit,
        "alice",
        "library_hybrid_search",
        {"query": "200kVA 模块化 UPS", "top_k": 5},
    )
    assert res_search["isError"] is False
    parsed_hits = json.loads(res_search["content"][0]["text"])["hits"]
    assert len(parsed_hits) >= 1
    top_hit = parsed_hits[0]
    assert top_hit["rel_path"] == "公文拟稿专员/核心机房整改方案.md"
    assert "二、核心整改指标" in top_hit["heading"]
    assert "出处：《核心机房整改方案.md》（公文拟稿专员/核心机房整改方案.md）" in top_hit["citation"]
    alice_doc_id = top_hit["doc_id"]
    alice_sec_id = top_hit["section_id"]
    assert alice_sec_id

    # 2. bob 与管理员（即使平台管理员身份）检索或按 doc_id / section_id 读取 alice 文档均严格隔离失败
    bob_search = handle_library_mcp_call(
        library,
        audit,
        "bob",
        "library_hybrid_search",
        {"query": "200kVA 模块化 UPS"},
    )
    assert json.loads(bob_search["content"][0]["text"])["hits"] == []

    admin_cross_read_by_id = handle_library_mcp_call(
        library,
        audit,
        "admin",
        "library_read_section",
        {"doc_id": alice_doc_id, "section_id": alice_sec_id},
    )
    assert admin_cross_read_by_id["isError"] is True
    assert "未找到有权访问的文档章节" in admin_cross_read_by_id["content"][0]["text"]

    bob_cross_read = handle_library_mcp_call(
        library,
        audit,
        "bob",
        "library_read_section",
        {"doc_id": alice_doc_id, "section_id": alice_sec_id},
    )
    assert bob_cross_read["isError"] is True

    # 3. alice 本人按 doc_id + section_id 精准读取章节，并通过 browse_index 列出本人目录
    alice_read_sec = handle_library_mcp_call(
        library,
        audit,
        "alice",
        "library_read_section",
        {"doc_id": alice_doc_id, "section_id": alice_sec_id},
    )
    assert alice_read_sec["isError"] is False
    sec_payload = json.loads(alice_read_sec["content"][0]["text"])
    assert "切换时延小于 4 毫秒" in sec_payload["section_content"]

    alice_browse = handle_library_mcp_call(
        library,
        audit,
        "alice",
        "library_browse_index",
        {"path_prefix": "公文拟稿专员"},
    )
    assert alice_browse["isError"] is False
    browse_docs = json.loads(alice_browse["content"][0]["text"])["documents"]
    assert any(d["doc_id"] == alice_doc_id for d in browse_docs)

    # 4. 已退役旧双轨工具（library_search_chunks / library_read_document）直接返回未知工具错误
    for retired_tool in ("library_search_chunks", "library_read_document"):
        ret_res = handle_library_mcp_call(library, audit, "alice", retired_tool, {})
        assert ret_res["isError"] is True
        assert "未知工具" in ret_res["content"][0]["text"]

    assert "library_read" in {ev["action"] for ev in audit.list(20)}


def test_host_js_five_source_tidier_lazy_folders_routes_and_index_sync(tmp_path):
    """使用真实 Node 执行 dsh-web-library/host.js，验证 ADR 0006 五源归整、按需懒建夹、安全路由与增量索引同步：
    ① 数字员工活跃回合裸文件 → <数字员工名称>/；
    ② 默认通用助手活跃回合裸文件 → 通用助手/；
    ③ 对话框 ＋ 上传附件（单层与分片目录）及资料库根级直接上传/新建 → 个人上传与笔记/；
    ④ 无活跃会话归属的历史/外部脚本裸文件 → 待整理/，同步清除 ~$*/*.tmp/*.log/.DS_Store；
    ⑤ 用户手建多级业务目录及内部文件 → 100% 原位保留绝不移动，且无 YYYY-MM 日期层。
    """
    user_home = tmp_path / "home_dsh"
    dsh_home = user_home / ".dsh"
    ws_root = user_home / "工作空间"
    att_root = dsh_home / "attachments" / "v1" / "files"
    ws_root.mkdir(parents=True)

    now_ms = 1_764_500_000_000  # 固定基准毫秒时间戳
    now_sec = now_ms / 1000.0

    # 源 ③：对话框 `＋` 上传附件（覆盖单层 hash 与两级 shard/hash，排除 .meta.json / .DS_Store / .staging）
    att_single = att_root / "a1b2c3d4"
    att_single.mkdir(parents=True)
    (att_single / "客户需求原始清单.txt").write_text("需求条目 1..10", encoding="utf-8")
    (att_single / ".meta.json").write_text('{"mime":"text/plain"}', encoding="utf-8")
    (att_single / ".DS_Store").write_bytes(b"\x00\x01")

    att_sharded = att_root / "b1" / "b1e69ea3aab30fa6"
    att_sharded.mkdir(parents=True)
    (att_sharded / "项目预算参考表.csv").write_text("科目,金额\n设备费,80\n", encoding="utf-8")

    att_hidden = att_root / ".staging"
    att_hidden.mkdir(parents=True)
    (att_hidden / "should_skip.txt").write_text("skip", encoding="utf-8")

    # 源 ①：数字员工「公文拟稿专员」活跃回合时间窗内（startedAt = now - 60s, endedAt = now - 20s）落盘的裸文件
    ws_emp_file = ws_root / "冬季用电安全检查通知.md"
    ws_emp_file.write_text("# 关于开展冬季用电安全检查的通知", encoding="utf-8")
    os.utime(ws_emp_file, (now_sec - 30, now_sec - 30))

    home_emp_file = user_home / "重点项目汇报提纲.md"
    home_emp_file.write_text("# 重点项目汇报提纲", encoding="utf-8")
    os.utime(home_emp_file, (now_sec - 25, now_sec - 25))

    # 源 ②：通用助手早期活跃回合时间窗内（startedAt = now - 180s, endedAt = now - 120s）落盘的裸文件
    ws_gen_file = ws_root / "日常沟通要点整理.txt"
    ws_gen_file.write_text("本周沟通三项重点结论", encoding="utf-8")
    os.utime(ws_gen_file, (now_sec - 150, now_sec - 150))

    # 源 ④：超过活跃回合窗口（2 小时前）的无主裸文件 + 临时锁残留 + 家目录系统配置与非工作区目录
    ws_orphan = ws_root / "外部脚本导出指标.csv"
    ws_orphan.write_text("指标,数值\n可用率,99.98%\n", encoding="utf-8")
    os.utime(ws_orphan, (now_sec - 7200, now_sec - 7200))

    home_orphan = user_home / "legacy_chart.png"
    home_orphan.write_bytes(b"\x89PNG\r\n\x1a\nfake-png")
    os.utime(home_orphan, (now_sec - 7200, now_sec - 7200))

    # 待清理临时锁文件与正常保留的工作空间文件（AGENTS.md 与 .log 均正常可读，不被误删误拦）
    (ws_root / "~$正在编辑锁文件.docx").write_bytes(b"lock")
    (ws_root / "崩溃残留.tmp").write_text("tmp", encoding="utf-8")
    ws_log = ws_root / "debug_trace.log"
    ws_log.write_text("2026-12-01 INFO 运行巡检日志正常", encoding="utf-8")
    os.utime(ws_log, (now_sec - 7200, now_sec - 7200))
    (ws_root / ".DS_Store").write_bytes(b"\x00\x00")
    (ws_root / "AGENTS.md").write_text("# 工作空间系统说明", encoding="utf-8")

    # 家目录系统配置与其它目录（绝不能误搬或误删）
    (user_home / "package.json").write_text('{"name":"sys"}', encoding="utf-8")
    (user_home / "package-lock.json").write_text('{"lockfileVersion":3}', encoding="utf-8")
    (user_home / ".bashrc").write_text("export PATH", encoding="utf-8")
    (user_home / "AGENTS.md").write_text("# home agents", encoding="utf-8")
    other_dir = user_home / "other_cache"
    other_dir.mkdir(parents=True)
    (other_dir / "keep_nested.png").write_bytes(b"\x89PNGkeep")

    # 源 ⑤：用户自建多级业务目录（含早期 mtime 与 README.md）及系统隐藏目录 资料库引用/
    biz_sub = ws_root / "迎峰度冬专项" / "一处室台账"
    biz_sub.mkdir(parents=True)
    biz_readme = ws_root / "迎峰度冬专项" / "README.md"
    biz_readme.write_text("# 迎峰度冬专项说明\n用户自建目录说明文档。", encoding="utf-8")
    biz_csv = biz_sub / "变电站巡检表.csv"
    biz_csv.write_text("站点,状态\n城北变,正常\n", encoding="utf-8")
    os.utime(biz_readme, (now_sec - 86400, now_sec - 86400))
    os.utime(biz_csv, (now_sec - 86400, now_sec - 86400))

    cite_dir = ws_root / "资料库引用"
    cite_dir.mkdir(parents=True)
    (cite_dir / "引用原件工作副本.md").write_text("引用副本不进资料库树", encoding="utf-8")

    # 越界软链接（验证 resolveSafeWorkspacePath 严格阻断逃逸）
    outside_secret = tmp_path / "outside_secret.txt"
    outside_secret.write_text("top-secret", encoding="utf-8")
    (ws_root / "迎峰度冬专项" / "evil_symlink").symlink_to(outside_secret)

    host_js_path = REPO_ROOT / "deploy/instance/plugins/dsh-web-library/host.js"
    probe = f"""
import {{ pathToFileURL }} from 'node:url';

const syncCalls = [];
globalThis.fetch = async (url, init) => {{
  const u = String(url);
  if (u.endsWith('/api/library/personal/sync')) {{
    const body = JSON.parse(init.body);
    syncCalls.push({{ url: u, items: body.items, prune_missing: body.prune_missing }});
    return new Response(JSON.stringify({{ ok: true, synced: body.items.length, pruned: 0 }}), {{
      status: 200,
      headers: {{ 'content-type': 'application/json' }},
    }});
  }}
  if (u.includes('/api/library/personal/search')) {{
    return new Response(JSON.stringify({{ items: [] }}), {{
      status: 200,
      headers: {{ 'content-type': 'application/json' }},
    }});
  }}
  return new Response('not found', {{ status: 404 }});
}};

const mod = await import(pathToFileURL({json.dumps(str(host_js_path))}).href);

const turns = [
  {{
    sessionId: 'sess-doc-writer',
    presetId: 'doc-writer',
    folderName: '公文拟稿专员',
    startedAt: {now_ms} - 60_000,
    endedAt: {now_ms} - 20_000,
    running: false,
  }},
  {{
    sessionId: 'sess-general',
    presetId: 'standard',
    folderName: '通用助手',
    startedAt: {now_ms} - 180_000,
    endedAt: {now_ms} - 120_000,
    running: false,
  }},
];

const tidy1 = mod.runWorkspaceTidy({{
  wsRoot: {json.dumps(str(ws_root))},
  userHome: {json.dumps(str(user_home))},
  attachmentsDir: {json.dumps(str(att_root))},
  attachmentStateFile: {json.dumps(str(dsh_home / '.library-attachment-sync.json'))},
  turnsOverride: turns,
  nowMs: {now_ms},
}});
const tidy2 = mod.runWorkspaceTidy({{
  wsRoot: {json.dumps(str(ws_root))},
  userHome: {json.dumps(str(user_home))},
  attachmentsDir: {json.dumps(str(att_root))},
  attachmentStateFile: {json.dumps(str(dsh_home / '.library-attachment-sync.json'))},
  turnsOverride: turns,
  nowMs: {now_ms} + 1000,
}});

// 注册路由验证纯个人文件管理路由（已下线 create-doc/read/write）、根级上传默认落「个人上传与笔记/」、子目录移动/防自嵌套、下载安全头与软链接逃逸拦截
const routes = new Map();
const ctx = {{
  effect: (fn) => {{ fn(); }},
  connection: {{
    fetch: {{
      register: (spec) => {{ routes.set(spec.path, spec.fetch); return () => {{}}; }},
    }},
  }},
}};
await mod.apply(ctx);

const rootUploadRes = await (await routes.get('/api/dsh-web-library/upload')(
  new Request('http://127.0.0.1/api/dsh-web-library/upload?parentPath=&filename=' + encodeURIComponent('架构草图.svg'), {{
    method: 'POST',
    headers: {{ 'content-type': 'image/svg+xml' }},
    body: '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
  }})
)).json();

const svgDownload = await routes.get('/api/dsh-web-library/download')(
  new Request('http://127.0.0.1/api/dsh-web-library/download?inline=1&path=' + encodeURIComponent('个人上传与笔记/架构草图.svg'))
);

const selfNestMove = await routes.get('/api/dsh-web-library/move')(
  new Request('http://127.0.0.1/api/dsh-web-library/move', {{
    method: 'POST',
    headers: {{ 'content-type': 'application/json' }},
    body: JSON.stringify({{ fromPath: '迎峰度冬专项', toDir: '迎峰度冬专项/一处室台账' }}),
  }})
);

const symlinkAttempt = await routes.get('/api/dsh-web-library/download')(
  new Request('http://127.0.0.1/api/dsh-web-library/download?path=' + encodeURIComponent('迎峰度冬专项/evil_symlink'))
);
const traversalAttempt = await routes.get('/api/dsh-web-library/download')(
  new Request('http://127.0.0.1/api/dsh-web-library/download?path=' + encodeURIComponent('../package.json'))
);
const hiddenAttempt = await routes.get('/api/dsh-web-library/download')(
  new Request('http://127.0.0.1/api/dsh-web-library/download?path=' + encodeURIComponent('资料库引用/引用原件工作副本.md'))
);
const agentsDownload = await routes.get('/api/dsh-web-library/download')(
  new Request('http://127.0.0.1/api/dsh-web-library/download?path=' + encodeURIComponent('AGENTS.md'))
);
const logDownload = await routes.get('/api/dsh-web-library/download')(
  new Request('http://127.0.0.1/api/dsh-web-library/download?path=' + encodeURIComponent('待整理/debug_trace.log'))
);
const ensuredEmp = mod.ensureWorkspaceEmployeeFolders({{
  wsRoot: {json.dumps(str(ws_root))},
  folderNames: ['表格对账与数据专员', '合同与制度审校专员', '门户采编与调研专员', '公文与汇报成稿专员'],
}});

const syncer = mod.createPersonalIndexSyncer({{
  platformUrl: 'http://platform:8000',
  token: 'inst-alice-token',
  wsRoot: {json.dumps(str(ws_root))},
  cacheFile: {json.dumps(str(dsh_home / '.library-personal-index-cache.json'))},
  fetchImpl: globalThis.fetch,
}});
const sync1 = await syncer();
const sync2 = await syncer();
const localHits = await mod.searchPersonalWorkspace({{
  query: '城北变',
  wsRoot: {json.dumps(str(ws_root))},
  platformUrl: 'http://platform:8000',
  token: 'inst-alice-token',
  cacheFile: {json.dumps(str(dsh_home / '.library-personal-index-cache.json'))},
  fetchImpl: globalThis.fetch,
}});

console.log(JSON.stringify({{
  tidy1,
  tidy2,
  removedRoutesAbsent: !routes.has('/api/dsh-web-library/create-doc') && !routes.has('/api/dsh-web-library/read') && !routes.has('/api/dsh-web-library/write'),
  rootUploadFile: rootUploadRes.file,
  svgHeaders: {{
    contentType: svgDownload.headers.get('content-type'),
    disposition: svgDownload.headers.get('content-disposition'),
    nosniff: svgDownload.headers.get('x-content-type-options'),
  }},
  selfNestStatus: selfNestMove.status,
  symlinkStatus: symlinkAttempt.status,
  traversalStatus: traversalAttempt.status,
  hiddenStatus: hiddenAttempt.status,
  agentsDownloadStatus: agentsDownload.status,
  agentsDownloadText: await agentsDownload.text(),
  logDownloadStatus: logDownload.status,
  ensuredEmp,
  sync1,
  sync2,
  syncCallsCount: syncCalls.length,
  syncedRelPaths: syncCalls[0]?.items.map((x) => x.rel_path) || [],
  pruneFlag: syncCalls[0]?.prune_missing,
  localHits,
}}));
"""
    env = os.environ.copy()
    env.update(
        {
            "DSH_HOME": str(dsh_home),
            "DSH_WORKSPACE_ROOT": str(ws_root),
            "DSH_USER_HOME": str(user_home),
            "DSH_ATTACHMENTS_DIR": str(att_root),
            "DSH_PLATFORM_URL": "http://platform:8000",
            "JUPYTERHUB_API_TOKEN": "inst-alice-token",
        }
    )
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", probe],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    out = json.loads(proc.stdout.strip().splitlines()[-1])

    # 1. 验证五源归整与幂等二次运行（.log 正常保留归整，仅清理 ~$* / .tmp / .DS_Store）
    assert out["tidy1"]["syncedAttachments"] == 2
    assert out["tidy1"]["cleanedTempCount"] == 3
    assert out["tidy1"]["movedCount"] == 6
    assert out["tidy2"]["syncedAttachments"] == 0
    assert out["tidy2"]["movedCount"] == 0

    assert (ws_root / "公文拟稿专员" / "冬季用电安全检查通知.md").is_file()
    assert (ws_root / "公文拟稿专员" / "重点项目汇报提纲.md").is_file()
    assert (ws_root / "通用助手" / "日常沟通要点整理.txt").is_file()
    assert (ws_root / "个人上传与笔记" / "客户需求原始清单.txt").is_file()
    assert (ws_root / "个人上传与笔记" / "项目预算参考表.csv").is_file()
    assert (ws_root / "待整理" / "外部脚本导出指标.csv").is_file()
    assert (ws_root / "待整理" / "debug_trace.log").is_file()
    assert (ws_root / "待整理" / "legacy_chart.png").is_file()
    assert out["ensuredEmp"]["created"] == [], "员工目录改为按需懒创建，不得预建 0 文件空文件夹"
    for lazy_emp_folder in ("表格对账与数据专员", "合同与制度审校专员", "门户采编与调研专员", "公文与汇报成稿专员"):
        assert not (ws_root / lazy_emp_folder).exists()
    for populated_folder in ("通用助手", "个人上传与笔记"):
        assert (ws_root / populated_folder).is_dir()

    # 用户自建多级目录与家目录系统文件 100% 原位保留，临时锁文件彻底清除，AGENTS.md 与 .log 200 可下载
    assert (ws_root / "迎峰度冬专项" / "README.md").is_file()
    assert (ws_root / "迎峰度冬专项" / "一处室台账" / "变电站巡检表.csv").is_file()
    assert (user_home / "package.json").is_file()
    assert (user_home / "other_cache" / "keep_nested.png").is_file()
    assert not (ws_root / "~$正在编辑锁文件.docx").exists()
    assert not (ws_root / "崩溃残留.tmp").exists()
    assert out["removedRoutesAbsent"] is True
    assert out["agentsDownloadStatus"] == 200
    assert "工作空间系统说明" in out["agentsDownloadText"]
    assert out["logDownloadStatus"] == 200
    assert not any(p.name.startswith("2026-") for p in ws_root.iterdir())

    # 2. 根级上传自动归入「个人上传与笔记/」，SVG 下载强制 attachment + application/octet-stream + nosniff 防 XSS
    assert out["rootUploadFile"]["relPath"] == "个人上传与笔记/架构草图.svg"
    assert out["svgHeaders"]["contentType"] == "application/octet-stream"
    assert out["svgHeaders"]["disposition"].startswith("attachment;")
    assert out["svgHeaders"]["nosniff"] == "nosniff"

    # 3. 防文件夹自嵌套（400）与软链接/路径穿越/受保护目录拦截（403）
    assert out["selfNestStatus"] == 400
    assert out["symlinkStatus"] == 403
    assert out["traversalStatus"] == 403
    assert out["hiddenStatus"] == 403

    # 4. 增量检索同步与本地即时全文匹配（严格排除 资料库引用/ 与 AGENTS.md/.meta.json）
    assert out["sync1"]["ok"] is True and out["sync1"]["synced"] == len(out["syncedRelPaths"])
    assert out["sync2"] == {"ok": True, "synced": 0, "unchanged": True}
    assert out["syncCallsCount"] == 1
    assert out["pruneFlag"] is True

    synced_set = set(out["syncedRelPaths"])
    assert {
        "公文拟稿专员/冬季用电安全检查通知.md",
        "公文拟稿专员/重点项目汇报提纲.md",
        "通用助手/日常沟通要点整理.txt",
        "个人上传与笔记/客户需求原始清单.txt",
        "个人上传与笔记/项目预算参考表.csv",
        "个人上传与笔记/架构草图.svg",
        "待整理/外部脚本导出指标.csv",
        "待整理/legacy_chart.png",
        "迎峰度冬专项/README.md",
        "迎峰度冬专项/一处室台账/变电站巡检表.csv",
    }.issubset(synced_set)
    assert not any(
        "资料库引用" in p or "AGENTS.md" in p or ".meta.json" in p or "/home/dsh" in p
        for p in synced_set
    )
    assert any(
        h["rel_path"] == "迎峰度冬专项/一处室台账/变电站巡检表.csv" for h in out["localHits"]
    )


def test_library_lazy_folder_creation_and_retired_empty_folder_prune(tmp_path: Path):
    """验证资料库按需懒创建、自动清理已退役/非在役 0 文件空目录，且 100% 保护含文件退役目录与用户自建空目录。"""
    dsh_home = tmp_path / "dsh-home"
    ws_root = tmp_path / "workspace"
    (dsh_home / "storages").mkdir(parents=True)
    ws_root.mkdir(parents=True)

    # 模拟旧版/已退役空目录（含深层空子目录与 .DS_Store）
    (ws_root / "公文与汇报成稿专员" / "空子目录").mkdir(parents=True)
    (ws_root / "公文与汇报成稿专员" / ".DS_Store").write_bytes(b"junk")
    (ws_root / "合同与制度审校专员").mkdir()
    (ws_root / "待整理").mkdir()
    # 模拟曾存在但当前已停用的动态专员空目录（记录在 seen-employee-folders.json）
    (ws_root / "已下线专项专员").mkdir()
    # 模拟含文件的退役目录（绝不可删除）
    (ws_root / "表格对账与数据专员").mkdir()
    (ws_root / "表格对账与数据专员" / "保留台账.csv").write_text("k,v\n1,2\n", encoding="utf-8")
    # 模拟历史用户手建且尚未入册的非退役空目录（绝不可删除）
    (ws_root / "我自己的空白专项").mkdir()

    folders_file = dsh_home / "storages" / "enabled-employee-folders.json"
    seen_file = dsh_home / "storages" / "seen-employee-folders.json"
    folders_file.write_text(json.dumps(["个人上传与笔记", "通用助手", "公文与材料助手"]), encoding="utf-8")
    seen_file.write_text(json.dumps(["通用助手", "已下线专项专员"]), encoding="utf-8")

    host_uri = (REPO_ROOT / "deploy/instance/plugins/dsh-web-library/host.js").resolve().as_uri()
    probe = f"""
import fs from 'node:fs';
import path from 'node:path';
const mod = await import({json.dumps(host_uri)});
const wsRoot = {json.dumps(str(ws_root))};
const foldersFile = {json.dumps(str(folders_file))};
const seenFoldersFile = {json.dumps(str(seen_file))};

// 1. 注册路由，模拟用户通过 /mkdir 新建一个与退役名同名的空目录并验证删除+恢复后仍受 user-folders.json 保护
const routes = new Map();
await mod.apply({{
  effect: (fn) => {{ fn(); }},
  connection: {{
    fetch: {{
      register: (spec) => {{ routes.set(spec.path, spec.fetch); return () => {{}}; }},
    }},
  }},
}});
// 重新放入待测 0 文件已退役/空系统目录（apply 启动钩子已验证自动清理一次，这里再分别验证 dryRun 与正式执行）
fs.mkdirSync(path.join(wsRoot, '公文与汇报成稿专员', '空子目录'), {{ recursive: true }});
fs.writeFileSync(path.join(wsRoot, '公文与汇报成稿专员', '.DS_Store'), 'junk');
fs.mkdirSync(path.join(wsRoot, '合同与制度审校专员'), {{ recursive: true }});
fs.mkdirSync(path.join(wsRoot, '待整理'), {{ recursive: true }});
fs.mkdirSync(path.join(wsRoot, '已下线专项专员'), {{ recursive: true }});

const mkdirResp = await routes.get('/api/dsh-web-library/mkdir')(
  new Request('http://127.0.0.1/api/dsh-web-library/mkdir', {{
    method: 'POST',
    headers: {{ 'content-type': 'application/json' }},
    body: JSON.stringify({{ parent: '', name: '门户采编与调研专员' }}),
  }})
);
// 删除到回收站再原位恢复，验证 user-folders.json 仍受保护
const trashed = mod.moveToTrash(wsRoot, '门户采编与调研专员');
const restored = mod.restoreTrashItem(wsRoot, trashed.id);

// 2. dryRun 预演仅列出待清理 0 文件已退役/空系统目录，不实际删除
const preview = mod.ensureWorkspaceEmployeeFolders({{
  wsRoot,
  foldersFile,
  seenFoldersFile,
  dryRun: true,
}});
const stillExistsAfterDryRun = fs.existsSync(path.join(wsRoot, '公文与汇报成稿专员'));

// 3. 正式运行清理：不预建任何新空目录，只清理 0 文件退役/非在役系统目录与空 待整理
const prunedRes = mod.ensureWorkspaceEmployeeFolders({{
  wsRoot,
  foldersFile,
  seenFoldersFile,
  dryRun: false,
}});

// 4. 验证 runWorkspaceTidy 也返回 prunedEmptyFolders / prunedEmptyCount
fs.mkdirSync(path.join(wsRoot, '内网邮件专员'), {{ recursive: true }});
const tidyRes = mod.runWorkspaceTidy({{
  wsRoot,
  userHome: {json.dumps(str(tmp_path / 'home'))},
  dshHome: {json.dumps(str(dsh_home))},
  attachmentsDir: {json.dumps(str(tmp_path / 'attachments'))},
  dryRun: false,
}});

console.log(JSON.stringify({{
  mkdirStatus: mkdirResp.status,
  restoredPath: restored.restoredPath,
  preview,
  stillExistsAfterDryRun,
  prunedRes,
  tidyPruned: tidyRes.prunedEmptyFolders,
  tidyPrunedCount: tidyRes.prunedEmptyCount,
  remainingTopDirs: fs.readdirSync(wsRoot).filter((n) => !n.startsWith('.')).sort(),
}}));
"""
    env = {**os.environ, "DSH_HOME": str(dsh_home), "DSH_WORKSPACE_ROOT": str(ws_root)}
    proc = subprocess.run(["node", "--input-type=module", "-e", probe], env=env, capture_output=True, text=True, check=True)
    out = json.loads(proc.stdout.strip().splitlines()[-1])

    assert out["mkdirStatus"] == 200
    assert out["restoredPath"] == "门户采编与调研专员"
    assert out["stillExistsAfterDryRun"] is True
    assert out["preview"]["created"] == []
    assert set(out["preview"]["prunedRetiredEmpty"]) == {"公文与汇报成稿专员", "合同与制度审校专员", "待整理", "已下线专项专员"}
    assert out["prunedRes"]["created"] == []
    assert set(out["prunedRes"]["prunedRetiredEmpty"]) == {"公文与汇报成稿专员", "合同与制度审校专员", "待整理", "已下线专项专员"}
    assert out["tidyPruned"] == ["内网邮件专员"] and out["tidyPrunedCount"] == 1
    # 含文件退役目录、历史用户自建目录、恢复的用户自建目录 100% 留存，活跃未产出的 通用助手/公文与材料助手/个人上传与笔记 零预建
    assert out["remainingTopDirs"] == ["我自己的空白专项", "表格对账与数据专员", "门户采编与调研专员"]
    assert (ws_root / "表格对账与数据专员" / "保留台账.csv").is_file()


def test_library_frontend_pure_personal_tree_and_workbench_contracts():
    """验证资料库前端已彻底清理共享空间、OnlyOffice 与全部自研页内编辑器，收敛为纯净多级文件管理、Univer 与原生侧栏预览入口且零路径泄露。"""
    lib_dir = REPO_ROOT / "deploy/instance/plugins/dsh-web-library"
    for removed_rel in (
        "src/doc/DocumentPage.jsx",
        "src/doc/RichMarkdownEditor.jsx",
        "src/doc/SpreadsheetEditor.jsx",
        "src/reactShim.js",
        "src/doc/OnlyOfficeEditor.jsx",
        "src/doc/CsvEditor.jsx",
        "src/nav/SpaceNav.jsx",
        "src/space/SpaceMembersDrawer.jsx",
        "src/doc/CommentsDrawer.jsx",
        "src/doc/SidebarDocumentEditor.jsx",
    ):
        assert not (lib_dir / removed_rel).exists(), f"obsolete file still exists: {removed_rel}"

    pkg_json = json.loads((lib_dir / "package.json").read_text("utf-8"))
    for removed_dep in ("@tiptap/core", "@tiptap/react", "@tiptap/starter-kit", "tiptap-markdown"):
        assert removed_dep not in pkg_json.get("dependencies", {})

    tree_nav_src = (lib_dir / "src/nav/FolderTreeNav.jsx").read_text("utf-8")
    trash_copy_src = (lib_dir / "src/libraryCopy.js").read_text("utf-8")
    lib_page_src = (lib_dir / "src/LibraryPage.jsx").read_text("utf-8")
    doc_table_src = (lib_dir / "src/list/DocTable.jsx").read_text("utf-8")
    client_src = (lib_dir / "src/client.jsx").read_text("utf-8")
    compiled_bundle = (lib_dir / "lib/client.js").read_text("utf-8")

    assert "我的资料" in tree_nav_src
    assert "共享协同" in tree_nav_src
    assert "全部资料" in tree_nav_src
    assert "回收站" in trash_copy_src
    assert "trashNavLabel" in tree_nav_src
    assert "新建文件夹" in lib_page_src
    assert "新建文档" not in lib_page_src
    assert "上传文件" in lib_page_src
    assert "一键整理" in lib_page_src
    assert "基于全库提问" in lib_page_src
    assert "打开" in doc_table_src
    assert "documentPreviews" not in client_src
    assert "sidebar.right.tab.document" not in client_src
    assert "sidebarRight" in client_src

    for expected_ui_token in (
        "我的资料",
        "共享协同",
        "全部资料",
        "回收站",
        "新建文件夹",
        "一键整理",
        "基于全库提问",
        "全量个人资料库",
        "dsh-resource://file/session/",
    ):
        assert expected_ui_token in compiled_bundle
    for forbidden_token in (
        "/home/dsh/",
        "OnlyOffice",
        "onlyoffice",
        "open-univer",
        "共享知识库",
        "+ 新建 / 上传至本库",
        "/api/dsh-web-library/create-doc",
        "/api/dsh-web-library/read",
        "/api/dsh-web-library/write",
    ):
        assert forbidden_token not in compiled_bundle


def test_library_json_upload_univer_tidy_and_office_text_extract(tmp_path):
    """验证上传 .json 文件 200 成功、下线全部自研页内编辑接口、.univer 交付物支持归整且 .xlsx/.docx 仍可提取全文同步检索。"""
    import docx
    import openpyxl

    ws_root = tmp_path / "工作空间"
    dsh_home = tmp_path / ".dsh"
    ws_root.mkdir(parents=True)
    dsh_home.mkdir(parents=True)

    # 模拟存量用户卷残留 .univer-cache（tidy 自动清理）与顶层正常 .univer 交付物（tidy 自动归入待整理）
    legacy_univer = ws_root / ".univer-cache" / "旧缓存"
    legacy_univer.mkdir(parents=True)
    (legacy_univer / "old.univer").write_text("LEGACY", encoding="utf-8")
    (ws_root / "年度负荷分析.univer").write_text('{"id":"u1","name":"年度负荷分析"}', encoding="utf-8")

    xlsx_dir = ws_root / "表格对账与数据专员"
    xlsx_dir.mkdir(parents=True)
    xlsx_path = xlsx_dir / "迎峰度冬负荷汇总.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "负荷统计"
    ws.append(["变电站", "峰值负荷MW"])
    ws.append(["城南站", 120])
    ws.append(["城北站", 180])
    wb.save(str(xlsx_path))

    docx_dir = ws_root / "公文与汇报成稿专员"
    docx_dir.mkdir(parents=True)
    docx_path = docx_dir / "安全检查通知.docx"
    wdoc = docx.Document()
    wdoc.add_heading("关于开展迎峰度冬用电安全检查的通知", level=1)
    wdoc.add_paragraph("请各部门于本周五前完成机房消防巡检")
    wdoc.save(str(docx_path))

    host_url = (REPO_ROOT / "deploy/instance/plugins/dsh-web-library/host.js").as_uri()
    probe = f"""
const mod = await import({json.dumps(host_url)});
const routes = new Map();
const syncCalls = [];
globalThis.fetch = async (url, init) => {{
  if (String(url).endsWith('/api/library/personal/sync')) {{
    syncCalls.push(JSON.parse(init.body));
    return new Response(JSON.stringify({{ ok: true, synced: syncCalls[0].items.length, pruned: 0 }}), {{
      status: 200,
      headers: {{ 'content-type': 'application/json' }},
    }});
  }}
  return new Response('not found', {{ status: 404 }});
}};

await mod.apply({{
  connection: {{
    fetch: {{
      register: (cfg) => {{
        routes.set(`${{cfg.methods.join(',')}} ${{cfg.path}}`, cfg.fetch);
        return () => {{}};
      }},
    }},
  }},
  effect: (fn) => fn(),
}});

// 1. 上传 .json（浏览器 File.type = application/json，文件名在 query）
const jsonUploadResp = await routes.get('POST /api/dsh-web-library/upload')(
  new Request('http://127.0.0.1/api/dsh-web-library/upload?parentPath=&filename=model_cfg.json', {{
    method: 'POST',
    headers: {{ 'content-type': 'application/json' }},
    body: JSON.stringify({{ retry: 3, mode: 'strict' }}),
  }}),
);
const jsonUploadBody = await jsonUploadResp.json();

// 2. 执行一键整理，验证历史 .univer-cache 被清理且正常 .univer 交付物归入「待整理/」
const tidyRes = mod.runWorkspaceTidy({{ wsRoot: {json.dumps(str(ws_root))}, userHome: {json.dumps(str(tmp_path))} }});
const tree = mod.buildWorkspaceTree({json.dumps(str(ws_root))});

// 3. 验证纯文本抽取（OFFICE_TEXT_EXTRACT_PY）仍可索引 .xlsx 与 .docx 正文
const syncer = mod.createPersonalIndexSyncer({{
  platformUrl: 'http://platform:8000',
  token: 'inst-tok',
  wsRoot: {json.dumps(str(ws_root))},
  cacheFile: {json.dumps(str(dsh_home / '.index-cache.json'))},
  fetchImpl: globalThis.fetch,
}});
await syncer();

console.log(JSON.stringify({{
  hasOpenUniverRoute: routes.has('POST /api/dsh-web-library/open-univer'),
  hasCreateDocRoute: routes.has('POST /api/dsh-web-library/create-doc'),
  hasReadRoute: routes.has('GET /api/dsh-web-library/read'),
  hasWriteRoute: routes.has('PUT /api/dsh-web-library/write'),
  jsonUploadStatus: jsonUploadResp.status,
  jsonUploadBody,
  tidyRes,
  folderNames: tree.folders.map((f) => f.relPath),
  syncedItems: syncCalls[0]?.items || [],
}}));
"""
    env = os.environ.copy()
    env.update(
        {
            "DSH_HOME": str(dsh_home),
            "DSH_WORKSPACE_ROOT": str(ws_root),
            "DSH_USER_HOME": str(tmp_path),
            "DSH_PLATFORM_URL": "http://platform:8000",
            "JUPYTERHUB_API_TOKEN": "inst-tok",
        }
    )
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", probe],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    out = json.loads(proc.stdout.strip().splitlines()[-1])

    assert out["hasOpenUniverRoute"] is False
    assert out["hasCreateDocRoute"] is False
    assert out["hasReadRoute"] is False
    assert out["hasWriteRoute"] is False
    assert out["jsonUploadStatus"] == 200
    assert out["jsonUploadBody"]["file"]["relPath"] == "个人上传与笔记/model_cfg.json"
    assert json.loads((ws_root / "个人上传与笔记" / "model_cfg.json").read_text("utf-8")) == {
        "retry": 3,
        "mode": "strict",
    }
    assert not (ws_root / ".univer-cache").exists()
    assert (ws_root / "待整理" / "年度负荷分析.univer").is_file()
    assert all(not f.startswith(".") for f in out["folderNames"])

    synced_by_path = {it["rel_path"]: it["content_text"] for it in out["syncedItems"]}
    assert "城南站" in synced_by_path["表格对账与数据专员/迎峰度冬负荷汇总.xlsx"]
    assert "机房消防巡检" in synced_by_path["公文与汇报成稿专员/安全检查通知.docx"]


def test_library_hides_binary_database_files_in_tree_tidy_and_platform_sync(tmp_path, lib_env):
    """验证二进制 SQLite 数据库文件（.db/.sqlite/.sqlite3 及 -wal/-shm/-journal 伴生文件）在资料库树、一键整理与平台索引检索中默认隐藏，且底层磁盘文件原样保留。"""
    ws_root = tmp_path / "工作空间"
    dsh_home = tmp_path / ".dsh"
    (ws_root / "待整理").mkdir(parents=True)
    (ws_root / "个人上传与笔记").mkdir(parents=True)
    (ws_root / ".dsh-meow").mkdir(parents=True)

    # 仅含历史遗留 .db 的「待整理/」、根级 .db/.sqlite 及伴生文件，以及正常可读业务文档
    (ws_root / "待整理" / "个人分析库.db").write_bytes(b"SQLite format 3\x00fake")
    (ws_root / "待整理" / "个人分析库 (2).db").write_bytes(b"SQLite format 3\x00fake2")
    (ws_root / "待整理" / "个人分析库.db-wal").write_bytes(b"wal")
    (ws_root / "local.sqlite3").write_bytes(b"SQLite format 3\x00root")
    (ws_root / "个人上传与笔记" / "分析缓存.sqlite").write_bytes(b"SQLite format 3\x00sub")
    (ws_root / "个人上传与笔记" / "分析缓存.sqlite-shm").write_bytes(b"shm")
    (ws_root / "个人上传与笔记" / "正常说明.md").write_text("# 迎峰度夏方案\n核心要求", encoding="utf-8")
    (ws_root / ".dsh-meow" / "memory.db").write_bytes(b"SQLite format 3\x00meow")

    host_url = (REPO_ROOT / "deploy/instance/plugins/dsh-web-library/host.js").as_uri()
    probe = f"""
const mod = await import({json.dumps(host_url)});
const tidyRes = mod.runWorkspaceTidy({{ wsRoot: {json.dumps(str(ws_root))}, userHome: {json.dumps(str(tmp_path))} }});
const tree = mod.buildWorkspaceTree({json.dumps(str(ws_root))});
console.log(JSON.stringify({{
  moved: tidyRes.moved,
  folders: tree.folders.map((f) => f.relPath),
  files: tree.flatFiles.map((f) => f.relPath),
}}));
"""
    env = os.environ.copy()
    env.update(
        {
            "DSH_HOME": str(dsh_home),
            "DSH_WORKSPACE_ROOT": str(ws_root),
            "DSH_USER_HOME": str(tmp_path),
        }
    )
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", probe],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    out = json.loads(proc.stdout.strip().splitlines()[-1])

    # 1. 资料库目录树与整理严格隐藏数据库文件与仅含数据库的空「待整理/」，但原磁盘文件毫发无损
    assert out["moved"] == [], f"根级 .sqlite3 不得被搬入待整理: {out['moved']}"
    assert out["files"] == ["个人上传与笔记/正常说明.md"]
    assert "待整理" not in out["folders"]
    assert (ws_root / "待整理" / "个人分析库.db").is_file()
    assert (ws_root / "local.sqlite3").is_file()

    # 2. 平台侧同步与检索同样过滤二进制数据库文件（含直接调用 sync_personal_items 与历史残留兜底）
    library: LibraryStore = lib_env["library"]
    sync_res = library.sync_personal_items(
        "alice",
        [
            {"rel_path": "待整理/个人分析库.db", "title": "个人分析库.db", "ext": ".db", "content_text": ""},
            {"rel_path": "个人上传与笔记/cache.sqlite3", "title": "cache.sqlite3", "ext": ".sqlite3", "content_text": ""},
            {"rel_path": "个人上传与笔记/正常说明.md", "title": "正常说明.md", "ext": ".md", "content_text": "迎峰度夏方案"},
        ],
        prune_missing=True,
    )
    assert sync_res["synced"] == 1
    assert [it["rel_path"] for it in library.search_personal("alice", "")] == ["个人上传与笔记/正常说明.md"]
    assert library.search_personal("alice", "个人分析库") == []
    browsed = library.browse_index("alice")
    assert [d["rel_path"] for d in browsed["documents"]] == ["个人上传与笔记/正常说明.md"]


