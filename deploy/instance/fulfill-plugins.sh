# 用户安装声明履约（docs/adr/0001：插件类）。跑在应用启动之前——
# 与预装（preinstall-plugins.sh）同水位：插件是 pnpm 大活，放在
# dsh web 的插件 apply 钩子里会把应用就绪拖过 hub 的探测预算。
# 这里先装完再起应用，实例一起来插件就可见；技能/MCP 是秒级小活，
# 留在 dsh-web-market 的 apply 里。
#
# 声明清单来自平台 GET /api/instance/market（本人声明行）；
# 幂等对账：
#   ① 声明了且 profile 还没有的 → dsh plugin add
#   ② 曾记录在 .market-fulfilled 或 profile dependencies 中非 file: 预装件、
#      但现已不在本人声明里的（含前端热装后取消声明、或管理台下架） → dsh plugin remove
set -e

: "${DSH_HOME:?}"
: "${DSH_PLATFORM_URL:?}"
: "${JUPYTERHUB_API_TOKEN:?}"

RECORD="$DSH_HOME/.market-fulfilled"
PROFILE_PKG="$DSH_HOME/profiles/web/package.json"
rm -rf "$DSH_HOME/profiles/web/"*.lock 2>/dev/null || true
touch "$RECORD"

# 声明清单 → "name@version" 行（kind=plugin）。清单取不到（平台
# 短暂不可达）时跳过本轮对账——不能把已装的当「已撤声明」卸掉。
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

# ① 装：声明了且 profile 里没有的；同名但版本落后的也要升级——
#    只看名字跳过会让管理员发的新版永远装不上（0.1.4→0.1.5 实测栽过）
while IFS= read -r spec; do
    [ -n "$spec" ] || continue
    name="${spec%@*}"
    ver="${spec##*@}"
    have_ver="$(python3 -c '
import json, sys
deps = json.load(open(sys.argv[1])).get("dependencies") or {}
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
    else
        echo "[dsh-web] 声明履约 ${spec} 失败（跳过，下次启动重试）" >&2
    fi
done < "$LIST"

# ② 卸：汇总 .market-fulfilled 与 profile dependencies 里所有非 file:（非系统预装）插件，
#    凡不在当前本人声明清单里的一律移除，彻底杜绝热装残留或下架幽灵依赖。
CANDIDATES="$(mktemp)"
python3 -c '
import json, os, sys
rec_path, pkg_path = sys.argv[1], sys.argv[2]
seen = set()
if os.path.isfile(rec_path):
    for line in open(rec_path):
        s = line.strip()
        if s:
            seen.add(s)
if os.path.isfile(pkg_path):
    try:
        deps = json.load(open(pkg_path)).get("dependencies") or {}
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
    echo "[dsh-web] 声明已撤或未声明，卸载 ${name}" >&2
    if dsh plugin --profile web remove "$name" >/tmp/fulfill-rm.log 2>&1; then
        grep -vxF "$name" "$RECORD" > "$RECORD.tmp" || true
        mv "$RECORD.tmp" "$RECORD"
    else
        echo "[dsh-web] 卸载 ${name} 失败（保留记录，下次重试）" >&2
    fi
done < "$CANDIDATES"

rm -f "$LIST" "$OK_FLAG" "$CANDIDATES"
