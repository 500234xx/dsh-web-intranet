# 用户安装声明履约（docs/adr/0001 & ADR 0006：插件与业务应用类）。跑在应用启动之前——
# 与预装（preinstall-plugins.sh）同水位：插件是 pnpm 大活，放在
# dsh web 的插件 apply 钩子里会把应用就绪拖过 hub 的探测预算。
# 这里先装完再起应用，实例一起来插件就可见；技能/MCP 是秒级小活，
# 留在 dsh-web-market 的 apply 里。
#
# 单趟极速对账（Single-Pass Fast Path）：
#   - 稳态下由单次 Python 进程直连 /api/instance/market 完成文件夹同步、重置口令核验、
#     镜像制品指纹比对、待卸载与待安装/摘要重发差量计算，0 临时文件、0 额外子进程（< 70ms）；
#   - 仅当存在重置、卸载或新增/升版/同版本摘要重发插件时，才调用 dsh plugin CLI 并在单批次落盘摘要。
set -e

: "${DSH_HOME:?}"
: "${DSH_PLATFORM_URL:?}"
: "${JUPYTERHUB_API_TOKEN:?}"

export NPM_CONFIG_STORE_DIR="${NPM_CONFIG_STORE_DIR:-/opt/dsh-web/pnpm-store}"
export npm_config_store_dir="${NPM_CONFIG_STORE_DIR}"
export npm_config_fetch_retries=1
export npm_config_fetch_retry_mintimeout=1000
export npm_config_fetch_retry_maxtimeout=3000

RECORD="$DSH_HOME/.market-fulfilled"
BUNDLE_STAMP="$DSH_HOME/.market-bundle-sha256"
RESET_STAMP="$DSH_HOME/.profile-reset-nonce"
DIGEST_FILE="$DSH_HOME/.market-pkg-digests.json"
GOLDEN_DIR="/opt/dsh-web/golden-profile"
IMAGE_BUNDLE_SHA_FILE="/opt/dsh-web/market-bundles/.bundle-sha256"
PROFILE_PKG="$DSH_HOME/profiles/web/package.json"
rm -rf "$DSH_HOME/profiles/web/"*.lock 2>/dev/null || true
touch "$RECORD"

purge_pnpm_caches() {
    rm -rf "$HOME/.cache/pnpm" "$HOME/.pnpm-state" "$HOME/.local/share/pnpm/store" \
           "${NPM_CONFIG_STORE_DIR}"/*/metadata* "${NPM_CONFIG_STORE_DIR}"/metadata* \
           "$DSH_HOME/profiles/web/pnpm-lock.yaml" \
           "$DSH_HOME/profiles/web/node_modules/.pnpm/lock.yaml" 2>/dev/null || true
}

cleanup_profile_pkg_entry() {
    python3 -c '
import json, pathlib, shutil, sys
pkg_file = pathlib.Path(sys.argv[1])
target = sys.argv[2]
if pkg_file.is_file():
    data = json.loads(pkg_file.read_text("utf-8"))
    changed = False
    deps = data.get("dependencies")
    if isinstance(deps, dict) and target in deps and (
        not str(deps[target]).startswith("file:")
        or ".cache/workshop-bundles/" in str(deps[target])
    ):
        deps.pop(target, None)
        changed = True
    prof = (data.get("dsh") or {}).get("profile")
    if isinstance(prof, dict) and isinstance(prof.get("bundles"), list) and target in prof["bundles"]:
        prof["bundles"] = [b for b in prof["bundles"] if b != target]
        changed = True
    if changed:
        pkg_file.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")
nm_root = pkg_file.parent / "node_modules"
nm_target = nm_root / pathlib.Path(*target.split("/"))
if nm_target.exists() or nm_target.is_symlink():
    if nm_target.is_symlink() or nm_target.is_file():
        nm_target.unlink(missing_ok=True)
    else:
        shutil.rmtree(nm_target, ignore_errors=True)
pnpm_dir = nm_root / ".pnpm"
if pnpm_dir.is_dir():
    pnpm_prefix = target.replace("/", "+") + "@"
    for entry in pnpm_dir.iterdir():
        if entry.name.startswith(pnpm_prefix):
            shutil.rmtree(entry, ignore_errors=True)
' "$PROFILE_PKG" "$1" </dev/null 2>/dev/null || true
}

run_fulfill_plan() {
    python3 -c '
import hashlib, json, os, pathlib, re, shutil, subprocess, sys, urllib.request

dsh_home = pathlib.Path(os.environ["DSH_HOME"])
platform_url = os.environ["DSH_PLATFORM_URL"].rstrip("/")
token = os.environ["JUPYTERHUB_API_TOKEN"]
record_file = dsh_home / ".market-fulfilled"
bundle_stamp = dsh_home / ".market-bundle-sha256"
reset_stamp = dsh_home / ".profile-reset-nonce"
digest_file = dsh_home / ".market-pkg-digests.json"
profile_pkg = dsh_home / "profiles" / "web" / "package.json"
img_sha_file = pathlib.Path("/opt/dsh-web/market-bundles/.bundle-sha256")
bundles_dir = pathlib.Path("/opt/dsh-web/market-bundles")

def fetch_market():
    url = f"{platform_url}/api/instance/market"
    curl_bin = shutil.which("curl")
    sys_curls = {"/usr/bin/curl", "/bin/curl", "/usr/local/bin/curl", "/opt/homebrew/bin/curl"}
    if curl_bin and curl_bin not in sys_curls:
        proc = subprocess.run(
            [curl_bin, "-sS", "-m", "8", "-H", f"Authorization: token {token}", url],
            capture_output=True,
            text=True,
            timeout=9,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        return json.loads(proc.stdout)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, headers={"Authorization": f"token {token}"})
    with opener.open(req, timeout=8) as resp:
        return json.loads(resp.read().decode("utf-8"))

try:
    payload = fetch_market()
    if not isinstance(payload, dict):
        sys.exit(0)
    rows = payload.get("items") or []
except Exception:
    sys.exit(0)

def clean_folder(raw):
    s = re.sub(r"[\x00-\x1f\x7f<>:\"/\\|?*]+", "", str(raw or ""))
    s = re.sub(r"^\.+", "", s)
    return re.sub(r"\s+", " ", s).strip().rstrip(".")

folders = ["个人上传与笔记", "通用助手"]
wanted_specs = []
wanted_names = set()
remote_digests = {}

for r in rows:
    if not isinstance(r, dict):
        continue
    kind = r.get("kind")
    spec = r.get("spec") or {}
    if isinstance(spec, str):
        try:
            spec = json.loads(spec)
        except Exception:
            spec = {}
    if not isinstance(spec, dict):
        spec = {}
    if kind == "plugin":
        name, ver = str(r.get("item") or "").strip(), str(spec.get("version") or "").strip()
        tar_sha = str(spec.get("tarballSha256") or spec.get("sha256") or "").strip().lower()
        if name and ver:
            wanted_specs.append((name, ver))
            wanted_names.add(name)
            if tar_sha:
                remote_digests[name] = tar_sha
        for np_item in (spec.get("nativePresets") or []):
            if isinstance(np_item, dict) and str(np_item.get("presetId") or "").strip():
                np_title = clean_folder(np_item.get("title") or r.get("title") or "")
                if np_title and np_title not in folders:
                    folders.append(np_title)
    elif kind == "preset":
        p = spec.get("preset") if isinstance(spec.get("preset"), dict) else spec
        title = clean_folder((p or {}).get("title") or r.get("title") or "")
        if title and title not in folders:
            folders.append(title)

keep_sys = {"@deepseek-ai/dsh-base", "@deepseek-ai/dsh-web-app"} | set(
    (os.environ.get("DSH_PLUGINS") or "dsh-web-nav dsh-web-library dsh-web-market dsh-web-browser-sidebar dsh-web-entry-menu dsh-web-default-model").split()
)

def is_managed_ws_file_dep(v):
    s = str(v or "")
    return s.startswith("file:") and ".cache/workshop-bundles/" in s

def is_protected_file_dep(v):
    s = str(v or "")
    return s.startswith("file:") and not is_managed_ws_file_dep(s)

ws_cache_dir = dsh_home / ".cache" / "workshop-bundles"
active_ws_files = set()
for ws in (payload.get("workshop") or []):
    if not isinstance(ws, dict) or ws.get("status") == "banned":
        continue
    wcat = str(ws.get("category") or "").strip().lower()
    if wcat not in ("app", "plugin"):
        continue
    wsp = ws.get("spec") if isinstance(ws.get("spec"), dict) else {}
    if wsp.get("has_service") or not wsp.get("tarball_url") or not wsp.get("package_name"):
        continue
    if wcat == "app" and not (wsp.get("has_host_service") or wsp.get("requires_host_boot")):
        continue
    pkg_name = str(wsp.get("package_name") or "").strip()
    pkg_ver = str(wsp.get("version") or "0.1.0").strip()
    tar_sha = str(wsp.get("tarball_sha256") or "").strip().lower()
    if not pkg_name or pkg_name in wanted_names or pkg_name in keep_sys or pkg_name.startswith("@deepseek-ai/"):
        continue
    ws_cache_dir.mkdir(parents=True, exist_ok=True)
    safe_file = re.sub(r"[^a-zA-Z0-9._-]+", "_", pkg_name) + "-" + (tar_sha[:12] or "latest") + ".tgz"
    local_tgz = ws_cache_dir / safe_file
    if not local_tgz.is_file():
        tb_url = str(wsp["tarball_url"])
        if not tb_url.startswith("http"):
            tb_url = f"{platform_url}{tb_url}"
        tmp_tgz = ws_cache_dir / (safe_file + ".tmp")
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            req = urllib.request.Request(tb_url, headers={"Authorization": f"token {token}"})
            with opener.open(req, timeout=20) as resp:
                raw_bytes = resp.read()
            if tar_sha and hashlib.sha256(raw_bytes).hexdigest().lower() != tar_sha:
                raise ValueError(f"sha256 mismatch for {pkg_name}")
            tmp_tgz.write_bytes(raw_bytes)
            tmp_tgz.replace(local_tgz)
        except Exception as exc:
            tmp_tgz.unlink(missing_ok=True)
            print(f"[fulfill-plugins] failed to download personal bundle {pkg_name}: {exc}", file=sys.stderr)
            continue
    active_ws_files.add(safe_file)
    wanted_specs.append((pkg_name, pkg_ver, str(local_tgz)))
    wanted_names.add(pkg_name)
    if tar_sha:
        remote_digests[pkg_name] = tar_sha

if ws_cache_dir.is_dir():
    for old_f in ws_cache_dir.iterdir():
        if old_f.is_file() and old_f.name not in active_ws_files:
            old_f.unlink(missing_ok=True)

custom_dir = dsh_home / "custom-presets"
if custom_dir.is_dir():
    for f in sorted(custom_dir.glob("*.json")):
        try:
            cp = json.loads(f.read_text("utf-8"))
            title = clean_folder(cp.get("title") or "")
            if title and title not in folders:
                folders.append(title)
        except Exception:
            pass

storages_dir = dsh_home / "storages"
storages_dir.mkdir(parents=True, exist_ok=True)
folders_file = storages_dir / "enabled-employee-folders.json"
folders_txt = json.dumps(folders, ensure_ascii=False, indent=2) + "\n"
try:
    if not folders_file.is_file() or folders_file.read_text("utf-8") != folders_txt:
        folders_file.write_text(folders_txt, "utf-8")
except Exception:
    folders_file.write_text(folders_txt, "utf-8")

# 记录历史上出现过的系统/数字员工目录名，供 dsh-web-library 按需清理已退役的 0 文件空系统目录
seen_file = storages_dir / "seen-employee-folders.json"
seen_set = set()
if seen_file.is_file():
    try:
        prev_seen = json.loads(seen_file.read_text("utf-8") or "[]")
        if isinstance(prev_seen, list):
            seen_set.update(clean_folder(x) for x in prev_seen if clean_folder(x))
    except Exception:
        pass
seen_set.update(folders)
seen_txt = json.dumps(sorted(seen_set), ensure_ascii=False, indent=2) + "\n"
try:
    if not seen_file.is_file() or seen_file.read_text("utf-8") != seen_txt:
        seen_file.write_text(seen_txt, "utf-8")
except Exception:
    seen_file.write_text(seen_txt, "utf-8")

# 按需懒创建：启动阶段仅确保工作空间根目录存在，不再预建空的数字员工目录
ws_root = pathlib.Path(os.environ.get("DSH_WORKSPACE_ROOT") or os.path.expanduser("~/工作空间"))
ws_root.mkdir(parents=True, exist_ok=True)

remote_nonce = str(payload.get("profile_reset_nonce") or "").strip()
local_nonce = reset_stamp.read_text("utf-8").strip() if reset_stamp.is_file() else ""
if remote_nonce and remote_nonce != local_nonce:
    print(f"RESET|{remote_nonce}")
    sys.exit(0)

cur_bundle_sha = ""
if img_sha_file.is_file():
    cur_bundle_sha = img_sha_file.read_text("utf-8").strip()
elif bundles_dir.is_dir():
    tgzs = sorted(bundles_dir.glob("*.tgz"))
    if tgzs:
        inner = "".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.as_posix()}\n" for p in tgzs)
        cur_bundle_sha = hashlib.sha256(inner.encode("utf-8")).hexdigest()
saved_bundle_sha = bundle_stamp.read_text("utf-8").strip() if bundle_stamp.is_file() else ""

actions = []
if os.environ.get("DSH_BUNDLE_CACHE_RESET", "0") != "1" and cur_bundle_sha and cur_bundle_sha != saved_bundle_sha:
    actions.append(f"BUNDLE_RESET|{saved_bundle_sha or '\''initial'\''}|{cur_bundle_sha}")
    if profile_pkg.is_file():
        try:
            pdata = json.loads(profile_pkg.read_text("utf-8"))
            pdeps = pdata.get("dependencies")
            kept = {}
            if isinstance(pdeps, dict):
                kept = {k: v for k, v in pdeps.items() if is_protected_file_dep(v)}
                for k in [k for k in list(pdeps.keys()) if k not in kept]:
                    pdeps.pop(k, None)
                    nm_target = profile_pkg.parent / "node_modules" / pathlib.Path(*k.split("/"))
                    if nm_target.is_symlink() or nm_target.is_file():
                        nm_target.unlink(missing_ok=True)
                    elif nm_target.exists():
                        shutil.rmtree(nm_target, ignore_errors=True)
            prof = (pdata.get("dsh") or {}).get("profile")
            if isinstance(prof, dict) and isinstance(prof.get("bundles"), list):
                prof["bundles"] = [b for b in prof["bundles"] if b in keep_sys or b in kept]
            profile_pkg.write_text(json.dumps(pdata, ensure_ascii=False, indent=2) + "\n", "utf-8")
        except Exception:
            pass
    record_file.write_text("", "utf-8")
    digest_file.unlink(missing_ok=True)

pkg_data = {}
if profile_pkg.is_file():
    try:
        pkg_data = json.loads(profile_pkg.read_text("utf-8")) or {}
    except Exception:
        pkg_data = {}
deps = pkg_data.get("dependencies") or {}
bundles = ((pkg_data.get("dsh") or {}).get("profile") or {}).get("bundles") or []
bundle_set = set(bundles) if isinstance(bundles, list) else set()

recorded = set()
if record_file.is_file():
    recorded = {ln.strip() for ln in record_file.read_text("utf-8").splitlines() if ln.strip()}
orig_recorded = set(recorded)

saved_digests = {}
if digest_file.is_file():
    try:
        raw_d = json.loads(digest_file.read_text("utf-8"))
        if isinstance(raw_d, dict):
            saved_digests = dict(raw_d)
    except Exception:
        saved_digests = {}
orig_digests = dict(saved_digests)

cand_set = set(recorded)
for k, v in deps.items():
    if not is_protected_file_dep(v):
        cand_set.add(k)
for b in bundles:
    if isinstance(b, str) and b not in keep_sys and not is_protected_file_dep(deps.get(b, "")):
        cand_set.add(b)

for cname in sorted(cand_set):
    if cname in wanted_names:
        continue
    in_pkg = (cname in deps and not is_protected_file_dep(deps[cname])) or (cname in bundle_set)
    if not in_pkg:
        recorded.discard(cname)
        saved_digests.pop(cname, None)
    else:
        actions.append(f"REMOVE|{cname}")

for entry in wanted_specs:
    if len(entry) == 3:
        name, ver, local_spec = entry
    else:
        name, ver = entry
        local_spec = ""
    raw_have = str(deps.get(name, ""))
    have_ver = "" if raw_have.startswith("file:") else raw_have.lstrip("^~")
    want_sha = remote_digests.get(name, "")
    have_sha = str(saved_digests.get(name) or "").strip().lower()
    digest_mismatch = bool(want_sha and have_sha != want_sha)
    if local_spec:
        if name in bundle_set and not digest_mismatch:
            recorded.add(name)
            continue
        reason = "digest" if (name in bundle_set and digest_mismatch) else "version"
        actions.append(f"ADD_LOCAL|{name}|{local_spec}|{reason}|{want_sha}")
        continue
    if have_ver == ver and not digest_mismatch:
        recorded.add(name)
        continue
    reason = "digest" if (have_ver == ver and digest_mismatch) else "version"
    actions.append(f"ADD|{name}@{ver}|{have_ver or '\''-'\''}|{reason}|{want_sha}")

if recorded != orig_recorded:
    record_file.write_text("\n".join(sorted(recorded)) + ("\n" if recorded else ""), "utf-8")
if saved_digests != orig_digests:
    digest_file.write_text(json.dumps(saved_digests, ensure_ascii=False, indent=2) + "\n", "utf-8")

if cur_bundle_sha and cur_bundle_sha != saved_bundle_sha:
    if not actions:
        bundle_stamp.write_text(cur_bundle_sha + "\n", "utf-8")
    else:
        actions.append(f"STAMP|{cur_bundle_sha}")

for act in actions:
    print(act)
' </dev/null
}

PLAN="$(run_fulfill_plan)"
[ -n "$PLAN" ] || exit 0

case "$PLAN" in
    RESET\|*)
        REMOTE_RESET_NONCE="${PLAN#RESET|}"
        REMOTE_RESET_NONCE="${REMOTE_RESET_NONCE%%
*}"
        echo "[dsh-web] 收到插件运行环境重置指令 (${REMOTE_RESET_NONCE})，恢复镜像黄金 Profile" >&2
        purge_pnpm_caches
        rm -rf "$DSH_HOME/profiles/web" "$DSH_HOME/.reset-golden-profile" "$DIGEST_FILE" 2>/dev/null || true
        if [ -d "$GOLDEN_DIR" ] && [ -f "$GOLDEN_DIR/package.json" ]; then
            mkdir -p "$DSH_HOME/profiles/web"
            _g_dev="$(stat -c '%d' "$GOLDEN_DIR" 2>/dev/null || true)"
            _p_dev="$(stat -c '%d' "$DSH_HOME/profiles/web" 2>/dev/null || true)"
            if [ -n "$_g_dev" ] && [ "$_g_dev" = "$_p_dev" ] && cp -al "$GOLDEN_DIR/." "$DSH_HOME/profiles/web/" 2>/dev/null; then
                :
            else
                rm -rf "$DSH_HOME/profiles/web" 2>/dev/null || true
                mkdir -p "$DSH_HOME/profiles/web"
                cp -a "$GOLDEN_DIR/." "$DSH_HOME/profiles/web/"
            fi
            python3 - "$DSH_HOME" "$GOLDEN_DIR/.golden-meta.json" <<'PY'
import json, pathlib, sys
dsh_home = pathlib.Path(sys.argv[1])
meta_file = pathlib.Path(sys.argv[2])
if meta_file.is_file():
    meta = json.loads(meta_file.read_text("utf-8"))
    sys_list = meta.get("system_plugins") or []
    def_map = meta.get("default_plugins") or {}
    if sys_list:
        (dsh_home / ".deploy-plugins").write_text("\n".join(sys_list) + "\n", "utf-8")
    (dsh_home / ".market-fulfilled").write_text("\n".join(sorted(def_map.keys())) + ("\n" if def_map else ""), "utf-8")
PY
        else
            : > "$RECORD"
        fi
        printf '%s\n' "$REMOTE_RESET_NONCE" > "$RESET_STAMP"
        PLAN="$(run_fulfill_plan)"
        [ -n "$PLAN" ] || exit 0
        ;;
esac

ADD_FAILED=0
HAS_DIGEST_REINSTALL=0
PENDING_BUNDLE_SHA=""
REMOVED_NAMES=""
ADD_LINES=""
ADD_LOCAL_LINES=""

while IFS='|' read -r op a1 a2 a3 a4; do
    [ -n "$op" ] || continue
    case "$op" in
        BUNDLE_RESET)
            echo "[dsh-web] 检测到内置插件制品指纹更新 (${a1} -> ${a2})，清理旧 pnpm 缓存以同步最新插件包" >&2
            purge_pnpm_caches
            ;;
        REMOVE)
            name="$a1"
            [ -n "$name" ] || continue
            echo "[dsh-web] 声明已撤或插件已退役，卸载 ${name}" >&2
            if dsh plugin --profile web remove "$name" </dev/null >/tmp/fulfill-rm.log 2>&1; then
                :
            else
                echo "[dsh-web] CLI 卸载 ${name} 返回非零，执行 profile 清单兜底清理" >&2
                cleanup_profile_pkg_entry "$name"
            fi
            REMOVED_NAMES="${REMOVED_NAMES}${name}
"
            ;;
        ADD)
            if [ "$a3" = "digest" ]; then
                HAS_DIGEST_REINSTALL=1
            fi
            ADD_LINES="${ADD_LINES}${a1}|${a2}|${a3}|${a4}
"
            ;;
        ADD_LOCAL)
            ADD_LOCAL_LINES="${ADD_LOCAL_LINES}${a1}|${a2}|${a3}|${a4}
"
            ;;
        STAMP)
            PENDING_BUNDLE_SHA="$a1"
            ;;
    esac
done <<EOF
$PLAN
EOF

ADDED_OK_LINES=""
if [ -n "$ADD_LINES" ]; then
    if [ "$HAS_DIGEST_REINSTALL" -eq 1 ]; then
        purge_pnpm_caches
        while IFS='|' read -r spec have_ver reason _; do
            [ -n "$spec" ] || continue
            [ "$reason" = "digest" ] || continue
            name="${spec%@*}"
            echo "[dsh-web] 检测到同版本制品摘要更新 (${spec})，卸载旧缓存包并重装最新制品" >&2
            dsh plugin --profile web remove "$name" </dev/null >/tmp/fulfill-rm.log 2>&1 || true
            cleanup_profile_pkg_entry "$name"
        done <<EOF
$ADD_LINES
EOF
    fi

    BATCH_SPECS=""
    while IFS='|' read -r spec have_ver reason _; do
        [ -n "$spec" ] || continue
        name="${spec%@*}"
        if [ "$reason" = "digest" ]; then
            :
        elif [ -n "$have_ver" ] && [ "$have_ver" != "-" ]; then
            echo "[dsh-web] 声明履约升级 ${name} ${have_ver} → ${spec}" >&2
        else
            echo "[dsh-web] 声明履约安装 ${spec}" >&2
        fi
        BATCH_SPECS="${BATCH_SPECS:+$BATCH_SPECS }${spec}"
    done <<EOF
$ADD_LINES
EOF

    # shellcheck disable=SC2086
    if [ -n "$BATCH_SPECS" ] && dsh plugin --profile web add -w $BATCH_SPECS </dev/null >/tmp/fulfill-add.log 2>&1; then
        while IFS='|' read -r spec _ _ want_sha; do
            [ -n "$spec" ] || continue
            name="${spec%@*}"
            ADDED_OK_LINES="${ADDED_OK_LINES}${name}|${want_sha}
"
        done <<EOF
$ADD_LINES
EOF
    else
        if grep -qE "ERR_PNPM_TARBALL_INTEGRITY|ERR_PNPM_OUTDATED_LOCKFILE|ERR_PNPM_LOCKFILE" /tmp/fulfill-add.log 2>/dev/null; then
            echo "[dsh-web] 检测到批量安装缓存完整性冲突，清理 pnpm 缓存后逐项重试" >&2
            purge_pnpm_caches
        fi
        while IFS='|' read -r spec _ _ want_sha; do
            [ -n "$spec" ] || continue
            name="${spec%@*}"
            if dsh plugin --profile web add -w "$spec" </dev/null >/tmp/fulfill-add.log 2>&1; then
                ADDED_OK_LINES="${ADDED_OK_LINES}${name}|${want_sha}
"
            else
                ADD_FAILED=1
                echo "[dsh-web] 声明履约 ${spec} 失败（跳过，下次启动重试）" >&2
            fi
        done <<EOF
$ADD_LINES
EOF
    fi
fi

if [ -n "$ADD_LOCAL_LINES" ]; then
    while IFS='|' read -r local_name local_tgz local_reason local_sha; do
        [ -n "$local_name" ] && [ -f "$local_tgz" ] || continue
        if [ "$local_reason" = "digest" ]; then
            dsh plugin --profile web remove "$local_name" </dev/null >/tmp/fulfill-rm.log 2>&1 || true
            cleanup_profile_pkg_entry "$local_name"
        fi
        echo "[dsh-web] 私有履约安装个人扩展包 ${local_name}" >&2
        if dsh plugin --profile web add -w "$local_tgz" </dev/null >/tmp/fulfill-add.log 2>&1; then
            ADDED_OK_LINES="${ADDED_OK_LINES}${local_name}|${local_sha}
"
        else
            ADD_FAILED=1
            echo "[dsh-web] 个人扩展包 ${local_name} 安装失败（跳过）" >&2
        fi
    done <<EOF
$ADD_LOCAL_LINES
EOF
fi

if [ -n "$REMOVED_NAMES" ] || [ -n "$ADDED_OK_LINES" ]; then
    REMOVED_IN="$REMOVED_NAMES" ADDED_IN="$ADDED_OK_LINES" python3 -c '
import json, os, pathlib, sys
rec_path = pathlib.Path(sys.argv[1])
dig_path = pathlib.Path(sys.argv[2])
removed = {ln.strip() for ln in os.environ.get("REMOVED_IN", "").splitlines() if ln.strip()}
added_raw = [ln for ln in os.environ.get("ADDED_IN", "").splitlines() if "|" in ln]

rec = set()
if rec_path.is_file():
    rec = {ln.strip() for ln in rec_path.read_text("utf-8").splitlines() if ln.strip()}
saved = {}
if dig_path.is_file():
    try:
        d = json.loads(dig_path.read_text("utf-8"))
        if isinstance(d, dict):
            saved = d
    except Exception:
        saved = {}

for rm_pkg in removed:
    rec.discard(rm_pkg)
    saved.pop(rm_pkg, None)

for ln in added_raw:
    pkg_name, sha = ln.split("|", 1)
    pkg_name, sha = pkg_name.strip(), sha.strip().lower()
    if pkg_name:
        rec.add(pkg_name)
        if sha:
            saved[pkg_name] = sha

rec_path.write_text("\n".join(sorted(rec)) + ("\n" if rec else ""), "utf-8")
if saved or dig_path.is_file():
    dig_path.write_text(json.dumps(saved, ensure_ascii=False, indent=2) + "\n", "utf-8")
' "$RECORD" "$DIGEST_FILE" </dev/null
fi

if [ "$ADD_FAILED" -eq 0 ] && [ -n "$PENDING_BUNDLE_SHA" ]; then
    printf '%s\n' "$PENDING_BUNDLE_SHA" > "$BUNDLE_STAMP"
fi
