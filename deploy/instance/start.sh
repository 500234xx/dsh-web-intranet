#!/bin/bash
# 实例入口：起 DSH → 用启动令牌换登录 cookie → standaloneproxy 注入 cookie 转发。
#
# 浏览器请求路径：CHP → 本容器的 8888（standaloneproxy）→ 127.0.0.1:3080（DSH）。
# 令牌只出现在容器内部，浏览器和地址栏永远看不到。
set -euo pipefail

# ============ root 初始化段 ============
# 容器以 root 起跑只为三件事：修卷权限、Landlock 内核检查、iptables 分段
# （internal 只放行平台服务、egress 全放开）；随后降权到 dsh 用户重跑本
# 脚本（--as-user），服务进程全非 root。
if [ "$(id -u)" = "0" ] && [ "${1:-}" != "--as-user" ]; then
    # 持久卷可能来自早期 root 运行的版本，或宿主重建后属主漂移；保证 dsh 可写
    chown -R dsh:dsh /home/dsh

    # Landlock 内核支持检查：完全不支持则拒绝启动（命令沙箱是安全边界，
    # 没有它工作区外写限制不成立）；ABI 较旧只告警——工作区外写仍然生效
    python3 - <<'PY'
import ctypes, sys
try:
    abi = ctypes.CDLL(None, use_errno=True).syscall(
        444, None, 0, 1)  # landlock_create_ruleset(NULL,0,VERSION)
except AttributeError:
    print("[dsh-web] Landlock 不支持：内核未提供该系统调用，实例拒绝启动",
          file=sys.stderr)
    sys.exit(1)
if abi < 1:
    err = ctypes.get_errno()
    print(f"[dsh-web] Landlock 不支持（errno={err}）：内核 <5.13 或 LSM 未启用，"
          "实例拒绝启动", file=sys.stderr)
    sys.exit(1)
if abi < 3:
    print(f"[dsh-web] Landlock ABI v{abi} 部分生效（较旧）："
          "工作区写限制生效，其余能力按内核版本降级", file=sys.stderr)
else:
    print(f"[dsh-web] Landlock ABI v{abi}")
PY

    # 出网网卡由 hub 在启动前接上。internal 网本身没有默认路由，
    # 这里补上，随后防火墙仍默认丢弃，只放行名单里的地址。
    if [ -n "${DSH_EGRESS_GATEWAY:-}" ] && command -v route >/dev/null 2>&1; then
        route -n | awk '$1=="0.0.0.0"{found=1} END{exit found?0:1}' \
            || route add default gw "${DSH_EGRESS_GATEWAY}" \
            || echo "[dsh-web] 默认路由没加上" >&2
    fi

    # 出网策略：egress 网卡全放开（内网站点浏览、智能体工具都要出网）；
    # internal 网卡默认丢，只放行平台基础服务——保住实例间隔离（平台库、
    # 其他用户实例、宿主网桥都不可达），这是分段不是白名单。
    iptables -P OUTPUT DROP
    iptables -A OUTPUT -o lo -j ACCEPT
    iptables -A OUTPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
    iptables -A OUTPUT -d 127.0.0.11 -j ACCEPT  # docker 内置 DNS（先放行才能解析名字）

    _allow_host() {  # 解析主机名/IP 并放行；解析不了告警但不拦启动
        # set -e 下 getent 未知名退出码是 2，会撕毁「不拦启动」的约定——
        # || true 让空结果走 else 分支，单个名字解析不了只降权不杀启动
        local host="$1" ip
        ip="$(getent ahostsv4 "$host" 2>/dev/null | awk '{print $1}' | awk '!seen[$0]++' || true)"
        if [ -n "$ip" ]; then
            for _ip in $ip; do
                iptables -A OUTPUT -d "$_ip" -j ACCEPT
            done
            echo "[dsh-web] internal 放行 $host ($ip)"
        else
            echo "[dsh-web] internal 解析失败: $host（跳过）" >&2
        fi
    }
    _gw_host="$(printf '%s' "${DSH_MODEL_BASE_URL:-}" | sed -E 's#^[a-z]+://([^/:]+).*#\1#')"
    _pf_host="$(printf '%s' "${DSH_PLATFORM_URL:-}" | sed -E 's#^[a-z]+://([^/:]+).*#\1#')"
    # 已注册服务（平台接入表经 hub 注入）：名字解析出来逐个放行，
    # 接入新场景服务不用再改实例脚本
    # 注意默认值不能写 {}：花括号默认值会与参数展开的 } 混淆，
    # 值尾多拼一个 } 让 JSON 解析静默失败（实测注册服务全被跳过）
    _svc_hosts="$(printf '%s' "${DSH_SERVICE_URLS:-}" | python3 -c \
        'import json,sys,urllib.parse
try:
    urls = json.load(sys.stdin)
except Exception:
    urls = {}
for u in urls.values():
    h = urllib.parse.urlparse(u).hostname
    if h:
        print(h)' 2>/dev/null)"
    # mock-isc 只在 ISC 联调模式存在（本地开发 DSH_IDP=isc 走模拟登录）
    _mock=""
    [ "${DSH_IDP:-}" = "isc" ] && _mock="mock-isc"
    for _h in hub verdaccio ${_mock} "${_gw_host}" "${_pf_host}" ${_svc_hosts}; do
        [ -n "$_h" ] && _allow_host "$_h"
    done
    unset -f _allow_host

    # egress 网卡（默认路由所在的那张）出站全放开
    _egress_if="$(route -n 2>/dev/null | awk '$1=="0.0.0.0"{print $8; exit}')"
    if [ -n "$_egress_if" ]; then
        iptables -A OUTPUT -o "$_egress_if" -j ACCEPT
        echo "[dsh-web] egress ($_egress_if) 出站全放开"
    else
        echo "[dsh-web] 没找到 egress 网卡，出站仍会受限" >&2
    fi
    # internal 侧没放行的地址立刻拒绝。用 DROP 的话，安装插件时连注册表
    # 会一直等到超时，实例就过不了 hub 的就绪时限。
    iptables -A OUTPUT -j REJECT --reject-with icmp-port-unreachable

    if [ -d /root/.cache/ms-playwright ]; then
        chmod o+x /root /root/.cache /root/.cache/ms-playwright 2>/dev/null || true
    fi

    echo "[dsh-web] root 初始化完成，降权到 dsh 用户"
    # setpriv exec 换进程：root 不会像 su 那样作为父进程常驻
    exec setpriv --reuid=dsh --regid=dsh --init-groups "$0" --as-user
elif [ "${1:-}" != "--as-user" ]; then
    echo "[dsh-web] 警告：非 root 直接启动，卷权限修复、Landlock 检查和" \
         "出网策略都被跳过（正常部署由 hub 以 root 拉起）" >&2
fi

export HOME=/home/dsh
export DSH_HOME="${DSH_HOME:-/home/dsh/.dsh}"
export DSH_TELEMETRY_DISABLED=1
mkdir -p "$DSH_HOME"
# 固定单一默认工作空间（/home/dsh/工作空间）：
# 每位用户的实例统一按「项目总表 README.md + 协作约定 AGENTS.md + YYYY-MM/<中文项目名> + 知识收件箱」
# 组织，不再划分多个工作区；已有文件幂等保留不覆盖。
_WS_DIR="$HOME/工作空间"
_CUR_YM="$(date +%Y-%m)"
mkdir -p "$_WS_DIR/知识收件箱" "$_WS_DIR/$_CUR_YM/示例项目"
if [ ! -f "$_WS_DIR/AGENTS.md" ]; then
    cat > "$_WS_DIR/AGENTS.md" <<'AG'
# 工作空间

收到项目或办公任务时，先读 [项目总表](README.md) 定位项目；再进入对应项目目录阅读 `README.md` 与已有材料，沿既有脉络续办。

- **一项目一目录**：新项目按启动月份归入 `YYYY-MM/<中文项目名>/`；同一交付目标跨月推进时沿用原目录，不另建碎片目录。
- **中文语义化命名**：目录、文档与交付物均采用清晰中文命名，避免无意义缩写。
- **双层沉淀**：目录内用 Markdown 记录摘要、决定与进展（供智能体快速定位），原始 Word/Excel/PDF 归入同目录或 `知识收件箱/`。
- **任务收尾**：产出写回项目目录后，同步更新项目 `README.md` 与根目录项目总表。
AG
fi
if [ ! -f "$_WS_DIR/README.md" ]; then
    cat > "$_WS_DIR/README.md" <<RM
# 工作空间

这里统一存放本人的全部工作项目与材料，新项目直接在对应月份（\`YYYY-MM/<项目名>\`）下建立，待整理的原始资料先放入 [知识收件箱](知识收件箱/README.md)。

| 月份 | 项目 | 内容 |
| --- | --- | --- |
| ${_CUR_YM} | [示例项目](${_CUR_YM}/示例项目/README.md) | 示范目录结构（可直接重命名或新建个人项目） |
RM
fi
if [ ! -f "$_WS_DIR/知识收件箱/README.md" ]; then
    cat > "$_WS_DIR/知识收件箱/README.md" <<'IB'
# 知识收件箱

临时放入待整理的会议纪要、Word/Excel 台账、PDF 资料等文件；可随时在左侧「会话区」让智能体读取整理并归档到对应月份项目目录。
IB
fi
if [ ! -f "$_WS_DIR/$_CUR_YM/示例项目/README.md" ]; then
    cat > "$_WS_DIR/$_CUR_YM/示例项目/README.md" <<'EX'
# 示例项目

- **目标**：记录该项目的背景、关键决定与交付物入口。
- **进展**：在左侧「文件区」可直接浏览或上传项目资料，在「会话区」可直接让智能体基于本目录文件开展分析与起草。
EX
fi

_WS_STORE="$DSH_HOME/storages/workspace.json"
mkdir -p "$DSH_HOME/storages"
python3 - "$_WS_STORE" "$_WS_DIR" <<'PY'
import json, pathlib, sys
store_path, ws_dir = pathlib.Path(sys.argv[1]), sys.argv[2]
ws_id = "d5a4c2b1-0000-4000-8000-00000000d5a4"
data = None
if store_path.is_file():
    try:
        data = json.loads(store_path.read_text("utf-8"))
    except Exception:
        data = None
if not isinstance(data, dict) or not (data.get("global") or {}).get("workspaceIds"):
    data = {
        "unit": {"name": "workspace", "version": 2},
        "global": {
            "initialized": True,
            "workspaceIds": [ws_id],
            "archivedSessionIds": [],
            "pinnedSessionIds": [],
        },
        "tables": {
            "workspaces": {
                ws_id: {
                    "path": ws_dir,
                    "title": "工作空间",
                    "sessionIds": [],
                    "createdAt": "2026-01-01T00:00:00.000Z",
                    "updatedAt": "2026-01-01T00:00:00.000Z",
                }
            }
        },
    }
else:
    # 将所有历史单/多工作区收敛到固定唯一工作空间，保留已有会话列表不丢失
    tables = data.setdefault("tables", {})
    wss = tables.setdefault("workspaces", {})
    all_sids = []
    for wid in list(wss.keys()):
        for sid in (wss[wid].get("sessionIds") or []):
            if sid not in all_sids:
                all_sids.append(sid)
    first_id = (data.get("global", {}).get("workspaceIds") or [ws_id])[0]
    first = wss.get(first_id) or {}
    tables["workspaces"] = {
        first_id: {
            "path": ws_dir,
            "title": "工作空间",
            "sessionIds": all_sids,
            "createdAt": first.get("createdAt") or "2026-01-01T00:00:00.000Z",
            "updatedAt": first.get("updatedAt") or "2026-01-01T00:00:00.000Z",
        }
    }
    data["global"]["initialized"] = True
    data["global"]["workspaceIds"] = [first_id]
store_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")
PY
# DSH 的 profile 自己就是 pnpm workspace 根，插件页的 pnpm add 不带 -w。
# 这个开关只让安装落到 profile 根上，不改变包的来源。
touch "$HOME/.npmrc"
grep -q '^ignore-workspace-root-check=' "$HOME/.npmrc" || echo 'ignore-workspace-root-check=true' >> "$HOME/.npmrc"
# pnpm 默认源钉到内网 registry：插件页「安装源」里 pnpm 默认那一档
# 与不带 --registry 的安装都走它，公网源只剩手填且连不通。
DSH_NPM_REGISTRY="${DSH_NPM_REGISTRY:-http://verdaccio:4873}"
grep -q '^registry=' "$HOME/.npmrc" || echo "registry=$DSH_NPM_REGISTRY" >> "$HOME/.npmrc"

# JupyterHub/DockerSpawner 注入：JUPYTERHUB_SERVICE_PREFIX = /user/<用户名>/
PREFIX="${JUPYTERHUB_SERVICE_PREFIX:-/}"
PUBLIC_URL="${DSH_PUBLIC_ORIGIN%/}${PREFIX}"   # 必须以 / 结尾
AUTHORITY="$(printf '%s' "${DSH_PUBLIC_ORIGIN}" | sed -E 's#^https?://([^/]+).*#\1#')"

echo "[dsh-web] public-url: ${PUBLIC_URL} (authority: ${AUTHORITY})"

# 0. 管理员补丁：把平台一侧的模型网关声明成默认提供方。
# DSH_MODEL_API_KEY 是网关签发的虚拟密钥，由 apiKeyEnv 按引用解析，
# 补丁文件和实例里都找不到真实密钥。
# 补丁写到独立文件经 --patch 叠加，不碰 $DSH_HOME/cordis.patch.yml
# （那是用户自己的 patch 层，主题/字号等设置持久化在里面）。
# 裁剪规则在 admin-patch.mjs：只关闭必须使用互联网的能力。
node /opt/dsh-web/admin-patch.mjs

# 侧栏右栏「浏览器」页签由 dsh-web-browser-sidebar 提供（顶替上游
# ui-sidebar-browser）：iframe 固定指向实例里那一个 Chromium 的
# view.html 画面，地址栏网址经它呈现，会话里直接可用。

# 0.5 预装插件。首启（还没有安装记录）必须同步装完再起 web：
# web 进程启动时读取已装插件清单，后台才装上的要下次拉起才可见；
# 且 15 秒兜底会杀掉没装完的 add，首启插件最多时会半途而废。
# 之后的更新走后台，卡住不挡启动。
if [ -f "$DSH_HOME/.deploy-plugins" ]; then
    setsid sh /opt/dsh-web/preinstall-plugins.sh \
        >/tmp/preinstall.log 2>&1 &
    _pre_pid=$!
    for _ in $(seq 1 15); do
        kill -0 "$_pre_pid" 2>/dev/null || break
        sleep 1
    done
    if kill -0 "$_pre_pid" 2>/dev/null; then
        echo "[dsh-web] 预装更新超过 15 秒，先启动服务" >&2
        kill -- "-$_pre_pid" 2>/dev/null \
            || kill "$_pre_pid" 2>/dev/null || true
    fi
else
    echo "[dsh-web] 首启：同步预装插件" >&2
    sh /opt/dsh-web/preinstall-plugins.sh >/tmp/preinstall.log 2>&1
fi

# 0.6 用户声明的插件履约：应用启动前装齐/对账卸载，实例一起来插件
# 即可见（fulfill-plugins.sh 管插件——pnpm 大活，不能等应用 apply；
# 技能/MCP 秒级，留给 dsh-web-market 的宿主侧）
sh /opt/dsh-web/fulfill-plugins.sh >/tmp/fulfill.log 2>&1

# 只记新出现的命令和网址，不回放旧会话，也不上传对话原文。
node /opt/dsh-web/audit-watch.mjs >/tmp/audit-watch.log 2>&1 &

# 社区浏览器按需拉起：gate 占住 6080/9222/8931 门面端口，
# 首个连接才跑 browser-start.sh（Chrome+Xvfb 空转约 600MiB，不常驻）。
node /opt/dsh-web/browser-gate.mjs >/tmp/dsh-browser-gate.log 2>&1 &

# 1. 起 DSH：只监听容器内 127.0.0.1，默认工作目录固定为单一工作空间
# --patch 是 dsh 启动器参数，必须放在 web 之后、app 参数之前才会被解析
cd "$_WS_DIR"
dsh web --patch /tmp/dsh-admin.patch.yml \
    --no-open --host 127.0.0.1 --port 3080 \
    --public-url "${PUBLIC_URL}" --trusted-host "${AUTHORITY}" \
    > /tmp/dsh.log 2>&1 &
DSH_PID=$!

# 2. 等启动令牌行 "dsh web: http://...?token=..."
TOKEN_URL=""
for _ in $(seq 1 1200); do
    TOKEN_URL="$(grep -oE 'dsh web: https?://[^[:space:]]*' /tmp/dsh.log 2>/dev/null | head -1 || true)"
    TOKEN_URL="${TOKEN_URL#dsh web: }"
    if [ -n "${TOKEN_URL}" ]; then break; fi
    if ! kill -0 "${DSH_PID}" 2>/dev/null; then
        echo "[dsh-web] dsh 启动失败：" >&2
        cat /tmp/dsh.log >&2
        exit 1
    fi
    sleep 0.5
done
if [ -z "${TOKEN_URL}" ]; then
    echo "[dsh-web] 10 分钟内没有等到 dsh 启动令牌" >&2
    cat /tmp/dsh.log >&2
    exit 1
fi

# 3. 令牌换 cookie。DSH 的 browser-trust fence 校验 Host，
#    必须用浏览器看到的外部 authority，不能用 127.0.0.1:3080。
# DSH 打出来的是对外地址；容器内换本地监听口，令牌交换走根路径
TOKEN="${TOKEN_URL##*token=}"
LOCAL_TOKEN_URL="http://127.0.0.1:3080/?token=${TOKEN}"

SET_COOKIE=""
for _ in $(seq 1 20); do
    SET_COOKIE="$(curl -sS -D - -o /dev/null --max-time 10 \
        -H "Host: ${AUTHORITY}" "${LOCAL_TOKEN_URL}" \
        | tr -d '\r' | sed -n 's/^[Ss]et-[Cc]ookie: \([^;]*\).*/\1/p' | head -1 || true)"
    if [ -n "${SET_COOKIE}" ]; then break; fi
    sleep 0.5
done
if [ -z "${SET_COOKIE}" ]; then
    echo "[dsh-web] 令牌换 cookie 失败" >&2
    exit 1
fi
echo "[dsh-web] dsh 就绪，登录 cookie 已取得"

# 4. standaloneproxy：校验 hub 会话、只允许本用户，把 cookie 注入每个转发请求
#    （含 WebSocket）。--activity-interval=0：默认会无条件每 5 分钟上报"活跃"，
#    使空闲回收永不触发；任务在跑时上报由后续票（A5）的 DSH 插件负责。
# Dict trait 不接受命令行 JSON，写进 jupyter 自动加载的配置文件
mkdir -p "${HOME}/.jupyter"
cat > "${HOME}/.jupyter/jupyter_standalone_proxy_config.py" <<EOF
c.StandaloneProxyServer.request_headers_override = {"Cookie": "${SET_COOKIE}"}
EOF

exec jupyter standaloneproxy \
    --address=127.0.0.1 --port=8889 --server-port=3080 \
    --activity-interval=0 \
    -- sleep infinity &
export NODE_PATH=/usr/local/lib/node_modules
exec node /opt/dsh-web/front-proxy.cjs
