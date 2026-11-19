"""让侧边栏浏览器的地址栏打开实例里的 Chromium，而不是直接嵌目标网站。"""

from pathlib import Path

TARGET = Path(
    "/usr/local/lib/node_modules/@deepseek-ai/dsh/node_modules"
    "/@deepseek-ai/dsh-client-ui-sidebar-browser/lib/client.js"
)
OLD = "element.src=current.target.url;"
NEW = (
    "element.src=(function(u){try{var m=location.pathname.match(/^(\\/user\\/[^/]+\\/)/);"
    "var prefix=m?m[1]:'/';"
    "if(!u||String(u).indexOf(location.origin+prefix+'browser/view.html')===0)return u;"
    "if(!/^https?:\\/\\//i.test(u))return u;"
    "return location.origin+prefix+'browser/view.html?url='+encodeURIComponent(u)"
    "}catch(e){return u}})(current.target.url);"
)


def patch_text(text: str) -> str:
    if OLD not in text:
        return text
    return text.replace(OLD, NEW, 1)


def main() -> None:
    if not TARGET.exists():
        print("[dsh-web] 侧边栏浏览器文件不在，跳过改写")
        return
    text = TARGET.read_text()
    updated = patch_text(text)
    if updated == text:
        print("[dsh-web] 侧边栏浏览器已改写")
        return
    TARGET.write_text(updated)
    print("[dsh-web] 侧边栏浏览器改为打开实例里的画面")


if __name__ == "__main__":
    main()
