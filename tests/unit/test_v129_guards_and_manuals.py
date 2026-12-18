"""回归单测：跨节点附件持久化与缺失自愈守卫、静噪中文对话过程、四本分角色手册（v1.2.9）。"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_attachment_guard_real_node_self_healing(tmp_path: Path):
    """在真实 Node 运行时验证 dsh-web-attachment-guard.mjs 的 pre-request、session/event 与错误兜底自动 offload。"""
    guard_path = (REPO_ROOT / "deploy/instance/dsh-web-attachment-guard.mjs").as_uri()
    valid_img = tmp_path / "valid.png"
    valid_img.write_bytes(b"\x89PNG\r\n\x1a\nvalid-image-bytes")
    empty_img = tmp_path / "empty.png"
    empty_img.write_bytes(b"")
    missing_img = tmp_path / "missing.png"

    script = f"""
import assert from 'node:assert/strict';
import * as guard from {json.dumps(guard_path)};

const listeners = new Map();
const appended = [];
const attachments = {{
  imageHostPath(ref) {{
    if (!ref || !ref.attachmentId) return '';
    if (ref.attachmentId === 'valid') return {json.dumps(str(valid_img))};
    if (ref.attachmentId === 'empty') return {json.dumps(str(empty_img))};
    if (ref.attachmentId === 'missing') return {json.dumps(str(missing_img))};
    return '';
  }},
}};

const events = new Map([
  [1, {{
    seq: 1,
    type: 'user/message',
    data: {{
      role: 'user',
      content: [
        {{ type: 'text', text: '请分析这几张图' }},
        {{ type: 'image', attachment: {{ attachmentId: 'valid' }} }},
        {{ type: 'image', data: 'data:image/png;base64,iVBORw0KGgo=' }},
        {{ type: 'image', attachment: {{ attachmentId: 'missing' }} }},
        {{ type: 'image', attachment: {{ attachmentId: 'empty' }} }},
        {{ type: 'image', offloaded: true, attachment: {{ attachmentId: 'missing' }} }},
      ],
    }},
  }}],
  [2, {{
    seq: 2,
    type: 'tool/result',
    data: {{
      message: {{
        role: 'tool',
        content: [
          {{ type: 'image', attachment: {{ attachmentId: 'missing' }} }},
        ],
      }},
    }},
  }}],
]);

const session = {{
  id: 'sess-test-1',
  surface: {{ nodes: [1, 2] }},
  eventAt(seq) {{ return events.get(seq) || null; }},
  append(type, data) {{
    appended.push({{ type, data }});
    // 模拟真实 DSH 将对应图片标记为 offloaded
    if (type === 'image/offload') {{
      for (const t of data.targets) {{
        const ev = events.get(t.seq);
        const msg = ev.type === 'user/message' ? ev.data : ev.data.message;
        let idx = 0;
        for (const b of msg.content) {{
          if (b && b.type === 'image') {{
            if (t.imageIndexes.includes(idx)) b.offloaded = true;
            idx += 1;
          }}
        }}
      }}
    }}
  }},
}};

const ctx = {{
  attachments,
  on(eventName, fn, opts) {{
    listeners.set(eventName, {{ fn, opts: opts || {{}} }});
    return () => listeners.delete(eventName);
  }},
  effect() {{}},
}};

guard.apply(ctx);
assert.equal(listeners.get('agent/request').opts.prepend, true);

// 1. agent/request 预检应一次性卸载 seq=1 的第 2、3 张坏图（保留第 0 张磁盘有效图与第 1 张内联图）以及 seq=2 的第 0 张坏图
let nextCalled = false;
listeners.get('agent/request').fn({{ agent: {{ session }}, signal: {{ aborted: false }} }}, () => {{ nextCalled = true; }});
assert.equal(nextCalled, true);
assert.equal(appended.length, 1);
assert.equal(appended[0].type, 'image/offload');
assert.deepEqual(appended[0].data.targets, [
  {{ seq: 1, imageIndexes: [2, 3] }},
  {{ seq: 2, imageIndexes: [0] }},
]);

// 再次调用应为幂等（不再重复 append）
listeners.get('agent/request').fn({{ agent: {{ session }}, signal: {{ aborted: false }} }}, () => {{}});
assert.equal(appended.length, 1);

// 2. session/event 遇到新写入坏图应立刻卸载
events.set(3, {{
  seq: 3,
  type: 'tool/result',
  data: {{ message: {{ role: 'tool', content: [{{ type: 'image', attachment: {{ attachmentId: 'missing' }} }}] }} }},
}});
session.surface.nodes.push(3);
listeners.get('session/event').fn(session, events.get(3));
assert.equal(appended.length, 2);
assert.deepEqual(appended[1].data.targets, [{{ seq: 3, imageIndexes: [0] }}]);

// 3. agent/request-error 兜底应返回 retry
events.set(4, {{
  seq: 4,
  type: 'user/message',
  data: {{ role: 'user', content: [{{ type: 'image', attachment: {{ attachmentId: 'missing' }} }}] }},
}});
session.surface.nodes.push(4);
const retryRes = await listeners.get('agent/request-error').fn(
  {{ agent: {{ session }}, signal: {{ aborted: false }}, failure: {{ code: 'ATTACHMENT_NOT_FOUND', message: 'Attachment object is missing.' }} }},
  () => null,
);
assert.deepEqual(retryRes, {{ kind: 'retry' }});

// 4. compaction/summary-error 兜底应返回 true
events.set(5, {{
  seq: 5,
  type: 'user/message',
  data: {{ role: 'user', content: [{{ type: 'image', attachment: {{ attachmentId: 'missing' }} }}] }},
}});
session.surface.nodes.push(5);
const sumRes = listeners.get('compaction/summary-error').fn(
  {{ session, sourceEventSeqs: [5], signal: {{ aborted: false }}, error: {{ message: 'Attachment object is missing.' }} }},
  () => false,
);
assert.equal(sumRes, true);
console.log('ATTACHMENT_GUARD_OK');
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"stderr={proc.stderr}\nstdout={proc.stdout}"
    assert "ATTACHMENT_GUARD_OK" in proc.stdout


def test_quiet_chinese_chat_chrome_and_language_guard_extra_rules():
    """验证对话过程静噪、英文注入源与附件报错中文化、以及 dsh-language-guard extraRules 升级。"""
    css_file = REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src/hostCleanupCss.js"
    css_src = css_file.read_text("utf-8")
    assert 'data-dsh-routine-ctx="1"' in css_src
    assert "data-dsh-source-zh" in css_src
    assert "data-dsh-err-zh" in css_src
    assert '[data-variant="think"]:not([data-expanded])' in css_src

    css_js = css_file.as_uri()
    script = f"""
import assert from 'node:assert/strict';
import {{ enhanceChatProcessChrome }} from {json.dumps(css_js)};

class FakeEl {{
  constructor(tag, cls = '', text = '', parent = null, attrs = {{}}) {{
    this.tagName = tag;
    this.className = cls;
    this.textContent = text;
    this.parentElement = parent;
    this.children = [];
    this.attrs = {{ ...attrs }};
    if (parent) parent.children.push(this);
  }}
  get childElementCount() {{ return this.children.length; }}
  hasAttribute(k) {{ return Object.prototype.hasOwnProperty.call(this.attrs, k); }}
  getAttribute(k) {{ return this.hasAttribute(k) ? this.attrs[k] : null; }}
  setAttribute(k, v) {{ this.attrs[k] = String(v); }}
  removeAttribute(k) {{ delete this.attrs[k]; }}
  closest(sel) {{
    let cur = this;
    while (cur) {{
      if (sel.includes('trajectory') && String(cur.className).toLowerCase().includes('trajectory')) return cur;
      if (sel.includes('_root') && String(cur.className).includes('_root')) return cur;
      cur = cur.parentElement;
    }}
    return null;
  }}
  querySelector(sel) {{
    return this.querySelectorAll(sel)[0] || null;
  }}
  querySelectorAll(sel) {{
    const out = [];
    const walk = (node) => {{
      for (const ch of node.children) {{
        let hit = false;
        if (sel.includes('[data-context-source]') && ch.hasAttribute('data-context-source')) hit = true;
        if (sel.includes('[data-context-recall-icon]') && ch.hasAttribute('data-context-recall-icon')) hit = true;
        if (sel.includes('[data-turn-process]') && (ch.hasAttribute('data-turn-process') || String(ch.className).includes('ContextInjectionRow'))) hit = true;
        if (sel.includes('_turnErrorMessage') && String(ch.className).includes('_turnErrorMessage')) hit = true;
        if (hit) out.push(ch);
        walk(ch);
      }}
    }};
    walk(this);
    return out;
  }}
}}

const root = new FakeEl('DIV', 'chat-root');
// 模拟真实宿主 CSS Modules 类名同时命中 [class*="_root"] 与 [class*="ContextInjectionRow"]
const rowTime = new FakeEl('DIV', 'ContextInjectionRow_root__abc', '上下文注入 · time-context', root);
const spanTime = new FakeEl('SPAN', '_source_1', 'time-context', rowTime, {{ 'data-context-source': '1' }});

const rowStandalone = new FakeEl('BUTTON', 'TurnProcess_1', '已注入上下文', root, {{
  'data-turn-process': '1',
  'data-turn-process-tool-calls': '0',
  'data-turn-process-subagents': '0',
}});

const rowRecall = new FakeEl('DIV', '_root_3', '跨会话召回 · meow-memory', root);
new FakeEl('SPAN', '_icon', '', rowRecall, {{ 'data-context-recall-icon': '1' }});
new FakeEl('SPAN', '_source_3', 'meow-memory', rowRecall, {{ 'data-context-source': '1' }});

const trajRoot = new FakeEl('DIV', '_trajectory_box', '', root);
const rowTrajTime = new FakeEl('DIV', '_root_4', '上下文注入 · time-context', trajRoot);
new FakeEl('SPAN', '_source_4', 'time-context', rowTrajTime, {{ 'data-context-source': '1' }});

const errEl = new FakeEl('SPAN', '_turnErrorMessage_1', 'Attachment object is missing.', root);

enhanceChatProcessChrome(root);

assert.equal(rowTime.getAttribute('data-dsh-routine-ctx'), '1');
assert.equal(spanTime.getAttribute('data-dsh-source-zh'), '当前时间');
assert.equal(rowStandalone.getAttribute('data-dsh-routine-ctx'), '1');
assert.equal(rowRecall.getAttribute('data-dsh-routine-ctx'), null);
assert.equal(rowTrajTime.getAttribute('data-dsh-routine-ctx'), null);
assert.equal(
  errEl.getAttribute('data-dsh-err-zh'),
  '历史图片附件原文件已缺失，已触发自动跳过保护；如本轮仍中断，请重新发送或新建会话。',
);

// 流式动态更新与 React 节点复用：后续产生工具调用或更换报错文本后，必须双向清理旧标记，绝不永久隐藏或盖死新报错
rowStandalone.setAttribute('data-turn-process-tool-calls', '1');
rowStandalone.textContent = '已调用工具';
errEl.textContent = 'HTTP 502 Bad Gateway';
spanTime.textContent = 'custom-unknown-source';
enhanceChatProcessChrome(root);
assert.equal(rowStandalone.getAttribute('data-dsh-routine-ctx'), null);
assert.equal(errEl.getAttribute('data-dsh-err-zh'), null);
assert.equal(spanTime.getAttribute('data-dsh-source-zh'), null);
console.log('QUIET_CHROME_OK');
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"stderr={proc.stderr}\nstdout={proc.stdout}"
    assert "QUIET_CHROME_OK" in proc.stdout

    cb_py = (REPO_ROOT / "deploy/instance/community-bundles.py").read_text("utf-8")
    assert "_INTRANET_SANITIZE_REV = 24" in cb_py
    assert "_DSH_LANGUAGE_GUARD_EXTRA_RULES" in cb_py
    assert "extraRules:" in cb_py


def test_cross_node_attachments_symlink_and_four_role_manuals():
    """验证 start.sh 附件软链、admin-patch/Dockerfile 挂载以及四本分角色手册正交交付。"""
    start_sh = (REPO_ROOT / "deploy/instance/start.sh").read_text("utf-8")
    admin_patch = (REPO_ROOT / "deploy/instance/admin-patch.mjs").read_text("utf-8")
    dockerfile = (REPO_ROOT / "deploy/instance/Dockerfile").read_text("utf-8")
    nav_client = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src/client.jsx").read_text("utf-8")

    assert "for _sub in sessions storages custom-presets skills attachments memory; do" in start_sh
    assert "直接响应优先与过程静噪" in start_sh
    assert "dsh-web-attachment-guard.mjs" in admin_patch
    assert "dsh-web-attachment-guard.mjs" in dockerfile
    assert "data-dsh-transcript-view" in nav_client

    # 四本分角色手册（.md + .docx）全部就绪，旧混编手册已清零
    for rel in (
        "docs/user-manual.md",
        "docs/渝电小信-普通员工办公使用手册.docx",
        "docs/admin-manual.md",
        "docs/渝电小信-运营管理员治理手册.docx",
        "docs/scenario-onboarding.md",
        "docs/渝电小信-业务场景开发与迁入手册.docx",
        "docs/deployment.md",
        "docs/渝电小信-部署升级与跨节点运维手册.docx",
    ):
        assert (REPO_ROOT / rel).is_file(), f"缺少预期分角色手册产物: {rel}"

    for retired in (
        "docs/manual.md",
        "docs/DSH平台操作手册.docx",
        "docs/DSH平台快速上手与常见问答.md",
        "docs/DSH平台快速上手与常见问答.docx",
        "docs/DSH平台场景接入手册.docx",
        "docs/DSH平台部署与跨节点运维手册.docx",
        "tools/build_platform_manual.py",
        "tools/build_platform_quickstart.py",
    ):
        assert not (REPO_ROOT / retired).exists(), f"已退役旧手册产物未清零: {retired}"


def test_builtin_showcase_triads_and_generic_preload_engine(monkeypatch, tmp_path: Path):
    """验证 27 项内置能力全部自带预置展陈三件套（绝不覆盖管理员自传素材）以及通用 preload 装载引擎幂等运行。"""
    import importlib
    import importlib.util
    import sys
    import zipfile
    from sqlalchemy import text
    from starlette.testclient import TestClient

    if str(REPO_ROOT / "deploy/platform") not in sys.path:
        sys.path.insert(0, str(REPO_ROOT / "deploy/platform"))

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'pf-showcase.sqlite').as_posix()}")
    monkeypatch.setenv("DSH_IDP", "isc")
    monkeypatch.setenv("DSH_PLATFORM_ADMINS", "admin")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://127.0.0.1:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "test-hub-tok-preload")
    monkeypatch.setenv("JUPYTERHUB_SERVICE_PREFIX", "/services/platform/")
    monkeypatch.setenv("JUPYTERHUB_OAUTH_CALLBACK_URL", "/services/platform/oauth_callback")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "test-secret-showcase")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "svc-tok-showcase")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "http://127.0.0.1:31081")
    monkeypatch.setenv("DSH_ADMIN_USER", "admin")

    import app.main as main_mod

    importlib.reload(main_mod)
    with main_mod.engine.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS isc_users (user_id TEXT PRIMARY KEY, login_name TEXT, real_name TEXT, user_status TEXT, bizorg_id TEXT, position_name TEXT, position_code TEXT DEFAULT '', duty TEXT DEFAULT '', employ_no TEXT DEFAULT '', base_org_id TEXT DEFAULT '', email TEXT DEFAULT '', mobile TEXT DEFAULT '', job TEXT DEFAULT '', is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"))
        conn.execute(text("CREATE TABLE IF NOT EXISTS isc_bizorgs (bizorg_id TEXT PRIMARY KEY, bizorg_name TEXT, parent_bizorg_id TEXT, bizorg_type TEXT, bizorg_code TEXT DEFAULT '', short_name TEXT DEFAULT '', bizorg_catlog TEXT DEFAULT '', sort_no TEXT DEFAULT '', base_org_code TEXT DEFAULT '', bizorg_desc TEXT DEFAULT '', is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"))
        conn.execute(text("CREATE TABLE IF NOT EXISTS isc_user_orgs (user_id TEXT, bizorg_id TEXT, is_primary INTEGER DEFAULT 0, update_date TEXT DEFAULT '', PRIMARY KEY (user_id, bizorg_id))"))
        conn.execute(text("CREATE TABLE IF NOT EXISTS seen_users (username TEXT PRIMARY KEY, source TEXT, last_seen TEXT)"))
    from app.foundation import IscSyncStore, RoleStore

    IscSyncStore(main_mod.engine).apply("syncUser", [{"USER_ID": "u_admin", "LOGIN_NAME": "admin", "REAL_NAME": "管理员", "USER_STATUS": "1"}])
    main_mod._seed_internal_roles()
    RoleStore(main_mod.engine).grant("admin", "platform-admin")
    main_mod.egress_store.add_rule("admin", "10.1.2.3:9000", rule_type="allow", description="测试预装 MCP")
    tc = TestClient(main_mod.app)
    tc.__enter__()
    adm_h = {"Cookie": f"dsh-platform-session={main_mod.signer.dumps({'u': 'admin'})}"}

    # 1. 未预置内建展陈素材时，全部 27 项内置能力无 404 死链；
    #    且 seed_builtins() 具备幂等自愈能力：自动清理已移除的 /builtin/ 死链，100% 保留管理员自定义上传媒体；
    #    当本地/测试存在 catalog-showcase 文件时，_builtin_showcase_media() 与 /api/catalog-media/builtin/* 正常工作（含 HTTP 206）。
    import app.catalog as catalog_mod

    all_items = main_mod.catalog_store.list_all()
    builtins = [r for r in all_items if r.get("source") == "builtin"]
    assert len(builtins) == 27
    for row in builtins:
        assert not row["demo_video_url"].startswith("/services/platform/api/catalog-media/builtin/"), row["item"]
        assert not row["manual_url"].startswith("/services/platform/api/catalog-media/builtin/"), row["item"]
        assert not any(u.startswith("/services/platform/api/catalog-media/builtin/") for u in row["screenshots"]), row["item"]

    # 1a. 注入历史库中的失效 /builtin/ 链接 + 1 条管理员自定义视频/截图，seed_builtins() 应仅清理失效 /builtin/ 链接
    custom_vid = "/services/platform/api/catalog-media/skill-sgcc-word/video-custom123456.mp4"
    custom_shot = "/services/platform/api/catalog-media/skill-sgcc-word/shot-custom.png"
    main_mod.catalog_store.update_acl(
        "skill-sgcc-word",
        actor="admin",
        demo_video_url=custom_vid,
        manual_url="/services/platform/api/catalog-media/builtin/skill-sgcc-word/manual.pdf",
        screenshots=[
            "/services/platform/api/catalog-media/builtin/skill-sgcc-word/screenshot-01.png",
            custom_shot,
        ],
    )
    main_mod.catalog_store.update_acl(
        "skill-pdf-toolkit",
        actor="admin",
        demo_video_url="/services/platform/api/catalog-media/builtin/skill-pdf-toolkit/demo.mp4",
        manual_url="/services/platform/api/catalog-media/builtin/skill-pdf-toolkit/manual.pdf",
        screenshots=["/services/platform/api/catalog-media/builtin/skill-pdf-toolkit/screenshot-01.png"],
    )
    main_mod.catalog_store.seed_builtins()
    word_after = main_mod.catalog_store.get_item("skill-sgcc-word")
    assert word_after["demo_video_url"] == custom_vid
    assert word_after["manual_url"] == ""
    assert word_after["screenshots"] == [custom_shot]
    pdf_after = main_mod.catalog_store.get_item("skill-pdf-toolkit")
    assert pdf_after["demo_video_url"] == ""
    assert pdf_after["manual_url"] == ""
    assert pdf_after["screenshots"] == []

    # 1b. 当 catalog-showcase 目录存在真实文件时（通过 tmp_path + monkeypatch 模拟），_builtin_showcase_media 与流式下载完整生效
    fake_showcase = tmp_path / "catalog-showcase"
    sample_dir = fake_showcase / "skill-pdf-toolkit"
    sample_dir.mkdir(parents=True)
    (sample_dir / "demo.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"0" * 2048)
    (sample_dir / "manual.pdf").write_bytes(b"%PDF-1.4\n%fake\n")
    (sample_dir / "screenshot-01.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"1" * 64)
    (sample_dir / "screenshot-02.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"2" * 64)
    monkeypatch.setattr(catalog_mod, "_bundled_showcase_root", lambda: fake_showcase.resolve())

    main_mod.catalog_store.seed_builtins()
    sample = main_mod.catalog_store.get_item("skill-pdf-toolkit")
    assert sample["demo_video_url"] == "/services/platform/api/catalog-media/builtin/skill-pdf-toolkit/demo.mp4"
    assert sample["manual_url"] == "/services/platform/api/catalog-media/builtin/skill-pdf-toolkit/manual.pdf"
    assert len(sample["screenshots"]) == 2
    r_pdf = tc.get(sample["manual_url"], headers=adm_h)
    assert r_pdf.status_code == 200 and r_pdf.headers["content-type"].startswith("application/pdf")
    r_vid = tc.get(sample["demo_video_url"], headers={**adm_h, "Range": "bytes=0-1023"})
    assert r_vid.status_code == 206 and r_vid.headers["content-range"].startswith("bytes 0-1023/")
    r_shot = tc.get(sample["screenshots"][0], headers=adm_h)
    assert r_shot.status_code == 200 and r_shot.headers["content-type"].startswith("image/png")

    # 管理员自定义展陈链接在 seed_builtins() 重复运行后绝对不被覆盖
    assert main_mod.catalog_store.get_item("skill-sgcc-word")["demo_video_url"] == custom_vid

    # 2. 通用离线预装装载器 preload-tool.py 幂等导入 skills/.zip + mcps/.json + presets/.json + services/.json
    preload_dir = tmp_path / "preload"
    for sub in ("skills", "mcps", "presets", "services"):
        (preload_dir / sub).mkdir(parents=True)

    sk_zip = preload_dir / "skills" / "demo-check.zip"
    with zipfile.ZipFile(sk_zip, "w") as zf:
        zf.writestr(
            "demo-check/SKILL.md",
            "---\nname: demo-check\ndescription: 通用预装测试技能\n---\n\n# 演示技能\n",
        )
        zf.writestr("demo-check/scripts/run.py", "print('ok')\n")

    (preload_dir / "mcps" / "sample-mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "sample-monitor": {
                        "title": "示例监控连接器",
                        "transport": "streamable_http",
                        "url": "http://10.1.2.3:9000/mcp",
                        "headers": {"Authorization": "Bearer ${MISSING_OPT_TOK}"},
                    }
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (preload_dir / "presets" / "demo-agent.json").write_text(
        json.dumps(
            {
                "item": "preset-demo-agent",
                "title": "示例专项专员",
                "description": "测试通用预装专员",
                "roleTitle": "专项分析",
                "avatarChar": "专",
                "systemPrompt": "你是示例专项分析助手，按标准流程协助核对台账并输出结构化结论。",
                "skills": ["demo-check"],
                "mcps": ["platform", "mcp-sample-monitor"],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (preload_dir / "services" / "services.json").write_text(
        json.dumps(
            {
                "http_services": [
                    {
                        "id": "demo-ocr",
                        "title": "演示视觉服务",
                        "urls": ["http://10.9.9.9:8020/v1"],
                        "headers": {"X-Test-Key": "${TEST_SVC_KEY}", "X-Missing": "${UNSET_VAR}"},
                    }
                ],
                "capability_bindings": {
                    "speech_asr": {"target_type": "service", "service_id": "demo-ocr", "path": "/audio/transcriptions"},
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    spec = importlib.util.spec_from_file_location("preload_tool_mod", REPO_ROOT / "deploy/preload-tool.py")
    assert spec is not None and spec.loader is not None
    preload_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(preload_mod)

    def _tc_req(method: str, path: str, *, json_body=None, raw_bytes=None, content_type=None):
        hdrs = dict(adm_h)
        if content_type:
            hdrs["Content-Type"] = content_type
        resp = tc.request(method, path, json=json_body, content=raw_bytes, headers=hdrs)
        try:
            return resp.status_code, resp.json()
        except Exception:
            return resp.status_code, {"raw": resp.text}

    res1 = preload_mod.apply_preload_bundle(
        preload_dir,
        http_request=_tc_req,
        default_visibility="assigned",
        env_map={"TEST_SVC_KEY": "secret-val-123"},
    )
    assert res1["ok"] is True, res1
    assert len(res1["skills"]) == 1 and res1["skills"][0]["item"] == "demo-check"
    assert len(res1["mcps"]) == 1 and res1["mcps"][0]["item"] == "mcp-sample-monitor"
    assert len(res1["presets"]) == 1 and res1["presets"][0]["item"] == "preset-demo-agent"
    assert main_mod.catalog_store.get_item("demo-check")["visibility_mode"] == "assigned"
    assert main_mod.catalog_store.get_item("preset-demo-agent")["visibility_mode"] == "assigned"
    # 环境变量未设置时必须告警跳过，绝不写入字面量 ${UNSET_VAR}
    svc_def = main_mod.open_capability_registry.get_definition("demo-ocr")
    assert svc_def is not None
    assert (svc_def.get("headers") or {}).get("X-Test-Key") == "secret-val-123"
    assert "X-Missing" not in (svc_def.get("headers") or {})
    assert any("UNSET_VAR" in w for w in res1["warnings"])

    # 未设置变量时绝不写入 "Bearer " 残缺前缀，且管理员改过的可见策略在二次重跑时必须保留
    mcp_saved = main_mod.catalog_store.get_item("mcp-sample-monitor")
    assert mcp_saved is not None
    assert "Authorization" not in ((mcp_saved.get("spec") or {}).get("mcp") or {}).get("headers", {})
    main_mod.catalog_store.update_acl("demo-check", actor="admin", visibility_mode="public", default_enabled=True)

    # 二次重复运行保持 100% 幂等：不覆写管理员已放开的可见策略，也不清空已存密文请求头（即使环境变量缺席）
    res2 = preload_mod.apply_preload_bundle(
        preload_dir,
        http_request=_tc_req,
        default_visibility="assigned",
        env_map={},
    )
    assert res2["ok"] is True, res2
    assert main_mod.catalog_store.get_item("demo-check")["visibility_mode"] == "public"
    assert main_mod.catalog_store.get_item("demo-check")["default_enabled"] is True
    svc_def_after = main_mod.open_capability_registry.get_definition("demo-ocr")
    assert (svc_def_after.get("headers") or {}).get("X-Test-Key") == "secret-val-123"
    assert len([r for r in main_mod.catalog_store.list_all() if r["item"] == "demo-check"]) == 1
    tc.__exit__(None, None, None)


def test_library_direct_folder_upload_helpers_and_host_security(tmp_path: Path):
    """验证资料库直接上传文件夹（目录选择 + 拖拽递归展开 + 系统垃圾过滤 + 多级路径安全校验 + 防穿越/深层拦截）。"""
    helper_js = (REPO_ROOT / "deploy/instance/plugins/dsh-web-library/src/folderUpload.js").as_uri()
    host_js = (REPO_ROOT / "deploy/instance/plugins/dsh-web-library/host.js").as_uri()
    ws_root = tmp_path / "ws"
    ws_root.mkdir()

    script = f"""
import assert from 'node:assert/strict';
import {{
  extractPickerUploadBatch,
  extractDropUploadBatch,
  isIgnoredUploadPath,
}} from {json.dumps(helper_js)};
import {{ resolveUploadTarget }} from {json.dumps(host_js)};

// 1. 系统垃圾/隐藏/临时文件过滤
assert.equal(isIgnoredUploadPath('季度汇报/.DS_Store'), true);
assert.equal(isIgnoredUploadPath('季度汇报/子目录/~$预算表.xlsx'), true);
assert.equal(isIgnoredUploadPath('季度汇报/.git/config'), true);
assert.equal(isIgnoredUploadPath('季度汇报/Thumbs.db'), true);
assert.equal(isIgnoredUploadPath('季度汇报/附件/明细.xlsx'), false);

// 2. webkitdirectory 选择器批量解析
const pickerBatch = extractPickerUploadBatch([
  {{ name: '.DS_Store', webkitRelativePath: '季度汇报/.DS_Store', size: 120 }},
  {{ name: '总报告.docx', webkitRelativePath: '季度汇报/总报告.docx', size: 2048 }},
  {{ name: '附表1.xlsx', webkitRelativePath: '季度汇报/附表/2026/附表1.xlsx', size: 4096 }},
]);
assert.equal(pickerBatch.isFolderBatch, true);
assert.equal(pickerBatch.topFolderName, '季度汇报');
assert.equal(pickerBatch.ignoredCount, 1);
assert.equal(pickerBatch.entries.length, 2);
assert.equal(pickerBatch.entries[1].relativePath, '季度汇报/附表/2026/附表1.xlsx');

// 3. 拖拽目录 webkitGetAsEntry（含分批 readEntries 超过单批上限 + 空叶目录保留）
const mkFileEntry = (name) => ({{
  name,
  isFile: true,
  isDirectory: false,
  file(cb) {{ cb({{ name, size: 10 }}); }},
}});
const mkDirEntry = (name, batches) => ({{
  name,
  isFile: false,
  isDirectory: true,
  createReader() {{
    let idx = 0;
    return {{
      readEntries(cb) {{
        const next = idx < batches.length ? batches[idx++] : [];
        cb(next);
      }},
    }};
  }},
}});
const dropBatch = await extractDropUploadBatch({{
  items: [{{
    webkitGetAsEntry() {{
      return mkDirEntry('台账资料', [
        [mkFileEntry('说明.pdf'), mkFileEntry('.DS_Store')],
        [mkDirEntry('空子目录', [[]]), mkDirEntry('明细', [[mkFileEntry('数据.xlsx')]])],
      ]);
    }},
  }}],
}});
assert.equal(dropBatch.isFolderBatch, true);
assert.equal(dropBatch.topFolderName, '台账资料');
assert.equal(dropBatch.ignoredCount, 1);
assert.deepEqual(dropBatch.emptyDirs, ['台账资料/空子目录']);
assert.deepEqual(dropBatch.entries.map((e) => e.relativePath), ['台账资料/说明.pdf', '台账资料/明细/数据.xlsx']);

// 4. host.js resolveUploadTarget：根级上传保留顶层文件夹；子目录上传拼接至所选目录；越权与超深拦截
const rootFolderRes = resolveUploadTarget({json.dumps(str(ws_root))}, '', '附表1.xlsx', '季度汇报/附表/附表1.xlsx');
assert.equal(rootFolderRes.parentRel, '季度汇报/附表');
assert.equal(rootFolderRes.safeName, '附表1.xlsx');
assert.equal(rootFolderRes.isRootFolderUpload, true);

const nestedRes = resolveUploadTarget({json.dumps(str(ws_root))}, '项目归档', '附表1.xlsx', '季度汇报/附表/附表1.xlsx');
assert.equal(nestedRes.parentRel, '项目归档/季度汇报/附表');
assert.equal(nestedRes.isRootFolderUpload, false);

const plainFileRes = resolveUploadTarget({json.dumps(str(ws_root))}, '', '说明.docx', '');
assert.equal(plainFileRes.parentRel, '个人上传与笔记');
assert.equal(plainFileRes.isFolderUpload, false);

assert.throws(() => resolveUploadTarget({json.dumps(str(ws_root))}, '', 'a.txt', '../evil/a.txt'), /非法相对路径段/);
assert.throws(() => resolveUploadTarget({json.dumps(str(ws_root))}, '', 'a.txt', ' .git /hooks/a.txt'), /隐藏目录不可上传/);
const slashRootRes = resolveUploadTarget({json.dumps(str(ws_root))}, '/', 'a.txt', '目录A/a.txt');
assert.equal(slashRootRes.isRootFolderUpload, true);
const tooDeep = Array.from({{ length: 14 }}, (_, i) => `d${{i}}`).join('/') + '/a.txt';
assert.throws(() => resolveUploadTarget({json.dumps(str(ws_root))}, '', 'a.txt', tooDeep), /层级过深/);
console.log('FOLDER_UPLOAD_OK');
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"stderr={proc.stderr}\nstdout={proc.stdout}"
    assert "FOLDER_UPLOAD_OK" in proc.stdout
    lib_page = (REPO_ROOT / "deploy/instance/plugins/dsh-web-library/src/LibraryPage.jsx").read_text("utf-8")
    assert 'data-testid="lib-upload-split"' in lib_page
    assert 'data-testid="lib-upload-more-btn"' in lib_page
    assert 'testId="lib-upload-menu"' in lib_page
    assert 'data-testid="lib-doc-toolbox-btn"' not in lib_page
    assert "上传文件夹" in lib_page and "上传文件" in lib_page
    assert "webkitdirectory" in lib_page
    eq_bar = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/composer/EquipmentBar.jsx").read_text("utf-8")
    assert "composer-attach-menu" in eq_bar
    assert "q-attach-pop" in eq_bar
    assert "composer-attach-files-btn" in eq_bar
    assert "composer-attach-folder-btn" in eq_bar
    assert "composer-cite-library-btn" in eq_bar
    assert "从资料库引用" in eq_bar
    assert "__dshPickFolderForChat" in eq_bar
    assert "__dshHandleChatFolderDrop" in eq_bar
    kb_panel = (REPO_ROOT / "deploy/instance/plugins/dsh-web-library/src/kb/CompanyKbPanel.jsx").read_text("utf-8")
    assert "管理专属 Token" in kb_panel
    assert "个人专属 Token" not in kb_panel
    kb_modal = (REPO_ROOT / "deploy/instance/ui-kit/src/kbTokensModal.jsx").read_text("utf-8")
    assert "管理专属 Token（支持绑定多个）" in kb_modal
    assert "个人专属" not in kb_modal
    ws_editor = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/workshop/WorkshopEditorPage.jsx").read_text("utf-8")
    assert "管理专属 Token" in ws_editor
    assert "管理我的专属知识令牌" not in ws_editor
    market_host = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/host.js").read_text("utf-8")
    assert "skills: Array.isArray(p.skills) ? filterInstalledSkillIds(p.skills) : undefined" in market_host
