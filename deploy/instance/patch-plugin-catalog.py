"""把上游「官方组合包目录」整区从插件管理页藏掉。

插件页的卡片清单由前端 client.js 里内联的 HIDDEN_BUNDLES 决定
（后端 dsh-official-bundles 里也有一份，控制可装性）。
官方目录里的组合包（forge、subagent-codex/claude-code、语音输入等）
要么依赖 GitHub/外网 API，内网装上也跑不通——装东西只走我们的
统一市场，所以把上游各 *_BUNDLES 清单里出现过的包名全部塞进
两份 HIDDEN_BUNDLES：目录区整个空掉，插件页只剩已装列表。

上游升级后名单变化不用改这里——包名是从 lib/index.js 的
数组字面量里现解析的；文件结构变了则整段跳过（最多目录区
重新出现，不会弄坏页面）。
"""

import re
from pathlib import Path

BUNDLES_LIB = Path(
    "/usr/local/lib/node_modules/@deepseek-ai/dsh/node_modules"
    "/@deepseek-ai/dsh-official-bundles/lib/index.js"
)
TARGETS = [
    Path(
        "/usr/local/lib/node_modules/@deepseek-ai/dsh/node_modules"
        "/@deepseek-ai/dsh-client-ui-plugin-manager/lib/client.js"
    ),
    BUNDLES_LIB,
]

# 各 *_BUNDLES = [...] / new Set([...]) 字面量里的 @deepseek-ai/ 包名
ARRAY_RE = re.compile(
    r"(\w*_BUNDLES)\s*=\s*(?:new\s+Set\s*\(\s*)?\[([^\]]*)\]")
NAME_RE = re.compile(r"[`'\"](@deepseek-ai/[^`'\"]+)[`'\"]")


def catalog_names() -> set[str]:
    """从后端清单解析全部官方组合包名；解析不到就空集合（不藏）。"""
    if not BUNDLES_LIB.exists():
        return set()
    text = BUNDLES_LIB.read_text()
    names: set[str] = set()
    for const, body in ARRAY_RE.findall(text):
        if const == "HIDDEN_BUNDLES":
            continue
        names.update(NAME_RE.findall(body))
    return names


def patch_text(text: str, names: set[str]) -> str:
    if not names:
        return text
    marker = text.find("HIDDEN_BUNDLES")
    if marker < 0:
        return text
    open_bracket = text.find("[", marker)
    close = text.find("]);", open_bracket)
    if open_bracket < 0 or close < 0:
        return text
    block = text[marker:close]
    # client.js 是压缩产物，字符串是反引号；后端文件是双引号
    backtick = "`" in block
    missing = [
        n for n in sorted(names)
        if f'"{n}"' not in block and f"`{n}`" not in block
    ]
    if not missing:
        return text
    quoted = ", ".join(
        f"`{n}`" if backtick else f'"{n}"' for n in missing)
    return text[: open_bracket + 1] + quoted + ", " + text[open_bracket + 1 :]


def main() -> None:
    names = catalog_names()
    if not names:
        print("[dsh-web] 官方组合包清单没解析到，跳过目录隐藏")
        return
    for target in TARGETS:
        if not target.exists():
            print(f"[dsh-web] 插件清单文件不在，跳过改写: {target.name}")
            continue
        text = target.read_text()
        updated = patch_text(text, names)
        if updated == text:
            print(f"[dsh-web] 插件清单已改写: {target.name}")
            continue
        target.write_text(updated)
        print(
            f"[dsh-web] 插件页官方目录已整区隐藏"
            f"（{len(names)} 个包）: {target.name}")


if __name__ == "__main__":
    main()
