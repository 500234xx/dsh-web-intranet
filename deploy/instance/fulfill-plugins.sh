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
RESET_NONCE_FILE="$(mktemp)"
REMOTE_DIGESTS_FILE="$(mktemp)"
OK_FLAG="$(mktemp)"
rm -f "$OK_FLAG"
if curl -sS -m 8 -H "Authorization: token ${JUPYTERHUB_API_TOKEN}" \
    "${DSH_PLATFORM_URL}/api/instance/market" > "${LIST}.raw" 2>/dev/null; then
    python3 -c '
import json, os, pathlib, re, sys
try:
    payload = json.load(open(sys.argv[1], encoding="utf-8"))
    rows = payload.get("items") or []
except Exception:
    sys.exit(1)

pathlib.Path(sys.argv[2]).write_text(str(payload.get("profile_reset_nonce") or "").strip(), "utf-8")

def clean_folder(raw):
    s = re.sub(r"[\x00-\x1f\x7f<>:\"/\\|?*]+", "", str(raw or ""))
    s = re.sub(r"^\.+", "", s)
    s = re.sub(r"\s+", " ", s).strip().rstrip(".")
    return s

folders = ["个人上传与笔记", "通用助手"]
remote_digests = {}
for r in rows:
    kind = r.get("kind")
    if kind == "plugin":
        spec = r.get("spec") or {}
        if isinstance(spec, str):
            try:
                spec = json.loads(spec)
            except Exception:
                spec = {}
        name, ver = r.get("item"), spec.get("version")
        tar_sha = str(spec.get("tarballSha256") or spec.get("sha256") or "").strip().lower()
        if name and ver:
            print(f"{name}@{ver}")
            if tar_sha:
                remote_digests[str(name)] = tar_sha
        for np_item in (spec.get("nativePresets") or []):
            if isinstance(np_item, dict) and str(np_item.get("presetId") or "").strip():
                np_title = clean_folder(np_item.get("title") or r.get("title") or "")
                if np_title and np_title not in folders:
                    folders.append(np_title)
    elif kind == "preset":
        spec = r.get("spec") or {}
        if isinstance(spec, str):
            try:
                spec = json.loads(spec)
            except Exception:
                spec = {}
        p = spec.get("preset") if isinstance(spec.get("preset"), dict) else spec
        title = clean_folder((p or {}).get("title") or r.get("title") or "")
        if title and title not in folders:
            folders.append(title)

pathlib.Path(sys.argv[3]).write_text(json.dumps(remote_digests, ensure_ascii=False), "utf-8")

dsh_home = pathlib.Path(os.environ.get("DSH_HOME") or "/home/dsh/.dsh")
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
(storages_dir / "enabled-employee-folders.json").write_text(
    json.dumps(folders, ensure_ascii=False, indent=2) + "\n", "utf-8"
)
ws_root = pathlib.Path(os.environ.get("DSH_WORKSPACE_ROOT") or os.path.expanduser("~/工作空间"))
ws_root.mkdir(parents=True, exist_ok=True)
real_ws = ws_root.resolve()
for name in folders:
    cand = (real_ws / name).resolve()
    if cand.parent == real_ws and not cand.is_symlink():
        cand.mkdir(parents=True, exist_ok=True)
' "${LIST}.raw" "$RESET_NONCE_FILE" "$REMOTE_DIGESTS_FILE" > "$LIST" && touch "$OK_FLAG"
fi
rm -f "${LIST}.raw"

[ -f "$OK_FLAG" ] || { rm -f "$LIST" "$RESET_NONCE_FILE" "$REMOTE_DIGESTS_FILE" "$OK_FLAG"; exit 0; }

REMOTE_RESET_NONCE="$(cat "$RESET_NONCE_FILE" 2>/dev/null || true)"
rm -f "$RESET_NONCE_FILE"
LOCAL_RESET_NONCE=""
if [ -f "$RESET_STAMP" ]; then
    LOCAL_RESET_NONCE="$(tr -d '[:space:]' < "$RESET_STAMP" 2>/dev/null || true)"
fi
if [ -n "$REMOTE_RESET_NONCE" ] && [ "$REMOTE_RESET_NONCE" != "$LOCAL_RESET_NONCE" ]; then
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
fi

# 0. 若单独手动调用 fulfill-plugins.sh（未经 start.sh 0.4 预清理）且镜像离线插件包指纹已变更，
#    清理存量卷内的旧 pnpm 缓存与非 file: 依赖映射，确保拉取最新制品且零完整性冲突。
if [ "${DSH_BUNDLE_CACHE_RESET:-0}" != "1" ] && [ -n "$CURRENT_BUNDLE_SHA" ] && [ "$CURRENT_BUNDLE_SHA" != "$SAVED_BUNDLE_SHA" ]; then
    echo "[dsh-web] 检测到内置插件制品指纹更新 (${SAVED_BUNDLE_SHA:-initial} -> ${CURRENT_BUNDLE_SHA})，清理旧 pnpm 缓存以同步最新插件包" >&2
    purge_pnpm_caches
    python3 -c '
import json, os, pathlib, shutil, sys
pkg_file = pathlib.Path(sys.argv[1])
keep_sys = {"@deepseek-ai/dsh-base", "@deepseek-ai/dsh-web-app"} | set((os.environ.get("DSH_PLUGINS") or "dsh-web-nav dsh-web-library dsh-web-market dsh-web-browser-sidebar dsh-web-entry-menu dsh-web-default-model").split())
if pkg_file.is_file():
    data = json.loads(pkg_file.read_text("utf-8"))
    deps = data.get("dependencies")
    kept = {}
    if isinstance(deps, dict):
        kept = {k: v for k, v in deps.items() if str(v).startswith("file:")}
        removed = [k for k in list(deps.keys()) if k not in kept]
        for k in removed:
            deps.pop(k, None)
            nm_target = pkg_file.parent / "node_modules" / pathlib.Path(*k.split("/"))
            if nm_target.is_symlink() or nm_target.is_file():
                nm_target.unlink(missing_ok=True)
            elif nm_target.exists():
                shutil.rmtree(nm_target, ignore_errors=True)
    prof = (data.get("dsh") or {}).get("profile")
    if isinstance(prof, dict) and isinstance(prof.get("bundles"), list):
        prof["bundles"] = [b for b in prof["bundles"] if b in keep_sys or b in kept]
    pkg_file.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")
' "$PROFILE_PKG" 2>/dev/null || true
    : > "$RECORD"
    rm -f "$DIGEST_FILE" 2>/dev/null || true
fi

# ① 先卸：汇总 .market-fulfilled、profile dependencies 与 dsh.profile.bundles 里所有非系统预装插件，
#    凡不在当前本人声明清单里的一律先行卸载并清理残留引用。
CANDIDATES="$(mktemp)"
python3 -c '
import json, os, sys
rec_path, pkg_path = sys.argv[1], sys.argv[2]
keep_sys = {"@deepseek-ai/dsh-base", "@deepseek-ai/dsh-web-app"} | set((os.environ.get("DSH_PLUGINS") or "dsh-web-nav dsh-web-library dsh-web-market dsh-web-browser-sidebar dsh-web-entry-menu dsh-web-default-model").split())
seen = set()
if os.path.isfile(rec_path):
    for line in open(rec_path, encoding="utf-8"):
        s = line.strip()
        if s:
            seen.add(s)
if os.path.isfile(pkg_path):
    try:
        data = json.load(open(pkg_path, encoding="utf-8"))
        deps = data.get("dependencies") or {}
        for k, v in deps.items():
            if not str(v).startswith("file:"):
                seen.add(k)
        bundles = ((data.get("dsh") or {}).get("profile") or {}).get("bundles") or []
        for b in bundles:
            if isinstance(b, str) and b not in keep_sys and not str(deps.get(b, "")).startswith("file:"):
                seen.add(b)
    except Exception:
        pass
for name in sorted(seen):
    print(name)
' "$RECORD" "$PROFILE_PKG" > "$CANDIDATES"

drop_saved_digest() {
    [ -f "$DIGEST_FILE" ] || return 0
    python3 -c '
import json, pathlib, sys
p, key = pathlib.Path(sys.argv[1]), sys.argv[2]
try:
    d = json.loads(p.read_text("utf-8"))
except Exception:
    d = {}
if isinstance(d, dict) and key in d:
    d.pop(key, None)
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", "utf-8")
' "$DIGEST_FILE" "$1" 2>/dev/null || true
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
    if isinstance(deps, dict) and target in deps and not str(deps[target]).startswith("file:"):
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
' "$PROFILE_PKG" "$1" 2>/dev/null || true
}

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
data = json.load(open(p, encoding="utf-8"))
deps = data.get("dependencies") or {}
bundles = ((data.get("dsh") or {}).get("profile") or {}).get("bundles") or []
if (target in deps and not str(deps[target]).startswith("file:")) or target in bundles:
    print("1")
' "$PROFILE_PKG" "$name" 2>/dev/null || true)"
    if [ "$in_pkg" != "1" ]; then
        grep -vxF "$name" "$RECORD" > "$RECORD.tmp" || true
        mv "$RECORD.tmp" "$RECORD"
        drop_saved_digest "$name"
        continue
    fi
    echo "[dsh-web] 声明已撤或插件已退役，卸载 ${name}" >&2
    if dsh plugin --profile web remove "$name" >/tmp/fulfill-rm.log 2>&1; then
        grep -vxF "$name" "$RECORD" > "$RECORD.tmp" || true
        mv "$RECORD.tmp" "$RECORD"
    else
        echo "[dsh-web] CLI 卸载 ${name} 返回非零，执行 profile 清单兜底清理" >&2
        cleanup_profile_pkg_entry "$name"
        grep -vxF "$name" "$RECORD" > "$RECORD.tmp" || true
        mv "$RECORD.tmp" "$RECORD"
    fi
    drop_saved_digest "$name"
done < "$CANDIDATES"

# ② 再装：单次比对 profile 版本与制品 SHA-256 摘要找出全部缺失、升版或同版本重发的插件，
#    优先单次批量调用 dsh plugin add -w 合并解析与安装，批量报错时自动清缓存并逐包降级重试。
ADD_FAILED=0
TO_ADD_FILE="$(mktemp)"
python3 - "$LIST" "$PROFILE_PKG" "$RECORD" "$REMOTE_DIGESTS_FILE" "$DIGEST_FILE" > "$TO_ADD_FILE" <<'PY'
import json, pathlib, sys

list_file = pathlib.Path(sys.argv[1])
pkg_file = pathlib.Path(sys.argv[2])
rec_file = pathlib.Path(sys.argv[3])
remote_digests_file = pathlib.Path(sys.argv[4])
saved_digests_file = pathlib.Path(sys.argv[5])

deps = {}
if pkg_file.is_file():
    try:
        deps = (json.loads(pkg_file.read_text("utf-8")).get("dependencies")) or {}
    except Exception:
        deps = {}

remote_digests = {}
if remote_digests_file.is_file():
    try:
        remote_digests = json.loads(remote_digests_file.read_text("utf-8")) or {}
    except Exception:
        remote_digests = {}

saved_digests = {}
if saved_digests_file.is_file():
    try:
        saved_digests = json.loads(saved_digests_file.read_text("utf-8")) or {}
    except Exception:
        saved_digests = {}

recorded = set()
if rec_file.is_file():
    recorded = {ln.strip() for ln in rec_file.read_text("utf-8").splitlines() if ln.strip()}
rec_changed = False

for raw in list_file.read_text("utf-8").splitlines():
    spec = raw.strip()
    if not spec or "@" not in spec[1:]:
        continue
    at_idx = spec.rfind("@")
    name, ver = spec[:at_idx], spec[at_idx + 1 :]
    raw_have = str(deps.get(name, ""))
    have_ver = "" if raw_have.startswith("file:") else raw_have.lstrip("^~")
    want_sha = str(remote_digests.get(name) or "").strip().lower()
    have_sha = str(saved_digests.get(name) or "").strip().lower()
    digest_mismatch = bool(want_sha and have_sha != want_sha)
    if have_ver == ver and not digest_mismatch:
        if name not in recorded:
            recorded.add(name)
            rec_changed = True
        continue
    reason = "digest" if (have_ver == ver and digest_mismatch) else "version"
    print(f"{spec}\t{have_ver}\t{reason}\t{want_sha}")

if rec_changed:
    rec_file.write_text("\n".join(sorted(recorded)) + ("\n" if recorded else ""), "utf-8")
PY

if [ -s "$TO_ADD_FILE" ]; then
    _TAB="$(printf '\t')"
    HAS_DIGEST_REINSTALL=0
    while IFS="$_TAB" read -r spec have_ver reason _; do
        [ -n "$spec" ] || continue
        if [ "$reason" = "digest" ]; then
            HAS_DIGEST_REINSTALL=1
            break
        fi
    done < "$TO_ADD_FILE"

    if [ "$HAS_DIGEST_REINSTALL" -eq 1 ]; then
        purge_pnpm_caches
        while IFS="$_TAB" read -r spec have_ver reason _; do
            [ -n "$spec" ] || continue
            [ "$reason" = "digest" ] || continue
            name="${spec%@*}"
            echo "[dsh-web] 检测到同版本制品摘要更新 (${spec})，卸载旧缓存包并重装最新制品" >&2
            dsh plugin --profile web remove "$name" >/tmp/fulfill-rm.log 2>&1 || true
            cleanup_profile_pkg_entry "$name"
        done < "$TO_ADD_FILE"
    fi

    BATCH_SPECS=""
    while IFS="$_TAB" read -r spec have_ver reason _; do
        [ -n "$spec" ] || continue
        name="${spec%@*}"
        if [ "$reason" = "digest" ]; then
            :
        elif [ -n "$have_ver" ]; then
            echo "[dsh-web] 声明履约升级 ${name} ${have_ver} → ${spec}" >&2
        else
            echo "[dsh-web] 声明履约安装 ${spec}" >&2
        fi
        BATCH_SPECS="${BATCH_SPECS:+$BATCH_SPECS }${spec}"
    done < "$TO_ADD_FILE"

    ADDED_OK_FILE="$(mktemp)"
    # shellcheck disable=SC2086
    if [ -n "$BATCH_SPECS" ] && dsh plugin --profile web add -w $BATCH_SPECS >/tmp/fulfill-add.log 2>&1; then
        while IFS="$_TAB" read -r spec _ _ want_sha; do
            [ -n "$spec" ] || continue
            name="${spec%@*}"
            grep -qxF "$name" "$RECORD" || echo "$name" >> "$RECORD"
            printf '%s\t%s\n' "$name" "$want_sha" >> "$ADDED_OK_FILE"
        done < "$TO_ADD_FILE"
    else
        if grep -qE "ERR_PNPM_TARBALL_INTEGRITY|ERR_PNPM_OUTDATED_LOCKFILE|ERR_PNPM_LOCKFILE" /tmp/fulfill-add.log 2>/dev/null; then
            echo "[dsh-web] 检测到批量安装缓存完整性冲突，清理 pnpm 缓存后逐项重试" >&2
            purge_pnpm_caches
        fi
        while IFS="$_TAB" read -r spec _ _ want_sha; do
            [ -n "$spec" ] || continue
            name="${spec%@*}"
            if dsh plugin --profile web add -w "$spec" >/tmp/fulfill-add.log 2>&1; then
                grep -qxF "$name" "$RECORD" || echo "$name" >> "$RECORD"
                printf '%s\t%s\n' "$name" "$want_sha" >> "$ADDED_OK_FILE"
            else
                ADD_FAILED=1
                echo "[dsh-web] 声明履约 ${spec} 失败（跳过，下次启动重试）" >&2
            fi
        done < "$TO_ADD_FILE"
    fi

    if [ -s "$ADDED_OK_FILE" ]; then
        python3 - "$DIGEST_FILE" "$ADDED_OK_FILE" <<'PY'
import json, pathlib, sys
digest_path, ok_path = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
saved = {}
if digest_path.is_file():
    try:
        saved = json.loads(digest_path.read_text("utf-8")) or {}
    except Exception:
        saved = {}
if not isinstance(saved, dict):
    saved = {}
changed = False
for ln in ok_path.read_text("utf-8").splitlines():
    if "\t" not in ln:
        continue
    pkg_name, sha = ln.split("\t", 1)
    pkg_name, sha = pkg_name.strip(), sha.strip().lower()
    if pkg_name and sha and saved.get(pkg_name) != sha:
        saved[pkg_name] = sha
        changed = True
if changed:
    digest_path.write_text(json.dumps(saved, ensure_ascii=False, indent=2) + "\n", "utf-8")
PY
    fi
    rm -f "$ADDED_OK_FILE"
fi
rm -f "$TO_ADD_FILE"

if [ "$ADD_FAILED" -eq 0 ] && [ -n "$CURRENT_BUNDLE_SHA" ]; then
    printf '%s\n' "$CURRENT_BUNDLE_SHA" > "$BUNDLE_STAMP"
fi

rm -f "$LIST" "$OK_FLAG" "$CANDIDATES" "$REMOTE_DIGESTS_FILE"
