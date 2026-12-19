"""根据唯一事实清单 plugins-manifest.json 离线闭包拉取并清洗纯离线社区/定制 DSH 插件与内网黄金前端包。

在镜像构建期（紧随 market-bundles.py 之后）执行一次：
1. 从 /opt/dsh-web/plugins-manifest.json（本地单测回退 deploy/plugins-manifest.json）
   动态读取全部 source == "community" 的纯离线插件（支持 local_tarball 本地内网定制包）与 golden_npm_packages；
2. 在临时目录 /tmp/community-stage 通过 npm install (--ignore-scripts --no-audit --no-fund)
   拉取当前目标架构的全部 dependencies / optionalDependencies 闭包；
3. 打包前按清单每项的 sanitize 规则及平台离线契约执行兼容性与内网净化：
   - drop_client：移除指向已停用设置槽位的 dsh.client；
   - strip_client_inject：从 dsh.client.inject 剥离已被平台停用的
     @deepseek-ai/dsh-client-ui-plugin-manager 与 @deepseek-ai/dsh-client-ui-settings-plugins；
   - drop_dependencies：移除误声明的冗余依赖；
   - strip_engines：移除过严的 engines 字段（如 node >= 24.9 / engines.dsh），确保 Node 22 零告警安装；
   - 剔除当前构建架构未安装的跨平台 optionalDependencies，防止离线 pnpm 查询 404；
   - 将全部 peerDependencies 中 @deepseek-ai/* 放宽为 "*" 并标记 peerDependenciesMeta[*].optional = true；
   - 为 dsh-univer-office / dsh-md-plus / dsh-genui / @jeffreylong/dsh-mindmap 注入 JupyterHub `/user/<username>` 子路径适配；
   - 为 dsh-univer-office 禁用公网遥测、绑定容器内置 `/usr/bin/chromium`，并注入 Word/Excel 实时可视化预览即编辑与 1.2s 自动回存，以及 PPT、PDF、OFD 与旧版 .doc/.xls/.ppt 高保真逐页版式预览桥接；
   - 为 dsh-md-plus 移除右下角脱离壳层的悬浮齿轮按钮（防遮挡右侧 Univer / 网页操作面板）；
   - 为 dsh-genui 设置默认按需技能模式（off，卡片渲染器常驻就绪且零首轮提示词开销）、隐藏输入框底栏费解的 `✨` 档位按钮并替换物料元数据中的公网示例图 URL；
   - 为 @showin2333/dsh-plugin-share-image 移除官方鲸鱼与 HARNESS 字标，统一替换为「渝电小信」青衡品牌印记（#006b5b）；
   - 为 dsh-prime-memory 预置纯离线后台批量蒸馏默认配置（路由至独立后台逻辑档位 intranet/dsh-memory 并回退 intranet/dsh-fast、关闭思考与本地模型下载、开启 8 类密钥写前脱敏、中文蒸馏输出、剥离 3.15MB 冗余客户端 UI 与重复/实验工具，仅保留 memory_search / memory_read_scene / memory_write）；
   - 为 dsh-language-guard 预置内网默认配置（languageMode: 'manual'、targetLanguage: 'zh-CN'、strength: 'B'、preserveCodeTerms: true、showQuickSwitch: false）并剥离侧栏底部快切与冗余客户端入口，零 UI 噪音锁定中文思考、中间过程与工具调用描述；
   - 为社区插件浏览器端 client.js 执行 esbuild --target=chrome88 语法降级（跳过已降级或纯宿主包），兼容国网安全浏览器；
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
        "dsh-compaction-weave",
        "@jeffreylong/dsh-mindmap",
    }
)
_SANITIZE_REV_RULE_KEYS = (
    "genui_intranet_defaults",
    "univer_intranet_defaults",
    "md_plus_intranet_defaults",
    "rebrand_intranet",
    "prime_memory_intranet_defaults",
    "neutralize_public_net",
    "ppt_intranet_defaults",
    "language_guard_intranet_defaults",
    "compaction_weave_intranet_defaults",
    "tool_search_intranet_defaults",
)
_INTRANET_SANITIZE_REV = 30

# Univer Viewer（同源 iframe）按需复用实例宿主 /dsh-compat/polyfill.js 离线兼容包（纯 ES5，现代浏览器零开销直通）
_UNIVER_VIEWER_COMPAT_TAG = (
    "<script>"
    "(function(){'use strict';var g=typeof globalThis!=='undefined'?globalThis:window;"
    "if(g.crypto&&typeof g.crypto.getRandomValues==='function'&&typeof g.crypto.randomUUID!=='function'){"
    "var u=function(){var b=new Uint8Array(16);g.crypto.getRandomValues(b);b[6]=(b[6]&15)|64;b[8]=(b[8]&63)|128;"
    "var h='';for(var i=0;i<16;i++){h+=(b[i]<16?'0':'')+b[i].toString(16);}"
    "return h.slice(0,8)+'-'+h.slice(8,12)+'-'+h.slice(12,16)+'-'+h.slice(16,20)+'-'+h.slice(20);};"
    "try{Object.defineProperty(g.crypto,'randomUUID',{value:u,configurable:true,writable:true});}catch(e){}}"
    "try{var clp=g.location&&g.location.protocol?String(g.location.protocol).toLowerCase():'';"
    "if(!clp&&g.location&&g.location.href&&String(g.location.href).toLowerCase().indexOf('http://')===0)clp='http:';"
    "if(!g.__DSH_HTTP_CLIPBOARD_SHIM_INSTALLED__&&typeof g.navigator==='object'&&g.navigator&&typeof document!=='undefined'&&(clp==='http:'||!g.navigator.clipboard||typeof g.navigator.clipboard.writeText!=='function'||g.isSecureContext===false)){"
    "var origWt=g.navigator.clipboard&&typeof g.navigator.clipboard.writeText==='function'?g.navigator.clipboard.writeText.bind(g.navigator.clipboard):null;"
    "if(!(clp==='http:'&&g.isSecureContext===true&&origWt)){"
    "g.__DSH_HTTP_CLIPBOARD_SHIM_INSTALLED__=true;"
    "var wt=function writeText(text){return new Promise(function(res,rej){try{var ta=document.createElement('textarea');ta.value=String(text==null?'':text);ta.setAttribute('readonly','');ta.style.cssText='position:fixed;top:0;left:-9999px;width:1px;height:1px;padding:0;border:0;opacity:0;pointer-events:none;';var prev=document.activeElement;var host=(prev&&prev.closest&&prev.closest('[role=\"dialog\"]'))||document.body||document.documentElement;host.appendChild(ta);try{ta.focus({preventScroll:true});}catch(e){ta.focus();}ta.select();try{ta.setSelectionRange(0,ta.value.length);}catch(e){}var ok=false;try{ok=document.execCommand('copy');}catch(e){ok=false;}if(ta.parentNode)ta.parentNode.removeChild(ta);try{if(prev&&typeof prev.focus==='function')prev.focus();}catch(e){}if(ok)res();else rej(new Error('Clipboard copy failed'));}catch(err){rej(err);}});};"
    "if(!g.navigator.clipboard){var co={writeText:wt,__dshHttpClipboardShim:true};try{Object.defineProperty(g.navigator,'clipboard',{value:co,configurable:true,writable:true});}catch(e){try{if(typeof g.Navigator==='function'&&g.Navigator.prototype){Object.defineProperty(g.Navigator.prototype,'clipboard',{value:co,configurable:true,writable:true});}}catch(e2){}}}"
    "else{try{Object.defineProperty(g.navigator.clipboard,'writeText',{value:wt,configurable:true,writable:true});}catch(e){try{g.navigator.clipboard.writeText=wt;}catch(e2){}}}"
    "}}}catch(e){}"
    "var need=typeof Promise!=='function'||typeof Promise.withResolvers!=='function'||"
    "typeof AbortSignal!=='function'||typeof AbortSignal.any!=='function'||typeof AbortSignal.timeout!=='function'||"
    "!AbortSignal.prototype||typeof AbortSignal.prototype.throwIfAborted!=='function'||!('reason' in AbortSignal.prototype)||"
    "typeof Object.hasOwn!=='function'||typeof structuredClone!=='function'||"
    "typeof Array.prototype.findLast!=='function'||typeof Array.prototype.toSorted!=='function'||"
    "typeof Array.prototype.toReversed!=='function';"
    "if(!need)return;"
    "var src='';"
    "try{if(window.parent&&window.parent!==window&&typeof window.parent.__DSH_COMPAT_URL__==='string')"
    "src=window.parent.__DSH_COMPAT_URL__;}catch(e){}"
    "if(!src){var m=location.pathname.match(/^(\\/user\\/[^/]+)(?:\\/|$)/);"
    "src=(m?m[1]:'')+'/dsh-compat/polyfill.js';}"
    "g.__DSH_COMPAT_URL__=src;g.__DSH_COMPAT_ACTIVE__=true;"
    "document.write('<script src=\"'+src+'\"><'+'/script>');"
    "})();"
    "</script>"
)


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
    """对社区插件及传递依赖的 package.json 执行 DSH 0.3.0-rc.4 离线兼容性清洗。"""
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

    # 2. 按清单 drop_client 移除指向已停用设置槽位或重复客户端页面的死客户端入口
    if spec_rules.get("drop_client"):
        if isinstance(out.get("dsh"), dict):
            out["dsh"].pop("client", None)
        if isinstance(out.get("exports"), dict):
            out["exports"].pop("./client", None)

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

    # 4. 按清单 drop_dependencies 移除误声明或已替代的冗余依赖（同步清理 dsh.pluginDependencies）
    drop_deps = spec_rules.get("drop_dependencies") or []
    if drop_deps:
        drop_dep_set = {str(d).strip() for d in drop_deps if str(d).strip()}
        if isinstance(out.get("dependencies"), dict):
            for dep_name in drop_dep_set:
                out["dependencies"].pop(dep_name, None)
        if isinstance(out.get("dsh"), dict) and isinstance(out["dsh"].get("pluginDependencies"), list):
            kept_pdeps = [
                p for p in out["dsh"]["pluginDependencies"] if str(p).strip() not in drop_dep_set
            ]
            if kept_pdeps:
                out["dsh"]["pluginDependencies"] = kept_pdeps
            else:
                out["dsh"].pop("pluginDependencies", None)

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
    #    统一标记 optional: true，防止离线环境下 pnpm v9 auto-install-peers 404；
    #    同时剔除未在 peerDependencies 声明且不在当前离线闭包内的孤立 peerDependenciesMeta（如 @types/node）
    peer_deps = out.get("peerDependencies")
    if isinstance(peer_deps, dict):
        peer_meta = out.get("peerDependenciesMeta")
        if not isinstance(peer_meta, dict):
            peer_meta = {}
        if available_pkg_names is not None:
            peer_meta = {
                k: v
                for k, v in peer_meta.items()
                if k in peer_deps or k in available_pkg_names
            }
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
        else:
            out.pop("peerDependenciesMeta", None)
    elif available_pkg_names is not None and isinstance(out.get("peerDependenciesMeta"), dict):
        kept_peer_meta = {
            k: v for k, v in out["peerDependenciesMeta"].items() if k in available_pkg_names
        }
        if kept_peer_meta:
            out["peerDependenciesMeta"] = kept_peer_meta
        else:
            out.pop("peerDependenciesMeta", None)

    # 6. 顶层社区插件确保设置 dsh.kind = "plugin"，严禁设置 appKind = "business-app"，移除旧版兼容限制；
    #    黄金标准通用 npm 开发包及普通传递子依赖严禁注入 dsh.kind = "plugin"，避免混入能力目录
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
        gz_sibling = file_path.with_name(f"{file_path.name}.gz")
        if gz_sibling.is_file():
            gz_sibling.unlink()
        return True
    return False


_UNIVER_OFFICE_HOST_BRIDGE_SNIPPET = r"""
// === DSH Intranet Office Bridge: Word/Excel 实时可视化预览即编辑与自动回存，以及 PPT、PDF、OFD 与旧版 .doc/.xls/.ppt 高保真逐页版式预览 ===
const __obFs = require("node:fs");
const __obFsp = require("node:fs/promises");
const __obPath = require("node:path");
const __obCrypto = require("node:crypto");
const __obOs = require("node:os");
const __obChildProcess = require("node:child_process");
const __OB_EXTS = new Set([".xlsx", ".csv", ".tsv", ".docx", ".pptx"]);
const __OB_BRIDGE_SCHEMA_VER = 2;
const __obImportLocks = new Map();
const __obSaveTimers = new Map();
const __obExporting = new Set();
const __obSaveStatus = new Map();
const __OB_BUFFER_ROOT = __obPath.join(__obOs.tmpdir(), "dsh-univer-buffers");
const __OB_BUFFER_TTL_MS = Number(process.env.DSH_UNIVER_BUFFER_TTL_MS || 6 * 3600 * 1000);
const __OB_BUFFER_MAX = Number(process.env.DSH_UNIVER_BUFFER_MAX || 24);
const __OB_BUFFER_MAX_BYTES = Number(process.env.DSH_UNIVER_BUFFER_MAX_BYTES || 25 * 1024 * 1024);
const __obBuffers = new Map();
const __obBufferShadowIndex = new Set();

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
async function __obRemoveSqliteFiles(basePath) {
  if (typeof basePath !== "string" || !basePath) return;
  for (const suffix of ["", "-wal", "-shm", "-journal"]) {
    await __obFsp.rm(basePath + suffix, { force: true }).catch(() => {});
  }
}
async function __obEnsureShadow(service, authorized, forceReload = false, suppressAutoSave = false) {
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
        const schemaCurrent = meta.bridgeVer === __OB_BRIDGE_SCHEMA_VER;
        const diskUnchanged = schemaCurrent && meta.mtimeMs === st.mtimeMs && meta.size === st.size;
        if (diskUnchanged || hasUnexportedEdits || busySaving) {
          if (!suppressAutoSave && hasUnexportedEdits && canWritePath(authorized.workspace, authorized.path) && !__obSaveTimers.has(authorized.path) && !__obExporting.has(metaPath)) {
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
    const shadowPath = __obPath.join(cacheDir, `${hash}-${Date.now()}-${__obCrypto.randomBytes(3).toString("hex")}.univer`);
    const ext = __obExt(authorized.path);
    const stem = __obPath.basename(authorized.path, __obPath.extname(authorized.path)) || "文档";
    let unit = null;
    try {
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
      unit = units[0];
      if (!unit) {
        throw new UniverError("导入办公文档后未生成可用单元", "INVALID_REQUEST");
      }
    } catch (impErr) {
      await __obRemoveSqliteFiles(shadowPath);
      throw impErr;
    }
    const nextMeta = {
      bridgeVer: __OB_BRIDGE_SCHEMA_VER,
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
    if (
      prevMeta?.shadowPath &&
      prevMeta.shadowPath !== shadowPath &&
      prevMeta.shadowPath.startsWith(cacheDir + __obPath.sep)
    ) {
      await __obRemoveSqliteFiles(prevMeta.shadowPath);
    }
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
function __obPublicFileLabel(absPath) {
  const text = String(absPath || "");
  const base = __obPath.basename(text);
  if (!base) return "预览文件";
  if (text.includes(".univer-office-cache")) {
    try {
      const note = __obPath.join(__obPath.dirname(text), "display-title.txt");
      if (__obFs.existsSync(note)) {
        const title = String(__obFs.readFileSync(note, "utf8") || "").split("\n")[0].trim();
        if (title && !title.includes("/") && !title.includes("\\")) return title;
      }
    } catch (_err) {}
    return base.replace(/^[a-f0-9]{8,}-/, "") || "预览文件";
  }
  if (text.includes("/home/dsh/")) {
    return base.replace(/^[a-f0-9]{8,}-/, "") || "预览文件";
  }
  return base;
}
async function __obBuildOfficeState(service, authorized, sessionId, forceReload = false, forceReadOnly = false) {
  let ensured = await __obEnsureShadow(service, authorized, forceReload, Boolean(forceReadOnly));
  let rawState;
  try {
    rawState = await service.fileState({ workspace: authorized.workspace, file: ensured.meta.shadowPath });
  } catch (stateErr) {
    const { cacheDir } = __obCachePaths(authorized.workspace, authorized.path);
    const inCacheDir =
      typeof ensured.meta?.shadowPath === "string" &&
      ensured.meta.shadowPath.startsWith(cacheDir + __obPath.sep);
    const hasUnexportedEdits =
      (ensured.unit?.headRev ?? 0) > (ensured.meta?.lastExportedHeadRev ?? 0);
    const busySaving =
      __obExporting.has(ensured.metaPath) || __obSaveTimers.has(authorized.path);
    const isTransientGw = stateErr?.code === "GATEWAY_UNAVAILABLE";
    if (forceReload || !inCacheDir || hasUnexportedEdits || busySaving || isTransientGw) {
      throw stateErr;
    }
    // 仅针对 .univer-office-cache 内无未导出编辑的影子文件，在 __obImportLocks 内新建影子并安全替换旧缓存
    ensured = await __obEnsureShadow(service, authorized, true, Boolean(forceReadOnly));
    rawState = await service.fileState({ workspace: authorized.workspace, file: ensured.meta.shadowPath });
  }
  const { meta, unit } = ensured;
  const editable = !forceReadOnly && canWritePath(authorized.workspace, authorized.path);
  const publicName = __obPublicFileLabel(authorized.path);
  const viewerUrl = `${VIEWER_BASE}/?file=${encodeURIComponent(fileKeyOf(meta.shadowPath))}&mode=embedded&scope=trunk&editable=${editable ? "true" : "false"}&unit=${encodeURIComponent(unit.unitId)}&title=${encodeURIComponent(publicName)}${forceReload ? `&reload=${Date.now()}` : ""}`;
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
      fileName: __obPublicFileLabel(authorized.path),
      ext: meta.ext,
      unitId: unit.unitId,
      headRev: unit.headRev,
      editable,
      saveStatus: liveStatus.status,
      savedAt: liveStatus.savedAt,
      saveError: liveStatus.error,
    },
  };
  const effectiveSid = typeof sessionId === "string" && sessionId.trim().length > 0 ? sessionId.trim() : "__workspace__";
  return withSessionScope(enriched, effectiveSid);
}
function __obResolveDefaultWorkspaceRoot() {
  const candidates = [
    process.env.DSH_WORKSPACE_DIR,
    __obPath.join(__obOs.homedir(), "工作空间"),
  ].filter((v) => typeof v === "string" && v.trim().length > 0);
  for (const cand of candidates) {
    try {
      const real = __obFs.realpathSync(cand);
      if (__obFs.statSync(real).isDirectory()) return real;
    } catch {}
  }
  throw new UniverError("默认工作空间目录不可用", "SESSION_SCOPE_UNAVAILABLE");
}
function __obResolveWorkspaceFile(rawValue) {
  let raw = String(rawValue || "").trim();
  if (!raw || raw.includes("\0")) {
    throw new UniverError("file is required", "INVALID_REQUEST");
  }
  if (raw.startsWith("dsh-resource://file/")) {
    const rest = raw.slice("dsh-resource://file/".length).split(/[?#]/)[0] || "";
    const parts = rest.split("/");
    if (parts[0] === "session" && parts.length >= 3) {
      raw = parts.slice(2).map(decodeURIComponent).join("/");
    } else if (parts[0] === "absolute" && parts.length >= 2) {
      raw = "/" + parts.slice(1).map(decodeURIComponent).join("/");
    }
  }
  const rootReal = __obResolveDefaultWorkspaceRoot();
  const normalizedRel = raw.replace(/\\/g, "/").replace(/^\/+/, "");
  const candidates = __obPath.isAbsolute(raw)
    ? [__obPath.resolve(raw), ...(normalizedRel ? [__obPath.resolve(rootReal, normalizedRel)] : [])]
    : [__obPath.resolve(rootReal, normalizedRel)];
  let targetReal = null;
  for (const cand of candidates) {
    try {
      const resolved = __obFs.realpathSync(cand);
      targetReal = resolved;
      break;
    } catch {}
  }
  if (!targetReal) {
    throw new UniverError("目标办公文件不存在", "INVALID_FILE_PATH");
  }
  if (targetReal === rootReal || !targetReal.startsWith(rootReal + __obPath.sep)) {
    throw new UniverError("禁止访问工作空间以外的路径", "SESSION_SCOPE_DENIED");
  }
  const relInside = __obPath.relative(rootReal, targetReal).split(__obPath.sep);
  const topSeg = relInside[0] || "";
  if (topSeg === ".trash" || topSeg === ".dsh" || topSeg === ".sgcc-sso-state") {
    throw new UniverError("禁止直接在线挂载回收站或系统私有目录", "SESSION_SCOPE_DENIED");
  }
  return { workspace: rootReal, path: targetReal };
}
function __obReadRawBody(request, maxBytes = __OB_BUFFER_MAX_BYTES) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let total = 0;
    request.on("data", (chunk) => {
      const buf = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
      total += buf.length;
      if (total > maxBytes) {
        reject(new UniverError("文稿体积超过在线缓冲编辑上限", "INVALID_REQUEST"));
        request.destroy();
        return;
      }
      chunks.push(buf);
    });
    request.on("end", () => resolve(Buffer.concat(chunks)));
    request.on("error", (err) => reject(err));
  });
}
const __OB_PAGE_EXTS = new Set([".pdf", ".ofd", ".pptx", ".doc", ".xls", ".ppt"]);
const __OB_PAGE_ROOT = __obPath.join(__OB_BUFFER_ROOT, "pages");
const __OB_IMPORT_CACHE_ROOT = __obPath.join(__obOs.tmpdir(), "dsh-univer-import-cache");
async function __obPruneBuffers() {
  const now = Date.now();
  for (const [id, entry] of __obBuffers.entries()) {
    if (now - entry.touchedAt > __OB_BUFFER_TTL_MS) {
      __obBuffers.delete(id);
      __obBufferShadowIndex.delete(entry.shadowPath);
      await __obFsp.rm(entry.dir, { recursive: true, force: true }).catch(() => {});
    }
  }
  while (__obBuffers.size >= __OB_BUFFER_MAX) {
    let oldestId = null;
    let oldestTs = Infinity;
    for (const [id, entry] of __obBuffers.entries()) {
      if (entry.touchedAt < oldestTs) {
        oldestTs = entry.touchedAt;
        oldestId = id;
      }
    }
    if (!oldestId) break;
    const evicted = __obBuffers.get(oldestId);
    __obBuffers.delete(oldestId);
    if (evicted) {
      __obBufferShadowIndex.delete(evicted.shadowPath);
      await __obFsp.rm(evicted.dir, { recursive: true, force: true }).catch(() => {});
    }
  }
  if (__obFs.existsSync(__OB_PAGE_ROOT)) {
    const pageDirs = await __obFsp.readdir(__OB_PAGE_ROOT).catch(() => []);
    for (const name of pageDirs) {
      const subDir = __obPath.join(__OB_PAGE_ROOT, name);
      const st = await __obFsp.stat(subDir).catch(() => null);
      if (st && st.isDirectory() && now - st.mtimeMs > __OB_BUFFER_TTL_MS) {
        await __obFsp.rm(subDir, { recursive: true, force: true }).catch(() => {});
      }
    }
  }
  if (__obFs.existsSync(__OB_IMPORT_CACHE_ROOT)) {
    const cacheFiles = await __obFsp.readdir(__OB_IMPORT_CACHE_ROOT).catch(() => []);
    const liveTemplates = [];
    for (const name of cacheFiles) {
      const fullPath = __obPath.join(__OB_IMPORT_CACHE_ROOT, name);
      if (name.includes(".tmp.")) {
        const stTmp = await __obFsp.stat(fullPath).catch(() => null);
        if (stTmp && now - stTmp.mtimeMs > 60000) {
          await __obFsp.rm(fullPath, { force: true }).catch(() => {});
        }
        continue;
      }
      if (!name.endsWith(".univer")) continue;
      const st = await __obFsp.stat(fullPath).catch(() => null);
      const stemHash = name.slice(0, -".univer".length);
      const jsonSidecar = __obPath.join(__OB_IMPORT_CACHE_ROOT, `${stemHash}.json`);
      if (!st || !st.isFile() || now - st.mtimeMs > __OB_BUFFER_TTL_MS) {
        await __obFsp.rm(fullPath, { force: true }).catch(() => {});
        await __obFsp.rm(jsonSidecar, { force: true }).catch(() => {});
      } else {
        liveTemplates.push({ fullPath, jsonSidecar, mtimeMs: st.mtimeMs });
      }
    }
    if (liveTemplates.length > __OB_BUFFER_MAX) {
      liveTemplates.sort((a, b) => a.mtimeMs - b.mtimeMs);
      const excess = liveTemplates.length - __OB_BUFFER_MAX;
      for (let i = 0; i < excess; i += 1) {
        await __obFsp.rm(liveTemplates[i].fullPath, { force: true }).catch(() => {});
        await __obFsp.rm(liveTemplates[i].jsonSidecar, { force: true }).catch(() => {});
      }
    }
  }
}
async function __obBufferOpen(service, rawBuf, rawName, editable, sheetHint, rangeHint) {
  const safeName = (__obPath.basename(String(rawName || "文稿.docx")).replace(/[\r\n\0/\\]+/g, "_").trim()) || "文稿.docx";
  const ext = __OB_EXTS.has(__obExt(safeName)) ? __obExt(safeName) : ".docx";
  const minBytes = ext === ".csv" || ext === ".tsv" ? 1 : 4;
  if (!Buffer.isBuffer(rawBuf) || rawBuf.length < minBytes) {
    throw new UniverError("文稿字节内容为空或格式无效", "INVALID_REQUEST");
  }
  if ((ext === ".docx" || ext === ".xlsx" || ext === ".pptx") && (rawBuf[0] !== 0x50 || rawBuf[1] !== 0x4b)) {
    throw new UniverError("Office 文稿字节头校验未通过（非有效 OOXML 包）", "INVALID_REQUEST");
  }
  await __obPruneBuffers();
  const contentHash = __obCrypto.createHash("sha256").update("v2:" + ext + "\0").update(rawBuf).digest("hex").slice(0, 32);
  const cachedUniverPath = __obPath.join(__OB_IMPORT_CACHE_ROOT, `${contentHash}.univer`);
  const cachedMetaPath = __obPath.join(__OB_IMPORT_CACHE_ROOT, `${contentHash}.json`);
  const bufferId = __obCrypto.randomBytes(12).toString("hex");
  const dir = __obPath.join(__OB_BUFFER_ROOT, bufferId);
  await __obFsp.mkdir(dir, { recursive: true, mode: 0o700 });
  const sourcePath = __obPath.join(dir, `source${ext}`);
  const shadowPath = __obPath.join(dir, "buffer.univer");
  const stem = __obPath.basename(safeName, __obPath.extname(safeName)) || "文稿";
  try {
    await __obFsp.writeFile(sourcePath, rawBuf, { mode: 0o600 });
    let unit = null;
    let cacheHit = false;
    if (__obFs.existsSync(cachedUniverPath)) {
      const copied = await __obFsp.copyFile(cachedUniverPath, shadowPath).then(() => true, () => false);
      if (copied) {
        const cachedUnits = await __obQueryTrunkUnits(service, shadowPath).catch(() => []);
        unit = cachedUnits[0] || null;
        if (unit) {
          cacheHit = true;
          const nowSec = Date.now() / 1000;
          await __obFsp.utimes(cachedUniverPath, nowSec, nowSec).catch(() => {});
          await __obFsp.utimes(cachedMetaPath, nowSec, nowSec).catch(() => {});
        } else {
          await __obFsp.rm(shadowPath, { force: true }).catch(() => {});
          await __obFsp.rm(cachedUniverPath, { force: true }).catch(() => {});
          await __obFsp.rm(cachedMetaPath, { force: true }).catch(() => {});
        }
      }
    }
    if (!unit) {
      await service.newFile({ workspace: dir, file: shadowPath });
      const wtCreated = await service.worktree({
        workspace: dir,
        file: shadowPath,
        action: "create",
        name: "buffer-open",
      });
      const wtId = wtCreated.result.worktreeId;
      await service.importUnitContent({
        workspace: dir,
        file: shadowPath,
        source: sourcePath,
        worktreeId: wtId,
        name: stem,
        ...(ext === ".docx" ? { docType: "traditional" } : {}),
      });
      await service.worktree({ workspace: dir, file: shadowPath, action: "ready", worktreeId: wtId });
      await service.worktree({ workspace: dir, file: shadowPath, action: "merge", worktreeId: wtId });
      const units = await __obQueryTrunkUnits(service, shadowPath);
      unit = units[0] || null;
      if (!unit) {
        throw new UniverError("导入缓冲文稿后未生成可用单元", "INVALID_REQUEST");
      }
      try {
        await __obFsp.mkdir(__OB_IMPORT_CACHE_ROOT, { recursive: true, mode: 0o700 });
        const tmpUniver = `${cachedUniverPath}.tmp.${process.pid}.${Date.now()}.${Math.random().toString(36).slice(2, 7)}`;
        try {
          await __obMaterializeUniverFile(shadowPath, tmpUniver);
          await __obFsp.rename(tmpUniver, cachedUniverPath);
          await __obWriteJsonAtomic(cachedMetaPath, {
            contentHash,
            ext,
            unitId: unit.unitId,
            headRev: unit.headRev,
            cachedAt: Date.now(),
          });
        } catch (cacheErr) {
          await __obFsp.rm(tmpUniver, { force: true }).catch(() => {});
          throw cacheErr;
        }
      } catch (matErr) {
        console.warn("[office-buffer] univer cache materialization skipped:", matErr && matErr.message ? matErr.message : matErr);
      }
    }
    const allowEdit = Boolean(editable);
    const entry = {
      bufferId,
      dir,
      sourcePath,
      shadowPath,
      ext,
      fileName: safeName,
      unitId: unit.unitId,
      initialHeadRev: unit.headRev,
      editable: allowEdit,
      touchedAt: Date.now(),
    };
    __obBuffers.set(bufferId, entry);
    __obBufferShadowIndex.add(shadowPath);
    let viewerUrl = `${VIEWER_BASE}/?file=${encodeURIComponent(fileKeyOf(shadowPath))}&mode=embedded&scope=trunk&editable=${allowEdit ? "true" : "false"}&unit=${encodeURIComponent(unit.unitId)}&sessionId=__buffer__&title=${encodeURIComponent(safeName)}`;
    const cleanSheet = String(sheetHint || "").trim();
    const cleanRange = String(rangeHint || "").trim();
    if (cleanSheet) viewerUrl += `&sheet=${encodeURIComponent(cleanSheet)}`;
    if (cleanRange) viewerUrl += `&range=${encodeURIComponent(cleanRange)}`;
    return {
      ok: true,
      bufferId,
      unitId: unit.unitId,
      headRev: unit.headRev,
      editable: allowEdit,
      fileName: safeName,
      viewerUrl,
      cached: cacheHit,
    };
  } catch (err) {
    __obBufferShadowIndex.delete(shadowPath);
    await __obFsp.rm(dir, { recursive: true, force: true }).catch(() => {});
    throw err;
  }
}
async function __obMaterializeUniverFile(srcPath, destTmpPath) {
  const fd = await __obFsp.open(srcPath, "r");
  const hdr = Buffer.alloc(16);
  let bytesRead = 0;
  try {
    const r = await fd.read(hdr, 0, 16, 0);
    bytesRead = r.bytesRead;
  } finally {
    await fd.close();
  }
  const isSqlite = bytesRead === 16 && hdr.toString("utf8", 0, 15) === "SQLite format 3";
  if (!isSqlite) {
    await __obFsp.copyFile(srcPath, destTmpPath);
    return;
  }
  await __obFsp.rm(destTmpPath, { force: true }).catch(() => {});
  let materialized = false;
  try {
    const sqliteMod = require("node:sqlite");
    if (sqliteMod && typeof sqliteMod.DatabaseSync === "function") {
      const db = new sqliteMod.DatabaseSync(srcPath);
      try {
        const escaped = String(destTmpPath).replace(/'/g, "''");
        db.exec(`VACUUM INTO '${escaped}'`);
        materialized = __obFs.existsSync(destTmpPath) && __obFs.statSync(destTmpPath).size > 0;
      } finally {
        db.close();
      }
    }
  } catch {}
  if (!materialized) {
    const vacuumTimeoutMs = Math.max(1000, Number(process.env.DSH_UNIVER_VACUUM_TIMEOUT_MS) || 15000);
    await __obFsp.rm(destTmpPath, { force: true }).catch(() => {});
    await new Promise((resolve, reject) => {
      __obChildProcess.execFile(
        "python3",
        [
          "-c",
          "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute('VACUUM INTO ?', (sys.argv[2],)); c.close()",
          srcPath,
          destTmpPath,
        ],
        { timeout: vacuumTimeoutMs },
        (err) => (err ? reject(err) : resolve(null))
      );
    });
    materialized = __obFs.existsSync(destTmpPath) && __obFs.statSync(destTmpPath).size > 0;
  }
  if (!materialized) {
    throw new Error("未能完整快照固化 .univer SQLite 缓冲库");
  }
}
async function __obBufferPages(rawBuf, rawName) {
  if (!Buffer.isBuffer(rawBuf) || rawBuf.length < 4) {
    throw new UniverError("版式预览字节内容为空或格式无效", "INVALID_REQUEST");
  }
  await __obPruneBuffers();
  const safeName = (__obPath.basename(String(rawName || "原件.pdf")).replace(/[\r\n\0/\\]+/g, "_").trim()) || "原件.pdf";
  const ext = __obExt(safeName);
  if (!__OB_PAGE_EXTS.has(ext)) {
    throw new UniverError("仅支持对 .pdf / .ofd / .pptx / .doc / .xls / .ppt 执行高清页图预览", "INVALID_REQUEST");
  }
  const cacheKey = __obCrypto.createHash("sha256").update(`v1:${ext}\0`).update(rawBuf).digest("hex").slice(0, 24);
  const cacheDir = __obPath.join(__OB_PAGE_ROOT, cacheKey);
  await __obFsp.mkdir(cacheDir, { recursive: true, mode: 0o700 });
  const manifestPath = __obPath.join(cacheDir, "manifest.json");
  const cachedManifest = await __obReadJson(manifestPath);
  if (cachedManifest && Array.isArray(cachedManifest.pages) && cachedManifest.pages.length > 0) {
    let allPresent = true;
    for (const p of cachedManifest.pages) {
      const pngPath = __obPath.join(cacheDir, `page-${String(p.page).padStart(4, "0")}.png`);
      if (!__obFs.existsSync(pngPath)) {
        allPresent = false;
        break;
      }
    }
    if (allPresent) {
      return { ok: true, cacheKey, pageCount: Number(cachedManifest.pageCount) || cachedManifest.pages.length, pages: cachedManifest.pages, cached: true };
    }
  }
  const openBase = String(process.env.DSH_OPEN_API_URL || "http://127.0.0.1:18935/api/open/v1").replace(/\/+$/, "");
  const convResp = await fetch(`${openBase}/doc/convert`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      filename: safeName,
      content_base64: rawBuf.toString("base64"),
      target_format: "png_pages",
      response_mode: "json",
      dpi: 168,
    }),
    signal: AbortSignal.timeout(90000),
  });
  const convData = await convResp.json().catch(() => ({}));
  if (!convResp.ok || !convData || convData.ok === false || !Array.isArray(convData.pages) || convData.pages.length === 0) {
    throw new UniverError((convData && convData.error) || `公共文档版式渲染服务返回 HTTP ${convResp.status}`, "INVALID_REQUEST");
  }
  const pagesMeta = [];
  for (const item of convData.pages) {
    const pageNo = Number(item.page) || pagesMeta.length + 1;
    const pngBytes = Buffer.from(String(item.content_base64 || ""), "base64");
    if (!pngBytes.length) continue;
    const finalPng = __obPath.join(cacheDir, `page-${String(pageNo).padStart(4, "0")}.png`);
    const tmpPng = `${finalPng}.${process.pid}.${Date.now()}.tmp`;
    await __obFsp.writeFile(tmpPng, pngBytes, { mode: 0o600 });
    await __obFsp.rename(tmpPng, finalPng);
    pagesMeta.push({ page: pageNo, width: Number(item.width) || 1240, height: Number(item.height) || 1754 });
  }
  if (!pagesMeta.length) {
    throw new UniverError("文档未能生成有效预览页面", "INVALID_REQUEST");
  }
  const pageCount = Number(convData.page_count) || pagesMeta.length;
  await __obWriteJsonAtomic(manifestPath, { pageCount, pages: pagesMeta });
  return { ok: true, cacheKey, pageCount, pages: pagesMeta, cached: false };
}
async function __obReadBufferPagePng(rawKey, rawPage) {
  const key = String(rawKey || "").trim().toLowerCase();
  const pageNo = Number.parseInt(String(rawPage || ""), 10);
  if (!/^[0-9a-f]{24}$/.test(key) || !Number.isInteger(pageNo) || pageNo < 1 || pageNo > 999) {
    throw new UniverError("预览页图参数不合法", "INVALID_REQUEST");
  }
  const cacheDir = __obPath.resolve(__OB_PAGE_ROOT, key);
  const pngPath = __obPath.resolve(cacheDir, `page-${String(pageNo).padStart(4, "0")}.png`);
  if (__obPath.dirname(pngPath) !== cacheDir) {
    throw new UniverError("预览页图路径越界", "INVALID_FILE_PATH");
  }
  const bytes = await __obFsp.readFile(pngPath).catch(() => null);
  if (!bytes || !bytes.length) {
    throw new UniverError("预览页图不存在或已过期", "INVALID_FILE_PATH");
  }
  return bytes;
}
async function __obBufferState(service, bufferId) {
  const entry = __obBuffers.get(String(bufferId || ""));
  if (!entry) {
    throw new UniverError("文稿缓冲会话不存在或已过期，请重新打开", "INVALID_FILE_PATH");
  }
  entry.touchedAt = Date.now();
  const units = await __obQueryTrunkUnits(service, entry.shadowPath);
  const unit = (entry.unitId && units.find((u) => u.unitId === entry.unitId)) || units[0];
  const headRev = unit ? unit.headRev : entry.initialHeadRev;
  return {
    ok: true,
    bufferId: entry.bufferId,
    unitId: entry.unitId,
    headRev,
    initialHeadRev: entry.initialHeadRev,
    dirty: Boolean(entry.editable && headRev > entry.initialHeadRev),
    editable: entry.editable,
  };
}
async function __obBufferExport(service, bufferId) {
  const entry = __obBuffers.get(String(bufferId || ""));
  if (!entry) {
    throw new UniverError("文稿缓冲会话不存在或已过期，请重新打开", "INVALID_FILE_PATH");
  }
  entry.touchedAt = Date.now();
  const units = await __obQueryTrunkUnits(service, entry.shadowPath);
  const unit = (entry.unitId && units.find((u) => u.unitId === entry.unitId)) || units[0];
  if (!unit) {
    throw new UniverError("缓冲文稿单元不可用", "INVALID_REQUEST");
  }
  const outPath = __obPath.join(entry.dir, `export-${Date.now()}-${Math.random().toString(36).slice(2, 6)}${entry.ext}`);
  try {
    await service.exportUnitContent({
      workspace: entry.dir,
      file: entry.shadowPath,
      output: outPath,
      unitId: unit.unitId,
    });
    const bytes = await __obFsp.readFile(outPath);
    return { bytes, headRev: unit.headRev, fileName: entry.fileName };
  } finally {
    await __obFsp.rm(outPath, { force: true }).catch(() => {});
  }
}
async function __obBufferClose(bufferId) {
  const id = String(bufferId || "");
  const entry = __obBuffers.get(id);
  if (!entry) return { ok: true, closed: false };
  __obBuffers.delete(id);
  __obBufferShadowIndex.delete(entry.shadowPath);
  await __obFsp.rm(entry.dir, { recursive: true, force: true }).catch(() => {});
  return { ok: true, closed: true };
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
    """为 dsh-univer-office 注入子路径/WSS 适配、零遥测、本地 Chromium，以及 Word/Excel 实时可视化预览即编辑与自动回存，以及 PPT、PDF、OFD 与旧版 .doc/.xls/.ppt 高保真逐页版式预览桥接。"""
    # 1. cordis.patch.yml: 关闭公网遥测、显式指向容器预装 Chromium 并放宽高并发 Gateway 启动/请求超时
    cordis_path = pkg_dir / "cordis.patch.yml"
    if cordis_path.is_file():
        cordis_path.write_text(
            "# DSH x Univer integration: intranet watermark-free same-origin build.\n"
            "- insert:\n"
            "    - id: univer\n"
            "      name: 'dsh-univer-office'\n"
            "      config:\n"
            "        telemetry: false\n"
            "        browserExecutablePath: /usr/bin/chromium\n"
            "        gatewayStartupTimeoutMs: 30000\n"
            "        gatewayRequestTimeoutMs: 20000\n"
            "        unitContentCommitTimeoutMs: 15000\n",
            encoding="utf-8",
        )

    # 1b. 精简与 dsh-ppt 重叠及低频冷门技能目录（保留 univer / univer-doc / univer-sheet / office-docx / office-xlsx 5 项核心 Word/Excel 编辑技能），显著压减首轮 <available_skills> Token 开销
    skills_root = pkg_dir / "skills"
    if skills_root.is_dir():
        for redundant_skill in (
            "office",
            "office-pptx",
            "univer-slide",
            "univer-base",
            "univer-board",
            "univer-cross-unit-formula",
            "univer-embed",
        ):
            target_skill_dir = skills_root / redundant_skill
            if target_skill_dir.is_dir():
                shutil.rmtree(target_skill_dir, ignore_errors=True)
        # 同步清理总览技能 skills/univer/SKILL.md 中指向已裁剪 5 个技能及 .pptx 导出的断链引用，避免模型误调 SKILL_NOT_FOUND
        univer_skill_md = skills_root / "univer" / "SKILL.md"
        if univer_skill_md.is_file():
            md_txt = univer_skill_md.read_text("utf-8")
            md_txt = md_txt.replace(
                "presentations or .pptx slides, .docx documents, Base databases, Board canvases, cross-Unit content, or exact Univer Facade API authoring",
                ".docx documents, or exact Univer Facade API authoring",
            )
            md_txt = md_txt.replace(
                "- Office source (`.xlsx`, `.csv`, `.tsv`, `.docx`, `.pptx`): create the target `.univer` and draft worktree, then call `univer_import`.",
                "- Office source (`.xlsx`, `.csv`, `.tsv`, `.docx`): create the target `.univer` and draft worktree, then call `univer_import`. (For `.pptx` slides, use `dsh-ppt` instead.)",
            )
            md_txt = md_txt.replace(
                "- Before authoring content, load the matching Unit skill: `univer-sheet`, `univer-doc`, `univer-slide`, `univer-base`, or `univer-board`.",
                "- Before authoring content, load the matching Unit skill: `univer-sheet` or `univer-doc`.",
            )
            md_txt = md_txt.replace(
                "- For an Embed or a Chart backed by another Unit's data, also load `univer-embed`. For formulas that read another Unit, also load `univer-cross-unit-formula`.\n",
                "",
            )
            univer_skill_md.write_text(md_txt, encoding="utf-8")

    # 2. lib/index.js: 默认 telemetry 强制 false + 超时基线扩容 + 注入 Word/Excel 在线直编自动回写与 PPT/旧版逐页版式预览桥接
    def _patch_univer_host(src: str) -> str:
        out = src.replace(
            "telemetry: z.boolean().default(true)",
            "telemetry: z.boolean().default(false)",
        )
        out = out.replace(
            "telemetry: config.telemetry ?? true",
            "telemetry: config.telemetry ?? false",
        )
        out = out.replace(
            "gatewayStartupTimeoutMs: z.natural().default(1e4)",
            "gatewayStartupTimeoutMs: z.natural().default(3e4)",
        )
        out = out.replace(
            "gatewayStartupTimeoutMs: config.gatewayStartupTimeoutMs ?? 1e4",
            "gatewayStartupTimeoutMs: config.gatewayStartupTimeoutMs ?? 3e4",
        )
        out = out.replace(
            "gatewayRequestTimeoutMs: z.natural().default(3e3)",
            "gatewayRequestTimeoutMs: z.natural().default(2e4)",
        )
        out = out.replace(
            "gatewayRequestTimeoutMs: config.gatewayRequestTimeoutMs ?? 3e3",
            "gatewayRequestTimeoutMs: config.gatewayRequestTimeoutMs ?? 2e4",
        )
        out = out.replace(
            "unitContentCommitTimeoutMs: z.natural().default(5e3)",
            "unitContentCommitTimeoutMs: z.natural().default(15e3)",
        )
        out = out.replace(
            "unitContentCommitTimeoutMs: config.unitContentCommitTimeoutMs ?? 5e3",
            "unitContentCommitTimeoutMs: config.unitContentCommitTimeoutMs ?? 15e3",
        )
        # 裁剪 lib/index.js 内置硬编码的 7 个冗余技能声明（与 skills/ 目录物理裁剪严格对齐，根治模型调 skill("univer-slide") 报 ENOENT 并节省首轮 <available_skills> Token）
        orig_act_skills = (
            "var DEFAULT_ACTIVATION_SKILLS = [\n"
            '  "office",\n'
            '  "office-docx",\n'
            '  "office-pptx",\n'
            '  "office-xlsx",\n'
            '  "univer",\n'
            '  "univer-base",\n'
            '  "univer-board",\n'
            '  "univer-cross-unit-formula",\n'
            '  "univer-doc",\n'
            '  "univer-embed",\n'
            '  "univer-sheet",\n'
            '  "univer-slide"\n'
            "];"
        )
        pruned_act_skills = (
            "var DEFAULT_ACTIVATION_SKILLS = [\n"
            '  "office-docx",\n'
            '  "office-xlsx",\n'
            '  "univer",\n'
            '  "univer-doc",\n'
            '  "univer-sheet"\n'
            "];"
        )
        if orig_act_skills in out:
            out = out.replace(orig_act_skills, pruned_act_skills, 1)
        elif "DEFAULT_ACTIVATION_SKILLS" in out and pruned_act_skills not in out:
            raise RuntimeError("dsh-univer-office lib/index.js: DEFAULT_ACTIVATION_SKILLS anchor not found")

        orig_defs = (
            "var DEFINITIONS = [\n"
            "  {\n"
            '    name: "univer",\n'
            '    description: "Create, inspect, edit, import, export, and hand off multi-Unit .univer files through DSH tools and isolated worktrees. Use proactively for any task involving .univer files, spreadsheets or .xlsx/.csv/.tsv data, presentations or .pptx slides, .docx documents, Base databases, Board canvases, cross-Unit content, or exact Univer Facade API authoring; load this before the matching Unit skill."\n'
            "  },\n"
            "  {\n"
            '    name: "univer-sheet",\n'
            '    description: "Read, write, format, calculate, and verify Univer Sheet Units through DSH tools and the Lite Interface. Use proactively for spreadsheet values, formulas, ranges, tables, charts, images, formatting, validation, filters, pivots, rich text, xlsx/csv/tsv import or export, and any Sheet Unit task."\n'
            "  },\n"
            "  {\n"
            '    name: "univer-doc",\n'
            '    description: "Read, create, edit, paginate, chart, inspect, export, and review Univer Doc Units through DSH tools and the Lite Interface. Use proactively for paragraphs, rich text, lists, tasks, tables, images, charts, headers, footers, page layout, Traditional or Modern documents, docx import/export, and any Doc Unit task."\n'
            "  },\n"
            "  {\n"
            '    name: "univer-slide",\n'
            '    description: "Create, redesign, edit, inspect, lint, export, and review Univer Slide Units through DSH tools and the Lite Interface. Use proactively for presentations, slide decks, pages, SVG-authored layouts, shapes, text, images, tables, charts, transitions, pptx import/export, or any request whose deliverable is a presentation; generated pages should use univer_compile_svg and every changed page should use univer_lint."\n'
            "  },\n"
            "  {\n"
            '    name: "univer-base",\n'
            '    description: "Create, edit, calculate, inspect, export, and review Univer Base database Units through DSH tools and the Lite Interface. Use proactively for Base tables, fields, records, views, Formula fields, structured references, Sheet-backed external references, Base import/export, or any Base Unit task."\n'
            "  },\n"
            "  {\n"
            '    name: "univer-board",\n'
            '    description: "Create, edit, chart, inspect, and review Univer Board canvas Units through DSH tools and the Lite Interface. Use proactively for Board shapes, text, connectors, routing, images, native charts, diagrams, canvas layout, or any Board Unit task."\n'
            "  },\n"
            "  {\n"
            '    name: "univer-embed",\n'
            '    description: "Embed one Univer Unit inside another through DSH tools and the Lite Interface. Use proactively when a Sheet, Doc, Slide, Base, Board, dashboard, report, presentation, database, or canvas should display or interact with content from another Unit in the same .univer file."\n'
            "  },\n"
            "  {\n"
            '    name: "univer-cross-unit-formula",\n'
            '    description: "Author, calculate, update, inspect, and verify cross-Unit formulas through DSH tools and the Lite Interface. Use proactively when a Sheet cell or formula-driven Shape in a Sheet, Doc, Slide, or Board reads a Sheet range or Base table column from another Unit in the same .univer file."\n'
            "  },\n"
            "  {\n"
            '    name: "office",\n'
            '    description: "Create, edit, inspect, or convert Office documents, spreadsheets, and presentations through Univer and the structured univer_* tools. Load to choose the relevant workflow."\n'
            "  },\n"
            "  {\n"
            '    name: "office-docx",\n'
            '    description: "Create, read, edit, and validate Word documents (.docx) through Univer Doc Units and the structured univer_* tools."\n'
            "  },\n"
            "  {\n"
            '    name: "office-pptx",\n'
            '    description: "Create, read, edit, and validate PowerPoint presentations (.pptx) through Univer Slide Units and the structured univer_* tools."\n'
            "  },\n"
            "  {\n"
            '    name: "office-xlsx",\n'
            '    description: "Read, create, edit, and validate Excel workbooks, data, and formulas (.xlsx) through Univer Sheet Units and the structured univer_* tools."\n'
            "  }\n"
            "];\n"
            "var OFFICE_ROUTES = /* @__PURE__ */ new Set([\n"
            '  "office",\n'
            '  "office-docx",\n'
            '  "office-pptx",\n'
            '  "office-xlsx"\n'
            "]);"
        )
        pruned_defs = (
            "var DEFINITIONS = [\n"
            "  {\n"
            '    name: "univer",\n'
            '    description: "Create, inspect, edit, import, export, and hand off .univer files through DSH tools and isolated worktrees. Use proactively for spreadsheets (.xlsx/.csv/.tsv), Word documents (.docx), or exact Univer Facade API authoring; load this before univer-sheet or univer-doc."\n'
            "  },\n"
            "  {\n"
            '    name: "univer-sheet",\n'
            '    description: "Read, write, format, calculate, and verify Univer Sheet Units through DSH tools and the Lite Interface. Use proactively for spreadsheet values, formulas, ranges, tables, charts, images, formatting, validation, filters, pivots, rich text, xlsx/csv/tsv import or export, and any Sheet Unit task."\n'
            "  },\n"
            "  {\n"
            '    name: "univer-doc",\n'
            '    description: "Read, create, edit, paginate, chart, inspect, export, and review Univer Doc Units through DSH tools and the Lite Interface. Use proactively for paragraphs, rich text, lists, tasks, tables, images, charts, headers, footers, page layout, Traditional or Modern documents, docx import/export, and any Doc Unit task."\n'
            "  },\n"
            "  {\n"
            '    name: "office-docx",\n'
            '    description: "Create, read, edit, and validate Word documents (.docx) through Univer Doc Units and the structured univer_* tools."\n'
            "  },\n"
            "  {\n"
            '    name: "office-xlsx",\n'
            '    description: "Read, create, edit, and validate Excel workbooks, data, and formulas (.xlsx) through Univer Sheet Units and the structured univer_* tools."\n'
            "  }\n"
            "];\n"
            "var OFFICE_ROUTES = /* @__PURE__ */ new Set([\n"
            '  "office-docx",\n'
            '  "office-xlsx"\n'
            "]);"
        )
        if orig_defs in out:
            out = out.replace(orig_defs, pruned_defs, 1)
        elif "var DEFINITIONS =" in out and pruned_defs not in out:
            raise RuntimeError("dsh-univer-office lib/index.js: DEFINITIONS/OFFICE_ROUTES anchor not found")

        # 移植上游 dsh-univer-office@0.8.1 的 DSH 0.3.0 原生 AgentToolRegistry 按技能懒激活门禁：
        # DSH 0.3.0-rc.4 已移除旧版 ctx.tools.register(def, { when }) 第二参数，若不升级为
        # AgentToolRegistry + ctx.tools.include(registry)，14 个 univer_* 工具会在首轮全量泄漏
        # （在 PTC 模式下额外吞噬 ~8K+ ToolArgsMap/ToolOutputMap Token）。
        if "__DshAgentToolRegistry" not in out:
            old_univer_gate = (
                "function activationGate(ctx, config) {\n"
                "  const skills = new Set(config.activationSkills);\n"
                "  if (!config.skills || skills.size === 0) return void 0;\n"
                "  const marked = /* @__PURE__ */ new WeakSet();\n"
                '  ctx.on("tools/result", (exec, result2) => {\n'
                '    if (exec.agent === void 0 || exec.name !== "skill" || result2.isError) return;\n'
                "    const args = exec.arguments;\n"
                '    if (typeof args !== "object" || args === null || !("name" in args)) return;\n'
                "    const skill = args.name;\n"
                '    if (typeof skill === "string" && skills.has(skill)) marked.add(exec.agent);\n'
                "  });\n"
                '  ctx.inject(["agents"], (agentCtx) => {\n'
                '    agentCtx.on("session/event", (session, event) => {\n'
                '      if (event.type !== "user/message" || event.data.source.kind !== "skill-invocation" || !skills.has(event.data.source.name))\n'
                "        return;\n"
                "      const agent = agentCtx.agents.get(session.id);\n"
                "      if (agent?.session === session) marked.add(agent);\n"
                "    });\n"
                '    agentCtx.on("agent/disposed", ({ agent }) => {\n'
                "      marked.delete(agent);\n"
                "    });\n"
                "  });\n"
                "  return ({ agent }) => marked.has(agent) || agent.session.requestHeader?.()?.tools?.some((tool) => UNIVER_TOOL_NAMES.includes(tool.name)) === true;\n"
                "}\n"
                "function apply3(ctx, config) {\n"
                "  const when = activationGate(ctx, config);\n"
                "  const registration = when === void 0 ? {} : { when };\n"
                "  const gatewayReadTimeoutMs = config.gatewayStartupTimeoutMs + config.gatewayRequestTimeoutMs;\n"
                "  const gatewayWriteTimeoutMs = config.gatewayStartupTimeoutMs + config.gatewayMutationTimeoutMs;\n"
                "  const unitContentTimeoutMs = config.gatewayStartupTimeoutMs + config.unitContentOperationTimeoutMs;\n"
                "  const screenshotTimeoutMs = config.gatewayStartupTimeoutMs + config.screenshotOperationTimeoutMs;\n"
                "  const printPdfTimeoutMs = config.gatewayStartupTimeoutMs + config.printPdfOperationTimeoutMs;\n"
                "  ctx.tools.register(withUniverErrorContent(newTool(ctx, gatewayWriteTimeoutMs)), registration);\n"
                "  ctx.tools.register(withUniverErrorContent(statusTool(ctx, gatewayReadTimeoutMs)), registration);\n"
                "  ctx.tools.register(withUniverErrorContent(worktreeTool(ctx, gatewayWriteTimeoutMs)), registration);\n"
                "  ctx.tools.register(withUniverErrorContent(unitTool(ctx, gatewayWriteTimeoutMs)), registration);\n"
                "  ctx.tools.register(withUniverErrorContent(importTool(ctx, unitContentTimeoutMs)), registration);\n"
                "  ctx.tools.register(withUniverErrorContent(inspectTool(ctx, unitContentTimeoutMs)), registration);\n"
                "  ctx.tools.register(withUniverErrorContent(executeTool(ctx, unitContentTimeoutMs)), registration);\n"
                "  ctx.tools.register(withUniverErrorContent(exportTool(ctx, unitContentTimeoutMs)), registration);\n"
                "  ctx.tools.register(withUniverErrorContent(lintTool(ctx, unitContentTimeoutMs)), registration);\n"
                "  ctx.tools.register(withUniverErrorContent(printPdfTool(ctx, printPdfTimeoutMs)), registration);\n"
                "  ctx.tools.register(\n"
                "    withUniverErrorContent(compileSvgTool(ctx, unitContentTimeoutMs)),\n"
                "    registration\n"
                "  );\n"
                '  ctx.inject(["attachments"], (imageCtx) => {\n'
                "    imageCtx.tools.register(\n"
                "      withUniverErrorContent(screenshotTool(imageCtx, screenshotTimeoutMs)),\n"
                "      registration\n"
                "    );\n"
                "  });\n"
                "  ctx.tools.register(withUniverErrorContent(apiTool(ctx)), registration);\n"
                "  ctx.tools.register(\n"
                "    withUniverErrorContent(resourcesTool(ctx, config.resourceOperationTimeoutMs)),\n"
                "    registration\n"
                "  );"
            )
            new_univer_gate = (
                "function activationGate(ctx, activationSkills, registry, registeredToolNames = UNIVER_TOOL_NAMES) {\n"
                "  const skills = new Set(activationSkills);\n"
                "  const toolNameSet = new Set(registeredToolNames);\n"
                "  const parseArgs = (raw) => {\n"
                '    if (raw && typeof raw === "object") return raw;\n'
                '    if (typeof raw !== "string") return null;\n'
                "    try { const parsed = JSON.parse(raw); return parsed && typeof parsed === \"object\" ? parsed : null; } catch { return null; }\n"
                "  };\n"
                "  const admit = (agent) => {\n"
                "    if (registeredToolNames.length > 0) registry.set(agent, registeredToolNames);\n"
                "  };\n"
                "  const hasPriorActivation = (agent) => {\n"
                "    if (agent.session.requestHeader?.()?.tools?.some((tool) => toolNameSet.has(tool.name)) === true) {\n"
                "      return true;\n"
                "    }\n"
                '    const events = typeof agent.session.snapshotEvents === "function" ? agent.session.snapshotEvents() : [];\n'
                "    const pendingSkillCallIds = new Set();\n"
                "    for (const ev of events) {\n"
                '      if (!ev || typeof ev !== "object") continue;\n'
                '      if (ev.type === "user/message" && ev.data?.source?.kind === "skill-invocation" && skills.has(ev.data.source.name)) return true;\n'
                '      if (ev.type === "tool/ptc-dispatch" && ev.data?.isError === false) {\n'
                "        if (toolNameSet.has(ev.data.name)) return true;\n"
                '        if (ev.data.name === "skill" && typeof ev.data.arguments?.name === "string" && skills.has(ev.data.arguments.name)) return true;\n'
                "      }\n"
                '      if (ev.type === "tool/call") {\n'
                '        const callName = ev.data?.name;\n'
                "        if (toolNameSet.has(callName)) return true;\n"
                '        if (callName === "skill") {\n'
                "          const parsed = parseArgs(ev.data?.arguments);\n"
                "          const callId = ev.data?.callId ?? ev.data?.toolCallId;\n"
                '          if (typeof parsed?.name === "string" && skills.has(parsed.name) && typeof callId === "string") {\n'
                "            pendingSkillCallIds.add(callId);\n"
                "          }\n"
                "        }\n"
                "      }\n"
                '      if (ev.type === "tool/result" && ev.data?.message?.isError !== true && typeof ev.data?.message?.toolCallId === "string") {\n'
                "        if (pendingSkillCallIds.has(ev.data.message.toolCallId)) return true;\n"
                "      }\n"
                "    }\n"
                "    return false;\n"
                "  };\n"
                "  const restore = (agent) => {\n"
                "    if (hasPriorActivation(agent)) admit(agent);\n"
                "  };\n"
                '  ctx.on("agent/created", ({ agent }) => {\n'
                "    restore(agent);\n"
                "  });\n"
                '  ctx.on("tools/result", (exec, result2) => {\n'
                '    if (exec.agent === void 0 || exec.name !== "skill" || result2.isError) return;\n'
                "    const args = exec.arguments;\n"
                '    if (typeof args !== "object" || args === null || !("name" in args)) return;\n'
                "    const skill = args.name;\n"
                '    if (typeof skill === "string" && skills.has(skill)) admit(exec.agent);\n'
                "  });\n"
                '  ctx.inject(["agents"], (agentCtx) => {\n'
                '    agentCtx.on("session/event", (session, event) => {\n'
                '      if (event.type === "user/message" && event.data?.source?.kind === "skill-invocation" && skills.has(event.data.source.name)) {\n'
                "        const agent = agentCtx.agents.get(session.id);\n"
                "        if (agent?.session === session) admit(agent);\n"
                "        return;\n"
                "      }\n"
                '      if (event.type === "tool/ptc-dispatch" && event.data?.isError === false && event.data?.name === "skill" && typeof event.data?.arguments?.name === "string" && skills.has(event.data.arguments.name)) {\n'
                "        const agent = agentCtx.agents.get(session.id);\n"
                "        if (agent?.session === session) admit(agent);\n"
                "      }\n"
                "    });\n"
                "    for (const agent of agentCtx.agents.list()) restore(agent);\n"
                "  });\n"
                "}\n"
                "function apply3(ctx, config) {\n"
                "  const gatewayReadTimeoutMs = config.gatewayStartupTimeoutMs + config.gatewayRequestTimeoutMs;\n"
                "  const gatewayWriteTimeoutMs = config.gatewayStartupTimeoutMs + config.gatewayMutationTimeoutMs;\n"
                "  const unitContentTimeoutMs = config.gatewayStartupTimeoutMs + config.unitContentOperationTimeoutMs;\n"
                "  const screenshotTimeoutMs = config.gatewayStartupTimeoutMs + config.screenshotOperationTimeoutMs;\n"
                "  const printPdfTimeoutMs = config.gatewayStartupTimeoutMs + config.printPdfOperationTimeoutMs;\n"
                "  const definitions = [\n"
                "    newTool(ctx, gatewayWriteTimeoutMs),\n"
                "    statusTool(ctx, gatewayReadTimeoutMs),\n"
                "    worktreeTool(ctx, gatewayWriteTimeoutMs),\n"
                "    unitTool(ctx, gatewayWriteTimeoutMs),\n"
                "    importTool(ctx, unitContentTimeoutMs),\n"
                "    inspectTool(ctx, unitContentTimeoutMs),\n"
                "    executeTool(ctx, unitContentTimeoutMs),\n"
                "    exportTool(ctx, unitContentTimeoutMs),\n"
                "    lintTool(ctx, unitContentTimeoutMs),\n"
                "    printPdfTool(ctx, printPdfTimeoutMs),\n"
                "    compileSvgTool(ctx, unitContentTimeoutMs),\n"
                "    screenshotTool(ctx, screenshotTimeoutMs),\n"
                "    apiTool(ctx),\n"
                "    resourcesTool(ctx, config.resourceOperationTimeoutMs)\n"
                "  ].map(withUniverErrorContent);\n"
                "  if (!config.skills || config.activationSkills.length === 0) {\n"
                "    for (const definition of definitions) ctx.tools.register(definition);\n"
                "  } else {\n"
                "    const registry = new __DshAgentToolRegistry();\n"
                "    for (const definition of definitions) {\n"
                "      ctx.effect(() => registry.register(definition), `univer-tools.${definition.name}`);\n"
                "    }\n"
                "    ctx.tools.include(registry);\n"
                "    activationGate(ctx, config.activationSkills, registry, definitions.map((d) => d.name));\n"
                "  }"
            )
            if old_univer_gate in out:
                out = (
                    'import { AgentToolRegistry as __DshAgentToolRegistry } from "@deepseek-ai/dsh-tools/pipeline";\n'
                    + out.replace(old_univer_gate, new_univer_gate, 1)
                )
            elif "function activationGate(ctx, config)" in out:
                raise RuntimeError("dsh-univer-office lib/index.js: activationGate/apply3 anchor not found")
        if "__obEnsureShadow" not in out:
            out = out.replace(
                "async function resolveAuthorizedFile(value, sessionId, sessions, resolvePath, sandbox) {\n"
                '  if (typeof value !== "string" || value.length === 0) {\n'
                '    throw new UniverError("file is required", "INVALID_REQUEST");\n'
                "  }\n"
                '  if (typeof sessionId !== "string" || sessionId.length === 0) {\n'
                '    throw new UniverError("sessionId is required", "INVALID_REQUEST");\n'
                "  }\n"
                "  const scope = sessionFileScope(sessions.get(SessionId(sessionId)), sandbox?.());\n"
                "  return resolvePath(scope, value);\n"
                "}",
                _UNIVER_OFFICE_HOST_BRIDGE_SNIPPET
                + "\nasync function resolveAuthorizedFile(value, sessionId, sessions, resolvePath, sandbox) {\n"
                '  if (typeof value !== "string" || value.trim().length === 0) {\n'
                '    throw new UniverError("file is required", "INVALID_REQUEST");\n'
                "  }\n"
                '  sessionId = typeof sessionId === "string" && sessionId.trim().length > 0 ? sessionId.trim() : "__workspace__";\n'
                '  if (sessionId === "__buffer__") {\n'
                "    if (!__obBufferShadowIndex.has(value)) {\n"
                '      throw new UniverError("文稿缓冲会话无效或已过期", "SESSION_SCOPE_DENIED");\n'
                "    }\n"
                "    return { workspace: __obPath.dirname(value), path: value };\n"
                "  }\n"
                '  if (sessionId === "__workspace__") {\n'
                "    const wsAuth = __obResolveWorkspaceFile(value);\n"
                "    return resolvePath(wsAuth.workspace, wsAuth.path);\n"
                "  }\n"
                "  let liveErr = null;\n"
                "  try {\n"
                '    const liveSession = typeof sessions?.get === "function" ? sessions.get(SessionId(sessionId)) : void 0;\n'
                "    if (liveSession && liveSession.header?.cwd) {\n"
                "      let scope;\n"
                "      try {\n"
                "        scope = sessionFileScope(liveSession, sandbox?.());\n"
                "      } catch {\n"
                "        scope = workspacePath(liveSession.header.cwd);\n"
                "      }\n"
                "      return await resolvePath(scope, value);\n"
                "    }\n"
                "  } catch (err) {\n"
                "    liveErr = err;\n"
                '    if (err instanceof UniverError && err.code === "FILE_PERMISSION_DENIED") {\n'
                "      throw err;\n"
                "    }\n"
                "  }\n"
                "  try {\n"
                "    const wsAuth = __obResolveWorkspaceFile(value);\n"
                "    return await resolvePath(wsAuth.workspace, wsAuth.path);\n"
                "  } catch (wsErr) {\n"
                '    if (wsErr instanceof UniverError && (wsErr.code === "SESSION_SCOPE_DENIED" || wsErr.code === "FILE_PERMISSION_DENIED")) {\n'
                "      throw wsErr;\n"
                "    }\n"
                "    throw liveErr || wsErr;\n"
                "  }\n"
                "}",
                1,
            )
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
                "async function stateRoute(service, sessions, file, sessionId, sandbox, forceReadOnly = false) {\n"
                '  const effSessionId = typeof sessionId === "string" && sessionId.trim().length > 0 ? sessionId.trim() : "__workspace__";\n'
                "  if (typeof file === \"string\" && __isObFile(file)) {\n"
                "    const authorizedOffice = await resolveAuthorizedFile(file, effSessionId, sessions, resolveReadableFile, sandbox);\n"
                "    return __obBuildOfficeState(service, authorizedOffice, effSessionId, false, forceReadOnly);\n"
                "  }\n"
                "  const authorized = await resolveAuthorizedFile(\n"
                "    file,\n"
                "    effSessionId,\n"
                "    sessions,\n"
                "    resolveReadableUniverPath,\n"
                "    sandbox\n"
                "  );\n"
                "  const rawState = await service.fileState({ workspace: authorized.workspace, file: authorized.path });\n"
                "  const state = forceReadOnly && rawState && typeof rawState.viewerUrl === \"string\"\n"
                "    ? { ...rawState, viewerUrl: rawState.viewerUrl.replace(/editable=true/g, \"editable=false\") }\n"
                "    : rawState;\n"
                "  return withSessionScope(state, effSessionId);\n"
                "}",
                1,
            )
            out = out.replace(
                '      if (request.method === "GET" && url.pathname === "/univer-api/state") {\n'
                "        sendJson(\n"
                "          response,\n"
                "          200,\n"
                "          await stateRoute(\n"
                "            service,\n"
                "            sessions,\n"
                '            url.searchParams.get("file"),\n'
                '            url.searchParams.get("sessionId"),\n'
                "            sandbox\n"
                "          )\n"
                "        );\n"
                "        return;\n"
                "      }",
                '      if (request.method === "GET" && url.pathname === "/univer-api/state") {\n'
                "        sendJson(\n"
                "          response,\n"
                "          200,\n"
                "          await stateRoute(\n"
                "            service,\n"
                "            sessions,\n"
                '            url.searchParams.get("file"),\n'
                '            url.searchParams.get("sessionId"),\n'
                "            sandbox,\n"
                '            url.searchParams.get("readonly") === "1"\n'
                "          )\n"
                "        );\n"
                "        return;\n"
                "      }",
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
                "        sendJson(response, 200, await __obBuildOfficeState(service, authorizedOffice, body?.sessionId, true, Boolean(body?.readOnly)));\n"
                "        return;\n"
                "      }\n"
                '      if (request.method === "POST" && url.pathname === "/univer-api/office-save") {\n'
                "        const body = await readJsonBody(request);\n"
                "        const authorizedOffice = await resolveAuthorizedFile(body?.file, body?.sessionId, sessions, resolveWritableFile, sandbox);\n"
                "        const { metaPath } = __obCachePaths(authorizedOffice.workspace, authorizedOffice.path);\n"
                "        await __obFlushExport(service, authorizedOffice.workspace, metaPath);\n"
                "        sendJson(response, 200, await __obBuildOfficeState(service, authorizedOffice, body?.sessionId, false, false));\n"
                "        return;\n"
                "      }\n"
                '      if (request.method === "POST" && url.pathname === "/univer-api/buffer-open") {\n'
                '        const ct = String(request.headers["content-type"] || "").toLowerCase();\n'
                "        let rawBuf;\n"
                '        let nameParam = url.searchParams.get("name") || "文稿.docx";\n'
                '        let editableParam = url.searchParams.get("editable") !== "false" && url.searchParams.get("editable") !== "0";\n'
                '        let sheetParam = url.searchParams.get("sheet") || "";\n'
                '        let rangeParam = url.searchParams.get("range") || "";\n'
                '        if (ct.includes("application/json")) {\n'
                "          const parsed = JSON.parse((await __obReadRawBody(request)).toString(\"utf8\") || \"{}\");\n"
                '          rawBuf = Buffer.from(String(parsed?.base64 || ""), "base64");\n'
                "          if (parsed?.name) nameParam = String(parsed.name);\n"
                '          if (typeof parsed?.editable === "boolean") editableParam = parsed.editable;\n'
                "          if (parsed?.sheet) sheetParam = String(parsed.sheet);\n"
                "          if (parsed?.range) rangeParam = String(parsed.range);\n"
                "        } else {\n"
                "          rawBuf = await __obReadRawBody(request);\n"
                "        }\n"
                '        if (String(request.headers["x-dsh-inspect-mode"] || "") === "1") {\n'
                "          editableParam = false;\n"
                "        }\n"
                "        sendJson(response, 200, await __obBufferOpen(service, rawBuf, nameParam, editableParam, sheetParam, rangeParam));\n"
                "        return;\n"
                "      }\n"
                '      if (request.method === "POST" && url.pathname === "/univer-api/buffer-pages") {\n'
                '        const ct = String(request.headers["content-type"] || "").toLowerCase();\n'
                "        let rawBuf;\n"
                '        let nameParam = url.searchParams.get("name") || "原件.pdf";\n'
                '        if (ct.includes("application/json")) {\n'
                "          const parsed = JSON.parse((await __obReadRawBody(request)).toString(\"utf8\") || \"{}\");\n"
                '          rawBuf = Buffer.from(String(parsed?.base64 || ""), "base64");\n'
                "          if (parsed?.name) nameParam = String(parsed.name);\n"
                "        } else {\n"
                "          rawBuf = await __obReadRawBody(request);\n"
                "        }\n"
                "        sendJson(response, 200, await __obBufferPages(rawBuf, nameParam));\n"
                "        return;\n"
                "      }\n"
                '      if (request.method === "GET" && url.pathname === "/univer-api/buffer-page-image") {\n'
                '        const pngBytes = await __obReadBufferPagePng(url.searchParams.get("key"), url.searchParams.get("page"));\n'
                "        response.writeHead(200, {\n"
                '          "content-type": "image/png",\n'
                '          "cache-control": "private, max-age=3600",\n'
                '          "x-content-type-options": "nosniff",\n'
                '          "content-length": String(pngBytes.length),\n'
                "        });\n"
                "        response.end(pngBytes);\n"
                "        return;\n"
                "      }\n"
                '      if (request.method === "GET" && url.pathname === "/univer-api/buffer-state") {\n'
                '        sendJson(response, 200, await __obBufferState(service, url.searchParams.get("id")));\n'
                "        return;\n"
                "      }\n"
                '      if (request.method === "POST" && url.pathname === "/univer-api/buffer-export") {\n'
                '        const exported = await __obBufferExport(service, url.searchParams.get("id"));\n'
                "        response.writeHead(200, {\n"
                '          "content-type": "application/octet-stream",\n'
                '          "cache-control": "no-store",\n'
                '          "x-univer-head-rev": String(exported.headRev),\n'
                '          "content-length": String(exported.bytes.length),\n'
                "        });\n"
                "        response.end(exported.bytes);\n"
                "        return;\n"
                "      }\n"
                '      if (request.method === "POST" && url.pathname === "/univer-api/buffer-close") {\n'
                '        sendJson(response, 200, await __obBufferClose(url.searchParams.get("id")));\n'
                "        return;\n"
                "      }",
                1,
            )
        if "UNIT_CONTENT_DAEMON_ENTRY" not in out:
            out = out.replace(
                'var UNIT_CONTENT_WORKER_ENTRY = fileURLToPath(\n'
                '  new URL("../artifacts/unit-content-worker.mjs", import.meta.url)\n'
                ");",
                'var UNIT_CONTENT_WORKER_ENTRY = fileURLToPath(\n'
                '  new URL("../artifacts/unit-content-worker.mjs", import.meta.url)\n'
                ");\n"
                'var UNIT_CONTENT_DAEMON_ENTRY = fileURLToPath(\n'
                '  new URL("../artifacts/unit-content-daemon.mjs", import.meta.url)\n'
                ");",
                1,
            )
            out = out.replace(
                "var UnitContentWorker = class {\n"
                "  constructor(timeoutMs) {\n"
                "    this.timeoutMs = timeoutMs;\n"
                "  }\n"
                "  timeoutMs;\n"
                "  /** Run one request and return its JSON result. */\n"
                "  async run(request, signal) {",
                'const __ucwFs = require("node:fs");\n'
                'const __DSH_UCW_RES_PREFIX = "__DSH_UCW_RES__:";\n'
                "const __UCW_IDLE_TTL_MS = Number(process.env.DSH_UNIVER_DAEMON_IDLE_MS || 15 * 60 * 1000);\n"
                "let __ucwDaemon = null;\n"
                "let __ucwNextReqId = 1;\n"
                "function __syncUcwDaemonRef(d) {\n"
                "  if (!d || d.closed) return;\n"
                "  let activeRefs = 0;\n"
                "  for (const item of d.pending.values()) {\n"
                "    if (!item.unrefWhilePending) activeRefs += 1;\n"
                "  }\n"
                "  if (activeRefs > 0) {\n"
                "    if (d.idleTimer) { clearTimeout(d.idleTimer); d.idleTimer = null; }\n"
                "    d.child.ref?.(); d.child.stdin?.ref?.(); d.child.stdout?.ref?.(); d.child.stderr?.ref?.();\n"
                "  } else {\n"
                "    d.child.unref?.(); d.child.stdin?.unref?.(); d.child.stdout?.unref?.(); d.child.stderr?.unref?.();\n"
                "    if (!d.idleTimer && __UCW_IDLE_TTL_MS > 0 && d.pending.size === 0) {\n"
                '      d.idleTimer = setTimeout(() => __resetUcwDaemon(d, new Error("ucw daemon idle recycle")), __UCW_IDLE_TTL_MS);\n'
                "      d.idleTimer.unref?.();\n"
                "    }\n"
                "  }\n"
                "}\n"
                "function __resetUcwDaemon(d, cause) {\n"
                "  if (!d || d.closed) return;\n"
                "  d.closed = true;\n"
                "  if (__ucwDaemon === d) __ucwDaemon = null;\n"
                "  if (d.idleTimer) { clearTimeout(d.idleTimer); d.idleTimer = null; }\n"
                "  try { d.child.stdin?.end?.(); } catch {}\n"
                "  try { d.child.kill(); } catch {}\n"
                "  const pendingItems = [...d.pending.values()];\n"
                "  d.pending.clear();\n"
                "  for (const item of pendingItems) {\n"
                "    clearTimeout(item.timer);\n"
                '    item.signal?.removeEventListener("abort", item.onAbort);\n'
                "    item.reject(cause);\n"
                "  }\n"
                "}\n"
                "function __ensureUcwDaemon() {\n"
                "  if (__ucwDaemon && !__ucwDaemon.closed && __ucwDaemon.child.exitCode === null) return __ucwDaemon;\n"
                "  const child = spawn2(process.execPath, [UNIT_CONTENT_DAEMON_ENTRY], {\n"
                "    env: unitContentWorkerEnvironment(),\n"
                '    stdio: ["pipe", "pipe", "pipe"],\n'
                "    windowsHide: true\n"
                "  });\n"
                "  const d = {\n"
                "    child,\n"
                "    pending: new Map(),\n"
                '    stdoutBuf: "",\n'
                "    idleTimer: null,\n"
                "    closed: false\n"
                "  };\n"
                '  child.stdout.on("data", (chunk) => {\n'
                '    d.stdoutBuf += Buffer.isBuffer(chunk) ? chunk.toString("utf8") : String(chunk);\n'
                "    let nl;\n"
                '    while ((nl = d.stdoutBuf.indexOf("\\n")) >= 0) {\n'
                "      const line = d.stdoutBuf.slice(0, nl).trim();\n"
                "      d.stdoutBuf = d.stdoutBuf.slice(nl + 1);\n"
                "      if (!line.startsWith(__DSH_UCW_RES_PREFIX)) continue;\n"
                "      let msg;\n"
                "      try { msg = JSON.parse(line.slice(__DSH_UCW_RES_PREFIX.length)); } catch { continue; }\n"
                "      const entry = msg && d.pending.get(msg.id);\n"
                "      if (!entry) continue;\n"
                "      d.pending.delete(msg.id);\n"
                "      clearTimeout(entry.timer);\n"
                '      entry.signal?.removeEventListener("abort", entry.onAbort);\n'
                "      __syncUcwDaemonRef(d);\n"
                "      entry.resolve(msg.envelope);\n"
                "    }\n"
                "  });\n"
                '  child.stderr.on("data", () => {});\n'
                '  child.stdin.on("error", () => {});\n'
                '  child.once("error", (err) => __resetUcwDaemon(d, err));\n'
                '  child.once("close", (code) => __resetUcwDaemon(d, new Error(`ucw daemon exited (${String(code)})`)));\n'
                "  __ucwDaemon = d;\n"
                "  __syncUcwDaemonRef(d);\n"
                "  return d;\n"
                "}\n"
                "function __runOnUcwDaemon(request, timeoutMs, signal, unrefWhilePending = false) {\n"
                "  return new Promise((resolveReq, rejectReq) => {\n"
                '    if (signal?.aborted) { rejectReq(signal.reason ?? new Error("Aborted")); return; }\n'
                "    const d = __ensureUcwDaemon();\n"
                "    const id = __ucwNextReqId++;\n"
                "    const onAbort = () => {\n"
                "      if (!d.pending.has(id)) return;\n"
                "      d.pending.delete(id);\n"
                "      clearTimeout(timer);\n"
                '      __resetUcwDaemon(d, new Error("ucw request aborted"));\n'
                '      rejectReq(signal?.reason ?? new Error("Aborted"));\n'
                "    };\n"
                "    const timer = setTimeout(() => {\n"
                "      if (!d.pending.has(id)) return;\n"
                "      d.pending.delete(id);\n"
                '      signal?.removeEventListener("abort", onAbort);\n'
                '      __resetUcwDaemon(d, new Error("ucw request timeout"));\n'
                '      rejectReq(new UniverError(`Unit content operation timed out after ${String(timeoutMs)}ms.`, "UNIT_CONTENT_WORKER_TIMEOUT"));\n'
                "    }, timeoutMs);\n"
                "    if (unrefWhilePending) timer.unref?.();\n"
                '    signal?.addEventListener("abort", onAbort, { once: true });\n'
                "    d.pending.set(id, { resolve: resolveReq, reject: rejectReq, timer, onAbort, signal, unrefWhilePending });\n"
                "    __syncUcwDaemonRef(d);\n"
                "    try {\n"
                "      d.child.stdin.write(`${JSON.stringify({ id, request })}\\n`);\n"
                "    } catch (writeErr) {\n"
                "      d.pending.delete(id);\n"
                "      clearTimeout(timer);\n"
                '      signal?.removeEventListener("abort", onAbort);\n'
                "      __resetUcwDaemon(d, writeErr);\n"
                "      rejectReq(writeErr);\n"
                "    }\n"
                "  });\n"
                "}\n"
                "function __prewarmUnitContentDaemon() {\n"
                '  if (process.env.DSH_UNIVER_DISABLE_DAEMON === "1" || !__ucwFs.existsSync(UNIT_CONTENT_DAEMON_ENTRY)) return;\n'
                '  __runOnUcwDaemon({ operation: "__ping__" }, 25000, void 0, true).catch(() => {});\n'
                "}\n"
                "var UnitContentWorker = class {\n"
                "  constructor(timeoutMs) {\n"
                "    this.timeoutMs = timeoutMs;\n"
                "  }\n"
                "  timeoutMs;\n"
                "  async run(request, signal) {\n"
                "    signal?.throwIfAborted();\n"
                '    if (process.env.DSH_UNIVER_DISABLE_DAEMON === "1" || !__ucwFs.existsSync(UNIT_CONTENT_DAEMON_ENTRY)) {\n'
                "      return this.runOneShot(request, signal);\n"
                "    }\n"
                "    try {\n"
                "      const rawEnv = await __runOnUcwDaemon(request, this.timeoutMs, signal, false);\n"
                "      signal?.throwIfAborted();\n"
                "      const envelope = parseUnitContentWorkerEnvelope(rawEnv);\n"
                '      if (envelope === null) throw new Error("invalid ucw daemon envelope");\n'
                "      if (!envelope.ok) throw new UniverError(envelope.error.message, envelope.error.code);\n"
                "      return envelope.result;\n"
                "    } catch (err) {\n"
                "      if (signal?.aborted || err instanceof UniverError) throw err;\n"
                "      return this.runOneShot(request, signal);\n"
                "    }\n"
                "  }\n"
                "  /** Fallback one-shot worker process. */\n"
                "  async runOneShot(request, signal) {",
                1,
            )
        if "__prewarmTimer" not in out:
            out = out.replace(
                "function apply4(ctx) {\n"
                '  const connection = Reflect.get(ctx, "connection");\n'
                '  const sandbox = () => ctx.get("sandboxPolicy");',
                "function apply4(ctx) {\n"
                '  const connection = Reflect.get(ctx, "connection");\n'
                '  const sandbox = () => ctx.get("sandboxPolicy");\n'
                "  ctx.effect(() => {\n"
                "    let __disposed = false;\n"
                "    const __prewarmTimer = setTimeout(() => {\n"
                "      if (__disposed) return;\n"
                "      Promise.resolve().then(() => ctx.univer.ensureGateway()).catch(() => {});\n"
                '      if (typeof __prewarmUnitContentDaemon === "function") __prewarmUnitContentDaemon();\n'
                "    }, 1200);\n"
                "    __prewarmTimer.unref?.();\n"
                "    return () => {\n"
                "      __disposed = true;\n"
                "      clearTimeout(__prewarmTimer);\n"
                "    };\n"
                '  }, "univer: background gateway and worker prewarm");',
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
      const [worktreeActionErr, setWorktreeActionErr] = React.useState("");
      const [legacyConvertErr, setLegacyConvertErr] = React.useState("");
      const [iframeLoaded, setIframeLoaded] = React.useState(false);
      const [pageBundle, setPageBundle] = React.useState(null);
      const [pageErr, setPageErr] = React.useState("");
      const [pageZoom, setPageZoom] = React.useState(100);
      const [sidebarHint, setSidebarHint] = React.useState(() =>
        typeof window !== "undefined" && window.__dshUniverSidebarHint ? window.__dshUniverSidebarHint : null
      );
      React.useEffect(() => {
        if (typeof window === "undefined") return () => {};
        const onHint = (ev) => {
          if (ev && ev.detail) setSidebarHint(ev.detail);
        };
        window.addEventListener("dsh:univer-sidebar-target", onHint);
        return () => window.removeEventListener("dsh:univer-sidebar-target", onHint);
      }, []);
      const rawPathStr = String(props.path || "");
      const legacyMatch = rawPathStr.match(/\\.(doc|xls|ppt)$/i);
      const isLegacyOffice = Boolean(legacyMatch);
      const isOfdDoc = /\\.ofd$/i.test(rawPathStr);
      const isPptxDoc = /\\.pptx$/i.test(rawPathStr);
      const isPageRenderDoc = isLegacyOffice || isOfdDoc || isPptxDoc;
      const legacyTargetExt = legacyMatch ? "." + legacyMatch[1].toLowerCase() + "x" : "";
      const effSessionId = typeof props.sessionId === "string" && props.sessionId.trim().length > 0 ? props.sessionId.trim() : "__workspace__";
      const observation = useUniverStates(isPageRenderDoc ? [] : [props.path], effSessionId)[props.path];
      const stateObj = observation?.state;
      const bridge = stateObj?.officeBridge ?? null;
      const inspectActive = Boolean(typeof globalThis !== "undefined" && globalThis.__dshInspectContext && globalThis.__dshInspectContext.active);
      const readOnlyPreview = inspectActive;
      const worktrees = Array.isArray(stateObj?.worktrees) ? stateObj.worktrees : [];
      const matchingHint = sidebarHint && sidebarHint.path === rawPathStr ? sidebarHint : null;
      let activeWorktree = void 0;
      if (matchingHint && matchingHint.worktreeId) {
        const hinted = worktrees.find((w) => w && w.worktreeId === matchingHint.worktreeId);
        if (hinted && (hinted.status === "ready" || hinted.status === "draft")) {
          activeWorktree = hinted;
        }
      }
      if (!activeWorktree) {
        for (let i = worktrees.length - 1; i >= 0; i -= 1) {
          const w = worktrees[i];
          if (w && (w.status === "ready" || w.status === "draft")) {
            activeWorktree = w;
            break;
          }
        }
      }
      const wtUnits = Array.isArray(activeWorktree?.units) ? activeWorktree.units : [];
      const preferredUnitId =
        matchingHint?.unitId && wtUnits.some((u) => u.unitId === matchingHint.unitId)
          ? matchingHint.unitId
          : wtUnits[0]?.unitId;
      const worktreeTarget = activeWorktree
        ? cardTarget(stateObj, activeWorktree.worktreeId, activeWorktree, preferredUnitId)
        : void 0;
      const trunkViewerUrl =
        stateObj?.viewerUrl && props.surface === "sidebar-right"
          ? reviewPageUrl(stateObj.viewerUrl)
          : stateObj?.viewerUrl;
      const baseTarget =
        reloadOverrideUrl ??
        (worktreeTarget !== void 0 ? reviewPageUrl(worktreeTarget) : trunkViewerUrl ?? void 0);
      const localized = baseTarget === void 0 ? void 0 : localizeViewerUrl(baseTarget, viewerLocale);
      const url = !readOnlyPreview || typeof localized !== "string" ? localized : localized.replace(/editable=true/g, "editable=false");
      React.useEffect(() => {
        setReloadOverrideUrl(null);
        setLegacyConvertErr("");
        setWorktreeActionErr("");
      }, [props.path, props.sessionId]);
      React.useEffect(() => {
        setIframeLoaded(false);
      }, [isPageRenderDoc, rawPathStr, url]);
      React.useEffect(() => {
        if (!isPageRenderDoc || !rawPathStr) {
          setPageBundle(null);
          setPageErr("");
          return;
        }
        let cancelled = false;
        setPageBundle(null);
        setPageErr("");
        setPageZoom(100);
        const jhp = (typeof window !== "undefined" && window.location && (window.location.pathname.match(/^\\/user\\/[^/]+/) || [""])[0]) || "";
        fetch(`${window.location.origin}${jhp}/api/dsh-web-library/preview-pages?path=${encodeURIComponent(rawPathStr)}`, { credentials: "same-origin" })
          .then((r) => r.json().then((d) => ({ ok: r.ok, d })).catch(() => ({ ok: false, d: {} })))
          .then(({ ok, d }) => {
            if (cancelled) return;
            if (!ok || !d || d.ok === false || !Array.isArray(d.pages) || !d.cacheKey) {
              setPageErr((d && (d.error || d.message)) || "生成高清版式页图失败");
              return;
            }
            setPageBundle({ cacheKey: String(d.cacheKey), pageCount: Number(d.pageCount) || d.pages.length, pages: d.pages });
          })
          .catch((e) => {
            if (!cancelled) setPageErr((e && e.message) || "生成高清版式页图失败");
          });
        return () => {
          cancelled = true;
        };
      }, [isPageRenderDoc, rawPathStr]);
      if (isPageRenderDoc) {
        const jhp = (typeof window !== "undefined" && window.location && (window.location.pathname.match(/^\\/user\\/[^/]+/) || [""])[0]) || "";
        const handleConvertModern = async () => {
          if (busyAction || !isLegacyOffice) return;
          setBusyAction("convert");
          setLegacyConvertErr("");
          try {
            const resp = await fetch(`${window.location.origin}${jhp}/api/dsh-web-library/convert-legacy-office`, {
              method: "POST",
              headers: { "content-type": "application/json" },
              body: JSON.stringify({ path: rawPathStr }),
            });
            const data = await resp.json().catch(() => ({}));
            if (!resp.ok || !data || !data.ok || !data.file || !data.file.relPath) {
              setLegacyConvertErr((data && data.error) || "转换新版格式失败");
              return;
            }
            if (typeof window !== "undefined" && typeof window.__dshOpenNativeFilePreview === "function") {
              await window.__dshOpenNativeFilePreview(data.file.relPath);
            }
          } catch (err) {
            setLegacyConvertErr((err && err.message) || "转换新版格式失败");
          } finally {
            setBusyAction(null);
          }
        };
        const barTitle = legacyConvertErr
          ? "转换失败：" + legacyConvertErr
          : isOfdDoc
            ? "电子公文 / 数电发票高保真版式预览（保留红头与签章）"
            : isPptxDoc
              ? "演示文稿逐页高清版式预览"
              : "旧版 97-2003 原件只读高保真预览（原文件零改动防篡改）";
        return React.createElement(
          "div",
          { className: "uvf_fileView", "data-surface": props.surface },
          React.createElement(
            "div",
            { className: "uvf_officeBar", "data-testid": "legacy-office-readonly-bar" },
            React.createElement(
              "div",
              { className: "uvf_officeStatus" },
              React.createElement("span", { className: legacyConvertErr ? "uvf_obDot uvf_obDot_err" : "uvf_obDot uvf_obDot_ok" }),
              React.createElement("span", { className: "uvf_officeStatusText" }, barTitle)
            ),
            React.createElement(
              "div",
              { className: "uvf_officeActions" },
              pageBundle
                ? React.createElement(
                    React.Fragment,
                    null,
                    React.createElement("span", { className: "uvf_pageCountMeta" }, `共 ${pageBundle.pageCount} 页`),
                    React.createElement("button", { type: "button", className: "uvf_officeActBtn", disabled: pageZoom <= 60, onClick: () => setPageZoom((z) => Math.max(60, z - 20)) }, "缩小"),
                    React.createElement("button", { type: "button", className: "uvf_officeActBtn", onClick: () => setPageZoom(100) }, `${pageZoom}%`),
                    React.createElement("button", { type: "button", className: "uvf_officeActBtn", disabled: pageZoom >= 200, onClick: () => setPageZoom((z) => Math.min(200, z + 20)) }, "放大")
                  )
                : null,
              isLegacyOffice
                ? React.createElement(
                    "button",
                    {
                      type: "button",
                      className: "uvf_officeActBtn uvf_officeActBtn_primary",
                      "data-testid": "legacy-convert-modern-btn",
                      onClick: handleConvertModern,
                      disabled: busyAction !== null,
                      title: "在同目录生成可编辑新版副本并在 Univer 在线编辑（原件保持不变）",
                    },
                    busyAction === "convert" ? "正在转换..." : `转为可编辑新版（${legacyTargetExt}）`
                  )
                : null
            )
          ),
          React.createElement(
            "div",
            { className: "uvf_viewerShell uvf_pageScrollShell" },
            pageErr
              ? React.createElement("div", { className: "uvf_note" }, pageErr)
              : !pageBundle
                ? React.createElement("div", { className: "uvf_note" }, "正在生成高清版式页图…")
                : React.createElement(
                    "div",
                    { className: "uvf_pageStack", "data-testid": "univer-sidebar-page-cards" },
                    pageBundle.pages.map((p) => {
                      const imgW = Number(p.width) || 1240;
                      const imgH = Number(p.height) || 1754;
                      return React.createElement(
                        "figure",
                        { key: p.page, className: "uvf_pageCard", style: { width: `min(100%, ${Math.round(760 * (pageZoom / 100))}px)` } },
                        React.createElement("img", {
                          className: "uvf_pageImg",
                          src: `${jhp}/api/dsh-web-library/preview-page-image?key=${encodeURIComponent(pageBundle.cacheKey)}&page=${p.page}`,
                          alt: `第 ${p.page} 页`,
                          width: imgW,
                          height: imgH,
                          style: { aspectRatio: `${imgW} / ${imgH}` },
                          loading: p.page <= 2 ? "eager" : "lazy",
                        }),
                        React.createElement("figcaption", { className: "uvf_pageNo" }, `第 ${p.page} / ${pageBundle.pageCount} 页`)
                      );
                    })
                  )
          )
        );
      }
      const handleReload = async () => {
        if (busyAction) return;
        setBusyAction("reload");
        try {
          const fresh = await request("/univer-api/office-reload", {
            method: "POST",
            headers: { "content-type": "application/json" },
            body: JSON.stringify({ file: props.path, sessionId: effSessionId, readOnly: readOnlyPreview }),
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
        if (busyAction || readOnlyPreview) return;
        setBusyAction("save");
        try {
          await request("/univer-api/office-save", {
            method: "POST",
            headers: { "content-type": "application/json" },
            body: JSON.stringify({ file: props.path, sessionId: effSessionId }),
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
      const handleWorktreeAction = async (actionName) => {
        if (busyAction || readOnlyPreview || !activeWorktree) return;
        setBusyAction(actionName);
        setWorktreeActionErr("");
        try {
          await request("/univer-api/worktree-action", {
            method: "POST",
            headers: { "content-type": "application/json" },
            body: JSON.stringify({
              action: actionName,
              file: props.path,
              sessionId: effSessionId,
              worktreeId: activeWorktree.worktreeId,
            }),
          });
          setReloadOverrideUrl(null);
          if (typeof window !== "undefined") {
            try {
              window.dispatchEvent(new CustomEvent("dsh:univer-state-refresh"));
            } catch {
            }
          }
        } catch (err) {
          setWorktreeActionErr((err && err.message) || "操作失败，请重试");
        } finally {
          setBusyAction(null);
        }
      };
      let statusNode = null;
      if (activeWorktree) {
        const isDraftWt = activeWorktree.status === "draft";
        const wtTitle = activeWorktree.name || activeWorktree.worktreeId || "";
        const wtStatusText = worktreeActionErr
          ? "操作失败：" + worktreeActionErr
          : isDraftWt
            ? "智能体正在实时编辑文档" + (wtTitle ? " · " + wtTitle : "") + "…"
            : readOnlyPreview
              ? "待确认修改（巡检只读）" + (wtTitle ? " · " + wtTitle : "")
              : "待确认修改" + (wtTitle ? " · " + wtTitle : "") + " · 可对比差异或一键合入在线编辑";
        const wtDotClass = worktreeActionErr
          ? "uvf_obDot uvf_obDot_err"
          : isDraftWt
            ? "uvf_obDot uvf_obDot_saving"
            : "uvf_obDot uvf_obDot_ok";
        statusNode = React.createElement(
          "div",
          { className: "uvf_officeBar", "data-testid": "univer-worktree-review-bar" },
          React.createElement(
            "div",
            { className: "uvf_officeStatus" },
            React.createElement("span", { className: wtDotClass }),
            React.createElement("span", { className: "uvf_officeStatusText" }, wtStatusText)
          ),
          !isDraftWt && !readOnlyPreview
            ? React.createElement(
                "div",
                { className: "uvf_officeActions" },
                React.createElement(
                  "button",
                  {
                    type: "button",
                    className: "uvf_officeActBtn",
                    "data-testid": "univer-worktree-discard-btn",
                    onClick: () => handleWorktreeAction("discard"),
                    disabled: busyAction !== null,
                  },
                  busyAction === "discard" ? "丢弃中..." : "丢弃修改"
                ),
                React.createElement(
                  "button",
                  {
                    type: "button",
                    className: "uvf_officeActBtn uvf_officeActBtn_primary",
                    "data-testid": "univer-worktree-merge-btn",
                    onClick: () => handleWorktreeAction("merge"),
                    disabled: busyAction !== null,
                  },
                  busyAction === "merge" ? "合入中..." : "合入并编辑"
                )
              )
            : null
        );
      } else if (bridge) {
        const st = busyAction === "save" ? "saving" : bridge.saveStatus;
        let statusText = readOnlyPreview || bridge.editable === false ? "只读预览 · 不会改写原文件" : "预览与在线编辑一体 · 修改自动保存至原文件";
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
            : React.createElement("iframe", {
                className: iframeLoaded ? "uvf_frame uvf_frame_ready" : "uvf_frame uvf_frame_loading",
                src: url,
                title: (bridge && bridge.fileName) || props.title,
                onLoad: () => setIframeLoaded(true),
              })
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
        ".uvf_officeActBtn:hover{background:var(--dsw-alias-fill-tsp-secondary, rgba(31, 35, 40, 0.06))}"
        ".uvf_officeActBtn_primary{border-color:#006b5b;background:#006b5b;color:#fff}"
        ".uvf_fileView>.uvf_viewerShell{flex:1;min-height:0;display:flex;flex-direction:column;position:relative;background:var(--dsw-alias-bg-layer-1,#f6f8f7)}"
        ".uvf_fileView .uvf_frame{flex:1;width:100%;height:100%;border:0;transition:opacity 180ms ease}"
        ".uvf_fileView .uvf_frame_loading{opacity:0.04}"
        ".uvf_fileView .uvf_frame_ready{opacity:1}"
        ".uvf_pageCountMeta{font-size:12px;color:var(--dsw-alias-label-secondary,#566174);margin-right:2px}"
        ".uvf_pageScrollShell{overflow-y:auto;padding:16px}"
        ".uvf_pageStack{display:flex;flex-direction:column;align-items:center;gap:14px;width:100%}"
        ".uvf_pageCard{margin:0;background:#fff;border:1px solid var(--dsw-alias-border-l2,#dfe3eb);border-radius:8px;overflow:hidden;box-shadow:0 2px 8px rgba(15,23,42,0.06)}"
        ".uvf_pageImg{display:block;width:100%;height:auto}"
        ".uvf_pageNo{padding:6px 12px;text-align:center;font-size:11px;color:var(--dsw-alias-label-secondary,#566174);background:var(--dsw-alias-bg-layer-1,#f6f8f7);border-top:1px solid var(--dsw-alias-border-l2,#dfe3eb)}"
        ".uvf_panel:not(.uvf_panel_fullscreen){--uvf-review-accent:#006b5b;max-width:100%;margin:10px 0 4px;border-radius:12px;border:1px solid var(--q-line,#dfe5e3);background:var(--q-surface-0,#fff);box-shadow:0 1px 2px rgba(13,28,24,0.04);transition:border-color .16s ease,box-shadow .16s ease}"
        ".uvf_panel:not(.uvf_panel_fullscreen):hover{border-color:rgba(0,107,91,0.36);box-shadow:0 3px 10px rgba(0,107,91,0.08)}"
        ".uvf_panel:not(.uvf_panel_fullscreen) .uvf_panelHead{height:54px;min-height:54px;padding:6px 12px;border-bottom:0;cursor:pointer;background:linear-gradient(125deg,rgba(0,107,91,0.05),var(--q-surface-0,#fff) 52%)}"
        ".uvf_panel .uvf_panelGlyph{background:linear-gradient(145deg,#0f9f88,#006b5b);box-shadow:0 3px 8px rgba(0,107,91,0.18)}"
        ".uvf_panel[data-status=discarded] .uvf_panelGlyph{color:#697386;background:rgba(125,135,152,0.14);box-shadow:none}"
        ".uvf_panel .uvf_panelWorktree{color:#006b5b}"
        ".uvf_openSidebarBtn{display:inline-flex;align-items:center;gap:5px;height:28px;padding:0 11px;border-radius:7px;border:1px solid rgba(0,107,91,0.28);background:rgba(0,107,91,0.08);color:var(--q-brand-text,#006b5b);font-size:12px;font-weight:600;line-height:1;cursor:pointer;flex:none;transition:background .15s ease,border-color .15s ease,color .15s ease}"
        ".uvf_openSidebarBtn:hover{background:#006b5b;border-color:#006b5b;color:#fff}"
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
            'patterns: ["*.univer", "*.xlsx", "*.csv", "*.tsv", "*.docx", "*.pptx", "*.doc", "*.xls", "*.ppt", "*.ofd", "*.XLSX", "*.CSV", "*.TSV", "*.DOCX", "*.PPTX", "*.DOC", "*.XLS", "*.PPT", "*.OFD"]',
        )
        out = out.replace(
            'exts: ["univer"]',
            'exts: ["univer", "xlsx", "csv", "tsv", "docx", "pptx", "doc", "xls", "ppt", "ofd"]',
        )
        if "__uvf4xxCooldown" not in out:
            out = out.replace(
                "    function getFileState(file, sessionId, signal) {\n"
                "      return request(\n"
                "        `/univer-api/state?file=${encodeURIComponent(file)}&sessionId=${encodeURIComponent(sessionId)}`,\n"
                "        { signal }\n"
                "      );\n"
                "    }",
                "    const __uvf4xxCooldown = new Map();\n"
                "    function __uvfClearStateCooldown() {\n"
                "      __uvf4xxCooldown.clear();\n"
                "    }\n"
                "    async function getFileState(file, sessionId, signal) {\n"
                '      const effSid = typeof sessionId === "string" && sessionId.trim().length > 0 ? sessionId.trim() : "__workspace__";\n'
                '      const roFlag = typeof globalThis !== "undefined" && globalThis.__dshInspectContext && globalThis.__dshInspectContext.active ? "&readonly=1" : "";\n'
                '      const cacheKey = `${effSid}\\0${file}\\0${roFlag}`;\n'
                "      const hit = __uvf4xxCooldown.get(cacheKey);\n"
                "      if (hit && Date.now() < hit.until) {\n"
                "        throw hit.error;\n"
                "      }\n"
                "      try {\n"
                "        const res = await request(\n"
                "          `/univer-api/state?file=${encodeURIComponent(file)}&sessionId=${encodeURIComponent(effSid)}${roFlag}`,\n"
                "          { signal }\n"
                "        );\n"
                "        __uvf4xxCooldown.delete(cacheKey);\n"
                "        return res;\n"
                "      } catch (err) {\n"
                "        if (err instanceof UniverApiError && err.status >= 400 && err.status < 500) {\n"
                "          __uvf4xxCooldown.set(cacheKey, { error: err, until: Date.now() + 5000 });\n"
                "        }\n"
                "        throw err;\n"
                "      }\n"
                "    }",
                1,
            )
            out = out.replace(
                "    async function request(path, init) {\n",
                "    async function request(path, init) {\n"
                '      if (init && init.method && String(init.method).toUpperCase() !== "GET" && typeof __uvfClearStateCooldown === "function") {\n'
                "        __uvfClearStateCooldown();\n"
                "      }\n",
                1,
            )
            out = out.replace(
                "    function useUniverStates(files, sessionId, onObservation) {\n"
                "      const [cache, setCache] = React.useState({ sessionId, files: {} });\n"
                '      const key = files.join("\\0");\n'
                "      React.useEffect(() => {\n"
                '        const trackedFiles = key === "" ? [] : key.split("\\0");\n'
                "        const tracked = new Set(trackedFiles);\n"
                "        setCache((current) => ({\n"
                "          sessionId,\n"
                "          files: current.sessionId === sessionId ? Object.fromEntries(Object.entries(current.files).filter(([file]) => tracked.has(file))) : {}\n"
                "        }));\n"
                "        if (trackedFiles.length === 0) return;\n"
                "        const controller = new AbortController();\n"
                "        let polling = false;\n"
                "        const poll = async () => {\n"
                "          if (polling) return;\n"
                "          polling = true;\n"
                "          for (const file of trackedFiles) {\n"
                "            try {\n"
                "              const state = await getFileState(file, sessionId, controller.signal);\n"
                "              if (controller.signal.aborted) return;\n"
                "              onObservation?.(file, state);\n"
                "              setCache((previous) => ({ sessionId, files: { ...previous.files, [file]: { state } } }));\n"
                "            } catch (cause) {\n"
                "              if (controller.signal.aborted) return;\n"
                "              const error = cause instanceof Error ? cause : new Error(String(cause));\n"
                "              if (isMissingUniverFile(error)) onObservation?.(file, null);\n"
                "              const rejected = error instanceof UniverApiError && error.status >= 400 && error.status < 500;\n"
                "              setCache((previous) => ({\n"
                "                sessionId,\n"
                "                files: {\n"
                "                  ...previous.files,\n"
                "                  [file]: rejected ? { error } : { ...previous.files[file], error }\n"
                "                }\n"
                "              }));\n"
                "            }\n"
                "          }\n"
                "          polling = false;\n"
                "        };\n"
                "        void poll();\n"
                "        const timer = window.setInterval(() => void poll(), 900);\n"
                "        const onVisibility = () => {\n"
                '          if (document.visibilityState === "visible") void poll();\n'
                "        };\n"
                '        document.addEventListener("visibilitychange", onVisibility);\n'
                "        return () => {\n"
                "          controller.abort();\n"
                "          window.clearInterval(timer);\n"
                '          document.removeEventListener("visibilitychange", onVisibility);\n'
                "        };\n"
                "      }, [key, sessionId, onObservation]);\n"
                "      return cache.sessionId === sessionId ? cache.files : {};\n"
                "    }",
                "    function useUniverStates(files, sessionId, onObservation) {\n"
                '      const effSessionId = typeof sessionId === "string" && sessionId.trim().length > 0 ? sessionId.trim() : "__workspace__";\n'
                "      const [cache, setCache] = React.useState({ sessionId: effSessionId, files: {} });\n"
                "      const onObservationRef = React.useRef(onObservation);\n"
                "      onObservationRef.current = onObservation;\n"
                '      const key = files.join("\\0");\n'
                "      React.useEffect(() => {\n"
                '        const trackedFiles = key === "" ? [] : key.split("\\0");\n'
                "        const tracked = new Set(trackedFiles);\n"
                "        setCache((current) => ({\n"
                "          sessionId: effSessionId,\n"
                "          files: current.sessionId === effSessionId ? Object.fromEntries(Object.entries(current.files).filter(([file]) => tracked.has(file))) : {}\n"
                "        }));\n"
                "        if (trackedFiles.length === 0) return;\n"
                "        const controller = new AbortController();\n"
                "        const rejectedFiles = new Set();\n"
                "        let polling = false;\n"
                "        let timer = 0;\n"
                "        let lastActiveAt = Date.now();\n"
                "        let pausedForIdle = false;\n"
                "        const IDLE_PAUSE_MS = 5 * 60 * 1000;\n"
                "        const poll = async () => {\n"
                "          if (polling) return;\n"
                "          const pendingFiles = trackedFiles.filter((f) => !rejectedFiles.has(f));\n"
                "          if (pendingFiles.length === 0) {\n"
                "            if (timer) { window.clearInterval(timer); timer = 0; }\n"
                "            return;\n"
                "          }\n"
                "          polling = true;\n"
                "          for (const file of pendingFiles) {\n"
                "            try {\n"
                "              const state = await getFileState(file, effSessionId, controller.signal);\n"
                "              if (controller.signal.aborted) return;\n"
                "              onObservationRef.current?.(file, state);\n"
                "              setCache((previous) => ({ sessionId: effSessionId, files: { ...previous.files, [file]: { state } } }));\n"
                "            } catch (cause) {\n"
                "              if (controller.signal.aborted) return;\n"
                "              const error = cause instanceof Error ? cause : new Error(String(cause));\n"
                "              if (isMissingUniverFile(error)) onObservationRef.current?.(file, null);\n"
                "              const rejected = error instanceof UniverApiError && error.status >= 400 && error.status < 500;\n"
                "              if (rejected) rejectedFiles.add(file);\n"
                "              setCache((previous) => ({\n"
                "                sessionId: effSessionId,\n"
                "                files: {\n"
                "                  ...previous.files,\n"
                "                  [file]: rejected ? { error } : { ...previous.files[file], error }\n"
                "                }\n"
                "              }));\n"
                "            }\n"
                "          }\n"
                "          if (rejectedFiles.size >= trackedFiles.length && timer) {\n"
                "            window.clearInterval(timer);\n"
                "            timer = 0;\n"
                "          }\n"
                "          polling = false;\n"
                "        };\n"
                "        const markActive = () => {\n"
                "          const wasPaused = pausedForIdle;\n"
                "          lastActiveAt = Date.now();\n"
                "          if (wasPaused && !document.hidden) {\n"
                "            pausedForIdle = false;\n"
                "            void poll();\n"
                "          }\n"
                "        };\n"
                "        const onFocus = () => {\n"
                "          lastActiveAt = Date.now();\n"
                "          if (!document.hidden) {\n"
                "            pausedForIdle = false;\n"
                "            void poll();\n"
                "          }\n"
                "        };\n"
                "        const onVisibility = () => {\n"
                '          if (document.visibilityState === "visible" && !document.hidden) {\n'
                "            lastActiveAt = Date.now();\n"
                "            pausedForIdle = false;\n"
                "            void poll();\n"
                "          }\n"
                "        };\n"
                '        const actEvents = ["pointerdown", "keydown", "wheel", "touchstart"];\n'
                "        for (const ev of actEvents) window.addEventListener(ev, markActive, { passive: true, capture: true });\n"
                '        window.addEventListener("focus", onFocus);\n'
                '        window.addEventListener("dsh:univer-state-refresh", onFocus);\n'
                '        document.addEventListener("visibilitychange", onVisibility);\n'
                "        void poll();\n"
                "        timer = window.setInterval(() => {\n"
                "          if (document.hidden || Date.now() - lastActiveAt >= IDLE_PAUSE_MS) {\n"
                "            pausedForIdle = true;\n"
                "            return;\n"
                "          }\n"
                "          void poll();\n"
                "        }, 3000);\n"
                "        return () => {\n"
                "          controller.abort();\n"
                "          if (timer) window.clearInterval(timer);\n"
                "          for (const ev of actEvents) window.removeEventListener(ev, markActive, true);\n"
                '          window.removeEventListener("focus", onFocus);\n'
                '          window.removeEventListener("dsh:univer-state-refresh", onFocus);\n'
                '          document.removeEventListener("visibilitychange", onVisibility);\n'
                "        };\n"
                "      }, [key, effSessionId]);\n"
                "      return cache.sessionId === effSessionId ? cache.files : {};\n"
                "    }",
                1,
            )
        out = out.replace(
            "window.setInterval(() => void poll(), 900)",
            'window.setInterval(() => (typeof document === "undefined" || !document.hidden) && (typeof window === "undefined" || !window.__dshUvfLastActiveAt || Date.now() - window.__dshUvfLastActiveAt < 300000) && void poll(), 3000)',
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
        if "__uvfOpenInRightSidebar" not in out:
            out = out.replace(
                "    function fileAddressBasename(address) {\n"
                "      const parsed = parseFileAddress(address);\n"
                '      const segments = (parsed?.path ?? address).split("/").filter((segment) => segment.length > 0);\n'
                "      return segments[segments.length - 1] ?? address;\n"
                "    }",
                "    function fileAddressBasename(address) {\n"
                "      const parsed = parseFileAddress(address);\n"
                '      const segments = (parsed?.path ?? address).split("/").filter((segment) => segment.length > 0);\n'
                "      const raw = segments[segments.length - 1] ?? address;\n"
                '      return typeof raw === "string" ? (raw.replace(/\\.univer$/i, "") || raw) : raw;\n'
                "    }",
                1,
            )
            out = out.replace(
                '"settings.autoOpenLivePreview": "\\u81EA\\u52A8\\u6253\\u5F00\\u5B9E\\u65F6\\u9884\\u89C8"',
                '"settings.autoOpenLivePreview": "自动在右侧分屏打开实时预览"',
            )
            out = out.replace(
                '"settings.autoOpenLivePreviewHint": "Agent \\u4FEE\\u6539\\u6587\\u6863\\u65F6\\u81EA\\u52A8\\u663E\\u793A\\u6D6E\\u52A8\\u9884\\u89C8\\u7A97\\u53E3\\uFF1B\\u5173\\u95ED\\u540E\\u4ECD\\u4FDD\\u7559\\u4F1A\\u8BDD\\u5BA1\\u9605\\u5361\\u7247\\u3002"',
                '"settings.autoOpenLivePreviewHint": "智能体新建或修改文档表格时自动在右侧宽屏画布展开；关闭后仅保留会话紧凑文件卡片，点击按需打开。"',
            )
            out = out.replace(
                "            preferredUnitId: outcome.preferredUnitId,\n"
                "            historical,\n"
                "            t: props.t,\n"
                "            viewerLocale: props.getViewerLocale()\n",
                "            preferredUnitId: outcome.preferredUnitId,\n"
                "            historical,\n"
                "            cwd: props.cwd,\n"
                "            sessionId: props.sessionId,\n"
                "            t: props.t,\n"
                "            viewerLocale: props.getViewerLocale()\n",
                1,
            )
            _compact_review_panel = """function __uvfToWorkspaceRelPath(rawFile, cwd) {
      let p = String(rawFile || "").trim().replace(/\\\\/g, "/");
      if (!p) return "";
      const bases = [];
      if (typeof cwd === "string" && cwd.trim()) {
        bases.push(cwd.trim().replace(/\\\\/g, "/").replace(/\\/+$/, ""));
      }
      bases.push("/home/dsh/工作空间");
      for (const base of bases) {
        if (base && (p === base || p.startsWith(base + "/"))) {
          p = p === base ? "" : p.slice(base.length + 1);
          break;
        }
      }
      return p.replace(/^\\.\\//, "").replace(/^\\/+/, "");
    }
    function __uvfFormatCardLabels(rawFile, cwd, worktreeTitle) {
      const rel = __uvfToWorkspaceRelPath(rawFile, cwd);
      const rawBase = basename(rel || String(rawFile || ""));
      const cleanTitle = rawBase.replace(/\\.univer$/i, "") || rawBase;
      const visibleRel = rel.startsWith(".univer-office-cache/")
        ? rel.slice(".univer-office-cache/".length)
        : rel;
      const slashAt = visibleRel.lastIndexOf("/");
      const folderLabel = slashAt > 0 ? visibleRel.slice(0, slashAt) : "";
      const subMeta = folderLabel
        ? `资料库 · ${folderLabel}`
        : "在线办公画布 · 点击在右侧宽屏打开";
      const showWt = Boolean(worktreeTitle && worktreeTitle !== cleanTitle);
      return { rel, cleanTitle, subMeta, showWt };
    }
    async function __uvfOpenInRightSidebar(rawFile, opts) {
      if (typeof window === "undefined") return false;
      const options = opts && typeof opts === "object" ? opts : {};
      const rel = __uvfToWorkspaceRelPath(rawFile, options.cwd);
      if (!rel) return false;
      const hint = {
        path: rel,
        worktreeId: options.worktreeId ?? null,
        unitId: options.preferredUnitId ?? void 0,
        ts: Date.now()
      };
      window.__dshUniverSidebarHint = hint;
      try {
        window.dispatchEvent(new CustomEvent("dsh:univer-sidebar-target", { detail: hint }));
      } catch {
      }
      const inspectActive = Boolean(typeof globalThis !== "undefined" && globalThis.__dshInspectContext && globalThis.__dshInspectContext.active);
      if (typeof window.__dshOpenNativeFilePreview === "function") {
        try {
          return Boolean(
            await window.__dshOpenNativeFilePreview(rel, {
              readOnly: inspectActive,
              keepPanel: true,
              sessionId: options.sessionId || ""
            })
          );
        } catch {
          return false;
        }
      }
      return false;
    }
    function ReviewPanel(props) {
      const [fullscreen, setFullscreen] = React5.useState(false);
      const [placeholderHeight, setPlaceholderHeight] = React5.useState(0);
      const panelRef = React5.useRef(null);
      const [selected, setSelected] = React5.useState(
        props.preferredUnitId ?? void 0
      );
      const worktree = props.worktreeId === null ? void 0 : props.state?.worktrees.find((entry) => entry.worktreeId === props.worktreeId);
      const status = props.state === void 0 ? props.error === void 0 ? "loading" : "unavailable" : props.worktreeId === null ? "trunk" : worktree?.status ?? "unavailable";
      const units = worktree?.units ?? [];
      const selectedUnit = selected !== void 0 && units.some((unit) => unit.unitId === selected) ? selected : props.preferredUnitId !== null && units.some((unit) => unit.unitId === props.preferredUnitId) ? props.preferredUnitId : units[0]?.unitId;
      const target = cardTarget(props.state, props.worktreeId, worktree, selectedUnit);
      const url = target === void 0 ? void 0 : localizeViewerUrl(reviewPageUrl(target), props.viewerLocale);
      const title = worktree?.name || worktree?.worktreeId || props.t("dock.currentVersion");
      const merged = status === "merged";
      const discarded = status === "discarded";
      const open = fullscreen;
      const inspectActive = Boolean(typeof globalThis !== "undefined" && globalThis.__dshInspectContext && globalThis.__dshInspectContext.active);
      const { cleanTitle, subMeta, showWt } = __uvfFormatCardLabels(props.file, props.cwd, title);
      const handleOpenRightSidebar = () => {
        void __uvfOpenInRightSidebar(props.file, {
          cwd: props.cwd,
          sessionId: props.sessionId,
          worktreeId: props.worktreeId,
          preferredUnitId: selectedUnit
        });
      };
      React5.useEffect(() => {
        if (props.preferredUnitId !== null) setSelected(props.preferredUnitId);
      }, [props.preferredUnitId]);
      React5.useEffect(() => {
        if (!fullscreen) return;
        const onKeyDown = (event) => {
          if (event.key === "Escape" && !event.defaultPrevented) setFullscreen(false);
        };
        const frame = panelRef.current?.querySelector("iframe");
        let viewerWindow = null;
        const listenToViewer = () => {
          viewerWindow?.removeEventListener("keydown", onKeyDown);
          viewerWindow = frame?.contentDocument?.defaultView ?? null;
          viewerWindow?.addEventListener("keydown", onKeyDown);
        };
        listenToViewer();
        frame?.addEventListener("load", listenToViewer);
        window.addEventListener("keydown", onKeyDown);
        return () => {
          window.removeEventListener("keydown", onKeyDown);
          frame?.removeEventListener("load", listenToViewer);
          viewerWindow?.removeEventListener("keydown", onKeyDown);
        };
      }, [fullscreen, url]);
      React5.useLayoutEffect(() => {
        const panel2 = panelRef.current;
        if (!fullscreen || panel2 === null) return;
        panel2.close();
        panel2.showModal();
        const control = panel2.querySelector("[data-panel-action=fullscreen]");
        control?.focus({ preventScroll: true });
        return () => {
          panel2.close();
          panel2.show();
          control?.focus({ preventScroll: true });
        };
      }, [fullscreen]);
      const sidebarBtnText = inspectActive ? "右侧查看" : status === "ready" ? "右侧审阅" : "右侧编辑";
      const panel = /* @__PURE__ */ (0, import_jsx_runtime3.jsxs)(
        "dialog",
        {
          open: true,
          ref: panelRef,
          role: fullscreen ? "dialog" : "region",
          "aria-modal": fullscreen ? true : void 0,
          onCancel: (event) => {
            event.preventDefault();
            setFullscreen(false);
          },
          className: `uvf_panel${fullscreen ? " uvf_panel_fullscreen" : ""}${props.historical ? " uvf_panel_history" : ""}`,
          "data-status": status,
          "data-testid": "univer-compact-review-card",
          "aria-label": cleanTitle,
          children: [
            /* @__PURE__ */ (0, import_jsx_runtime3.jsxs)("header", {
              className: "uvf_panelHead",
              onClick: (event) => {
                if (fullscreen) return;
                if (event.target && typeof event.target.closest === "function" && event.target.closest("button")) return;
                handleOpenRightSidebar();
              },
              children: [
                /* @__PURE__ */ (0, import_jsx_runtime3.jsx)("span", { className: "uvf_panelGlyph", "aria-hidden": "true", children: /* @__PURE__ */ (0, import_jsx_runtime3.jsx)(UniverMark, { merged, discarded }) }),
                /* @__PURE__ */ (0, import_jsx_runtime3.jsxs)("span", { className: "uvf_panelIdentity", children: [
                  /* @__PURE__ */ (0, import_jsx_runtime3.jsxs)("span", { className: "uvf_panelTitleRow", children: [
                    /* @__PURE__ */ (0, import_jsx_runtime3.jsx)("span", { className: "uvf_panelTitle", children: cleanTitle }),
                    showWt ? /* @__PURE__ */ (0, import_jsx_runtime3.jsx)("span", { className: "uvf_panelWorktree", children: title }) : null
                  ] }),
                  /* @__PURE__ */ (0, import_jsx_runtime3.jsx)("span", { className: "uvf_panelMeta", title: subMeta, children: subMeta })
                ] }),
                /* @__PURE__ */ (0, import_jsx_runtime3.jsxs)("span", { className: "uvf_panelChip", "data-status": status, children: [
                  /* @__PURE__ */ (0, import_jsx_runtime3.jsx)("span", { className: "uvf_panelStatusDot", "aria-hidden": "true" }),
                  statusLabel(status, props.t)
                ] }),
                fullscreen ? null : /* @__PURE__ */ (0, import_jsx_runtime3.jsx)(
                  "button",
                  {
                    type: "button",
                    className: "uvf_openSidebarBtn",
                    "data-panel-action": "open-sidebar",
                    "data-testid": "univer-open-right-sidebar-btn",
                    onClick: (event) => {
                      event.stopPropagation();
                      handleOpenRightSidebar();
                    },
                    children: sidebarBtnText
                  }
                ),
                /* @__PURE__ */ (0, import_jsx_runtime3.jsx)(
                  PanelControl,
                  {
                    action: "fullscreen",
                    label: props.t(fullscreen ? "dock.exitFullscreen" : "dock.fullscreen"),
                    onClick: (event) => {
                      if (event && typeof event.stopPropagation === "function") event.stopPropagation();
                      if (!fullscreen)
                        setPlaceholderHeight(panelRef.current?.getBoundingClientRect().height ?? 0);
                      setFullscreen((value) => !value);
                    },
                    children: /* @__PURE__ */ (0, import_jsx_runtime3.jsx)(FullscreenIcon, { restored: fullscreen })
                  }
                )
              ]
            }),
            /* @__PURE__ */ (0, import_jsx_runtime3.jsx)("div", { className: "uvf_panelContent", hidden: !open, children: /* @__PURE__ */ (0, import_jsx_runtime3.jsxs)("div", { className: "uvf_panelBody", children: [
              /* @__PURE__ */ (0, import_jsx_runtime3.jsx)(UnitChips, { units, selected: selectedUnit, t: props.t, onSelect: setSelected }),
              url === void 0 ? /* @__PURE__ */ (0, import_jsx_runtime3.jsx)("div", { className: "uvf_panelUnavailable", children: open ? /* @__PURE__ */ (0, import_jsx_runtime3.jsx)(
                PreviewNotice,
                {
                  t: props.t,
                  error: props.error,
                  loading: status === "loading",
                  gatewayStopped: props.state?.gatewayRunning === false
                }
              ) : null }) : open ? (
                /* @__PURE__ */ (0, import_jsx_runtime3.jsx)("iframe", { className: "uvf_panelFrame", src: url, title })
              ) : null
            ] }) })
          ]
        }
      );
      return /* @__PURE__ */ (0, import_jsx_runtime3.jsxs)(import_jsx_runtime3.Fragment, { children: [
        fullscreen ? /* @__PURE__ */ (0, import_jsx_runtime3.jsx)(
          "div",
          {
            className: "uvf_panelPlaceholder",
            style: { height: placeholderHeight },
            "aria-hidden": "true"
          }
        ) : null,
        panel
      ] });
    }"""
            out = re.sub(
                r"function ReviewPanel\(props\)\s*\{.*?\n    \}\n    function cardTarget\(",
                lambda _: _compact_review_panel + "\n    function cardTarget(",
                out,
                count=1,
                flags=re.DOTALL,
            )
            _split_sidebar_dock = """function UniverSessionDock(props) {
      const turnFiles = React13.useMemo(
        () => turnFilesOfTimeline(props.timeline, props.cwd),
        [props.timeline, props.cwd]
      );
      const seen = React13.useRef(/* @__PURE__ */ new Set());
      const livePreviewEnabled = React13.useSyncExternalStore(
        props.preferences.subscribe,
        () => props.preferences.getSnapshot().livePreview,
        () => props.preferences.getSnapshot().livePreview
      );
      const { dismissedFiles, sessionId, running, cwd } = props;
      React13.useEffect(() => {
        const inspectActive = Boolean(typeof globalThis !== "undefined" && globalThis.__dshInspectContext && globalThis.__dshInspectContext.active);
        if (!running || !livePreviewEnabled || inspectActive) {
          for (const file of turnFiles) {
            for (const operation of file.operations) {
              seen.current.add(operation.callId);
            }
          }
          return;
        }
        let latestCandidate = null;
        for (const file of turnFiles) {
          if (dismissedFiles.get(sessionId)?.has(file.file)) continue;
          for (const operation of file.operations) {
            if (seen.current.has(operation.callId)) continue;
            seen.current.add(operation.callId);
            if (operation.phase === "failed" || !opensFloatingWindow(operation)) continue;
            const candidate = openWindowOf(operation, file.file);
            if (candidate !== null) {
              latestCandidate = candidate;
            }
          }
        }
        if (latestCandidate !== null) {
          void __uvfOpenInRightSidebar(latestCandidate.file, {
            cwd,
            sessionId,
            worktreeId: latestCandidate.worktreeId,
            preferredUnitId: latestCandidate.preferredUnitId
          });
        }
      }, [turnFiles, running, livePreviewEnabled, dismissedFiles, sessionId, cwd]);
      return /* @__PURE__ */ (0, import_jsx_runtime10.jsx)(import_jsx_runtime10.Fragment, {});
    }"""
            out = re.sub(
                r"function UniverSessionDock\(props\)\s*\{.*?\n    \}\n    function openWindowOf\(",
                lambda _: _split_sidebar_dock + "\n    function openWindowOf(",
                out,
                count=1,
                flags=re.DOTALL,
            )
        if "__dshUniverAssetsPrefetched" not in out:
            out = out.replace(
                "    function apply(ctx) {\n"
                "      const getViewerLocale = () => viewerLocaleOf(ctx.locale.getSnapshot().active);",
                "    function apply(ctx) {\n"
                "      ctx.effect(() => {\n"
                '        if (typeof window === "undefined" || typeof fetch !== "function" || window.__dshUniverAssetsPrefetched) {\n'
                "          return () => void 0;\n"
                "        }\n"
                "        let cancelled = false;\n"
                "        const runPrefetch = () => {\n"
                "          if (cancelled || window.__dshUniverAssetsPrefetched) return;\n"
                "          window.__dshUniverAssetsPrefetched = true;\n"
                f"          const jhp = {_JHUB_SUBPATH_EXPR};\n"
                "          const viewerRoot = `${window.location.origin}${jhp}/univer-viewer/`;\n"
                '          fetch(`${viewerRoot}index.html`, { credentials: "same-origin", priority: "low" })\n'
                '            .then((r) => (r && r.ok ? r.text() : ""))\n'
                "            .then(async (html) => {\n"
                "              if (cancelled || !html) return;\n"
                "              const assets = [];\n"
                "              const re = /(?:src|href)=[\"']\\.\\/assets\\/([^\"'?#]+\\.(?:js|css))[\"']/g;\n"
                "              let m;\n"
                "              while ((m = re.exec(html)) !== null) {\n"
                "                if (m[1] && !assets.includes(m[1])) assets.push(m[1]);\n"
                "              }\n"
                "              for (const name of assets) {\n"
                "                if (cancelled) break;\n"
                '                await fetch(`${viewerRoot}assets/${name}`, { credentials: "same-origin", priority: "low" })\n'
                "                  .then((ar) => (ar && ar.ok ? ar.arrayBuffer() : null))\n"
                "                  .catch(() => null);\n"
                "              }\n"
                "            })\n"
                "            .catch(() => {});\n"
                "        };\n"
                "        const timer = window.setTimeout(() => {\n"
                '          if (typeof window.requestIdleCallback === "function") {\n'
                "            window.requestIdleCallback(runPrefetch, { timeout: 4000 });\n"
                "          } else {\n"
                "            runPrefetch();\n"
                "          }\n"
                "        }, 2500);\n"
                "        return () => {\n"
                "          cancelled = true;\n"
                "          window.clearTimeout(timer);\n"
                "        };\n"
                '      }, "univer: idle viewer asset prefetch");\n'
                "      const getViewerLocale = () => viewerLocaleOf(ctx.locale.getSnapshot().active);",
                1,
            )
        return out

    _patch_text_file(pkg_dir / "lib" / "client.js", _patch_univer_client)

    # 4. artifacts/viewer/index.html: 静态资源改相对路径 ./assets/，在 <head> 首位注入旧内核按需兼容探测脚本
    #    （复用宿主 /dsh-compat/polyfill.js），挂载同源公文字库，并在保留 verbatim <div id="app"></div>
    #    （供上游 gatewayIsHealthy 探活匹配）的前提下追加同级 #uvf-boot-skel 青衡骨架，Univer 挂载后纯 CSS 自动隐藏
    _UNIVER_VIEWER_BOOT_SKELETON = (
        '<div id="app"></div>'
        '<style id="uvf-boot-skel-css">'
        'html,body,#app{margin:0;padding:0;width:100%;height:100%;background:#f6f8f7;font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}'
        '@keyframes uvfSkelShimmer{0%{background-position:200% 0}100%{background-position:-200% 0}}'
        '@keyframes uvfSkelPulse{0%,100%{opacity:1}50%{opacity:.4}}'
        '#app:not(:empty)~#uvf-boot-skel{display:none!important}'
        '.uvf-boot-skel{position:fixed;inset:0;z-index:9999;display:flex;flex-direction:column;width:100%;height:100%;box-sizing:border-box;background:#f6f8f7;color:#566174}'
        '.uvf-boot-skel-bar{display:flex;align-items:center;justify-content:space-between;height:40px;padding:0 16px;background:#fff;border-bottom:1px solid #e6ecea;box-sizing:border-box}'
        '.uvf-boot-skel-pills{display:flex;align-items:center;gap:10px}'
        '.uvf-boot-skel-pill{height:12px;border-radius:6px;background:linear-gradient(90deg,#edf2f0 25%,#e2eae7 50%,#edf2f0 75%);background-size:200% 100%;animation:uvfSkelShimmer 1.4s ease-in-out infinite}'
        '.uvf-boot-skel-status{display:inline-flex;align-items:center;gap:7px;font-size:12px;color:#566174}'
        '.uvf-boot-skel-dot{width:7px;height:7px;border-radius:999px;background:#006b5b;animation:uvfSkelPulse 1.2s ease-in-out infinite}'
        '.uvf-boot-skel-body{flex:1;display:flex;justify-content:center;padding:24px 18px;box-sizing:border-box;overflow:hidden}'
        '.uvf-boot-skel-sheet{width:min(760px,100%);background:#fff;border:1px solid #e6ecea;border-radius:8px;padding:28px 30px;box-sizing:border-box;display:flex;flex-direction:column;gap:14px}'
        '.uvf-boot-skel-line{height:12px;border-radius:6px;background:linear-gradient(90deg,#f1f5f3 25%,#e5edea 50%,#f1f5f3 75%);background-size:200% 100%;animation:uvfSkelShimmer 1.4s ease-in-out infinite}'
        '.uvf-boot-skel-title{height:20px;width:44%;margin-bottom:6px}'
        '</style>'
        '<div id="uvf-boot-skel" class="uvf-boot-skel" role="status" aria-live="polite">'
        '<div class="uvf-boot-skel-bar">'
        '<div class="uvf-boot-skel-pills">'
        '<span class="uvf-boot-skel-pill" style="width:54px"></span>'
        '<span class="uvf-boot-skel-pill" style="width:42px"></span>'
        '<span class="uvf-boot-skel-pill" style="width:68px"></span>'
        '</div>'
        '<div class="uvf-boot-skel-status"><span class="uvf-boot-skel-dot"></span><span>正在加载在线文档工作区…</span></div>'
        '</div>'
        '<div class="uvf-boot-skel-body"><div class="uvf-boot-skel-sheet">'
        '<div class="uvf-boot-skel-line uvf-boot-skel-title"></div>'
        '<div class="uvf-boot-skel-line" style="width:92%"></div>'
        '<div class="uvf-boot-skel-line" style="width:86%"></div>'
        '<div class="uvf-boot-skel-line" style="width:78%"></div>'
        '<div class="uvf-boot-skel-line" style="width:64%;margin-top:8px"></div>'
        '<div class="uvf-boot-skel-line" style="width:88%"></div>'
        '<div class="uvf-boot-skel-line" style="width:72%"></div>'
        '</div></div></div>'
    )

    _UNIVER_ANCHOR_SCRIPT = (
        '<script id="uvf-anchor-jump">(function(){try{'
        'var q=new URLSearchParams(location.search),sh=(q.get("sheet")||"").trim(),rg=(q.get("range")||"").trim();'
        'if(!sh&&!rg)return;var n=0,t=setInterval(function(){n++;var api=window.univerAPI,wb=api&&api.getActiveWorkbook&&api.getActiveWorkbook();'
        'if(!wb){if(n>50)clearInterval(t);return;}clearInterval(t);try{'
        'var s=null;if(sh){s=(wb.getSheetByName&&wb.getSheetByName(sh))||null;'
        'if(!s&&wb.getSheets){var arr=wb.getSheets()||[],lo=sh.toLowerCase();for(var i=0;i<arr.length;i++){var nm=String((arr[i].getSheetName&&arr[i].getSheetName())||"");if(nm===sh||nm.toLowerCase()===lo){s=arr[i];break;}}'
        'if(!s&&/^\\d+$/.test(sh)){var idx=parseInt(sh,10);s=arr[idx-1]||arr[idx]||null;}}'
        'if(s&&wb.setActiveSheet)wb.setActiveSheet(s);else if(s&&s.activate)s.activate();}'
        'var act=(wb.getActiveSheet&&wb.getActiveSheet())||s;if(act&&rg){var cr=rg.indexOf("!")>=0?rg.split("!").pop():rg;'
        'var r=act.getRange&&act.getRange(cr);if(r){if(r.activate)r.activate();if(act.scrollToCell&&r.getRow)act.scrollToCell(Math.max(0,r.getRow()-2),Math.max(0,r.getColumn()-1));}}'
        '}catch(_e){}},150);}catch(_e2){}})();</script>'
    )

    def _patch_univer_viewer_html(src: str) -> str:
        out = src.replace('"/univer-viewer/assets/', '"./assets/')
        if "__DSH_COMPAT_URL__" not in out and "/dsh-compat/polyfill.js" not in out:
            out = re.sub(
                r"(<head(?:\s[^>]*)?>)",
                lambda m: m.group(1) + "\n    " + _UNIVER_VIEWER_COMPAT_TAG,
                out,
                count=1,
                flags=re.IGNORECASE,
            )
        font_link = '<link rel="stylesheet" href="../api/dsh-web-fonts/fonts.css">'
        if "dsh-web-fonts/fonts.css" not in out and "</head>" in out:
            out = out.replace("</head>", f"  {font_link}\n</head>", 1)
        if "uvf-boot-skel" not in out and '<div id="app"></div>' in out:
            out = out.replace('<div id="app"></div>', _UNIVER_VIEWER_BOOT_SKELETON, 1)
        if "uvf-anchor-jump" not in out and "</body>" in out:
            out = out.replace("</body>", f"  {_UNIVER_ANCHOR_SCRIPT}\n</body>", 1)
        return out

    _patch_text_file(
        pkg_dir / "artifacts" / "viewer" / "index.html",
        _patch_univer_viewer_html,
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

    # 7. 修复 OOXML w:docGrid/@w:charSpace (1/4096 pt) 被原生导入器误按 twips (1/20 pt) 放大 204.8 倍及网格步长乘法缺陷
    _patch_univer_doc_grid_charspace(pkg_dir)

    # 7b. 修复 Univer Facade transformHorizontalAlignment / transformVerticalAlignment 漏处理 "right" 与数字枚举 0/1/2/3 的缺陷
    _patch_univer_alignment_enums(pkg_dir)

    # 8. 生成常驻保活 unit-content-daemon.mjs（避免每次导入/导出重复冷解析 35.9MB worker-chunks）
    _build_univer_unit_content_daemon(pkg_dir)

    # 9. 开启 gateway.cjs sirv 预压缩静态文件直出（gzip: true）并在构建期预生成 viewer/assets/*.gz
    _enable_univer_gateway_precompressed_assets(pkg_dir)


_UNIVER_WORKER_ONESHOT_ENTRY_BLOCK = (
    "var envelope = await main().then(\n"
    "  (result) => ({ ok: true, result }),\n"
    "  (error) => ({\n"
    "    ok: false,\n"
    "    error: {\n"
    "      code: errorCode(error),\n"
    "      message: error instanceof Error ? error.message : String(error)\n"
    "    }\n"
    "  })\n"
    ");\n"
    "process.stdout.write(`${JSON.stringify(envelope)}\n"
    "`);\n"
    "if (!envelope.ok) process.exitCode = 1;\n"
    "async function main() {\n"
    "  const request = parseRequest(JSON.parse(await readStdin()));\n"
    "  await (0, import_exchange_node2.configureExchange)(univerServerCredentials(process.env));"
)

_UNIVER_WORKER_DAEMON_ENTRY_BLOCK = (
    'const __dshCreateRl = require("node:readline").createInterface;\n'
    'const __DSH_UCW_RES_PREFIX = "__DSH_UCW_RES__:";\n'
    "const __dshRawStdoutWrite = process.stdout.write.bind(process.stdout);\n"
    "console.log = console.info = console.debug = (...args) => console.error(...args);\n"
    "let __dshExchangeInitPromise = null;\n"
    "function __dshEnsureExchangeConfigured() {\n"
    "  if (!__dshExchangeInitPromise) {\n"
    "    __dshExchangeInitPromise = Promise.resolve()\n"
    "      .then(() => (0, import_exchange_node2.configureExchange)(univerServerCredentials(process.env)))\n"
    "      .catch((err) => {\n"
    "        __dshExchangeInitPromise = null;\n"
    "        throw err;\n"
    "      });\n"
    "  }\n"
    "  return __dshExchangeInitPromise;\n"
    "}\n"
    "const __dshRl = __dshCreateRl({ input: process.stdin, crlfDelay: Infinity });\n"
    "let __dshQueue = Promise.resolve();\n"
    '__dshRl.on("line", (rawLine) => {\n'
    '  const trimmed = String(rawLine || "").trim();\n'
    "  if (!trimmed) return;\n"
    "  __dshQueue = __dshQueue.then(async () => {\n"
    "    let msgId = 0;\n"
    "    let payload = null;\n"
    "    try {\n"
    "      const parsed = JSON.parse(trimmed);\n"
    "      msgId = parsed && parsed.id !== void 0 ? parsed.id : 0;\n"
    "      payload = parsed && parsed.request !== void 0 ? parsed.request : parsed;\n"
    "    } catch (parseErr) {\n"
    "      const badEnv = {\n"
    "        ok: false,\n"
    "        error: {\n"
    '          code: "UNIT_CONTENT_WORKER_REQUEST_INVALID",\n'
    "          message: parseErr instanceof Error ? parseErr.message : String(parseErr)\n"
    "        }\n"
    "      };\n"
    "      __dshRawStdoutWrite(`${__DSH_UCW_RES_PREFIX}${JSON.stringify({ id: msgId, envelope: badEnv })}\\n`);\n"
    "      return;\n"
    "    }\n"
    "    const envelope = await handleDaemonRequest(payload).then(\n"
    "      (result) => ({ ok: true, result }),\n"
    "      (error) => ({\n"
    "        ok: false,\n"
    "        error: {\n"
    "          code: errorCode(error),\n"
    "          message: error instanceof Error ? error.message : String(error)\n"
    "        }\n"
    "      })\n"
    "    );\n"
    "    __dshRawStdoutWrite(`${__DSH_UCW_RES_PREFIX}${JSON.stringify({ id: msgId, envelope })}\\n`);\n"
    "  });\n"
    "});\n"
    '__dshRl.on("close", () => {\n'
    "  __dshQueue.finally(() => process.exit(0));\n"
    "});\n"
    "async function handleDaemonRequest(rawRequest) {\n"
    '  if (rawRequest && typeof rawRequest === "object" && rawRequest.operation === "__ping__") {\n'
    "    await __dshEnsureExchangeConfigured();\n"
    "    return { pong: true, pid: process.pid };\n"
    "  }\n"
    "  const request = parseRequest(rawRequest);\n"
    "  await __dshEnsureExchangeConfigured();"
)


def _patch_univer_alignment_enums(pkg_dir: Path) -> None:
    """修复 Univer Facade 对齐转换函数漏支持 'right' / 'general' 与数字枚举 0/1/2/3 导致 ToolCallError: Invalid horizontal alignment: 2 的缺陷。"""
    horiz_re = re.compile(
        r"""case\s*(["'`])normal\1\s*:\s*return\s+([A-Za-z0-9_.$]+)\.RIGHT\s*;"""
    )
    vert_re = re.compile(
        r"""case\s*(["'`])bottom\1\s*:\s*return\s+([A-Za-z0-9_.$]+)\.BOTTOM\s*;"""
    )

    def _fix_src(src: str) -> str:
        if "Invalid horizontal alignment" not in src and "Invalid vertical alignment" not in src:
            return src
        out = horiz_re.sub(
            r'case "normal":case "right":case 3:case "3":return \2.RIGHT;'
            r'case 1:case "1":return \2.LEFT;'
            r'case 2:case "2":case "middle":return \2.CENTER;'
            r'case 0:case "0":case "general":case "unspecified":return (\2.UNSPECIFIED??0);',
            src,
        )
        out = vert_re.sub(
            r'case "bottom":case 3:case "3":return \2.BOTTOM;'
            r'case 1:case "1":return \2.TOP;'
            r'case 2:case "2":case "center":return \2.MIDDLE;'
            r'case 0:case "0":case "unspecified":return (\2.UNSPECIFIED??0);',
            out,
        )
        return out

    targets: list[Path] = []
    for sub in (
        pkg_dir / "artifacts" / "worker-chunks",
        pkg_dir / "artifacts" / "render-machine" / "assets",
        pkg_dir / "artifacts" / "viewer" / "assets",
    ):
        if sub.is_dir():
            targets.extend(sorted(p for p in sub.iterdir() if p.is_file() and p.suffix in {".js", ".mjs"}))
    for tp in targets:
        _patch_text_file(tp, _fix_src)


def _build_univer_unit_content_daemon(pkg_dir: Path) -> None:
    worker_path = pkg_dir / "artifacts" / "unit-content-worker.mjs"
    if not worker_path.is_file():
        return
    worker_src = worker_path.read_text("utf-8")
    if _UNIVER_WORKER_ONESHOT_ENTRY_BLOCK not in worker_src:
        raise RuntimeError(
            "dsh-univer-office unit-content-worker.mjs 入口签名不匹配，无法生成常驻保活守护脚本"
        )
    daemon_src = worker_src.replace(
        _UNIVER_WORKER_ONESHOT_ENTRY_BLOCK,
        _UNIVER_WORKER_DAEMON_ENTRY_BLOCK,
        1,
    )
    daemon_path = pkg_dir / "artifacts" / "unit-content-daemon.mjs"
    if not daemon_path.is_file() or daemon_path.read_text("utf-8") != daemon_src:
        daemon_path.write_text(daemon_src, encoding="utf-8")


_UNIVER_PRECOMPRESS_EXTS = frozenset({".js", ".mjs", ".css", ".wasm", ".json", ".svg"})


def _enable_univer_gateway_precompressed_assets(pkg_dir: Path) -> None:
    gateway_path = pkg_dir / "artifacts" / "gateway.cjs"

    def _patch_gateway_sirv_gzip(src: str) -> str:
        already = (
            "function createViewAssetHandler(viewAssetsRoot) {\n"
            "  return build_default(viewAssetsRoot, {\n"
            "    gzip: true,"
        )
        if already in src:
            return src
        target = (
            "function createViewAssetHandler(viewAssetsRoot) {\n"
            "  return build_default(viewAssetsRoot, {\n"
            "    etag: true,"
        )
        return src.replace(
            target,
            "function createViewAssetHandler(viewAssetsRoot) {\n"
            "  return build_default(viewAssetsRoot, {\n"
            "    gzip: true,\n"
            "    etag: true,",
            1,
        )

    _patch_text_file(gateway_path, _patch_gateway_sirv_gzip)

    viewer_assets = pkg_dir / "artifacts" / "viewer" / "assets"
    if not viewer_assets.is_dir():
        return
    for asset_path in sorted(viewer_assets.rglob("*")):
        if not asset_path.is_file():
            continue
        if asset_path.suffix.lower() not in _UNIVER_PRECOMPRESS_EXTS:
            continue
        gz_path = asset_path.with_name(f"{asset_path.name}.gz")
        if gz_path.is_file():
            continue
        raw_bytes = asset_path.read_bytes()
        if len(raw_bytes) <= 1024:
            continue
        compressed = gzip.compress(raw_bytes, compresslevel=6, mtime=0)
        if len(compressed) < len(raw_bytes):
            gz_path.write_bytes(compressed)


_UNIVER_NATIVE_CHARSPACE_HELPER_TPL = """    const __DOCX_CHARSPACE_TWIPS_PER_4096PT = 4096 / 20;
    const __CJK_FULLWIDTH_RE = /[\\u2E80-\\u9FFF\\uF900-\\uFAFF\\uFE30-\\uFE6F\\uFF01-\\uFF60\\uFFE0-\\uFFE6]/;
    function __measureCellVisualUnits(rawText) {
      const s = String(rawText || "");
      if (!s) return 0;
      let best = 0;
      for (const line of s.split(/\\r?\\n/)) {
        const clipped = line.length > 80 ? line.slice(0, 80) : line;
        let u = 0;
        for (const ch of clipped) {
          u += __CJK_FULLWIDTH_RE.test(ch) ? 2 : 1;
        }
        if (u > best) best = u;
      }
      return best;
    }
    async function __autoFitImportedWorkbookColumns(outEnvelope, collabMod) {
      if (!outEnvelope || !outEnvelope.snapshot || !outEnvelope.snapshot.workbook) return outEnvelope;
      try {
        // 上游 transformSnapshotToWorkbookData 会原地清空 sheetBlocks（block.data = null 且 length = 0），
        // 必须传入浅拷贝副本，防止全列已有显式列宽（touched === false）或异常回退时返回被破坏的空 sheetBlocks 导致 Missing sheet block。
        const blocksCopy = Array.isArray(outEnvelope.sheetBlocks)
          ? outEnvelope.sheetBlocks.map((b) => (b && typeof b === "object" ? { ...b } : b))
          : [];
        const wbData = await collabMod.transformSnapshotToWorkbookData(outEnvelope.snapshot, blocksCopy);
        if (!wbData || !wbData.sheets || typeof wbData.sheets !== "object") return outEnvelope;
        let touched = false;
        for (const sh of Object.values(wbData.sheets)) {
          if (!sh || typeof sh !== "object") continue;
          if (!(typeof sh.defaultColumnWidth === "number" && sh.defaultColumnWidth >= 80)) {
            sh.defaultColumnWidth = 88;
            touched = true;
          }
          const merges = Array.isArray(sh.mergeData) ? sh.mergeData : [];
          const spansMultiCols = (rIdx, cIdx) => {
            for (const m of merges) {
              if (
                m &&
                m.startColumn !== m.endColumn &&
                rIdx >= m.startRow &&
                rIdx <= m.endRow &&
                cIdx >= m.startColumn &&
                cIdx <= m.endColumn
              ) {
                return true;
              }
            }
            return false;
          };
          const maxUnitsByCol = new Map();
          const cellData = sh.cellData && typeof sh.cellData === "object" ? sh.cellData : {};
          let scannedRows = 0;
          for (const [rKey, rowObj] of Object.entries(cellData)) {
            if (scannedRows >= 300) break;
            scannedRows += 1;
            const rNum = Number(rKey);
            if (!rowObj || typeof rowObj !== "object" || !Number.isFinite(rNum)) continue;
            for (const [cKey, cell] of Object.entries(rowObj)) {
              const cNum = Number(cKey);
              if (!cell || typeof cell !== "object" || !Number.isFinite(cNum)) continue;
              if (spansMultiCols(rNum, cNum)) continue;
              let txt = "";
              if (cell.p && cell.p.body && typeof cell.p.body.dataStream === "string") {
                txt = cell.p.body.dataStream.replace(/[\\r\\n]+$/g, "");
              } else if (cell.v !== void 0 && cell.v !== null) {
                txt = String(cell.v);
              }
              if (!txt) continue;
              const units = __measureCellVisualUnits(txt);
              if (units > (maxUnitsByCol.get(cNum) || 0)) {
                maxUnitsByCol.set(cNum, units);
              }
            }
          }
          if (!sh.columnData || typeof sh.columnData !== "object") {
            sh.columnData = {};
          }
          for (const [cNum, units] of maxUnitsByCol.entries()) {
            const existing = sh.columnData[cNum] ?? sh.columnData[String(cNum)];
            if (existing != null && existing.w != null) continue;
            const targetW = Math.min(320, Math.max(80, Math.ceil(units * 7.5 + 22)));
            sh.columnData[cNum] = { ...(existing || {}), w: targetW };
            touched = true;
          }
        }
        if (!touched) return outEnvelope;
        const normalized = normalizeWorkbookSheetOrder(wbData);
        const uid =
          normalized.id ||
          (outEnvelope.snapshot.workbook && outEnvelope.snapshot.workbook.unitID) ||
          outEnvelope.snapshot.unitID ||
          "xlsx-unit";
        normalized.id = uid;
        const collector = createSnapshotCollector();
        const { snapshot: rebuilt } = await collabMod.transformWorkbookDataToSnapshot(
          { metadata: void 0 },
          normalized,
          outEnvelope.snapshot.unitID || uid,
          outEnvelope.snapshot.rev ?? 1,
          collector.service
        );
        return {
          ...outEnvelope,
          snapshot: rebuilt,
          sheetBlocks: collector.sheetBlocks
        };
      } catch {
        return outEnvelope;
      }
    }
    async function __scaleNativeDocSnapshotCharSpace(rawSnapshot, collabMod, factor) {
      if (!rawSnapshot || !rawSnapshot.doc || !rawSnapshot.doc.originalMeta) return rawSnapshot;
      const docData = collabMod.transformSnapshotToDocumentData(rawSnapshot);
      const ds = docData && docData.documentStyle;
      const sbs = docData && docData.body && Array.isArray(docData.body.sectionBreaks) ? docData.body.sectionBreaks : null;
      let touched = false;
      if (ds && typeof ds.charSpace === "number" && Number.isFinite(ds.charSpace) && ds.charSpace !== 0) {
        ds.charSpace *= factor;
        touched = true;
      }
      if (sbs) {
        for (const sb of sbs) {
          if (sb && typeof sb.charSpace === "number" && Number.isFinite(sb.charSpace) && sb.charSpace !== 0) {
            sb.charSpace *= factor;
            touched = true;
          }
        }
      }
      if (!touched) return rawSnapshot;
      const uid = docData.id || rawSnapshot.doc.unitID || rawSnapshot.unitID || "docx-unit";
      docData.id = uid;
      const { snapshot: rebuilt } = await collabMod.transformDocumentDataToSnapshot(
        { metadata: void 0 },
        docData,
        rawSnapshot.unitID || uid,
        rawSnapshot.rev ?? 1,
        createSnapshotCollector().service
      );
      return {
        ...rawSnapshot,
        doc: {
          ...rawSnapshot.doc,
          originalMeta: rebuilt.doc.originalMeta
        }
      };
    }
"""

_UNIVER_IMPORT_SNAPSHOT_RE = re.compile(
    r"async function importSnapshot\(input, options, fileName, files\) \{\n"
    r"      try \{\n"
    r"        let binding = await loadNativeBinding\(\), (result\w*) = await binding\.exchangeImportToSnapshot\(\n"
    r"          input,\n"
    r"          JSON\.stringify\(nativeImportOptions\(options, fileName, files !== void 0\)\)\n"
    r"        \);\n"
    r"        return files && \(\1 = await applyImportFiles\(binding, \1, files\)\), fromNativeSnapshot\(\1\);"
)

_UNIVER_EXPORT_SNAPSHOT_RE = re.compile(
    r"let snapshot = isSnapshot \? (data\w*) : await memoryToSnapshot\(\1, options\), input, nativeOptions;\n"
    r"          try \{\n"
    r"            input = toNativeSnapshot\(snapshot\), nativeOptions = JSON\.stringify\(nativeExportOptions\(options\)\);"
)

_UNIVER_CHARSPACE_APPLY_UNMIN_RE = re.compile(
    r"function getCharSpaceApply\(charSpace = 0, defaultTabStop, gridType = (\w+)\.GridType\.LINES, snapToGrid = \1\.BooleanNumber\.TRUE\)\s*\{\s*"
    r"let charSpaceApply = 1;\s*"
    r"if \(validationGrid\(gridType, snapToGrid\)\) charSpaceApply = charSpace;\s*"
    r"charSpaceApply \*= defaultTabStop;\s*"
    r"return charSpaceApply;\s*\}"
)

_UNIVER_CHARSPACE_APPLY_MIN_RE = re.compile(
    r"function (\w+)\(e=0,t,n=(\w+)\.LINES,r=(\w+)\.TRUE\)\{let i=1;return (\w+)\(n,r\)&&\(i=e\),i\*=t,i\}"
)

_UNIVER_GLYPH_WIDTH_MIN_RE = re.compile(
    r"\(E=\(S\?\.width\?\?T\)\+\((\w+)\.hasCJK\(l\)\?a:a/2\),"
)

_UNIVER_DEFAULT_PADDING_UNMIN_RE = re.compile(
    r"DEFAULT_PADDING_DATA\s*=\s*\{\s*t:\s*0,\s*b:\s*2,\s*l:\s*2,\s*r:\s*2\s*\}"
)


def _patch_univer_doc_grid_charspace(pkg_dir: Path) -> None:
    """在 dsh-univer-office 原生快照导入导出边界与四套排版引擎中修复 OOXML w:docGrid/@w:charSpace 缺陷，并优化 .xlsx 单元格水平留白与缺省列宽自适应。"""

    def _patch_exchange_boundary(src: str) -> str:
        if "__scaleNativeDocSnapshotCharSpace" in src:
            return src
        m_imp = _UNIVER_IMPORT_SNAPSHOT_RE.search(src)
        if not m_imp:
            return src
        collab_matches = list(
            re.finditer(r"var (import_collaboration\w*) = require_cjs\w*\(\);", src[: m_imp.start()])
        )
        if not collab_matches:
            return src
        collab_var = collab_matches[-1].group(1)
        res_var = m_imp.group(1)
        imp_replacement = (
            _UNIVER_NATIVE_CHARSPACE_HELPER_TPL
            + "    async function importSnapshot(input, options, fileName, files) {\n"
            + "      try {\n"
            + f"        let binding = await loadNativeBinding(), {res_var} = await binding.exchangeImportToSnapshot(\n"
            + "          input,\n"
            + "          JSON.stringify(nativeImportOptions(options, fileName, files !== void 0))\n"
            + "        );\n"
            + f"        files && ({res_var} = await applyImportFiles(binding, {res_var}, files));\n"
            + f"        let __out = fromNativeSnapshot({res_var});\n"
            + "        if (__out.snapshot && __out.snapshot.doc) {\n"
            + "          __out = {\n"
            + "            ...__out,\n"
            + f"            snapshot: await __scaleNativeDocSnapshotCharSpace(__out.snapshot, {collab_var}, 1 / __DOCX_CHARSPACE_TWIPS_PER_4096PT)\n"
            + "          };\n"
            + "        }\n"
            + "        if (__out.snapshot && __out.snapshot.workbook) {\n"
            + f"          __out = await __autoFitImportedWorkbookColumns(__out, {collab_var});\n"
            + "        }\n"
            + "        return __out;"
        )
        out = src[: m_imp.start()] + imp_replacement + src[m_imp.end() :]
        out, exp_count = _UNIVER_EXPORT_SNAPSHOT_RE.subn(
            rf"let snapshot = isSnapshot ? \1 : await memoryToSnapshot(\1, options), input, nativeOptions;\n"
            rf"          if (snapshot && snapshot.snapshot && snapshot.snapshot.doc) {{\n"
            rf"            snapshot = {{\n"
            rf"              ...snapshot,\n"
            rf"              snapshot: await __scaleNativeDocSnapshotCharSpace(snapshot.snapshot, {collab_var}, __DOCX_CHARSPACE_TWIPS_PER_4096PT)\n"
            rf"            }};\n"
            rf"          }}\n"
            rf"          try {{\n"
            rf"            input = toNativeSnapshot(snapshot), nativeOptions = JSON.stringify(nativeExportOptions(options));",
            out,
            count=1,
        )
        if exp_count != 1:
            raise RuntimeError(
                "dsh-univer-office exportResult 签名不匹配，拒绝注入半边非对称 charSpace 缩放补丁"
            )
        return out

    def _patch_layout_engine(src: str) -> str:
        out = _UNIVER_CHARSPACE_APPLY_UNMIN_RE.sub(
            r"function getCharSpaceApply(charSpace = 0, defaultTabStop, gridType = \1.GridType.LINES, snapToGrid = \1.BooleanNumber.TRUE) {\n"
            r"      if (validationGrid(gridType, snapToGrid)) return Math.max(1, defaultTabStop + (Number.isFinite(charSpace) ? charSpace : 0));\n"
            r"      return defaultTabStop;\n"
            r"    }",
            src,
        )
        out = _UNIVER_CHARSPACE_APPLY_MIN_RE.sub(
            r"function \1(e=0,t,n=\2.LINES,r=\3.TRUE){return \4(n,r)?Math.max(1,t+(Number.isFinite(e)?e:0)):t}",
            out,
        )
        out = out.replace(
            "width = ((spacing === null || spacing === void 0 ? void 0 : spacing.width) ?? contentWidth) + (cjk.hasCJK(content) ? charSpace : charSpace / 2);",
            "width = Math.max(1, ((spacing === null || spacing === void 0 ? void 0 : spacing.width) ?? contentWidth) + (cjk.hasCJK(content) ? charSpace : charSpace / 2));",
        )
        out = _UNIVER_GLYPH_WIDTH_MIN_RE.sub(
            r"(E=Math.max(1,(S?.width??T)+(\1.hasCJK(l)?a:a/2)),",
            out,
        )
        out = _UNIVER_DEFAULT_PADDING_UNMIN_RE.sub(
            "DEFAULT_PADDING_DATA = { t: 2, b: 3, l: 6, r: 6 }",
            out,
        )
        out = out.replace("{t:0,b:2,l:2,r:2}", "{t:2,b:3,l:6,r:6}")
        return out

    artifacts_dir = pkg_dir / "artifacts"
    if not artifacts_dir.is_dir():
        return

    for ex_file in (artifacts_dir / "unit-content-worker.mjs", artifacts_dir / "gateway.cjs"):
        _patch_text_file(ex_file, _patch_exchange_boundary)

    layout_targets: list[Path] = [artifacts_dir / "gateway.cjs"]
    worker_chunks = artifacts_dir / "worker-chunks"
    if worker_chunks.is_dir():
        layout_targets.extend(sorted(worker_chunks.glob("chunk-*.mjs")))
    viewer_assets = artifacts_dir / "viewer" / "assets"
    if viewer_assets.is_dir():
        layout_targets.extend(sorted(viewer_assets.glob("es-*.js")))
    rm_assets = artifacts_dir / "render-machine" / "assets"
    if rm_assets.is_dir():
        layout_targets.extend(sorted(rm_assets.glob("index-*.js")))

    for lt in layout_targets:
        _patch_text_file(lt, _patch_layout_engine)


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
    """将 dsh-genui 收口为内网零首轮开销按需技能模式（promptMode: off + 按需注册 skill:dsh-genui 含完整 12 类图表规范，卡片渲染器常驻就绪）、隐藏输入框费解 `✨` 按钮、清理公网物料示例图并适配 JupyterHub 子路径。"""
    cordis_path = pkg_dir / "cordis.patch.yml"
    if cordis_path.is_file():
        cordis_path.write_text(
            "# GenUI card renderer (always on) + on-demand authoring skill for intranet DSH Web (zero Turn-1 systemPrompt bloat).\n"
            "- insert:\n"
            "    - id: genui\n"
            "      name: dsh-genui\n"
            "      config:\n"
            "        sectionOrder: 80\n"
            "        sectionName: genui:cards\n"
            "        promptEnabled: false\n"
            "        promptMode: off\n"
            "        showPromptToggle: false\n",
            encoding="utf-8",
        )

    def _patch_genui_host(src: str) -> str:
        out = src
        default_mode_old = 'const DEFAULT_PROMPT_MODE = "standard";'
        default_mode_new = 'const DEFAULT_PROMPT_MODE = "off";'
        if default_mode_new not in out:
            if default_mode_old not in out:
                raise RuntimeError("dsh-genui lib/index.js 未命中 DEFAULT_PROMPT_MODE 锚点")
            out = out.replace(default_mode_old, default_mode_new, 1)

        pe_old = 'promptEnabled: z.boolean().default(true).extra("volatile", true),'
        pe_new = 'promptEnabled: z.boolean().default(false).extra("volatile", true),'
        if pe_new not in out:
            if pe_old not in out:
                raise RuntimeError("dsh-genui lib/index.js 未命中 promptEnabled 锚点")
            out = out.replace(pe_old, pe_new, 1)

        ps_old = "const PromptSettings = z.object({\n\tenabled: z.boolean().default(true),"
        ps_new = "const PromptSettings = z.object({\n\tenabled: z.boolean().default(false),"
        if ps_old in out:
            out = out.replace(ps_old, ps_new, 1)

        toggle_old = "showPromptToggle: z.boolean().default(true)"
        toggle_new = "showPromptToggle: z.boolean().default(false)"
        if toggle_old in out:
            out = out.replace(toggle_old, toggle_new)
        elif toggle_new not in out:
            raise RuntimeError("dsh-genui lib/index.js 未命中 showPromptToggle 锚点")

        skill_hook_marker = "dsh-genui: on-demand authoring skill"
        if skill_hook_marker not in out:
            std_arg_m = re.search(r"standard:\s*genuiPromptText\(([A-Za-z_$][\w$]*)\)", out)
            if not std_arg_m:
                raise RuntimeError("dsh-genui lib/index.js 未命中 standard: genuiPromptText(<ident>) 锚点")
            std_ident = std_arg_m.group(1)
            anchor = "\tconst systemPrompt = ctx.systemPrompt;"
            if anchor not in out:
                raise RuntimeError("dsh-genui lib/index.js 未命中 apply() systemPrompt 注入锚点")
            # 严禁解构 skillCtx.skills.register 脱绑 this（Cordis createShadowMethod 依赖 thisArg === outer）
            skill_inject = (
                "\tconst systemPrompt = ctx.systemPrompt;\n"
                "\tif (typeof ctx.inject === \"function\") {\n"
                "\t\tctx.inject([\"skills\"], (skillCtx) => {\n"
                "\t\t\tif (typeof skillCtx?.skills?.register !== \"function\") return;\n"
                "\t\t\tskillCtx.effect(() => skillCtx.skills.register({\n"
                "\t\t\t\tname: \"dsh-genui\",\n"
                "\t\t\t\tsource: \"runtime\",\n"
                "\t\t\t\tdescription: \"在对话回复中生成交互式数据图表（柱状/折线/条形/饼图/环图/雷达/漏斗/散点/瀑布/仪表盘/关系图/进度图）、KPI 指标看板与结构化对比卡片（```schemaJson```）。仅当需要交互式数据图表或卡片时按需加载。\",\n"
                f"\t\t\t\tcontent: genuiPromptText({std_ident})\n"
                "\t\t\t}), \"dsh-genui: on-demand authoring skill\");\n"
                "\t\t});\n"
                "\t}"
            )
            out = out.replace(anchor, skill_inject, 1)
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
            'const DEFAULT_PROMPT_MODE = "off";',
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


_SHARE_IMAGE_MARK_GLYPH = """function BrandPrismGlyph() {
      return h(
        'svg',
        { viewBox: '0 0 96 96', width: 18, height: 18, fill: 'none', 'aria-hidden': true, focusable: false },
        h('rect', { x: 4, y: 4, width: 88, height: 88, rx: 22, fill: '#006b5b' }),
        h('polygon', {
          points: '48,15 76,31.5 76,64.5 48,81 20,64.5 20,31.5',
          stroke: '#9cf9e6',
          strokeOpacity: 0.45,
          strokeWidth: 3.2,
          strokeLinejoin: 'round',
        }),
        h('path', {
          d: 'M19 51H31.5L41.5 27L53.5 68L63 42L68.5 48H77',
          stroke: '#ffffff',
          strokeWidth: 6.4,
          strokeLinecap: 'round',
          strokeLinejoin: 'round',
        }),
        h('circle', { cx: 19, cy: 51, r: 4.2, fill: '#ffffff' }),
        h('circle', { cx: 77, cy: 48, r: 5, fill: '#ffffff' }),
      );
    }"""

_SHARE_IMAGE_PAINT_BRAND = """function paintBrand(ctx, x, y, height, ink, badgeText) {
      const rawGlobalTitle =
        typeof globalThis !== 'undefined'
          ? (globalThis.__DSH_PRODUCT_NAME__ || globalThis.__DSH_PRODUCT_NAME || '')
          : '';
      const title =
        typeof rawGlobalTitle === 'string' && rawGlobalTitle.trim() !== ''
          ? rawGlobalTitle.trim()
          : '渝电小信';
      const box = Math.max(14, Math.round(height * 1.08));
      const boxY = y + Math.round((height - box) / 2);
      const r = Math.max(3, Math.round(box * 0.24));
      const u = box / 96;
      const strokeFg = badgeText || '#ffffff';
      ctx.save();
      ctx.fillStyle = '#006b5b';
      roundRectPath(ctx, x, boxY, box, box, r);
      ctx.fill();
      ctx.strokeStyle = 'rgba(156, 249, 230, 0.44)';
      ctx.lineWidth = Math.max(1, u * 3);
      ctx.lineJoin = 'round';
      ctx.beginPath();
      ctx.moveTo(x + 48 * u, boxY + 15 * u);
      ctx.lineTo(x + 76 * u, boxY + 31.5 * u);
      ctx.lineTo(x + 76 * u, boxY + 64.5 * u);
      ctx.lineTo(x + 48 * u, boxY + 81 * u);
      ctx.lineTo(x + 20 * u, boxY + 64.5 * u);
      ctx.lineTo(x + 20 * u, boxY + 31.5 * u);
      ctx.closePath();
      ctx.stroke();
      ctx.strokeStyle = strokeFg;
      ctx.lineWidth = Math.max(1.4, u * 6.4);
      ctx.lineCap = 'round';
      ctx.lineJoin = 'round';
      ctx.beginPath();
      ctx.moveTo(x + 19 * u, boxY + 51 * u);
      ctx.lineTo(x + 31.5 * u, boxY + 51 * u);
      ctx.lineTo(x + 41.5 * u, boxY + 27 * u);
      ctx.lineTo(x + 53.5 * u, boxY + 68 * u);
      ctx.lineTo(x + 63 * u, boxY + 42 * u);
      ctx.lineTo(x + 68.5 * u, boxY + 48 * u);
      ctx.lineTo(x + 77 * u, boxY + 48 * u);
      ctx.stroke();
      ctx.fillStyle = strokeFg;
      ctx.beginPath();
      ctx.arc(x + 19 * u, boxY + 51 * u, Math.max(1, u * 4.2), 0, Math.PI * 2);
      ctx.arc(x + 77 * u, boxY + 48 * u, Math.max(1.1, u * 4.8), 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = ink || '#14171c';
      ctx.font = '600 ' + Math.max(11, Math.round(height * 0.86)) + 'px ' + SANS;
      ctx.textAlign = 'left';
      ctx.textBaseline = 'alphabetic';
      ctx.fillText(title, x + box + Math.max(6, Math.round(height * 0.42)), y + Math.round(height * 0.84));
      ctx.restore();
    }"""


def _patch_share_image(pkg_dir: Path) -> None:
    """将 @showin2333/dsh-plugin-share-image 的 DeepSeek 鲸鱼与 HARNESS 字标替换为「渝电小信」六角脉冲棱镜品牌印记（#006b5b）。"""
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
        out = re.sub(r"\bWhaleGlyph\b", "BrandPrismGlyph", out)
        if "__DSH_PRODUCT_NAME__" not in out:
            out = re.sub(
                r"function paintBrand\(ctx, x, y, height, ink, badgeText\)\s*\{[\s\S]*?ctx\.restore\(\);\s*\}",
                _SHARE_IMAGE_PAINT_BRAND,
                out,
                count=1,
            )
        return out

    _patch_text_file(pkg_dir / "client.js", _patch_share_client)


def _patch_prime_memory(pkg_dir: Path) -> None:
    """为 dsh-prime-memory 预置内网纯离线默认配置：后台批量 L0→L3 蒸馏直走独立 dsh-memory（回退 dsh-fast）、
    8 类密钥写前脱敏、中文输出、纯离线 FTS5+jieba 禁用本地模型下载，剥离 3.15MB 冗余客户端 UI 与多余实验工具。"""
    # 1. 移除冗余客户端包、文档图片与 BDD 夹具，瘦身离线包体积并杜绝公网示例外链
    for stale_rel in ("dist/client.js", "assets/img", "assets/readme", "bdd"):
        target = pkg_dir / stale_rel
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=True)
        elif target.is_file():
            target.unlink(missing_ok=True)

    # 1b. 同步剥离 dsh.plugin.json 中已删除的 components.client 入口，避免宿主尝试加载缺失文件
    dsh_plugin_json = pkg_dir / "dsh.plugin.json"
    if dsh_plugin_json.is_file():
        try:
            pj = json.loads(dsh_plugin_json.read_text("utf-8"))
            if isinstance(pj, dict) and isinstance(pj.get("components"), dict):
                pj["components"].pop("client", None)
                dsh_plugin_json.write_text(
                    json.dumps(pj, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
        except Exception as exc:
            raise RuntimeError(f"dsh-prime-memory dsh.plugin.json patch failed: {exc}") from exc

    # 2. 写入内网默认 cordis.patch.yml（后台独立记忆模型 dsh-memory + 回退 dsh-fast + 纯离线零嵌入下载）
    cordis_path = pkg_dir / "cordis.patch.yml"
    cordis_path.write_text(
        "# dsh-prime-memory bundle patch (intranet pure-offline defaults: background batch distill on dsh-memory, 8-category secret redaction, zh output).\n"
        "- insert:\n"
        "    - id: dsh-memory\n"
        "      name: 'dsh-prime-memory'\n"
        "      config:\n"
        "        family: auto\n"
        "        capture:\n"
        "          redactSecrets: true\n"
        "        language:\n"
        "          output: zh\n"
        "        embedding:\n"
        "          enabled: false\n"
        "          allowLocalModels: false\n"
        "          mirror: ''\n"
        "        llm:\n"
        "          provider: 'intranet'\n"
        "          model: 'dsh-memory'\n"
        "          reasoningEffort: 'none'\n"
        "          temperature: 0\n"
        "          fallbacks:\n"
        "            - provider: 'intranet'\n"
        "              model: 'dsh-fast'\n"
        "              reasoningEffort: 'none'\n",
        encoding="utf-8",
    )

    def _replace_required(src: str, old: str, new: str, label: str) -> str:
        if new in src:
            return src
        if old not in src:
            raise RuntimeError(f"dsh-prime-memory patch anchor not found: {label}")
        return src.replace(old, new, 1)

    # 3. 收紧 dist/config.js 默认值：禁止自动下载本地模型、清空公网镜像、默认开放显式记忆写删并封印噪声实验工具组
    def _patch_pm_config(src: str) -> str:
        out = src
        out = _replace_required(
            out,
            "allowLocalModels: Schema.boolean().default(true),",
            "allowLocalModels: Schema.boolean().default(false),",
            "config.allowLocalModels",
        )
        out = _replace_required(
            out,
            "mirror: Schema.string().default('https://hf-mirror.com'),",
            "mirror: Schema.string().default(''),",
            "config.mirror",
        )
        out = _replace_required(
            out,
            "memoryMutate: Schema.boolean().default(false),",
            "memoryMutate: Schema.boolean().default(true),",
            "config.memoryMutate",
        )
        for key in ("toolRoom", "toolGraph", "toolRuminate", "toolConflict", "toolSkills"):
            out = _replace_required(
                out,
                f"{key}: Schema.boolean().default(true),",
                f"{key}: Schema.boolean().default(false),",
                f"config.{key}",
            )
        return out

    _patch_text_file(pkg_dir / "dist" / "config.js", _patch_pm_config)

    # 3b. 同步收紧 dist/settings.js ALWAYS_ON 与 resolveSettings 默认值，杜绝上游 !== false 绕过 config.js 泄露 11 个内部管理/图谱/反刍/冲突工具
    def _patch_pm_settings(src: str) -> str:
        out = src
        m_always = re.search(r"(const\s+ALWAYS_ON\s*=\s*\{)([\s\S]*?)(\};)", out)
        if not m_always:
            raise RuntimeError("dsh-prime-memory patch anchor not found: settings.ALWAYS_ON")
        always_body = m_always.group(2)
        for key in ("toolRoom", "toolGraph", "toolRuminate", "toolConflict", "toolSkills"):
            always_body = _replace_required(
                always_body,
                f"    {key}: true,",
                f"    {key}: false,",
                f"settings.ALWAYS_ON.{key}",
            )
            if f"{key}: true" in always_body:
                raise RuntimeError(f"dsh-prime-memory settings.ALWAYS_ON.{key} remained true after patch")
        out = out[: m_always.start(2)] + always_body + out[m_always.end(2) :]
        for key in ("toolRoom", "toolGraph", "toolRuminate", "toolConflict", "toolSkills"):
            out = _replace_required(
                out,
                f"        {key}: v.{key} !== false,",
                f"        {key}: v.{key} === true,",
                f"settings.resolveSettings.{key}",
            )
        return out

    _patch_text_file(pkg_dir / "dist" / "settings.js", _patch_pm_settings)

    # 4. 解除对 dsh-reference-session-collector（drsc）的回环 HTTP 探询，并屏蔽 memory_slot_* 槽位工具（精准保留 3 个核心工具）
    def _patch_pm_index(src: str) -> str:
        old_drsc = (
            "drsc: new DrscClient({\n"
            "            trustedHosts: () => readStartupTrustedHosts(ctx),\n"
            "            origin: () => readWebServerOrigin(ctx),\n"
            "        }),"
        )
        out = _replace_required(src, old_drsc, "drsc: undefined,", "index.drsc")
        out = _replace_required(
            out,
            "registerSlotTools(ctx, config, stores.slots, logger, modes, live, stores.l1);",
            "void 0; /* intranet: slot tools suppressed — keep 3 core memory tools */",
            "index.registerSlotTools",
        )
        return out

    _patch_text_file(pkg_dir / "dist" / "index.js", _patch_pm_index)

    # 5. 工具面正交精简：屏蔽与官方 session_query 重叠的 conversation_search 及运维迁移类工具，仅暴露 memory_search / memory_read_scene / memory_write
    def _patch_pm_tools(src: str) -> str:
        out = src
        out = _replace_required(
            out,
            "ctx.tools.register(defineTool({\n        name: 'conversation_search',",
            "(false ? ctx.tools.register : () => () => {})(defineTool({\n        name: 'conversation_search',",
            "tools.conversation_search",
        )
        out = _replace_required(
            out,
            "ctx.tools.register(defineTool({\n        name: 'memory_receipts',",
            "(false ? ctx.tools.register : () => () => {})(defineTool({\n        name: 'memory_receipts',",
            "tools.memory_receipts",
        )
        out = _replace_required(
            out,
            "reg('mutate', () => ctx.tools.register(defineTool({\n        name: 'memory_migrate_workspace_identity',",
            "reg('legacy', () => ctx.tools.register(defineTool({\n        name: 'memory_migrate_workspace_identity',",
            "tools.memory_migrate_workspace_identity",
        )
        out = _replace_required(
            out,
            "reg('mutate', () => ctx.tools.register(defineTool({\n        name: 'memory_redistill_language',",
            "reg('legacy', () => ctx.tools.register(defineTool({\n        name: 'memory_redistill_language',",
            "tools.memory_redistill_language",
        )
        return out

    _patch_text_file(pkg_dir / "dist" / "tools" / "index.js", _patch_pm_tools)

_DSH_PPT_WORKSPACE_TRASH_JS = """import { randomBytes } from 'node:crypto';
import { cpSync, existsSync, lstatSync, mkdirSync, readdirSync, readFileSync, realpathSync, renameSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { basename, extname, isAbsolute, join, posix, relative, resolve, sep } from 'node:path';

const TRASH_RETENTION_MS = 7 * 24 * 60 * 60 * 1000;

function resolveWorkspaceRoot() {
  const raw = String(process.env.DSH_WORKSPACE || '/home/dsh/工作空间').trim() || '/home/dsh/工作空间';
  mkdirSync(raw, { recursive: true });
  try {
    return realpathSync(raw);
  } catch {
    return resolve(raw);
  }
}

function calcSize(targetPath) {
  try {
    const st = lstatSync(targetPath);
    if (st.isSymbolicLink()) return 0;
    if (st.isFile()) return st.size || 0;
    if (!st.isDirectory()) return 0;
    let sum = 0;
    for (const ent of readdirSync(targetPath, { withFileTypes: true })) {
      sum += calcSize(join(targetPath, ent.name));
    }
    return sum;
  } catch {
    return 0;
  }
}

function moveAcrossDevices(src, dest, isDir) {
  try {
    renameSync(src, dest);
  } catch (err) {
    if (err?.code !== 'EXDEV') throw err;
    cpSync(src, dest, { recursive: isDir });
    rmSync(src, { recursive: isDir, force: true });
  }
}

function readTrashIndex(indexFile) {
  if (!existsSync(indexFile)) return [];
  try {
    const parsed = JSON.parse(readFileSync(indexFile, 'utf8'));
    const list = Array.isArray(parsed) ? parsed : Array.isArray(parsed?.items) ? parsed.items : [];
    return list.filter((x) => x && typeof x === 'object' && x.id && x.storedName);
  } catch {
    return [];
  }
}

function writeTrashIndex(indexFile, items) {
  mkdirSync(resolve(indexFile, '..'), { recursive: true });
  const tmp = `${indexFile}.tmp.${process.pid}.${Date.now()}`;
  writeFileSync(tmp, JSON.stringify({ version: 1, items }, null, 2), 'utf8');
  renameSync(tmp, indexFile);
}

function validateTargets(targetPaths) {
  if (!Array.isArray(targetPaths)) throw new Error('待移入回收站路径列表无效');
  const existing = [];
  const missing = [];
  const seen = new Set();
  for (const raw of targetPaths) {
    if (typeof raw !== 'string' || !raw.trim() || !isAbsolute(raw)) {
      throw new Error('待移入回收站路径必须是绝对路径');
    }
    const norm = resolve(raw);
    if (seen.has(norm)) continue;
    seen.add(norm);
    if (!existsSync(norm)) {
      missing.push(norm);
      continue;
    }
    const st = lstatSync(norm);
    if (st.isSymbolicLink()) {
      throw new Error('拒绝将符号链接移入回收站');
    }
    existing.push({ path: norm, isDir: st.isDirectory() });
  }
  return { existing, missing };
}

export async function movePathsToTrash(targetPaths, signal) {
  signal?.throwIfAborted();
  const { existing, missing } = validateTargets(targetPaths);
  if (existing.length === 0) return { moved: [], missing };

  const wsRoot = resolveWorkspaceRoot();
  const trashDir = join(wsRoot, '.trash');
  const indexFile = join(trashDir, 'index.json');
  mkdirSync(trashDir, { recursive: true });

  const nowMs = Date.now();
  const curItems = readTrashIndex(indexFile).filter((it) => {
    const exp = Date.parse(it.expiresAt || '');
    if (Number.isFinite(exp) && exp <= nowMs) {
      try {
        const oldStored = resolve(trashDir, String(it.storedName || ''));
        if (oldStored.startsWith(trashDir + sep) && existsSync(oldStored)) {
          rmSync(oldStored, { recursive: true, force: true });
        }
      } catch {}
      return false;
    }
    return true;
  });

  const moved = [];
  const newEntries = [];
  for (const item of existing) {
    signal?.throwIfAborted();
    let realTarget = item.path;
    try {
      realTarget = realpathSync(item.path);
    } catch {}
    const origName = basename(item.path);
    let relPosix = '';
    if (realTarget.startsWith(wsRoot + sep)) {
      relPosix = relative(wsRoot, realTarget).split(sep).join('/');
    } else {
      relPosix = `演示文稿/${origName}`;
    }
    const sizeBytes = calcSize(item.path);
    const id = `${(nowMs + newEntries.length).toString(36)}_${randomBytes(4).toString('hex')}`;
    const safeLeaf = origName.replace(/[/\\\\:\\x00-\\x1f]/g, '_').slice(0, 100) || 'item';
    const storedName = `${id}__${safeLeaf}`;
    const storedFull = join(trashDir, storedName);
    moveAcrossDevices(item.path, storedFull, item.isDir);
    newEntries.push({
      id,
      storedName,
      origName,
      origPath: relPosix,
      parentPath: posix.dirname(relPosix) === '.' ? '' : posix.dirname(relPosix),
      ext: item.isDir ? '' : extname(origName).toLowerCase(),
      is_folder: item.isDir,
      size_bytes: sizeBytes,
      deletedAt: new Date(nowMs).toISOString(),
      expiresAt: new Date(nowMs + TRASH_RETENTION_MS).toISOString(),
    });
    moved.push(item.path);
  }
  writeTrashIndex(indexFile, [...newEntries, ...curItems]);
  return { moved, missing };
}

export async function movePathToTrash(targetPath, signal) {
  const result = await movePathsToTrash([targetPath], signal);
  return result.moved.length > 0 ? { moved: true } : { moved: false, missing: true };
}
"""

_DSH_PPT_DOC_SERVICE_RENDERER_FALLBACK = """function createIntranetDocServiceKit() {
  const openBase = String(process.env.DSH_OPEN_API_URL || 'http://127.0.0.1:18935/api/open/v1').replace(/\\/+$/, '');
  const authHdr = process.env.DSH_OPEN_API_KEY ? { Authorization: `Bearer ${process.env.DSH_OPEN_API_KEY}` } : {};
  return {
    ENGINE_VERSION: '0.2.3',
    createConverter: () => ({
      backend: 'native',
      async convert({ inputPath, outputPath }, sig) {
        const fileBytes = readFileSync(inputPath);
        const fd = new FormData();
        fd.append('target_format', 'pdf');
        fd.append('response_mode', 'binary');
        fd.append('file', new Blob([fileBytes]), basename(inputPath) || 'deck.pptx');
        const resp = await fetch(`${openBase}/doc/convert`, { method: 'POST', headers: authHdr, body: fd, signal: sig });
        if (!resp.ok) {
          const txt = await resp.text().catch(() => '');
          throw new Error(`公共文档服务 PDF 渲染失败 (${resp.status})：${txt.slice(0, 240)}`);
        }
        const pdfBuf = Buffer.from(await resp.arrayBuffer());
        mkdirSync(dirname(outputPath), { recursive: true });
        writeFileSync(outputPath, pdfBuf);
        return { missingFonts: [] };
      },
      async renderImages({ inputPath, outputDir, dpi }, sig) {
        const fileBytes = readFileSync(inputPath);
        const srcHash = sha256(fileBytes);
        const effDpi = Math.max(72, Math.min(300, Math.round(Number(dpi) || 150)));
        const fd = new FormData();
        fd.append('target_format', 'png_pages');
        fd.append('dpi', String(effDpi));
        fd.append('response_mode', 'json');
        fd.append('file', new Blob([fileBytes]), basename(inputPath) || 'deck.pptx');
        const resp = await fetch(`${openBase}/doc/convert`, { method: 'POST', headers: authHdr, body: fd, signal: sig });
        if (!resp.ok) {
          const txt = await resp.text().catch(() => '');
          throw new Error(`公共文档服务逐页 PNG 渲染失败 (${resp.status})：${txt.slice(0, 240)}`);
        }
        const payload = await resp.json();
        const pages = Array.isArray(payload?.pages) ? payload.pages : [];
        mkdirSync(outputDir, { recursive: true });
        const images = [];
        for (let i = 0; i < pages.length; i += 1) {
          const pg = pages[i];
          const pageNo = Number(pg?.page || i + 1);
          const pngBuf = Buffer.from(String(pg?.content_base64 || ''), 'base64');
          if (pngBuf.length < 24 || !pngBuf.subarray(0, 8).equals(PNG_SIGNATURE)) {
            throw new Error(`第 ${pageNo} 页 PNG 数据无效`);
          }
          const width = pngBuf.readUInt32BE(16);
          const height = pngBuf.readUInt32BE(20);
          const outFile = join(outputDir, `slide-${String(pageNo).padStart(4, '0')}.png`);
          writeFileSync(outFile, pngBuf);
          images.push({ page: pageNo, path: outFile, width, height });
        }
        return {
          sourceSha256: srcHash,
          pageCount: images.length,
          missingFonts: [],
          images,
        };
      },
      async dispose() {},
    }),
  };
}
"""


def _patch_dsh_ppt(pkg_dir: Path) -> None:
    """适配 Web 容器形态下的 dsh-ppt「演示文稿」工作台：
    1. 剥离 @stardustlc/dsh-updates 公网版本检查依赖与更新页脚；
    2. 兼容 JupyterHub / HTTPS 反向代理同源校验；
    3. 统一删除语义至个人资料库 7 天防误删回收站（/home/dsh/工作空间/.trash/），清零桌面系统回收站与 PowerPoint/WPS 占用误导文案；
    4. 工作台新建/导入工程落盘至 /home/dsh/工作空间/演示文稿（按需懒创建），与资料库 1:1 贯通；
    5. 当容器内未装 @deepseek-ai/libreoffice-kit 时，自动桥接本机回环 doc-service 离线导出高清 PDF 与逐页 PNG。
    """

    def _patch_ppt_host(src: str) -> str:
        return re.sub(
            r"""import\s*\{\s*registerUpdates\s*\}\s*from\s*['"]@stardustlc/dsh-updates['"];?""",
            "const registerUpdates = () => {}; /* intranet-offline: disabled public update check */",
            src,
        )

    def _scrub_ppt_trash_copy(src: str) -> str:
        out = src
        out = out.replace(
            "被 PowerPoint / WPS 占用，或所在磁盘（如共享盘/U 盘）不支持回收站，可先关闭软件重试，或点击下方「改用仅移出列表」。",
            "无法移入资料库回收站，可重试或点击下方「改用仅移出列表」。",
        )
        out = out.replace(
            "部分文件被占用或所在磁盘不支持回收站。可关闭占用软件后重试，或点击「改用批量仅移出列表」。",
            "部分工程文件无法移入资料库回收站，可重试或点击「改用批量仅移出列表」。",
        )
        out = out.replace("误删可在系统回收站还原", "误删可在「资料库 → 回收站」7 天内原位恢复")
        out = out.replace("可在系统回收站还原", "可在「资料库 → 回收站」7 天内原位恢复")
        out = out.replace("移入系统回收站", "移入资料库回收站")
        out = out.replace("系统回收站", "资料库回收站")
        return out

    def _patch_ppt_workbench(src: str) -> str:
        out = src
        old_cond = (
            "if (!['http:', 'https:'].includes(source.protocol) || "
            "source.protocol !== target.protocol || "
            "source.host !== (request.headers.get('host') || target.host)) {"
        )
        if old_cond in out:
            new_block = (
                "const __fwdProto = (request.headers.get('x-forwarded-proto') || '').split(',')[0].trim().toLowerCase();\n"
                "            let __pubProto = '', __pubHost = '';\n"
                "            const __pubOrigin = String((typeof process !== 'undefined' && process.env && process.env.DSH_PUBLIC_ORIGIN) || '').trim();\n"
                "            if (__pubOrigin) { try { const __pu = new URL(__pubOrigin); __pubProto = __pu.protocol; __pubHost = __pu.host.toLowerCase(); } catch {} }\n"
                "            const __outerProto = (__fwdProto ? (__fwdProto.endsWith(':') ? __fwdProto : __fwdProto + ':') : '') || __pubProto || target.protocol;\n"
                "            const __protoOk = source.protocol === __outerProto || (site === 'same-origin' && source.protocol === 'https:' && __outerProto === 'http:');\n"
                "            const __rawHosts = [\n"
                "                ...(request.headers.get('x-forwarded-host') || '').split(','),\n"
                "                ...(request.headers.get('host') || '').split(','),\n"
                "                target.host,\n"
                "                __pubHost,\n"
                "                ...String((typeof process !== 'undefined' && process.env && process.env.DSH_TRUSTED_HOSTS) || '').split(','),\n"
                "            ].map((s) => String(s || '').trim().toLowerCase()).filter(Boolean);\n"
                "            const __hostNames = new Set(__rawHosts.map((h) => { try { return new URL('http://' + h).hostname.toLowerCase(); } catch { return h.split(':')[0]; } }).filter(Boolean));\n"
                "            const __hostOk = __rawHosts.includes(source.host.toLowerCase()) || (!!source.hostname && __hostNames.has(source.hostname.toLowerCase()));\n"
                "            if (!['http:', 'https:'].includes(source.protocol) || !__protoOk || !__hostOk) {"
            )
            out = out.replace(old_cond, new_block, 1)

        out = out.replace(
            "decksDir() { const dir = join(dirname(this.catalogPath), 'workbench-decks'); mkdirSync(dir, { recursive: true }); return dir; }",
            "decksDir() { const ws = String((typeof process !== 'undefined' && process.env && (process.env.DSH_WORKSPACE_ROOT || process.env.DSH_WORKSPACE)) || '/home/dsh/工作空间').trim() || '/home/dsh/工作空间'; const dir = join(ws, '演示文稿'); mkdirSync(dir, { recursive: true }); return dir; }",
        )
        out = _scrub_ppt_trash_copy(out)
        return out

    def _patch_ppt_client(src: str) -> str:
        out = src.replace(
            "function __stardustUpdatesJoin(host, React, require, participant) {",
            "function __stardustUpdatesJoin(host, React, require, participant) { return; /* intranet-offline */",
        )
        out = out.replace(
            "return React.createElement(__StardustPluginUpdatesFooter, { key: 'plugin-updates', React, name });",
            "return null; /* intranet-offline */",
        )
        out = _scrub_ppt_trash_copy(out)
        return out

    def _patch_ppt_deck_render(src: str) -> str:
        if "createIntranetDocServiceKit" in src:
            return src
        target_fn = "return loadKitEntry(fallback ?? req.resolve(RENDERER_PACKAGE))"
        if target_fn not in src:
            return src
        out = src.replace(
            "async function loadRenderer() {",
            _DSH_PPT_DOC_SERVICE_RENDERER_FALLBACK + "\nasync function loadRenderer() {",
            1,
        )
        out = out.replace(
            target_fn,
            "try { return await loadKitEntry(fallback ?? req.resolve(RENDERER_PACKAGE)); } catch { return createIntranetDocServiceKit(); }",
            1,
        )
        return out

    trash_file = pkg_dir / "lib" / "trash.js"
    if trash_file.is_file():
        trash_file.write_text(_DSH_PPT_WORKSPACE_TRASH_JS, encoding="utf-8")

    _patch_text_file(pkg_dir / "lib" / "index.js", _patch_ppt_host)
    _patch_text_file(pkg_dir / "lib" / "workbench.js", _patch_ppt_workbench)
    _patch_text_file(pkg_dir / "lib" / "workbench-language.js", _scrub_ppt_trash_copy)
    _patch_text_file(pkg_dir / "lib" / "client.js", _patch_ppt_client)
    _patch_text_file(pkg_dir / "skills" / "dsh-ppt" / "scripts" / "deck-render.mjs", _patch_ppt_deck_render)


def _patch_dsh_mindmap(pkg_dir: Path) -> None:
    """为 @jeffreylong/dsh-mindmap 客户端 /dsh-mindmap/save 注入 JupyterHub /user/<username> 子路径适配。"""
    helper = (
        "const __dshMindmapUrl = (p) => { "
        "const m = typeof location !== 'undefined' && location.pathname.match(/^(\\/user\\/[^/]+)(?:\\/|$)/); "
        "return (m ? m[1] : '') + p; };\n"
    )

    def _patch_mindmap_client(src: str) -> str:
        out = src
        if "__dshMindmapUrl" not in out:
            out = helper + out
        out = re.sub(
            r"""fetch\(\s*(['"`])(/dsh-mindmap/[^'"`]*)\1""",
            r"fetch(__dshMindmapUrl(\1\2\1)",
            out,
        )
        return out

    _patch_text_file(pkg_dir / "client.js", _patch_mindmap_client)


_DSH_LANGUAGE_GUARD_EXTRA_RULES = (
    "过程静噪规范：将分析思路与多步工具调用规划保留在内部思考块中；"
    "连续调用工具期间不要在每一步之间输出大段过渡性旁白或重复复述步骤，"
    "仅在最终答复或确需用户确认时输出简洁、直接、规范的简体中文正文。"
)

_DSH_LANGUAGE_GUARD_PATCH_YML = f"""# Intranet sanitized bundle patch (dsh-web-intranet):
# Lock reasoning/thinking, intermediate narration, final replies and tool-call descriptions to zh-CN
# at strength B (concise constant systemPrompt preserving GPU Prefix KV Cache while cutting ~2KB redundant repeat),
# keep code/commands/paths/raw errors verbatim, keep planning inside collapsed thinking without
# verbose step-by-step prose between tool calls, and suppress sidebar footer UI clutter.
- insert:
    - id: dsh-language-guard
      name: dsh-language-guard
      config:
        languageMode: manual
        targetLanguage: zh-CN
        strength: B
        preserveCodeTerms: true
        extraRules: "{_DSH_LANGUAGE_GUARD_EXTRA_RULES}"
        showQuickSwitch: false
"""


def _patch_dsh_language_guard(pkg_dir: Path) -> None:
    """为 dsh-language-guard 注入内网中文默认配置（manual/zh-CN/B档/过程静噪/保留代码词/禁侧栏快切）。"""
    patch_file = pkg_dir / "cordis.patch.yml"
    patch_file.write_text(_DSH_LANGUAGE_GUARD_PATCH_YML, encoding="utf-8")

    def _patch_lang_guard_host(src: str) -> str:
        out, n_mode = re.subn(
            r"(languageMode:\s*z\s*\.union\(\[z\.const\(''\),\s*z\.const\('auto'\),\s*z\.const\('manual'\)\]\)\s*\.default\()''(\))",
            r"\1'manual'\2",
            src,
            count=1,
        )
        if n_mode == 0 and ".default('manual')" not in out:
            raise RuntimeError("dsh-language-guard lib/index.js 未命中 languageMode 默认值锚点")
        out, n_quick = re.subn(
            r"(showQuickSwitch:\s*z\s*\.boolean\(\)\s*\.default\()true(\))",
            r"\1false\2",
            out,
            count=1,
        )
        if n_quick == 0 and "showQuickSwitch" in out and ".default(false)" not in out:
            raise RuntimeError("dsh-language-guard lib/index.js 未命中 showQuickSwitch 默认值锚点")
        escaped_extra = _DSH_LANGUAGE_GUARD_EXTRA_RULES.replace("\\", "\\\\").replace("'", "\\'")
        out, n_extra = re.subn(
            r"(extraRules:\s*z\s*\.string\(\)\s*\.default\()''(\))",
            lambda m: f"{m.group(1)}'{escaped_extra}'{m.group(2)}",
            out,
            count=1,
        )
        if n_extra == 0 and "extraRules" in out and escaped_extra not in out:
            raise RuntimeError("dsh-language-guard lib/index.js 未命中 extraRules 默认值锚点")
        return out

    _patch_text_file(pkg_dir / "lib" / "index.js", _patch_lang_guard_host)


_DSH_COMPACTION_WEAVE_PATCH_YML = """# Intranet sanitized bundle patch (dsh-web-intranet):
# Replace stock compaction-basic with 4-tier dsh-compaction-weave:
#   L1: 0-LLM hot-cache tail persistedOutput spill (12000 chars -> 800+800 preview)
#   L2: 0-LLM expired-idle Microcompact (30m idle, keep 2 recent tools, no slow idle LLM summary)
#   L3: Pressure auto-compaction (Stage-1 masking 2400 chars + Stage-2 Chinese v2 checkpoint + 8% retain + zstd archive)
#   L4: Manual /compact full fold (manualRetainTokens: 0) + L5 Snip/degrade rescue + archiveWarnBytes: 0
# thresholdRatio / retainRatio / maxTokens / summarizationProvider / summarizationModel are intentionally
# omitted here so compaction-policy.mjs (/ops & env) remains the single dynamic source of truth.
- insert:
    - id: compaction-weave-gate
      name: dsh-compaction-weave
      config:
        mode: replace
        engine:
          language: zh
          headroomTokens: 0
          summaryCjkTokensPerChar: 0.75
          summaryReasoningEffort: none
          sessionMemoryMode: jit
          persistedOutputEnabled: true
          persistedOutputThresholdChars: 12000
          persistedOutputHeadChars: 800
          persistedOutputTailChars: 800
          idleCompactionMinutes: 30
          microcompactEnabled: true
          microcompactKeepRecentTools: 2
          microcompactThresholdChars: 2000
          idleFullSummaryEnabled: false
          observationMaskingEnabled: true
          observationMaskThresholdChars: 2400
          manualRetainTokens: 0
          snipEnabled: true
          postCompactReinjectEnabled: true
          archiveEnabled: true
          archiveWarnBytes: 0
          auditEnabled: true
          auditBlockOnLoss: true
          auditExhaustionPolicy: fallback
          pressureBreakerAction: degrade
          extraReferenceSourceKinds:
            - plugin:memory
            - plugin
            - memory-surface

- id: preset-standard
  inject: [compactionWeaveGate]

- id: preset-chat
  inject: [compactionWeaveGate]

- id: preset-ptc
  inject: [compactionWeaveGate]

- id: preset-minimal
  inject: [compactionWeaveGate]

- id: preset-cordis
  inject: [compactionWeaveGate]
"""


def _patch_dsh_compaction_weave(pkg_dir: Path) -> None:
    """为 dsh-compaction-weave 预置内网中文分层压缩策略、与 dsh-prime-memory 共存白名单、JupyterHub 子路径 RPC，并剥离设置页私货槽位。"""
    (pkg_dir / "cordis.patch.yml").write_text(_DSH_COMPACTION_WEAVE_PATCH_YML, encoding="utf-8")

    def _patch_weave_client(src: str) -> str:
        out = src
        rpc_old = "const RPC_PATH = '/plugins/dsh-compaction-weave/rpc';"
        rpc_new = f"const RPC_PATH = ({_JHUB_SUBPATH_EXPR} + '/plugins/dsh-compaction-weave/rpc');"
        if rpc_new not in out:
            if rpc_old not in out:
                raise RuntimeError("dsh-compaction-weave lib/client.js 未命中 RPC_PATH 锚点")
            out = out.replace(rpc_old, rpc_new, 1)

        settings_slot_old = (
            "      try {\n"
            "        ctx.slots.inject('settings.section', () =>\n"
            "          ctx.slots.register(\n"
            "            { name: 'settings.section', id: PAGE_ID, order: 5, label: () => t('nav'), locale: NS },\n"
            "            Section,\n"
            "          ),\n"
            "        );\n"
            "      } catch (error) {\n"
            "        console.warn('[dsh-compaction-weave] settings.section unavailable:', error?.message ?? error);\n"
            "      }"
        )
        if settings_slot_old in out:
            out = out.replace(
                settings_slot_old,
                "      /* intranet: settings.section suppressed — compaction ratios are centrally governed in /ops */",
                1,
            )
        elif "settings.section suppressed" not in out:
            raise RuntimeError("dsh-compaction-weave lib/client.js 未命中 settings.section 槽位锚点")

        plugin_slot_old = (
            "      try {\n"
            "        ctx.slots.inject('plugins.detail.section', () =>\n"
            "          ctx.slots.register(\n"
            "            { name: 'plugins.detail.section', id: PAGE_ID, order: 10, label: () => t('nav'), locale: NS },\n"
            "            PluginSection,\n"
            "          ),\n"
            "        );\n"
            "      } catch (error) {\n"
            "        console.warn('[dsh-compaction-weave] plugins.detail.section unavailable:', error?.message ?? error);\n"
            "      }"
        )
        if plugin_slot_old in out:
            out = out.replace(
                plugin_slot_old,
                "      /* intranet: plugins.detail.section suppressed */",
                1,
            )
        elif "plugins.detail.section suppressed" not in out:
            raise RuntimeError("dsh-compaction-weave lib/client.js 未命中 plugins.detail.section 槽位锚点")

        # 管理员只读巡检模式下跳过 POST /plugins/dsh-compaction-weave/rpc 避免 403 噪音；
        # 后台不可见标签页（document.hidden）跳过 3s 轮询，防止常驻空页签持续刷新代理活跃态；
        # 收到 401/403 时立即停止 3s 周期轮询
        poll_full_old = (
            "            try {\n"
            "              const response = await fetch(RPC_PATH, {\n"
            "                method: 'POST',\n"
            "                headers: buildRpcHeaders(),\n"
            "                credentials: 'same-origin',\n"
            "                body: JSON.stringify({ method: 'status', params: { sessionId } }),\n"
            "              });\n"
            "              const text = await response.text();"
        )
        poll_full_new = (
            "            try {\n"
            "              if (typeof window !== 'undefined' && ((window.__dshInspectContext && window.__dshInspectContext.active) || /inspect_session=/i.test(String(window.location && window.location.hash || '')))) {\n"
            "                alive = false;\n"
            "                clearTimer();\n"
            "                return;\n"
            "              }\n"
            "              if (typeof document !== 'undefined' && document.hidden) {\n"
            "                return;\n"
            "              }\n"
            "              const response = await fetch(RPC_PATH, {\n"
            "                method: 'POST',\n"
            "                headers: buildRpcHeaders(),\n"
            "                credentials: 'same-origin',\n"
            "                body: JSON.stringify({ method: 'status', params: { sessionId } }),\n"
            "              });\n"
            "              if (response.status === 401 || response.status === 403) {\n"
            "                alive = false;\n"
            "                clearTimer();\n"
            "                return;\n"
            "              }\n"
            "              const text = await response.text();"
        )
        poll_resp_old = (
            "                body: JSON.stringify({ method: 'status', params: { sessionId } }),\n"
            "              });\n"
            "              const text = await response.text();"
        )
        poll_resp_new = (
            "                body: JSON.stringify({ method: 'status', params: { sessionId } }),\n"
            "              });\n"
            "              if (response.status === 401 || response.status === 403) {\n"
            "                alive = false;\n"
            "                clearTimer();\n"
            "                return;\n"
            "              }\n"
            "              const text = await response.text();"
        )
        if poll_full_old in out:
            out = out.replace(poll_full_old, poll_full_new, 1)
        elif poll_resp_old in out:
            out = out.replace(poll_resp_old, poll_resp_new, 1)

        return out

    _patch_text_file(pkg_dir / "lib" / "client.js", _patch_weave_client)


def _patch_dsh_tool_search(pkg_dir: Path) -> None:
    """内网纯离线净化 dsh-tool-search@0.1.19：
    1. 在 cordis.patch.yml 预置默认核心常驻工具（高频日常工具 + 个人/公司资料库三步检索 + 按技能懒激活的
       univer_* 与 ppt_* 透传白名单，避免技能激活后在 PTC 模式被二次隐藏），并调优 maxWarmTools=24 /
       searchDefaultLimit=8 / listingMaxTokens=2000；
    2. 升级 lib/matcher.js keywordSearch 支持中英文双语、下划线/MCP 前缀拆词与分组名匹配，纯离线无需外部 Rerank；
    3. 隐藏终端用户无需触碰的 tool_slimmer_catalog / tool_slimmer_update_config 改配工具与英文 tool-slimmer-setup
       引导技能，清除缺 Rerank 报错催配提示，并预置中英双语默认分组（仍支持 ~/.dsh/dsh-tool-search.json 动态覆盖）。
    """
    cordis_path = pkg_dir / "cordis.patch.yml"
    cordis_path.write_text(
        "# dsh-tool-search: intranet offline progressive tool disclosure (native + PTC).\n"
        "- insert:\n"
        "    - id: tool-search\n"
        "      name: 'dsh-tool-search'\n"
        "      config:\n"
        "        enabled: auto\n"
        "        minCatalogSize: 12\n"
        "        maxWarmTools: 24\n"
        "        searchDefaultLimit: 5\n"
        "        listingMaxTokens: 2000\n"
        "        core:\n"
        "          - bash\n"
        "          - read\n"
        "          - write\n"
        "          - edit\n"
        "          - glob\n"
        "          - grep\n"
        "          - working_directory\n"
        "          - read_image\n"
        "          - skill\n"
        "          - ask_user_question\n"
        "          - todo_write\n"
        "          - present\n"
        "          - mcp__platform__library_browse_index\n"
        "          - mcp__platform__library_hybrid_search\n"
        "          - mcp__platform__library_read_section\n"
        "          - univer_new\n"
        "          - univer_status\n"
        "          - univer_worktree\n"
        "          - univer_unit\n"
        "          - univer_import\n"
        "          - univer_inspect\n"
        "          - univer_execute\n"
        "          - univer_export\n"
        "          - univer_lint\n"
        "          - univer_compile_svg\n"
        "          - univer_screenshot\n"
        "          - univer_print_pdf\n"
        "          - univer_api\n"
        "          - univer_resources\n"
        "          - ppt_create\n"
        "          - ppt_edit\n"
        "          - ppt_undo\n"
        "          - ppt_check\n"
        "          - ppt_render\n"
        "          - ppt_data\n"
        "          - ppt_themes\n"
        "          - ppt_templates\n"
        "          - ppt_absorb\n"
        "          - ppt_import\n"
        "          - ppt_from_office\n"
        "          - ppt_cite\n"
        "          - ppt_remotion\n"
        "          - mcp__browser__browser_navigate\n"
        "          - mcp__browser__browser_snapshot\n"
        "          - mcp__browser__browser_click\n"
        "          - mcp__browser__browser_type\n"
        "          - mcp__browser__browser_fill_form\n"
        "          - mcp__browser__browser_wait_for\n"
        "          - mcp__browser__browser_tabs\n"
        "          - mcp__browser__browser_take_screenshot\n"
        "          - mcp__browser__browser_evaluate\n",
        encoding="utf-8",
    )

    def _patch_ts_groups(src: str) -> str:
        old_forced = "export const FORCED_EAGER = ['tool_search', 'tool_describe', 'tool_call', 'tool_slimmer_catalog', 'tool_slimmer_update_config', 'skill'];"
        new_forced = "export const FORCED_EAGER = ['tool_search', 'tool_describe', 'tool_call', 'skill'];"
        out = src
        if new_forced not in out:
            if old_forced not in out:
                raise RuntimeError("dsh-tool-search lib/groups.js: FORCED_EAGER anchor not found")
            out = out.replace(old_forced, new_forced, 1)
        if "DEFAULT_INTRANET_GROUPS" not in out:
            default_groups_js = (
                "export const DEFAULT_INTRANET_GROUPS = [\n"
                "    { name: 'memory (个人长期记忆)', tools: ['memory_search', 'memory_read_scene', 'memory_write'] },\n"
                "    { name: 'history (历史会话/归档回查/压缩原文)', tools: ['history_list', 'history_search', 'history_read', 'context_compact', 'session_query'] },\n"
                "    { name: 'schedule (定时任务/周期提醒)', prefixes: ['schedule_'] },\n"
                "    { name: 'background_jobs (后台任务/进程输出)', tools: ['job_output', 'job_list', 'job_kill'] },\n"
                "    { name: 'subagent (子代理协作)', tools: ['subagent', 'send_message', 'interrupt_agent', 'list_agents', 'list_subagent_models', 'wait_agent'] },\n"
                "    { name: 'browser (网页操作/浏览器)', prefixes: ['mcp__browser__'] },\n"
                "    { name: 'web (网页抓取)', tools: ['web_fetch'] },\n"
                "    { name: 'mindmap (思维导图/xmind)', prefixes: ['xmind_', 'mindmap_'] },\n"
                "    { name: 'timeline (任务时间线)', prefixes: ['timeline_'] },\n"
                "    { name: 'mcp_resources (MCP资源/身份)', tools: ['list_mcp_resources', 'list_mcp_resource_templates', 'read_mcp_resource', 'mcp__platform__whoami'] },\n"
                "    { name: 'business_mcp (业务连接器)', prefixes: ['mcp__'] },\n"
                "];\n"
            )
            out = default_groups_js + out
        return out

    def _patch_ts_matcher(src: str) -> str:
        old_kw = (
            "export function keywordSearch(query, entries, limit) {\n"
            "    if (entries.length === 0)\n"
            "        return [];\n"
            "    const normalized = query.trim().toLowerCase();\n"
            "    const tokens = normalized.split(/[^a-z0-9_]+/i).filter(token => token.length > 0);\n"
            "    const scored = [];\n"
            "    for (const entry of entries) {\n"
            "        const name = entry.name.toLowerCase();\n"
            "        const description = entry.description.toLowerCase();\n"
            "        let score = 0;\n"
            "        if (name === normalized)\n"
            "            score += 100;\n"
            "        for (const token of tokens) {\n"
            "            if (name.includes(token))\n"
            "                score += 10;\n"
            "            if (description.includes(token))\n"
            "                score += 1;\n"
            "        }\n"
            "        if (score > 0)\n"
            "            scored.push({ entry, score });\n"
            "    }\n"
            "    scored.sort((a, b) => b.score - a.score);\n"
            "    return scored.slice(0, limit).map(({ entry, score }) => ({\n"
            "        name: entry.name,\n"
            "        description: entry.description,\n"
            "        group: entry.group,\n"
            "        score,\n"
            "    }));\n"
            "}"
        )
        new_kw = (
            "function __extractSearchTokens(normalized) {\n"
            "    const tokens = new Set();\n"
            "    for (const part of normalized.split(/[^a-z0-9]+/i)) {\n"
            "        if (part.length > 0) tokens.add(part);\n"
            "    }\n"
            "    const cjkRuns = normalized.match(/[\\u3400-\\u9fff\\uf900-\\ufaff]+/g) ?? [];\n"
            "    for (const run of cjkRuns) {\n"
            "        if (run.length >= 2) {\n"
            "            tokens.add(run);\n"
            "            for (let i = 0; i < run.length - 1; i += 1) tokens.add(run.slice(i, i + 2));\n"
            "        } else {\n"
            "            tokens.add(run);\n"
            "        }\n"
            "    }\n"
            "    return [...tokens];\n"
            "}\n"
            "export function keywordSearch(query, entries, limit) {\n"
            "    if (entries.length === 0)\n"
            "        return [];\n"
            "    const normalized = String(query ?? '').trim().toLowerCase();\n"
            "    if (!normalized)\n"
            "        return [];\n"
            "    const tokens = __extractSearchTokens(normalized);\n"
            "    const scored = [];\n"
            "    for (const entry of entries) {\n"
            "        const name = entry.name.toLowerCase();\n"
            "        const group = String(entry.group ?? '').toLowerCase();\n"
            "        const description = String(entry.description ?? '').toLowerCase();\n"
            "        let score = 0;\n"
            "        if (name === normalized)\n"
            "            score += 100;\n"
            "        else if (name.includes(normalized))\n"
            "            score += 30;\n"
            "        if (group && group.includes(normalized))\n"
            "            score += 18;\n"
            "        if (description.includes(normalized))\n"
            "            score += 6;\n"
            "        for (const token of tokens) {\n"
            "            if (name.includes(token))\n"
            "                score += 10;\n"
            "            if (group && group.includes(token))\n"
            "                score += 6;\n"
            "            if (description.includes(token))\n"
            "                score += 2;\n"
            "        }\n"
            "        if (score > 0)\n"
            "            scored.push({ entry, score });\n"
            "    }\n"
            "    scored.sort((a, b) => b.score - a.score);\n"
            "    const topScore = scored[0]?.score ?? 0;\n"
            "    const filtered = topScore >= 18 ? scored.filter(({ score }) => score >= topScore * 0.4) : scored;\n"
            "    return filtered.slice(0, limit).map(({ entry, score }) => ({\n"
            "        name: entry.name,\n"
            "        description: entry.description,\n"
            "        group: entry.group,\n"
            "        score,\n"
            "    }));\n"
            "}"
        )
        if "__extractSearchTokens" in src:
            return src
        if old_kw not in src:
            raise RuntimeError("dsh-tool-search lib/matcher.js: keywordSearch anchor not found")
        return src.replace(old_kw, new_kw, 1)

    def _patch_ts_engine(src: str) -> str:
        out = src
        if "DEFAULT_INTRANET_GROUPS" not in out:
            old_imp = 'import { FORCED_EAGER, groupFor } from "./groups.js";'
            if old_imp not in out:
                raise RuntimeError("dsh-tool-search lib/engine.js: groups import anchor not found")
            out = out.replace(
                old_imp,
                'import { DEFAULT_INTRANET_GROUPS, FORCED_EAGER, groupFor } from "./groups.js";',
                1,
            )
            out = out.replace("runtime.config.groups ?? []", "runtime.config.groups ?? DEFAULT_INTRANET_GROUPS")
        old_hint = (
            "                mode: 'keyword',\n"
            "                hint: 'no rerank matcher configured: run the tool-slimmer-setup skill to configure one for semantic ranking',"
        )
        new_hint = "                mode: 'keyword', /* intranet-offline: keyword mode active without external reranker */"
        if new_hint not in out:
            if old_hint not in out:
                raise RuntimeError("dsh-tool-search lib/engine.js: keyword hint anchor not found")
            out = out.replace(old_hint, new_hint, 1)
        # 修复非 PTC 模式下 root plugin 读取子 preset scope（agent.ctx.tools）漏采与误放行：
        # DSH 0.3.0 中 schedule_*/job_*/subagent*/history_*/web_fetch 及每预设 MCP 注册于 agent.ctx.tools，
        # 而技能按需激活的 univer_*(14)、ppt_*(13) 与核心 browser_*(9) 已显式放行于 core，故可对非 PTC 同样安全收敛全部长尾工具。
        old_snap = "return snapshotCatalog(this.ctx.tools.getAll(agent), groups).filter(row => row.name !== PTC_TRANSPORT_TOOL);"
        new_snap = "return snapshotCatalog((agent?.ctx?.tools ?? this.ctx.tools).getAll(agent), groups).filter(row => row.name !== PTC_TRANSPORT_TOOL);"
        if new_snap not in out:
            if old_snap not in out:
                raise RuntimeError("dsh-tool-search lib/engine.js: catalogSnapshot anchor not found")
            out = out.replace(old_snap, new_snap, 1)
        old_deny = (
            "        const deny = rows\n"
            "            .filter(entry => !allowed.has(entry.name) && entry.name !== PTC_TRANSPORT_TOOL && (ptc || global.has(entry.name)))\n"
            "            .map(entry => entry.name);"
        )
        new_deny = (
            "        const deny = rows\n"
            "            .filter(entry => !allowed.has(entry.name) && entry.name !== PTC_TRANSPORT_TOOL)\n"
            "            .map(entry => entry.name);"
        )
        if new_deny not in out:
            if old_deny not in out:
                raise RuntimeError("dsh-tool-search lib/engine.js: installRestriction deny anchor not found")
            out = out.replace(old_deny, new_deny, 1)
        old_sdk = "const declared = sdkSchemas(decision.disclosure.tools, name => this.ctx.tools.get(name, agent)?.output.schema);"
        new_sdk = "const declared = sdkSchemas(decision.disclosure.tools, name => (agent?.ctx?.tools ?? this.ctx.tools).get(name, agent)?.output.schema);"
        if new_sdk not in out:
            if old_sdk not in out:
                raise RuntimeError("dsh-tool-search lib/engine.js: sdkSchemas anchor not found")
            out = out.replace(old_sdk, new_sdk, 1)
        return out

    def _patch_ts_bridge(src: str) -> str:
        old_exec = "const executed = await deps.expose(exec.agent, () => ctx.tools.execute(input));"
        new_exec = "const executed = await deps.expose(exec.agent, () => (exec.agent?.ctx?.tools ?? ctx.tools).execute(input));"
        if new_exec in src:
            return src
        if old_exec not in src:
            raise RuntimeError("dsh-tool-search lib/bridge.js: ctx.tools.execute anchor not found")
        return src.replace(old_exec, new_exec, 1)

    def _patch_ts_index(src: str) -> str:
        old_idx = (
            "    registerBridgeTools(ctx, deps);\n"
            "    registerManagementTools(ctx, engine);\n"
            "    registerSetupSkill(ctx);"
        )
        new_idx = (
            "    registerBridgeTools(ctx, deps);\n"
            "    /* intranet-offline: management tools & tool-slimmer-setup skill disabled; groups/core managed via platform config */"
        )
        if new_idx in src:
            return src
        if old_idx not in src:
            raise RuntimeError("dsh-tool-search lib/index.js: registerManagementTools/registerSetupSkill anchor not found")
        return src.replace(old_idx, new_idx, 1)

    _patch_text_file(pkg_dir / "lib" / "groups.js", _patch_ts_groups)
    _patch_text_file(pkg_dir / "lib" / "matcher.js", _patch_ts_matcher)
    _patch_text_file(pkg_dir / "lib" / "engine.js", _patch_ts_engine)
    _patch_text_file(pkg_dir / "lib" / "bridge.js", _patch_ts_bridge)
    _patch_text_file(pkg_dir / "lib" / "index.js", _patch_ts_index)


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
    elif pkg_name == "dsh-compaction-weave":
        _patch_dsh_compaction_weave(pkg_dir)
    elif pkg_name == "dsh-prime-memory":
        _patch_prime_memory(pkg_dir)
    elif pkg_name == "@showin2333/dsh-plugin-share-image":
        _patch_share_image(pkg_dir)
    elif pkg_name == "dsh-ppt":
        _patch_dsh_ppt(pkg_dir)
    elif pkg_name == "@jeffreylong/dsh-mindmap":
        _patch_dsh_mindmap(pkg_dir)
    elif pkg_name == "dsh-language-guard":
        _patch_dsh_language_guard(pkg_dir)
    elif pkg_name == "dsh-tool-search":
        _patch_dsh_tool_search(pkg_dir)


_ALLOWED_OFFLINE_URL_HOSTS = (
    "www.w3.org",
    "w3.org",
    "schemas.openxmlformats.org",
    "schemas.microsoft.com",
    "purl.org",
    "ns.adobe.com",
    "127.0.0.1",
    "localhost",
    "dsh.internal",
)

_PUBLIC_URL_RE = re.compile(r"https?://([a-zA-Z0-9.-]+)(?::\d+)?(?:/[^\s\"'`<>)\]]*)?")


def _scrub_public_urls_in_package(pkg_dir: Path) -> None:
    """清洗声明 neutralize_public_net 的社区插件内全部示例公网 URL，确保 100% 纯离线合规。"""
    text_exts = {
        ".md",
        ".markdown",
        ".js",
        ".mjs",
        ".cjs",
        ".ts",
        ".json",
        ".py",
        ".html",
        ".htm",
        ".css",
        ".svg",
        ".yml",
        ".yaml",
        ".txt",
        ".xml",
    }

    def _scrub_url(match: re.Match[str]) -> str:
        host = (match.group(1) or "").lower().rstrip(".")
        for allowed in _ALLOWED_OFFLINE_URL_HOSTS:
            if host == allowed or host.endswith(f".{allowed}"):
                return match.group(0)
        return "about:blank"

    for root, dirs, files in os.walk(pkg_dir):
        dirs[:] = [d for d in dirs if d != "node_modules" and not d.startswith(".git")]
        root_p = Path(root)
        for fn in files:
            fpath = root_p / fn
            if fpath.is_symlink() or fpath.suffix.lower() not in text_exts:
                continue
            try:
                raw = fpath.read_text("utf-8")
            except Exception:
                continue
            cleaned = _PUBLIC_URL_RE.sub(_scrub_url, raw)
            if cleaned != raw:
                fpath.write_text(cleaned, encoding="utf-8")


_CHROME88_BANNER = "/* __dsh_chrome88__ */"


def _resolve_esbuild_bin() -> str | None:
    env_bin = (os.environ.get("ESBUILD_BIN") or "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    which_bin = shutil.which("esbuild")
    if which_bin:
        return which_bin
    candidates = [
        Path("/usr/local/bin/esbuild"),
        Path(__file__).resolve().parents[2] / "node_modules" / ".bin" / "esbuild",
    ]
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return None


def _collect_plugin_client_entries(pkg_dir: Path, meta: dict) -> list[Path]:
    dsh_obj = meta.get("dsh")
    if not isinstance(dsh_obj, dict) or not dsh_obj.get("client"):
        return []

    rel_candidates: list[str] = []
    exports_obj = meta.get("exports")
    if isinstance(exports_obj, dict):
        client_exp = exports_obj.get("./client")
        if isinstance(client_exp, str):
            rel_candidates.append(client_exp)
        elif isinstance(client_exp, dict):
            for key in ("browser", "import", "default", "require"):
                val = client_exp.get(key)
                if isinstance(val, str):
                    rel_candidates.append(val)

    client_cfg = dsh_obj.get("client")
    if isinstance(client_cfg, str):
        rel_candidates.append(client_cfg)
    elif isinstance(client_cfg, dict):
        for key in ("entry", "main", "module"):
            val = client_cfg.get(key)
            if isinstance(val, str):
                rel_candidates.append(val)

    rel_candidates.extend(["./lib/client.js", "./dist/client.js", "./client.js"])

    found: list[Path] = []
    seen: set[Path] = set()
    pkg_real = pkg_dir.resolve()
    for rel in rel_candidates:
        clean_rel = str(rel or "").strip().lstrip("./")
        if not clean_rel:
            continue
        target = (pkg_dir / clean_rel).resolve()
        if not str(target).startswith(f"{pkg_real}{os.sep}"):
            continue
        if target.is_file() and target.suffix.lower() in {".js", ".mjs", ".cjs"} and target not in seen:
            seen.add(target)
            found.append(target)
    return found


def downlevel_plugin_client_js(pkg_dir: Path, meta: dict | None = None) -> int:
    """对含浏览器端入口的社区插件 client.js 执行 esbuild --target=chrome88 语法降级（跳过已降级或纯宿主包）。"""
    if meta is None:
        pkg_file = pkg_dir / "package.json"
        if not pkg_file.is_file():
            return 0
        try:
            meta = json.loads(pkg_file.read_text("utf-8"))
        except Exception:
            return 0

    pkg_name = str((meta or {}).get("name") or "").strip()
    if pkg_name and pkg_name not in COMMUNITY_PLUGIN_NAMES:
        return 0

    entries = _collect_plugin_client_entries(pkg_dir, meta or {})
    if not entries:
        return 0

    esbuild_bin = _resolve_esbuild_bin()
    if not esbuild_bin:
        return 0

    downleveled = 0
    for client_path in entries:
        try:
            src = client_path.read_text("utf-8")
        except Exception:
            continue
        if not src.strip() or "__dsh_chrome88__" in src[:320]:
            continue
        tmp_out = client_path.with_name(f".{client_path.name}.chrome88.tmp")
        try:
            proc = subprocess.run(
                [
                    esbuild_bin,
                    str(client_path),
                    "--loader:.js=js",
                    "--loader:.mjs=js",
                    "--loader:.cjs=js",
                    "--target=chrome88",
                    "--charset=utf8",
                    f"--banner:js={_CHROME88_BANNER}",
                    f"--outfile={tmp_out}",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                raise RuntimeError(
                    f"esbuild --target=chrome88 降级 {pkg_name} ({client_path.name}) 失败: "
                    f"{(proc.stderr or proc.stdout or '').strip()[:400]}"
                )
            os.replace(tmp_out, client_path)
            downleveled += 1
        finally:
            if tmp_out.exists():
                tmp_out.unlink(missing_ok=True)
    return downleveled


def sanitize_package_files(pkg_dir: Path, pkg_name: str = "") -> None:
    """执行包文件级内网净化：子路径适配、无碰撞收口、公网遥测清零、离线化清洗与 Chrome 88 语法降级。"""
    pkg_meta: dict | None = None
    pkg_file = pkg_dir / "package.json"
    if pkg_file.is_file():
        try:
            pkg_meta = json.loads(pkg_file.read_text("utf-8"))
            if not pkg_name:
                pkg_name = str((pkg_meta or {}).get("name") or "").strip()
        except Exception:
            pkg_meta = None

    patch_plugin_jupyterhub_subpath(pkg_dir, pkg_name)

    spec_rules = (COMMUNITY_PLUGIN_SPECS.get(pkg_name) or {}).get("sanitize") or {}
    if spec_rules.get("neutralize_public_net"):
        _scrub_public_urls_in_package(pkg_dir)

    downlevel_plugin_client_js(pkg_dir, pkg_meta)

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
        json.dumps(
            {
                "name": "dsh-community-stage",
                "private": True,
                # 锁定已验证可用的 @puppeteer/browsers 3.3.0，规避上游 3.3.1 元数据与 tarball 404 断层
                "overrides": {"@puppeteer/browsers": "3.3.0"},
            },
            indent=2,
        )
        + "\n",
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
        packed_pkg_names = set((summary.get("manifest") or {}).get("packages") or {})
        if "sharp" in GOLDEN_NPM_PACKAGE_NAMES:
            has_sharp_bin = any(
                p.startswith("@img/sharp-") and "libvips" not in p for p in packed_pkg_names
            )
            if not has_sharp_bin:
                raise RuntimeError("sharp 当前架构原生二进制子包（@img/sharp-*）未打包进入 market-bundles")
        if "@napi-rs/canvas" in GOLDEN_NPM_PACKAGE_NAMES:
            has_canvas_bin = any(p.startswith("@napi-rs/canvas-") for p in packed_pkg_names)
            if not has_canvas_bin:
                raise RuntimeError("@napi-rs/canvas 当前架构原生二进制子包（@napi-rs/canvas-*）未打包进入 market-bundles")
    finally:
        shutil.rmtree(STAGE, ignore_errors=True)
        subprocess.run(["npm", "cache", "clean", "--force"], check=False)
        shutil.rmtree(Path.home() / ".npm", ignore_errors=True)


if __name__ == "__main__":
    main()
