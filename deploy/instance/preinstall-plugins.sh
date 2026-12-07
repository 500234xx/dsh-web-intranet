# 预装插件：部署配置的 DSH_PLUGINS 名单（空格分隔，名字对应
# /opt/dsh-plugins 下的目录）逐项 dsh plugin add 进 web profile，用户
# 实例启动即装好。安装记录写在 $DSH_HOME/.deploy-plugins；名单里移除
# 的插件下次启动按记录卸载。profile 在持久卷上，重复启动是幂等的。
# 注意 pnpm file: 依赖是安装时拷贝的：插件内容变了要重装，否则卷里
# 留着旧拷贝——按安装记录和目录指纹决定是否重装。
# 约束：名单项 = /opt/dsh-plugins 下的目录名 = 包名（scoped 包未支持）。
# 独立成脚本供 start.sh 调用和 e2e 在容器内按不同名单直接验证。
set -e

# 启动前尚无 dsh web 进程，清理上次容器强停可能遗留的 profile 原子写锁文件
rm -rf "$DSH_HOME/profiles/web/"*.lock 2>/dev/null || true

PLUGIN_LIST="$DSH_HOME/.deploy-plugins"
STAMP_FILE="$DSH_HOME/.deploy-plugins-stamp"
touch "$PLUGIN_LIST"
# 只在未设置时填默认；显式设空（DSH_PLUGINS=）表示不预装、卸载全部
# 默认=系统必须件六件（平台骨架：导航与设置/资料库/工具箱与数字员工/受控浏览器实况/更多菜单/默认模型）
: "${DSH_PLUGINS=dsh-web-nav dsh-web-library dsh-web-market dsh-web-browser-sidebar dsh-web-entry-menu dsh-web-default-model}"
# 浏览器用 DSH 自带的侧边浏览器，不另装画面插件
KEEP_PLUGINS="${DSH_PLUGINS-}"
_PLUGINS_DIR="${DSH_PLUGINS_DIR:-/opt/dsh-plugins}"

# 单次 Python 预扫描：提取已在 package.json 登记的插件集合与当前镜像插件目录轻量指纹
_PRE_SCAN="$(python3 - "$DSH_HOME/profiles/web/package.json" "$_PLUGINS_DIR" "$KEEP_PLUGINS" <<'PY' 2>/dev/null || true
import hashlib, json, pathlib, sys

pkg_file = pathlib.Path(sys.argv[1])
plugins_dir = pathlib.Path(sys.argv[2])
pkgs = [p for p in sys.argv[3].split() if p]

ok_pkgs = []
if pkg_file.is_file():
    try:
        data = json.loads(pkg_file.read_text("utf-8"))
        deps = data.get("dependencies") or {}
        bundles = ((data.get("dsh") or {}).get("profile") or {}).get("bundles")
        for name in pkgs:
            if name not in deps:
                continue
            if isinstance(bundles, list) and name not in bundles:
                continue
            ok_pkgs.append(name)
    except Exception:
        pass

h = hashlib.sha256()
h.update(("pkgs:" + " ".join(pkgs) + "\n").encode("utf-8"))
for pkg in pkgs:
    pdir = plugins_dir / pkg
    if not pdir.is_dir():
        h.update(f"missing:{pkg}\n".encode("utf-8"))
        continue
    for rel in ("package.json", "cordis.patch.yml", "host.js", "client.js", "lib/client.js", "lib/index.js", "lib/host.js"):
        fp = pdir / rel
        if fp.is_file():
            st = fp.stat()
            h.update(f"{pkg}/{rel}:{st.st_size}:{st.st_mtime_ns}\n".encode("utf-8"))
    sdir = pdir / "skills"
    if sdir.is_dir():
        for sk_md in sorted(sdir.glob("*/SKILL.md")):
            st = sk_md.stat()
            h.update(f"{pkg}/skills/{sk_md.parent.name}:{st.st_size}:{st.st_mtime_ns}\n".encode("utf-8"))

print(" ".join(ok_pkgs) + "|" + h.hexdigest())
PY
)"
_MANIFEST_OK_PKGS=" ${_PRE_SCAN%%|*} "
_NEW_STAMP="${_PRE_SCAN#*|}"
_SYNC_ERR=0

for _pkg in $KEEP_PLUGINS; do
    _d="${_PLUGINS_DIR}/${_pkg}"
    if [ ! -d "$_d" ]; then
        echo "[dsh-web] 预装插件 ${_pkg} 不在镜像里（跳过）" >&2
        continue
    fi
    _installed="$DSH_HOME/profiles/web/node_modules/${_pkg}"
    _in_pkg_manifest=0
    case "$_MANIFEST_OK_PKGS" in
        *" $_pkg "*) _in_pkg_manifest=1 ;;
    esac
    _inst_nonempty=0
    if [ -d "$_installed" ] && [ -n "$(ls -A "$_installed" 2>/dev/null || true)" ]; then
        _inst_nonempty=1
    fi
    if [ "$_in_pkg_manifest" = "1" ]; then
        # 黄金 Profile 刚克隆且插件目录非空时跳过重复拷贝，毫秒级放行。
        if [ "${DSH_BUNDLE_CACHE_RESET:-0}" = "1" ] && [ "$_inst_nonempty" = "1" ] && [ -f "$DSH_HOME/profiles/web/.golden-meta.json" ]; then
            grep -qxF "$_pkg" "$PLUGIN_LIST" || echo "$_pkg" >> "$PLUGIN_LIST"
        # pnpm node_modules 完整（含 .modules.yaml）且目标插件目录非空时原地同步；
        # 缺 .modules.yaml、空目录或悬空软链时走真实 dsh plugin add 重建。
        elif [ -f "$DSH_HOME/profiles/web/node_modules/.modules.yaml" ] && [ "$_inst_nonempty" = "1" ]; then
            mkdir -p "$_installed"
            cp -a "$_d/." "$_installed/"
            grep -qxF "$_pkg" "$PLUGIN_LIST" || echo "$_pkg" >> "$PLUGIN_LIST"
        else
            echo "[dsh-web] 安装预装插件 ${_pkg}"
            if dsh plugin --profile web add -w "file://${_d}/"; then
                grep -qxF "$_pkg" "$PLUGIN_LIST" || echo "$_pkg" >> "$PLUGIN_LIST"
            else
                _SYNC_ERR=1
                echo "[dsh-web] 插件 ${_pkg} 安装失败（跳过）" >&2
            fi
        fi
    else
        echo "[dsh-web] 安装预装插件 ${_pkg}"
        if dsh plugin --profile web add -w "file://${_d}/"; then
            grep -qxF "$_pkg" "$PLUGIN_LIST" || echo "$_pkg" >> "$PLUGIN_LIST"
        else
            _SYNC_ERR=1
            echo "[dsh-web] 插件 ${_pkg} 安装失败（跳过）" >&2
        fi
    fi
    # 插件随包技能：同步进 $DSH_HOME/skills/<name>/——
    # dsh-skill-filesystem 的 user-dsh 技能根，会话里自动可见
    _sd="${_PLUGINS_DIR}/${_pkg}/skills"
    if [ -d "$_sd" ]; then
        mkdir -p "$DSH_HOME/skills"
        for _sk in "$_sd"/*/; do
            [ -d "$_sk" ] || continue
            cp -Rf "$_sk" "$DSH_HOME/skills/"
        done
    fi
done
while IFS= read -r _pkg; do
    [ -n "$_pkg" ] || continue
    case " $KEEP_PLUGINS " in *" $_pkg "*) continue;; esac
    echo "[dsh-web] 卸载已移除的插件 ${_pkg}"
    # 连带清掉它同步过的技能目录
    _sd="${_PLUGINS_DIR}/${_pkg}/skills"
    if [ -d "$_sd" ]; then
        for _sk in "$_sd"/*/; do
            [ -d "$_sk" ] || continue
            rm -rf "$DSH_HOME/skills/$(basename "$_sk")"
        done
    fi
    if dsh plugin --profile web remove "$_pkg" </dev/null; then
        # grep 无匹配返回 1：记录里最后一项被移除时也要清空文件
        grep -vxF "$_pkg" "$PLUGIN_LIST" > "$PLUGIN_LIST.tmp" || true
        mv "$PLUGIN_LIST.tmp" "$PLUGIN_LIST"
    else
        _SYNC_ERR=1
        echo "[dsh-web] 插件 ${_pkg} 卸载失败（保留记录，下次重试）" >&2
    fi
done < "$PLUGIN_LIST"

if [ "$_SYNC_ERR" -eq 0 ] && [ -n "$_NEW_STAMP" ]; then
    printf '%s\n' "$_NEW_STAMP" > "$STAMP_FILE"
fi
