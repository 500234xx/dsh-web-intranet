from app.market_index import (
    build_market_index,
    load_workbench_plugins_from_manifest,
    retired_builtin_ids,
)


def test_verdaccio_document_becomes_a_market_index():
    index = build_market_index(
        [{
            "name": "dsh-web-sample",
            "description": "示例",
            "time": {"0.1.0": "2026-11-19T00:00:00Z"},
            "versions": {
                "0.1.0": {"engines": {"dsh": ">=0.2.0"},
                          "dsh": {"bundle": {"patch": "./cordis.patch.yml"}}},
                "not-a-version": {},
            },
        }],
        "http://verdaccio:4873/",
    )
    assert index["format"] == 1
    assert index["plugins"][0]["name"] == "dsh-web-sample"
    version = index["plugins"][0]["versions"][0]
    assert version["version"] == "0.1.0"
    assert version["source"] == {"type": "npm", "registry": "http://verdaccio:4873"}
    assert version["engines"] == {"dsh": ">=0.2.0"}
    assert version["publishTimestamp"] > 0


def test_empty_registry_is_a_valid_empty_index():
    index = build_market_index([], "http://verdaccio:4873")
    assert index == {
        "format": 1,
        "title": "内网工具箱",
        "description": "内网能力目录可选启用的数字员工、技能与 MCP 服务",
        "kinds": ["preset", "skill", "mcp", "plugin"],
        "plugins": [],
    }


def test_preset_manifest_rides_through():
    index = build_market_index(
        [{
            "name": "@workshop/preset-alice-weekly",
            "versions": {
                "1.0.0": {
                    "description": "周报合规专员",
                    "dsh": {
                        "kind": "preset",
                        "title": "周报专员",
                        "preset": {"presetId": "shared-weekly", "playwright": False},
                    },
                },
            },
            "time": {"1.0.0": "2026-11-26T00:00:00Z"},
        }],
        "http://verdaccio:4873",
    )
    assert len(index["plugins"]) == 1
    p = index["plugins"][0]
    assert p["kind"] == "preset"
    assert p["preset"]["presetId"] == "shared-weekly"


def test_package_display_title_comes_from_the_plugin():
    index = build_market_index(
        [{
            "name": "dsh-web-supervision",
            "versions": {
                "0.1.0": {
                    "description": "部门督办：待办、填报和月报",
                    "dsh": {"title": "督办",
                            "bundle": {"patch": "./cordis.patch.yml"}},
                },
            },
            "time": {"0.1.0": "2026-11-19T00:00:00Z"},
        }],
        "http://verdaccio:4873",
    )
    plugin = index["plugins"][0]
    assert plugin["title"] == "督办"
    assert plugin["description"] == "部门督办：待办、填报和月报"


def test_bad_package_names_are_left_out():
    index = build_market_index(
        [{"name": "Not Valid", "versions": {"0.1.0": {}}}],
        "http://verdaccio:4873",
    )
    assert index["plugins"] == []


def test_kind_and_mcp_spec_ride_on_the_dsh_manifest():
    index = build_market_index(
        [{
            "name": "dsh-web-time-mcp",
            "versions": {
                "0.1.0": {
                    "dsh": {
                        "kind": "mcp",
                        "title": "时间服务",
                        "mcp": {"transport": "streamable-http",
                              "url": "http://time:9000/mcp"},
                    },
                },
            },
            "time": {"0.1.0": "2026-11-19T00:00:00Z"},
        }, {
            "name": "dsh-web-weekly-skill",
            "versions": {"0.1.0": {"dsh": {"kind": "skill"}}},
            "time": {"0.1.0": "2026-11-19T00:00:00Z"},
        }, {
            "name": "dsh-web-plain",
            "versions": {"0.1.0": {"dsh": {"bundle": {"patch": "./p.yml"}}}},
            "time": {"0.1.0": "2026-11-19T00:00:00Z"},
        }],
        "http://verdaccio:4873",
    )
    by_name = {p["name"]: p for p in index["plugins"]}
    assert by_name["dsh-web-time-mcp"]["kind"] == "mcp"
    assert by_name["dsh-web-time-mcp"]["mcp"]["url"] == "http://time:9000/mcp"
    assert by_name["dsh-web-weekly-skill"]["kind"] == "skill"
    assert by_name["dsh-web-plain"]["kind"] == "plugin"


def test_market_detail_metadata_rides_through():
    """打包期注入的 dsh.market（本地化标题/组件/icon）对在役官方 bundle 正常进入索引条目。"""
    index = build_market_index(
        [{
            "name": "@deepseek-ai/dsh-experimental-session-search",
            "description": "Experimental session search",
            "versions": {
                "0.2.2-rc.2": {
                    "dsh": {
                        "kind": "plugin",
                        "bundle": {"patch": "./cordis.patch.yml"},
                        "market": {
                            "title": "跨历史会话检索",
                            "description": "支持按关键词跨个人全部历史会话全文检索问答记录与结论",
                            "experimental": True,
                            "components": [
                                {"id": "session-search",
                                 "name": "@deepseek-ai/dsh-experimental-session-search",
                                 "title": "会话全文检索",
                                 "description": "检索个人历史会话上下文"},
                            ],
                            "icon": "<svg/>",
                        },
                    },
                },
            },
            "time": {"0.2.2-rc.2": "2026-11-30T00:00:00Z"},
        }],
        "http://verdaccio:4873",
    )
    assert len(index["plugins"]) == 1
    plugin = index["plugins"][0]
    assert plugin["title"] == "跨历史会话检索"
    assert plugin["description"] == "支持按关键词跨个人全部历史会话全文检索问答记录与结论"
    assert plugin["detail"]["components"][0]["title"] == "会话全文检索"
    assert plugin["detail"]["icon"] == "<svg/>"


def test_retired_builtin_ids_filtered_and_manifest_10_plugins_loaded():
    """已列入 plugins-manifest.json retired_builtin_ids 的清退插件与历史旧包一律剔除，18 款纯离线在役插件（14 通用默认开启 + 4 按需开启）保留。"""
    manifest_plugins = load_workbench_plugins_from_manifest()
    assert len(manifest_plugins) == 18
    assert sum(1 for p in manifest_plugins if p["default_enabled"]) == 14
    assert sum(1 for p in manifest_plugins if not p["default_enabled"]) == 4
    assert any(p["item"] == "dsh-tool-search" and p["version"] == "0.1.19" and p["default_enabled"] is True for p in manifest_plugins)
    assert any(p["item"] == "dsh-compaction-weave" and p["version"] == "0.8.24" and p["default_enabled"] is True for p in manifest_plugins)
    assert any(p["item"] == "@deepseek-ai/dsh-session-auto-resume" and p["version"] == "0.3.0-rc.4" and p["default_enabled"] is True for p in manifest_plugins)
    assert any(p["item"] == "@deepseek-ai/dsh-timeline" and p["version"] == "0.3.0-rc.4" and p["default_enabled"] is False for p in manifest_plugins)
    assert any(p["item"] == "dsh-univer-office" and p["version"] == "0.6.2" and p["default_enabled"] is True for p in manifest_plugins)
    assert any(p["item"] == "dsh-sgcc-sso-auth" and p["version"] == "2.2.0" and p["default_enabled"] is True for p in manifest_plugins)
    assert not any(p["item"] == "dsh-kill-ai-slop" for p in manifest_plugins)
    assert any(p["item"] == "dsh-message-rewind" and p["version"] == "1.7.8" and p["default_enabled"] is True for p in manifest_plugins)
    assert any(p["item"] == "dsh-language-guard" and p["version"] == "0.4.1" and p["default_enabled"] is True for p in manifest_plugins)
    assert any(p["item"] == "dsh-prime-memory" and p["version"] == "0.36.0" and p["default_enabled"] is True for p in manifest_plugins)
    assert not any(p["item"] in {"dsh-kill-ai-slop", "dsh-prompt-bar", "gongwen-skill", "@deepwhale-cn/dsh-doc-merge", "dsh-web-microcompact"} for p in manifest_plugins)
    assert any(p["item"] == "@jeffreylong/dsh-mindmap" and p["version"] == "0.2.1" and p["default_enabled"] is False for p in manifest_plugins)
    assert any(p["item"] == "dsh-xmind-excel" and p["version"] == "1.0.6" and p["default_enabled"] is False for p in manifest_plugins)
    assert any(p["item"] == "dsh-ppt" and p["version"] == "1.3.2" and p["default_enabled"] is True for p in manifest_plugins)
    assert any(p["item"] == "dsh-md-plus" and p["version"] == "0.6.2" and p["default_enabled"] is True for p in manifest_plugins)
    assert any(p["item"] == "dsh-genui" and p["version"] == "0.3.6" and p["default_enabled"] is True for p in manifest_plugins)

    retired = retired_builtin_ids()
    assert "dsh-univer-office" not in retired
    assert "dsh-language-guard" not in retired
    assert "dsh-compaction-weave" not in retired
    assert "dsh-web-microcompact" in retired
    for expected_retired in (
        "dsh-kill-ai-slop",
        "dsh-prompt-bar",
        "gongwen-skill",
        "@deepwhale-cn/dsh-doc-merge",
        "dsh-office-kit",
        "dsh-deepread",
        "dsh-markdown-editor-typora",
        "dsh-notify-me",
        "dsh-drawai",
        "dsh-file-review",
        "dsh-agent-compare",
        "dsh-office-tools",
        "dsh-excel-chat",
        "@tt-a1i/archify-dsh",
        "dsh-context",
        "@deepseek-ai/dsh-experimental-voice-input-bundle",
        "@caoxiaoa/dsh-office-desk",
        "dsh-ppt-master-wrapper",
        "@deepwhale-cn/dsh-doc-qc",
        "dsh-doc-share",
        "mcp-office-toolkit",
        "mcp-enterprise-utils",
        "preset-platform-guide",
        "preset-doc-writer",
        "preset-portal-inspector",
        "preset-table-reconciler",
        "preset-contract-auditor",
        "preset-web-researcher",
        "preset-doc-publisher",
        "preset-intranet-mail",
        "skill-docx-audit",
        "skill-sgcc-gongwen",
    ):
        assert expected_retired in retired

    docs = [
        {
            "name": pkg_name,
            "versions": {"1.0.0": {"dsh": {"kind": "plugin", "title": pkg_name}}},
            "time": {"1.0.0": "2026-11-30T00:00:00Z"},
        }
        for pkg_name in (
            "@deepseek-ai/dsh-experimental-voice-input-bundle",
            "dsh-office-kit",
            "dsh-deepread",
            "dsh-markdown-editor-typora",
            "dsh-notify-me",
            "dsh-drawai",
            "dsh-file-review",
            "dsh-agent-compare",
            "dsh-univer-office",
            "dsh-md-plus",
            "dsh-kill-ai-slop",
            "gongwen-skill",
            "@deepwhale-cn/dsh-doc-merge",
        )
    ]
    index = build_market_index(docs, "http://verdaccio:4873")
    names = [p["name"] for p in index["plugins"]]
    assert names == [
        "dsh-md-plus",
        "dsh-univer-office",
    ]


def test_dependency_libs_are_not_market_items():
    """闭包依赖库（没有任何 dsh.kind/dsh.bundle 标记）不进发现页。"""
    index = build_market_index(
        [{
            "name": "@deepseek-ai/dsh-experimental-session-titles-bundle",
            "versions": {"0.2.2-rc.2": {
                "dsh": {"bundle": {"patch": "./cordis.patch.yml"}}}},
            "time": {},
        }, {
            "name": "zod",
            "versions": {"3.24.1": {}},
            "time": {},
        }, {
            "name": "@deepseek-ai/dsh-util-values",
            "versions": {"0.1.0": {"description": "内部工具库"}},
            "time": {},
        }],
        "http://verdaccio:4873",
    )
    names = [p["name"] for p in index["plugins"]]
    assert names == ["@deepseek-ai/dsh-experimental-session-titles-bundle"]
