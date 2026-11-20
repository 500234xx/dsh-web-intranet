"""把 GitHub 评审的 forge 包从插件管理页藏掉。

插件页的卡片清单由前端 client.js 里内联的 HIDDEN_BUNDLES 决定
（后端 dsh-official-bundles 里也有一份，控制可装性）。
forge-bundle 依赖 GitHub，内网不可用，把它塞进两份 HIDDEN_BUNDLES。
"""

from pathlib import Path

TARGETS = [
    Path(
        "/usr/local/lib/node_modules/@deepseek-ai/dsh/node_modules"
        "/@deepseek-ai/dsh-client-ui-plugin-manager/lib/client.js"
    ),
    Path(
        "/usr/local/lib/node_modules/@deepseek-ai/dsh/node_modules"
        "/@deepseek-ai/dsh-official-bundles/lib/index.js"
    ),
]
FORGE = '"@deepseek-ai/dsh-experimental-forge-bundle"'
# client.js 是压缩产物，字符串是反引号；后端文件是双引号
FORGE_BACKTICK = "`@deepseek-ai/dsh-experimental-forge-bundle`"


def patch_text(text: str) -> str:
    marker = text.find("HIDDEN_BUNDLES")
    if marker < 0:
        return text
    open_bracket = text.find("[", marker)
    close = text.find("]);", open_bracket)
    if open_bracket < 0 or close < 0:
        return text
    block = text[marker:close]
    if FORGE in block or FORGE_BACKTICK in block:
        return text
    quoted = FORGE_BACKTICK if "`" in block else FORGE
    return text[: open_bracket + 1] + quoted + ", " + text[open_bracket + 1 :]


def main() -> None:
    for target in TARGETS:
        if not target.exists():
            print(f"[dsh-web] 插件清单文件不在，跳过改写: {target.name}")
            continue
        text = target.read_text()
        updated = patch_text(text)
        if updated == text:
            print(f"[dsh-web] 插件清单已改写: {target.name}")
            continue
        target.write_text(updated)
        print(f"[dsh-web] 插件清单已藏掉 forge 包: {target.name}")


if __name__ == "__main__":
    main()
