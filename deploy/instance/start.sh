#!/bin/bash
# 实例入口：起 DSH → 用启动令牌换登录 cookie → standaloneproxy 注入 cookie 转发。
#
# 浏览器请求路径：CHP → 本容器的 8888（standaloneproxy）→ 127.0.0.1:3080（DSH）。
# 令牌只出现在容器内部，浏览器和地址栏永远看不到。
set -euo pipefail

# 确保容器 PID 1 始终为 tini 僵尸进程回收器（即使外部编排覆写 entrypoint 直接执行 start.sh 亦受控回收）
if [ "$$" = "1" ] && command -v tini >/dev/null 2>&1; then
    exec tini -g -- "$0" "$@"
fi

# ============ root 初始化段 ============
# 容器以 root 起跑只为三件事：修卷权限、Landlock 内核检查、iptables 分段
# （internal 只放行平台服务、egress 全放开）；随后降权到 dsh 用户重跑本
# 脚本（--as-user），服务进程全非 root。
if [ "$(id -u)" = "0" ] && [ "${1:-}" != "--as-user" ]; then
    # 快速顶层属主检查（严禁对含上万文件的 node_modules 或 NFS 工作空间无条件执行 chown -R 阻塞启动）
    _DSH_UID="$(id -u dsh)"
    for _top_dir in /home/dsh /home/dsh/.dsh "/home/dsh/工作空间" "${DSH_PERSIST_STATE_DIR:-}"; do
        [ -n "$_top_dir" ] || continue
        mkdir -p "$_top_dir" 2>/dev/null || true
        if [ "$(stat -c '%u' "$_top_dir" 2>/dev/null || echo 0)" != "$_DSH_UID" ]; then
            chown dsh:dsh "$_top_dir" 2>/dev/null || true
        fi
    done
    if [ -d /home/dsh/.dsh/storages ] && [ "$(stat -c '%u' /home/dsh/.dsh/storages 2>/dev/null || echo "$_DSH_UID")" = "0" ]; then
        chown -R dsh:dsh /home/dsh/.dsh 2>/dev/null || true
    fi
    # 若宿主机挂载了扩展公文字库（/opt/dsh-fonts），双 fork 交由 PID 1 (tini) 托管异步刷新 fontconfig 索引，杜绝遗留僵尸进程
    if [ -d /opt/dsh-fonts ] && ls /opt/dsh-fonts/*.[tToOwW]* >/dev/null 2>&1; then
        ( fc-cache /opt/dsh-fonts >/dev/null 2>&1 & )
    fi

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
    iptables -N DSH_CORE_OUT 2>/dev/null || iptables -F DSH_CORE_OUT
    iptables -A OUTPUT -j DSH_CORE_OUT

    _CORE_TARGETS="$(python3 - <<'PY'
import json, os, urllib.parse

pairs = [
    ("platform", 8000),
    ("hub", 8081),
    ("verdaccio", 4873),
    ("pypi", 8080),
    ("model-gateway", 4000),
    ("egress-proxy", 3128),
]
if os.environ.get("DSH_IDP", "").strip().lower() == "isc":
    pairs.append(("mock-isc", 9100))

def add_url(raw_url, default_port=None):
    val = (raw_url or "").strip()
    if not val:
        return
    u = urllib.parse.urlparse(val)
    if not u.hostname:
        return
    port = u.port or default_port or (443 if u.scheme == "https" else 80)
    pairs.append((u.hostname, int(port)))

add_url(os.environ.get("DSH_PLATFORM_URL"), 8000)
add_url(os.environ.get("JUPYTERHUB_API_URL"), 8081)
add_url(os.environ.get("DSH_MODEL_BASE_URL"), 4000)
add_url(os.environ.get("DSH_EGRESS_PROXY_URL"), 3128)
add_url(os.environ.get("DSH_NPM_REGISTRY"), 4873)
add_url(os.environ.get("DSH_PYPI_INTERNAL_URL"), 8080)

try:
    svc_urls = json.loads(os.environ.get("DSH_SERVICE_URLS") or "{}")
except Exception:
    svc_urls = {}
if isinstance(svc_urls, dict):
    for u in svc_urls.values():
        add_url(str(u))

seen = set()
for h, p in pairs:
    key = (str(h).strip(), int(p))
    if key[0] and 1 <= key[1] <= 65535 and key not in seen:
        seen.add(key)
        print(f"{key[0]}\t{key[1]}")
PY
)"

    # 分栈/跨节点启动时序防竞争：按实际配置的 DSH_PLATFORM_URL 与 DSH_MODEL_BASE_URL 提取目标主机（IP 字面量 0ms 直过，杜绝远程 Worker 空等 15s）
    _WAIT_HOSTS="$(python3 - <<'PY'
import os, urllib.parse
for raw, fallback in (
    (os.environ.get("DSH_PLATFORM_URL"), "platform"),
    (os.environ.get("DSH_MODEL_BASE_URL"), "model-gateway"),
):
    h = urllib.parse.urlparse((raw or "").strip()).hostname if (raw or "").strip() else fallback
    if h:
        print(h)
PY
)"
    for _wait_i in $(seq 1 15); do
        _all_ok=1
        for _wh in $_WAIT_HOSTS; do
            if ! getent ahostsv4 "$_wh" >/dev/null 2>&1; then
                _all_ok=0
                break
            fi
        done
        [ "$_all_ok" = "1" ] && break
        sleep 0.5
    done
    unset _WAIT_HOSTS _all_ok

    _resolve_core_ip_ports() {
        printf '%s\n' "$_CORE_TARGETS" | while IFS=$'\t' read -r _h _p; do
            [ -n "$_h" ] && [ -n "$_p" ] || continue
            _ips="$(getent ahostsv4 "$_h" 2>/dev/null | awk '{print $1}' | awk '!seen[$0]++' || true)"
            for _ip in $_ips; do
                printf '%s\t%s\t%s\n' "$_ip" "$_p" "$_h"
            done
        done
    }

    _INITIAL_RESOLVED="$(_resolve_core_ip_ports)"
    _ACTIVE_PAIRS=""
    while IFS=$'\t' read -r _ip _p _h; do
        [ -n "$_ip" ] && [ -n "$_p" ] || continue
        iptables -C DSH_CORE_OUT -d "$_ip" -p tcp --dport "$_p" -j ACCEPT 2>/dev/null \
            || iptables -A DSH_CORE_OUT -d "$_ip" -p tcp --dport "$_p" -j ACCEPT
        echo "[dsh-web] 核心服务放行 ${_h}:${_p} (${_ip})"
        _ACTIVE_PAIRS="${_ACTIVE_PAIRS}${_ip}:${_p}"$'\n'
    done <<< "$_INITIAL_RESOLVED"

    # 启动只读、无令牌环境的 root 守护子进程（双 fork 托管至 PID 1 tini）：每 10 秒复核核心服务 DNS，
    # 当任意核心子栈容器重建换 IP 时先加新规、再删旧规，实现 0 丢包热刷新且维持实例间严格隔离。
    (
        env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin \
            CORE_TARGETS="$_CORE_TARGETS" \
            INIT_PAIRS="$_ACTIVE_PAIRS" \
            /bin/bash -c '
            active_pairs="$INIT_PAIRS"
            while sleep 10; do
                next_pairs=""
                while IFS=$'\''\t'\'' read -r h p; do
                    [ -n "$h" ] && [ -n "$p" ] || continue
                    ips="$(getent ahostsv4 "$h" 2>/dev/null | awk '\''{print $1}'\'' | awk '\''!seen[$0]++'\'' || true)"
                    for ip in $ips; do
                        next_pairs="${next_pairs}${ip}:${p}"$'\''\n'\''
                    done
                done <<< "$CORE_TARGETS"
                next_sorted="$(printf "%s" "$next_pairs" | sed "/^$/d" | sort -u)"
                prev_sorted="$(printf "%s" "$active_pairs" | sed "/^$/d" | sort -u)"
                [ -n "$next_sorted" ] || continue
                [ "$next_sorted" != "$prev_sorted" ] || continue
                while IFS=: read -r nip nport; do
                    [ -n "$nip" ] && [ -n "$nport" ] || continue
                    iptables -C DSH_CORE_OUT -d "$nip" -p tcp --dport "$nport" -j ACCEPT 2>/dev/null \
                        || iptables -A DSH_CORE_OUT -d "$nip" -p tcp --dport "$nport" -j ACCEPT 2>/dev/null || true
                done <<< "$next_sorted"
                while IFS=: read -r oip oport; do
                    [ -n "$oip" ] && [ -n "$oport" ] || continue
                    if ! printf "%s\n" "$next_sorted" | grep -qxF "${oip}:${oport}"; then
                        iptables -D DSH_CORE_OUT -d "$oip" -p tcp --dport "$oport" -j ACCEPT 2>/dev/null || true
                    fi
                done <<< "$prev_sorted"
                active_pairs="$next_sorted"
            done
        ' >/dev/null 2>&1 &
    )
    unset _CORE_TARGETS _INITIAL_RESOLVED _ACTIVE_PAIRS
    unset -f _resolve_core_ip_ports

    # 全局 pip 源指向内网离线 pypi 服务（严禁穿透外网公网源，支持跨机 DSH_PYPI_INTERNAL_URL）
    _PYPI_BASE="${DSH_PYPI_INTERNAL_URL:-http://pypi:8080}"
    _PYPI_BASE="${_PYPI_BASE%/}"
    _PYPI_HOST="$(python3 -c 'import sys,urllib.parse; print(urllib.parse.urlparse(sys.argv[1]).hostname or "pypi")' "$_PYPI_BASE")"
    cat > /etc/pip.conf <<PIPCONF
[global]
index-url = ${_PYPI_BASE}/simple/
trusted-host = ${_PYPI_HOST}
no-cache-dir = true
disable-pip-version-check = true
break-system-packages = true
PIPCONF

    # 动态拉取平台容器出站白名单（/api/instance/egress-whitelist）：
    # 独立挂载 DSH_EGRESS_WL 链置于 REJECT 之前，网段/IP 立即生效，域名规则交由无令牌后台并发解析写入，
    # 既严守 Default Deny 零空窗期，又彻底消除内网未解析域名同步 getent 阻塞实例冷启动 15s+ 的延迟。
    iptables -N DSH_EGRESS_WL 2>/dev/null || iptables -F DSH_EGRESS_WL
    iptables -A OUTPUT -j DSH_EGRESS_WL
    # 未命中白名单的 internal 与 egress 出站流量一律立即拒绝（Default Deny）
    iptables -A OUTPUT -j REJECT --reject-with icmp-port-unreachable
    echo "[dsh-web] 双网出站默认拒绝策略（Default Deny + 白名单）已生效"

    if [ -n "${DSH_PLATFORM_URL:-}" ] && [ -n "${JUPYTERHUB_API_TOKEN:-}" ]; then
        _wl_raw="$(curl -sS -m 3 -H "Authorization: token ${JUPYTERHUB_API_TOKEN}" \
            "${DSH_PLATFORM_URL%/}/api/instance/egress-whitelist" 2>/dev/null || true)"
        if [ -n "$_wl_raw" ]; then
            (
                env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin WL_RAW="$_wl_raw" python3 - <<'PY' >/dev/null 2>&1 &
from concurrent.futures import ThreadPoolExecutor
import ipaddress, json, os, socket, subprocess

try:
    rules = json.loads(os.environ.get("WL_RAW") or "{}").get("rules") or []
except Exception:
    rules = []

def _add_rule(dst: str, port: int, proto: str) -> None:
    protos = [proto] if proto in ("tcp", "udp") else (["tcp", "udp"] if port else ["all"])
    for pr in protos:
        cmd = ["iptables", "-A", "DSH_EGRESS_WL", "-d", dst]
        if pr in ("tcp", "udp"):
            cmd += ["-p", pr]
        if port:
            cmd += ["--dport", str(port)]
        cmd += ["-j", "ACCEPT"]
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

domain_jobs = []
for r in rules:
    h = str(r.get("host") or "").strip()
    if not h or h.startswith("*."):
        continue
    try:
        p = int(r.get("port") or 0)
    except Exception:
        p = 0
    proto = str(r.get("protocol") or "tcp").strip().lower()
    if proto in ("any", "*", ""):
        proto = "all"
    elif proto not in ("tcp", "udp", "all"):
        proto = "tcp"
    if "/" in h:
        _add_rule(h, p, proto)
        continue
    try:
        ipaddress.ip_address(h)
        _add_rule(h, p, proto)
        continue
    except ValueError:
        domain_jobs.append((h, p, proto))

def _resolve_one(item):
    host, port, proto = item
    seen = set()
    try:
        infos = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)
        for info in infos:
            ip = info[4][0]
            if ip and ip not in seen:
                seen.add(ip)
                _add_rule(ip, port, proto)
    except Exception:
        pass

if domain_jobs:
    with ThreadPoolExecutor(max_workers=min(8, len(domain_jobs))) as pool:
        list(pool.map(_resolve_one, domain_jobs))
PY
            )
            unset _wl_raw
        fi
    fi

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
export LANG="${LANG:-C.UTF-8}"
export LC_ALL="${LC_ALL:-C.UTF-8}"
export DSH_DOC_RUNTIME_DIR="${DSH_DOC_RUNTIME_DIR:-/opt/dsh-runtime}"
export DSH_OPEN_API_URL="${DSH_OPEN_API_URL:-http://127.0.0.1:18935/api/open/v1}"
export DSH_HOME="${DSH_HOME:-/home/dsh/.dsh}"
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-/root/.cache/ms-playwright}"
export DSH_TELEMETRY_DISABLED=1
export DO_NOT_TRACK=1
export DSH_EGRESS_PROXY_URL="${DSH_EGRESS_PROXY_URL:-http://egress-proxy:3128}"
export HTTP_PROXY="${DSH_EGRESS_PROXY_URL}"
export HTTPS_PROXY="${DSH_EGRESS_PROXY_URL}"
export http_proxy="${DSH_EGRESS_PROXY_URL}"
export https_proxy="${DSH_EGRESS_PROXY_URL}"
_EXTRA_NO_PROXY="$(python3 - <<'PY'
import json, os, urllib.parse
hosts = []
def _push_host(raw):
    v = str(raw or "").strip()
    if not v:
        return
    h = urllib.parse.urlparse(v).hostname
    if h and h not in hosts:
        hosts.append(h)

for k in ("DSH_PLATFORM_URL", "JUPYTERHUB_API_URL", "DSH_MODEL_BASE_URL", "DSH_NPM_REGISTRY", "DSH_PYPI_INTERNAL_URL", "DSH_SUPERVISION_SERVICE_URL"):
    _push_host(os.environ.get(k))

try:
    svc_map = json.loads(os.environ.get("DSH_SERVICE_URLS") or "{}")
except Exception:
    svc_map = {}
if isinstance(svc_map, dict):
    for sv in svc_map.values():
        _push_host(sv)

print(",".join(hosts))
PY
)"
export NO_PROXY="127.0.0.1,localhost,platform,hub,verdaccio,pypi,model-gateway,mock-isc,egress-proxy${_EXTRA_NO_PROXY:+,$_EXTRA_NO_PROXY}"
export no_proxy="${NO_PROXY}"
export PATH="/home/dsh/.local/bin:$PATH"
mkdir -p "$DSH_HOME" "$HOME/.config/pip" "$HOME/.local/bin" "$(python3 -m site --user-site)"
# 跨节点热冷存储分置：当挂载了 DSH_PERSIST_STATE_DIR（如 NFSv4 下的用户 state 目录）时，
# 仅将轻量会话轨迹、记忆存储、自建数字员工与技能软链至共享存储，让 node_modules 与浏览器锁保留在本机高速盘
if [ -n "${DSH_PERSIST_STATE_DIR:-}" ] && [ -d "${DSH_PERSIST_STATE_DIR}" ]; then
    for _sub in sessions storages custom-presets skills; do
        mkdir -p "${DSH_PERSIST_STATE_DIR}/${_sub}"
        if [ -L "${DSH_HOME}/${_sub}" ]; then
            continue
        fi
        if [ -d "${DSH_HOME}/${_sub}" ]; then
            cp -rn "${DSH_HOME}/${_sub}/." "${DSH_PERSIST_STATE_DIR}/${_sub}/" 2>/dev/null || true
            rm -rf "${DSH_HOME}/${_sub}"
        fi
        ln -sfn "${DSH_PERSIST_STATE_DIR}/${_sub}" "${DSH_HOME}/${_sub}"
    done
fi
_USER_PYPI_BASE="${DSH_PYPI_INTERNAL_URL:-http://pypi:8080}"
_USER_PYPI_BASE="${_USER_PYPI_BASE%/}"
_USER_PYPI_HOST="$(python3 -c 'import sys,urllib.parse; print(urllib.parse.urlparse(sys.argv[1]).hostname or "pypi")' "$_USER_PYPI_BASE")"
cat > "$HOME/.config/pip/pip.conf" <<PIPCONF
[global]
index-url = ${_USER_PYPI_BASE}/simple/
trusted-host = ${_USER_PYPI_HOST}
no-cache-dir = true
disable-pip-version-check = true
break-system-packages = true

[install]
user = true
PIPCONF

# 固定单一默认工作空间（/home/dsh/工作空间）：
# 彻底取消 YYYY-MM 日期层、知识收件箱与示例项目预建目录（系统按已启用数字员工幂等实建专属目录，保留存量用户卷既有文件不误删）；
# 若存量用户卷上仍是未手动改动的旧版默认 AGENTS.md，自动平滑升级为按数字员工专属目录落盘契约。
_WS_DIR="$HOME/工作空间"
mkdir -p "$_WS_DIR"
python3 - "$_WS_DIR/AGENTS.md" <<'PY'
import pathlib, sys

target = pathlib.Path(sys.argv[1])
new_content = """# 个人空间协作约定

- **直接响应优先**：面对日常问答、单次公文/材料咨询、政策解答或寒暄消息，请**直接切入业务主题作答**，严禁无故扫描工作区目录或读取无关文件。
- **按数字员工目录落盘与办公交付分工（严禁创建 `YYYY-MM` 日期目录）**：个人空间已为每位已启用的数字员工建好同名专属目录；新建国网标准主体版式公文/汇报 `.docx` 时优先使用内置 `skill-sgcc-word` 确定性脚本直接落盘至对应专员目录（落盘后支持在工作台直接预览微调），日常办公表格（`.xlsx`）、常规文档与演示文稿（`.pptx`）可使用内置 Univer 办公工具链（底层 `.univer` 工作文件建在隐藏目录 `/home/dsh/工作空间/.univer-office-cache/` 下，完成后调用 `univer_export` 将标准 `.xlsx` / `.docx` / `.pptx` 成品导出保存在 `/home/dsh/工作空间/<当前数字员工中文名称>/` 下并提交审阅），其他正式交付文件（如 `.md`、`.csv`、`.pdf`）同样直接保存在 `/home/dsh/工作空间/<当前数字员工中文名称>/` 下（默认未选专员时保存在 `/home/dsh/工作空间/通用助手/`，或保存在用户明确指定的业务子目录下）；**严禁创建 `YYYY-MM` 月度日期文件夹**，严禁自行编写网页爬虫、自动化抓取脚本或登录脚本存入个人空间。公文与演示汇报如需参考标准版式说明，可按需查阅 `/opt/dsh-web/templates/` 下的内置规范文件。
- **内网离线软件源与开放公共服务直连**：运行环境 `pip` 与 `npm` 已默认绑定平台内网离线软件源，如需安装已收录扩展库可直接执行 `pip install <包名>`（自动装入个人空间持久目录），禁止携带公网源地址；遇到旧版 `.doc/.xls/.ppt` 转换、PDF 逐页转高清图或 `.rar/.7z/.zip` 解压提取时，优先直接调用内置公共服务客户端 `dsh-open`（如 `dsh-open convert`、`dsh-open extract`、`dsh-open archive-list`），免配密钥直连平台公共文档服务。
- **网页受阻止损与登录页人工接管**：调用网页自动操作遇到业务登录页时，系统会自动暂停并提示用户在右侧「网页操作」面板中亲手输入或扫码登录，严禁向用户索取账号密码；遇到人机验证或连接超时最多核实 1 次即停止重试并如实说明原因，如需改用其他权威网站获取公开信息，须在回复开头明确提示用户已切换信源并标注实际来源网址。
- **路径与底层工具名隔离**：目录与文件均使用清晰中文语义命名；向用户说明文件保存或查阅位置时，**统一表述为「资料库 → <当前数字员工名称>」（或对应文件夹名称）**，严禁在面向用户的回复中暴露 `/home/dsh/...` 或 `/opt/dsh-web/...` 等底层容器路径，也严禁输出 `Browser MCP`、`Playwright`、`Bash` 等底层英文工具名。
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
        is_legacy_v5 = (
            existing.lstrip().startswith("# 个人空间协作约定")
            and (
                "YYYY-MM/<中文项目名>/" in existing
                or "知识收件箱/" in existing
                or "资料库 → 我的空间" in existing
            )
            and len(existing) < 2200
        )
        is_legacy_v6 = (
            existing.lstrip().startswith("# 个人空间协作约定")
            and "未产出文件时不要预建空目录" in existing
            and len(existing) < 2400
        )
        is_legacy_v7 = (
            existing.lstrip().startswith("# 个人空间协作约定")
            and "按数字员工目录落盘（严禁创建 `YYYY-MM` 日期目录）" in existing
            and ".univer-office-cache" not in existing
            and len(existing) < 2600
        )
        is_legacy_v8 = (
            existing.lstrip().startswith("# 个人空间协作约定")
            and "Univer 统一办公交付" in existing
            and "skill-sgcc-word" not in existing
            and len(existing) < 2800
        )
        is_legacy_v9 = (
            existing.lstrip().startswith("# 个人空间协作约定")
            and "skill-sgcc-word" in existing
            and "dsh-open" not in existing
            and len(existing) < 3200
        )
        if is_legacy_v1 or is_legacy_v2 or is_legacy_v3 or is_legacy_v4 or is_legacy_v5 or is_legacy_v6 or is_legacy_v7 or is_legacy_v8 or is_legacy_v9:
            should_write = True
    except Exception:
        pass

if should_write:
    target.write_text(new_content, "utf-8")

# 清理存量用户卷中仅含旧版未改动默认 README.md 的历史样板空壳目录（含任何用户真实文件的目录绝不触碰）
ws_root = target.parent

def _is_untouched_readme(p: pathlib.Path, title_prefix: str, marker: str, max_len: int = 800) -> bool:
    if not p.is_file() or p.is_symlink():
        return False
    try:
        txt = p.read_text("utf-8")
    except Exception:
        return False
    return txt.lstrip().startswith(title_prefix) and marker in txt and len(txt) < max_len

def _remove_untouched_sample_dir(dir_path: pathlib.Path, title_prefix: str, marker: str) -> bool:
    if not dir_path.is_dir() or dir_path.is_symlink():
        return False
    try:
        entries = [e for e in dir_path.iterdir() if e.name not in (".DS_Store", "Thumbs.db")]
    except Exception:
        return False
    if not entries:
        try:
            for junk in list(dir_path.iterdir()):
                junk.unlink()
            dir_path.rmdir()
            return True
        except Exception:
            return False
    if len(entries) == 1 and entries[0].name == "README.md" and _is_untouched_readme(entries[0], title_prefix, marker):
        try:
            for item in list(dir_path.iterdir()):
                item.unlink()
            dir_path.rmdir()
            return True
        except Exception:
            return False
    return False

root_readme = ws_root / "README.md"
if _is_untouched_readme(root_readme, "# 工作空间", "知识收件箱/README.md"):
    try:
        root_readme.unlink()
    except Exception:
        pass

_remove_untouched_sample_dir(ws_root / "知识收件箱", "# 知识收件箱", "临时放入待整理的会议纪要")

import re as _re
for child in list(ws_root.iterdir()):
    if child.is_dir() and not child.is_symlink() and _re.fullmatch(r"20\d{2}-\d{2}", child.name):
        _remove_untouched_sample_dir(child / "示例项目", "# 示例项目", "记录该项目的背景、关键决定与交付物入口")
        try:
            rem = [e for e in child.iterdir() if e.name not in (".DS_Store", "Thumbs.db")]
            if not rem:
                for junk in list(child.iterdir()):
                    junk.unlink()
                child.rmdir()
        except Exception:
            pass
PY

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
export NPM_CONFIG_STORE_DIR="${NPM_CONFIG_STORE_DIR:-/opt/dsh-web/pnpm-store}"
grep -q '^ignore-workspace-root-check=' "$HOME/.npmrc" || echo 'ignore-workspace-root-check=true' >> "$HOME/.npmrc"
grep -q '^store-dir=' "$HOME/.npmrc" || echo "store-dir=${NPM_CONFIG_STORE_DIR}" >> "$HOME/.npmrc"
# pnpm 默认源钉到内网 registry：插件页「安装源」里 pnpm 默认那一档
# 与不带 --registry 的安装都走它，公网源只剩手填且连不通。
DSH_NPM_REGISTRY="${DSH_NPM_REGISTRY:-http://verdaccio:4873}"
grep -q '^registry=' "$HOME/.npmrc" || echo "registry=$DSH_NPM_REGISTRY" >> "$HOME/.npmrc"
grep -q '^fetch-retries=' "$HOME/.npmrc" || echo 'fetch-retries=1' >> "$HOME/.npmrc"
grep -q '^fetch-retry-mintimeout=' "$HOME/.npmrc" || echo 'fetch-retry-mintimeout=1000' >> "$HOME/.npmrc"
grep -q '^fetch-retry-maxtimeout=' "$HOME/.npmrc" || echo 'fetch-retry-maxtimeout=3000' >> "$HOME/.npmrc"

# JupyterHub/DockerSpawner 注入：JUPYTERHUB_SERVICE_PREFIX = /user/<用户名>/
PREFIX="${JUPYTERHUB_SERVICE_PREFIX:-/}"
PUBLIC_URL="${DSH_PUBLIC_ORIGIN%/}${PREFIX}"   # 必须以 / 结尾
AUTHORITY="$(printf '%s' "${DSH_PUBLIC_ORIGIN}" | sed -E 's#^https?://([^/]+).*#\1#')"

echo "[dsh-web] public-url: ${PUBLIC_URL} (authority: ${AUTHORITY})"

# 0. 管理员补丁：把平台一侧的模型网关声明成默认提供方。
node /opt/dsh-web/admin-patch.mjs

# 0.4 黄金 Profile 秒级播种与镜像离线插件包指纹对账：
# 镜像已预烘焙 /opt/dsh-web/golden-profile（含 6 个系统必须件 + 10 款默认开启办公插件）。
# 首启、点击「重置插件运行环境」或镜像离线插件指纹升级时，直接秒级克隆黄金 Profile（< 0.4s，零 pnpm 调用），
# 保留存量用户额外开启的业务应用/插件声明交由紧随其后的 fulfill-plugins.sh 做极小差量补齐。
_GOLDEN_DIR="/opt/dsh-web/golden-profile"
_IMG_BUNDLE_SHA_FILE="/opt/dsh-web/market-bundles/.bundle-sha256"
_VOL_BUNDLE_STAMP="$DSH_HOME/.market-bundle-sha256"
_CUR_BUNDLE_SHA=""
if [ -f "$_IMG_BUNDLE_SHA_FILE" ]; then
    _CUR_BUNDLE_SHA="$(tr -d '[:space:]' < "$_IMG_BUNDLE_SHA_FILE" 2>/dev/null || true)"
fi
_OLD_BUNDLE_SHA=""
if [ -f "$_VOL_BUNDLE_STAMP" ]; then
    _OLD_BUNDLE_SHA="$(tr -d '[:space:]' < "$_VOL_BUNDLE_STAMP" 2>/dev/null || true)"
fi
_DEFAULT_SYS_PLUGINS="dsh-web-nav dsh-web-library dsh-web-market dsh-web-browser-sidebar dsh-web-entry-menu dsh-web-default-model"
_EFF_SYS_PLUGINS="${DSH_PLUGINS-$_DEFAULT_SYS_PLUGINS}"
_EFF_SYS_PLUGINS_NORM="$(printf '%s' "$_EFF_SYS_PLUGINS" | tr -s '[:space:]' ' ' | sed 's/^ //; s/ $//')"

_clone_golden_profile() {
    rm -rf "$DSH_HOME/profiles/web" "$DSH_HOME/.reset-golden-profile" 2>/dev/null || true
    mkdir -p "$DSH_HOME/profiles/web"
    local _g_dev="" _p_dev=""
    _g_dev="$(stat -c '%d' "$_GOLDEN_DIR" 2>/dev/null || true)"
    _p_dev="$(stat -c '%d' "$DSH_HOME/profiles/web" 2>/dev/null || true)"
    if [ -n "$_g_dev" ] && [ "$_g_dev" = "$_p_dev" ] && cp -al "$_GOLDEN_DIR/." "$DSH_HOME/profiles/web/" 2>/dev/null; then
        :
    else
        rm -rf "$DSH_HOME/profiles/web" 2>/dev/null || true
        mkdir -p "$DSH_HOME/profiles/web"
        cp -a "$_GOLDEN_DIR/." "$DSH_HOME/profiles/web/"
    fi
}

_check_sys_plugins_intact() {
    python3 - "$DSH_HOME/profiles/web" "$1" <<'PY'
import json, pathlib, sys

prof_dir = pathlib.Path(sys.argv[1])
req_pkgs = [p for p in sys.argv[2].split() if p]
pkg_file = prof_dir / "package.json"
if (prof_dir / "golden-profile").exists():
    sys.exit(1)
if not pkg_file.is_file() or not (prof_dir / "node_modules" / ".modules.yaml").is_file():
    sys.exit(1)
try:
    data = json.loads(pkg_file.read_text("utf-8"))
except Exception:
    sys.exit(1)
deps = data.get("dependencies") or {}
bundles = ((data.get("dsh") or {}).get("profile") or {}).get("bundles")
bundle_set = set(bundles) if isinstance(bundles, list) else set()
for name in req_pkgs:
    if name not in deps or name not in bundle_set:
        sys.exit(1)
    inst = prof_dir / "node_modules" / name
    if not (inst / "package.json").is_file() and not (inst / "host.js").is_file():
        sys.exit(1)
sys.exit(0)
PY
}

_NEED_GOLDEN_CLONE=0
_GOLDEN_CLONE_REASON=""
if [ -d "$_GOLDEN_DIR" ] && [ -f "$_GOLDEN_DIR/package.json" ] && [ "$_EFF_SYS_PLUGINS_NORM" = "$_DEFAULT_SYS_PLUGINS" ]; then
    if [ ! -f "$DSH_HOME/profiles/web/package.json" ] || [ -f "$DSH_HOME/.reset-golden-profile" ]; then
        _NEED_GOLDEN_CLONE=1
        _GOLDEN_CLONE_REASON="${_OLD_BUNDLE_SHA:-fresh} -> ${_CUR_BUNDLE_SHA:-golden}"
    elif [ -n "$_CUR_BUNDLE_SHA" ] && [ "$_CUR_BUNDLE_SHA" != "$_OLD_BUNDLE_SHA" ]; then
        _NEED_GOLDEN_CLONE=1
        _GOLDEN_CLONE_REASON="${_OLD_BUNDLE_SHA:-none} -> ${_CUR_BUNDLE_SHA}"
    elif ! _check_sys_plugins_intact "$_DEFAULT_SYS_PLUGINS"; then
        _NEED_GOLDEN_CLONE=1
        _GOLDEN_CLONE_REASON="heal-corrupted-profile -> ${_CUR_BUNDLE_SHA:-golden}"
    fi
fi

_FRESH_GOLDEN_CLONE=0
if [ "$_NEED_GOLDEN_CLONE" = "1" ]; then
    echo "[dsh-web] 采用预烘焙黄金 Profile 秒级初始化运行环境 (${_GOLDEN_CLONE_REASON})" >&2
    rm -rf "$HOME/.cache/pnpm" "$HOME/.pnpm-state" "$HOME/.local/share/pnpm/store" 2>/dev/null || true
    _clone_golden_profile
    python3 - "$DSH_HOME" "$_GOLDEN_DIR/.golden-meta.json" <<'PY'
import json, pathlib, sys
dsh_home = pathlib.Path(sys.argv[1])
meta_file = pathlib.Path(sys.argv[2])
if meta_file.is_file():
    meta = json.loads(meta_file.read_text("utf-8"))
    sys_list = meta.get("system_plugins") or []
    def_map = meta.get("default_plugins") or {}
    (dsh_home / ".deploy-plugins").write_text("\n".join(sys_list) + ("\n" if sys_list else ""), "utf-8")
    (dsh_home / ".market-fulfilled").write_text("\n".join(sorted(def_map.keys())) + ("\n" if def_map else ""), "utf-8")
PY
    [ -n "$_CUR_BUNDLE_SHA" ] && printf '%s\n' "$_CUR_BUNDLE_SHA" > "$_VOL_BUNDLE_STAMP"
    export DSH_BUNDLE_CACHE_RESET=1
    _FRESH_GOLDEN_CLONE=1
elif [ -n "$_CUR_BUNDLE_SHA" ] && [ "$_CUR_BUNDLE_SHA" != "$_OLD_BUNDLE_SHA" ]; then
    echo "[dsh-web] 检测到镜像插件制品指纹变更 (${_OLD_BUNDLE_SHA:-none} -> ${_CUR_BUNDLE_SHA})，重置 profile 插件缓存以平滑升级" >&2
    rm -rf "$HOME/.cache/pnpm" "$HOME/.pnpm-state" "$HOME/.local/share/pnpm/store" \
           "$DSH_HOME/profiles/web/pnpm-lock.yaml" "$DSH_HOME/profiles/web/node_modules" \
           "$DSH_HOME/.market-fulfilled" "$DSH_HOME/.deploy-plugins" 2>/dev/null || true
    python3 -c '
import json, os, pathlib, sys
p = pathlib.Path(sys.argv[1])
base_sys = {"@deepseek-ai/dsh-base", "@deepseek-ai/dsh-web-app"}
raw_plugins = os.environ.get("DSH_PLUGINS")
if raw_plugins is None:
    raw_plugins = "dsh-web-nav dsh-web-library dsh-web-market dsh-web-browser-sidebar dsh-web-entry-menu dsh-web-default-model"
preinstall_pkgs = set(raw_plugins.split())
if p.is_file():
    data = json.loads(p.read_text("utf-8"))
    deps = data.get("dependencies")
    kept = {}
    if isinstance(deps, dict):
        # node_modules 与 pnpm-lock.yaml 已整目录重置：同步移除非 file: 依赖及镜像预装插件条目，
        # 让紧随其后的 preinstall-plugins.sh 经真实 dsh plugin add 重建 pnpm 管理的 node_modules（含 .modules.yaml），
        # 避免走裸 cp -a 后被 fulfill-plugins.sh 里的 pnpm add 整目录清退导致骨架插件全部消失。
        kept = {
            k: v
            for k, v in deps.items()
            if isinstance(v, str)
            and v.startswith("file:")
            and not v.startswith("file:/opt/dsh-plugins/")
            and not v.startswith("file:///opt/dsh-plugins/")
            and k not in preinstall_pkgs
        }
        if kept:
            data["dependencies"] = kept
        else:
            data.pop("dependencies", None)
    prof = (data.get("dsh") or {}).get("profile")
    if isinstance(prof, dict) and isinstance(prof.get("bundles"), list):
        prof["bundles"] = [b for b in prof["bundles"] if b in base_sys or b in kept]
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")
' "$DSH_HOME/profiles/web/package.json" 2>/dev/null || true
    export DSH_BUNDLE_CACHE_RESET=1
fi
ln -sfn /tmp/preinstall.log /tmp/dsh-preinstall.log 2>/dev/null || true
ln -sfn /tmp/fulfill.log /tmp/dsh-fulfill.log 2>/dev/null || true
ln -sfn /tmp/dsh.log /tmp/dsh-web.log 2>/dev/null || true

# web 进程启动时读取已装插件清单，后台才装上的要下次拉起才可见；
# 刚从镜像黄金 Profile 克隆完成且未覆盖默认骨架名单时，骨架插件已在黄金 Profile 内完整就绪，直接毫秒级放行；
# 已装过且全部骨架插件与 pnpm node_modules 均完整就绪时走 15 秒快路径，否则同步补齐杜绝半截超时被杀。
if [ "$_FRESH_GOLDEN_CLONE" = "1" ] \
    && [ "$_EFF_SYS_PLUGINS_NORM" = "$_DEFAULT_SYS_PLUGINS" ] \
    && [ -f "$DSH_HOME/profiles/web/node_modules/.modules.yaml" ]; then
    echo "[dsh-web] 黄金 Profile 骨架插件已就绪（零重装直通）" >/tmp/preinstall.log
elif [ -f "$DSH_HOME/.deploy-plugins" ] \
    && [ "${DSH_BUNDLE_CACHE_RESET:-0}" != "1" ] \
    && _check_sys_plugins_intact "$_EFF_SYS_PLUGINS_NORM"; then
    setsid sh /opt/dsh-web/preinstall-plugins.sh \
        >/tmp/preinstall.log 2>&1 &
    _pre_pid=$!
    for _ in $(seq 1 150); do
        kill -0 "$_pre_pid" 2>/dev/null || break
        sleep 0.1
    done
    if kill -0 "$_pre_pid" 2>/dev/null; then
        echo "[dsh-web] 预装更新超过 15 秒，先启动服务" >&2
        kill -- "-$_pre_pid" 2>/dev/null \
            || kill "$_pre_pid" 2>/dev/null || true
    fi
    wait "$_pre_pid" 2>/dev/null || true
else
    echo "[dsh-web] 首启或补齐缺失骨架插件：同步预装插件" >&2
    sh /opt/dsh-web/preinstall-plugins.sh >/tmp/preinstall.log 2>&1
fi

# 0.6 用户声明的插件履约：黄金 Profile 已预装全部默认项，此处仅对增量插件与业务应用做秒级对账
sh /opt/dsh-web/fulfill-plugins.sh >/tmp/fulfill.log 2>&1

# 令牌卫生（Token Hygiene）：将 JUPYTERHUB_API_TOKEN 写入各自独立的瞬态 0600 文件供宿主守护与插件读入内存后即刻销毁，
# 并统一通过 env -u JUPYTERHUB_API_TOKEN 剥离进程环境变量，杜绝同 UID 子进程读取 /proc/<pid>/environ 窃取令牌。
_HOST_HUB_TOK_FILE="/tmp/.dsh-host-hub.tok"
_AUDIT_HUB_TOK_FILE="/tmp/.dsh-audit-hub.tok"
_BROWSER_HUB_TOK_FILE="/tmp/.dsh-browser-hub.tok"
_PROXY_HUB_TOK_FILE="/tmp/.dsh-proxy-hub.tok"
_old_umask="$(umask)"
umask 077
for _tf in "$_HOST_HUB_TOK_FILE" "$_AUDIT_HUB_TOK_FILE" "$_BROWSER_HUB_TOK_FILE" "$_PROXY_HUB_TOK_FILE"; do
    printf '%s' "${JUPYTERHUB_API_TOKEN:-}" > "$_tf"
done
chmod 0600 "$_HOST_HUB_TOK_FILE"
chmod 0600 "$_AUDIT_HUB_TOK_FILE" "$_BROWSER_HUB_TOK_FILE" "$_PROXY_HUB_TOK_FILE"
umask "$_old_umask"

# 只记新出现的命令和网址，不回放旧会话，也不上传对话原文（双 fork 托管至 PID 1 tini）。
(
    env -u JUPYTERHUB_API_TOKEN DSH_HOST_HUB_TOKEN_FILE="$_AUDIT_HUB_TOK_FILE" \
        node /opt/dsh-web/audit-watch.mjs >/tmp/audit-watch.log 2>&1 &
)

# 受控浏览器按需唤醒：browser-gate 监听 8931 MCP 端口，
# 首次网页自动操作调用时按需拉起个人持久会话 Chromium（遇到登录页自动暂停并支持右侧面板实时手登）。
(
    env -u JUPYTERHUB_API_TOKEN DSH_BROWSER_HUB_TOKEN_FILE="$_BROWSER_HUB_TOK_FILE" \
        node /opt/dsh-web/browser-gate.mjs >/tmp/dsh-browser-gate.log 2>&1 &
)

# 1. 起 DSH：只监听容器内 127.0.0.1，默认工作目录固定为单一工作空间
# --patch 是 dsh 启动器参数，必须放在 web 之后、app 参数之前才会被解析
cd "$_WS_DIR"
_DSH_BOOT_PID_FILE="/tmp/.dsh-web-boot.pid"
rm -f "$_DSH_BOOT_PID_FILE"
(
    env -u JUPYTERHUB_API_TOKEN dsh web --patch /tmp/dsh-admin.patch.yml \
        --no-open --host 127.0.0.1 --port 3080 \
        --public-url "${PUBLIC_URL}" --trusted-host "${AUTHORITY}" \
        > /tmp/dsh.log 2>&1 &
    printf '%s\n' "$!" > "$_DSH_BOOT_PID_FILE"
)
DSH_PID="$(tr -d '[:space:]' < "$_DSH_BOOT_PID_FILE" 2>/dev/null || true)"
rm -f "$_DSH_BOOT_PID_FILE"

# 2. 等启动令牌行 "dsh web: http://...?token=..."（高频 50ms 轮询压缩冷热就绪延迟）
TOKEN_URL=""
for _ in $(seq 1 12000); do
    TOKEN_URL="$(grep -oE 'dsh web: https?://[^[:space:]]*' /tmp/dsh.log 2>/dev/null | head -1 || true)"
    TOKEN_URL="${TOKEN_URL#dsh web: }"
    if [ -n "${TOKEN_URL}" ]; then break; fi
    if ! kill -0 "${DSH_PID}" 2>/dev/null; then
        rm -f "$_HOST_HUB_TOK_FILE" "$_AUDIT_HUB_TOK_FILE" "$_BROWSER_HUB_TOK_FILE" "$_PROXY_HUB_TOK_FILE"
        echo "[dsh-web] dsh 启动失败：" >&2
        cat /tmp/dsh.log >&2
        exit 1
    fi
    sleep 0.05
done
rm -f "$_HOST_HUB_TOK_FILE" "$_AUDIT_HUB_TOK_FILE" "$_BROWSER_HUB_TOK_FILE"
if [ -z "${TOKEN_URL}" ]; then
    rm -f "$_PROXY_HUB_TOK_FILE"
    echo "[dsh-web] 10 分钟内没有等到 dsh 启动令牌" >&2
    cat /tmp/dsh.log >&2
    exit 1
fi

# 3. 令牌换 cookie。DSH 的 browser-trust fence 校验 Host，
#    必须用浏览器看到的外部 authority，不能用 127.0.0.1:3080。
TOKEN="${TOKEN_URL##*token=}"
LOCAL_TOKEN_URL="http://127.0.0.1:3080/?token=${TOKEN}"

SET_COOKIE=""
for _ in $(seq 1 120); do
    SET_COOKIE="$(curl -sS -D - -o /dev/null --max-time 5 \
        -H "Host: ${AUTHORITY}" "${LOCAL_TOKEN_URL}" \
        | tr -d '\r' | sed -n 's/^[Ss]et-[Cc]ookie: \([^;]*\).*/\1/p' | head -1 || true)"
    if [ -n "${SET_COOKIE}" ]; then break; fi
    sleep 0.05
done
if [ -z "${SET_COOKIE}" ]; then
    rm -f "$_PROXY_HUB_TOK_FILE"
    echo "[dsh-web] 令牌换 cookie 失败" >&2
    exit 1
fi
echo "[dsh-web] dsh 就绪，登录 cookie 已取得"

# 4. standaloneproxy：校验 hub 会话、只允许本用户，把 cookie 与对齐后的 Host/Origin 注入每个转发请求
#    （含 WebSocket，消除负载均衡 VIP/域名切换触发的重新连接中 403 循环）。
mkdir -p "${HOME}/.jupyter"
cat > "${HOME}/.jupyter/jupyter_standalone_proxy_config.py" <<EOF
c.StandaloneProxyServer.request_headers_override = {
    "Cookie": "${SET_COOKIE}",
    "Host": "${AUTHORITY}",
    "Origin": "${DSH_PUBLIC_ORIGIN%/}",
}
EOF

(
    python3 /opt/dsh-web/run-standaloneproxy.py \
        --address=127.0.0.1 --port=8889 --server-port=3080 \
        --activity-interval=0 \
        -- sleep infinity &
)

# 等待 127.0.0.1:8889 完成监听后再打开 8888 对外入口，杜绝 Hub 首次探活撞上 502 ECONNREFUSED 触发指数退避
python3 - <<'PY'
import socket, time
for _ in range(160):
    try:
        with socket.create_connection(("127.0.0.1", 8889), timeout=0.2):
            break
    except OSError:
        time.sleep(0.05)
PY

export NODE_PATH=/usr/local/lib/node_modules
exec env -u JUPYTERHUB_API_TOKEN DSH_PROXY_HUB_TOKEN_FILE="$_PROXY_HUB_TOK_FILE" node /opt/dsh-web/front-proxy.cjs
