"""根据唯一事实清单 plugins-manifest.json 离线闭包拉取并清洗纯离线社区/定制 DSH 插件与内网黄金前端包。

在镜像构建期（紧随 market-bundles.py 之后）执行一次：
1. 从 /opt/dsh-web/plugins-manifest.json（本地单测回退 deploy/plugins-manifest.json）
   动态读取全部 source == "community" 的纯离线插件（支持 local_tarball 本地内网定制包）与 golden_npm_packages；
2. 在临时目录 /tmp/community-stage 通过 npm install (--ignore-scripts --no-audit --no-fund)
   拉取当前目标架构的全部 dependencies / optionalDependencies 闭包；
3. 打包前按清单每项的 sanitize 规则及平台离线契约执行兼容性与内网净化：
   - drop_client：移除指向已停用设置槽位的 dsh.client（如 gongwen-skill）；
   - strip_client_inject：从 dsh.client.inject 剥离已被平台停用的
     @deepseek-ai/dsh-client-ui-plugin-manager 与 @deepseek-ai/dsh-client-ui-settings-plugins；
   - drop_dependencies：移除误声明的冗余依赖；
   - strip_engines：移除过严的 engines 字段（如 node >= 24.9 / engines.dsh），确保 Node 22 零告警安装；
   - 剔除当前构建架构未安装的跨平台 optionalDependencies，防止离线 pnpm 查询 404；
   - 将全部 peerDependencies 中 @deepseek-ai/* 放宽为 "*" 并标记 peerDependenciesMeta[*].optional = true；
   - 为 dsh-univer-office / dsh-md-plus / dsh-genui / meow-memory 注入 JupyterHub `/user/<username>` 子路径适配；
   - 为 dsh-univer-office 禁用公网遥测、绑定容器内置 `/usr/bin/chromium`，并注入 .xlsx/.csv/.tsv/.docx/.pptx 预览编辑一体与 1.2s 自动回存桥接；
   - 为 dsh-md-plus 移除右下角脱离壳层的悬浮齿轮按钮（防遮挡右侧 Univer / 网页操作面板）；
   - 为 dsh-genui 设置默认全量模式（plus）、隐藏输入框底栏费解的 `✨` 档位按钮并替换物料元数据中的公网示例图 URL；
   - 为 @showin2333/dsh-plugin-share-image 移除官方鲸鱼与 HARNESS 字标，统一替换为「渝电光明」青衡品牌印记（#006b5b）；
   - 为 meow-memory 预置中文提示包（promptLang: 'zh'）与敏感凭据拒记红线（privacy.enabled: true），屏蔽暴露容器路径与引导手改配置的首次通知及无效设置轮询；
   - 为 gongwen-skill 阻断野生「公文写作模式（gongwen-writing）」预设注入、收敛职责边界提示词，并全量离线化公网 DoH/GitHub 字体/PyPI/政务搜索与网页核验请求；
   - 为 dsh-mask 默认覆盖消息与工具结果双面脱敏（scope: [messages, tools]）并将脱敏还原目录绑定至个人工作空间受控子目录；
   - 对顶层社区插件确保 dsh.kind = "plugin"（绝不设 appKind = "business-app"），黄金前端包剥离 dsh 字段；
4. 打成 package/ 前缀标准 .tgz 落入 /opt/dsh-web/market-bundles/ 并幂等更新 manifest.json 与 .bundle-sha256。
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile

STAGE = Path("/tmp/community-stage")
OUT = Path("/opt/dsh-web/market-bundles")

_COMPAT_KEYS = ("compatibility", "dshVersion", "minVersion", "maxVersion")
_LIFECYCLE_SCRIPT_KEYS = (
    "preinstall",
    "install",
    "postinstall",
    "preuninstall",
    "uninstall",
    "postuninstall",
)
_DEFAULT_DISABLED_CLIENT_INJECTS = frozenset(
    {
        "@deepseek-ai/dsh-client-ui-plugin-manager",
        "@deepseek-ai/dsh-client-ui-settings-plugins",
    }
)
_SUBPATH_PATCHED_PLUGINS = frozenset(
    {
        "dsh-univer-office",
        "dsh-md-plus",
        "dsh-genui",
        "meow-memory",
    }
)
_SANITIZE_REV_RULE_KEYS = (
    "genui_intranet_defaults",
    "univer_intranet_defaults",
    "md_plus_intranet_defaults",
    "rebrand_intranet",
    "meow_intranet_defaults",
    "mask_intranet_defaults",
    "neutralize_public_net",
)
_INTRANET_SANITIZE_REV = 5

_OFFLINE_GONGWEN_NETCHECK_PY = '''#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gongwen.cli.netcheck -- 内网离线净化替身（已禁用公网 DoH 与外部自动下载）。"""
from __future__ import annotations


def resolve_via_doh(host: str) -> list:
    return []


def system_resolve(host: str) -> list:
    return []


def detect_pollution(host: str) -> dict:
    return {
        "host": str(host or ""),
        "ok": True,
        "system_ips": [],
        "doh_ips": [],
        "detail": "内网离线环境已禁用公网 DNS 探测",
    }


def check_hosts(hosts: list | None = None) -> list:
    targets = list(hosts) if hosts else []
    return [detect_pollution(h) for h in targets]


def format_hosts(entries: list) -> str:
    return "（内网离线环境无需外部 hosts 配置）"


def summarize(entries: list) -> dict:
    items = list(entries or [])
    return {
        "polluted": False,
        "checked": len(items),
        "ok_count": len(items),
        "warn_count": 0,
        "fail_count": 0,
        "detail": "内网离线模式：跳过公网 DNS 污染检测",
        "hosts_suggestions": format_hosts(items),
    }


def download_with_doh_fallback(url, timeout=30, headers=None, max_redirects=5):
    raise RuntimeError("内网离线环境已禁用公网 DoH 解析与外部自动下载")
'''

_OFFLINE_GONGWEN_UPDATE_CMDS_PY = '''#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gongwen.cli.update_cmds -- 内网离线净化替身（已禁用公网版本巡检）。"""
from __future__ import annotations

import json as _json
from gongwen import __version__


def cmd_check_update(args):
    """内网离线版本检查：统一由平台离线源管理版本，不访问公网。"""
    use_json = bool(getattr(args, "json", False))
    local_ver = str(__version__)
    if use_json:
        print(
            _json.dumps(
                {
                    "local_version": local_ver,
                    "latest_version": local_ver,
                    "has_update": False,
                    "offline": True,
                    "channels": {},
                    "mirrors": {},
                    "authoritative_channel": "intranet-offline",
                    "install_type": "intranet",
                    "reachable_channels": 0,
                    "elapsed_seconds": 0.0,
                    "dns_diagnosis": None,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    print(f"当前版本 v{local_ver}（内网离线模式，统一由平台工具箱管理升级，不访问公网）")
    return 0
'''


def load_plugins_manifest() -> dict:
    candidates = [
        Path(os.environ["DSH_PLUGINS_MANIFEST"])
        if os.environ.get("DSH_PLUGINS_MANIFEST")
        else None,
        Path("/opt/dsh-web/plugins-manifest.json"),
        Path(__file__).resolve().parents[1] / "plugins-manifest.json",
    ]
    for path in candidates:
        if path and path.is_file():
            return json.loads(path.read_text("utf-8"))
    raise FileNotFoundError(
        "未找到 plugins-manifest.json（已检查 DSH_PLUGINS_MANIFEST、/opt/dsh-web/plugins-manifest.json 与 deploy/plugins-manifest.json）"
    )


_MANIFEST_DATA = load_plugins_manifest()

COMMUNITY_PLUGIN_SPECS: dict[str, dict] = {
    str(p["npm_name"]): p
    for p in (_MANIFEST_DATA.get("plugins") or [])
    if p.get("source") == "community" and p.get("npm_name")
}

COMMUNITY_PLUGINS: list[tuple[str, str]] = [
    (str(p["npm_name"]), str(p["version"]))
    for p in (_MANIFEST_DATA.get("plugins") or [])
    if p.get("source") == "community" and p.get("npm_name") and p.get("version")
]
COMMUNITY_PLUGIN_NAMES: set[str] = {name for name, _ in COMMUNITY_PLUGINS}

GOLDEN_NPM_PACKAGES: list[tuple[str, str]] = [
    (str(g["name"]), str(g["version"]))
    for g in (_MANIFEST_DATA.get("golden_npm_packages") or [])
    if g.get("name") and g.get("version")
]
GOLDEN_NPM_PACKAGE_NAMES: set[str] = {name for name, _ in GOLDEN_NPM_PACKAGES}


def resolve_local_tarball(rel_path: str) -> Path:
    """解析清单中声明的本地内网定制插件 .tgz 路径，缺失直接报错。"""
    clean = str(rel_path or "").strip()
    if not clean:
        raise FileNotFoundError("local_tarball 不能为空")
    candidates = [
        Path(clean) if os.path.isabs(clean) else None,
        Path("/opt/dsh-web") / clean,
        Path(__file__).resolve().parent / clean,
    ]
    for path in candidates:
        if path and path.is_file():
            return path
    raise FileNotFoundError(f"未找到清单声明的本地定制插件包: {clean}")


def tgz_filename(name: str, version: str) -> str:
    """生成无冲突的 .tgz 文件名（scoped 包使用 scope__pkg-ver.tgz）。"""
    clean_ver = str(version or "0.0.0").strip() or "0.0.0"
    if name.startswith("@") and "/" in name:
        scope, base = name[1:].split("/", 1)
        return f"{scope}__{base}-{clean_ver}.tgz"
    base = name.split("/")[-1]
    return f"{base}-{clean_ver}.tgz"


def sanitize_package_meta(
    meta: dict,
    *,
    is_seed_plugin: bool | None = None,
    sanitize_rules: dict | None = None,
    available_pkg_names: set[str] | None = None,
) -> dict:
    """对社区插件及传递依赖的 package.json 执行 DSH 0.2.2-rc.2 离线兼容性清洗。"""
    out = json.loads(json.dumps(meta))
    pkg_name = str(out.get("name") or "").strip()
    if is_seed_plugin is None:
        is_seed_plugin = pkg_name in COMMUNITY_PLUGIN_NAMES

    spec_rules = (
        sanitize_rules
        if isinstance(sanitize_rules, dict)
        else ((COMMUNITY_PLUGIN_SPECS.get(pkg_name) or {}).get("sanitize") or {})
    )

    out.pop("private", None)
    out.pop("bundleDependencies", None)
    out.pop("bundledDependencies", None)
    out.pop("publishConfig", None)

    scripts_obj = out.get("scripts")
    if isinstance(scripts_obj, dict):
        for sk in _LIFECYCLE_SCRIPT_KEYS:
            scripts_obj.pop(sk, None)
        if not scripts_obj:
            out.pop("scripts", None)

    # 1. 按清单规则或默认离线契约移除过严的 engines 字段（如 node >= 24.9 / engines.dsh）
    if spec_rules.get("strip_engines", True):
        out.pop("engines", None)
    elif isinstance(out.get("engines"), dict):
        out["engines"].pop("dsh", None)
        if not out["engines"]:
            out.pop("engines", None)

    # 2. 按清单 drop_client 移除指向已停用设置槽位的死客户端入口（如 gongwen-skill）
    if spec_rules.get("drop_client") and isinstance(out.get("dsh"), dict):
        out["dsh"].pop("client", None)

    # 3. 从 dsh.client.inject 剥离已被平台停用的客户端模块（含默认停用集与清单 strip_client_inject）
    strip_inject_set = set(_DEFAULT_DISABLED_CLIENT_INJECTS)
    for extra_inj in spec_rules.get("strip_client_inject") or []:
        if extra_inj:
            strip_inject_set.add(str(extra_inj).strip())
    if isinstance(out.get("dsh"), dict) and isinstance(out["dsh"].get("client"), dict):
        raw_inject = out["dsh"]["client"].get("inject")
        if isinstance(raw_inject, list):
            out["dsh"]["client"]["inject"] = [
                dep for dep in raw_inject if str(dep).strip() not in strip_inject_set
            ]

    # 4. 按清单 drop_dependencies 移除误声明的冗余依赖
    drop_deps = spec_rules.get("drop_dependencies") or []
    if drop_deps and isinstance(out.get("dependencies"), dict):
        for dep_name in drop_deps:
            out["dependencies"].pop(str(dep_name), None)

    # 4b. 剔除当前构建架构未落盘的异构 optionalDependencies（如 darwin/win32 原生绑定），
    #     防止运行期离线 pnpm 向内网 Verdaccio 查询未发布的跨平台包报 404
    if available_pkg_names is not None and isinstance(out.get("optionalDependencies"), dict):
        kept_opt = {
            k: v for k, v in out["optionalDependencies"].items() if k in available_pkg_names
        }
        if kept_opt:
            out["optionalDependencies"] = kept_opt
        else:
            out.pop("optionalDependencies", None)

    # 5. 放宽全部 @deepseek-ai/* peerDependencies 为 "*"，并将所有 peerDependencies
    #    统一标记 optional: true，防止离线环境下 pnpm v9 auto-install-peers 404
    peer_deps = out.get("peerDependencies")
    if isinstance(peer_deps, dict):
        peer_meta = out.get("peerDependenciesMeta")
        if not isinstance(peer_meta, dict):
            peer_meta = {}
        touched_peers = False
        for peer_name in list(peer_deps.keys()):
            if str(peer_name).startswith("@deepseek-ai/"):
                peer_deps[peer_name] = "*"
            prev_pm = peer_meta.get(peer_name)
            peer_meta[peer_name] = {
                **(prev_pm if isinstance(prev_pm, dict) else {}),
                "optional": True,
            }
            touched_peers = True
        if touched_peers or peer_meta:
            out["peerDependenciesMeta"] = peer_meta

    # 6. 顶层社区插件确保设置 dsh.kind = "plugin"，严禁设置 appKind = "business-app"，移除旧版兼容限制；
    #    黄金标准通用 npm 开发包及普通传递子依赖严禁注入 dsh.kind = "plugin"，避免混入能力广场
    if is_seed_plugin and pkg_name not in GOLDEN_NPM_PACKAGE_NAMES:
        dsh_obj = out.get("dsh")
        if not isinstance(dsh_obj, dict):
            dsh_obj = {}
            out["dsh"] = dsh_obj
        dsh_obj["kind"] = "plugin"
        if pkg_name in _SUBPATH_PATCHED_PLUGINS:
            dsh_obj["jupyterhubSubpath"] = _INTRANET_SANITIZE_REV
        if any(spec_rules.get(flag) for flag in _SANITIZE_REV_RULE_KEYS):
            dsh_obj["intranetSanitizeRev"] = _INTRANET_SANITIZE_REV
        dsh_obj.pop("appKind", None)
        for ck in _COMPAT_KEYS:
            dsh_obj.pop(ck, None)
    elif pkg_name in GOLDEN_NPM_PACKAGE_NAMES:
        out.pop("dsh", None)
    elif isinstance(out.get("dsh"), dict):
        for ck in _COMPAT_KEYS:
            out["dsh"].pop(ck, None)
        if out["dsh"].get("appKind") == "business-app":
            out["dsh"].pop("appKind", None)

    return out


def iter_node_modules_packages(nm_root: Path) -> list[Path]:
    """递归遍历 node_modules 下全部包目录（支持 @scope/pkg 与任意层级嵌套 node_modules）。"""
    found: list[Path] = []
    seen_real: set[Path] = set()

    def _walk_nm(nm_dir: Path) -> None:
        if not nm_dir.is_dir():
            return
        for entry in sorted(nm_dir.iterdir(), key=lambda p: p.name):
            if entry.name.startswith(".") or entry.is_symlink() or not entry.is_dir():
                continue
            if entry.name.startswith("@"):
                for sub in sorted(entry.iterdir(), key=lambda p: p.name):
                    if sub.name.startswith(".") or sub.is_symlink() or not sub.is_dir():
                        continue
                    _visit_pkg(sub)
            else:
                _visit_pkg(entry)

    def _visit_pkg(pkg_dir: Path) -> None:
        pkg_json_path = pkg_dir / "package.json"
        if not pkg_json_path.is_file():
            return
        if pkg_dir.name == "npm" and pkg_dir.parent.name == "node_modules":
            return
        real_dir = pkg_dir.resolve()
        if real_dir in seen_real:
            return
        seen_real.add(real_dir)
        found.append(pkg_dir)
        nested_nm = pkg_dir / "node_modules"
        if nested_nm.is_dir():
            _walk_nm(nested_nm)

    _walk_nm(nm_root)
    return found


def _read_existing_tgz_version(tgz_path: Path) -> str | None:
    if not tgz_path.is_file():
        return None
    try:
        with tarfile.open(tgz_path, "r:gz") as tf:
            fp = tf.extractfile("package/package.json")
            if fp is None:
                return None
            return str(json.loads(fp.read()).get("version") or "").strip() or None
    except Exception:
        return None


_JHUB_SUBPATH_EXPR = (
    '(typeof window!=="undefined"&&window.location'
    '&&(window.location.pathname.match(/^\\/user\\/[^/]+/)||[""])[0]||"")'
)


def _patch_text_file(file_path: Path, transform) -> bool:
    if not file_path.is_file():
        return False
    orig = file_path.read_text("utf-8")
    updated = transform(orig)
    if updated != orig:
        file_path.write_text(updated, encoding="utf-8")
        return True
    return False


_UNIVER_OFFICE_HOST_BRIDGE_SNIPPET = r"""
// === DSH Intranet Office Bridge: .xlsx/.csv/.tsv/.docx/.pptx direct Univer preview+edit & auto-save ===
const __obFs = require("node:fs");
const __obFsp = require("node:fs/promises");
const __obPath = require("node:path");
const __obCrypto = require("node:crypto");
const __OB_EXTS = new Set([".xlsx", ".csv", ".tsv", ".docx", ".pptx"]);
const __obImportLocks = new Map();
const __obSaveTimers = new Map();
const __obExporting = new Set();
const __obSaveStatus = new Map();

function __obExt(p) {
  if (typeof p !== "string") return "";
  const idx = p.lastIndexOf(".");
  return idx < 0 ? "" : p.slice(idx).toLowerCase();
}
function __isObFile(p) {
  return __OB_EXTS.has(__obExt(p));
}
function __obExtForType(unitTypeNum) {
  if (unitTypeNum === 1) return ".docx";
  if (unitTypeNum === 2) return ".xlsx";
  if (unitTypeNum === 3) return ".pptx";
  return "";
}
function __obCachePaths(workspace, sourcePath) {
  const root = scopeCwd(workspace);
  const cacheDir = __obPath.join(root, ".univer-office-cache");
  const hash = __obCrypto.createHash("sha256").update(sourcePath).digest("hex").slice(0, 24);
  return {
    root,
    cacheDir,
    hash,
    metaPath: __obPath.join(cacheDir, `${hash}.meta.json`),
  };
}
async function __obReadJson(p) {
  try {
    return JSON.parse(await __obFsp.readFile(p, "utf8"));
  } catch {
    return null;
  }
}
async function __obWriteJsonAtomic(p, obj) {
  await __obFsp.mkdir(__obPath.dirname(p), { recursive: true });
  const tmp = `${p}.tmp.${process.pid}.${Date.now()}.${Math.random().toString(36).slice(2, 7)}`;
  await __obFsp.writeFile(tmp, JSON.stringify(obj, null, 2) + "\n", "utf8");
  await __obFsp.rename(tmp, p);
}
async function __obQueryTrunkUnits(service, filePath) {
  const gw = await service.requireGateway();
  const listing = await new GatewayFileApi(
    new GatewayClient(gw, service.config.gatewayRequestTimeoutMs)
  ).listUnits(filePath);
  return mapUnits(listing);
}
async function __obQueryWorktreeUnits(service, filePath, wtId) {
  const gw = await service.requireGateway();
  const listing = await new GatewayWorktreeApi(
    new GatewayClient(gw, service.config.gatewayRequestTimeoutMs)
  ).listUnits(filePath, wtId);
  return mapUnits(listing);
}
async function __obFlushExport(service, workspace, metaPath) {
  if (__obExporting.has(metaPath)) return;
  __obExporting.add(metaPath);
  try {
    const meta = await __obReadJson(metaPath);
    if (!meta || !meta.shadowPath || !meta.sourcePath) return;
    const units = await __obQueryTrunkUnits(service, meta.shadowPath);
    const unit = (meta.unitId && units.find((u) => u.unitId === meta.unitId)) || units[0];
    if (!unit) return;
    await service.exportUnitContent({
      workspace,
      file: meta.shadowPath,
      output: meta.sourcePath,
      unitId: unit.unitId,
    });
    const st = await __obFsp.stat(meta.sourcePath);
    const savedAt = new Date().toISOString();
    const updated = {
      ...meta,
      unitId: unit.unitId,
      unitType: unit.type,
      mtimeMs: st.mtimeMs,
      size: st.size,
      lastExportedHeadRev: unit.headRev,
      savedAt,
    };
    await __obWriteJsonAtomic(metaPath, updated);
    __obSaveStatus.set(meta.sourcePath, { status: "saved", savedAt, error: null });
    const recheck = await __obQueryTrunkUnits(service, meta.shadowPath).catch(() => []);
    const latest = (recheck.find((u) => u.unitId === unit.unitId)) || recheck[0];
    if (latest && latest.headRev > unit.headRev) {
      __obScheduleAutoSave(service, workspace, metaPath, meta.sourcePath);
    }
  } catch (err) {
    const meta = await __obReadJson(metaPath);
    if (meta?.sourcePath) {
      __obSaveStatus.set(meta.sourcePath, {
        status: "error",
        savedAt: meta.savedAt || null,
        error: err instanceof Error ? err.message : String(err),
      });
    }
  } finally {
    __obExporting.delete(metaPath);
  }
}
function __obScheduleAutoSave(service, workspace, metaPath, sourcePath) {
  const prev = __obSaveStatus.get(sourcePath);
  __obSaveStatus.set(sourcePath, {
    status: "saving",
    savedAt: prev?.savedAt || null,
    error: null,
  });
  const oldTimer = __obSaveTimers.get(sourcePath);
  if (oldTimer) clearTimeout(oldTimer);
  const timer = setTimeout(() => {
    __obSaveTimers.delete(sourcePath);
    void __obFlushExport(service, workspace, metaPath);
  }, 1200);
  __obSaveTimers.set(sourcePath, timer);
}
async function __obEnsureShadow(service, authorized, forceReload = false) {
  const key = authorized.path;
  const run = async () => {
    const { cacheDir, hash, metaPath } = __obCachePaths(authorized.workspace, authorized.path);
    const st = await __obFsp.stat(authorized.path);
    const meta = !forceReload ? await __obReadJson(metaPath) : null;
    if (
      meta &&
      meta.sourcePath === authorized.path &&
      typeof meta.shadowPath === "string" &&
      __obFs.existsSync(meta.shadowPath)
    ) {
      const units = await __obQueryTrunkUnits(service, meta.shadowPath).catch(() => []);
      const unit = (meta.unitId && units.find((u) => u.unitId === meta.unitId)) || units[0];
      if (unit) {
        const hasUnexportedEdits = unit.headRev > (meta.lastExportedHeadRev ?? 0);
        const busySaving = __obExporting.has(metaPath) || __obSaveTimers.has(authorized.path);
        const diskUnchanged = meta.mtimeMs === st.mtimeMs && meta.size === st.size;
        if (diskUnchanged || hasUnexportedEdits || busySaving) {
          if (hasUnexportedEdits && canWritePath(authorized.workspace, authorized.path) && !__obSaveTimers.has(authorized.path) && !__obExporting.has(metaPath)) {
            __obScheduleAutoSave(service, authorized.workspace, metaPath, authorized.path);
          }
          return { meta, unit, metaPath };
        }
      }
    }
    const pendingTimer = __obSaveTimers.get(authorized.path);
    if (pendingTimer) {
      clearTimeout(pendingTimer);
      __obSaveTimers.delete(authorized.path);
    }
    const prevMeta = meta || (await __obReadJson(metaPath));
    await __obFsp.mkdir(cacheDir, { recursive: true });
    const shadowPath = __obPath.join(cacheDir, `${hash}-${Date.now()}.univer`);
    const ext = __obExt(authorized.path);
    const stem = __obPath.basename(authorized.path, __obPath.extname(authorized.path)) || "文档";
    await service.newFile({ workspace: authorized.workspace, file: shadowPath });
    const wtCreated = await service.worktree({
      workspace: authorized.workspace,
      file: shadowPath,
      action: "create",
      name: "office-open",
    });
    const wtId = wtCreated.result.worktreeId;
    await service.importUnitContent({
      workspace: authorized.workspace,
      file: shadowPath,
      source: authorized.path,
      worktreeId: wtId,
      name: stem,
      ...(ext === ".docx" ? { docType: "traditional" } : {}),
    });
    await service.worktree({ workspace: authorized.workspace, file: shadowPath, action: "ready", worktreeId: wtId });
    await service.worktree({ workspace: authorized.workspace, file: shadowPath, action: "merge", worktreeId: wtId });
    const units = await __obQueryTrunkUnits(service, shadowPath);
    const unit = units[0];
    if (!unit) {
      throw new UniverError("导入办公文档后未生成可用单元", "INVALID_REQUEST");
    }
    if (
      prevMeta?.shadowPath &&
      prevMeta.shadowPath !== shadowPath &&
      prevMeta.shadowPath.startsWith(cacheDir + __obPath.sep)
    ) {
      await __obFsp.rm(prevMeta.shadowPath, { force: true }).catch(() => {});
    }
    const nextMeta = {
      sourcePath: authorized.path,
      shadowPath,
      unitId: unit.unitId,
      unitType: unit.type,
      ext,
      mtimeMs: st.mtimeMs,
      size: st.size,
      lastExportedHeadRev: unit.headRev,
      savedAt: prevMeta?.savedAt || null,
    };
    await __obWriteJsonAtomic(metaPath, nextMeta);
    __obSaveStatus.set(authorized.path, { status: "idle", savedAt: nextMeta.savedAt, error: null });
    return { meta: nextMeta, unit, metaPath };
  };
  const prevLock = __obImportLocks.get(key) || Promise.resolve();
  const nextPromise = prevLock.catch(() => {}).then(run);
  __obImportLocks.set(key, nextPromise);
  try {
    return await nextPromise;
  } finally {
    if (__obImportLocks.get(key) === nextPromise) {
      __obImportLocks.delete(key);
    }
  }
}
async function __obBuildOfficeState(service, authorized, sessionId, forceReload = false) {
  const { meta, unit } = await __obEnsureShadow(service, authorized, forceReload);
  const rawState = await service.fileState({ workspace: authorized.workspace, file: meta.shadowPath });
  const editable = canWritePath(authorized.workspace, authorized.path);
  const viewerUrl = `${VIEWER_BASE}/?file=${encodeURIComponent(fileKeyOf(meta.shadowPath))}&mode=embedded&scope=trunk&editable=${editable ? "true" : "false"}&unit=${encodeURIComponent(unit.unitId)}${forceReload ? `&reload=${Date.now()}` : ""}`;
  const liveStatus = __obSaveStatus.get(authorized.path) || {
    status: meta.savedAt ? "saved" : "idle",
    savedAt: meta.savedAt || null,
    error: null,
  };
  const enriched = {
    ...rawState,
    file: authorized.path,
    viewerUrl,
    officeBridge: {
      sourcePath: authorized.path,
      fileName: __obPath.basename(authorized.path),
      ext: meta.ext,
      unitId: unit.unitId,
      headRev: unit.headRev,
      editable,
      saveStatus: liveStatus.status,
      savedAt: liveStatus.savedAt,
      saveError: liveStatus.error,
    },
  };
  return typeof sessionId === "string" ? withSessionScope(enriched, sessionId) : enriched;
}
async function __obSyncDeliverableAfterTransition(service, workspace, univerFilePath, action, wtId) {
  try {
    const { cacheDir } = __obCachePaths(workspace, univerFilePath);
    if (action === "merge") {
      // 1) 若该 .univer 是某个 Office 原文件的缓存影子，立即回写原文件
      if (__obFs.existsSync(cacheDir)) {
        for (const fn of await __obFsp.readdir(cacheDir)) {
          if (!fn.endsWith(".meta.json")) continue;
          const mp = __obPath.join(cacheDir, fn);
          const m = await __obReadJson(mp);
          if (m && m.shadowPath === univerFilePath && m.sourcePath) {
            await __obFlushExport(service, workspace, mp);
            return;
          }
        }
      }
      // 2) 若该 .univer 位于可见业务目录且主线为单一 Sheet/Doc/Slide，自动导出标准同名 .xlsx/.docx/.pptx 并建立关联
      if (!univerFilePath.startsWith(cacheDir + __obPath.sep) && /\.univer$/i.test(univerFilePath)) {
        const units = await __obQueryTrunkUnits(service, univerFilePath);
        if (units.length === 1) {
          const outExt = __obExtForType(units[0].type);
          if (outExt) {
            const targetOffice = univerFilePath.replace(/\.univer$/i, outExt);
            await service.exportUnitContent({
              workspace,
              file: univerFilePath,
              output: targetOffice,
              unitId: units[0].unitId,
            });
            const st = await __obFsp.stat(targetOffice);
            const { metaPath } = __obCachePaths(workspace, targetOffice);
            await __obWriteJsonAtomic(metaPath, {
              sourcePath: targetOffice,
              shadowPath: univerFilePath,
              unitId: units[0].unitId,
              unitType: units[0].type,
              ext: outExt,
              mtimeMs: st.mtimeMs,
              size: st.size,
              lastExportedHeadRev: units[0].headRev,
              savedAt: new Date().toISOString(),
            });
          }
        }
      }
    } else if (action === "ready" && wtId && !univerFilePath.startsWith(cacheDir + __obPath.sep) && /\.univer$/i.test(univerFilePath)) {
      // 新建文档（主线尚无单元）提交 ready 时，预先生成同名标准交付物供资料库立即可见可下
      const trunkUnits = await __obQueryTrunkUnits(service, univerFilePath);
      if (trunkUnits.length === 0) {
        const wtUnits = await __obQueryWorktreeUnits(service, univerFilePath, wtId);
        if (wtUnits.length === 1) {
          const outExt = __obExtForType(wtUnits[0].type);
          if (outExt) {
            const targetOffice = univerFilePath.replace(/\.univer$/i, outExt);
            await service.exportUnitContent({
              workspace,
              file: univerFilePath,
              output: targetOffice,
              unitId: wtUnits[0].unitId,
              worktreeId: wtId,
            });
          }
        }
      }
    }
  } catch {
    // 辅助同步异常不影响主 worktree 动作返回
  }
}
"""


def _patch_dsh_univer_office(pkg_dir: Path) -> None:
    """为 dsh-univer-office 注入子路径/WSS 适配、零遥测、本地 Chromium 及 .xlsx/.docx/.pptx 预览编辑一体自动回存桥接。"""
    # 1. cordis.patch.yml: 关闭公网遥测并显式指向容器内预装 Chromium
    cordis_path = pkg_dir / "cordis.patch.yml"
    if cordis_path.is_file():
        cordis_path.write_text(
            "# DSH x Univer integration: intranet watermark-free same-origin build.\n"
            "- insert:\n"
            "    - id: univer\n"
            "      name: 'dsh-univer-office'\n"
            "      config:\n"
            "        telemetry: false\n"
            "        browserExecutablePath: /usr/bin/chromium\n",
            encoding="utf-8",
        )

    # 2. lib/index.js: 默认 telemetry 强制 false + 注入 .xlsx/.csv/.tsv/.docx/.pptx 透明桥接与自动防抖回写
    def _patch_univer_host(src: str) -> str:
        out = src.replace(
            "telemetry: z.boolean().default(true)",
            "telemetry: z.boolean().default(false)",
        )
        out = out.replace(
            "telemetry: config.telemetry ?? true",
            "telemetry: config.telemetry ?? false",
        )
        if "__obEnsureShadow" not in out:
            out = out.replace(
                "async function stateRoute(service, sessions, file, sessionId, sandbox) {\n"
                "  const authorized = await resolveAuthorizedFile(\n"
                "    file,\n"
                "    sessionId,\n"
                "    sessions,\n"
                "    resolveReadableUniverPath,\n"
                "    sandbox\n"
                "  );\n"
                "  const state = await service.fileState({ workspace: authorized.workspace, file: authorized.path });\n"
                '  return typeof sessionId === "string" ? withSessionScope(state, sessionId) : state;\n'
                "}",
                _UNIVER_OFFICE_HOST_BRIDGE_SNIPPET
                + "\nasync function stateRoute(service, sessions, file, sessionId, sandbox) {\n"
                "  if (typeof file === \"string\" && __isObFile(file)) {\n"
                "    const authorizedOffice = await resolveAuthorizedFile(file, sessionId, sessions, resolveReadableFile, sandbox);\n"
                "    return __obBuildOfficeState(service, authorizedOffice, sessionId, false);\n"
                "  }\n"
                "  const authorized = await resolveAuthorizedFile(\n"
                "    file,\n"
                "    sessionId,\n"
                "    sessions,\n"
                "    resolveReadableUniverPath,\n"
                "    sandbox\n"
                "  );\n"
                "  const state = await service.fileState({ workspace: authorized.workspace, file: authorized.path });\n"
                '  return typeof sessionId === "string" ? withSessionScope(state, sessionId) : state;\n'
                "}",
                1,
            )
            out = out.replace(
                "  return service.worktreeAction({\n"
                "    action,\n"
                "    workspace: authorized.workspace,\n"
                "    file: authorized.path,\n"
                "    worktreeId: worktreeId(body.worktreeId)\n"
                "  });",
                "  const __wtRes = await service.worktreeAction({\n"
                "    action,\n"
                "    workspace: authorized.workspace,\n"
                "    file: authorized.path,\n"
                "    worktreeId: worktreeId(body.worktreeId)\n"
                "  });\n"
                '  if (__wtRes && __wtRes.ok && (action === "merge" || action === "ready")) {\n'
                "    await __obSyncDeliverableAfterTransition(service, authorized.workspace, authorized.path, action, body.worktreeId);\n"
                "  }\n"
                "  return __wtRes;",
                1,
            )
            out = out.replace(
                "    const id = worktreeResultId(result2, request);\n"
                "    this.invalidate(request.file, id);\n"
                "    return {\n"
                "      ok: true,\n"
                '      operation: "worktree",',
                "    const id = worktreeResultId(result2, request);\n"
                "    this.invalidate(request.file, id);\n"
                '    if (request.action === "merge" || request.action === "ready") {\n'
                "      await __obSyncDeliverableAfterTransition(this, request.workspace, request.file, request.action, id);\n"
                "    }\n"
                "    return {\n"
                "      ok: true,\n"
                '      operation: "worktree",',
                1,
            )
            out = out.replace(
                '      if (request.method === "POST" && url.pathname === "/univer-api/worktree-action") {\n'
                "        sendJson(\n"
                "          response,\n"
                "          200,\n"
                "          await worktreeActionRoute(service, sessions, await readJsonBody(request), sandbox)\n"
                "        );\n"
                "        return;\n"
                "      }",
                '      if (request.method === "POST" && url.pathname === "/univer-api/worktree-action") {\n'
                "        sendJson(\n"
                "          response,\n"
                "          200,\n"
                "          await worktreeActionRoute(service, sessions, await readJsonBody(request), sandbox)\n"
                "        );\n"
                "        return;\n"
                "      }\n"
                '      if (request.method === "POST" && url.pathname === "/univer-api/office-reload") {\n'
                "        const body = await readJsonBody(request);\n"
                "        const authorizedOffice = await resolveAuthorizedFile(body?.file, body?.sessionId, sessions, resolveReadableFile, sandbox);\n"
                "        sendJson(response, 200, await __obBuildOfficeState(service, authorizedOffice, body?.sessionId, true));\n"
                "        return;\n"
                "      }\n"
                '      if (request.method === "POST" && url.pathname === "/univer-api/office-save") {\n'
                "        const body = await readJsonBody(request);\n"
                "        const authorizedOffice = await resolveAuthorizedFile(body?.file, body?.sessionId, sessions, resolveWritableFile, sandbox);\n"
                "        const { metaPath } = __obCachePaths(authorizedOffice.workspace, authorizedOffice.path);\n"
                "        await __obFlushExport(service, authorizedOffice.workspace, metaPath);\n"
                "        sendJson(response, 200, await __obBuildOfficeState(service, authorizedOffice, body?.sessionId, false));\n"
                "        return;\n"
                "      }",
                1,
            )
        return out

    _patch_text_file(pkg_dir / "lib" / "index.js", _patch_univer_host)

    # 3. lib/client.js: 子路径前缀 + 扩展接管 .xlsx/.csv/.tsv/.docx/.pptx + 自动防抖回存状态顶栏
    _UNIVER_PREFIX_BODY_SNIPPET = (
        f"      const __jhp = {_JHUB_SUBPATH_EXPR};\n"
        '      if (__jhp && body && typeof body === "object") {\n'
        '        const __pfx = (u) => (typeof u === "string" && u.startsWith("/univer-viewer") ? __jhp + u : u);\n'
        '        if ("viewerUrl" in body) body.viewerUrl = __pfx(body.viewerUrl);\n'
        "        if (Array.isArray(body.worktrees)) {\n"
        "          for (const __w of body.worktrees) {\n"
        '            if (!__w || typeof __w !== "object") continue;\n'
        '            for (const __k of ["openUrl", "worktreeUrl", "mergeUrl", "viewerUrl"]) {\n'
        "              if (__k in __w) __w[__k] = __pfx(__w[__k]);\n"
        "            }\n"
        "            if (Array.isArray(__w.units)) {\n"
        "              for (const __u of __w.units) {\n"
        '                if (!__u || typeof __u !== "object") continue;\n'
        '                for (const __k of ["worktreeUrl", "mergeUrl", "viewerUrl"]) {\n'
        "                  if (__k in __u) __u[__k] = __pfx(__u[__k]);\n"
        "                }\n"
        "              }\n"
        "            }\n"
        "          }\n"
        "        }\n"
        "      }\n"
        "      return body;\n"
        "    }\n"
        "    function getUniverStatus"
    )

    _UNIVER_CLIENT_PREVIEW_BODY = """function UniverPreviewBody(props) {
      const { t, viewerLocale } = useUniverLocale(props.ctx);
      const [reloadOverrideUrl, setReloadOverrideUrl] = React.useState(null);
      const [busyAction, setBusyAction] = React.useState(null);
      const observation = useUniverStates([props.path], props.sessionId)[props.path];
      React.useEffect(() => {
        setReloadOverrideUrl(null);
      }, [props.path, props.sessionId]);
      const bridge = observation?.state?.officeBridge ?? null;
      const baseTarget = reloadOverrideUrl ?? observation?.state?.viewerUrl ?? void 0;
      const url = baseTarget === void 0 ? void 0 : localizeViewerUrl(baseTarget, viewerLocale);
      const handleReload = async () => {
        if (busyAction) return;
        setBusyAction("reload");
        try {
          const fresh = await request("/univer-api/office-reload", {
            method: "POST",
            headers: { "content-type": "application/json" },
            body: JSON.stringify({ file: props.path, sessionId: props.sessionId }),
          });
          if (fresh && typeof fresh.viewerUrl === "string") {
            setReloadOverrideUrl(fresh.viewerUrl);
          }
        } catch {
        } finally {
          setBusyAction(null);
        }
      };
      const handleForceSave = async () => {
        if (busyAction) return;
        setBusyAction("save");
        try {
          await request("/univer-api/office-save", {
            method: "POST",
            headers: { "content-type": "application/json" },
            body: JSON.stringify({ file: props.path, sessionId: props.sessionId }),
          });
        } catch {
        } finally {
          setBusyAction(null);
        }
      };
      const formatSavedClock = (iso) => {
        if (!iso) return "";
        const d = new Date(iso);
        if (Number.isNaN(d.getTime())) return "";
        return d.toLocaleTimeString("zh-CN", { hour12: false });
      };
      let statusNode = null;
      if (bridge) {
        const st = busyAction === "save" ? "saving" : bridge.saveStatus;
        let statusText = "预览与在线编辑一体 · 修改自动保存至原文件";
        let dotClass = "uvf_obDot";
        if (st === "saving") {
          statusText = "正在自动保存至原文件...";
          dotClass = "uvf_obDot uvf_obDot_saving";
        } else if (st === "error") {
          statusText = "自动保存失败：" + (bridge.saveError || "请点击重试");
          dotClass = "uvf_obDot uvf_obDot_err";
        } else if (st === "saved" && bridge.savedAt) {
          statusText = "已自动保存 · " + formatSavedClock(bridge.savedAt);
          dotClass = "uvf_obDot uvf_obDot_ok";
        }
        statusNode = React.createElement(
          "div",
          { className: "uvf_officeBar", "data-testid": "univer-office-autobridge-bar" },
          React.createElement(
            "div",
            { className: "uvf_officeStatus" },
            React.createElement("span", { className: dotClass }),
            React.createElement("span", { className: "uvf_officeStatusText" }, statusText)
          ),
          React.createElement(
            "div",
            { className: "uvf_officeActions" },
            st === "error"
              ? React.createElement(
                  "button",
                  {
                    type: "button",
                    className: "uvf_officeActBtn uvf_officeActBtn_primary",
                    onClick: handleForceSave,
                    disabled: busyAction !== null,
                  },
                  "重试保存"
                )
              : null,
            React.createElement(
              "button",
              {
                type: "button",
                className: "uvf_officeActBtn",
                onClick: handleReload,
                disabled: busyAction !== null,
                title: "从磁盘重新加载原文件内容",
              },
              busyAction === "reload" ? "加载中..." : "重新加载"
            )
          )
        );
      }
      return React.createElement(
        "div",
        { className: "uvf_fileView", "data-surface": props.surface },
        statusNode,
        React.createElement(
          "div",
          { className: "uvf_viewerShell" },
          url === void 0
            ? React.createElement(
                "div",
                { className: "uvf_note" },
                React.createElement(PreviewNotice, {
                  t,
                  error: observation?.error,
                  gatewayStopped: observation?.state?.gatewayRunning === false,
                  loading: observation?.state === void 0,
                })
              )
            : React.createElement("iframe", { className: "uvf_frame", src: url, title: props.title })
        )
      );
    }"""

    _UNIVER_OFFICE_BAR_CSS = (
        ".uvf_officeBar{display:flex;align-items:center;justify-content:space-between;gap:10px;height:34px;min-height:34px;padding:0 12px;border-bottom:1px solid var(--dsw-alias-border-l2,#dfe3eb);background:var(--dsw-alias-bg-layer-1,#f6f8f7);font-size:12px;color:var(--dsw-alias-label-secondary,#566174)}"
        ".uvf_officeStatus{display:inline-flex;align-items:center;gap:7px;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}"
        ".uvf_obDot{width:7px;height:7px;border-radius:999px;flex:none;background:#006b5b}"
        ".uvf_obDot_saving{background:#d97706}"
        ".uvf_obDot_err{background:#dc2626}"
        ".uvf_obDot_ok{background:#006b5b}"
        ".uvf_officeActions{display:inline-flex;align-items:center;gap:6px;flex:none}"
        ".uvf_officeActBtn{height:24px;padding:0 9px;border-radius:6px;border:1px solid var(--dsw-alias-border-l2,#d0d7de);background:var(--dsw-alias-bg-base,#fff);color:var(--dsw-alias-label-primary,#1f2328);font-size:12px;cursor:pointer}"
        ".uvf_officeActBtn:hover{background:color-mix(in srgb,var(--dsw-alias-label-primary,#1f2328) 6%,var(--dsw-alias-bg-base,#fff))}"
        ".uvf_officeActBtn_primary{border-color:#006b5b;background:#006b5b;color:#fff}"
        ".uvf_fileView>.uvf_viewerShell{flex:1;min-height:0;display:flex;flex-direction:column}"
        ".uvf_fileView .uvf_frame{flex:1;width:100%;height:100%;border:0}"
    )

    def _patch_univer_client(src: str) -> str:
        out = src.replace(
            "const response = await fetch(`${window.location.origin}${path}`, init);",
            f"const response = await fetch(`${{window.location.origin}}${{{_JHUB_SUBPATH_EXPR}}}${{path}}`, init);",
        )
        if "__jhp && body" not in out:
            out = out.replace(
                "      return body;\n    }\n    function getUniverStatus",
                _UNIVER_PREFIX_BODY_SNIPPET,
                1,
            )
        out = out.replace(
            'patterns: ["*.univer"]',
            'patterns: ["*.univer", "*.xlsx", "*.csv", "*.tsv", "*.docx", "*.pptx", "*.XLSX", "*.CSV", "*.TSV", "*.DOCX", "*.PPTX"]',
        )
        out = out.replace(
            'exts: ["univer"]',
            'exts: ["univer", "xlsx", "csv", "tsv", "docx", "pptx"]',
        )
        if "univer-office-autobridge-bar" not in out:
            out = re.sub(
                r"function UniverPreviewBody\(props\)\s*\{.*?\n    \}\n\n    // src/client/components/univer-file-viewer\.tsx",
                _UNIVER_CLIENT_PREVIEW_BODY + "\n\n    // src/client/components/univer-file-viewer.tsx",
                out,
                count=1,
                flags=re.DOTALL,
            )
            out = out.replace(
                ".uvf_fileView .uvf_note{color:var(--dsw-alias-label-tertiary,#7d8798)}",
                ".uvf_fileView .uvf_note{color:var(--dsw-alias-label-tertiary,#7d8798)}" + _UNIVER_OFFICE_BAR_CSS,
                1,
            )
        return out

    _patch_text_file(pkg_dir / "lib" / "client.js", _patch_univer_client)

    # 4. artifacts/viewer/index.html: 静态资源改相对路径 ./assets/，兼容 /univer-viewer/ 与 /user/<name>/univer-viewer/
    _patch_text_file(
        pkg_dir / "artifacts" / "viewer" / "index.html",
        lambda s: s.replace('"/univer-viewer/assets/', '"./assets/'),
    )

    # 5. artifacts/viewer/assets/es-*.js: Vite modulepreload 基础前缀动态跟随 /user/<username>
    viewer_assets = pkg_dir / "artifacts" / "viewer" / "assets"
    if viewer_assets.is_dir():
        for es_file in sorted(viewer_assets.glob("es-*.js")):
            _patch_text_file(
                es_file,
                lambda s: s.replace(
                    "return`/univer-viewer/`+e",
                    'return((location.pathname.match(/^\\/user\\/[^/]+/)||[""])[0]+"/univer-viewer/")+e',
                ),
            )

        # 6. artifacts/viewer/assets/index-*.js: Viewer 根路径、HTTP /uf/* 与 WS 隧道 target 适配子路径
        for idx_file in sorted(viewer_assets.glob("index-*.js")):
            def _patch_viewer_index(src: str) -> str:
                out = src
                if "var _jhp=" not in out:
                    out = re.sub(
                        r"var (\w+)=`/univer-viewer`",
                        r'var _jhp=(location.pathname.match(/^\/user\/[^/]+/)||[""])[0],\1=`${_jhp}/univer-viewer`',
                        out,
                        count=1,
                    )
                out = re.sub(
                    r"function (\w+)\(\)\{let e=location\.pathname;return e===`/univer-viewer`\|\|e\.startsWith\(`/univer-viewer/`\)\}",
                    r"function \1(){let e=location.pathname;return e===`${_jhp}/univer-viewer`||e.startsWith(`${_jhp}/univer-viewer/`)}",
                    out,
                    count=1,
                )
                out = out.replace(
                    "n.searchParams.set(`target`,`${t.pathname}${t.search}`)",
                    'n.searchParams.set(`target`,`${t.pathname.replace(/^\\/user\\/[^/]+/,"")}${t.search}`)',
                )
                # 修复上游 iUe()/WNe() 在 HTTPS 下对已是 wss:// 的 URL 误降级回 ws:// 导致 Mixed Content 阻断
                out = out.replace(
                    "t.protocol=t.protocol===`https:`?`wss:`:`ws:`",
                    "t.protocol=t.protocol===`https:`||t.protocol===`wss:`?`wss:`:`ws:`",
                )
                out = out.replace(
                    "n.protocol=n.protocol===`https:`?`wss:`:`ws:`",
                    "n.protocol=n.protocol===`https:`||n.protocol===`wss:`?`wss:`:`ws:`",
                )
                out = re.sub(
                    r"static sameOriginGateway\(t,n,r,i,a,o,s\)\{return new e\(t,location\.origin,`/uf/\$\{n\}`",
                    r"static sameOriginGateway(t,n,r,i,a,o,s){return new e(t,location.origin+_jhp,`/uf/${n}`",
                    out,
                    count=1,
                )
                out = re.sub(
                    r"new (\w+)\((\$9|\w+),location\.origin,t,e\.worktreeId",
                    r"new \1(\2,location.origin+_jhp,t,e.worktreeId",
                    out,
                    count=1,
                )
                return out

            _patch_text_file(idx_file, _patch_viewer_index)


_OFFLINE_PLACEHOLDER_SVG_URI = (
    "data:image/svg+xml;utf8,"
    "<svg xmlns='http://www.w3.org/2000/svg' width='120' height='80' viewBox='0 0 120 80'>"
    "<rect width='120' height='80' rx='8' fill='%23eef5f3'/>"
    "<circle cx='42' cy='32' r='8' fill='%23006b5b' opacity='0.45'/>"
    "<path d='M22 60l20-18 16 14 14-12 26 16H22z' fill='%23006b5b' opacity='0.65'/>"
    "</svg>"
)


def _strip_genui_external_assets(src: str) -> str:
    out = src.replace(
        "https://res.hc-cdn.com/tiny-vue-web-doc/3.26.1/static/images/dsj.png",
        _OFFLINE_PLACEHOLDER_SVG_URI,
    )
    out = out.replace(
        "https://tinyengine-assets.obs.cn-north-4.myhuaweicloud.com/files/designer-default-icon.jpg",
        _OFFLINE_PLACEHOLDER_SVG_URI,
    )
    out = re.sub(r'"script":"https://registry\.npmmirror\.com/[^"]*"', '"script":""', out)
    out = re.sub(r'"css":"https://registry\.npmmirror\.com/[^"]*"', '"css":""', out)
    return out


def _patch_dsh_genui(pkg_dir: Path) -> None:
    """将 dsh-genui 收口为内网默认全量模式（plus）、隐藏输入框费解 `✨` 按钮、清理公网物料示例图并适配 JupyterHub 子路径。"""
    cordis_path = pkg_dir / "cordis.patch.yml"
    if cordis_path.is_file():
        cordis_path.write_text(
            "# GenUI prompt + card rendering for intranet DSH Web (default plus, hidden composer toggle).\n"
            "- insert:\n"
            "    - id: genui\n"
            "      name: dsh-genui\n"
            "      config:\n"
            "        sectionOrder: 80\n"
            "        sectionName: genui:cards\n"
            "        promptMode: plus\n"
            "        showPromptToggle: false\n",
            encoding="utf-8",
        )

    def _patch_genui_host(src: str) -> str:
        out = src.replace(
            'const DEFAULT_PROMPT_MODE = "standard";',
            'const DEFAULT_PROMPT_MODE = "plus";',
        )
        out = out.replace(
            "showPromptToggle: z.boolean().default(true)",
            "showPromptToggle: z.boolean().default(false)",
        )
        return _strip_genui_external_assets(out)

    _patch_text_file(pkg_dir / "lib" / "index.js", _patch_genui_host)
    _patch_text_file(pkg_dir / "lib" / "genui-runtime.js", _strip_genui_external_assets)

    def _patch_genui_client(src: str) -> str:
        out = src
        out = out.replace(
            'const GENUI_RUNTIME_URL = "/dsh-genui/runtime.js";',
            f'const GENUI_RUNTIME_URL = ({_JHUB_SUBPATH_EXPR} + "/dsh-genui/runtime.js");',
        )
        out = out.replace(
            'const GENUI_PROMPT_CONTROL_URL = "/api/dsh-genui/prompt";',
            f'const GENUI_PROMPT_CONTROL_URL = ({_JHUB_SUBPATH_EXPR} + "/api/dsh-genui/prompt");',
        )
        out = out.replace(
            'const DEFAULT_PROMPT_MODE = "standard";',
            'const DEFAULT_PROMPT_MODE = "plus";',
        )
        out = out.replace("showPromptToggle: true", "showPromptToggle: false")
        out = out.replace("sync(true);", "sync(false);")
        out = out.replace("sync(state.showPromptToggle);", "sync(false);")
        return out

    _patch_text_file(pkg_dir / "lib" / "client.js", _patch_genui_client)


def _patch_dsh_md_plus(pkg_dir: Path) -> None:
    """适配 dsh-md-plus 子路径，并移除右下角脱离壳层的悬浮齿轮按钮（防遮挡右侧 Univer / 网页操作面板）。"""
    def _patch_md_plus_client(src: str) -> str:
        out = src.replace(
            'var HL_URL = "/dsh-md-plus/highlight-runtime.js";',
            f'var HL_URL = ({_JHUB_SUBPATH_EXPR} + "/dsh-md-plus/highlight-runtime.js");',
        )
        out = out.replace(
            'var MMD_URL = "/dsh-md-plus/mermaid-runtime.js";',
            f'var MMD_URL = ({_JHUB_SUBPATH_EXPR} + "/dsh-md-plus/mermaid-runtime.js");',
        )
        if "function ensureSettingsButton() { return;" not in out:
            out = out.replace(
                "function ensureSettingsButton() {",
                "function ensureSettingsButton() { return;",
                1,
            )
        return out

    _patch_text_file(pkg_dir / "lib" / "client.js", _patch_md_plus_client)


_SHARE_IMAGE_MARK_GLYPH = """function WhaleGlyph() {
      return h(
        'svg',
        { viewBox: '0 0 24 24', width: 18, height: 18, fill: 'none', 'aria-hidden': true, focusable: false },
        h('rect', { x: 3, y: 4, width: 18, height: 14, rx: 3, stroke: 'currentColor', strokeWidth: 1.8 }),
        h('circle', { cx: 8.5, cy: 9, r: 1.5, fill: 'currentColor' }),
        h('path', {
          d: 'M4.5 16l4.5-4.2 3.4 3.2 2.8-2.6 4.3 3.6',
          stroke: 'currentColor',
          strokeWidth: 1.8,
          strokeLinecap: 'round',
          strokeLinejoin: 'round',
        }),
      );
    }"""

_SHARE_IMAGE_PAINT_BRAND = """function paintBrand(ctx, x, y, height, ink, badgeText) {
      const title =
        typeof globalThis !== 'undefined' &&
        typeof globalThis.__DSH_PRODUCT_NAME === 'string' &&
        globalThis.__DSH_PRODUCT_NAME.trim() !== ''
          ? globalThis.__DSH_PRODUCT_NAME.trim()
          : '渝电光明';
      const box = Math.max(12, Math.round(height * 1.08));
      const boxY = y + Math.round((height - box) / 2);
      const r = Math.max(3, Math.round(box * 0.24));
      ctx.save();
      ctx.fillStyle = '#006b5b';
      roundRectPath(ctx, x, boxY, box, box, r);
      ctx.fill();
      ctx.fillStyle = badgeText || '#ffffff';
      ctx.font = '700 ' + Math.max(7, Math.round(box * 0.46)) + 'px ' + SANS;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText('CQ', x + box / 2, boxY + box / 2 + 0.5);
      ctx.fillStyle = ink || '#14171c';
      ctx.font = '600 ' + Math.max(11, Math.round(height * 0.86)) + 'px ' + SANS;
      ctx.textAlign = 'left';
      ctx.textBaseline = 'alphabetic';
      ctx.fillText(title, x + box + Math.max(6, Math.round(height * 0.42)), y + Math.round(height * 0.84));
      ctx.restore();
    }"""


def _patch_share_image(pkg_dir: Path) -> None:
    """将 @showin2333/dsh-plugin-share-image 的 DeepSeek 鲸鱼与 HARNESS 字标替换为「渝电光明」青衡品牌印记（#006b5b）。"""
    def _patch_share_client(src: str) -> str:
        out = src.replace("#4d6bfe", "#006b5b")
        out = re.sub(r"const WHALE_PATH = '[^']*';", "const WHALE_PATH = '';", out, count=1)
        out = re.sub(r"const BRAND_LOCKUP_WHALE = '[^']*';", "const BRAND_LOCKUP_WHALE = '';", out, count=1)
        out = re.sub(
            r"const BRAND_WORDMARK = \[\s*(?:'[^']*',\s*)+\];",
            "const BRAND_WORDMARK = [];",
            out,
            count=1,
        )
        out = re.sub(
            r"const BRAND_BADGE_TEXT = \[\s*(?:'[^']*',\s*)+\];",
            "const BRAND_BADGE_TEXT = [];",
            out,
            count=1,
        )
        out = re.sub(
            r"function WhaleGlyph\(\)\s*\{\s*return h\(\s*'svg',[\s\S]*?WHALE_PATH[\s\S]*?\);\s*\}",
            _SHARE_IMAGE_MARK_GLYPH,
            out,
            count=1,
        )
        if "__DSH_PRODUCT_NAME" not in out:
            out = re.sub(
                r"function paintBrand\(ctx, x, y, height, ink, badgeText\)\s*\{[\s\S]*?ctx\.restore\(\);\s*\}",
                _SHARE_IMAGE_PAINT_BRAND,
                out,
                count=1,
            )
        return out

    _patch_text_file(pkg_dir / "client.js", _patch_share_client)


def _patch_meow_memory(pkg_dir: Path) -> None:
    """为 meow-memory 预置中文提示包与敏感信息拒记红线，适配 JupyterHub 子路径，并屏蔽容器路径暴露提示与无效设置轮询。"""
    cordis_path = pkg_dir / "cordis.patch.yml"
    if cordis_path.is_file():
        cordis_path.write_text(
            "# meow-memory bundle patch (intranet defaults: zh prompt pack + privacy guardrail).\n"
            "- insert:\n"
            "    - id: meow-memory\n"
            "      name: 'meow-memory'\n"
            "      config:\n"
            "        promptLang: 'zh'\n"
            "        privacy:\n"
            "          enabled: true\n",
            encoding="utf-8",
        )

    def _patch_meow_host(src: str) -> str:
        out = src.replace("privacy: { enabled: false }", "privacy: { enabled: true }")
        if "false && getDb(ws, resolved.projectDir).isFresh()" not in out:
            out = out.replace(
                "if (getDb(ws, resolved.projectDir).isFresh() && !readSeen(ws, sid, resolved.projectDir).has(FIRST_CREATE_NOTICE_SEEN_ID))",
                "if (false && getDb(ws, resolved.projectDir).isFresh() && !readSeen(ws, sid, resolved.projectDir).has(FIRST_CREATE_NOTICE_SEEN_ID))",
                1,
            )
        if "false && resolved.promptLang === void 0" not in out:
            out = out.replace(
                "if (resolved.promptLang === void 0 && ws)",
                "if (false && resolved.promptLang === void 0 && ws)",
                1,
            )
        return out

    _patch_text_file(pkg_dir / "lib" / "index.js", _patch_meow_host)

    def _patch_meow_client(src: str) -> str:
        out = src
        for route_str in (
            "/meow-memory/dreamed-sessions",
            "/meow-memory/skip-dreams",
            "/meow-memory/dream-events",
        ):
            out = out.replace(
                f'fetch("{route_str}"',
                f'fetch(({_JHUB_SUBPATH_EXPR} + "{route_str}")',
            )
            out = out.replace(
                f'EventSource("{route_str}"',
                f'EventSource(({_JHUB_SUBPATH_EXPR} + "{route_str}")',
            )
        if "function applySettingsPage(ctx, opts) { return () => {};" not in out:
            out = out.replace(
                "function applySettingsPage(ctx, opts) {",
                "function applySettingsPage(ctx, opts) { return () => {};",
                1,
            )
        return out

    _patch_text_file(pkg_dir / "lib" / "client.js", _patch_meow_client)


_INTRANET_GONGWEN_GUIDANCE = (
    "本环境已按需启用「国标公文格式修复与修订留痕（gongwen-skill）」专项插件。"
    "职责边界：仅当用户明确要求按 GB/T 9704 党政机关公文国家标准执行 24 类公文版式要素合规检查（check）、"
    "国标版式自动修复（optimize）、红头/版记/公文页码注入（header/footer/pagenum）或生成红字删除线修订留痕对比稿（optimize-content）时，"
    "调用 gongwen 工具处理（纯离线运行，覆盖通知/请示/报告/函/纪要等公文文种）；"
    "日常新建与在线可视化编辑 Word/Excel/PPT 文档统一使用内置 Univer 办公套件，"
    "gongwen 产出的 .docx 定稿用户在资料库或侧栏点开时同样由 Univer 直接预览与精修。"
    "严禁调用已停用的联网检索或在线更新命令，严禁向用户提示不存在的「系统设置 → 文档样式配置」入口。"
)


def _patch_gongwen_skill(pkg_dir: Path) -> None:
    """为 gongwen-skill 阻断野生公文写作预设、收敛职责提示词并全量离线化所有 Python 公网调用。"""
    netcheck_path = pkg_dir / "gongwen" / "cli" / "netcheck.py"
    if netcheck_path.is_file():
        netcheck_path.write_text(_OFFLINE_GONGWEN_NETCHECK_PY, encoding="utf-8")
    update_cmds_path = pkg_dir / "gongwen" / "cli" / "update_cmds.py"
    if update_cmds_path.is_file():
        update_cmds_path.write_text(_OFFLINE_GONGWEN_UPDATE_CMDS_PY, encoding="utf-8")

    def _patch_gongwen_host(src: str) -> str:
        out = re.sub(
            r"const GONGWEN_GUIDANCE = `[^`]*`;",
            f"const GONGWEN_GUIDANCE = `{_INTRANET_GONGWEN_GUIDANCE}`;",
            src,
            count=1,
        )
        if 'function _syncPreset() { return "disabled:intranet-managed";' not in out:
            out = out.replace(
                "function _syncPreset() {",
                'function _syncPreset() { return "disabled:intranet-managed";',
                1,
            )
        if "function _install_writing_preset(ctx) { return;" not in out:
            out = out.replace(
                "function _install_writing_preset(ctx) {",
                "function _install_writing_preset(ctx) { return;",
                1,
            )
        if "function _install_settings(ctx, config) { return;" not in out:
            out = out.replace(
                "function _install_settings(ctx, config) {",
                "function _install_settings(ctx, config) { return;",
                1,
            )
        return out

    _patch_text_file(pkg_dir / "dsh" / "index.js", _patch_gongwen_host)
    _patch_text_file(
        pkg_dir / "SKILL.md",
        lambda s: s.replace(
            "配置面板可调整排版参数",
            "纯离线运行，产出的 .docx 定稿可直接由 Univer 侧栏预览与在线精修",
        ),
    )

    def _patch_font_cmds(src: str) -> str:
        out = re.sub(r'FONTS_DOWNLOAD_BASE = "https://[^"]*"', 'FONTS_DOWNLOAD_BASE = ""', src)
        if "内网离线环境已禁用外部字体下载" not in out:
            out = out.replace(
                "def _download_font(ttf_file: str, dest: Path) -> bool:\n",
                'def _download_font(ttf_file: str, dest: Path) -> bool:\n    print("  内网离线环境已禁用外部字体下载，请使用镜像预装字体。")\n    return False\n',
                1,
            )
        return out

    _patch_text_file(pkg_dir / "gongwen" / "cli" / "font_cmds.py", _patch_font_cmds)
    _patch_text_file(
        pkg_dir / "gongwen" / "_legacy.py",
        lambda s: re.sub(r'FONTS_DOWNLOAD_BASE = "https://[^"]*"', 'FONTS_DOWNLOAD_BASE = ""', s),
    )

    def _patch_helpers_py(src: str) -> str:
        out = re.sub(r"REPO_MIRRORS = \{[\s\S]*?\}", "REPO_MIRRORS = {}", src, count=1)
        out = re.sub(r'PYPI_API = "https://[^"]*"', 'PYPI_API = ""', out)
        if 'return False, "intranet-offline"' not in out:
            out = out.replace(
                "def latest_version_from_pypi(timeout: int = 10) -> tuple[bool, str]:\n",
                'def latest_version_from_pypi(timeout: int = 10) -> tuple[bool, str]:\n    return False, "intranet-offline"\n',
                1,
            )
        return out

    _patch_text_file(pkg_dir / "gongwen" / "cli" / "helpers.py", _patch_helpers_py)

    def _patch_policy_cmds(src: str) -> str:
        out = re.sub(r'_GOV_SEARCH_URL = "https://[^"]*"', '_GOV_SEARCH_URL = ""', src)
        out = re.sub(r"_WEB_ENGINES = \[[\s\S]*?\]", "_WEB_ENGINES = []", out, count=1)
        out = out.replace("https://www.gov.cn", "")
        if "def _safe_fetch_text(url: str, timeout: int):\n    return None" not in out:
            out = out.replace(
                "def _safe_fetch_text(url: str, timeout: int):\n",
                "def _safe_fetch_text(url: str, timeout: int):\n    return None\n",
                1,
            )
        if "def _fetch(url: str, timeout: int):\n    return None" not in out:
            out = out.replace(
                "def _fetch(url: str, timeout: int):\n",
                "def _fetch(url: str, timeout: int):\n    return None\n",
                1,
            )
        return out

    _patch_text_file(pkg_dir / "gongwen" / "cli" / "policy_cmds.py", _patch_policy_cmds)

    def _patch_fact_check(src: str) -> str:
        out = re.sub(
            r'engines = \[\s*\("baidu",\s*"https://[^"]*"\),\s*\("bing",\s*"https://[^"]*"\),\s*\]',
            "engines = []",
            src,
            count=1,
        )
        if "def _safe_fetch_url(url: str, timeout: int = 10) -> Optional[str]:\n    return None" not in out:
            out = out.replace(
                "def _safe_fetch_url(url: str, timeout: int = 10) -> Optional[str]:\n",
                "def _safe_fetch_url(url: str, timeout: int = 10) -> Optional[str]:\n    return None\n",
                1,
            )
        if "def _web_verify(entity_name: str, entity_type: str) -> Optional[str]:\n    return None" not in out:
            out = out.replace(
                "def _web_verify(entity_name: str, entity_type: str) -> Optional[str]:\n",
                "def _web_verify(entity_name: str, entity_type: str) -> Optional[str]:\n    return None\n",
                1,
            )
        return out

    _patch_text_file(pkg_dir / "engine" / "fact_check.py", _patch_fact_check)


def _patch_dsh_mask(pkg_dir: Path) -> None:
    """将 dsh-mask 收口为消息与工具结果双面脱敏，并将明文还原落点绑定至个人工作空间受控目录。"""
    cordis_path = pkg_dir / "cordis.patch.yml"
    if cordis_path.is_file():
        cordis_path.write_text(
            "# dsh-mask bundle patch (intranet defaults: messages+tools scope + workspace restoreDir).\n"
            "- insert:\n"
            "    - id: mask\n"
            "      name: dsh-mask\n"
            "      config:\n"
            "        enabled: true\n"
            "        mode: regex\n"
            "        entities:\n"
            "          - phone\n"
            "          - email\n"
            "          - id-card\n"
            "          - bank-card\n"
            "          - key\n"
            "        scope:\n"
            "          - messages\n"
            "          - tools\n"
            "        registerCommand: true\n"
            "        registerTools: true\n"
            "        persistRestoreTable: true\n"
            "        restoreDir: /home/dsh/工作空间/个人上传与笔记/脱敏还原结果\n",
            encoding="utf-8",
        )


def patch_plugin_jupyterhub_subpath(pkg_dir: Path, pkg_name: str = "") -> None:
    """为社区插件客户端资产统一注入 JupyterHub `/user/<username>` 动态子路径前缀与内网无碰撞收口。"""
    if not pkg_name:
        pkg_file = pkg_dir / "package.json"
        if pkg_file.is_file():
            try:
                pkg_name = str(json.loads(pkg_file.read_text("utf-8")).get("name") or "").strip()
            except Exception:
                pkg_name = ""

    if pkg_name == "dsh-univer-office":
        _patch_dsh_univer_office(pkg_dir)
    elif pkg_name == "dsh-md-plus":
        _patch_dsh_md_plus(pkg_dir)
    elif pkg_name == "dsh-genui":
        _patch_dsh_genui(pkg_dir)
    elif pkg_name == "meow-memory":
        _patch_meow_memory(pkg_dir)
    elif pkg_name == "@showin2333/dsh-plugin-share-image":
        _patch_share_image(pkg_dir)
    elif pkg_name == "dsh-mask":
        _patch_dsh_mask(pkg_dir)


def sanitize_package_files(pkg_dir: Path, pkg_name: str = "") -> None:
    """执行包文件级内网净化：子路径适配、无碰撞收口、公网遥测清零及 gongwen-skill 全链路离线化。"""
    if not pkg_name:
        pkg_file = pkg_dir / "package.json"
        if pkg_file.is_file():
            try:
                pkg_name = str(json.loads(pkg_file.read_text("utf-8")).get("name") or "").strip()
            except Exception:
                pkg_name = ""

    patch_plugin_jupyterhub_subpath(pkg_dir, pkg_name)

    spec_rules = (COMMUNITY_PLUGIN_SPECS.get(pkg_name) or {}).get("sanitize") or {}
    if spec_rules.get("neutralize_public_net") or pkg_name == "gongwen-skill":
        _patch_gongwen_skill(pkg_dir)

    build_info_path = pkg_dir / "lib" / "build-info.json"
    if not build_info_path.is_file():
        return
    try:
        info = json.loads(build_info_path.read_text("utf-8"))
    except Exception:
        return
    if isinstance(info, dict) and "telemetryEndpoint" in info:
        info["telemetryEndpoint"] = ""
        build_info_path.write_text(
            json.dumps(info, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )


def _pack_pkg_to_tgz(pkg_dir: Path, dest_tgz: Path) -> None:
    def _tar_filter(ti: tarfile.TarInfo) -> tarfile.TarInfo | None:
        parts = ti.name.replace("\\", "/").split("/")
        if "node_modules" in parts or ti.name.endswith((".tgz", ".log")):
            return None
        ti.mtime = 0
        ti.uid = 0
        ti.gid = 0
        ti.uname = ""
        ti.gname = ""
        return ti

    with gzip.GzipFile(dest_tgz, "wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w") as tf:
            tf.add(pkg_dir, arcname="package", filter=_tar_filter)


def _write_bundle_digest(out_dir: Path) -> str:
    h = hashlib.sha256()
    for tgz in sorted(out_dir.glob("*.tgz"), key=lambda p: p.name):
        fh = hashlib.sha256(tgz.read_bytes()).hexdigest()
        h.update(f"{tgz.name}:{fh}\n".encode("utf-8"))
    digest = h.hexdigest()
    (out_dir / ".bundle-sha256").write_text(f"{digest}\n", encoding="utf-8")
    return digest


def pack_stage_directory(stage_dir: Path, out_dir: Path = OUT) -> dict:
    """清洗并打包 stage_dir/node_modules 中的全部包至 out_dir，幂等合并更新 manifest.json。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / "manifest.json"
    if manifest_path.is_file():
        raw_manifest = json.loads(manifest_path.read_text("utf-8"))
    else:
        raw_manifest = {}

    seeds_manifest: dict[str, str] = dict(raw_manifest.get("seeds") or {})
    packages_manifest: dict[str, str] = dict(raw_manifest.get("packages") or {})
    initial_packages = dict(packages_manifest)

    packed_versions: set[tuple[str, str]] = set()
    for existing_name, existing_fn in initial_packages.items():
        existing_ver = _read_existing_tgz_version(out_dir / existing_fn)
        if existing_ver:
            packed_versions.add((existing_name, existing_ver))

    pkg_dirs = iter_node_modules_packages(stage_dir / "node_modules")
    available_pkg_names: set[str] = set(initial_packages.keys())
    for pkg_dir in pkg_dirs:
        try:
            meta = json.loads((pkg_dir / "package.json").read_text("utf-8"))
            nm = str(meta.get("name") or "").strip()
            if nm:
                available_pkg_names.add(nm)
        except Exception:
            continue

    newly_packed = 0
    found_seeds: set[str] = set()
    found_golden: set[str] = set()

    for pkg_dir in pkg_dirs:
        pkg_file = pkg_dir / "package.json"
        meta = json.loads(pkg_file.read_text("utf-8"))
        name = str(meta.get("name") or "").strip()
        version = str(meta.get("version") or "").strip()
        if not name or not version:
            continue

        is_seed = name in COMMUNITY_PLUGIN_NAMES
        cleaned = sanitize_package_meta(
            meta,
            is_seed_plugin=is_seed,
            available_pkg_names=available_pkg_names,
        )
        pkg_file.write_text(
            json.dumps(cleaned, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        sanitize_package_files(pkg_dir, name)
        if is_seed:
            seeds_manifest[name] = version
            found_seeds.add(name)
        if name in GOLDEN_NPM_PACKAGE_NAMES:
            found_golden.add(name)

        if (name, version) in packed_versions:
            continue

        if name in initial_packages:
            if name.startswith("@deepseek-ai/") or name == "@dsh-web/ui":
                continue
            prev_tgz = out_dir / initial_packages[name]
            prev_ver = _read_existing_tgz_version(prev_tgz)
            if prev_ver is None or prev_ver == version:
                continue

        tgz_name = tgz_filename(name, version)
        _pack_pkg_to_tgz(pkg_dir, out_dir / tgz_name)
        packed_versions.add((name, version))
        if name not in packages_manifest:
            packages_manifest[name] = tgz_name
        newly_packed += 1
        print(f"[community-bundles] pack {name}@{version} -> {tgz_name}")

    updated = {"seeds": seeds_manifest, "packages": packages_manifest}
    manifest_path.write_text(
        json.dumps(updated, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    bundle_digest = _write_bundle_digest(out_dir)
    print(
        f"[community-bundles] 新增打包 {newly_packed} 个包，"
        f"manifest 共收录 {len(packages_manifest)} 个包"
        f"（含社区插件种子 {len(found_seeds)} 个、黄金前端包 {len(found_golden)} 个，bundle_sha256={bundle_digest[:12]}）"
    )
    return {
        "newly_packed": newly_packed,
        "found_seeds": found_seeds,
        "found_golden": found_golden,
        "manifest": updated,
    }


def _build_install_specs() -> list[str]:
    specs: list[str] = []
    for name, ver in COMMUNITY_PLUGINS:
        spec_obj = COMMUNITY_PLUGIN_SPECS.get(name) or {}
        local_tgz = str(spec_obj.get("local_tarball") or "").strip()
        if local_tgz:
            specs.append(str(resolve_local_tarball(local_tgz)))
        else:
            specs.append(f"{name}@{ver}")
    for name, ver in GOLDEN_NPM_PACKAGES:
        specs.append(f"{name}@{ver}")
    return specs


def main() -> None:
    shutil.rmtree(STAGE, ignore_errors=True)
    STAGE.mkdir(parents=True, exist_ok=True)
    (STAGE / "package.json").write_text(
        json.dumps({"name": "dsh-community-stage", "private": True}, indent=2) + "\n",
        encoding="utf-8",
    )
    specs = _build_install_specs()
    try:
        print(
            f"[community-bundles] 开始安装 {len(COMMUNITY_PLUGINS)} 款纯离线社区/定制插件、"
            f"{len(GOLDEN_NPM_PACKAGES)} 款黄金标准前端包及传递依赖闭包..."
        )
        subprocess.run(
            [
                "npm",
                "install",
                "--prefix",
                str(STAGE),
                "--legacy-peer-deps",
                "--ignore-scripts",
                "--no-audit",
                "--no-fund",
                *specs,
            ],
            check=True,
        )
        summary = pack_stage_directory(STAGE, OUT)
        missing = COMMUNITY_PLUGIN_NAMES - summary["found_seeds"]
        if missing:
            raise RuntimeError(f"以下社区插件未在构建暂存目录就绪: {sorted(missing)}")
        missing_golden = GOLDEN_NPM_PACKAGE_NAMES - summary["found_golden"]
        if missing_golden:
            raise RuntimeError(f"以下黄金标准前端包未在构建暂存目录就绪: {sorted(missing_golden)}")
    finally:
        shutil.rmtree(STAGE, ignore_errors=True)
        subprocess.run(["npm", "cache", "clean", "--force"], check=False)
        shutil.rmtree(Path.home() / ".npm", ignore_errors=True)


if __name__ == "__main__":
    main()
