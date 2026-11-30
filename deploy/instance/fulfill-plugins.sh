# 用户安装声明履约（docs/adr/0001 & ADR 0006：插件与业务应用类）。跑在应用启动之前——
# 与预装（preinstall-plugins.sh）同水位：插件是 pnpm 大活，放在
# dsh web 的插件 apply 钩子里会把应用就绪拖过 hub 的探测预算。
# 这里先装完再起应用，实例一起来插件就可见；技能/MCP 是秒级小活，
# 留在 dsh-web-market 的 apply 里。
#
# 版本平滑升级自愈机制：
#   - 比对镜像 /opt/dsh-web/market-bundles/.bundle-sha256 与用户卷 $DSH_HOME/.market-bundle-sha256；
#   - 一旦制品指纹变化（如平台升级或同版本补丁重发），自动清空存量 pnpm 缓存/store/lockfile
#     并将非 file: 插件重置重装，根治 ERR_PNPM_TARBALL_INTEGRITY 校验阻塞与旧包缓存残留；
#   - 内网局域网下收紧 npm/pnpm 重试窗口（1s~3s，最多 1 次），杜绝分钟级指数退避卡爆 Hub 300s 预算。
set -e

: "${DSH_HOME:?}"
: "${DSH_PLATFORM_URL:?}"
: "${JUPYTERHUB_API_TOKEN:?}"

export npm_config_fetch_retries=1
export npm_config_fetch_retry_mintimeout=1000
export npm_config_fetch_retry_maxtimeout=3000

RECORD="$DSH_HOME/.market-fulfilled"
BUNDLE_STAMP="$DSH_HOME/.market-bundle-sha256"
IMAGE_BUNDLE_SHA_FILE="/opt/dsh-web/market-bundles/.bundle-sha256"
PROFILE_PKG="$DSH_HOME/profiles/web/package.json"
rm -rf "$DSH_HOME/profiles/web/"*.lock 2>/dev/null || true
touch "$RECORD"

purge_pnpm_caches() {
    rm -rf "$HOME/.cache/pnpm" "$HOME/.pnpm-state" "$HOME/.local/share/pnpm/store" \
           "$DSH_HOME/profiles/web/pnpm-lock.yaml" \
           "$DSH_HOME/profiles/web/node_modules/.pnpm/lock.yaml" 2>/dev/null || true
}

CURRENT_BUNDLE_SHA=""
if [ -f "$IMAGE_BUNDLE_SHA_FILE" ]; then
    CURRENT_BUNDLE_SHA="$(tr -d '[:space:]' < "$IMAGE_BUNDLE_SHA_FILE" 2>/dev/null || true)"
elif [ -d "/opt/dsh-web/market-bundles" ]; then
    CURRENT_BUNDLE_SHA="$(sha256sum /opt/dsh-web/market-bundles/*.tgz 2>/dev/null | sha256sum | awk '{print $1}' || true)"
fi
SAVED_BUNDLE_SHA=""
if [ -f "$BUNDLE_STAMP" ]; then
    SAVED_BUNDLE_SHA="$(tr -d '[:space:]' < "$BUNDLE_STAMP" 2>/dev/null || true)"
fi

# 声明清单 → "name@version" 行（kind=plugin）。平台暂不可达时跳过本轮对账。
LIST="$(mktemp)"
OK_FLAG="$(mktemp)"
rm -f "$OK_FLAG"
if curl -sS -m 30 -H "Authorization: token ${JUPYTERHUB_API_TOKEN}" \
    "${DSH_PLATFORM_URL}/api/instance/market" > "${LIST}.raw" 2>/dev/null; then
    python3 -c '
import json, sys
try:
    rows = json.load(open(sys.argv[1])).get("items") or []
except Exception:
    sys.exit(1)
for r in rows:
    if r.get("kind") != "plugin":
        continue
    name, ver = r.get("item"), (r.get("spec") or {}).get("version")
    if name and ver:
        print(f"{name}@{ver}")
' "${LIST}.raw" > "$LIST" && touch "$OK_FLAG"
fi
rm -f "${LIST}.raw"

[ -f "$OK_FLAG" ] || { rm -f "$LIST" "$OK_FLAG"; exit 0; }

# 0. 若单独手动调用 fulfill-plugins.sh（未经 start.sh 0.4 预清理）且镜像离线插件包指纹已变更，
#    清理存量卷内的旧 pnpm 缓存与非 file: 依赖映射，确保拉取最新制品且零完整性冲突。
if [ "${DSH_BUNDLE_CACHE_RESET:-0}" != "1" ] && [ -n "$CURRENT_BUNDLE_SHA" ] && [ "$CURRENT_BUNDLE_SHA" != "$SAVED_BUNDLE_SHA" ]; then
    echo "[dsh-web] 检测到内置插件制品指纹更新 (${SAVED_BUNDLE_SHA:-initial} -> ${CURRENT_BUNDLE_SHA})，清理旧 pnpm 缓存以同步最新插件包" >&2
    purge_pnpm_caches
    python3 -c '
import json, pathlib, shutil, sys
pkg_file = pathlib.Path(sys.argv[1])
if pkg_file.is_file():
    data = json.loads(pkg_file.read_text("utf-8"))
    deps = data.get("dependencies")
    if isinstance(deps, dict):
        removed = [k for k, v in list(deps.items()) if not str(v).startswith("file:")]
        for k in removed:
            deps.pop(k, None)
            nm_target = pkg_file.parent / "node_modules" / pathlib.Path(*k.split("/"))
            if nm_target.is_symlink() or nm_target.is_file():
                nm_target.unlink(missing_ok=True)
            elif nm_target.exists():
                shutil.rmtree(nm_target, ignore_errors=True)
        pkg_file.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")
' "$PROFILE_PKG" 2>/dev/null || true
    : > "$RECORD"
fi

# ① 先卸：汇总 .market-fulfilled 与 profile dependencies 里所有非 file:（非系统预装）插件，
#    凡不在当前本人声明清单里的一律先行卸载。
CANDIDATES="$(mktemp)"
python3 -c '
import json, os, sys
rec_path, pkg_path = sys.argv[1], sys.argv[2]
seen = set()
if os.path.isfile(rec_path):
    for line in open(rec_path, encoding="utf-8"):
        s = line.strip()
        if s:
            seen.add(s)
if os.path.isfile(pkg_path):
    try:
        deps = json.load(open(pkg_path, encoding="utf-8")).get("dependencies") or {}
        for k, v in deps.items():
            if not str(v).startswith("file:"):
                seen.add(k)
    except Exception:
        pass
for name in sorted(seen):
    print(name)
' "$RECORD" "$PROFILE_PKG" > "$CANDIDATES"

WANTED_NAMES=" $(sed 's/@[^@]*$//' "$LIST" | tr '\n' ' ') "
while IFS= read -r name; do
    [ -n "$name" ] || continue
    case "$WANTED_NAMES" in
        *" $name "*) continue ;;
    esac
    in_pkg="$(python3 -c '
import json, os, sys
p, target = sys.argv[1], sys.argv[2]
if not os.path.isfile(p):
    sys.exit(0)
deps = json.load(open(p, encoding="utf-8")).get("dependencies") or {}
if target in deps and not str(deps[target]).startswith("file:"):
    print("1")
' "$PROFILE_PKG" "$name" 2>/dev/null || true)"
    if [ "$in_pkg" != "1" ]; then
        grep -vxF "$name" "$RECORD" > "$RECORD.tmp" || true
        mv "$RECORD.tmp" "$RECORD"
        continue
    fi
    echo "[dsh-web] 声明已撤或插件已退役，卸载 ${name}" >&2
    if dsh plugin --profile web remove "$name" >/tmp/fulfill-rm.log 2>&1; then
        grep -vxF "$name" "$RECORD" > "$RECORD.tmp" || true
        mv "$RECORD.tmp" "$RECORD"
    else
        echo "[dsh-web] CLI 卸载 ${name} 返回非零，执行 profile 清单兜底清理" >&2
        python3 -c '
import json, pathlib, shutil, sys
pkg_file = pathlib.Path(sys.argv[1])
target = sys.argv[2]
if pkg_file.is_file():
    data = json.loads(pkg_file.read_text("utf-8"))
    deps = data.get("dependencies")
    if isinstance(deps, dict) and target in deps and not str(deps[target]).startswith("file:"):
        deps.pop(target, None)
        pkg_file.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")
nm_target = pkg_file.parent / "node_modules" / pathlib.Path(*target.split("/"))
if nm_target.exists() or nm_target.is_symlink():
    if nm_target.is_symlink() or nm_target.is_file():
        nm_target.unlink(missing_ok=True)
    else:
        shutil.rmtree(nm_target, ignore_errors=True)
' "$PROFILE_PKG" "$name" 2>/dev/null || true
        grep -vxF "$name" "$RECORD" > "$RECORD.tmp" || true
        mv "$RECORD.tmp" "$RECORD"
    fi
done < "$CANDIDATES"

# ② 再装：声明了且 profile 里没有的；同名但版本落后的自动升级；若遇到完整性缓存冲突自动清缓存重试一次
ADD_FAILED=0
while IFS= read -r spec; do
    [ -n "$spec" ] || continue
    name="${spec%@*}"
    ver="${spec##*@}"
    have_ver="$(python3 -c '
import json, sys
deps = json.load(open(sys.argv[1], encoding="utf-8")).get("dependencies") or {}
v = str(deps.get(sys.argv[2], ""))
print("" if v.startswith("file:") else v.lstrip("^~"))
' "$PROFILE_PKG" "$name" 2>/dev/null || true)"
    if [ "$have_ver" = "$ver" ]; then
        echo "[dsh-web] 声明履约 ${spec} 已在 profile（跳过）"
        grep -qxF "$name" "$RECORD" || echo "$name" >> "$RECORD"
        continue
    fi
    if [ -n "$have_ver" ]; then
        echo "[dsh-web] 声明履约升级 ${name} ${have_ver} → ${spec}" >&2
    else
        echo "[dsh-web] 声明履约安装 ${spec}" >&2
    fi
    if dsh plugin --profile web add -w "$spec" >/tmp/fulfill-add.log 2>&1; then
        grep -qxF "$name" "$RECORD" || echo "$name" >> "$RECORD"
    elif grep -qE "ERR_PNPM_TARBALL_INTEGRITY|ERR_PNPM_OUTDATED_LOCKFILE|ERR_PNPM_LOCKFILE" /tmp/fulfill-add.log 2>/dev/null; then
        echo "[dsh-web] 检测到 ${spec} 缓存完整性冲突，清理 pnpm 缓存后立即重试" >&2
        purge_pnpm_caches
        if dsh plugin --profile web add -w "$spec" >/tmp/fulfill-add.log 2>&1; then
            grep -qxF "$name" "$RECORD" || echo "$name" >> "$RECORD"
        else
            ADD_FAILED=1
            echo "[dsh-web] 声明履约 ${spec} 重试仍失败（跳过，下次启动重试）" >&2
        fi
    else
        ADD_FAILED=1
        echo "[dsh-web] 声明履约 ${spec} 失败（跳过，下次启动重试）" >&2
    fi
done < "$LIST"

if [ "$ADD_FAILED" -eq 0 ] && [ -n "$CURRENT_BUNDLE_SHA" ]; then
    printf '%s\n' "$CURRENT_BUNDLE_SHA" > "$BUNDLE_STAMP"
fi

rm -f "$LIST" "$OK_FLAG" "$CANDIDATES"
