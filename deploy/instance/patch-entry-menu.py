"""去掉「更多」菜单里的「浏览更多插件」：插件页已经有发现入口，这里重复了。
未固定的自定义入口和「创建你的插件」保留。"""

from pathlib import Path

TARGET = Path(
    "/usr/local/lib/node_modules/@deepseek-ai/dsh/node_modules"
    "/@deepseek-ai/dsh-client-ui-entry-customization/lib/client.js"
)
OLD = "browsable&&(0,react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.MenuItemButton,{separatorBefore:"
NEW = "false&&(0,react_jsx_runtime.jsx)(_deepseek_ai_dsh_client_ui_primitives.MenuItemButton,{separatorBefore:"


def patch_text(text: str) -> str:
    if OLD not in text:
        return text
    return text.replace(OLD, NEW, 1)


def main() -> None:
    if not TARGET.exists():
        print("[dsh-web] entry-customization 文件不在，跳过改写")
        return
    text = TARGET.read_text()
    updated = patch_text(text)
    if updated == text:
        print("[dsh-web] entry-customization 已改写")
        return
    TARGET.write_text(updated)
    print("[dsh-web] 「更多」里的重复插件入口已隐藏")


if __name__ == "__main__":
    main()
