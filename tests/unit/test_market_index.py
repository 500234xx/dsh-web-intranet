from app.market_index import build_market_index


def test_verdaccio_document_becomes_a_market_index():
    index = build_market_index(
        [{
            "name": "dsh-web-sample",
            "description": "示例",
            "time": {"0.1.0": "2026-11-19T00:00:00Z"},
            "versions": {
                "0.1.0": {"engines": {"dsh": ">=0.2.0"}},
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
        "title": "内网插件",
        "description": "内网 npm 源里可以安装的插件",
        "plugins": [],
    }


def test_package_display_title_comes_from_the_plugin():
    index = build_market_index(
        [{
            "name": "dsh-web-supervision",
            "versions": {
                "0.1.0": {
                    "description": "部门督办：待办、填报和月报",
                    "dsh": {"title": "督办"},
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
