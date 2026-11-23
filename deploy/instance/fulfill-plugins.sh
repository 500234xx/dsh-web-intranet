# 用户安装声明履约（docs/adr/0001：插件类）。跑在应用启动之前——
# 与预装（preinstall-plugins.sh）同水位：插件是 pnpm 大活，放在
# dsh web 的插件 apply 钩子里会把应用就绪拖过 hub 的探测预算
# （两台机同型故障：180s 超时 → 容器被杀 → 半途 pnpm 留残废
# node_modules → 后续启动也装不上）。这里先装完再起应用，实例
# 一起来插件就可见；技能/MCP 是秒级小活，仍留在 dsh-web-market
# 的 apply 里。
#
# 声明清单来自平台 GET /api/instance/market（本人声明行）；
# 幂等对账：package.json 已声明的跳过，曾履约、现已不在声明里的
# 卸载。记录写在 $DSH_HOME/.market-fulfilled。
set -e

: "${DSH_HOME:?}"
: "${DSH_PLATFORM_URL:?}"
: "${JUPYTERHUB_API_TOKEN:?}"

RECORD="$DSH_HOME/.market-fulfilled"
touch "$RECORD"

# 声明清单 → "name@version" 行（kind=plugin）。清单取不到（平台
# 短暂不可达）时跳过本轮对账——不能把已装的当「已撤声明」卸掉。
LIST="$(mktemp)"
OK_FLAG="$(mktemp)"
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

# ① 装：声明了且 profile 里还没有的
while IFS= read -r spec; do
    [ -n "$spec" ] || continue
    name="${spec%%@*}"
    if grep -q "\"${name}\"" "$DSH_HOME/profiles/web/package.json" 2>/dev/null; then
        echo "[dsh-web] 声明履约 ${name} 已在 profile（跳过）"
        grep -qxF "$name" "$RECORD" || echo "$name" >> "$RECORD"
        continue
    fi
    echo "[dsh-web] 声明履约安装 ${spec}" >&2
    if dsh plugin --profile web add -w "$spec" >/tmp/fulfill-add.log 2>&1; then
        grep -qxF "$name" "$RECORD" || echo "$name" >> "$RECORD"
    else
        echo "[dsh-web] 声明履约 ${spec} 失败（跳过，下次启动重试）" >&2
    fi
done < "$LIST"

# ② 卸：曾履约、现在不在声明清单里的（只在清单取到时执行）
[ -f "$OK_FLAG" ] || { rm -f "$LIST" "$OK_FLAG"; exit 0; }
while IFS= read -r name; do
    [ -n "$name" ] || continue
    case " $(tr '\n' ' ' < "$LIST" | sed 's/@[^ ]*//g') " in
        *" $name "*) continue ;;
    esac
    echo "[dsh-web] 声明已撤，卸载 ${name}" >&2
    if dsh plugin --profile web remove "$name" >/tmp/fulfill-rm.log 2>&1; then
        grep -vxF "$name" "$RECORD" > "$RECORD.tmp" || true
        mv "$RECORD.tmp" "$RECORD"
    else
        echo "[dsh-web] 卸载 ${name} 失败（保留记录，下次重试）" >&2
    fi
done < "$RECORD"

rm -f "$LIST"
