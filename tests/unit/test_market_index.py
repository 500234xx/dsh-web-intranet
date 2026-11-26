from app.market_index import build_market_index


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
        "description": "内网能力广场可选启用的数字员工、技能与 MCP 服务",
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
    """打包期注入的 dsh.market（本地化标题/组件/icon）进索引条目。"""
    index = build_market_index(
        [{
            "name": "@deepseek-ai/dsh-experimental-voice-input-bundle",
            "description": "Experimental voice input",
            "versions": {
                "0.2.2-rc.2": {
                    "dsh": {
                        "bundle": {"patch": "./cordis.patch.yml"},
                        "market": {
                            "title": "语音输入",
                            "description": "在本机使用 SenseVoice 转写录音",
                            "experimental": True,
                            "components": [
                                {"id": "speech-to-text",
                                 "name": "@deepseek-ai/dsh-experimental-speech-to-text",
                                 "title": "语音识别",
                                 "description": "管理语音转写服务"},
                            ],
                            "icon": "<svg/>",
                        },
                    },
                },
            },
            "time": {"0.2.2-rc.2": "2026-11-19T00:00:00Z"},
        }],
        "http://verdaccio:4873",
    )
    plugin = index["plugins"][0]
    assert plugin["title"] == "语音输入"
    assert plugin["description"] == "在本机使用 SenseVoice 转写录音"
    assert plugin["detail"]["components"][0]["title"] == "语音识别"
    assert plugin["detail"]["icon"] == "<svg/>"


def test_dependency_libs_are_not_market_items():
    """闭包依赖库（没有任何 dsh.kind/dsh.bundle 标记）不进发现页。"""
    index = build_market_index(
        [{
            "name": "dsh-experimental-session-titles-bundle",
            "versions": {"0.1.0": {
                "dsh": {"bundle": {"patch": "./cordis.patch.yml"}}}},
            "time": {},
        }, {
            "name": "zod",
            "versions": {"4.6.6": {}},
            "time": {},
        }, {
            "name": "@deepseek-ai/dsh-util-values",
            "versions": {"0.1.0": {"description": "内部工具库"}},
            "time": {},
        }],
        "http://verdaccio:4873",
    )
    names = [p["name"] for p in index["plugins"]]
    assert names == ["dsh-experimental-session-titles-bundle"]
