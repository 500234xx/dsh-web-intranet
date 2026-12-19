"""v1.2.10 综合回归单测：
1. 通用 Excel 批处理技能（excel_processor.py：merge / split / analyze / diff）；
2. 国网内网邮箱单插件合一（dsh-sgcc-sso-auth-2.0.0.tgz 原生随包注册 sgcc-intranet-mail）与 27 项内置能力正交矩阵；
3. 纯协议级思考控制（6 种 thinking_protocol + thinking_budget + 逐字段有序降级 + 节点拒绝字段缓存 + 思考链探测，零 Prompt hack）；
4. 工具箱详情抽屉全内页 <Modal size="xl"> 弹窗预览（零新标签页外跳）。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import types

import openpyxl
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
PLATFORM_DIR = REPO_ROOT / "deploy/platform"
if str(PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(PLATFORM_DIR))

EXCEL_SCRIPT = (
    REPO_ROOT
    / "deploy/platform/app/builtin_scripts/excel_processor/scripts/excel_processor.py"
)


def _make_xlsx(path: Path, headers: list[str], rows: list[list[object]], sheet_name: str = "Sheet1") -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_name
    ws.append(headers)
    for row in rows:
        ws.append(row)
    wb.save(path)
    return path


def test_excel_processor_all_four_subcommands(tmp_path: Path):
    """验证 skill-excel-processor 的 merge / split / analyze / diff 四项确定性子命令闭环。"""
    f1 = _make_xlsx(
        tmp_path / "dept_a.xlsx",
        ["项目编码", "部门", "预算金额", "进度"],
        [
            ["P001", "运检部", 120.5, 80],
            ["P002", "运检部", 80.0, 100],
        ],
    )
    f2 = _make_xlsx(
        tmp_path / "dept_b.xlsx",
        ["项目编码", "部门", "预算金额", "进度"],
        [
            ["P003", "数字化部", 200.0, 60],
            ["P003", "数字化部", 200.0, 60],  # 刻意造一条重复行供 analyze 去重验证
        ],
    )

    # 1) merge
    merged_out = tmp_path / "merged.xlsx"
    res_merge = subprocess.run(
        [sys.executable, str(EXCEL_SCRIPT), "merge", "--inputs", str(f1), str(f2), "--out", str(merged_out), "--add-source"],
        capture_output=True,
        text=True,
        check=True,
    )
    m_info = json.loads(res_merge.stdout)
    assert m_info["ok"] is True
    assert m_info["total_rows"] == 4
    wb_m = openpyxl.load_workbook(merged_out, data_only=True)
    ws_m = wb_m.active
    assert ws_m.cell(1, 1).value == "来源文件"
    assert ws_m.max_row == 5  # 1 header + 4 rows

    # 2) split
    split_dir = tmp_path / "split_files"
    res_split = subprocess.run(
        [sys.executable, str(EXCEL_SCRIPT), "split", "--input", str(merged_out), "--by", "部门", "--out-dir", str(split_dir)],
        capture_output=True,
        text=True,
        check=True,
    )
    s_info = json.loads(res_split.stdout)
    assert s_info["ok"] is True
    assert s_info["groups_created"] == 2
    assert (split_dir / "运检部.xlsx").is_file()
    assert (split_dir / "数字化部.xlsx").is_file()

    # 3) analyze (dedupe + group-by aggregation)
    analyze_out = tmp_path / "analyzed.xlsx"
    res_ana = subprocess.run(
        [
            sys.executable,
            str(EXCEL_SCRIPT),
            "analyze",
            "--input",
            str(merged_out),
            "--dedup-keys",
            "项目编码",
            "--group-by",
            "部门",
            "--sum-cols",
            "预算金额",
            "--out",
            str(analyze_out),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    a_info = json.loads(res_ana.stdout)
    assert a_info["ok"] is True
    assert a_info["duplicates_removed"] == 1
    assert a_info["cleaned_rows"] == 3
    wb_a = openpyxl.load_workbook(analyze_out, data_only=True)
    assert "汇总统计" in wb_a.sheetnames
    assert "清洗后明细" in wb_a.sheetnames

    # 4) diff (added / removed / changed / formula error)
    old_f = _make_xlsx(
        tmp_path / "old.xlsx",
        ["项目编码", "金额", "备注"],
        [
            ["P001", 100, "正常"],
            ["P002", 200, "待删"],
        ],
    )
    new_f = _make_xlsx(
        tmp_path / "new.xlsx",
        ["项目编码", "金额", "备注"],
        [
            ["P001", 150, "调增"],
            ["P003", "#REF!", "新增带公式错"],
        ],
    )
    diff_out = tmp_path / "diff.xlsx"
    res_diff = subprocess.run(
        [
            sys.executable,
            str(EXCEL_SCRIPT),
            "diff",
            "--old",
            str(old_f),
            "--new",
            str(new_f),
            "--key",
            "项目编码",
            "--out",
            str(diff_out),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    d_info = json.loads(res_diff.stdout)
    assert d_info["ok"] is True
    assert d_info["added_rows"] == 1
    assert d_info["removed_rows"] == 1
    assert d_info["changed_cells"] == 2
    assert d_info["anomalies"] >= 1
    wb_d = openpyxl.load_workbook(diff_out, data_only=True)
    assert wb_d.sheetnames == ["核对摘要", "字段差异明细", "新增行", "减少行", "异常与公式告警"]


def test_v1210_unified_mail_plugin_and_27_builtin_catalog():
    """验证 27 项内置能力矩阵、办公助手更名、网页操作纳管及国网内网邮箱单插件合一（v2.0.0）。"""
    from app.builtin_capabilities import (
        BUILTIN_DIGITAL_EMPLOYEES,
        BUILTIN_GENERAL_MCPS,
        BUILTIN_GENERAL_SKILLS,
    )

    manifest = json.loads((REPO_ROOT / "deploy/plugins-manifest.json").read_text("utf-8"))
    retired = set(manifest.get("retired_builtin_ids") or [])
    assert {"sgcc-intranet-mail", "skill-excel-reconcile", "mcp-sqlite", "mcp-pdf", "mcp-fetch"} <= retired

    preset_std = next(x for x in BUILTIN_DIGITAL_EMPLOYEES if x["item"] == "preset-standard")
    assert preset_std["title"] == "办公助手"
    assert preset_std["spec"]["avatarChar"] == "办"

    skill_ids = [x["item"] for x in BUILTIN_GENERAL_SKILLS]
    assert len(skill_ids) == 7
    assert "skill-excel-processor" in skill_ids
    assert "skill-excel-reconcile" not in skill_ids
    assert "sgcc-intranet-mail" not in skill_ids

    mcp_ids = [x["item"] for x in BUILTIN_GENERAL_MCPS]
    assert mcp_ids == ["browser"]
    assert "mcp-sqlite" not in mcp_ids
    assert "mcp-pdf" not in mcp_ids
    assert "mcp-fetch" not in mcp_ids

    plugins = manifest.get("plugins") or []
    assert len(plugins) == 18
    assert len(BUILTIN_DIGITAL_EMPLOYEES) + len(skill_ids) + len(mcp_ids) + len(plugins) == 28

    sso_entry = next(p for p in plugins if p["id"] == "dsh-sgcc-sso-auth")
    assert sso_entry["version"] == "2.2.0"
    assert "skill:sgcc-intranet-mail" in ((sso_entry.get("surfaces") or {}).get("agent_tools") or [])

    tgz_path = REPO_ROOT / "deploy/instance/vendor-plugins/dsh-sgcc-sso-auth-2.2.0.tgz"
    assert tgz_path.is_file()
    assert not (REPO_ROOT / "deploy/instance/vendor-plugins/dsh-sgcc-sso-auth-1.0.0.tgz").exists()
    assert not (REPO_ROOT / "deploy/instance/vendor-plugins/dsh-sgcc-sso-auth-2.0.0.tgz").exists()
    assert not (REPO_ROOT / "deploy/instance/vendor-plugins/dsh-sgcc-sso-auth-2.1.0.tgz").exists()
    with tarfile.open(tgz_path, "r:gz") as tf:
        names = set(tf.getnames())
        assert "package/package.json" in names
        assert "package/host.js" in names
        assert "package/lib/client.js" in names
        assert "package/skills/sgcc-intranet-mail/SKILL.md" in names
        assert "package/scripts/sgcc_mail_cli.py" in names
        pkg = json.loads(tf.extractfile("package/package.json").read().decode("utf-8"))
        assert pkg["version"] == "2.2.0"
        host_src = tf.extractfile("package/host.js").read().decode("utf-8")
        assert "skills.registerProvider" in host_src
        assert "/api/dsh-sgcc-sso/mfa-send" in host_src
        assert "/api/dsh-sgcc-sso/mfa-verify" in host_src
        assert "/api/dsh-sgcc-sso/import-browser-session" in host_src
        assert "ctx.inject(['skills']" in host_src


def test_protocol_level_thinking_modes_cascade_and_node_cache():
    """验证 6 种协议级思考控制、thinking_budget、逐字段有序降级与节点拒绝字段缓存（零 Prompt hack）。"""
    from app.model_orchestrator import (
        apply_tier_request_overrides,
        clear_node_rejected_fields,
        detect_thinking_output,
        next_fallback_request_overrides,
        normalize_reasoning_effort,
        normalize_thinking_protocol,
    )
    from app.open_gateway import ExactLlmEndpointRouter, dispatch_exact_tier_sync

    clear_node_rejected_fields()

    # 1) dsh-default 出厂默认调优为 medium
    assert normalize_reasoning_effort(None, tier_id="dsh-default") == "medium"
    assert normalize_reasoning_effort(None, tier_id="dsh-fast") == "none"
    assert normalize_thinking_protocol("unknown_proto") == "auto"

    # 2) 各显式 thinking_protocol 严格只发对应协议字段
    for t_proto, expected_key, expected_val in (
        ("openai_effort", "reasoning_effort", "none"),
        ("qwen_chat_template", "chat_template_kwargs", {"enable_thinking": False}),
        ("qwen_enable_thinking", "enable_thinking", False),
        ("ark_thinking", "thinking", {"type": "disabled"}),
    ):
        req, inj = apply_tier_request_overrides(
            {"model": "dsh-fast", "messages": [{"role": "user", "content": "hi"}]},
            {"id": "dsh-fast", "reasoning_effort": "none"},
            {"id": "n1", "upstream": "qwen38", "protocol": "openai", "thinking_protocol": t_proto},
        )
        assert req[expected_key] == expected_val
        assert inj == frozenset({expected_key})

    # none 透传模式绝不注入任何思考参数
    none_req, none_inj = apply_tier_request_overrides(
        {"model": "dsh-fast", "messages": [{"role": "user", "content": "hi"}]},
        {"id": "dsh-fast", "reasoning_effort": "none"},
        {"id": "n1", "upstream": "qwen38", "protocol": "openai", "thinking_protocol": "none"},
    )
    assert none_inj == frozenset()
    assert not any(k in none_req for k in ("reasoning_effort", "chat_template_kwargs", "enable_thinking", "thinking"))

    # thinking_budget 仅对开启思考的档位按协议注入
    bud_req, bud_inj = apply_tier_request_overrides(
        {"model": "dsh-default", "messages": [{"role": "user", "content": "分析"}]},
        {"id": "dsh-default", "reasoning_effort": "medium", "thinking_budget": 2048},
        {"id": "n1", "upstream": "qwen38", "protocol": "openai", "thinking_protocol": "qwen_enable_thinking"},
    )
    assert bud_req["enable_thinking"] is True
    assert bud_req["thinking_budget"] == 2048
    assert bud_inj == frozenset({"enable_thinking", "thinking_budget"})

    ark_bud, _ = apply_tier_request_overrides(
        {"model": "dsh-default", "messages": [{"role": "user", "content": "分析"}]},
        {"id": "dsh-default", "reasoning_effort": "medium", "thinking_budget": 4096},
        {"id": "n2", "upstream": "glm-4.6", "protocol": "openai", "thinking_protocol": "ark_thinking"},
    )
    assert ark_bud["thinking"] == {"type": "enabled"}

    anth_bud, _ = apply_tier_request_overrides(
        {"model": "dsh-default", "messages": [{"role": "user", "content": "分析"}], "max_tokens": 8192},
        {"id": "dsh-default", "reasoning_effort": "medium", "thinking_budget": 4096},
        {"id": "n3", "upstream": "claude-sonnet", "protocol": "anthropic", "thinking_protocol": "auto"},
    )
    assert anth_bud["thinking"] == {"type": "enabled", "budget_tokens": 4096}

    # 3) auto + Qwen 无名 400 逐字段有序降级：先丢 reasoning_effort（保 chat_template_kwargs），再由 chat_template_kwargs 自动切试 enable_thinking=False
    base_req, base_inj = apply_tier_request_overrides(
        {"model": "dsh-fast", "messages": [{"role": "user", "content": "hi"}]},
        {"id": "dsh-fast", "reasoning_effort": "none"},
        {"id": "qwen38", "upstream": "qwen38-flash", "protocol": "openai"},
    )
    step1 = next_fallback_request_overrides(
        base_req, base_inj, "Bad request", is_qwen_family=True, thinking_protocol="auto", effort="none"
    )
    assert step1 is not None
    b1, i1, d1, _ = step1
    assert d1 == frozenset({"reasoning_effort"})
    assert b1["chat_template_kwargs"] == {"enable_thinking": False}

    step2 = next_fallback_request_overrides(
        b1, i1, "Bad request", already_tried_fields=set(base_inj), is_qwen_family=True, thinking_protocol="auto", effort="none"
    )
    assert step2 is not None
    b2, i2, d2, _ = step2
    assert d2 == frozenset({"chat_template_kwargs"})
    assert b2["enable_thinking"] is False
    assert "enable_thinking" in i2

    # context_length_exceeded 属于非参数错误，严禁空耗重试
    assert next_fallback_request_overrides(base_req, base_inj, "context_length_exceeded") is None

    # 4) 端到端 dispatch_exact_tier_sync 逐字段降级 + 节点能力缓存（第二次请求 1 次命中，零多余 RTT）
    sent_bodies: list[dict] = []

    class _FakeClient:
        async def post(self, url, content=b"", headers=None, timeout=None):
            payload = json.loads(content.decode("utf-8"))
            sent_bodies.append(payload)
            if "reasoning_effort" in payload or "chat_template_kwargs" in payload:
                return types.SimpleNamespace(status_code=400, content=b'{"error":"invalid parameter"}')
            return types.SimpleNamespace(
                status_code=200,
                content=b'{"choices":[{"message":{"content":"ok"}}]}',
            )

    router = ExactLlmEndpointRouter()
    node = {
        "id": "tsak-qwen",
        "upstream": "qwen38-flash",
        "protocol": "openai",
        "thinking_protocol": "auto",
        "endpoints": [{"url": "http://10.1.1.1:18064/llm/qwen38/flash", "weight": 10}],
        "auth_mode": "none",
    }
    tier_def = {"id": "dsh-fast", "reasoning_effort": "none", "routing_strategy": "simple-shuffle"}

    r1 = asyncio.run(
        dispatch_exact_tier_sync(
            tier_id="dsh-fast",
            base_req={"model": "dsh-fast", "messages": [{"role": "user", "content": "hi"}]},
            tier_def=tier_def,
            bound_nodes=[node],
            client=_FakeClient(),
            router=router,
        )
    )
    assert r1["ok"] is True
    assert r1["response"].status_code == 200
    assert r1["sent_thinking_params"] == {"enable_thinking": False}
    assert len(sent_bodies) == 3  # attempt1(effort+ctk) -> attempt2(ctk) -> attempt3(enable_thinking=False)

    # 第二次请求命中节点能力缓存：直接首包只发 enable_thinking=False，1 次成功！
    sent_bodies.clear()
    r2 = asyncio.run(
        dispatch_exact_tier_sync(
            tier_id="dsh-fast",
            base_req={"model": "dsh-fast", "messages": [{"role": "user", "content": "hi2"}]},
            tier_def=tier_def,
            bound_nodes=[node],
            client=_FakeClient(),
            router=router,
        )
    )
    assert r2["ok"] is True
    assert len(sent_bodies) == 1
    assert sent_bodies[0].get("enable_thinking") is False
    assert "reasoning_effort" not in sent_bodies[0]
    assert "chat_template_kwargs" not in sent_bodies[0]
    router.reset()

    # 5) 思考链检测同时覆盖 reasoning_content 与内联 <think> 块
    assert detect_thinking_output("直接回答", "") == (False, 0)
    assert detect_thinking_output("答案", "先推演一步") == (True, 5)
    assert detect_thinking_output("<think>内部推理</think>\n最终答案", "") == (True, 4)


def test_catalog_drawer_in_page_media_modals():
    """验证工具箱详情抽屉手册、截图、视频放大全部使用页内 <Modal size="xl">，零新标签页外跳且校验媒体 URL 协议安全。"""
    drawer_src = (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/toolbox/CatalogItemDrawer.jsx"
    ).read_text("utf-8")
    assert "Modal," in drawer_src
    assert 'size="xl"' in drawer_src
    assert 'testId="catalog-media-modal"' in drawer_src
    assert 'data-testid="catalog-manual-iframe"' in drawer_src
    assert 'data-testid="catalog-video-modal-player"' in drawer_src
    assert 'data-testid="catalog-image-lightbox"' in drawer_src
    assert "isSafeMediaUrl" in drawer_src
    assert "isPdfManualUrl" in drawer_src
    assert "inlineVideoRef" in drawer_src
    assert "window.open(manualUrl" not in drawer_src
    assert 'target="_blank"' not in drawer_src
    assert "#view=FitH&toolbar=1" in drawer_src
    assert 'data-testid="catalog-lightbox-zoom-out-btn"' in drawer_src
    assert 'data-testid="catalog-lightbox-zoom-in-btn"' in drawer_src
    assert 'data-testid="catalog-lightbox-zoom-reset-btn"' in drawer_src
    assert 'data-testid="catalog-lightbox-zoom-actual-btn"' in drawer_src

    # 验证近全屏 .q-modal--xl / .q-modal--viewer 规则存在且 QINGHENG_STYLE_VERSION 已递增至 >=17，
    # 防止旧版业务插件（qVer<=16）压制近全屏查看器宽度与高度
    import re

    ui_utils_src = (REPO_ROOT / "deploy/instance/ui-kit/src/utils.js").read_text("utf-8")
    ver_m = re.search(r"QINGHENG_STYLE_VERSION\s*=\s*['\"](\d+)['\"]", ui_utils_src)
    assert ver_m and int(ver_m.group(1)) >= 17, f"expected QINGHENG_STYLE_VERSION >= 17, got {ver_m}"
    for css_rel in ("deploy/instance/ui-kit/dist/qingheng.css", "deploy/platform/app/ops_ui/qingheng.css"):
        css_txt = (REPO_ROOT / css_rel).read_text("utf-8")
        assert ".q-modal--xl," in css_txt and ".q-modal--viewer" in css_txt, css_rel
        assert "width: min(1440px, calc(100vw - 32px));" in css_txt, css_rel
    for plugin_rel in (
        "deploy/instance/plugins/dsh-web-market/lib/client.js",
        "deploy/instance/plugins/dsh-web-nav/lib/client.js",
    ):
        built_js = (REPO_ROOT / plugin_rel).read_text("utf-8")
        assert ".q-modal--xl" in built_js and "1440px" in built_js, plugin_rel
        assert f'QINGHENG_STYLE_VERSION = "{ver_m.group(1)}"' in built_js or f"QINGHENG_STYLE_VERSION = '{ver_m.group(1)}'" in built_js, plugin_rel
    market_styles_src = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/marketStyles.js").read_text("utf-8")
    assert "height: calc(100vh - 168px);" in market_styles_src
    assert "height: calc(100vh - 184px);" in market_styles_src

    # 验证 EquipmentBar 正确读取 workbenchPluginIds 且 ToolboxPage 仅回写 enabled 插件
    eq_src = (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/composer/EquipmentBar.jsx"
    ).read_text("utf-8")
    assert "workbenchPluginIds" in eq_src
    assert "applyComposerPlaceholder" not in eq_src
    tb_src = (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/toolbox/ToolboxPage.jsx"
    ).read_text("utf-8")
    assert "x.category === 'plugin' && x.item && x.enabled !== false" in tb_src

    # 验证后端 CatalogStore 拒绝危险协议 URL
    from app.catalog import CatalogStore

    assert CatalogStore._validate_media_url("/services/platform/api/catalog-media/builtin/a/manual.pdf", "手册").startswith("/services/")
    assert CatalogStore._validate_media_url("https://intranet.local/doc.pdf", "手册") == "https://intranet.local/doc.pdf"
    for bad in ("javascript:alert(1)", "data:text/html,<script>alert(1)</script>", "//evil.example/a.pdf", "vbscript:x"):
        with pytest.raises(ValueError):
            CatalogStore._validate_media_url(bad, "手册")


def test_dynamic_protocol_prober_for_glm_and_qwen_and_bidirectional_normalizers():
    """真实复现内网 /llm/glm（vLLM 0.30）与 /llm/qwen38/flash（vLLM 0.32）协议差异，验证一键自动探测画像与双向归一。"""
    import asyncio
    from app.model_orchestrator import (
        LlmSseNormalizer,
        apply_tier_request_overrides,
        clear_node_rejected_fields,
        detect_gateway_wrapped_auth_error,
        detect_thinking_output,
        get_node_fingerprint_drift,
        normalize_llm_error_response,
        normalize_llm_json_response,
        probe_llm_protocol_profile,
        sanitize_outbound_llm_request,
    )

    class _FakeResp:
        def __init__(self, status_code: int, payload=None, text: str = ""):
            self.status_code = status_code
            self._payload = payload
            self.text = text if text else (json.dumps(payload, ensure_ascii=False) if payload is not None else "")
            self.content = self.text.encode("utf-8")

        def json(self):
            if self._payload is not None:
                return self._payload
            return json.loads(self.text)

    class _FakeStreamCtx:
        def __init__(self, status_code: int, chunks: list[bytes]):
            self.status_code = status_code
            self._chunks = chunks

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return None

        async def aread(self):
            return b"".join(self._chunks)

        async def aiter_bytes(self):
            for c in self._chunks:
                yield c

    # 1) 模拟真实 /llm/glm（vllm-0.30.0）：chat_template_kwargs 与 reasoning_effort=none 静默返回 200 仍思考；
    #    仅 reasoning_effort=low 关思考；返回 message.reasoning / delta.reasoning；基线 max_tokens=192 时思考吃满 content=null
    class _GlmClient:
        async def post(self, url, headers=None, json=None, **_kw):
            body = json or {}
            if body.get("reasoning_effort") == "low":
                return _FakeResp(
                    200,
                    {
                        "system_fingerprint": "vllm-0.30.0-tp8-dp2-ep",
                        "choices": [{"message": {"role": "assistant", "content": "变压器用于改变交流电压。"}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 12, "completion_tokens": 15, "completion_tokens_details": {"reasoning_tokens": 0}},
                    },
                )
            # 基线或无效开关（chat_template_kwargs / reasoning_effort=none）：照样思考 192 tokens 吃满预算
            return _FakeResp(
                200,
                {
                    "system_fingerprint": "vllm-0.30.0-tp8-dp2-ep",
                    "choices": [
                        {
                            "message": {"role": "assistant", "content": None, "reasoning": "Let me think about transformers..."},
                            "finish_reason": "length",
                        }
                    ],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 192, "completion_tokens_details": {"reasoning_tokens": 192}},
                },
            )

        def stream(self, method, url, headers=None, json=None, **_kw):
            return _FakeStreamCtx(
                200,
                [
                    b'data: {"choices":[{"delta":{"reasoning":"think","content":"\xe5\xa5\xbd"}}]}\n\n',
                    b'data: {"choices":[],"usage":{"prompt_tokens":10,"completion_tokens":12}}\n\ndata: [DONE]\n\n',
                ],
            )

    glm_res = asyncio.run(
        probe_llm_protocol_profile(
            _GlmClient(),
            target_url="http://25.64.72.153:18064/llm/glm",
            req_headers={"TSAK-Authorization": "k"},
            upstream="glm",
            protocol="openai",
        )
    )
    assert glm_res["ok"] is True
    glm_prof = glm_res["protocol_profile"]
    assert glm_prof["system_fingerprint"] == "vllm-0.30.0-tp8-dp2-ep"
    assert glm_prof["reasoning_response_field"] == "reasoning"
    assert glm_prof["thinking_map"]["off"] == {"reasoning_effort": "low"}
    assert glm_prof["thinking_map"]["low"] != {"reasoning_effort": "low"}
    assert glm_prof["min_thinking_max_tokens"] == 1024
    assert glm_prof["supports_stream_usage"] is True

    # 验证按画像编译 GLM 的极速档与思考档请求
    glm_node = {"id": "glm-node", "upstream": "glm", "protocol": "openai", "thinking_protocol": "auto", "protocol_profile": glm_prof}
    glm_fast_req, _ = apply_tier_request_overrides(
        {"model": "glm", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 300},
        {"id": "dsh-fast", "reasoning_effort": "none"},
        glm_node,
    )
    assert glm_fast_req.get("reasoning_effort") == "low"
    assert "chat_template_kwargs" not in glm_fast_req
    assert glm_fast_req["max_tokens"] == 300  # 关思考不拉高 max_tokens

    glm_think_req, _ = apply_tier_request_overrides(
        {"model": "glm", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 300},
        {"id": "dsh-default", "reasoning_effort": "medium"},
        glm_node,
    )
    assert glm_think_req["max_tokens"] == 1024  # 开思考触发保底防 content=null

    # 2) 模拟真实 /llm/qwen38/flash（vllm-0.32.0）：chat_template_kwargs.enable_thinking=False 归零；
    #    reasoning_effort=high 报 400 Unexpected reasoning effort high；xhigh 返回 200
    class _Qwen38Client:
        async def post(self, url, headers=None, json=None, **_kw):
            body = json or {}
            eff = body.get("reasoning_effort")
            if eff == "high":
                return _FakeResp(
                    400,
                    {"error": {"message": "Unexpected reasoning effort high. Supported types are xhigh (default), medium, and low."}},
                )
            ctk = body.get("chat_template_kwargs")
            if isinstance(ctk, dict) and ctk.get("enable_thinking") is False:
                return _FakeResp(
                    200,
                    {
                        "system_fingerprint": "vllm-0.32.0-tp8-ep",
                        "choices": [{"message": {"role": "assistant", "content": "变压器是利用电磁感应改变电压的设备。"}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 12, "completion_tokens": 18, "completion_tokens_details": {"reasoning_tokens": 0}},
                    },
                )
            return _FakeResp(
                200,
                {
                    "system_fingerprint": "vllm-0.32.0-tp8-ep",
                    "choices": [{"message": {"role": "assistant", "content": "变压器用于变压。", "reasoning": "先分析定义"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 48, "completion_tokens_details": {"reasoning_tokens": 30}},
                },
            )

        def stream(self, method, url, headers=None, json=None, **_kw):
            return _FakeStreamCtx(
                200,
                [
                    b'data: {"choices":[{"delta":{"reasoning":"\xe6\x80\x9d\xe8\x80\x83"}}]}\n\n',
                    b'data: {"choices":[{"delta":{"content":"\xe7\xad\x94\xe6\xa1\x88"}}]}\n\n',
                    b'data: {"choices":[],"usage":{"prompt_tokens":8,"completion_tokens":9}}\n\ndata: [DONE]\n\n',
                ],
            )

    q38_res = asyncio.run(
        probe_llm_protocol_profile(
            _Qwen38Client(),
            target_url="http://25.64.72.153:18064/llm/qwen38/flash",
            req_headers={"TSAK-Authorization": "k"},
            upstream="qwen38-flash-next",
            protocol="openai",
        )
    )
    assert q38_res["ok"] is True
    q38_prof = q38_res["protocol_profile"]
    assert q38_prof["thinking_map"]["off"] == {"chat_template_kwargs": {"enable_thinking": False}}
    assert q38_prof["thinking_map"]["high"] == {"reasoning_effort": "xhigh"}
    assert "high" in q38_prof["rejected_efforts"]

    q38_node = {"id": "q38-node", "upstream": "qwen38-flash-next", "protocol": "openai", "thinking_protocol": "auto", "protocol_profile": q38_prof}
    q38_high_req, _ = apply_tier_request_overrides(
        {"model": "qwen38-flash-next", "messages": [{"role": "user", "content": "hi"}]},
        {"id": "dsh-deep", "reasoning_effort": "high"},
        q38_node,
    )
    assert q38_high_req.get("reasoning_effort") == "xhigh"

    # 3) 出站强类型与协议护栏
    dirty_req = {
        "model": "qwen38-flash-next",
        "messages": [{"role": "user", "content": "hi"}],
        "stream": "true",
        "temperature": "0",
        "n": "4",
        "stop": ["a", "b", "c", "d", "e"],
        "tool_choice": "auto",
    }
    sanitize_outbound_llm_request(dirty_req, protocol="openai", profile=q38_prof)
    assert dirty_req["stream"] is True
    assert dirty_req["temperature"] == 0.0
    assert dirty_req["n"] == 1
    assert dirty_req["stop"] == ["a", "b", "c", "d"]
    assert "tool_choice" not in dirty_req

    # 4) 响应双向归一（message.reasoning -> reasoning_content；SSE 混帧拆包与跨 TCP 分片；指纹漂移监测）
    clear_node_rejected_fields()
    norm_json = json.loads(
        normalize_llm_json_response(
            json.dumps(
                {
                    "system_fingerprint": "vllm-0.33.0-new",
                    "choices": [{"message": {"role": "assistant", "content": "ok", "reasoning": "step1"}}],
                }
            ).encode("utf-8"),
            node_id="q38-node",
            expected_fingerprint="vllm-0.32.0-tp8-ep",
        ).decode("utf-8")
    )
    assert norm_json["choices"][0]["message"]["reasoning_content"] == "step1"
    drift = get_node_fingerprint_drift("q38-node")
    assert drift is not None and drift["observed"] == "vllm-0.33.0-new"

    sse_norm = LlmSseNormalizer(node_id="glm-node", expected_fingerprint="vllm-0.30.0-tp8-dp2-ep")
    part1 = sse_norm.feed(b'data: {"choices":[{"delta":{"content":"\xe5\xa5\xbd","reas')
    part2 = sse_norm.feed(b'oning":"\xe6\x80\x9d\xe8\x80\x83"}}]}\n\ndata: [DONE]\n\n')
    part3 = sse_norm.flush()
    merged_sse = (part1 + part2 + part3).decode("utf-8")
    assert '"reasoning_content": "思考"' in merged_sse
    assert '"content": "好"' in merged_sse
    assert "data: [DONE]" in merged_sse

    # 5) 错误通道归一（HTTP 500 包装 401 -> 401 JSON；422 text/plain -> OpenAI JSON；空 <think></think> 不误报）
    wrapped_500 = b'{"code":"100000","success":false,"message":"401:\xe5\x9c\xa8\xe7\xba\xbf\xe6\x9c\x8d\xe5\x8a\xa1\xe9\x89\xb4\xe6\x9d\x83\xe5\xa4\xb1\xe8\xb4\xa5","data":null}'
    assert detect_gateway_wrapped_auth_error(500, wrapped_500) is not None
    sc_auth, body_auth, mt_auth = normalize_llm_error_response(500, wrapped_500, "application/json")
    assert sc_auth == 401 and mt_auth == "application/json"
    assert json.loads(body_auth)["error"]["type"] == "authentication_error"

    sc_422, body_422, mt_422 = normalize_llm_error_response(
        422, b"Failed to deserialize the JSON body: stream expected boolean", "text/plain"
    )
    assert sc_422 == 422 and mt_422 == "application/json"
    assert "Failed to deserialize" in json.loads(body_422)["error"]["message"]

    assert detect_thinking_output("<think>\n\n</think>\nOK", "") == (False, 0)
    assert detect_thinking_output("OK", "", usage={"completion_tokens_details": {"reasoning_tokens": 42}}) == (True, 42)

    # 6) Delta 盲审回归：stream="false" 强类型归整、空画像不误持久化、调用方显式传 high 按画像译为 xhigh、max_stop=0 不裁剪
    from app.model_orchestrator import coerce_bool_strict, normalize_protocol_profile

    assert coerce_bool_strict("false") is False
    assert coerce_bool_strict("0") is False
    assert coerce_bool_strict(0) is False
    assert coerce_bool_strict(1) is True
    assert normalize_protocol_profile({"version": 1}) == {}
    explicit_high_req, _ = apply_tier_request_overrides(
        {"model": "qwen38-flash-next", "messages": [{"role": "user", "content": "hi"}], "reasoning_effort": "high"},
        {"id": "dsh-default", "reasoning_effort": "medium"},
        q38_node,
    )
    assert explicit_high_req["reasoning_effort"] == "xhigh"
    unclamped = {"stop": ["1", "2", "3", "4", "5"]}
    sanitize_outbound_llm_request(unclamped, protocol="openai", profile={"max_stop_sequences": 0})
    assert len(unclamped["stop"]) == 5
    clear_node_rejected_fields()


def test_excel_processor_zero_values_brackets_and_multiline_csv(tmp_path: Path):
    """回归验证 excel_processor 对 0/0.0 数值主键、含方括号分组名、多行引号 CSV、重名 CSV 表头及非法 --sheet 的 Fail-Loud 行为。"""
    import openpyxl

    script = REPO_ROOT / "deploy/platform/app/builtin_scripts/excel_processor/scripts/excel_processor.py"

    def _run(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True)

    # 1) 0 主键 + 0 变空值在 diff 与 split 中不被误判为空；方括号分组名不崩 openpyxl
    wb_old = openpyxl.Workbook()
    ws = wb_old.active
    ws.title = "台账"
    ws.append(["编号", "分组", "金额"])
    ws.append([0, "供电所[A]", 0])
    ws.append([1, "供电所[B]", 10])
    old_fp = tmp_path / "old.xlsx"
    wb_old.save(old_fp)

    wb_new = openpyxl.Workbook()
    ws2 = wb_new.active
    ws2.title = "台账"
    ws2.append(["编号", "分组", "金额"])
    ws2.append([0, "供电所[A]", None])  # 0 -> None 必须检出变动！
    ws2.append([1, "供电所[B]", 10])
    new_fp = tmp_path / "new.xlsx"
    wb_new.save(new_fp)

    r_diff = _run("diff", "--old", str(old_fp), "--new", str(new_fp), "--key", "编号", "--out", str(tmp_path / "d.xlsx"))
    assert r_diff.returncode == 0, r_diff.stderr
    diff_res = json.loads(r_diff.stdout)
    assert diff_res["changed_cells"] == 1, diff_res

    r_split = _run("split", "--input", str(old_fp), "--by", "分组", "--out-dir", str(tmp_path / "split_out"))
    assert r_split.returncode == 0, r_split.stderr
    assert json.loads(r_split.stdout)["groups_created"] == 2

    # 2) 不存在的 --sheet 必须 Fail-Loud 报错
    r_bad_sheet = _run("analyze", "--input", str(old_fp), "--sheet", "不存在的Sheet")
    assert r_bad_sheet.returncode != 0

    # 3) 多行引号 CSV + 重名列自动去重
    csv_fp = tmp_path / "multi.csv"
    csv_fp.write_text('编号,备注,备注\n0,"第一行\n第二行",A\n', encoding="utf-8-sig")
    r_csv = _run("analyze", "--input", str(csv_fp), "--out", str(tmp_path / "csv_out.xlsx"))
    assert r_csv.returncode == 0, r_csv.stderr
    assert json.loads(r_csv.stdout)["cleaned_rows"] == 1


def test_protocol_profile_projection_roundtrip_and_gateway_wiring(monkeypatch, tmp_path: Path):
    """回归验证 protocol_profile 与 fingerprint_drift 在三条核心投影与草稿拨测中的端到端透传：
    (a) _resolve_exact_tier_nodes 保留 protocol_profile / contextWindow，触发直连路由、画像参数覆写与指纹漂移监测；
    (b) GET /api/admin/model-tiers 返回 protocol_profile 与 fingerprint_drift，PUT 编辑其他字段不抹除画像；
    (c) model_tiers_snapshot_fn 保留 protocol_profile 与 fingerprint_drift，覆盖 LiteLLM 转发路径；
    (d) 草稿连通拨测 POST /api/admin/model-pool/probe 严格尊重显式传入的 protocol_profile（含清空 {}）。
    """
    import importlib

    from fastapi.testclient import TestClient
    import httpx
    from sqlalchemy import text

    from app.model_orchestrator import (
        apply_tier_request_overrides,
        clear_node_rejected_fields,
        get_node_fingerprint_drift,
        should_use_direct_llm_router,
    )

    db_file = tmp_path / "profile_wiring.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("DSH_IDP", "isc")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "prof-svc-master-token")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "prof-session-secret-0123456789")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "prof-hub-api-token")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_SERVICE_PREFIX", "/services/platform/")
    monkeypatch.setenv("JUPYTERHUB_OAUTH_CALLBACK_URL", "/services/platform/oauth_callback")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "https://xiaoxin.cq.sgcc.test:31081")
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-prof-litellm-key")
    monkeypatch.setenv(
        "LLM_MODELS",
        json.dumps([{"id": "seed-base", "name": "SeedBase", "upstream": "sample-seed", "weight": 10}]),
    )

    import app.main as main_mod
    from app.foundation import RoleStore
    import app.open_gateway as og_mod

    clear_node_rejected_fields()
    try:
        importlib.reload(main_mod)
        with main_mod.engine.begin() as conn:
            conn.execute(text("CREATE TABLE IF NOT EXISTS seen_users (username TEXT PRIMARY KEY, source TEXT, last_seen TEXT)"))

        main_mod._seed_internal_roles()
        rs = RoleStore(main_mod.engine)
        rs.ensure()
        rs.grant("admin", "platform-admin")

        monkeypatch.setattr(main_mod, "_hub_user", lambda u: {"name": u} if u in ("admin", "alice") else None)
        monkeypatch.setattr(main_mod, "_is_admin", lambda u: u == "admin")
        monkeypatch.setattr(main_mod, "_check_enabled", lambda u: None)
        monkeypatch.setattr(main_mod, "_user_for_token", lambda tok: "alice" if tok == "inst-alice-tok" else None)

        litellm_models: list[dict] = []

        def fake_litellm(method, path, body=None, timeout=15):
            if path == "/model/info":
                return types.SimpleNamespace(status_code=200, text="{}", json=lambda: {"data": litellm_models})
            if path == "/model/new":
                litellm_models.append(
                    {
                        "model_name": body["model_name"],
                        "litellm_params": body.get("litellm_params", {}),
                        "model_info": {"id": f"m-{len(litellm_models) + 1}"},
                    }
                )
                return types.SimpleNamespace(status_code=200, text="{}", json=lambda: {"ok": True})
            if path == "/model/delete":
                mid = (body or {}).get("id")
                litellm_models[:] = [x for x in litellm_models if x["model_info"]["id"] != mid]
                return types.SimpleNamespace(status_code=200, text="{}", json=lambda: {"ok": True})
            return types.SimpleNamespace(status_code=200, text="{}", json=lambda: {"ok": True})

        monkeypatch.setattr(main_mod, "_litellm", fake_litellm)

        client = TestClient(main_mod.app)
        admin_cookie = main_mod.signer.dumps({"u": "admin"})
        adm_headers = {
            "Cookie": f"dsh-platform-session={admin_cookie}",
            "Origin": "https://xiaoxin.cq.sgcc.test:31081",
        }
        r_ak = client.post(
            "/services/platform/api/admin/automation-keys",
            headers=adm_headers,
            json={"name": "profile-wiring-caller", "scopes": ["llm"]},
        )
        assert r_ak.status_code == 200, r_ak.text
        caller_headers = {"Authorization": f"Bearer {r_ak.json()['api_key']}"}

        direct_profile = {
            "probed_at": "2026-04-01T00:00:00Z",
            "system_fingerprint": "engine-v1.0-direct",
            "reasoning_default_on": True,
            "reasoning_response_field": "reasoning",
            "thinking_map": {
                "off": {"reasoning_effort": "low"},
                "high": {"reasoning_effort": "xhigh"},
            },
            "rejected_efforts": ["high"],
            "supports_stream_usage": False,
            "min_thinking_max_tokens": 1024,
            "max_stop_sequences": 2,
        }
        litellm_profile = {
            "probed_at": "2026-04-01T00:05:00Z",
            "system_fingerprint": "engine-v1.0-litellm",
            "reasoning_default_on": False,
            "reasoning_response_field": "reasoning",
            "rejected_efforts": ["high"],
            "supports_stream_usage": False,
            "max_stop_sequences": 2,
        }

        r_add_a = client.post(
            "/services/platform/api/admin/model-pool",
            headers=adm_headers,
            json={
                "id": "std-profile-direct",
                "name": "标准直连画像节点",
                "upstream": "sample-upstream-a",
                "protocol": "openai",
                "thinking_protocol": "auto",
                "auth_mode": "none",
                "endpoints": [{"url": "http://10.88.10.1:8000/v1", "weight": 10}],
                "contextWindow": 65536,
                "protocol_profile": direct_profile,
            },
        )
        assert r_add_a.status_code == 200, r_add_a.text

        r_add_b = client.post(
            "/services/platform/api/admin/model-pool",
            headers=adm_headers,
            json={
                "id": "std-profile-litellm",
                "name": "标准网关画像节点",
                "upstream": "sample-upstream-b",
                "protocol": "openai",
                "thinking_protocol": "auto",
                "auth_mode": "none",
                "endpoints": [{"url": "http://10.88.10.2:8000/v1", "weight": 10}],
                "contextWindow": 131072,
                "protocol_profile": litellm_profile,
            },
        )
        assert r_add_b.status_code == 200, r_add_b.text

        # 绑定 dsh-fast -> std-profile-direct（走直连）；dsh-default -> std-profile-litellm（高思考走 LiteLLM）
        cur_tiers = client.get("/services/platform/api/admin/model-tiers", headers=adm_headers).json()["tiers"]
        for t in cur_tiers:
            if t["id"] == "dsh-fast":
                t["nodes"] = [{"id": "std-profile-direct", "weight": 10}]
                t["reasoning_effort"] = "none"
            elif t["id"] == "dsh-default":
                t["nodes"] = [{"id": "std-profile-litellm", "weight": 10}]
                t["reasoning_effort"] = "high"
        r_save_tiers = client.post(
            "/services/platform/api/admin/model-tiers/defs",
            headers=adm_headers,
            json={"tiers": cur_tiers},
        )
        assert r_save_tiers.status_code == 200, r_save_tiers.text

        # (a) 验证 _resolve_exact_tier_nodes 保留 protocol_profile 与 contextWindow，
        #     且触发 should_use_direct_llm_router + apply_tier_request_overrides + _resolve_norm_meta 指纹漂移
        exact_fast_nodes = main_mod._resolve_exact_tier_nodes("dsh-fast")
        assert len(exact_fast_nodes) == 1
        assert exact_fast_nodes[0]["contextWindow"] == 65536
        assert exact_fast_nodes[0]["protocol_profile"]["thinking_map"]["off"] == {"reasoning_effort": "low"}
        assert exact_fast_nodes[0]["protocol_profile"]["system_fingerprint"] == "engine-v1.0-direct"

        fast_tdef = next(t for t in main_mod._tier_defs() if t["id"] == "dsh-fast")
        assert should_use_direct_llm_router(exact_fast_nodes, fast_tdef) is True

        ov_req, _ = apply_tier_request_overrides(
            {"model": "dsh-fast", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 32000},
            fast_tdef,
            exact_fast_nodes[0],
        )
        assert ov_req["reasoning_effort"] == "low"
        assert ov_req["max_tokens"] == 8192  # 65536 * 0.125 自动封顶

        captured_gw_calls: list[dict] = []

        class _MockGatewayClient:
            async def post(self, url, content=b"", headers=None, timeout=None, **_kw):
                body = json.loads(content.decode("utf-8")) if content else {}
                captured_gw_calls.append({"url": str(url), "body": body})
                if "10.88.10.1:8000" in str(url):
                    payload = {
                        "id": "chat-direct-1",
                        "system_fingerprint": "engine-v2.0-direct-drifted",
                        "choices": [{"message": {"role": "assistant", "content": "ok-direct", "reasoning": "r1"}}],
                    }
                else:
                    payload = {
                        "id": "chat-litellm-1",
                        "system_fingerprint": "engine-v2.0-litellm-drifted",
                        "choices": [{"message": {"role": "assistant", "content": "ok-litellm", "reasoning": "r2"}}],
                    }
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                return types.SimpleNamespace(
                    status_code=200,
                    content=raw,
                    text=raw.decode("utf-8"),
                    headers={"content-type": "application/json"},
                    json=lambda p=payload: p,
                )

        monkeypatch.setattr(og_mod, "get_shared_async_client", lambda: _MockGatewayClient())

        r_chat_direct = client.post(
            "/services/platform/api/open/v1/llm/chat/completions",
            headers=caller_headers,
            json={
                "model": "dsh-fast",
                "messages": [{"role": "user", "content": "hello"}],
                "stop": ["s1", "s2", "s3"],
            },
        )
        assert r_chat_direct.status_code == 200, r_chat_direct.text
        assert r_chat_direct.json()["choices"][0]["message"]["reasoning_content"] == "r1"
        assert len(captured_gw_calls) == 1
        assert captured_gw_calls[0]["url"] == "http://10.88.10.1:8000/v1/chat/completions"
        assert captured_gw_calls[0]["body"]["reasoning_effort"] == "low"
        assert captured_gw_calls[0]["body"]["stop"] == ["s1", "s2"]

        drift_direct = get_node_fingerprint_drift("std-profile-direct")
        assert drift_direct is not None
        assert drift_direct["expected"] == "engine-v1.0-direct"
        assert drift_direct["observed"] == "engine-v2.0-direct-drifted"

        # (b) 验证 GET /api/admin/model-tiers 返回 protocol_profile 与 fingerprint_drift，
        #     且后续 PUT 编辑其他字段并原样回传 protocol_profile 时不会抹除画像
        r_tiers = client.get("/services/platform/api/admin/model-tiers", headers=adm_headers)
        assert r_tiers.status_code == 200, r_tiers.text
        pool_by_id = {p["id"]: p for p in r_tiers.json()["pool"]}
        item_a = pool_by_id["std-profile-direct"]
        assert item_a["protocol_profile"]["thinking_map"]["off"] == {"reasoning_effort": "low"}
        assert item_a["protocol_profile"]["system_fingerprint"] == "engine-v1.0-direct"
        assert item_a["fingerprint_drift"]["expected"] == "engine-v1.0-direct"
        assert item_a["fingerprint_drift"]["observed"] == "engine-v2.0-direct-drifted"

        item_b = pool_by_id["std-profile-litellm"]
        assert item_b["protocol_profile"]["rejected_efforts"] == ["high"]
        assert item_b["fingerprint_drift"] is None

        r_put_keep = client.put(
            "/services/platform/api/admin/model-pool/std-profile-direct",
            headers=adm_headers,
            json={
                "name": "标准直连画像节点-改名",
                "upstream": "sample-upstream-a",
                "protocol": "openai",
                "thinking_protocol": "auto",
                "protocol_profile": item_a["protocol_profile"],
                "auth_mode": "none",
                "endpoints": [{"url": "http://10.88.10.1:8000/v1", "weight": 10}],
                "contextWindow": 65536,
            },
        )
        assert r_put_keep.status_code == 200, r_put_keep.text
        assert r_put_keep.json()["model"]["protocol_profile"]["thinking_map"]["off"] == {"reasoning_effort": "low"}

        r_tiers_after = client.get("/services/platform/api/admin/model-tiers", headers=adm_headers)
        item_a_after = next(p for p in r_tiers_after.json()["pool"] if p["id"] == "std-profile-direct")
        assert item_a_after["name"] == "标准直连画像节点-改名"
        assert item_a_after["protocol_profile"]["thinking_map"]["off"] == {"reasoning_effort": "low"}
        assert item_a_after["protocol_profile"]["system_fingerprint"] == "engine-v1.0-direct"
        assert item_a_after["fingerprint_drift"] is None  # 更新后路由器重置，旧漂移告警随之清零

        # (c) 验证 model_tiers_snapshot_fn (_build_model_tiers_snapshot) 保留 protocol_profile 供 LiteLLM 路径使用
        snap = main_mod._build_model_tiers_snapshot()
        snap_by_id = {p["id"]: p for p in snap["pool"]}
        assert snap_by_id["std-profile-litellm"]["protocol_profile"]["rejected_efforts"] == ["high"]
        assert snap_by_id["std-profile-litellm"]["protocol_profile"]["system_fingerprint"] == "engine-v1.0-litellm"

        default_tdef = next(t for t in main_mod._tier_defs() if t["id"] == "dsh-default")
        assert should_use_direct_llm_router(main_mod._resolve_exact_tier_nodes("dsh-default"), default_tdef) is False

        captured_gw_calls.clear()
        r_chat_litellm = client.post(
            "/services/platform/api/open/v1/llm/chat/completions",
            headers=caller_headers,
            json={
                "model": "dsh-default",
                "messages": [{"role": "user", "content": "analyze"}],
                "stop": ["a", "b", "c", "d"],
            },
        )
        assert r_chat_litellm.status_code == 200, r_chat_litellm.text
        assert r_chat_litellm.json()["choices"][0]["message"]["reasoning_content"] == "r2"
        assert len(captured_gw_calls) == 1
        assert captured_gw_calls[0]["url"].endswith("/v1/chat/completions")
        assert "10.88.10.2" not in captured_gw_calls[0]["url"]  # 确认经由 LiteLLM 网关
        assert captured_gw_calls[0]["body"]["reasoning_effort"] == "xhigh"  # 避开 rejected_efforts=['high']
        assert captured_gw_calls[0]["body"]["stop"] == ["a", "b"]  # 命中 max_stop_sequences=2

        drift_litellm = get_node_fingerprint_drift("std-profile-litellm")
        assert drift_litellm is not None
        assert drift_litellm["expected"] == "engine-v1.0-litellm"
        assert drift_litellm["observed"] == "engine-v2.0-litellm-drifted"
        snap_after_drift = {p["id"]: p for p in main_mod._build_model_tiers_snapshot()["pool"]}
        assert snap_after_drift["std-profile-litellm"]["fingerprint_drift"]["observed"] == "engine-v2.0-litellm-drifted"

        # (d) 验证草稿连通拨测显式传入 protocol_profile={} 时覆盖已持久化画像（且前端按钮携带该字段）
        probe_bodies: list[dict] = []
        orig_async_client = httpx.AsyncClient

        async def _probe_handler(request: httpx.Request) -> httpx.Response:
            probe_bodies.append(json.loads(request.content.decode("utf-8")) if request.content else {})
            return httpx.Response(200, json={"id": "probe-1", "choices": [{"message": {"content": "ok"}}]})

        monkeypatch.setattr(
            httpx,
            "AsyncClient",
            lambda **kw: orig_async_client(transport=httpx.MockTransport(_probe_handler), timeout=kw.get("timeout", 10.0)),
        )

        # 显式清空画像：stop 保持 4 项不被持久化画像的 max_stop_sequences=2 裁剪
        r_probe_cleared = client.post(
            "/services/platform/api/admin/model-pool/probe",
            headers=adm_headers,
            json={
                "model_id": "std-profile-direct",
                "upstream": "sample-upstream-a",
                "protocol": "openai",
                "thinking_protocol": "auto",
                "protocol_profile": {},
                "auth_mode": "none",
                "endpoints": [{"url": "http://10.88.10.1:8000/v1", "weight": 10}],
                "default_body": {"stop": ["1", "2", "3", "4"]},
            },
        )
        assert r_probe_cleared.status_code == 200, r_probe_cleared.text
        assert len(probe_bodies) == 1
        assert probe_bodies[0]["stop"] == ["1", "2", "3", "4"]

        # 显式传入画像：stop 按 max_stop_sequences=2 裁剪
        probe_bodies.clear()
        r_probe_with_prof = client.post(
            "/services/platform/api/admin/model-pool/probe",
            headers=adm_headers,
            json={
                "model_id": "std-profile-direct",
                "upstream": "sample-upstream-a",
                "protocol": "openai",
                "thinking_protocol": "auto",
                "protocol_profile": {"max_stop_sequences": 2},
                "auth_mode": "none",
                "endpoints": [{"url": "http://10.88.10.1:8000/v1", "weight": 10}],
                "default_body": {"stop": ["1", "2", "3", "4"]},
            },
        )
        assert r_probe_with_prof.status_code == 200, r_probe_with_prof.text
        assert len(probe_bodies) == 1
        assert probe_bodies[0]["stop"] == ["1", "2"]

        # 显式清空保存应清除持久化 protocol_profile
        r_put_clear = client.put(
            "/services/platform/api/admin/model-pool/std-profile-direct",
            headers=adm_headers,
            json={
                "name": "标准直连画像节点-改名",
                "upstream": "sample-upstream-a",
                "protocol": "openai",
                "thinking_protocol": "auto",
                "protocol_profile": {},
                "auth_mode": "none",
                "endpoints": [{"url": "http://10.88.10.1:8000/v1", "weight": 10}],
                "contextWindow": 65536,
            },
        )
        assert r_put_clear.status_code == 200, r_put_clear.text
        assert r_put_clear.json()["model"]["protocol_profile"] == {}

        ext_js = (REPO_ROOT / "deploy/platform/app/ops_ui/panels/external.js").read_text("utf-8")
        probe_idx = ext_js.index("api('/admin/model-pool/probe'")
        assert "protocol_profile: currentProtocolProfile || {}" in ext_js[probe_idx : probe_idx + 800]
    finally:
        clear_node_rejected_fields()


def test_env_seed_node_protocol_probe_draft_probe_and_put_without_endpoint_url(monkeypatch, tmp_path: Path):
    """回归验证 source='env' 且无显式 endpoint_url 的种子节点：
    1) POST /api/admin/model-pool/probe-protocol 透明经由 _LITELLM/chat/completions 探测并返回 200 + 完整 protocol_profile 与 traces；
    2) POST /api/admin/model-pool/probe 透明经由 _LITELLM/chat/completions 完成连通拨测；
    3) PUT /api/admin/model-pool/{id} 保存 protocol_profile 与 thinking_protocol 不报错、保留 source='env' 与 env 上游路由；
    4) 无 model_id 的新建草稿节点留空 endpoints 仍严格返回 400。
    """
    import importlib

    from fastapi.testclient import TestClient
    import httpx
    from sqlalchemy import text

    from app.model_orchestrator import clear_node_rejected_fields

    db_file = tmp_path / "env_seed_probe.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("DSH_IDP", "isc")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "env-svc-master-token")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "env-session-secret-0123456789")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "env-hub-api-token")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_SERVICE_PREFIX", "/services/platform/")
    monkeypatch.setenv("JUPYTERHUB_OAUTH_CALLBACK_URL", "/services/platform/oauth_callback")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "https://xiaoxin.cq.sgcc.test:31081")
    monkeypatch.setenv("DSH_MODEL_GATEWAY_URL", "http://model-gateway:4000")
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-env-litellm-key")
    monkeypatch.setenv(
        "LLM_MODELS",
        json.dumps([{"id": "seed-env-model", "name": "环境种子思考模型", "upstream": "sample-env-upstream", "weight": 10}]),
    )

    import app.main as main_mod
    from app.foundation import RoleStore

    clear_node_rejected_fields()
    try:
        importlib.reload(main_mod)
        with main_mod.engine.begin() as conn:
            conn.execute(text("CREATE TABLE IF NOT EXISTS seen_users (username TEXT PRIMARY KEY, source TEXT, last_seen TEXT)"))

        main_mod._seed_internal_roles()
        rs = RoleStore(main_mod.engine)
        rs.ensure()
        rs.grant("admin", "platform-admin")

        monkeypatch.setattr(main_mod, "_hub_user", lambda u: {"name": u} if u == "admin" else None)
        monkeypatch.setattr(main_mod, "_is_admin", lambda u: u == "admin")
        monkeypatch.setattr(main_mod, "_check_enabled", lambda u: None)

        litellm_models: list[dict] = []

        def fake_litellm(method, path, body=None, timeout=15):
            if path == "/model/info":
                return types.SimpleNamespace(status_code=200, text="{}", json=lambda: {"data": litellm_models})
            if path == "/model/new":
                litellm_models.append(
                    {
                        "model_name": body["model_name"],
                        "litellm_params": body.get("litellm_params", {}),
                        "model_info": {"id": f"m-{len(litellm_models) + 1}"},
                    }
                )
                return types.SimpleNamespace(status_code=200, text="{}", json=lambda: {"ok": True})
            if path == "/model/delete":
                mid = (body or {}).get("id")
                litellm_models[:] = [x for x in litellm_models if x["model_info"]["id"] != mid]
                return types.SimpleNamespace(status_code=200, text="{}", json=lambda: {"ok": True})
            return types.SimpleNamespace(status_code=200, text="{}", json=lambda: {"ok": True})

        monkeypatch.setattr(main_mod, "_litellm", fake_litellm)

        client = TestClient(main_mod.app)
        admin_cookie = main_mod.signer.dumps({"u": "admin"})
        adm_headers = {
            "Cookie": f"dsh-platform-session={admin_cookie}",
            "Origin": "https://xiaoxin.cq.sgcc.test:31081",
        }

        # 确认初始状态为 source='env' 且 endpoint_url 为空
        r_init = client.get("/services/platform/api/admin/model-tiers", headers=adm_headers)
        assert r_init.status_code == 200, r_init.text
        init_node = next(p for p in r_init.json()["pool"] if p["id"] == "seed-env-model")
        assert init_node["source"] == "env"
        assert init_node["endpoint_url"] == ""

        seen_gw_requests: list[dict] = []
        orig_async_client = httpx.AsyncClient

        async def _mock_litellm_handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content.decode("utf-8")) if request.content else {}
            seen_gw_requests.append(
                {
                    "url": str(request.url),
                    "auth": request.headers.get("authorization", ""),
                    "model": body.get("model"),
                    "stream": body.get("stream"),
                    "body": body,
                }
            )
            assert str(request.url) == "http://model-gateway:4000/chat/completions"
            assert request.headers.get("authorization") == "Bearer sk-env-litellm-key"
            assert body.get("model") == "seed-env-model"
            if body.get("stream"):
                sse_bytes = (
                    b'data: {"system_fingerprint":"gw-env-fp-1","choices":[{"delta":{"reasoning_content":"step","content":"ok"}}]}\n\n'
                    b'data: {"choices":[],"usage":{"prompt_tokens":6,"completion_tokens":8}}\n\n'
                    b"data: [DONE]\n\n"
                )
                return httpx.Response(200, content=sse_bytes, headers={"content-type": "text/event-stream"})
            if body.get("reasoning_effort") == "none":
                return httpx.Response(
                    200,
                    json={
                        "system_fingerprint": "gw-env-fp-1",
                        "choices": [{"message": {"role": "assistant", "content": "变压器用于改变交流电压。"}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 10, "completion_tokens": 14, "completion_tokens_details": {"reasoning_tokens": 0}},
                    },
                )
            return httpx.Response(
                200,
                json={
                    "system_fingerprint": "gw-env-fp-1",
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "变压器通过电磁感应变压。",
                                "reasoning_content": "先分析变压器原理",
                            },
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 42, "completion_tokens_details": {"reasoning_tokens": 28}},
                },
            )

        monkeypatch.setattr(
            httpx,
            "AsyncClient",
            lambda **kw: orig_async_client(
                transport=httpx.MockTransport(_mock_litellm_handler),
                timeout=kw.get("timeout", 25.0),
            ),
        )

        # 1) 自动探测协议经由 _LITELLM 成功返回结构化 protocol_profile 与 traces
        r_proto = client.post(
            "/services/platform/api/admin/model-pool/probe-protocol",
            headers=adm_headers,
            json={
                "model_id": "seed-env-model",
                "endpoints": [],
                "endpoint_url": "",
                "upstream": "sample-env-upstream",
                "protocol": "openai",
                "auth_mode": "bearer",
                "api_key": "",
                "headers": {},
                "save": False,
            },
        )
        assert r_proto.status_code == 200, r_proto.text
        pd = r_proto.json()
        assert pd["ok"] is True
        assert pd["via_gateway"] is True
        assert pd["target_url"] == "http://model-gateway:4000/chat/completions"
        assert isinstance(pd["traces"], list) and len(pd["traces"]) >= 2
        learned = pd["protocol_profile"]
        assert learned["system_fingerprint"] == "gw-env-fp-1"
        assert learned["reasoning_response_field"] == "reasoning_content"
        assert learned["thinking_map"]["off"] == {"reasoning_effort": "none"}
        assert learned["supports_stream_usage"] is True
        assert seen_gw_requests and all(x["model"] == "seed-env-model" for x in seen_gw_requests)

        # 2) 草稿连通拨测同样透明经由 _LITELLM 成功
        seen_gw_requests.clear()
        r_draft = client.post(
            "/services/platform/api/admin/model-pool/probe",
            headers=adm_headers,
            json={
                "model_id": "seed-env-model",
                "endpoints": [],
                "endpoint_url": "",
                "upstream": "sample-env-upstream",
                "protocol": "openai",
                "thinking_protocol": "auto",
                "protocol_profile": learned,
                "auth_mode": "bearer",
                "api_key": "",
                "headers": {},
            },
        )
        assert r_draft.status_code == 200, r_draft.text
        dd = r_draft.json()
        assert dd["ok"] is True and dd["healthy_count"] == 1 and dd["via_gateway"] is True
        assert len(seen_gw_requests) == 1

        # 3) PUT 保存 protocol_profile 与 thinking_protocol：不报空地址错，保留 source='env' 与 env 上游参数
        r_put = client.put(
            "/services/platform/api/admin/model-pool/seed-env-model",
            headers=adm_headers,
            json={
                "id": "seed-env-model",
                "name": "环境种子思考模型",
                "upstream": "sample-env-upstream",
                "protocol": "openai",
                "thinking_protocol": "auto",
                "protocol_profile": learned,
                "auth_mode": "bearer",
                "endpoint_url": "",
                "endpoints": [],
                "weight": 10,
                "contextWindow": 128000,
                "headers": {},
                "api_key": "",
            },
        )
        assert r_put.status_code == 200, r_put.text
        assert r_put.json()["model"]["protocol_profile"]["thinking_map"]["off"] == {"reasoning_effort": "none"}

        # LiteLLM 同步参数必须沿用环境变量上游地址与密钥，绝不覆盖为空或 __dsh_no_bearer__
        synced_params = main_mod._litellm_params_for_node(main_mod._pool()["seed-env-model"])
        assert synced_params["api_base"] == "os.environ/LLM_UPSTREAM_BASE_URL"
        assert synced_params["api_key"] == "os.environ/LLM_UPSTREAM_API_KEY"

        # 再次查询 /api/admin/model-tiers：仍保持 source='env'、endpoint_url='' 且保留 protocol_profile
        r_after = client.get("/services/platform/api/admin/model-tiers", headers=adm_headers)
        assert r_after.status_code == 200, r_after.text
        after_node = next(p for p in r_after.json()["pool"] if p["id"] == "seed-env-model")
        assert after_node["source"] == "env"
        assert after_node["endpoint_url"] == ""
        assert after_node["protocol_profile"]["thinking_map"]["off"] == {"reasoning_effort": "none"}

        # 4) 新建草稿节点（无 model_id）留空地址仍严格返回 400
        for bad_ep in ("/services/platform/api/admin/model-pool/probe", "/services/platform/api/admin/model-pool/probe-protocol"):
            r_bad = client.post(
                bad_ep,
                headers=adm_headers,
                json={"endpoints": [], "endpoint_url": "", "upstream": "brand-new-model", "protocol": "openai"},
            )
            assert r_bad.status_code == 400, r_bad.text

        # 5) 确认前端 external.js 为 env 网关种子节点放宽空地址校验且安全可选链读取 instances[0]?.url
        ext_js = (REPO_ROOT / "deploy/platform/app/ops_ui/panels/external.js").read_text("utf-8")
        assert "isEnvGatewayNode" in ext_js
        assert "instances[0]?.url || ''" in ext_js
    finally:
        clear_node_rejected_fields()


def test_no_gbt9704_in_visible_ui_copy_and_db_preset_standard_migration(tmp_path: Path):
    """验证用户可见文案（preset-standard、DocToolboxModal、内置工具/服务说明）已清零 GB/T 9704 暴露，
    保留内部 wire ID（word_gbt9704/gbt9704_clean），且 seed_builtins() 幂等迁移已落库（含管理员编辑过）的旧文案。
    """
    from sqlalchemy import create_engine, text

    from app.builtin_capabilities import BUILTIN_DIGITAL_EMPLOYEES
    from app.catalog import CatalogStore

    preset_std = next(x for x in BUILTIN_DIGITAL_EMPLOYEES if x["item"] == "preset-standard")
    assert "GB/T 9704" not in preset_std["description"]
    assert "GB/T 9704" not in preset_std["spec"]["welcomePrompt"]
    assert all("GB/T 9704" not in sp for sp in preset_std["spec"]["starterPrompts"])
    assert "并生成标准公文排版 Word" in preset_std["spec"]["starterPrompts"][0]

    for rel in (
        "deploy/instance/plugins/dsh-web-market/presets.mjs",
        "deploy/instance/plugins/dsh-web-market/src/defaults.js",
        "deploy/instance/plugins/dsh-web-library/src/toolbox/DocToolboxModal.jsx",
        "deploy/platform/app/open_gateway.py",
        "deploy/platform/app/service_center.py",
        "deploy/platform/app/kb_bridge.py",
    ):
        txt = (REPO_ROOT / rel).read_text("utf-8")
        assert "GB/T 9704" not in txt, rel

    # 确认内部接口标识仍完整保留
    doc_modal = (REPO_ROOT / "deploy/instance/plugins/dsh-web-library/src/toolbox/DocToolboxModal.jsx").read_text("utf-8")
    assert "id: 'word_gbt9704'" in doc_modal
    assert "title: '标准公文版式清洗'" in doc_modal

    # 确认全盘巡检清理的旧文案不再回流
    assert "公文写作与国标排版" not in (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/defaults.js").read_text("utf-8")
    assert "国标 Word 版式清洗" not in (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src/CommandPalette.jsx").read_text("utf-8")
    assert "国标纪要" not in (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/meetings/MeetingWorkbenchPage.jsx").read_text("utf-8")
    assert "DSH 扩展开发助手" not in (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/presets.mjs").read_text("utf-8")
    assert "「记录会议」" not in (REPO_ROOT / "deploy/platform/app/ops_ui/panels/external.js").read_text("utf-8")
    assert "1. 服务与模型资源库" not in (REPO_ROOT / "deploy/platform/app/ops_ui/panels/models.js").read_text("utf-8")
    assert "个人专属 Token 知识空间" not in (REPO_ROOT / "deploy/platform/app/open_gateway.py").read_text("utf-8")
    assert "个人专属知识空间" not in (REPO_ROOT / "deploy/platform/app/service_center.py").read_text("utf-8")
    assert "个人专属知识空间" not in (REPO_ROOT / "deploy/platform/app/library.py").read_text("utf-8")

    # 验证 CatalogStore.seed_builtins() 对已有（含管理员修改过、created_by='admin'）的 preset-standard 行执行幂等文案迁移
    eng = create_engine(f"sqlite:///{(tmp_path / 'gbt_mig.db').as_posix()}")
    store = CatalogStore(eng)
    store.seed_builtins()

    legacy_spec = {
        **preset_std["spec"],
        "welcomePrompt": "您好，我是办公助手，已默认装配公文写作与国标排版。",
        "starterPrompts": [
            "帮我起草一份工作推进情况汇报材料，并生成 GB/T 9704 标准排版 Word",
            "管理员自定义保留提问示例",
        ],
    }
    with eng.begin() as conn:
        conn.execute(
            text(
                "UPDATE catalog_items"
                " SET description = :d, spec = :s, created_by = 'admin'"
                " WHERE item = 'preset-standard'"
            ),
            {
                "d": "公文起草与 GB/T 9704 国标排版（管理员自定义尾巴）",
                "s": json.dumps(legacy_spec, ensure_ascii=False),
            },
        )

    store.seed_builtins()
    migrated = store.get_item("preset-standard")
    assert migrated is not None
    assert "GB/T 9704" not in migrated["description"]
    assert "标准公文排版（管理员自定义尾巴）" in migrated["description"]
    assert "公文写作与标准公文排版" in migrated["spec"]["welcomePrompt"]
    assert migrated["spec"]["starterPrompts"] == [
        "帮我起草一份工作推进情况汇报材料，并生成标准公文排版 Word",
        "管理员自定义保留提问示例",
    ]
