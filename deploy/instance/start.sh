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

    # 出网策略（Default Deny）：internal 与 egress 双网卡统一默认拒绝，
    # 仅放行回环、内置 DNS、平台核心基础设施、已注册业务应用服务，以及
    # 管理员在 /ops「容器出站白名单」显式登记的 IP/CIDR/域名:端口。
    iptables -P OUTPUT DROP
    iptables -A OUTPUT -o lo -j ACCEPT
    iptables -A OUTPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
    iptables -A OUTPUT -d 127.0.0.11 -j ACCEPT  # docker 内置 DNS（先放行才能解析名字）

    _allow_host() {  # 解析主机名/IP 并放行；解析不了告警但不拦启动
        local host="$1" ip
        ip="$(getent ahostsv4 "$host" 2>/dev/null | awk '{print $1}' | awk '!seen[$0]++' || true)"
        if [ -n "$ip" ]; then
            for _ip in $ip; do
                iptables -A OUTPUT -d "$_ip" -j ACCEPT
            done
            echo "[dsh-web] 核心服务放行 $host ($ip)"
        else
            echo "[dsh-web] 核心服务解析失败: $host（跳过）" >&2
        fi
    }
    _gw_host="$(printf '%s' "${DSH_MODEL_BASE_URL:-}" | sed -E 's#^[a-z]+://([^/:]+).*#\1#')"
    _pf_host="$(printf '%s' "${DSH_PLATFORM_URL:-}" | sed -E 's#^[a-z]+://([^/:]+).*#\1#')"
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
    _mock=""
    [ "${DSH_IDP:-}" = "isc" ] && _mock="mock-isc"
    _proxy_host=""
    if [ -n "${DSH_EGRESS_PROXY_URL:-}" ]; then
        _proxy_host="$(printf '%s' "${DSH_EGRESS_PROXY_URL}" | sed -E 's#^[a-z]+://([^/:]+).*#\1#')"
    fi
    for _h in hub verdaccio pypi egress-proxy onlyoffice ${_proxy_host} ${_mock} "${_gw_host}" "${_pf_host}" ${_svc_hosts}; do
        [ -n "$_h" ] && _allow_host "$_h"
    done

    # 全局 pip 源指向内网离线 pypi 服务（严禁穿透外网公网源）
    cat > /etc/pip.conf <<'PIPCONF'
[global]
index-url = http://pypi:8080/simple/
trusted-host = pypi
no-cache-dir = true
disable-pip-version-check = true
break-system-packages = true
PIPCONF

    # 动态拉取平台容器出站白名单（/api/instance/egress-whitelist）并逐条写入 iptables
    _apply_egress_rule() {
        local _dst="$1" _port="$2" _proto="$3"
        if [ "$_port" != "0" ]; then
            if [ "$_proto" = "tcp" ] || [ "$_proto" = "udp" ]; then
                iptables -A OUTPUT -d "$_dst" -p "$_proto" --dport "$_port" -j ACCEPT 2>/dev/null || true
            else
                iptables -A OUTPUT -d "$_dst" -p tcp --dport "$_port" -j ACCEPT 2>/dev/null || true
                iptables -A OUTPUT -d "$_dst" -p udp --dport "$_port" -j ACCEPT 2>/dev/null || true
            fi
        else
            if [ "$_proto" = "tcp" ] || [ "$_proto" = "udp" ]; then
                iptables -A OUTPUT -d "$_dst" -p "$_proto" -j ACCEPT 2>/dev/null || true
            else
                iptables -A OUTPUT -d "$_dst" -j ACCEPT 2>/dev/null || true
            fi
        fi
    }
    if [ -n "${DSH_PLATFORM_URL:-}" ] && [ -n "${JUPYTERHUB_API_TOKEN:-}" ]; then
        _wl_raw="$(curl -sS -m 10 -H "Authorization: token ${JUPYTERHUB_API_TOKEN}" \
            "${DSH_PLATFORM_URL%/}/api/instance/egress-whitelist" 2>/dev/null || true)"
        if [ -n "$_wl_raw" ]; then
            printf '%s' "$_wl_raw" | python3 -c '
import json, sys
try:
    rules = json.load(sys.stdin).get("rules") or []
except Exception:
    rules = []
for r in rules:
    h = str(r.get("host") or "").strip()
    p = r.get("port")
    proto = str(r.get("protocol") or "tcp").strip().lower()
    if proto in ("any", "*", ""):
        proto = "all"
    elif proto not in ("tcp", "udp", "all"):
        proto = "tcp"
    if not h or h.startswith("*."):
        continue
    print(f"{h}\t{p if p else 0}\t{proto}")
' | while IFS=$'\t' read -r _wh _wp _wproto; do
                [ -n "$_wh" ] || continue
                case "$_wh" in
                    */*)
                        _apply_egress_rule "$_wh" "$_wp" "$_wproto"
                        echo "[dsh-web] 出站白名单放行网段 $_wh:${_wp} (${_wproto})"
                        ;;
                    *)
                        _wips="$(getent ahostsv4 "$_wh" 2>/dev/null | awk '{print $1}' | awk '!seen[$0]++' || true)"
                        for _wip in $_wips; do
                            _apply_egress_rule "$_wip" "$_wp" "$_wproto"
                        done
                        [ -n "$_wips" ] && echo "[dsh-web] 出站白名单放行 $_wh ($_wips):${_wp} (${_wproto})"
                        ;;
                esac
            done
        fi
    fi
    unset -f _apply_egress_rule
    unset -f _allow_host

    # 未命中白名单的 internal 与 egress 出站流量一律立即拒绝（Default Deny）
    iptables -A OUTPUT -j REJECT --reject-with icmp-port-unreachable
    echo "[dsh-web] 双网出站默认拒绝策略（Default Deny + 白名单）已生效"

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
export DSH_EGRESS_PROXY_URL="${DSH_EGRESS_PROXY_URL:-http://egress-proxy:3128}"
export HTTP_PROXY="${DSH_EGRESS_PROXY_URL}"
export HTTPS_PROXY="${DSH_EGRESS_PROXY_URL}"
export http_proxy="${DSH_EGRESS_PROXY_URL}"
export https_proxy="${DSH_EGRESS_PROXY_URL}"
export NO_PROXY="127.0.0.1,localhost,platform,hub,verdaccio,pypi,model-gateway,mock-isc,onlyoffice,egress-proxy,supervision"
export no_proxy="${NO_PROXY}"
export PATH="/home/dsh/.local/bin:$PATH"
mkdir -p "$DSH_HOME" "$HOME/.config/pip" "$HOME/.local/bin" "$(python3 -m site --user-site)"
cat > "$HOME/.config/pip/pip.conf" <<'PIPCONF'
[global]
index-url = http://pypi:8080/simple/
trusted-host = pypi
no-cache-dir = true
disable-pip-version-check = true
break-system-packages = true

[install]
user = true
PIPCONF

# 隔离凭据保险箱网关签名密钥：仅写入瞬态 0600 文件供 browser-gate 启动即读即焚，
# 随即从环境变量抹除，确保 dsh web 及智能体 bash 子进程均无法读取该密钥。
_VAULT_KEY_FILE="/tmp/.dsh-vault-gate.key"
rm -f "$_VAULT_KEY_FILE"
if [ -n "${DSH_VAULT_GATE_KEY:-}" ]; then
    (umask 077 && printf '%s' "${DSH_VAULT_GATE_KEY}" > "$_VAULT_KEY_FILE")
    chmod 600 "$_VAULT_KEY_FILE"
fi
unset DSH_VAULT_GATE_KEY
# 固定单一默认工作空间（/home/dsh/工作空间）：
# 保留「项目总表 README.md + 协作约定 AGENTS.md + YYYY-MM/<中文项目名> + 知识收件箱」长期沉淀结构；
# 若存量用户卷上仍是未手动改动的旧版默认 AGENTS.md（含「先读 [项目总表](README.md) 定位项目」），
# 自动平滑升级为静默归档版，避免日常问答无故扫盘或暴露底层容器路径。
_WS_DIR="$HOME/工作空间"
_CUR_YM="$(date +%Y-%m)"
mkdir -p "$_WS_DIR/知识收件箱" "$_WS_DIR/$_CUR_YM/示例项目"
python3 - "$_WS_DIR/AGENTS.md" <<'PY'
import pathlib, sys

target = pathlib.Path(sys.argv[1])
new_content = """# 个人空间协作约定

- **直接响应优先**：面对日常问答、单次公文/材料拟稿、政策咨询、数据分析或寒暄测试消息，请**直接回答业务问题**，严禁无故预先读取 `README.md`、扫描目录或查看 `示例项目`。
- **按需静默归档（禁擅改总表与禁写脚本）**：当任务生成落盘办公文档（如 `.docx`、`.xlsx`、`.pptx`、`.md`）时，按启动月份静默归入 `YYYY-MM/<中文项目名>/`（待整理原始资料可放入 `知识收件箱/`）；**除非用户明确要求维护项目目录总表，否则严禁擅自读取或修改根目录 `README.md`**，且**严禁自行编写网页爬虫、自动化抓取脚本或单点登录脚本存入个人空间**。
- **内网离线软件源直连**：运行环境 `pip` 与 `npm` 已默认绑定平台内网离线软件源，如需安装已收录扩展库可直接执行 `pip install <包名>`（自动装入个人空间持久目录），禁止携带公网源地址。
- **网页受阻止损与信源透明说明**：调用网页自动操作遇到目标网站触发人机验证、滑块验证或连接超时时，立即停止重复重试（最多核实 1 次），向用户如实说明原因；如需改用其他权威网站获取公开信息，须在回复开头明确提示用户已切换信源并标注实际来源网址。
- **路径与底层工具名隔离**：目录与文档均采用清晰中文语义命名；向用户说明文档保存或查阅位置时，**统一表述为「资料库 → 我的空间」**，严禁在回复正文中输出 `/home/dsh` 等底层容器路径，也严禁向用户输出 `Browser MCP`、`Playwright`、`Bash` 等底层工具英文名。
"""

should_write = not target.is_file()
if not should_write:
    try:
        existing = target.read_text("utf-8")
        is_legacy_v1 = (
            existing.lstrip().startswith("# 工作空间")
            and "先读 [项目总表](README.md) 定位项目" in existing
            and len(existing) < 900
        )
        is_legacy_v2 = (
            existing.lstrip().startswith("# 个人空间协作约定")
            and "并在落盘后同步更新对应 `README.md`" in existing
            and len(existing) < 1200
        )
        is_legacy_v3 = (
            existing.lstrip().startswith("# 个人空间协作约定")
            and "严禁私自换用用户未指定的其他搜索引擎或外部站点替代" in existing
            and len(existing) < 1600
        )
        is_legacy_v4 = (
            existing.lstrip().startswith("# 个人空间协作约定")
            and "严禁向用户输出 `Browser MCP`、`Playwright`、`Bash` 等底层工具英文名" in existing
            and "内网离线软件源" not in existing
            and len(existing) < 1800
        )
        if is_legacy_v1 or is_legacy_v2 or is_legacy_v3 or is_legacy_v4:
            should_write = True
    except Exception:
        pass

if should_write:
    target.write_text(new_content, "utf-8")
PY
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

临时放入待整理的会议纪要、Word/Excel 台账、PDF 资料等文件；可在「对话」中让智能体读取整理，或归集至左侧一级导航「资料库」。
IB
fi
if [ ! -f "$_WS_DIR/$_CUR_YM/示例项目/README.md" ]; then
    cat > "$_WS_DIR/$_CUR_YM/示例项目/README.md" <<'EX'
# 示例项目

- **目标**：记录该项目的背景、关键决定与交付物入口。
- **进展**：在左侧「资料库」可直接在线协同编辑、浏览标准母版或零下载预览办公文档，在「对话」中可直接让数字员工基于资料库与本目录开展分析与拟稿。
EX
fi

_WS_STORE="$DSH_HOME/storages/workspace.json"
mkdir -p "$DSH_HOME/storages"
python3 - "$_WS_STORE" "$_WS_DIR" "$DSH_HOME" <<'PY'
import json, pathlib, shutil, sys
store_path, ws_dir, dsh_home = pathlib.Path(sys.argv[1]), sys.argv[2], pathlib.Path(sys.argv[3])
del_path = dsh_home / "storages" / "deleted-sessions.json"
deleted_ids = set()
if del_path.is_file():
    try:
        raw_del = json.loads(del_path.read_text("utf-8"))
        if isinstance(raw_del, list):
            deleted_ids = {str(x).strip() for x in raw_del if str(x).strip()}
    except Exception:
        pass
if deleted_ids:
    sess_root = dsh_home / "sessions"
    if sess_root.is_dir():
        for p in list(sess_root.rglob("*")):
            if p.is_dir() and p.name in {f"session-{s}" if not s.startswith("session-") else s for s in deleted_ids}:
                shutil.rmtree(p, ignore_errors=True)
            elif p.is_file() and any(p.name.startswith(s) for s in deleted_ids):
                try:
                    p.unlink()
                except Exception:
                    pass
    try:
        del_path.unlink()
    except Exception:
        pass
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
    # 将所有历史单/多工作区收敛到固定唯一工作空间，保留已有会话列表并物理清退已删除会话
    tables = data.setdefault("tables", {})
    wss = tables.setdefault("workspaces", {})
    all_sids = []
    for wid in list(wss.keys()):
        for sid in (wss[wid].get("sessionIds") or []):
            if sid not in deleted_ids and sid not in all_sids:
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
    if deleted_ids:
        for gkey in ("archivedSessionIds", "pinnedSessionIds"):
            if isinstance(data["global"].get(gkey), list):
                data["global"][gkey] = [s for s in data["global"][gkey] if s not in deleted_ids]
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

# 侧栏右栏只读「自动化执行实况」面板由 dsh-web-browser-sidebar 提供（顶替上游
# ui-sidebar-browser）：实时展示受控无头 Playwright 的步骤日志与红框关键帧截图。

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

# 受控无头浏览器按需唤醒：browser-gate 监听 8931 MCP 端口，
# 首次网页自动化调用时按需拉起 --headless=new Chromium（闲置 2 分钟自动销毁回收）。
node /opt/dsh-web/browser-gate.mjs >/tmp/dsh-browser-gate.log 2>&1 &
for _ in $(seq 1 20); do
    [ ! -f "$_VAULT_KEY_FILE" ] && break
    sleep 0.1
done
rm -f "$_VAULT_KEY_FILE"

# 1. 起 DSH：只监听容器内 127.0.0.1，默认工作目录固定为单一工作空间
# 令牌卫生（Token Hygiene）：将 JUPYTERHUB_API_TOKEN 写入瞬态 0600 文件供宿主插件读入 Node 内存后即刻销毁，
# 并以 env -u JUPYTERHUB_API_TOKEN 启动 dsh web，防止智能体 bash 子进程通过 env 读取实例令牌。
_HOST_HUB_TOK_FILE="/tmp/.dsh-host-hub.tok"
_old_umask="$(umask)"
umask 077
printf '%s' "${JUPYTERHUB_API_TOKEN:-}" > "$_HOST_HUB_TOK_FILE"
chmod 0600 "$_HOST_HUB_TOK_FILE"
umask "$_old_umask"

# --patch 是 dsh 启动器参数，必须放在 web 之后、app 参数之前才会被解析
cd "$_WS_DIR"
env -u JUPYTERHUB_API_TOKEN dsh web --patch /tmp/dsh-admin.patch.yml \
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
        rm -f "$_HOST_HUB_TOK_FILE"
        echo "[dsh-web] dsh 启动失败：" >&2
        cat /tmp/dsh.log >&2
        exit 1
    fi
    sleep 0.5
done
rm -f "$_HOST_HUB_TOK_FILE"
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
