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

_now_ms() {
    if [ -n "${EPOCHREALTIME:-}" ]; then
        local _s="${EPOCHREALTIME%.*}" _f="${EPOCHREALTIME#*.}000"
        printf '%s\n' "$(( _s * 1000 + 10#${_f:0:3} ))"
    else
        python3 -c 'import time; print(int(time.time() * 1000))'
    fi
}

# ============ root 初始化段 ============
# 容器以 root 起跑只为三件事：修卷权限、Landlock 内核检查、iptables 分段
# （internal 只放行平台服务、egress 全放开）；随后降权到 dsh 用户重跑本
# 脚本（--as-user），服务进程全非 root。
if [ "$(id -u)" = "0" ] && [ "${1:-}" != "--as-user" ]; then
    _BOOT_T0_MS="$(_now_ms)"
    # 快速顶层属主检查（严禁对含上万文件的 node_modules 或 NFS 工作空间无条件执行 chown -R 阻塞启动）
    _DSH_UID="$(id -u dsh)"
    for _top_dir in /home/dsh /home/dsh/.dsh "/home/dsh/工作空间" "${DSH_PERSIST_STATE_DIR:-}"; do
        [ -n "$_top_dir" ] || continue
        mkdir -p "$_top_dir" 2>/dev/null || true
        if [ "$(stat -c '%u' "$_top_dir" 2>/dev/null || echo 0)" != "$_DSH_UID" ]; then
            chown dsh:dsh "$_top_dir" 2>/dev/null || true
        fi
        if [ ! -d "$_top_dir" ] || ! setpriv --reuid=dsh --regid=dsh --init-groups test -w "$_top_dir" 2>/dev/null; then
            echo "[dsh-web] 错误：用户 dsh(uid=${_DSH_UID}) 对目录 ${_top_dir} 无写权限（若使用 NFS /data/users 共享挂载，请在服务端 /etc/exports 配置 no_root_squash 并确保目录属主可写）" >&2
            exit 1
        fi
    done
    if [ -d /home/dsh/.dsh/storages ] && [ "$(stat -c '%u' /home/dsh/.dsh/storages 2>/dev/null || echo "$_DSH_UID")" = "0" ]; then
        chown -R dsh:dsh /home/dsh/.dsh 2>/dev/null || true
    fi
    # 若宿主机挂载了扩展公文字库（/opt/dsh-fonts），双 fork 交由 PID 1 (tini) 托管异步刷新 fontconfig 索引，杜绝遗留僵尸进程
    if [ -d /opt/dsh-fonts ] && ls /opt/dsh-fonts/*.[tToOwW]* >/dev/null 2>&1; then
        ( fc-cache /opt/dsh-fonts >/dev/null 2>&1 & )
    fi

    # 单次 Python 调用完成：Landlock 内核检查 + /etc/pip.conf 写入 + 核心目标与待解析主机提取
    exec 3>&1
    _ROOT_INIT="$(python3 - <<'PY'
import ctypes, json, os, pathlib, sys, urllib.parse

no_ll_flag = pathlib.Path(os.environ.get("DSH_NO_LANDLOCK_FLAG_FILE") or "/tmp/.dsh-no-landlock")
allow_no_ll = os.environ.get("DSH_ALLOW_NO_LANDLOCK", "").strip().lower() in ("1", "true", "yes")
has_syscall = True
try:
    abi = ctypes.CDLL(None, use_errno=True).syscall(
        444, None, 0, 1)  # landlock_create_ruleset(NULL,0,VERSION)
except AttributeError:
    has_syscall = False
    abi = -1
if abi < 1:
    err = ctypes.get_errno() if has_syscall else 38
    if allow_no_ll:
        print(f"[dsh-web] 警告：宿主机内核不支持 Landlock（errno={err}），已按 DSH_ALLOW_NO_LANDLOCK=1 降级为容器隔离模式继续启动",
              file=sys.stderr)
        no_ll_flag.write_text("1", encoding="utf-8")
        no_ll_flag.chmod(0o644)
    elif not has_syscall:
        print("[dsh-web] Landlock 不支持：内核未提供该系统调用，实例拒绝启动",
              file=sys.stderr)
        sys.exit(1)
    else:
        print(f"[dsh-web] Landlock 不支持（errno={err}）：内核 <5.13 或 LSM 未启用，"
              "实例拒绝启动", file=sys.stderr)
        sys.exit(1)
else:
    if no_ll_flag.exists():
        no_ll_flag.unlink()
    if abi < 3:
        print(f"[dsh-web] Landlock ABI v{abi} 部分生效（较旧）："
              "工作区写限制生效，其余能力按内核版本降级", file=sys.stderr)
    else:
        os.write(3, f"[dsh-web] Landlock ABI v{abi}\n".encode("utf-8"))

pypi_base = (os.environ.get("DSH_PYPI_INTERNAL_URL") or "http://pypi:8080").strip().rstrip("/")
pypi_host = urllib.parse.urlparse(pypi_base).hostname or "pypi"
pathlib.Path("/etc/pip.conf").write_text(
    f"[global]\nindex-url = {pypi_base}/simple/\ntrusted-host = {pypi_host}\n"
    "no-cache-dir = true\ndisable-pip-version-check = true\nbreak-system-packages = true\n",
    encoding="utf-8",
)

wait_hosts = []
for raw, fallback in (
    (os.environ.get("DSH_PLATFORM_URL"), "platform"),
    (os.environ.get("DSH_MODEL_BASE_URL"), "model-gateway"),
):
    h = urllib.parse.urlparse((raw or "").strip()).hostname if (raw or "").strip() else fallback
    if h and h not in wait_hosts:
        wait_hosts.append(h)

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

lines = [" ".join(wait_hosts)]
seen = set()
for h, p in pairs:
    key = (str(h).strip(), int(p))
    if key[0] and 1 <= key[1] <= 65535 and key not in seen:
        seen.add(key)
        lines.append(f"{key[0]}\t{key[1]}")
print("\n".join(lines))
PY
)"
    exec 3>&-
    _WAIT_HOSTS="${_ROOT_INIT%%$'\n'*}"
    _CORE_TARGETS="${_ROOT_INIT#*$'\n'}"
    unset _ROOT_INIT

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
    # 自动探测 iptables / iptables-legacy / iptables-nft；仅显式设 DSH_ALLOW_NO_IPTABLES=1 时允许在受限内核降级。
    _ALLOW_NO_IPTABLES=0
    case "${DSH_ALLOW_NO_IPTABLES:-0}" in
        1|true|TRUE|yes|YES) _ALLOW_NO_IPTABLES=1 ;;
    esac
    _IPT_BIN=""
    _IPT_CONNTRACK_MODE=""
    for _cand_ipt in iptables iptables-legacy iptables-nft; do
        if ! command -v "$_cand_ipt" >/dev/null 2>&1; then
            continue
        fi
        if ! "$_cand_ipt" -w 5 -L OUTPUT -n >/dev/null 2>&1; then
            continue
        fi
        "$_cand_ipt" -w 5 -F DSH_IPT_PROBE 2>/dev/null || true
        "$_cand_ipt" -w 5 -X DSH_IPT_PROBE 2>/dev/null || true
        if "$_cand_ipt" -w 5 -N DSH_IPT_PROBE 2>/dev/null; then
            if "$_cand_ipt" -w 5 -A DSH_IPT_PROBE -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT 2>/dev/null; then
                _IPT_BIN="$_cand_ipt"
                _IPT_CONNTRACK_MODE="conntrack"
            elif "$_cand_ipt" -w 5 -A DSH_IPT_PROBE -m state --state ESTABLISHED,RELATED -j ACCEPT 2>/dev/null; then
                _IPT_BIN="$_cand_ipt"
                _IPT_CONNTRACK_MODE="state"
            fi
            "$_cand_ipt" -w 5 -F DSH_IPT_PROBE 2>/dev/null || true
            "$_cand_ipt" -w 5 -X DSH_IPT_PROBE 2>/dev/null || true
            if [ -n "$_IPT_BIN" ]; then
                break
            fi
        fi
    done

    if [ -z "$_IPT_BIN" ]; then
        if [ "$_ALLOW_NO_IPTABLES" = "1" ]; then
            echo "[dsh-web] 警告：宿主机内核不可用支持 xt_conntrack/xt_state 的 iptables/iptables-legacy，已按 DSH_ALLOW_NO_IPTABLES=1 降级跳过容器防火墙" >&2
        else
            echo "[dsh-web] 错误：宿主机内核不可用支持 xt_conntrack/xt_state 的 iptables/iptables-legacy，实例拒绝启动（如需在受限内核降级请显式设 DSH_ALLOW_NO_IPTABLES=1）" >&2
            exit 1
        fi
    else
        "$_IPT_BIN" -w 5 -P OUTPUT DROP
        "$_IPT_BIN" -w 5 -A OUTPUT -o lo -j ACCEPT
        if [ "$_IPT_CONNTRACK_MODE" = "conntrack" ]; then
            "$_IPT_BIN" -w 5 -A OUTPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
        else
            "$_IPT_BIN" -w 5 -A OUTPUT -m state --state ESTABLISHED,RELATED -j ACCEPT
            echo "[dsh-web] 警告：内核缺少 xt_conntrack，已自动回退至 xt_state 匹配 ESTABLISHED,RELATED（引擎=${_IPT_BIN}）" >&2
        fi
    fi

    if [ -n "$_IPT_BIN" ]; then
        "$_IPT_BIN" -w 5 -A OUTPUT -d 127.0.0.11 -j ACCEPT  # docker 内置 DNS（先放行才能解析名字）
        "$_IPT_BIN" -w 5 -N DSH_CORE_OUT 2>/dev/null || "$_IPT_BIN" -w 5 -F DSH_CORE_OUT
        "$_IPT_BIN" -w 5 -A OUTPUT -j DSH_CORE_OUT

        # 分栈/跨节点启动时序防竞争：按实际配置的 DSH_PLATFORM_URL 与 DSH_MODEL_BASE_URL 提取目标主机（IP 字面量 0ms 直过，杜绝远程 Worker 空等 15s）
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
        _POLL_TARGETS=""
        while IFS=$'\t' read -r _ip _p _h; do
            [ -n "$_ip" ] && [ -n "$_p" ] || continue
            "$_IPT_BIN" -w 5 -C DSH_CORE_OUT -d "$_ip" -p tcp --dport "$_p" -j ACCEPT 2>/dev/null \
                || "$_IPT_BIN" -w 5 -A DSH_CORE_OUT -d "$_ip" -p tcp --dport "$_p" -j ACCEPT
            echo "[dsh-web] 核心服务放行 ${_h}:${_p} (${_ip})"
            _ACTIVE_PAIRS="${_ACTIVE_PAIRS}${_ip}:${_p}"$'\n'
            # 仅对启动时解析成功的非 IP 域名启用 10s 热刷新（远程 Worker 静态 IP 与未使用的本地 compose 别名免空转轮询）
            if [[ ! "$_h" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
                _POLL_TARGETS="${_POLL_TARGETS}${_h}"$'\t'"${_p}"$'\n'
            fi
        done <<< "$_INITIAL_RESOLVED"
        _POLL_TARGETS="$(printf '%s' "$_POLL_TARGETS" | sed '/^$/d' | sort -u)"

        # 启动只读、无令牌环境的 root 守护子进程（双 fork 托管至 PID 1 tini）：每 10 秒复核动态解析核心服务 DNS，
        # 当任意核心子栈容器重建换 IP 时先加新规、再删旧规，实现 0 丢包热刷新且维持实例间严格隔离。
        if [ -n "$_POLL_TARGETS" ]; then
            (
                env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin \
                    IPT_BIN="$_IPT_BIN" \
                    CORE_TARGETS="$_POLL_TARGETS" \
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
                            "$IPT_BIN" -w 5 -C DSH_CORE_OUT -d "$nip" -p tcp --dport "$nport" -j ACCEPT 2>/dev/null \
                                || "$IPT_BIN" -w 5 -A DSH_CORE_OUT -d "$nip" -p tcp --dport "$nport" -j ACCEPT 2>/dev/null || true
                        done <<< "$next_sorted"
                        while IFS=: read -r oip oport; do
                            [ -n "$oip" ] && [ -n "$oport" ] || continue
                            if ! printf "%s\n" "$next_sorted" | grep -qxF "${oip}:${oport}"; then
                                "$IPT_BIN" -w 5 -D DSH_CORE_OUT -d "$oip" -p tcp --dport "$oport" -j ACCEPT 2>/dev/null || true
                            fi
                        done <<< "$prev_sorted"
                        active_pairs="$next_sorted"
                    done
                ' >/dev/null 2>&1 &
            )
        fi
        unset -f _resolve_core_ip_ports

        # 动态拉取平台容器出站白名单（/api/instance/egress-whitelist）：
        # 先挂载 DSH_EGRESS_WL 链并立即锁定 Default Deny REJECT（内核缺 ipt_REJECT 时保持 OUTPUT 默认 DROP 兜底），零空窗期；
        # 随后在短生命周期后台子壳内拉取白名单（经 stdin 传入令牌并立即 unset JUPYTERHUB_API_TOKEN），消除同步 curl 阻塞启动。
        "$_IPT_BIN" -w 5 -N DSH_EGRESS_WL 2>/dev/null || "$_IPT_BIN" -w 5 -F DSH_EGRESS_WL
        "$_IPT_BIN" -w 5 -A OUTPUT -j DSH_EGRESS_WL
        if ! "$_IPT_BIN" -w 5 -A OUTPUT -j REJECT --reject-with icmp-port-unreachable 2>/dev/null; then
            echo "[dsh-web] 警告：内核缺少 ipt_REJECT 模块，已保持 OUTPUT 默认 DROP 策略兜底" >&2
        fi
        echo "[dsh-web] 双网出站默认拒绝策略（Default Deny + 白名单，引擎=${_IPT_BIN}）已生效"

        if [ -n "${DSH_PLATFORM_URL:-}" ] && [ -n "${JUPYTERHUB_API_TOKEN:-}" ]; then
            (
                _wl_tok="${JUPYTERHUB_API_TOKEN}"
                _wl_url="${DSH_PLATFORM_URL%/}/api/instance/egress-whitelist"
                _wl_ipt="${_IPT_BIN}"
                unset JUPYTERHUB_API_TOKEN
                (
                    _wl_raw=""
                    for _wl_try in 1 2 3; do
                        _wl_raw="$(printf 'header = "Authorization: token %s"\n' "$_wl_tok" \
                            | env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin \
                                curl -fsS -m 5 -K - "$_wl_url" 2>/dev/null || true)"
                        [ -n "$_wl_raw" ] && break
                        sleep 1
                    done
                    unset _wl_tok _wl_url
                    if [ -n "$_wl_raw" ]; then
                        env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin IPT_BIN="$_wl_ipt" WL_RAW="$_wl_raw" python3 - <<'PY' >/dev/null 2>&1 || true
from concurrent.futures import ThreadPoolExecutor, wait
import ipaddress, json, os, socket, subprocess

socket.setdefaulttimeout(1.0)
ipt_bin = os.environ.get("IPT_BIN") or "iptables"
try:
    rules = json.loads(os.environ.get("WL_RAW") or "{}").get("rules") or []
except Exception:
    rules = []

def _add_rule(dst: str, port: int, proto: str) -> None:
    protos = [proto] if proto in ("tcp", "udp") else (["tcp", "udp"] if port else ["all"])
    for pr in protos:
        cmd = ["iptables", "-w", "5", "-A", "DSH_EGRESS_WL", "-d", dst]
        cmd[0] = ipt_bin
        if pr in ("tcp", "udp"):
            cmd += ["-p", pr]
        if port:
            cmd += ["--dport", str(port)]
        cmd += ["-j", "ACCEPT"]
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

domain_jobs = []
for r in rules:
    if str(r.get("rule_type") or "allow").strip().lower() != "allow":
        continue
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
    pool = ThreadPoolExecutor(max_workers=min(8, len(domain_jobs)))
    futs = [pool.submit(_resolve_one, job) for job in domain_jobs]
    wait(futs, timeout=1.0)
    pool.shutdown(wait=False, cancel_futures=True)
PY
                    fi
                ) >/dev/null 2>&1 &
            )
        fi
    fi
    unset _WAIT_HOSTS _all_ok _CORE_TARGETS _INITIAL_RESOLVED _ACTIVE_PAIRS _POLL_TARGETS _IPT_BIN _IPT_CONNTRACK_MODE _ALLOW_NO_IPTABLES

    if [ -d /root/.cache/ms-playwright ]; then
        chmod o+x /root /root/.cache /root/.cache/ms-playwright 2>/dev/null || true
    fi

    _ROOT_DONE_MS="$(_now_ms)"
    export DSH_BOOT_T0_MS="$_BOOT_T0_MS"
    export DSH_BOOT_ROOT_MS="$(( _ROOT_DONE_MS - _BOOT_T0_MS ))"
    echo "[dsh-web] root 初始化完成，降权到 dsh 用户"
    # setpriv exec 换进程：root 不会像 su 那样作为父进程常驻
    exec setpriv --reuid=dsh --regid=dsh --init-groups "$0" --as-user
elif [ "${1:-}" != "--as-user" ]; then
    echo "[dsh-web] 警告：非 root 直接启动，卷权限修复、Landlock 检查和" \
         "出网策略都被跳过（正常部署由 hub 以 root 拉起）" >&2
fi

_USER_T0_MS="$(_now_ms)"
: "${DSH_BOOT_T0_MS:=$_USER_T0_MS}"
: "${DSH_BOOT_ROOT_MS:=0}"

export HOME=/home/dsh
if [ -f "${DSH_NO_LANDLOCK_FLAG_FILE:-/tmp/.dsh-no-landlock}" ]; then
    export DSH_PERMISSION_MODE="${DSH_PERMISSION_MODE:-danger-full-access}"
fi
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
export PATH="/home/dsh/.local/bin:$PATH"
export NPM_CONFIG_STORE_DIR="${NPM_CONFIG_STORE_DIR:-/opt/dsh-web/pnpm-store}"
export DSH_NPM_REGISTRY="${DSH_NPM_REGISTRY:-http://verdaccio:4873}"
export DSH_SCRATCH_DIR="${DSH_SCRATCH_DIR:-/tmp/dsh-scratch}"
export TMPDIR="${DSH_SCRATCH_DIR}"

_WS_DIR="$HOME/工作空间"
mkdir -p "$DSH_HOME" "$HOME/.config/pip" "$HOME/.local/bin" "$_WS_DIR" "$DSH_SCRATCH_DIR"

# 跨节点热冷存储分置：当挂载了 DSH_PERSIST_STATE_DIR（如 NFSv4 下的用户 state 目录）时，
# 将轻量会话轨迹、附件实体、记忆存储、自建数字员工与技能软链至共享存储，让 node_modules 与浏览器锁保留在本机高速盘
if [ -n "${DSH_PERSIST_STATE_DIR:-}" ] && [ -d "${DSH_PERSIST_STATE_DIR}" ]; then
    for _sub in sessions storages custom-presets skills attachments memory; do
        _persist_target="${DSH_PERSIST_STATE_DIR}/${_sub}"
        _local_path="${DSH_HOME}/${_sub}"
        mkdir -p "${_persist_target}" || continue
        if [ -L "${_local_path}" ]; then
            if [ "$(readlink "${_local_path}" 2>/dev/null || true)" = "${_persist_target}" ]; then
                continue
            fi
            ln -sfn "${_persist_target}" "${_local_path}"
            continue
        fi
        if [ -d "${_local_path}" ]; then
            if cp -rn "${_local_path}/." "${_persist_target}/"; then
                rm -rf "${_local_path}"
                ln -sfn "${_persist_target}" "${_local_path}"
            else
                echo "[WARN] 迁移 ${_local_path} 至共享持久化目录 ${_persist_target} 失败，保留本地目录避免丢失数据" >&2
            fi
        else
            ln -sfn "${_persist_target}" "${_local_path}"
        fi
    done
    unset _persist_target _local_path
fi
mkdir -p "$DSH_HOME/storages"

_DEFAULT_SYS_PLUGINS="dsh-web-nav dsh-web-library dsh-web-market dsh-web-browser-sidebar dsh-web-entry-menu dsh-web-default-model"
_EFF_SYS_PLUGINS="${DSH_PLUGINS-$_DEFAULT_SYS_PLUGINS}"
read -r -a _eff_sys_arr <<< "$_EFF_SYS_PLUGINS"
_EFF_SYS_PLUGINS_NORM="${_eff_sys_arr[*]:-}"
unset _eff_sys_arr

# 单趟 Python 初始化：合并 _EXTRA_NO_PROXY、user-site、~/.config/pip/pip.conf、~/.npmrc 加速项、
# AGENTS.md 与旧版空壳清理、workspace.json 收敛，以及系统骨架完整性与镜像插件指纹预核验
_USER_INIT_OUT="$(python3 - "$_WS_DIR" "$DSH_HOME" "$_EFF_SYS_PLUGINS_NORM" <<'PY'
import hashlib, json, os, pathlib, re, shutil, site, sys, urllib.parse

ws_dir = pathlib.Path(sys.argv[1])
dsh_home = pathlib.Path(sys.argv[2])
eff_sys_plugins = [p for p in sys.argv[3].split() if p]
home_dir = pathlib.Path(os.environ.get("HOME") or "/home/dsh")

# 1. _EXTRA_NO_PROXY
extra_hosts = []
def _push_host(raw):
    v = str(raw or "").strip()
    if not v:
        return
    h = urllib.parse.urlparse(v).hostname
    if h and h not in extra_hosts:
        extra_hosts.append(h)

for k in ("DSH_PLATFORM_URL", "JUPYTERHUB_API_URL", "DSH_MODEL_BASE_URL", "DSH_NPM_REGISTRY", "DSH_PYPI_INTERNAL_URL", "DSH_SUPERVISION_SERVICE_URL"):
    _push_host(os.environ.get(k))
try:
    svc_map = json.loads(os.environ.get("DSH_SERVICE_URLS") or "{}")
except Exception:
    svc_map = {}
if isinstance(svc_map, dict):
    for sv in svc_map.values():
        _push_host(sv)

# 2. user-site & ~/.config/pip/pip.conf & ~/.npmrc
try:
    pathlib.Path(site.getusersitepackages()).mkdir(parents=True, exist_ok=True)
except Exception:
    pass

pypi_base = (os.environ.get("DSH_PYPI_INTERNAL_URL") or "http://pypi:8080").strip().rstrip("/")
pypi_host = urllib.parse.urlparse(pypi_base).hostname or "pypi"
pip_conf_path = home_dir / ".config" / "pip" / "pip.conf"
pip_conf_txt = (
    f"[global]\nindex-url = {pypi_base}/simple/\ntrusted-host = {pypi_host}\n"
    "no-cache-dir = true\ndisable-pip-version-check = true\nbreak-system-packages = true\n\n"
    "[install]\nuser = true\n"
)
if not pip_conf_path.is_file() or pip_conf_path.read_text("utf-8", "replace") != pip_conf_txt:
    pip_conf_path.parent.mkdir(parents=True, exist_ok=True)
    pip_conf_path.write_text(pip_conf_txt, "utf-8")

npmrc_path = home_dir / ".npmrc"
npmrc_lines = npmrc_path.read_text("utf-8", "replace").splitlines() if npmrc_path.is_file() else []
existing_keys = {ln.split("=", 1)[0].strip() for ln in npmrc_lines if "=" in ln and not ln.lstrip().startswith("#")}
store_dir = os.environ.get("NPM_CONFIG_STORE_DIR") or "/opt/dsh-web/pnpm-store"
npm_reg = os.environ.get("DSH_NPM_REGISTRY") or "http://verdaccio:4873"
wanted_npmrc = [
    ("ignore-workspace-root-check", "true"),
    ("store-dir", store_dir),
    ("registry", npm_reg),
    ("fetch-retries", "1"),
    ("fetch-retry-mintimeout", "1000"),
    ("fetch-retry-maxtimeout", "3000"),
    ("prefer-offline", "true"),
    ("package-import-method", "clone-or-copy"),
    ("verify-store-integrity", "false"),
]
npmrc_changed = not npmrc_path.is_file()
for k, v in wanted_npmrc:
    if k not in existing_keys:
        npmrc_lines.append(f"{k}={v}")
        npmrc_changed = True
if npmrc_changed:
    npmrc_path.write_text("\n".join(npmrc_lines) + ("\n" if npmrc_lines else ""), "utf-8")

# 3. AGENTS.md 平滑升级与旧版样板空壳清理
target_agents = ws_dir / "AGENTS.md"
new_content = """# 个人空间协作约定

- **直接响应优先与过程静噪**：面对日常问答、单次公文/材料咨询、政策解答或寒暄消息，请**直接切入业务主题作答**，严禁无故扫描工作区目录或读取无关文件；执行多步工具调用时，把分析思路与规划保留在内部思考块内，**不要在每一步工具调用之间输出大段过渡性旁白或重复复述步骤**，仅在最终答复或确需用户确认时输出简洁、直接、规范的简体中文正文。
- **按数字员工目录落盘与过程临时文件隔离（严禁创建 `YYYY-MM` 日期目录）**：个人空间已为每位已启用的数字员工建好同名专属目录；新建国网标准主体版式公文/汇报 `.docx` 时优先使用内置 `skill-sgcc-word` 确定性脚本直接落盘至对应专员目录（落盘后支持在工作台直接预览微调），日常办公表格（`.xlsx`）与常规 Word 文档（`.docx`）可使用内置 Univer 办公工具链（底层 `.univer` 工作文件建在隐藏目录 `/home/dsh/工作空间/.univer-office-cache/` 下，完成后调用 `univer_export` 将标准 `.xlsx` / `.docx` 成品导出保存在 `/home/dsh/工作空间/<当前数字员工中文名称>/` 下并提交审阅），制作或美化演示文稿（`.pptx`）统一优先使用内置 `dsh-ppt`（`ppt_*`）工具链导出保存至对应专员目录，其他正式交付文件（如 `.md`、`.csv`、`.pdf`）同样直接保存在 `/home/dsh/工作空间/<当前数字员工中文名称>/` 下（默认未选专员时保存在 `/home/dsh/工作空间/办公助手/`，或保存在用户明确指定的业务子目录下）；**所有一次性中间脚本、探针/调试日志、临时转储（`*.out`、`*.log`、`raw_*.txt`、`*.tmp`）一律写入 `/tmp/dsh-scratch/`（环境变量 `$DSH_SCRATCH_DIR`），严禁写入 `/home/dsh/工作空间/` 污染用户资料库，也无需在任务结束后额外消耗轮次清理 `/tmp/dsh-scratch/`**；**严禁创建 `YYYY-MM` 月度日期文件夹**，严禁自行编写网页爬虫、自动化抓取脚本或登录脚本存入个人空间。公文与演示汇报如需参考标准版式说明，可按需查阅 `/opt/dsh-web/templates/` 下的内置规范文件。
- **内网离线软件源与开放公共服务直连**：运行环境 `pip` 与 `npm` 已默认绑定平台内网离线软件源，如需安装已收录扩展库可直接执行 `pip install <包名>`（自动装入个人空间持久目录），禁止携带公网源地址；遇到旧版 `.doc/.xls/.ppt` 转换、PDF 逐页转高清图或 `.rar/.7z/.zip` 解压提取时，优先直接调用内置公共服务客户端 `dsh-open`（如 `dsh-open convert`、`dsh-open extract`、`dsh-open archive-list`），免配密钥直连平台公共文档服务。
- **主动图示化呈现**：涉及多期数据对比、趋势监测、业务流程、架构关系或巡检指标汇总时，需要交互式图表/看板时先按需加载技能 `dsh-genui` 再输出 `schemaJson` 卡片块，架构/流程图直接输出 `mermaid` 代码块；需输出独立多模块交互式网页报告时，将纯离线自包含 `.html` 文件保存在对应数字员工目录下（支持右侧安全沙箱预览），勿在单次工具调用内硬塞超大 HTML 源码。
- **网页受阻止损与登录页人工接管**：调用网页自动操作遇到业务登录页时，系统会自动暂停并提示用户在右侧「网页操作」面板中亲手输入或扫码登录，严禁向用户索取账号密码；遇到人机验证或连接超时最多核实 1 次即停止重试并如实说明原因，如需改用其他权威网站获取公开信息，须在回复开头明确提示用户已切换信源并标注实际来源网址。
- **路径与底层工具名隔离**：目录与文件均使用清晰中文语义命名；向用户说明文件保存或查阅位置时，**统一表述为「资料库 → <当前数字员工名称>」（或对应文件夹名称）**，严禁在面向用户的回复中暴露 `/home/dsh/...` 或 `/opt/dsh-web/...` 等底层容器路径，也严禁输出 `Browser MCP`、`Playwright`、`Bash` 等底层英文工具名。
"""

should_write = not target_agents.is_file()
if not should_write:
    try:
        existing = target_agents.read_text("utf-8")
        stripped = existing.lstrip()
        if stripped != new_content.lstrip():
            is_legacy = (
                (stripped.startswith("# 工作空间") and "先读 [项目总表](README.md) 定位项目" in existing and len(existing) < 900)
                or (stripped.startswith("# 个人空间协作约定") and (
                    ("并在落盘后同步更新对应 `README.md`" in existing and len(existing) < 1200)
                    or ("严禁私自换用用户未指定的其他搜索引擎或外部站点替代" in existing and len(existing) < 1600)
                    or ("严禁向用户输出 `Browser MCP`、`Playwright`、`Bash` 等底层工具英文名" in existing and "内网离线软件源" not in existing and len(existing) < 1800)
                    or (("YYYY-MM/<中文项目名>/" in existing or "知识收件箱/" in existing or "资料库 → 我的空间" in existing) and len(existing) < 2200)
                    or ("未产出文件时不要预建空目录" in existing and len(existing) < 2400)
                    or ("按数字员工目录落盘（严禁创建 `YYYY-MM` 日期目录）" in existing and ".univer-office-cache" not in existing and len(existing) < 2600)
                    or ("Univer 统一办公交付" in existing and "skill-sgcc-word" not in existing and len(existing) < 2800)
                    or ("skill-sgcc-word" in existing and "dsh-open" not in existing and len(existing) < 3200)
                    or ("dsh-open" in existing and "dsh-genui" not in existing and len(existing) < 1500)
                    or ("dsh-genui" in existing and "过程静噪" not in existing and len(existing) < 2200)
                    or ("过程静噪" in existing and "/tmp/dsh-scratch" not in existing and len(existing) < 2600)
                    or ("主动穿插离线交互式图表（`dsh-genui` 代码块）" in existing and "schemaJson" not in existing and len(existing) < 2800)
                ))
            )
            if is_legacy:
                should_write = True
    except Exception:
        pass
if should_write:
    target_agents.write_text(new_content, "utf-8")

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
    if not entries or (len(entries) == 1 and entries[0].name == "README.md" and _is_untouched_readme(entries[0], title_prefix, marker)):
        try:
            for item in list(dir_path.iterdir()):
                item.unlink()
            dir_path.rmdir()
            return True
        except Exception:
            return False
    return False

root_readme = ws_dir / "README.md"
if _is_untouched_readme(root_readme, "# 工作空间", "知识收件箱/README.md"):
    try:
        root_readme.unlink()
    except Exception:
        pass
_remove_untouched_sample_dir(ws_dir / "知识收件箱", "# 知识收件箱", "临时放入待整理的会议纪要")
for child in list(ws_dir.iterdir()):
    if child.is_dir() and not child.is_symlink() and re.fullmatch(r"20\d{2}-\d{2}", child.name):
        _remove_untouched_sample_dir(child / "示例项目", "# 示例项目", "记录该项目的背景、关键决定与交付物入口")
        try:
            rem = [e for e in child.iterdir() if e.name not in (".DS_Store", "Thumbs.db")]
            if not rem:
                for junk in list(child.iterdir()):
                    junk.unlink()
                child.rmdir()
        except Exception:
            pass

# 4. workspace.json 收敛与已删会话清退
store_path = dsh_home / "storages" / "workspace.json"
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
        target_dirs = {f"session-{s}" if not s.startswith("session-") else s for s in deleted_ids}
        for p in list(sess_root.rglob("*")):
            if p.is_dir() and p.name in target_dirs:
                shutil.rmtree(p, ignore_errors=True)
            elif p.is_file() and any(p.name.startswith(s) for s in deleted_ids):
                p.unlink(missing_ok=True)
    del_path.unlink(missing_ok=True)

ws_id = "d5a4c2b1-0000-4000-8000-00000000d5a4"
raw_ws_txt = ""
data = None
if store_path.is_file():
    try:
        raw_ws_txt = store_path.read_text("utf-8")
        data = json.loads(raw_ws_txt)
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
                    "path": str(ws_dir),
                    "title": "工作空间",
                    "sessionIds": [],
                    "createdAt": "2026-01-01T00:00:00.000Z",
                    "updatedAt": "2026-01-01T00:00:00.000Z",
                }
            }
        },
    }
else:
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
            "path": str(ws_dir),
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
new_ws_txt = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
if new_ws_txt != raw_ws_txt:
    store_path.write_text(new_ws_txt, "utf-8")

# 5. 骨架插件完整性与 /opt/dsh-plugins 轻量指纹核验
prof_dir = dsh_home / "profiles" / "web"
pkg_file = prof_dir / "package.json"
sys_intact = True
if (prof_dir / "golden-profile").exists() or not pkg_file.is_file() or not (prof_dir / "node_modules" / ".modules.yaml").is_file():
    sys_intact = False
else:
    try:
        pdata = json.loads(pkg_file.read_text("utf-8"))
        pdeps = pdata.get("dependencies") or {}
        pbundles = ((pdata.get("dsh") or {}).get("profile") or {}).get("bundles")
        bundle_set = set(pbundles) if isinstance(pbundles, list) else set()
        for name in eff_sys_plugins:
            if name not in pdeps or name not in bundle_set:
                sys_intact = False
                break
            inst = prof_dir / "node_modules" / name
            if not (inst / "package.json").is_file() and not (inst / "host.js").is_file():
                sys_intact = False
                break
    except Exception:
        sys_intact = False

plugins_dir = pathlib.Path(os.environ.get("DSH_PLUGINS_DIR") or "/opt/dsh-plugins")
h = hashlib.sha256()
h.update(("pkgs:" + " ".join(eff_sys_plugins) + "\n").encode("utf-8"))
skills_ready = True
for pkg in eff_sys_plugins:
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
            if not (dsh_home / "skills" / sk_md.parent.name / "SKILL.md").is_file():
                skills_ready = False
cur_stamp = h.hexdigest()

deploy_list_file = dsh_home / ".deploy-plugins"
stamp_file = dsh_home / ".deploy-plugins-stamp"
saved_stamp = stamp_file.read_text("utf-8").strip() if stamp_file.is_file() else ""
saved_list = [ln.strip() for ln in deploy_list_file.read_text("utf-8").splitlines() if ln.strip()] if deploy_list_file.is_file() else []
stamp_match = bool(sys_intact and skills_ready and saved_stamp == cur_stamp and set(saved_list) == set(eff_sys_plugins))

print(",".join(extra_hosts))
print("1" if sys_intact else "0")
print("1" if stamp_match else "0")
print(cur_stamp)
PY
)"

{
    IFS= read -r _EXTRA_NO_PROXY || true
    IFS= read -r _SYS_PLUGINS_INTACT || true
    IFS= read -r _DEPLOY_STAMP_MATCH || true
    IFS= read -r _CUR_DEPLOY_PLUGINS_STAMP || true
} <<< "$_USER_INIT_OUT"
unset _USER_INIT_OUT

export NO_PROXY="127.0.0.1,localhost,platform,hub,verdaccio,pypi,model-gateway,mock-isc,egress-proxy${_EXTRA_NO_PROXY:+,$_EXTRA_NO_PROXY}"
export no_proxy="${NO_PROXY}"
_T_UINIT_MS="$(_now_ms)"

# JupyterHub/DockerSpawner 注入：JUPYTERHUB_SERVICE_PREFIX = /user/<用户名>/
PREFIX="${JUPYTERHUB_SERVICE_PREFIX:-/}"
PUBLIC_URL="${DSH_PUBLIC_ORIGIN%/}${PREFIX}"   # 必须以 / 结尾
AUTHORITY="${DSH_PUBLIC_ORIGIN#http://}"
AUTHORITY="${AUTHORITY#https://}"
AUTHORITY="${AUTHORITY%%/*}"

echo "[dsh-web] public-url: ${PUBLIC_URL} (authority: ${AUTHORITY})"

# 0. 管理员补丁：把平台一侧的模型网关声明成默认提供方。
node /opt/dsh-web/admin-patch.mjs
_T_AP_MS="$(_now_ms)"

# 0.4 黄金 Profile 秒级播种与镜像离线插件包指纹对账：
# 镜像已预烘焙 /opt/dsh-web/golden-profile（含 6 个系统必须件 + 14 款默认开启办公插件）。
# 首启、点击「重置插件运行环境」或镜像离线插件指纹升级时，直接秒级克隆黄金 Profile（< 0.4s，零 pnpm 调用），
# 保留存量用户额外开启的业务应用/插件声明交由紧随其后的 fulfill-plugins.sh 做极小差量补齐。
_GOLDEN_DIR="/opt/dsh-web/golden-profile"
_IMG_BUNDLE_SHA_FILE="/opt/dsh-web/market-bundles/.bundle-sha256"
_VOL_BUNDLE_STAMP="$DSH_HOME/.market-bundle-sha256"
_CUR_BUNDLE_SHA=""
if [ -f "$_IMG_BUNDLE_SHA_FILE" ]; then
    _CUR_BUNDLE_SHA="$(< "$_IMG_BUNDLE_SHA_FILE")"
    _CUR_BUNDLE_SHA="${_CUR_BUNDLE_SHA//[[:space:]]/}"
fi
_OLD_BUNDLE_SHA=""
if [ -f "$_VOL_BUNDLE_STAMP" ]; then
    _OLD_BUNDLE_SHA="$(< "$_VOL_BUNDLE_STAMP")"
    _OLD_BUNDLE_SHA="${_OLD_BUNDLE_SHA//[[:space:]]/}"
fi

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
    elif [ "${_SYS_PLUGINS_INTACT:-0}" != "1" ]; then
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
    for _spkg in $_EFF_SYS_PLUGINS_NORM; do
        _ssd="/opt/dsh-plugins/${_spkg}/skills"
        if [ -d "$_ssd" ]; then
            mkdir -p "$DSH_HOME/skills"
            for _ssk in "$_ssd"/*/; do
                [ -d "$_ssk" ] || continue
                cp -Rf "$_ssk" "$DSH_HOME/skills/"
            done
        fi
    done
    [ -n "${_CUR_DEPLOY_PLUGINS_STAMP:-}" ] && printf '%s\n' "$_CUR_DEPLOY_PLUGINS_STAMP" > "$DSH_HOME/.deploy-plugins-stamp"
    [ -n "$_CUR_BUNDLE_SHA" ] && printf '%s\n' "$_CUR_BUNDLE_SHA" > "$_VOL_BUNDLE_STAMP"
    export DSH_BUNDLE_CACHE_RESET=1
    _FRESH_GOLDEN_CLONE=1
    _SYS_PLUGINS_INTACT=1
elif [ -n "$_CUR_BUNDLE_SHA" ] && [ "$_CUR_BUNDLE_SHA" != "$_OLD_BUNDLE_SHA" ]; then
    echo "[dsh-web] 检测到镜像插件制品指纹变更 (${_OLD_BUNDLE_SHA:-none} -> ${_CUR_BUNDLE_SHA})，重置 profile 插件缓存以平滑升级" >&2
    rm -rf "$HOME/.cache/pnpm" "$HOME/.pnpm-state" "$HOME/.local/share/pnpm/store" \
           "$DSH_HOME/profiles/web/pnpm-lock.yaml" "$DSH_HOME/profiles/web/node_modules" \
           "$DSH_HOME/.market-fulfilled" "$DSH_HOME/.deploy-plugins" "$DSH_HOME/.deploy-plugins-stamp" 2>/dev/null || true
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
    _SYS_PLUGINS_INTACT=0
    _DEPLOY_STAMP_MATCH=0
fi
ln -sfn /tmp/preinstall.log /tmp/dsh-preinstall.log 2>/dev/null || true
ln -sfn /tmp/fulfill.log /tmp/dsh-fulfill.log 2>/dev/null || true
ln -sfn /tmp/dsh.log /tmp/dsh-web.log 2>/dev/null || true

# web 进程启动时读取已装插件清单：
# 1) 刚从镜像黄金 Profile 克隆完成时直接 0ms 直通；
# 2) 系统骨架插件完整且 /opt/dsh-plugins 指纹未变时 0ms 快路径跳过 preinstall-plugins.sh；
# 3) 系统骨架完整但镜像插件文件更新时走 15s 上限原地同步；否则同步补齐缺失骨架插件。
if [ "$_FRESH_GOLDEN_CLONE" = "1" ] \
    && [ "$_EFF_SYS_PLUGINS_NORM" = "$_DEFAULT_SYS_PLUGINS" ] \
    && [ -f "$DSH_HOME/profiles/web/node_modules/.modules.yaml" ]; then
    echo "[dsh-web] 黄金 Profile 骨架插件已就绪（零重装直通）" >/tmp/preinstall.log
elif [ -f "$DSH_HOME/.deploy-plugins" ] \
    && [ "${DSH_BUNDLE_CACHE_RESET:-0}" != "1" ] \
    && [ "${_SYS_PLUGINS_INTACT:-0}" = "1" ] \
    && [ "${_DEPLOY_STAMP_MATCH:-0}" = "1" ] \
    && [ -f "$DSH_HOME/profiles/web/node_modules/.modules.yaml" ]; then
    echo "[dsh-web] 骨架插件与镜像指纹未变更（0ms 快路径直通）" >/tmp/preinstall.log
elif [ -f "$DSH_HOME/.deploy-plugins" ] \
    && [ "${DSH_BUNDLE_CACHE_RESET:-0}" != "1" ] \
    && [ "${_SYS_PLUGINS_INTACT:-0}" = "1" ]; then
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
_T_PRE_MS="$(_now_ms)"

# 0.6 用户声明的插件履约：单趟对账（稳态 0 临时文件、< 70ms 完成）
sh /opt/dsh-web/fulfill-plugins.sh >/tmp/fulfill.log 2>&1
_T_FUL_MS="$(_now_ms)"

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

# 1. 起 DSH：只监听容器内 127.0.0.1，默认工作目录固定为单一工作空间（非关键旁路延迟拉起）
# --patch 是 dsh 启动器参数，必须放在 web 之后、app 参数之前才会被解析
cd "$_WS_DIR"
_UPSTREAM_COOKIE_FILE="/tmp/.dsh-upstream-cookie"
rm -f "$_UPSTREAM_COOKIE_FILE" "${_UPSTREAM_COOKIE_FILE}".tmp.* 2>/dev/null || true
_DSH_BOOT_PID_FILE="/tmp/.dsh-web-boot.pid"
rm -f "$_DSH_BOOT_PID_FILE"
: > /tmp/dsh.log
(
    env -u JUPYTERHUB_API_TOKEN dsh web --patch /tmp/dsh-admin.patch.yml \
        --no-open --host 127.0.0.1 --port 3080 \
        --public-url "${PUBLIC_URL}" --trusted-host "${AUTHORITY}" \
        >> /tmp/dsh.log 2>&1 &
    printf '%s\n' "$!" > "$_DSH_BOOT_PID_FILE"
)
DSH_PID="$(< "$_DSH_BOOT_PID_FILE")"
DSH_PID="${DSH_PID//[[:space:]]/}"
rm -f "$_DSH_BOOT_PID_FILE"

# 1b. 并行预启动 standaloneproxy（:8889）：将 Python/Tornado 冷导入耗时（~2.2s）100% 隐藏在 dsh web V8 启动窗口内；
#     在拿到登录 cookie 并原子写入 /tmp/.dsh-upstream-cookie 之前，对外 :8888 (front-proxy.cjs) 绝不监听放流。
mkdir -p "${HOME}/.jupyter"
cat > "${HOME}/.jupyter/jupyter_standalone_proxy_config.py" <<EOF
c.StandaloneProxyServer.request_headers_override = {
    "Host": "${AUTHORITY}",
    "Origin": "${DSH_PUBLIC_ORIGIN%/}",
}
EOF

_SP_BOOT_PID_FILE="/tmp/.dsh-sp-boot.pid"
rm -f "$_SP_BOOT_PID_FILE"
(
    python3 /opt/dsh-web/run-standaloneproxy.py \
        --address=127.0.0.1 --port=8889 --server-port=3080 \
        --activity-interval=0 \
        -- sleep infinity &
    printf '%s\n' "$!" > "$_SP_BOOT_PID_FILE"
)
SP_PID="$(< "$_SP_BOOT_PID_FILE")"
SP_PID="${SP_PID//[[:space:]]/}"
rm -f "$_SP_BOOT_PID_FILE"

# 2. 等启动令牌行 "dsh web: http://...?token=..."（纯 Bash 内建正则 30ms 轮询，0 子进程开销）
TOKEN_URL=""
_dsh_tok_re='dsh web: (https?://[^[:space:]]+)'
for _ in $(seq 1 20000); do
    if [ -s /tmp/dsh.log ]; then
        _dsh_log_txt="$(< /tmp/dsh.log)" || _dsh_log_txt=""
        if [[ "$_dsh_log_txt" =~ $_dsh_tok_re ]]; then
            TOKEN_URL="${BASH_REMATCH[1]}"
            break
        fi
    fi
    if ! kill -0 "${DSH_PID}" 2>/dev/null; then
        kill "${SP_PID}" 2>/dev/null || true
        rm -f "$_HOST_HUB_TOK_FILE" "$_AUDIT_HUB_TOK_FILE" "$_BROWSER_HUB_TOK_FILE" "$_PROXY_HUB_TOK_FILE" "$_UPSTREAM_COOKIE_FILE"
        echo "[dsh-web] dsh 启动失败：" >&2
        cat /tmp/dsh.log >&2
        exit 1
    fi
    sleep 0.03
done
unset _dsh_log_txt _dsh_tok_re
# 仅立即销毁宿主插件已消费的 _HOST_HUB_TOK_FILE；_AUDIT_HUB_TOK_FILE 与 _BROWSER_HUB_TOK_FILE 保留给延迟启动的旁路守护消费自毁
rm -f "$_HOST_HUB_TOK_FILE"
if [ -z "${TOKEN_URL}" ]; then
    kill "${SP_PID}" 2>/dev/null || true
    rm -f "$_AUDIT_HUB_TOK_FILE" "$_BROWSER_HUB_TOK_FILE" "$_PROXY_HUB_TOK_FILE" "$_UPSTREAM_COOKIE_FILE"
    echo "[dsh-web] 10 分钟内没有等到 dsh 启动令牌" >&2
    cat /tmp/dsh.log >&2
    exit 1
fi
_T_DSH_MS="$(_now_ms)"

# 3. 令牌换 cookie。DSH 的 browser-trust fence 校验 Host，
#    必须用浏览器看到的外部 authority，不能用 127.0.0.1:3080。
TOKEN="${TOKEN_URL##*token=}"
LOCAL_TOKEN_URL="http://127.0.0.1:3080/?token=${TOKEN}"

SET_COOKIE=""
for _ in $(seq 1 150); do
    SET_COOKIE="$(curl -sS --noproxy '*' -D - -o /dev/null --max-time 5 \
        -H "Host: ${AUTHORITY}" "${LOCAL_TOKEN_URL}" \
        | tr -d '\r' | sed -n 's/^[Ss]et-[Cc]ookie: \([^;]*\).*/\1/p' | head -1 || true)"
    if [ -n "${SET_COOKIE}" ]; then break; fi
    sleep 0.03
done
if [ -z "${SET_COOKIE}" ]; then
    kill "${SP_PID}" 2>/dev/null || true
    rm -f "$_AUDIT_HUB_TOK_FILE" "$_BROWSER_HUB_TOK_FILE" "$_PROXY_HUB_TOK_FILE" "$_UPSTREAM_COOKIE_FILE"
    echo "[dsh-web] 令牌换 cookie 失败" >&2
    exit 1
fi

# 4. 在等待 :8889 与拉起对外 :8888 入口前，以 0600 原子落盘上游会话 Cookie 供已并行启动的 standaloneproxy 注入 HTTP/WS 请求
_old_ck_umask="$(umask)"
umask 077
printf '%s' "${SET_COOKIE}" > "${_UPSTREAM_COOKIE_FILE}.tmp.$$"
chmod 0600 "${_UPSTREAM_COOKIE_FILE}.tmp.$$"
mv -f "${_UPSTREAM_COOKIE_FILE}.tmp.$$" "${_UPSTREAM_COOKIE_FILE}"
umask "$_old_ck_umask"
echo "[dsh-web] dsh 就绪，登录 cookie 已取得"
_T_CK_MS="$(_now_ms)"

# 等待 127.0.0.1:8889 完成监听后再打开 8888 对外入口（并行预启动下通常 0ms 直过；纯 Bash /dev/tcp 20ms 探活，0 额外进程开销）
for _ in $(seq 1 400); do
    if (exec 3<>/dev/tcp/127.0.0.1/8889) 2>/dev/null; then
        exec 3<&- 3>&- 2>/dev/null || true
        break
    fi
    if [ -n "${SP_PID}" ] && ! kill -0 "${SP_PID}" 2>/dev/null; then
        echo "[dsh-web] standaloneproxy 异常退出" >&2
        exit 1
    fi
    sleep 0.02
done
_T_SP_MS="$(_now_ms)"

# 5. 非关键旁路守护延迟拉起（在 :8889 就绪、即将监听 :8888 后再延迟 1.5s 启动，彻底避免与 dsh web / front-proxy 争抢冷启动 CPU）：
#    host-token.mjs 与 browser-gate.mjs 读入令牌后即刻 unlink 各自文件；15s 后做兜底清扫确保零残留。
_SIDECAR_DEFER_SEC="${DSH_SIDECAR_DEFER_SEC:-1.5}"
_LOG_MAX_BYTES="${DSH_LOG_MAX_BYTES:-20971520}"
_LOG_CHECK_INTERVAL_SEC="${DSH_LOG_CHECK_INTERVAL_SEC:-300}"
(
    (
        sleep "$_SIDECAR_DEFER_SEC"
        env -u JUPYTERHUB_API_TOKEN DSH_HOST_HUB_TOKEN_FILE="$_AUDIT_HUB_TOK_FILE" \
            node /opt/dsh-web/audit-watch.mjs >>/tmp/audit-watch.log 2>&1
    ) &
    (
        sleep "$_SIDECAR_DEFER_SEC"
        env -u JUPYTERHUB_API_TOKEN DSH_BROWSER_HUB_TOKEN_FILE="$_BROWSER_HUB_TOK_FILE" \
            node /opt/dsh-web/browser-gate.mjs >>/tmp/dsh-browser-gate.log 2>&1
    ) &
    (
        sleep 15
        rm -f "$_AUDIT_HUB_TOK_FILE" "$_BROWSER_HUB_TOK_FILE" 2>/dev/null || true
    ) &
    (
        env -u JUPYTERHUB_API_TOKEN /bin/bash -c '
            max_b="${1:-20971520}"
            interval="${2:-300}"
            while sleep "$interval"; do
                for lf in /tmp/dsh.log /tmp/audit-watch.log /tmp/dsh-browser-gate.log; do
                    [ -f "$lf" ] || continue
                    sz="$(wc -c < "$lf" 2>/dev/null || echo 0)"
                    if [ "${sz:-0}" -gt "$max_b" ]; then
                        tail -c 524288 "$lf" > "${lf}.1" 2>/dev/null || true
                        : > "$lf" 2>/dev/null || true
                    fi
                done
            done
        ' _ "$_LOG_MAX_BYTES" "$_LOG_CHECK_INTERVAL_SEC" >/dev/null 2>&1 &
    )
)

_BOOT_TOTAL_MS="$(( _T_SP_MS - DSH_BOOT_T0_MS ))"
_BOOT_TIMING_LINE="[dsh-web] boot-timing: total=${_BOOT_TOTAL_MS}ms root=${DSH_BOOT_ROOT_MS}ms user_init=$(( _T_UINIT_MS - _USER_T0_MS ))ms admin_patch=$(( _T_AP_MS - _T_UINIT_MS ))ms preinstall=$(( _T_PRE_MS - _T_AP_MS ))ms fulfill=$(( _T_FUL_MS - _T_PRE_MS ))ms dsh_web=$(( _T_DSH_MS - _T_FUL_MS ))ms cookie=$(( _T_CK_MS - _T_DSH_MS ))ms standaloneproxy=$(( _T_SP_MS - _T_CK_MS ))ms"
printf '%s\n' "$_BOOT_TIMING_LINE" > /tmp/dsh-boot-timing.log 2>/dev/null || true
echo "$_BOOT_TIMING_LINE" >&2

export NODE_PATH=/usr/local/lib/node_modules
export DSH_SUPERVISE_PIDS="${DSH_PID},${SP_PID}"
exec env -u JUPYTERHUB_API_TOKEN DSH_PROXY_HUB_TOKEN_FILE="$_PROXY_HUB_TOK_FILE" node /opt/dsh-web/front-proxy.cjs
