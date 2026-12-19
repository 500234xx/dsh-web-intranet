// 受控浏览器门面与安全审计网关（browser-gate.mjs）：
// 1. 按需拉起持久会话 Chromium（本机回环 CDP 127.0.0.1:9222 -> 9223，持久目录 /home/dsh/.dsh/browser-profile）
//    与 Playwright MCP（127.0.0.1:8931 -> 8932），闲置满 DSH_BROWSER_IDLE_MS（默认 120000ms）自动回收浏览器进程；
// 2. 防级联超时：单次上游调用超时收敛至 22s，若 Chromium/MCP 端口仍存活绝不强杀重启、绝不重放超时动作；
// 3. 出站白名单与防反控平台后台双保险：硬性阻断访问 /services/platform/ops、/api/admin/*、/hub/admin，
//    并在登录页或含密码框页面硬性阻断 browser_evaluate / browser_run_code 脚本求值；
// 4. 平台零口令存储 + 登录页自动识别暂停（waiting_user_login）：命中可见密码框或登录网关 URL 时自动暂停，
//    经本机 127.0.0.1:8931 /api/dsh-web-browser/* 提供 CDP 实时画面与键鼠透传（严守零按键日志死命令！）；
// 5. 交互前精准红框与全中文步骤标题：缓存快照 [ref=...] [box=x,y,w,h]（返回模型前剥离冗余坐标），
//    落盘 /tmp/dsh-browser/steps.json 并上报平台静态合规审计。
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import path from "node:path";
import { spawn } from "node:child_process";

const PLATFORM_URL = (process.env.DSH_PLATFORM_URL || "http://platform:8000").replace(/\/$/, "");
const API_TOKEN = (() => {
  const tokFile = (process.env.DSH_BROWSER_HUB_TOKEN_FILE || "").trim();
  if (tokFile) {
    try {
      if (fs.existsSync(tokFile)) {
        const val = fs.readFileSync(tokFile, "utf8").trim();
        try {
          fs.unlinkSync(tokFile);
        } catch {}
        delete process.env.DSH_BROWSER_HUB_TOKEN_FILE;
        delete process.env.JUPYTERHUB_API_TOKEN;
        if (val) return val;
      }
    } catch {}
  }
  const envTok = (process.env.JUPYTERHUB_API_TOKEN || "").trim();
  delete process.env.JUPYTERHUB_API_TOKEN;
  return envTok;
})();
if (!String(process.env.NO_PROXY || "").includes("127.0.0.1")) {
  process.env.NO_PROXY = process.env.NO_PROXY ? `${process.env.NO_PROXY},127.0.0.1,localhost` : "127.0.0.1,localhost";
  process.env.no_proxy = process.env.NO_PROXY;
}

const MCP_LISTEN_PORT = Number(process.env.DSH_BROWSER_MCP_LISTEN_PORT || 8931);
const MCP_UPSTREAM_PORT = Number(process.env.DSH_BROWSER_MCP_UPSTREAM_PORT || 8932);
const CDP_LISTEN_PORT = Number(process.env.DSH_BROWSER_CDP_LISTEN_PORT || 9222);
const CDP_UPSTREAM_PORT = Number(process.env.DSH_BROWSER_CDP_UPSTREAM_PORT || 9223);

const DEADLINE_MS = 60_000;
const UPSTREAM_CALL_TIMEOUT_MS = Number(process.env.DSH_BROWSER_UPSTREAM_TIMEOUT_MS || 22_000);
const RAW_IDLE = process.env.DSH_BROWSER_IDLE_MS;
const IDLE_STOP_MS = RAW_IDLE !== undefined && RAW_IDLE.trim() !== ""
  ? Number(RAW_IDLE)
  : 120_000;

const STATE_DIR = process.env.DSH_BROWSER_STATE_DIR || "/tmp/dsh-browser";
const FRAMES_DIR = path.join(STATE_DIR, "frames");
const STEPS_FILE = path.join(STATE_DIR, "steps.json");
const ACTIVE_SESSION_FILE = path.join(STATE_DIR, "active-session.json");

fs.mkdirSync(FRAMES_DIR, { recursive: true });

function loadSteps() {
  try {
    if (fs.existsSync(STEPS_FILE)) {
      const parsed = JSON.parse(fs.readFileSync(STEPS_FILE, "utf8"));
      if (Array.isArray(parsed)) return parsed;
    }
  } catch {}
  return [];
}

function loadStepsForSession(sid = "") {
  const all = loadSteps();
  const cleanSid = String(sid || "").trim();
  if (!cleanSid) return all;
  const matched = all.filter((s) => s && s.session_id === cleanSid);
  return matched.length > 0 ? matched : all.filter((s) => s && !s.session_id);
}

let booting = null;
let activeCdp = 0;
let activeMcpCalls = 0;
let lastUse = Date.now();
let stepCounter = loadSteps().reduce((mx, s) => Math.max(mx, Number(s?.step) || 0), 0);
let whitelistCache = { fetchedAt: 0, mode: "open", rules: [] };
let toolCallQueue = Promise.resolve();
let interactEventQueue = Promise.resolve();

// 缓存最新一次页面快照中的 [ref=<id>] -> { x, y, w, h, hasBox, label, role }
const latestRefBoxes = new Map();
let latestPageMeta = { url: "", title: "" };
let lastCapturedFrameMeta = { url: "", at: 0, actionType: "" };

const DEFAULT_VIEWPORT = Object.freeze({ width: 1280, height: 800 });

// 登录页/人机验证暂停与手动接管状态机（内存态，绝不落盘任何用户输入内容）
let loginPause = {
  active: false,
  reason: "login",
  url: "",
  title: "",
  since: "",
  viewport: { ...DEFAULT_VIEWPORT },
};

// 记录已人工点击「我已登录，继续任务」放行的站点路径，防止网关门户 URL 反复误停
const manuallyResumedMap = new Map();

// 登录暂停期复用的本机 CDP WebSocket 会话（降低 250ms 实时帧与键鼠转发延迟）
let activeInteractCdp = null;

const PRE_INTERACT_TOOLS = new Set([
  "browser_click",
  "browser_dblclick",
  "browser_type",
  "browser_fill_form",
  "browser_select_option",
  "browser_press_key",
]);

const LOGIN_GATEWAY_RE = /(^|[\/._-])(login|signin|sso|oauth2?|authorize|cas)([\/._?-]|$)/i;
const CHALLENGE_URL_RE = /(^|[\/._-])(ds_svcp|captcha|human[-_]?verify|sec[-_]?verify)([\/._?-]|\.html|$)/i;
const CHALLENGE_TITLE_RE = /安全验证|安全验证码|人机验证|滑动验证|滑块验证|图形验证|访问验证|Security\s*Verification|Human\s*Verification|Verify\s+you\s+are\s+human/i;

export const LOGIN_PAUSE_MESSAGE =
  "检测到目标页面需要登录认证，已自动暂停网页操作。请提示用户在右侧『网页操作』面板中亲手输入账号密码或扫码完成登录，然后点击『我已登录，继续任务』按钮。";
export const CHALLENGE_PAUSE_MESSAGE =
  "检测到目标页面触发安全人机验证，已自动将右侧『网页操作』面板切换为实时交互画布。请立即停止自动重试，并提示用户直接在右侧『网页操作』面板中手动完成验证后点击『已完成验证，继续任务』按钮。";
export const MANUAL_PAUSE_MESSAGE =
  "当前用户正在右侧『网页操作』面板中手动操作网页，已暂停自动网页操作，请等待用户完成后继续。";

const TIMEOUT_ERROR_MESSAGE =
  "网页操作响应超时（目标页面加载缓慢或存在验证弹窗阻挡），浏览器连接正常，请直接读取当前页面状态或如实告知用户，切勿重复重试同一超时动作。";
const ADMIN_BLOCK_MESSAGE = "安全策略限制：网页自动操作禁止访问平台管理后台";
const LOGIN_EVAL_BLOCK_MESSAGE =
  "受控浏览器安全策略拦截：禁止在登录认证页面或针对密码输入框执行脚本读取，请提示用户在右侧『网页操作』面板中手动完成登录。";

function portOpen(port) {
  return new Promise((resolve) => {
    const sock = net.connect(port, "127.0.0.1");
    sock.once("connect", () => { sock.destroy(); resolve(true); });
    sock.once("error", () => { sock.destroy(); resolve(false); });
  });
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

let cachedInitRpc = null;
const clientToUpstreamSession = new Map();
let lastManualInteractAt = 0;
let preferredActiveTargetId = "";

function closeInteractiveCdp() {
  if (!activeInteractCdp) return;
  const cur = activeInteractCdp;
  activeInteractCdp = null;
  try {
    cur.ws.close();
  } catch {}
}

function resetLoginPause() {
  closeInteractiveCdp();
  lastManualInteractAt = 0;
  loginPause = {
    active: false,
    reason: "login",
    url: "",
    title: "",
    since: "",
    viewport: { ...DEFAULT_VIEWPORT },
  };
}

export function isLoopbackNavUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== "string") return false;
  try {
    const u = new URL(rawUrl.trim());
    const h = (u.hostname || "").toLowerCase().replace(/^\[|\]$/g, "");
    return (
      !h ||
      h === "localhost" ||
      h.endsWith(".localhost") ||
      h === "0.0.0.0" ||
      h === "::1" ||
      h === "::" ||
      /^127\./.test(h) ||
      /^::ffff:127\./i.test(h)
    );
  } catch {
    return false;
  }
}

export function normalizeUserNavUrl(rawUrl) {
  const s = String(rawUrl || "").trim();
  if (!s || /\s/.test(s) || s.startsWith("/")) return "";
  // 显式 http(s):// 地址
  if (/^https?:\/\//i.test(s)) {
    try {
      const u = new URL(s);
      return (u.protocol === "http:" || u.protocol === "https:") && u.hostname ? u.href : "";
    } catch {
      return "";
    }
  }
  // 允许裸 host:port（如 portalnew.cq.sgcc.com.cn:8080/path 或 10.185.3.151:8080），先于 scheme 判定补齐 http://
  if (/^[a-zA-Z0-9.-]+:\d+(?:[/?#]|$)/.test(s)) {
    try {
      const u = new URL(`http://${s}`);
      return u.hostname ? u.href : "";
    } catch {
      return "";
    }
  }
  // 拒绝任何其他显式协议（javascript:, file:, chrome:, data:, about:, blob:, ftp: 等）
  if (/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(s)) {
    return "";
  }
  try {
    const u = new URL(`http://${s}`);
    return u.hostname ? u.href : "";
  } catch {
    return "";
  }
}

export function isLoginGatewayUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== "string") return false;
  let u;
  try {
    u = new URL(rawUrl.trim());
  } catch {
    return false;
  }
  if (u.protocol !== "http:" && u.protocol !== "https:") return false;
  const pathAndHash = `${u.pathname || ""}${u.hash || ""}`;
  if (LOGIN_GATEWAY_RE.test(pathAndHash)) return true;
  if ((u.pathname === "/" || !u.pathname) && LOGIN_GATEWAY_RE.test(u.hostname || "")) {
    return true;
  }
  return false;
}

function normalizeApprovalKey(rawUrl) {
  try {
    const u = new URL(String(rawUrl || "").trim());
    if (u.protocol !== "http:" && u.protocol !== "https:") return "";
    const cleanPath = (u.pathname || "/").replace(/\/+$/, "") || "/";
    return `${u.protocol}//${u.host}${cleanPath}`.toLowerCase();
  } catch {
    return "";
  }
}

export function isChallengeVerifyPage(rawUrl, pageTitle = "", domHasChallenge = false) {
  if (domHasChallenge) return true;
  if (pageTitle && CHALLENGE_TITLE_RE.test(String(pageTitle))) return true;
  if (!rawUrl || typeof rawUrl !== "string") return false;
  try {
    const u = new URL(rawUrl.trim());
    if (u.protocol !== "http:" && u.protocol !== "https:") return false;
    const pathAndQuery = `${u.pathname || ""}${u.search || ""}`;
    if (CHALLENGE_URL_RE.test(pathAndQuery)) return true;
    if (/wappass\.baidu\.com\/static\/captcha|bioc-static\.cdn\.bcebos\.com\/pages\/ds_svcp/i.test(rawUrl)) {
      return true;
    }
  } catch {
    return false;
  }
  return false;
}

function resolveHumanPauseDecision(rawUrl, hasVisiblePw, pageTitle = "", domHasChallenge = false) {
  const s = String(rawUrl || "").trim();
  if (!s || s === "about:blank" || s.startsWith("chrome")) return null;
  if (isPlatformAdminUrl(s)) return null;

  const key = normalizeApprovalKey(s);
  const approved = key ? manuallyResumedMap.get(key) : null;

  if (hasVisiblePw) {
    if (approved && approved.hadPw && Date.now() - approved.at < 300_000) {
      return null;
    }
    return "login";
  }

  if (isLoginGatewayUrl(s)) {
    return approved ? null : "login";
  }

  if (isChallengeVerifyPage(s, pageTitle, domHasChallenge)) {
    if (approved && Date.now() - approved.at < 300_000) {
      return null;
    }
    return "challenge";
  }

  return null;
}

function shouldPauseForLogin(rawUrl, hasVisiblePw, pageTitle = "", domHasChallenge = false) {
  return Boolean(resolveHumanPauseDecision(rawUrl, hasVisiblePw, pageTitle, domHasChallenge));
}

function recordManualLoginApproval(rawUrl, hadPw = false) {
  const key = normalizeApprovalKey(rawUrl);
  if (!key) return;
  manuallyResumedMap.set(key, {
    hadPw: Boolean(hadPw),
    at: Date.now(),
  });
}

async function ensureBoot(unit, markers) {
  const deadline = Date.now() + DEADLINE_MS;
  while (Date.now() < deadline) {
    if ((await Promise.all(markers.map(portOpen))).every(Boolean)) return true;
    if (!booting) {
      booting = (async () => {
        spawn("sh", ["/opt/dsh-web/browser-start.sh", unit], {
          detached: true,
          stdio: "ignore",
        }).unref();
        while (Date.now() < deadline) {
          if ((await Promise.all(markers.map(portOpen))).every(Boolean)) return;
          await sleep(350);
        }
      })().finally(() => { booting = null; });
    }
    await booting;
  }
  return (await Promise.all(markers.map(portOpen))).every(Boolean);
}

async function restartBrowserStack(unit = "all") {
  closeInteractiveCdp();
  clientToUpstreamSession.clear();
  await new Promise((resolve) => {
    const killer = spawn(
      "sh",
      [
        "-c",
        `pkill -9 -f "playwright-mcp" 2>/dev/null || true; pkill -9 -f "--port ${MCP_UPSTREAM_PORT}" 2>/dev/null || true; pkill -9 -f "remote-debugging-port=${CDP_UPSTREAM_PORT}" 2>/dev/null || true`,
      ],
      { stdio: "ignore" }
    );
    killer.on("close", () => resolve());
    killer.on("error", () => resolve());
    setTimeout(resolve, 1500);
  });
  await sleep(300);
  return ensureBoot(unit, unit === "all" ? [MCP_UPSTREAM_PORT, CDP_UPSTREAM_PORT] : [MCP_UPSTREAM_PORT]);
}

function readActiveSessionId() {
  try {
    if (fs.existsSync(ACTIVE_SESSION_FILE)) {
      const d = JSON.parse(fs.readFileSync(ACTIVE_SESSION_FILE, "utf8"));
      if (d && typeof d.sessionId === "string" && d.sessionId.trim()) {
        return d.sessionId.trim();
      }
    }
  } catch {}
  const dshHome = process.env.DSH_HOME || "/home/dsh/.dsh";
  const sessionsRoot = path.join(dshHome, "sessions");
  try {
    if (fs.existsSync(sessionsRoot)) {
      let bestId = "";
      let bestMtime = 0;
      const visit = (dir, depth) => {
        if (depth > 4) return;
        let entries = [];
        try {
          entries = fs.readdirSync(dir, { withFileTypes: true });
        } catch {
          return;
        }
        for (const ent of entries) {
          const full = path.join(dir, ent.name);
          if (ent.isDirectory()) {
            if (ent.name.startsWith("session-")) {
              let mtime = 0;
              try {
                mtime = fs.statSync(full).mtimeMs;
                for (const sub of fs.readdirSync(full)) {
                  const sm = fs.statSync(path.join(full, sub)).mtimeMs;
                  if (sm > mtime) mtime = sm;
                }
              } catch {}
              if (mtime > bestMtime) {
                bestMtime = mtime;
                bestId = ent.name;
              }
            } else {
              visit(full, depth + 1);
            }
          } else if (ent.isFile() && (ent.name.endsWith(".jsonl") || ent.name.endsWith(".jsonl.zstd"))) {
            let mtime = 0;
            try {
              mtime = fs.statSync(full).mtimeMs;
            } catch {}
            const parentBase = path.basename(dir);
            const candId = parentBase.startsWith("session-")
              ? parentBase
              : ent.name.replace(/^session\.v\d+\.jsonl(?:\.zstd)?$|\.session\.v\d+\.jsonl(?:\.zstd)?$|\.jsonl(?:\.zstd)?$/, "");
            if (candId && !candId.startsWith("--") && mtime > bestMtime) {
              bestMtime = mtime;
              bestId = candId;
            }
          }
        }
      };
      visit(sessionsRoot, 0);
      if (bestId) return bestId;
    }
  } catch {}
  return "";
}

function appendStep(stepItem) {
  try {
    const cur = loadSteps();
    cur.push(stepItem);
    const trimmed = cur.slice(-80);
    const tmp = `${STEPS_FILE}.tmp`;
    fs.writeFileSync(tmp, JSON.stringify(trimmed, null, 2), "utf8");
    fs.renameSync(tmp, STEPS_FILE);
  } catch {}
}

function normalizeToolName(rawName) {
  return String(rawName || "").trim().replace(/^mcp__[^_]+__/, "");
}

function shortText(val, maxLen = 26) {
  const s = String(val ?? "").replace(/\s+/g, " ").trim();
  if (!s) return "";
  return s.length > maxLen ? `${s.slice(0, maxLen)}…` : s;
}

function cleanElementDescriptor(raw) {
  let s = String(raw ?? "").replace(/\[[^\]]*\]/g, " ").replace(/\s+/g, " ").trim();
  if (!s) return "";
  const quoted = s.match(/["“「]([^"”」]{1,60})["”」]/);
  if (quoted && quoted[1].trim()) return shortText(quoted[1], 24);
  s = s.replace(
    /^(?:textbox|searchbox|button|link|combobox|checkbox|radio|menuitem|tab|option|heading|generic|img|input|element)\s+/i,
    ""
  ).trim();
  return shortText(s, 24);
}

const TARGET_ALIAS_TOOLS = new Set([
  "browser_click",
  "browser_dblclick",
  "browser_type",
  "browser_hover",
  "browser_select_option",
  "browser_snapshot",
  "browser_take_screenshot",
  "browser_evaluate",
  "browser_check",
  "browser_uncheck",
  "browser_drop",
  "browser_generate_locator",
  "browser_highlight",
  "browser_verify_list_visible",
  "browser_verify_value",
]);

export function normalizePlaywrightToolArgs(cleanToolName, rawArgs) {
  if (!rawArgs || typeof rawArgs !== "object" || Array.isArray(rawArgs)) {
    return { args: rawArgs, mutated: false };
  }
  let mutated = false;
  const next = { ...rawArgs };
  const nonEmptyStr = (v) => (v !== undefined && v !== null ? String(v).trim() : "");

  if (TARGET_ALIAS_TOOLS.has(cleanToolName)) {
    if (Object.prototype.hasOwnProperty.call(next, "ref")) {
      if (!nonEmptyStr(next.target) && nonEmptyStr(next.ref)) {
        next.target = nonEmptyStr(next.ref);
      }
      delete next.ref;
      mutated = true;
    }
  } else if (cleanToolName === "browser_fill_form" && Array.isArray(next.fields)) {
    let fieldsMutated = false;
    const mappedFields = next.fields.map((field) => {
      if (!field || typeof field !== "object") return field;
      if (Object.prototype.hasOwnProperty.call(field, "ref")) {
        fieldsMutated = true;
        const copy = { ...field };
        if (!nonEmptyStr(copy.target) && nonEmptyStr(copy.ref)) {
          copy.target = nonEmptyStr(copy.ref);
        }
        delete copy.ref;
        return copy;
      }
      return field;
    });
    if (fieldsMutated) {
      next.fields = mappedFields;
      mutated = true;
    }
  } else if (cleanToolName === "browser_drag") {
    if (Object.prototype.hasOwnProperty.call(next, "startRef")) {
      if (!nonEmptyStr(next.startTarget) && nonEmptyStr(next.startRef)) {
        next.startTarget = nonEmptyStr(next.startRef);
      }
      delete next.startRef;
      mutated = true;
    }
    if (Object.prototype.hasOwnProperty.call(next, "endRef")) {
      if (!nonEmptyStr(next.endTarget) && nonEmptyStr(next.endRef)) {
        next.endTarget = nonEmptyStr(next.endRef);
      }
      delete next.endRef;
      mutated = true;
    }
  }

  return { args: mutated ? next : rawArgs, mutated };
}

function resolveElementLabel(toolArgs) {
  if (!toolArgs || typeof toolArgs !== "object") return "";
  const rawRef = toolArgs.target != null ? toolArgs.target : toolArgs.ref;
  const refKey = rawRef != null ? String(rawRef).trim() : "";
  const fromRef = refKey && latestRefBoxes.has(refKey) ? latestRefBoxes.get(refKey)?.label || "" : "";
  const raw = toolArgs.element || toolArgs.label || fromRef || toolArgs.selector || "";
  return cleanElementDescriptor(raw);
}

function resolveSiteLabel(rawUrl, pageTitle = "") {
  const t = shortText(pageTitle, 24);
  if (t) return t;
  try {
    const u = new URL(String(rawUrl || "").trim());
    if (u.host) return shortText(u.host, 28);
  } catch {}
  return "";
}

export function formatChineseStepSummary(toolName, toolArgs = {}, pageTitle = "", pageUrl = "") {
  const clean = normalizeToolName(toolName);
  const el = resolveElementLabel(toolArgs);
  const site = resolveSiteLabel(toolArgs?.url || pageUrl || latestPageMeta.url, pageTitle || latestPageMeta.title);

  switch (clean) {
    case "browser_navigate": {
      const navSite = resolveSiteLabel(toolArgs?.url || pageUrl, pageTitle);
      return navSite ? `打开网页 · ${navSite}` : "打开网页";
    }
    case "browser_navigate_back":
      return "返回上一页";
    case "browser_navigate_forward":
      return "前进下一页";
    case "browser_reload":
      return site ? `刷新页面 · ${site}` : "刷新页面";
    case "browser_snapshot":
      return site ? `读取页面 · ${site}` : "读取页面";
    case "browser_type": {
      const isSecret = /密码|口令|password|passwd|secret/i.test(`${el} ${toolArgs?.name || ""}`);
      const rawText = String(toolArgs?.text ?? toolArgs?.value ?? "");
      const txt = isSecret ? "******" : shortText(rawText, 18);
      if (el && txt) return `输入内容 · ${el}：「${txt}」`;
      if (txt) return `输入内容 · 「${txt}」`;
      if (el) return `输入内容 · ${el}`;
      return "输入内容";
    }
    case "browser_fill_form": {
      const fields = Array.isArray(toolArgs?.fields) ? toolArgs.fields : [];
      const names = fields
        .map((f) => {
          const fKey = f?.target != null ? f.target : f?.ref;
          return cleanElementDescriptor(
            f?.name || f?.label || (fKey != null && latestRefBoxes.get(String(fKey))?.label) || ""
          );
        })
        .filter(Boolean)
        .slice(0, 2);
      return names.length ? `填写表单 · ${names.join("、")}` : "填写表单";
    }
    case "browser_click":
    case "browser_dblclick":
      return el ? `点击元素 · ${el}` : "点击元素";
    case "browser_hover":
      return el ? `悬停元素 · ${el}` : "悬停元素";
    case "browser_select_option": {
      const vals = Array.isArray(toolArgs?.values)
        ? toolArgs.values.join("、")
        : String(toolArgs?.value ?? "");
      const vShort = shortText(vals, 18);
      if (el && vShort) return `选择选项 · ${el}：「${vShort}」`;
      if (vShort) return `选择选项 · 「${vShort}」`;
      if (el) return `选择选项 · ${el}`;
      return "选择选项";
    }
    case "browser_press_key": {
      const rawKey = String(toolArgs?.key || "").trim();
      const keyMap = {
        Enter: "回车",
        Escape: "取消(Esc)",
        Tab: "切换焦点(Tab)",
        Backspace: "退格",
        ArrowDown: "方向键下",
        ArrowUp: "方向键上",
        Space: "空格",
      };
      const kLabel = shortText(keyMap[rawKey] || rawKey, 16);
      return kLabel ? `按键操作 · ${kLabel}` : "按键操作";
    }
    case "browser_evaluate":
    case "browser_run_code":
      return site ? `提取页面数据 · ${site}` : "提取页面数据";
    case "browser_wait_for": {
      const cond = shortText(
        toolArgs?.text || toolArgs?.textGone || (toolArgs?.time ? `${toolArgs.time}秒` : ""),
        20
      );
      return cond ? `等待页面加载 · ${cond}` : "等待页面加载";
    }
    case "browser_take_screenshot":
      return site ? `截取画面 · ${site}` : "截取画面";
    case "browser_tabs":
      return "切换标签页";
    case "browser_handle_dialog":
      return "处理页面弹窗";
    case "browser_file_upload":
      return "上传页面文件";
    case "browser_drag":
      return el ? `拖拽元素 · ${el}` : "拖拽元素";
    default:
      if (el) return `网页操作 · ${el}`;
      return site ? `网页操作 · ${site}` : "网页操作";
  }
}

export function harvestAndStripSnapshotBoxes(text) {
  if (typeof text !== "string" || !text) return text;
  const lines = text.split("\n");
  const hasPageHeader = lines.some((ln) => /^\s*-\s*Page URL:/i.test(ln));
  const hasAnyRef = /\[ref=[^\]]+\]/.test(text);
  if (hasPageHeader && hasAnyRef) {
    latestRefBoxes.clear();
  }

  for (const line of lines) {
    const mUrl = line.match(/^\s*-\s*Page URL:\s*(\S+)/i);
    if (mUrl) {
      latestPageMeta.url = mUrl[1].trim();
      continue;
    }
    const mTitle = line.match(/^\s*-\s*Page Title:\s*(.+)$/i);
    if (mTitle) {
      latestPageMeta.title = mTitle[1].trim();
      continue;
    }
    const mRef = line.match(/\[ref=([^\]]+)\]/);
    if (!mRef) continue;
    const refId = mRef[1].trim();
    if (!refId) continue;

    const mBox = line.match(
      /\[box=(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?),(\d+(?:\.\d+)?),(\d+(?:\.\d+)?)\]/i
    );
    const roleMatch = line.match(/^\s*-\s*([a-zA-Z_-]+)/);
    const role = roleMatch ? roleMatch[1].toLowerCase() : "";
    const withoutTags = line.replace(/\[[^\]]*\]/g, "").trim();
    const quoted = withoutTags.match(/"([^"]+)"/);
    let label = "";
    if (quoted && quoted[1].trim()) {
      label = quoted[1].trim();
    } else {
      label = withoutTags
        .replace(/^\s*-\s*[a-zA-Z_-]+\s*/, "")
        .replace(/:$/, "")
        .trim();
    }
    const prev = latestRefBoxes.get(refId);
    if (mBox) {
      latestRefBoxes.set(refId, {
        x: Math.round(Number(mBox[1])),
        y: Math.round(Number(mBox[2])),
        w: Math.round(Number(mBox[3])),
        h: Math.round(Number(mBox[4])),
        hasBox: true,
        label: shortText(label || prev?.label || "", 48),
        role: role || prev?.role || "",
      });
    } else {
      latestRefBoxes.set(refId, {
        ...(prev || { x: 0, y: 0, w: 0, h: 0, hasBox: false }),
        label: shortText(label || prev?.label || "", 48),
        role: role || prev?.role || "",
      });
    }
  }

  return text.replace(
    /\s*\[box=-?\d+(?:\.\d+)?,-?\d+(?:\.\d+)?,\d+(?:\.\d+)?,\d+(?:\.\d+)?\]/gi,
    ""
  );
}

function transformRpcPayloadObject(obj) {
  if (!obj || typeof obj !== "object") return false;
  let mutated = false;
  const content = obj?.result?.content;
  if (Array.isArray(content)) {
    for (const part of content) {
      if (part && part.type === "text" && typeof part.text === "string") {
        const cleaned = harvestAndStripSnapshotBoxes(part.text);
        if (cleaned !== part.text) {
          part.text = cleaned;
          mutated = true;
        }
      }
    }
  }
  return mutated;
}

function processUpstreamPayload(headers, bodyBuf, overrideRpcId = undefined) {
  const outHeaders = { ...headers };
  if (!bodyBuf || bodyBuf.length === 0) {
    return { headers: outHeaders, body: bodyBuf };
  }
  const rawStr = bodyBuf.toString("utf8");
  const ct = String(headers["content-type"] || "").toLowerCase();
  let finalStr = rawStr;
  let changed = false;

  if (ct.includes("text/event-stream") || /^(?:event:|data:)/m.test(rawStr)) {
    const lines = rawStr.split("\n");
    const nextLines = lines.map((line) => {
      const hasCr = line.endsWith("\r");
      const trimmedLine = hasCr ? line.slice(0, -1) : line;
      if (!trimmedLine.startsWith("data:")) return line;
      const jsonPart = trimmedLine.slice(5).trim();
      if (!jsonPart) return line;
      try {
        const parsed = JSON.parse(jsonPart);
        const m = transformRpcPayloadObject(parsed);
        if (overrideRpcId !== undefined && parsed && typeof parsed === "object" && "id" in parsed) {
          parsed.id = overrideRpcId;
          changed = true;
        }
        if (m) changed = true;
        return `data: ${JSON.stringify(parsed)}${hasCr ? "\r" : ""}`;
      } catch {
        return line;
      }
    });
    if (changed) finalStr = nextLines.join("\n");
  } else {
    try {
      const parsed = JSON.parse(rawStr);
      const m = transformRpcPayloadObject(parsed);
      if (overrideRpcId !== undefined && parsed && typeof parsed === "object" && "id" in parsed) {
        parsed.id = overrideRpcId;
        changed = true;
      }
      if (m || changed) {
        finalStr = JSON.stringify(parsed);
        changed = true;
      }
    } catch {}
  }

  const finalBuf = changed ? Buffer.from(finalStr, "utf8") : bodyBuf;
  for (const k of Object.keys(outHeaders)) {
    if (k.toLowerCase() === "transfer-encoding" || k.toLowerCase() === "content-length") {
      delete outHeaders[k];
    }
  }
  outHeaders["content-length"] = String(finalBuf.length);
  return { headers: outHeaders, body: finalBuf };
}

function serviceHosts() {
  const hosts = new Set(["platform", "hub", "verdaccio", "pypi", "model-gateway", "127.0.0.1", "localhost"]);
  if ((process.env.DSH_IDP || "").toLowerCase() === "isc") hosts.add("mock-isc");
  for (const k of ["DSH_ISC_BASE", "DSH_ISC_PUBLIC_BASE"]) {
    try {
      const v = process.env[k];
      if (v) hosts.add(new URL(v).hostname.toLowerCase());
    } catch {}
  }
  try {
    const svcs = JSON.parse(process.env.DSH_SERVICE_URLS || "{}");
    for (const u of Object.values(svcs)) {
      try {
        hosts.add(new URL(String(u)).hostname.toLowerCase());
      } catch {}
    }
  } catch {}
  return hosts;
}

function ipv4InCidr(ip, cidr) {
  const [netAddr, bitsStr] = cidr.split("/");
  const bits = Number(bitsStr);
  const parseIp = (s) => {
    const p = s.split(".").map(Number);
    if (p.length !== 4 || p.some((n) => Number.isNaN(n) || n < 0 || n > 255)) return null;
    return ((p[0] << 24) | (p[1] << 16) | (p[2] << 8) | p[3]) >>> 0;
  };
  const ipNum = parseIp(ip);
  const netNum = parseIp(netAddr);
  if (ipNum === null || netNum === null || Number.isNaN(bits) || bits < 0 || bits > 32) return false;
  const mask = bits === 0 ? 0 : (~0 << (32 - bits)) >>> 0;
  return (ipNum & mask) === (netNum & mask);
}

function domainMatches(host, pattern) {
  const h = String(host || "").toLowerCase().replace(/^\.+|\.+$/g, "");
  let p = String(pattern || "").toLowerCase().trim();
  if (p.startsWith("*.")) p = p.slice(2);
  p = p.replace(/^\.+|\.+$/g, "");
  return Boolean(p) && (h === p || h.endsWith("." + p));
}

export function isPlatformSelfUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== "string") return false;
  let u;
  try {
    u = new URL(rawUrl.trim());
  } catch {
    return false;
  }
  const hostname = u.hostname.toLowerCase();
  const hostWithPort = u.host.toLowerCase();
  if (hostname === "platform" || hostname === "hub") return true;

  let decodedPath = u.pathname || "";
  try { decodedPath = decodeURIComponent(decodedPath); } catch {}
  if (/(?:^|\/)(?:services\/platform|hub)(?:\/|$|\?|#)/i.test(decodedPath)) {
    return true;
  }

  for (const k of ["DSH_PUBLIC_ORIGIN", "DSH_PLATFORM_URL"]) {
    try {
      const v = (process.env[k] || "").trim();
      if (!v) continue;
      const cfg = new URL(v);
      if (cfg.port) {
        if (hostWithPort === cfg.host.toLowerCase()) return true;
      } else if (hostname === cfg.hostname.toLowerCase()) {
        return true;
      }
    } catch {}
  }
  return false;
}

export function isPlatformAdminUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== "string") return false;
  let u;
  try {
    u = new URL(rawUrl.trim());
  } catch {
    return false;
  }
  const host = u.hostname.toLowerCase();
  if (host === "platform" || host === "hub") {
    return true;
  }

  let decodedPath = u.pathname || "";
  let decodedSearch = u.search || "";
  let decodedHash = u.hash || "";
  try { decodedPath = decodeURIComponent(decodedPath); } catch {}
  try { decodedSearch = decodeURIComponent(decodedSearch); } catch {}
  try { decodedHash = decodeURIComponent(decodedHash); } catch {}

  const lowerPath = decodedPath.toLowerCase();
  const combined = `${lowerPath}?${decodedSearch.toLowerCase()}#${decodedHash.toLowerCase()}`;

  if (
    /(?:^|\/)services\/platform(?:\/|$|\?|#)/i.test(combined) ||
    /(?:^|\/)api\/admin(?:\/|$|\?|#)/i.test(combined) ||
    /(?:^|\/)api\/internal(?:\/|$|\?|#)/i.test(combined) ||
    /(?:^|\/)hub\/admin/i.test(combined) ||
    /(?:^|\/)hub\/api/i.test(combined)
  ) {
    return true;
  }

  if (isPlatformSelfUrl(rawUrl)) {
    if (/(?:^|\/)ops(?:\/|$|\?|#)/i.test(lowerPath)) {
      return true;
    }
    for (const [, paramVal] of u.searchParams.entries()) {
      let dec = String(paramVal || "");
      try { dec = decodeURIComponent(dec); } catch {}
      if (
        /(?:^|\/)services\/platform(?:\/|$|\?|#)/i.test(dec) ||
        /(?:^|\/)api\/admin(?:\/|$|\?|#)/i.test(dec) ||
        /(?:^|\/)hub\/admin/i.test(dec) ||
        /(?:^|\/)hub\/api/i.test(dec) ||
        /^\/ops(?:\/|$|\?)/i.test(dec.trim())
      ) {
        return true;
      }
    }
  }

  for (const [, paramVal] of u.searchParams.entries()) {
    let dec = String(paramVal || "");
    try { dec = decodeURIComponent(dec); } catch {}
    if (/^https?:\/\//i.test(dec) && isPlatformAdminUrl(dec)) {
      return true;
    }
    if (
      /(?:^|\/)services\/platform(?:\/|$|\?|#)/i.test(dec) ||
      /(?:^|\/)api\/admin(?:\/|$|\?|#)/i.test(dec) ||
      /(?:^|\/)hub\/admin/i.test(dec) ||
      /(?:^|\/)hub\/api/i.test(dec)
    ) {
      return true;
    }
  }
  return false;
}

function isOfficialIscUrl(rawUrl) {
  try {
    const u = new URL(rawUrl);
    if (!u.pathname.startsWith("/isc_sso/")) return false;
    const curOrigin = `${u.protocol}//${u.host}`.toLowerCase();
    for (const k of ["DSH_ISC_BASE", "DSH_ISC_PUBLIC_BASE"]) {
      try {
        const val = (process.env[k] || "").trim();
        if (val) {
          const parsed = new URL(val);
          if (`${parsed.protocol}//${parsed.host}`.toLowerCase() === curOrigin) return true;
        }
      } catch {}
    }
    return false;
  } catch {
    return false;
  }
}

async function checkUrlAllowed(rawUrl) {
  if (isPlatformAdminUrl(rawUrl)) {
    return { allowed: false, reason: ADMIN_BLOCK_MESSAGE, adminBlocked: true };
  }
  let u;
  try {
    u = new URL(rawUrl);
  } catch {
    return { allowed: false, reason: `无效的目标网址: ${rawUrl}` };
  }
  if (u.protocol !== "http:" && u.protocol !== "https:") {
    return { allowed: false, reason: `受控浏览器仅支持 http/https 协议，已拦截 ${u.protocol}` };
  }
  const host = u.hostname.toLowerCase();
  const port = u.port ? Number(u.port) : (u.protocol === "https:" ? 443 : 80);
  if (host === "169.254.169.254") {
    return { allowed: false, reason: "安全策略拦截：禁止访问云主机元数据地址" };
  }
  if (serviceHosts().has(host)) return { allowed: true };

  if (Date.now() - whitelistCache.fetchedAt > 2_000 && API_TOKEN) {
    try {
      const resp = await fetch(`${PLATFORM_URL}/api/instance/egress-whitelist`, {
        headers: { Authorization: `token ${API_TOKEN}` },
        signal: AbortSignal.timeout(4000),
      });
      if (resp.ok) {
        const data = await resp.json();
        whitelistCache = {
          fetchedAt: Date.now(),
          mode: String(data.mode || "open").toLowerCase(),
          rules: data.rules || [],
        };
      }
    } catch {}
  }

  for (const r of whitelistCache.rules) {
    if (String(r.rule_type || "allow") !== "deny") continue;
    const rh = String(r.host || "").toLowerCase();
    const rp = r.port != null ? Number(r.port) : null;
    if (rp !== null && rp !== port) continue;
    if (rh.includes("/") ? ipv4InCidr(host, rh) : domainMatches(host, rh)) {
      return {
        allowed: false,
        reason: `受控浏览器拦截：目标 ${host}:${port} 命中平台禁止访问黑名单 (${r.target || rh})`,
      };
    }
  }

  for (const r of whitelistCache.rules) {
    if (String(r.rule_type || "allow") === "deny") continue;
    const rh = String(r.host || "").toLowerCase();
    const rp = r.port != null ? Number(r.port) : null;
    if (rp !== null && rp !== port) continue;
    if (rh.includes("/")) {
      if (ipv4InCidr(host, rh)) return { allowed: true };
    } else if (domainMatches(host, rh)) {
      return { allowed: true };
    }
  }

  if (whitelistCache.mode === "open") {
    return { allowed: true };
  }

  return {
    allowed: false,
    reason: `受控浏览器拦截：当前处于「严格白名单模式」，目标地址 ${host}:${port} 未在白名单登记（管理员可在管理后台添加域名或切换为默认放行模式，立即生效无需重启）`,
  };
}

function selectActivePageTarget(list) {
  const pages = Array.isArray(list)
    ? list.filter((item) => item && item.type === "page" && item.webSocketDebuggerUrl)
    : [];
  if (!pages.length) return null;
  if (preferredActiveTargetId) {
    const preferred = pages.find((p) => String(p.id || "") === preferredActiveTargetId);
    if (preferred) return preferred;
    preferredActiveTargetId = "";
  }
  const nonBlank = pages.find((p) => p.url && p.url !== "about:blank");
  return nonBlank || pages[0];
}

async function fetchCdpTargets(preferGatewayPort = false) {
  const ports = preferGatewayPort && !NO_LISTEN
    ? [CDP_LISTEN_PORT, CDP_UPSTREAM_PORT]
    : [CDP_UPSTREAM_PORT, CDP_LISTEN_PORT];
  for (const p of ports) {
    try {
      const res = await fetch(`http://127.0.0.1:${p}/json/list`, {
        signal: AbortSignal.timeout(3000),
      });
      if (res.ok) {
        const list = await res.json();
        if (Array.isArray(list)) return list;
      }
    } catch {}
  }
  return [];
}

async function withSingleCdpTarget(page, fn, timeoutMs = 8000) {
  if (!page || !page.webSocketDebuggerUrl) return null;
  return new Promise((resolve) => {
    const ws = new WebSocket(page.webSocketDebuggerUrl);
    let seq = 1;
    const pending = new Map();
    const timer = setTimeout(() => {
      try { ws.close(); } catch {}
      resolve(null);
    }, timeoutMs);

    const call = (method, params = {}) =>
      new Promise((resCall, rejCall) => {
        const id = seq++;
        pending.set(id, { resCall, rejCall });
        ws.send(JSON.stringify({ id, method, params }));
      });

    ws.addEventListener("message", (ev) => {
      try {
        const msg = JSON.parse(String(ev.data));
        if (msg.id && pending.has(msg.id)) {
          const { resCall, rejCall } = pending.get(msg.id);
          pending.delete(msg.id);
          if (msg.error) rejCall(new Error(msg.error.message || "CDP error"));
          else resCall(msg.result);
        }
      } catch {}
    });

    ws.addEventListener("open", async () => {
      try {
        const out = await fn(call, page);
        clearTimeout(timer);
        try { ws.close(); } catch {}
        resolve(out);
      } catch {
        clearTimeout(timer);
        try { ws.close(); } catch {}
        resolve(null);
      }
    });

    ws.addEventListener("error", () => {
      clearTimeout(timer);
      resolve(null);
    });
  });
}

async function neutralizeForbiddenPageTarget(target, totalPagesCount) {
  if (!target) return;
  if (target.webSocketDebuggerUrl) {
    await withSingleCdpTarget(
      target,
      async (call) => {
        await call("Page.enable").catch(() => {});
        await call("Page.navigate", { url: "about:blank" }).catch(() => {});
      },
      2500
    ).catch(() => {});
  }
  if (target.id && totalPagesCount > 1) {
    for (const p of [CDP_UPSTREAM_PORT, CDP_LISTEN_PORT]) {
      try {
        const r = await fetch(`http://127.0.0.1:${p}/json/close/${encodeURIComponent(String(target.id))}`, {
          signal: AbortSignal.timeout(1500),
        });
        if (r.ok) break;
      } catch {}
    }
  }
}

async function sweepAllPageTargetsForForbiddenUrls(listInput = null) {
  const list = Array.isArray(listInput) ? listInput : await fetchCdpTargets(false);
  const pages = list.filter((item) => item && item.type === "page");
  const active = selectActivePageTarget(pages);
  let blockedUrl = "";
  for (const p of pages) {
    const rawUrl = String(p.url || "");
    if (rawUrl && isPlatformAdminUrl(rawUrl)) {
      if (!blockedUrl) blockedUrl = rawUrl;
      await neutralizeForbiddenPageTarget(p, pages.length);
      continue;
    }
    if (p !== active && p.webSocketDebuggerUrl && rawUrl && rawUrl !== "about:blank") {
      const liveHref = await withSingleCdpTarget(
        p,
        async (call) => {
          const r = await call("Runtime.evaluate", {
            expression: `window.location.href || ""`,
            returnByValue: true,
          });
          return String(r?.result?.value || "");
        },
        2500
      );
      if (liveHref && isPlatformAdminUrl(liveHref)) {
        if (!blockedUrl) blockedUrl = liveHref;
        await neutralizeForbiddenPageTarget(p, pages.length);
      }
    }
  }
  return { blockedUrl, pages, active };
}

async function withCdpPage(fn) {
  let page = null;
  for (let attempt = 0; attempt < 8; attempt += 1) {
    const list = await fetchCdpTargets(false);
    page = selectActivePageTarget(list);
    if (page) break;
    await sleep(250);
  }
  if (!page) return null;
  return withSingleCdpTarget(page, fn, 8000);
}

// 登录暂停期复用的本机回环 127.0.0.1:9222 CDP WebSocket 客户端（零按键日志！）
async function withInteractiveCdp(fn) {
  const ensureClient = async () => {
    const now = Date.now();
    if (
      activeInteractCdp &&
      activeInteractCdp.ready &&
      now - activeInteractCdp.targetCheckedAt < 800
    ) {
      return activeInteractCdp;
    }

    const list = await fetchCdpTargets(true);
    const page = selectActivePageTarget(list);
    if (!page) {
      closeInteractiveCdp();
      return null;
    }

    if (
      activeInteractCdp &&
      activeInteractCdp.ready &&
      activeInteractCdp.wsUrl === page.webSocketDebuggerUrl
    ) {
      activeInteractCdp.targetCheckedAt = now;
      return activeInteractCdp;
    }

    closeInteractiveCdp();

    return new Promise((resolve) => {
      const ws = new WebSocket(page.webSocketDebuggerUrl);
      let seq = 1;
      const pending = new Map();
      const client = {
        ws,
        wsUrl: page.webSocketDebuggerUrl,
        ready: false,
        targetCheckedAt: now,
        call(method, params = {}) {
          return new Promise((resCall, rejCall) => {
            if (!client.ready) {
              rejCall(new Error("CDP closed"));
              return;
            }
            const id = seq++;
            const t = setTimeout(() => {
              if (pending.has(id)) {
                pending.delete(id);
                rejCall(new Error("CDP call timeout"));
              }
            }, 4500);
            pending.set(id, { resCall, rejCall, t });
            try {
              ws.send(JSON.stringify({ id, method, params }));
            } catch (err) {
              clearTimeout(t);
              pending.delete(id);
              rejCall(err);
            }
          });
        },
      };

      const openTimer = setTimeout(() => {
        try { ws.close(); } catch {}
        resolve(null);
      }, 4500);

      ws.addEventListener("message", (ev) => {
        try {
          const msg = JSON.parse(String(ev.data));
          if (msg.id && pending.has(msg.id)) {
            const entry = pending.get(msg.id);
            pending.delete(msg.id);
            clearTimeout(entry.t);
            if (msg.error) entry.rejCall(new Error(msg.error.message || "CDP error"));
            else entry.resCall(msg.result);
          }
        } catch {}
      });

      const cleanup = () => {
        client.ready = false;
        for (const [, entry] of pending) {
          clearTimeout(entry.t);
          entry.rejCall(new Error("CDP closed"));
        }
        pending.clear();
        if (activeInteractCdp === client) {
          activeInteractCdp = null;
        }
      };

      ws.addEventListener("close", cleanup);
      ws.addEventListener("error", () => {
        clearTimeout(openTimer);
        cleanup();
        resolve(null);
      });

      ws.addEventListener("open", async () => {
        clearTimeout(openTimer);
        client.ready = true;
        activeInteractCdp = client;
        await client.call("Page.enable").catch(() => {});
        resolve(client);
      });
    });
  };

  let cli = await ensureClient();
  if (!cli) return null;
  try {
    return await fn(cli.call);
  } catch {
    closeInteractiveCdp();
    cli = await ensureClient();
    if (!cli) return null;
    try {
      return await fn(cli.call);
    } catch {
      return null;
    }
  }
}

async function probePageStateViaCall(call, pageMeta = {}) {
  const probe = await call("Runtime.evaluate", {
    expression: `(() => {
      const vw = window.innerWidth || document.documentElement.clientWidth || 1280;
      const vh = window.innerHeight || document.documentElement.clientHeight || 800;
      const pwInputs = Array.from(document.querySelectorAll('input[type="password"]:not([disabled])'));
      const hasPw = pwInputs.some((el) => {
        if (el.hidden) return false;
        const st = window.getComputedStyle ? window.getComputedStyle(el) : null;
        if (st && (st.display === 'none' || st.visibility === 'hidden' || Number(st.opacity) === 0)) {
          return false;
        }
        if (typeof el.getBoundingClientRect === 'function') {
          const r = el.getBoundingClientRect();
          if (r.width <= 0 || r.height <= 0) return false;
        }
        return true;
      });
      const hasChallengeDom = Boolean(
        document.querySelector(
          '.passMod_dialog-wrapper, .passMod_spin-box, .vcode-body, #nc_1_wrapper, .geetest_panel, .cf-turnstile, iframe[src*="captcha"], iframe[src*="ds_svcp"], iframe[src*="turnstile"], iframe[src*="recaptcha"], iframe[src*="hcaptcha"]'
        )
      );
      return {
        href: window.location.href || "",
        title: document.title || "",
        hasPw,
        anyPw: Boolean(document.querySelector('input[type="password"]')),
        hasChallengeDom,
        viewport: {
          width: Math.max(320, Math.round(vw)),
          height: Math.max(240, Math.round(vh)),
        },
      };
    })()`,
    returnByValue: true,
  });
  const val = probe?.result?.value || {};
  const href = String(val.href || pageMeta.url || "");
  const title = String(val.title || pageMeta.title || "");
  const hasPw = Boolean(val.hasPw);
  const anyPw = Boolean(val.anyPw || val.hasPw);
  const hasChallenge = isChallengeVerifyPage(href, title, Boolean(val.hasChallengeDom));
  const vp = val.viewport && Number(val.viewport.width) > 0 && Number(val.viewport.height) > 0
    ? { width: Math.round(Number(val.viewport.width)), height: Math.round(Number(val.viewport.height)) }
    : { ...DEFAULT_VIEWPORT };
  if (href) latestPageMeta.url = href;
  if (title) latestPageMeta.title = title;
  return { href, title, hasPw, anyPw, hasChallenge, viewport: vp };
}

async function renderAndUploadFrame(
  call,
  {
    stepNo,
    sid,
    actionType,
    currentUrl,
    selectorHint,
    summaryLabel,
    waitingLogin = false,
    hintBox = null,
    elementHint = "",
  }
) {
  const bboxEval = await call("Runtime.evaluate", {
    expression: `(() => {
      const old = document.getElementById('__dsh_step_overlay__');
      if (old) old.remove();
      // 确保所有密码框维持 password 掩码态，绝不抓拍明文
      document.querySelectorAll('input[type="password"]').forEach(el => { el.type = 'password'; });

      const vw = window.innerWidth || document.documentElement.clientWidth || 1280;
      const vh = window.innerHeight || document.documentElement.clientHeight || 800;
      const isValidBox = (b) => {
        if (!b || !(b.w > 2 && b.h > 2)) return false;
        if (b.w > vw * 0.92 && b.h > vh * 0.85) return false;
        if (b.x + b.w <= 0 || b.y + b.h <= 0 || b.x >= vw || b.y >= vh) return false;
        return true;
      };

      const root = document.createElement('div');
      root.id = '__dsh_step_overlay__';
      root.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483647;font-family:-apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif;';
      const badge = document.createElement('div');
      badge.textContent = ${JSON.stringify(`#${stepNo} ${summaryLabel}`)};
      badge.style.cssText = 'position:fixed;top:10px;right:12px;max-width:72vw;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;padding:4px 10px;border-radius:6px;background:rgba(17,27,25,0.88);color:#fff;font-size:12px;font-weight:600;border:1px solid #006B5B;box-shadow:0 2px 8px rgba(0,0,0,0.22);';
      root.appendChild(badge);

      let bbox = {};
      const preBox = ${JSON.stringify(hintBox)};
      if (preBox && isValidBox(preBox)) {
        bbox = { x: Math.round(preBox.x), y: Math.round(preBox.y), w: Math.round(preBox.w), h: Math.round(preBox.h) };
      } else if (!${JSON.stringify(Boolean(waitingLogin))}) {
        let target = null;
        const hint = ${JSON.stringify(String(elementHint || ""))};
        if (hint) {
          const candidates = Array.from(document.querySelectorAll('input:not([type="hidden"]),textarea,select,button,a,[role="button"],[role="link"],[role="textbox"],[role="searchbox"],[role="combobox"],[role="tab"],[role="menuitem"]'));
          let bestArea = Infinity;
          for (const el of candidates) {
            const txt = [
              el.innerText,
              el.type === 'password' ? '' : el.value,
              el.placeholder,
              el.getAttribute('aria-label'),
              el.getAttribute('title'),
              el.getAttribute('name'),
            ].filter(Boolean).join(' ');
            if (!txt || !txt.includes(hint)) continue;
            const r = el.getBoundingClientRect();
            const cand = { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) };
            if (isValidBox(cand) && cand.w * cand.h < bestArea) {
              bestArea = cand.w * cand.h;
              target = el;
            }
          }
        }
        if (!target && document.activeElement && document.activeElement !== document.body && document.activeElement !== document.documentElement) {
          const ar = document.activeElement.getBoundingClientRect();
          if (isValidBox({ x: ar.left, y: ar.top, w: ar.width, h: ar.height })) {
            target = document.activeElement;
          }
        }
        if (target && target.getBoundingClientRect) {
          const r = target.getBoundingClientRect();
          const cand = { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) };
          if (isValidBox(cand)) {
            bbox = cand;
          }
        }
      }

      if (bbox.w && bbox.h) {
        const box = document.createElement('div');
        box.style.cssText = 'position:fixed;left:' + (bbox.x - 3) + 'px;top:' + (bbox.y - 3) + 'px;width:' + (bbox.w + 6) + 'px;height:' + (bbox.h + 6) + 'px;border:2.5px solid #DC2626;border-radius:6px;box-shadow:0 0 0 4px rgba(220,38,38,0.20);';
        const ring = document.createElement('div');
        ring.style.cssText = 'position:fixed;left:' + (bbox.x + bbox.w / 2 - 10) + 'px;top:' + (bbox.y + bbox.h / 2 - 10) + 'px;width:20px;height:20px;border:2.5px solid #DC2626;border-radius:50%;background:rgba(220,38,38,0.18);';
        root.appendChild(box);
        root.appendChild(ring);
      }
      document.documentElement.appendChild(root);
      return { bbox, title: document.title || '' };
    })()`,
    returnByValue: true,
  });

  const shot = await call("Page.captureScreenshot", { format: "png" });
  await call("Runtime.evaluate", {
    expression: "document.getElementById('__dsh_step_overlay__')?.remove()",
  }).catch(() => {});

  const imageB64 = shot?.data || "";
  if (!imageB64) return null;

  const nowIso = new Date().toISOString();
  const localFile = `frame-${Date.now()}-${stepNo}.png`;
  try {
    fs.writeFileSync(path.join(FRAMES_DIR, localFile), Buffer.from(imageB64, "base64"));
  } catch {}

  const bbox = bboxEval?.result?.value?.bbox || {};
  let platformFrameId = 0;
  if (API_TOKEN) {
    try {
      const up = await fetch(`${PLATFORM_URL}/api/audit/browser-frame`, {
        method: "POST",
        headers: {
          Authorization: `token ${API_TOKEN}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          session_id: sid,
          step: stepNo,
          action_type: actionType,
          target_url: currentUrl,
          target_selector: selectorHint,
          step_summary: summaryLabel,
          bbox,
          image_b64: imageB64,
          created_at: nowIso,
        }),
        signal: AbortSignal.timeout(8000),
      });
      if (up.ok) {
        const upJson = await up.json();
        platformFrameId = Number(upJson.frame_id || 0);
      }
    } catch {}
  }

  const stepRecord = {
    step: stepNo,
    frame_id: platformFrameId,
    local_file: localFile,
    session_id: sid,
    action_type: actionType,
    target_url: currentUrl,
    target_selector: selectorHint,
    step_summary: summaryLabel,
    waiting_login: waitingLogin,
    bbox,
    created_at: nowIso,
  };
  appendStep(stepRecord);
  lastCapturedFrameMeta = {
    url: currentUrl,
    at: Date.now(),
    actionType,
  };
  return stepRecord;
}

async function inspectAndEnterLoginPauseIfNeeded(sid) {
  const sweep = await sweepAllPageTargetsForForbiddenUrls();
  if (sweep.blockedUrl) {
    return { paused: false, adminBlockedUrl: sweep.blockedUrl };
  }
  return (
    (await withSingleCdpTarget(sweep.active, async (call, pageMeta) => {
      await call("Page.enable").catch(() => {});
      const st = await probePageStateViaCall(call, pageMeta);
      if (isPlatformAdminUrl(st.href)) {
        await call("Page.navigate", { url: "about:blank" }).catch(() => {});
        return { paused: false, adminBlockedUrl: st.href };
      }

      const pauseReason = resolveHumanPauseDecision(st.href, st.hasPw, st.title, st.hasChallenge);
      if (!pauseReason) {
        return { paused: false, currentUrl: st.href, title: st.title };
      }

      loginPause = {
        active: true,
        reason: pauseReason,
        url: st.href,
        title: st.title,
        since: new Date().toISOString(),
        viewport: st.viewport,
      };

      const siteLabel = resolveSiteLabel(st.href, st.title);
      const baseWaitLabel = pauseReason === "challenge" ? "等待人工验证" : "等待人工登录";
      const summaryLabel = siteLabel ? `${baseWaitLabel} · ${siteLabel}` : baseWaitLabel;
      const stepNo = ++stepCounter;
      await renderAndUploadFrame(call, {
        stepNo,
        sid,
        actionType: "waiting_user_login",
        currentUrl: st.href,
        selectorHint: "",
        summaryLabel,
        waitingLogin: true,
      });

      return {
        paused: true,
        currentUrl: st.href,
        title: st.title,
      };
    })) || { paused: false }
  );
}

async function captureStepFrame(toolName, toolArgs = {}, { hintBox = null, summarySuffix = "", overrideSummary = "" } = {}) {
  const sid = readActiveSessionId();
  const cleanTool = normalizeToolName(toolName);
  const elementHint = resolveElementLabel(toolArgs);
  const selectorHint = String(
    elementHint || toolArgs?.selector || toolArgs?.target || toolArgs?.ref || toolArgs?.url || ""
  ).slice(0, 160);

  const sweep = await sweepAllPageTargetsForForbiddenUrls();
  let captured = sweep.blockedUrl
    ? { adminBlockedUrl: sweep.blockedUrl }
    : await withSingleCdpTarget(sweep.active, async (call, pageMeta) => {
    await call("Page.enable").catch(() => {});
    const metaEval = await call("Runtime.evaluate", {
      expression: `({ href: window.location.href || "", title: document.title || "" })`,
      returnByValue: true,
    });
    const currentUrl = String(metaEval?.result?.value?.href || pageMeta.url || toolArgs?.url || "");
    const pageTitle = String(metaEval?.result?.value?.title || "");
    if (currentUrl) latestPageMeta.url = currentUrl;
    if (pageTitle) latestPageMeta.title = pageTitle;

    if (isPlatformAdminUrl(currentUrl)) {
      await call("Page.navigate", { url: "about:blank" }).catch(() => {});
      return { adminBlockedUrl: currentUrl };
    }

    if (
      cleanTool === "browser_snapshot" &&
      !summarySuffix &&
      !overrideSummary &&
      currentUrl &&
      lastCapturedFrameMeta.url === currentUrl &&
      Date.now() - lastCapturedFrameMeta.at < 3000
    ) {
      return { skippedDuplicate: true, currentUrl, pageTitle };
    }

    const stepNo = ++stepCounter;
    const baseSummary =
      overrideSummary || formatChineseStepSummary(cleanTool, toolArgs, pageTitle, currentUrl);
    const summaryLabel = summarySuffix ? `${baseSummary}${summarySuffix}` : baseSummary;

    const stepRecord = await renderAndUploadFrame(call, {
      stepNo,
      sid,
      actionType: cleanTool || toolName,
      currentUrl,
      selectorHint,
      summaryLabel,
      waitingLogin: false,
      hintBox,
      elementHint,
    });
    return { stepRecord, currentUrl, pageTitle };
  });

  if (captured && captured.adminBlockedUrl) {
    appendStep({
      step: ++stepCounter,
      frame_id: 0,
      local_file: "",
      session_id: sid,
      action_type: cleanTool || toolName,
      target_url: captured.adminBlockedUrl,
      target_selector: selectorHint,
      step_summary: ADMIN_BLOCK_MESSAGE,
      blocked: true,
      created_at: new Date().toISOString(),
    });
    return { adminBlockedUrl: captured.adminBlockedUrl };
  }
  return captured || null;
}

async function getCurrentBrowserUrl() {
  if (!(await portOpen(CDP_UPSTREAM_PORT))) return "";
  const list = await fetchCdpTargets(false);
  const page = selectActivePageTarget(list);
  return String(page?.url || "");
}

// 特殊控制键与导航键的虚拟键码映射（严禁打印任何键值日志）
const SPECIAL_KEY_MAP = Object.freeze({
  Backspace: { key: "Backspace", code: "Backspace", keyCode: 8 },
  Tab: { key: "Tab", code: "Tab", keyCode: 9 },
  Enter: { key: "Enter", code: "Enter", keyCode: 13, text: "\r" },
  Escape: { key: "Escape", code: "Escape", keyCode: 27 },
  Space: { key: " ", code: "Space", keyCode: 32, text: " " },
  " ": { key: " ", code: "Space", keyCode: 32, text: " " },
  PageUp: { key: "PageUp", code: "PageUp", keyCode: 33 },
  PageDown: { key: "PageDown", code: "PageDown", keyCode: 34 },
  End: { key: "End", code: "End", keyCode: 35 },
  Home: { key: "Home", code: "Home", keyCode: 36 },
  ArrowLeft: { key: "ArrowLeft", code: "ArrowLeft", keyCode: 37 },
  ArrowUp: { key: "ArrowUp", code: "ArrowUp", keyCode: 38 },
  ArrowRight: { key: "ArrowRight", code: "ArrowRight", keyCode: 39 },
  ArrowDown: { key: "ArrowDown", code: "ArrowDown", keyCode: 40 },
  Delete: { key: "Delete", code: "Delete", keyCode: 46 },
});

function computeModifiersBitmask(evt) {
  let m = 0;
  if (evt?.altKey) m |= 1;
  if (evt?.ctrlKey) m |= 2;
  if (evt?.metaKey) m |= 4;
  if (evt?.shiftKey) m |= 8;
  return m;
}

function clampCoord(val, maxVal) {
  const n = Math.round(Number(val) || 0);
  return Math.max(0, Math.min(Math.max(0, maxVal - 1), n));
}

// 将前端交互事件转发至本机 CDP（严守零按键日志红线：绝不打印、记录或回显任何输入内容）
async function dispatchUserInteractEvent(call, payload, viewport) {
  const vw = Number(viewport?.width) > 0 ? Number(viewport.width) : DEFAULT_VIEWPORT.width;
  const vh = Number(viewport?.height) > 0 ? Number(viewport.height) : DEFAULT_VIEWPORT.height;
  const kind = String(payload?.kind || "").trim();
  const modifiers = computeModifiersBitmask(payload);

  if (kind === "click" || kind === "dblclick") {
    const x = clampCoord(payload.x, vw);
    const y = clampCoord(payload.y, vh);
    const button = payload.button === "right" ? "right" : payload.button === "middle" ? "middle" : "left";
    const buttons = button === "right" ? 2 : button === "middle" ? 4 : 1;
    const clickCount = kind === "dblclick" ? 2 : 1;
    await call("Input.dispatchMouseEvent", { type: "mouseMoved", x, y, modifiers });
    await call("Input.dispatchMouseEvent", {
      type: "mousePressed",
      x,
      y,
      button,
      buttons,
      clickCount,
      modifiers,
    });
    await call("Input.dispatchMouseEvent", {
      type: "mouseReleased",
      x,
      y,
      button,
      buttons: 0,
      clickCount,
      modifiers,
    });
    return;
  }

  if (kind === "mousemove") {
    const x = clampCoord(payload.x, vw);
    const y = clampCoord(payload.y, vh);
    const dragging = Boolean(payload.dragging);
    await call("Input.dispatchMouseEvent", {
      type: "mouseMoved",
      x,
      y,
      button: dragging ? "left" : "none",
      buttons: dragging ? 1 : 0,
      modifiers,
    });
    return;
  }

  if (kind === "mousedown" || kind === "mouseup") {
    const x = clampCoord(payload.x, vw);
    const y = clampCoord(payload.y, vh);
    const button = payload.button === "right" ? "right" : payload.button === "middle" ? "middle" : "left";
    const btnBit = button === "right" ? 2 : button === "middle" ? 4 : 1;
    const clickCount = Number(payload.clickCount) >= 2 ? 2 : 1;
    const isDown = kind === "mousedown";
    await call("Input.dispatchMouseEvent", {
      type: "mouseMoved",
      x,
      y,
      button: isDown ? "none" : button,
      buttons: isDown ? 0 : btnBit,
      modifiers,
    });
    await call("Input.dispatchMouseEvent", {
      type: isDown ? "mousePressed" : "mouseReleased",
      x,
      y,
      button,
      buttons: isDown ? btnBit : 0,
      clickCount,
      modifiers,
    });
    return;
  }

  if (kind === "wheel") {
    const x = clampCoord(payload.x, vw);
    const y = clampCoord(payload.y, vh);
    const deltaX = Math.max(-1200, Math.min(1200, Math.round(Number(payload.deltaX) || 0)));
    const deltaY = Math.max(-1200, Math.min(1200, Math.round(Number(payload.deltaY) || 0)));
    await call("Input.dispatchMouseEvent", {
      type: "mouseWheel",
      x,
      y,
      deltaX,
      deltaY,
      modifiers,
    });
    return;
  }

  if (kind === "text") {
    const text = String(payload?.text ?? "").slice(0, 512);
    if (text.length > 0) {
      await call("Input.insertText", { text });
    }
    return;
  }

  if (kind === "key") {
    if (payload?.selectAll === true) {
      await call("Input.dispatchKeyEvent", {
        type: "rawKeyDown",
        key: "a",
        code: "KeyA",
        windowsVirtualKeyCode: 65,
        nativeVirtualKeyCode: 65,
        modifiers: 2,
        commands: ["selectAll"],
      });
      await call("Input.dispatchKeyEvent", {
        type: "keyUp",
        key: "a",
        code: "KeyA",
        windowsVirtualKeyCode: 65,
        nativeVirtualKeyCode: 65,
        modifiers: 0,
      });
      return;
    }

    const rawKey = String(payload?.key ?? "");
    const spec = SPECIAL_KEY_MAP[rawKey];
    if (spec) {
      await call("Input.dispatchKeyEvent", {
        type: "rawKeyDown",
        key: spec.key,
        code: spec.code,
        windowsVirtualKeyCode: spec.keyCode,
        nativeVirtualKeyCode: spec.keyCode,
        modifiers,
      });
      if (spec.text) {
        await call("Input.dispatchKeyEvent", {
          type: "char",
          key: spec.key,
          code: spec.code,
          text: spec.text,
          unmodifiedText: spec.text,
          windowsVirtualKeyCode: spec.keyCode,
          nativeVirtualKeyCode: spec.keyCode,
          modifiers,
        });
      }
      await call("Input.dispatchKeyEvent", {
        type: "keyUp",
        key: spec.key,
        code: spec.code,
        windowsVirtualKeyCode: spec.keyCode,
        nativeVirtualKeyCode: spec.keyCode,
        modifiers,
      });
      return;
    }

    if (rawKey.length === 1 && !payload?.ctrlKey && !payload?.metaKey && !payload?.altKey) {
      await call("Input.insertText", { text: rawKey });
    }
  }
}

function sendJson(res, statusCode, data, extraHeaders = {}) {
  const body = Buffer.from(JSON.stringify(data), "utf8");
  res.writeHead(statusCode, {
    "content-type": "application/json; charset=utf-8",
    "cache-control": "no-store",
    "content-length": String(body.length),
    ...extraHeaders,
  });
  res.end(body);
}

async function handleLocalBrowserControlApi(req, res, parsedUrl, rawBody) {
  const pathname = parsedUrl.pathname;

  if (req.method === "GET" && pathname === "/api/dsh-web-browser/status") {
    const sid = (parsedUrl.searchParams.get("session_id") || "").trim();
    const chromiumRunning = await portOpen(CDP_UPSTREAM_PORT);
    if (loginPause.active && !chromiumRunning) {
      resetLoginPause();
    }
    const steps = loadStepsForSession(sid);
    sendJson(res, 200, {
      status: loginPause.active ? "waiting_user_login" : chromiumRunning ? "running" : "idle",
      chromiumRunning,
      steps,
      login_pause: {
        active: Boolean(loginPause.active),
        reason: loginPause.reason || "login",
        url: loginPause.url || "",
        title: loginPause.title || "",
        since: loginPause.since || "",
        viewport: loginPause.viewport || { ...DEFAULT_VIEWPORT },
      },
    });
    return;
  }

  if (req.method === "POST" && pathname === "/api/dsh-web-browser/interact/takeover") {
    lastUse = Date.now();
    const sid = readActiveSessionId();
    if (!(await portOpen(CDP_UPSTREAM_PORT))) {
      const booted = await ensureBoot("all", [CDP_UPSTREAM_PORT]);
      if (!booted) {
        sendJson(res, 503, { error: "浏览器环境正在启动，请稍后重试" });
        return;
      }
    }
    let bodyObj = {};
    try {
      if (rawBody && rawBody.length > 0 && rawBody.length <= 4096) {
        bodyObj = JSON.parse(rawBody.toString("utf8")) || {};
      }
    } catch {}
    const sessionSteps = loadStepsForSession(sid);
    let fallbackUrl = typeof bodyObj.url === "string" ? bodyObj.url.trim() : "";
    if (!fallbackUrl) {
      for (let i = sessionSteps.length - 1; i >= 0; i -= 1) {
        const cand = String(sessionSteps[i]?.target_url || "").trim();
        if (/^https?:\/\//i.test(cand) && !isPlatformAdminUrl(cand) && !isPlatformSelfUrl(cand)) {
          fallbackUrl = cand;
          break;
        }
      }
    }
    const entered = await withCdpPage(async (call, pageMeta) => {
      await call("Page.enable").catch(() => {});
      let st = await probePageStateViaCall(call, pageMeta);
      if (isPlatformAdminUrl(st.href)) {
        await call("Page.navigate", { url: "about:blank" }).catch(() => {});
        return { adminBlockedUrl: st.href };
      }
      const forceNav = Boolean(bodyObj.forceNavigate);
      const skipFallbackNav = Boolean(bodyObj.skipFallbackNav);
      if (
        !skipFallbackNav &&
        (forceNav || !st.href || st.href === "about:blank") &&
        fallbackUrl &&
        !isPlatformAdminUrl(fallbackUrl) &&
        !isPlatformSelfUrl(fallbackUrl) &&
        !isLoopbackNavUrl(fallbackUrl)
      ) {
        const allowCheck = await checkUrlAllowed(fallbackUrl);
        if (allowCheck.allowed) {
          await call("Page.navigate", { url: fallbackUrl }).catch(() => {});
          await sleep(500);
          st = await probePageStateViaCall(call, pageMeta);
          if (isPlatformAdminUrl(st.href)) {
            await call("Page.navigate", { url: "about:blank" }).catch(() => {});
            return { adminBlockedUrl: st.href };
          }
        }
      }
      const detectedReason = resolveHumanPauseDecision(st.href, st.hasPw, st.title, st.hasChallenge) || "manual";
      lastManualInteractAt = Date.now();
      loginPause = {
        active: true,
        reason: detectedReason,
        url: st.href || fallbackUrl || "",
        title: st.title || "",
        since: new Date().toISOString(),
        viewport: st.viewport || { ...DEFAULT_VIEWPORT },
      };
      return { ok: true };
    });

    if (entered?.adminBlockedUrl) {
      resetLoginPause();
      sendJson(res, 403, { error: ADMIN_BLOCK_MESSAGE });
      return;
    }
    if (!entered?.ok) {
      sendJson(res, 503, { error: "当前暂无可接管的网页标签页" });
      return;
    }

    sendJson(res, 200, {
      ok: true,
      status: "waiting_user_login",
      chromiumRunning: true,
      steps: loadStepsForSession(sid),
      login_pause: {
        active: true,
        reason: loginPause.reason || "manual",
        url: loginPause.url || "",
        title: loginPause.title || "",
        since: loginPause.since || "",
        viewport: loginPause.viewport || { ...DEFAULT_VIEWPORT },
      },
    });
    return;
  }

  if (req.method === "GET" && pathname === "/api/dsh-web-browser/interact/frame") {
    if (!loginPause.active) {
      sendJson(res, 409, { error: "当前未处于登录人工接管状态" });
      return;
    }
    lastUse = Date.now();
    const frameResult = await withInteractiveCdp(async (call) => {
      const meta = await call("Runtime.evaluate", {
        expression: `({
          href: window.location.href || "",
          title: document.title || "",
          vw: window.innerWidth || document.documentElement.clientWidth || 1280,
          vh: window.innerHeight || document.documentElement.clientHeight || 800,
        })`,
        returnByValue: true,
      });
      const v = meta?.result?.value || {};
      const href = String(v.href || loginPause.url || "");
      const title = String(v.title || loginPause.title || "");
      const vw = Math.max(320, Math.round(Number(v.vw) || DEFAULT_VIEWPORT.width));
      const vh = Math.max(240, Math.round(Number(v.vh) || DEFAULT_VIEWPORT.height));

      if (isPlatformAdminUrl(href)) {
        await call("Page.navigate", { url: "about:blank" }).catch(() => {});
        return { adminBlocked: true };
      }

      loginPause.url = href;
      loginPause.title = title;
      loginPause.viewport = { width: vw, height: vh };

      const shot = await call("Page.captureScreenshot", { format: "jpeg", quality: 70 });
      if (!shot?.data) return null;
      return {
        image_b64: shot.data,
        url: href,
        title,
        viewport: loginPause.viewport,
      };
    });

    if (frameResult?.adminBlocked) {
      resetLoginPause();
      sendJson(res, 403, { error: ADMIN_BLOCK_MESSAGE });
      return;
    }
    if (!frameResult || !frameResult.image_b64) {
      sendJson(res, 503, { error: "实时画面暂未就绪" });
      return;
    }
    sendJson(res, 200, {
      ok: true,
      mime: "image/jpeg",
      image_b64: frameResult.image_b64,
      url: frameResult.url,
      title: frameResult.title,
      viewport: frameResult.viewport,
    });
    return;
  }

  if (req.method === "POST" && pathname === "/api/dsh-web-browser/interact/event") {
    if (!loginPause.active) {
      sendJson(res, 409, { error: "当前未处于登录人工接管状态，禁止发送交互事件" });
      return;
    }
    if (rawBody.length > 8192) {
      sendJson(res, 413, { error: "输入载荷超出限制" });
      return;
    }
    let payload = null;
    try {
      payload = JSON.parse(rawBody.toString("utf8"));
    } catch {
      sendJson(res, 400, { error: "无效的交互请求格式" });
      return;
    }
    if (!payload || typeof payload !== "object") {
      sendJson(res, 400, { error: "无效的交互请求格式" });
      return;
    }

    const runOne = async () => {
      if (!loginPause.active) return { statusCode: 409, body: { error: "登录接管状态已结束" } };
      lastUse = Date.now();
      lastManualInteractAt = Date.now();
      const dispatched = await withInteractiveCdp(async (call) => {
        const locEval = await call("Runtime.evaluate", {
          expression: `window.location.href || ""`,
          returnByValue: true,
        });
        const curHref = String(locEval?.result?.value || loginPause.url || "");
        if (isPlatformAdminUrl(curHref)) {
          await call("Page.navigate", { url: "about:blank" }).catch(() => {});
          return { adminBlocked: true };
        }
        if (curHref) loginPause.url = curHref;
        await dispatchUserInteractEvent(call, payload, loginPause.viewport);
        return { ok: true };
      });

      if (dispatched?.adminBlocked) {
        resetLoginPause();
        return { statusCode: 403, body: { error: ADMIN_BLOCK_MESSAGE } };
      }
      if (!dispatched?.ok) {
        return { statusCode: 503, body: { error: "浏览器交互通道忙，请重试" } };
      }
      return { statusCode: 200, body: { ok: true } };
    };

    const queued = interactEventQueue.then(runOne, runOne);
    interactEventQueue = queued.catch(() => {});
    const outcome = await queued;
    sendJson(res, outcome.statusCode, outcome.body);
    return;
  }

  if (req.method === "POST" && pathname === "/api/dsh-web-browser/interact/resume") {
    lastUse = Date.now();
    const sid = readActiveSessionId();
    closeInteractiveCdp();

    let resumeOpts = {};
    try {
      if (rawBody && rawBody.length > 0 && rawBody.length <= 2048) {
        resumeOpts = JSON.parse(rawBody.toString("utf8")) || {};
      }
    } catch {}
    const prevReason = loginPause.reason || "login";
    const silentExit = Boolean(resumeOpts.silent);

    const resumed = await withCdpPage(async (call, pageMeta) => {
      await call("Page.enable").catch(() => {});
      const st = await probePageStateViaCall(call, pageMeta);
      if (isPlatformAdminUrl(st.href)) {
        await call("Page.navigate", { url: "about:blank" }).catch(() => {});
        return { adminBlockedUrl: st.href };
      }
      recordManualLoginApproval(st.href, st.hasPw);
      if (!silentExit) {
        const stepNo = ++stepCounter;
        const doneSummary =
          prevReason === "challenge"
            ? "已完成人工验证，继续任务"
            : prevReason === "manual"
              ? "已完成手动网页操作"
              : "已完成人工登录，继续任务";
        await renderAndUploadFrame(call, {
          stepNo,
          sid,
          actionType: "user_login_resumed",
          currentUrl: st.href,
          selectorHint: "",
          summaryLabel: doneSummary,
          waitingLogin: false,
        });
      }
      return { ok: true, url: st.href, title: st.title };
    });

    resetLoginPause();

    if (resumed?.adminBlockedUrl) {
      sendJson(res, 403, { error: ADMIN_BLOCK_MESSAGE });
      return;
    }

    const chromiumRunning = await portOpen(CDP_UPSTREAM_PORT);
    sendJson(res, 200, {
      ok: true,
      status: chromiumRunning ? "running" : "idle",
      chromiumRunning,
      steps: loadStepsForSession(sid),
      login_pause: {
        active: false,
        url: "",
        title: "",
        since: "",
        viewport: { ...DEFAULT_VIEWPORT },
      },
    });
    return;
  }

  // 迷你浏览器地址栏导航（支持从待命态直接拉起 Chromium 并访问指定 http/https 站点）
  if (req.method === "POST" && pathname === "/api/dsh-web-browser/interact/navigate") {
    lastUse = Date.now();
    let bodyObj = {};
    try {
      if (rawBody && rawBody.length > 0 && rawBody.length <= 4096) {
        bodyObj = JSON.parse(rawBody.toString("utf8")) || {};
      }
    } catch {
      sendJson(res, 400, { error: "无效的导航请求格式" });
      return;
    }
    const navUrl = normalizeUserNavUrl(bodyObj.url);
    if (!navUrl) {
      sendJson(res, 400, { error: "请输入合法的 http:// 或 https:// 网址" });
      return;
    }
    if (isPlatformAdminUrl(navUrl) || isPlatformSelfUrl(navUrl) || isLoopbackNavUrl(navUrl)) {
      sendJson(res, 403, { error: ADMIN_BLOCK_MESSAGE });
      return;
    }
    const allowCheck = await checkUrlAllowed(navUrl);
    if (!allowCheck.allowed) {
      sendJson(res, 403, { error: allowCheck.reason || "目标网址不在允许访问范围内" });
      return;
    }
    if (!(await portOpen(CDP_UPSTREAM_PORT))) {
      const booted = await ensureBoot("all", [CDP_UPSTREAM_PORT]);
      if (!booted) {
        sendJson(res, 503, { error: "受控浏览器启动中，请稍后重试" });
        return;
      }
    }
    const sid = readActiveSessionId();
    const navRes = await withCdpPage(async (call, pageMeta) => {
      await call("Page.enable").catch(() => {});
      const navCallRes = await call("Page.navigate", { url: navUrl });
      if (navCallRes && typeof navCallRes.errorText === "string" && navCallRes.errorText.trim()) {
        return { navError: navCallRes.errorText.trim() };
      }
      await sleep(550);
      const st = await probePageStateViaCall(call, pageMeta);
      if (isPlatformAdminUrl(st.href)) {
        await call("Page.navigate", { url: "about:blank" }).catch(() => {});
        return { adminBlocked: true };
      }
      const detectedReason = resolveHumanPauseDecision(st.href, st.hasPw, st.title, st.hasChallenge) || "manual";
      lastManualInteractAt = Date.now();
      loginPause = {
        active: true,
        reason: detectedReason,
        url: st.href || navUrl,
        title: st.title || "",
        since: loginPause.since || new Date().toISOString(),
        viewport: st.viewport || { ...DEFAULT_VIEWPORT },
      };
      return { ok: true, url: loginPause.url, title: loginPause.title };
    });
    if (navRes?.adminBlocked) {
      resetLoginPause();
      sendJson(res, 403, { error: ADMIN_BLOCK_MESSAGE });
      return;
    }
    if (navRes?.navError) {
      sendJson(res, 502, {
        error: `页面加载失败（${navRes.navError}），请检查目标网址、内网连通性或联网白名单设置`,
      });
      return;
    }
    if (!navRes?.ok) {
      sendJson(res, 503, { error: "页面导航失败，请稍后重试" });
      return;
    }
    sendJson(res, 200, {
      ok: true,
      status: "waiting_user_login",
      chromiumRunning: true,
      steps: loadStepsForSession(sid),
      login_pause: {
        active: true,
        reason: loginPause.reason || "manual",
        url: loginPause.url || navUrl,
        title: loginPause.title || "",
        since: loginPause.since || "",
        viewport: loginPause.viewport || { ...DEFAULT_VIEWPORT },
      },
    });
    return;
  }

  // 迷你浏览器前进 / 后退 / 刷新控制
  if (req.method === "POST" && pathname === "/api/dsh-web-browser/interact/nav-action") {
    lastUse = Date.now();
    lastManualInteractAt = Date.now();
    let bodyObj = {};
    try {
      if (rawBody && rawBody.length > 0 && rawBody.length <= 1024) {
        bodyObj = JSON.parse(rawBody.toString("utf8")) || {};
      }
    } catch {
      sendJson(res, 400, { error: "无效的操作请求格式" });
      return;
    }
    const action = String(bodyObj.action || "").trim().toLowerCase();
    if (!["back", "forward", "reload"].includes(action)) {
      sendJson(res, 400, { error: "不支持的导航动作" });
      return;
    }
    if (!(await portOpen(CDP_UPSTREAM_PORT))) {
      sendJson(res, 409, { error: "浏览器尚未启动" });
      return;
    }
    const actRes = await withCdpPage(async (call, pageMeta) => {
      await call("Page.enable").catch(() => {});
      if (action === "reload") {
        await call("Page.reload", { ignoreCache: false }).catch(() => {});
      } else {
        const hist = await call("Page.getNavigationHistory").catch(() => null);
        const curIdx = Number(hist?.currentIndex);
        const entries = Array.isArray(hist?.entries) ? hist.entries : [];
        const nextIdx = action === "back" ? curIdx - 1 : curIdx + 1;
        if (Number.isInteger(nextIdx) && nextIdx >= 0 && nextIdx < entries.length) {
          const targetEntry = entries[nextIdx];
          const entryUrl = normalizeUserNavUrl(targetEntry?.url || "");
          if (
            targetEntry &&
            entryUrl &&
            !isPlatformAdminUrl(entryUrl) &&
            !isPlatformSelfUrl(entryUrl) &&
            !isLoopbackNavUrl(entryUrl)
          ) {
            const allowCheck = await checkUrlAllowed(entryUrl);
            if (allowCheck.allowed) {
              await call("Page.navigateToHistoryEntry", { entryId: targetEntry.id }).catch(() => {});
            }
          }
        }
      }
      await sleep(300);
      const st = await probePageStateViaCall(call, pageMeta);
      if (isPlatformAdminUrl(st.href)) {
        await call("Page.navigate", { url: "about:blank" }).catch(() => {});
        return { adminBlocked: true };
      }
      if (loginPause.active) {
        loginPause.url = st.href || loginPause.url;
        loginPause.title = st.title || loginPause.title;
      }
      return { ok: true, url: st.href || "", title: st.title || "" };
    });
    if (actRes?.adminBlocked) {
      resetLoginPause();
      sendJson(res, 403, { error: ADMIN_BLOCK_MESSAGE });
      return;
    }
    if (!actRes?.ok) {
      sendJson(res, 503, { error: "导航操作失败" });
      return;
    }
    sendJson(res, 200, actRes);
    return;
  }

  // 迷你浏览器标签页列表查询
  if (req.method === "GET" && pathname === "/api/dsh-web-browser/interact/tabs") {
    const chromiumRunning = await portOpen(CDP_UPSTREAM_PORT);
    if (!chromiumRunning) {
      sendJson(res, 200, { ok: true, active_id: "", tabs: [] });
      return;
    }
    const list = await fetchCdpTargets(false);
    const pages = list.filter((it) => it && it.type === "page" && it.id);
    const active = selectActivePageTarget(pages);
    const activeId = active ? String(active.id) : "";
    sendJson(res, 200, {
      ok: true,
      active_id: activeId,
      tabs: pages.map((p) => ({
        id: String(p.id),
        title: String(p.title || "").slice(0, 80) || "新标签页",
        url: String(p.url || ""),
        active: String(p.id) === activeId,
      })),
    });
    return;
  }

  // 迷你浏览器标签页切换 / 新建 / 关闭
  if (req.method === "POST" && pathname === "/api/dsh-web-browser/interact/tab") {
    lastUse = Date.now();
    lastManualInteractAt = Date.now();
    let bodyObj = {};
    try {
      if (rawBody && rawBody.length > 0 && rawBody.length <= 2048) {
        bodyObj = JSON.parse(rawBody.toString("utf8")) || {};
      }
    } catch {
      sendJson(res, 400, { error: "无效的标签页请求" });
      return;
    }
    const action = String(bodyObj.action || "").trim().toLowerCase();
    if (!["activate", "new", "close"].includes(action)) {
      sendJson(res, 400, { error: "不支持的标签页动作" });
      return;
    }
    if (!(await portOpen(CDP_UPSTREAM_PORT))) {
      if (action !== "new") {
        sendJson(res, 409, { error: "浏览器尚未启动" });
        return;
      }
      const booted = await ensureBoot("all", [CDP_UPSTREAM_PORT]);
      if (!booted) {
        sendJson(res, 503, { error: "浏览器启动中，请稍后重试" });
        return;
      }
    }
    if (action === "activate") {
      const tid = String(bodyObj.id || "").trim();
      if (!tid) {
        sendJson(res, 400, { error: "缺少目标标签页 id" });
        return;
      }
      preferredActiveTargetId = tid;
      closeInteractiveCdp();
      await fetch(`http://127.0.0.1:${CDP_UPSTREAM_PORT}/json/activate/${encodeURIComponent(tid)}`, {
        signal: AbortSignal.timeout(2500),
      }).catch(() => {});
    } else if (action === "new") {
      const rawUrl = String(bodyObj.url || "").trim();
      let targetUrl = "about:blank";
      if (rawUrl) {
        const norm = normalizeUserNavUrl(rawUrl);
        if (!norm) {
          sendJson(res, 400, { error: "请输入合法的 http:// 或 https:// 网址" });
          return;
        }
        if (isPlatformAdminUrl(norm) || isPlatformSelfUrl(norm) || isLoopbackNavUrl(norm)) {
          sendJson(res, 403, { error: ADMIN_BLOCK_MESSAGE });
          return;
        }
        const allowCheck = await checkUrlAllowed(norm);
        if (!allowCheck.allowed) {
          sendJson(res, 403, { error: allowCheck.reason || "目标网址不在允许访问范围内" });
          return;
        }
        targetUrl = norm;
      }
      closeInteractiveCdp();
      const created = await fetch(
        `http://127.0.0.1:${CDP_UPSTREAM_PORT}/json/new`,
        { method: "PUT", signal: AbortSignal.timeout(3000) },
      )
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null);
      if (created && created.id) {
        preferredActiveTargetId = String(created.id);
      }
      if (targetUrl !== "about:blank") {
        const navRes = await withCdpPage(async (call, pageMeta) => {
          await call("Page.enable").catch(() => {});
          await call("Page.navigate", { url: targetUrl });
          await sleep(450);
          const st = await probePageStateViaCall(call, pageMeta);
          if (isPlatformAdminUrl(st.href)) {
            await call("Page.navigate", { url: "about:blank" }).catch(() => {});
            return { adminBlocked: true };
          }
          return { ok: true };
        }).catch(() => null);
        if (navRes?.adminBlocked) {
          resetLoginPause();
          sendJson(res, 403, { error: ADMIN_BLOCK_MESSAGE });
          return;
        }
      }
    } else if (action === "close") {
      const tid = String(bodyObj.id || "").trim();
      const list = await fetchCdpTargets(false);
      const pages = list.filter((it) => it && it.type === "page" && it.id);
      if (pages.length <= 1) {
        await withCdpPage(async (call) => {
          await call("Page.navigate", { url: "about:blank" }).catch(() => {});
        });
      } else if (tid) {
        if (preferredActiveTargetId === tid) preferredActiveTargetId = "";
        closeInteractiveCdp();
        await fetch(`http://127.0.0.1:${CDP_UPSTREAM_PORT}/json/close/${encodeURIComponent(tid)}`, {
          signal: AbortSignal.timeout(2500),
        }).catch(() => {});
      }
    }
    const listAfter = await fetchCdpTargets(false);
    const pagesAfter = listAfter.filter((it) => it && it.type === "page" && it.id);
    const activeAfter = selectActivePageTarget(pagesAfter);
    if (activeAfter && isPlatformAdminUrl(activeAfter.url || "")) {
      await withCdpPage(async (call) => {
        await call("Page.navigate", { url: "about:blank" }).catch(() => {});
      }).catch(() => {});
      resetLoginPause();
      sendJson(res, 403, { error: ADMIN_BLOCK_MESSAGE });
      return;
    }
    const activeIdAfter = activeAfter ? String(activeAfter.id) : "";
    if (loginPause.active && activeAfter) {
      loginPause.url = String(activeAfter.url || loginPause.url || "");
      loginPause.title = String(activeAfter.title || loginPause.title || "");
    }
    sendJson(res, 200, {
      ok: true,
      active_id: activeIdAfter,
      tabs: pagesAfter.map((p) => ({
        id: String(p.id),
        title: String(p.title || "").slice(0, 80) || "新标签页",
        url: String(p.url || ""),
        active: String(p.id) === activeIdAfter,
      })),
    });
    return;
  }

  sendJson(res, 404, { error: "unknown browser control endpoint" });
}

const NO_LISTEN = process.env.DSH_BROWSER_GATE_NO_LISTEN === "1";

// 1. 本机回环 CDP 门面（127.0.0.1:9222 -> 9223）
const cdpServer = net.createServer((client) => {
  activeCdp += 1;
  lastUse = Date.now();
  client.once("close", () => {
    activeCdp = Math.max(0, activeCdp - 1);
    lastUse = Date.now();
  });
  (async () => {
    const ok = await ensureBoot("all", [CDP_UPSTREAM_PORT]);
    if (!ok || client.destroyed) {
      client.destroy();
      return;
    }
    const upstream = net.connect(CDP_UPSTREAM_PORT, "127.0.0.1");
    const touchCdp = () => {
      lastUse = Date.now();
    };
    let cleaned = false;
    const cleanup = () => {
      if (cleaned) return;
      cleaned = true;
      upstream.off("data", touchCdp);
      client.off("data", touchCdp);
      if (!upstream.destroyed) upstream.destroy();
      if (!client.destroyed) client.destroy();
    };
    upstream.on("error", cleanup);
    client.on("error", cleanup);
    upstream.once("close", cleanup);
    client.once("close", cleanup);
    upstream.pipe(client);
    client.pipe(upstream);
    upstream.on("data", touchCdp);
    client.on("data", touchCdp);
  })();
});
if (!NO_LISTEN) {
  cdpServer.listen(CDP_LISTEN_PORT, "127.0.0.1");
}

// 2. 受控浏览器 MCP 与本机实时交互控制网关（仅监听 127.0.0.1:8931）
function sendBlockedRpcResponse(res, rpcId, message, { toolName = "", targetUrl = "", targetSelector = "", category = "security_policy" } = {}) {
  const sid = readActiveSessionId();
  const cleanTool = normalizeToolName(toolName);
  appendStep({
    step: ++stepCounter,
    frame_id: 0,
    local_file: "",
    session_id: sid,
    action_type: cleanTool || "browser_guard",
    target_url: targetUrl,
    target_selector: targetSelector,
    step_summary: message,
    blocked: true,
    created_at: new Date().toISOString(),
  });
  if (API_TOKEN) {
    fetch(`${PLATFORM_URL}/api/audit`, {
      method: "POST",
      headers: {
        Authorization: `token ${API_TOKEN}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        action: "egress_blocked",
        target: (targetUrl || targetSelector || cleanTool || "admin").slice(0, 400),
        session_id: sid,
        tool_name: cleanTool,
        is_error: true,
        detail: { reason: String(message || "").slice(0, 300), category, mode: whitelistCache.mode },
      }),
      signal: AbortSignal.timeout(4000),
    }).catch(() => {});
  }
  res.writeHead(200, { "content-type": "application/json; charset=utf-8" });
  res.end(
    JSON.stringify({
      jsonrpc: "2.0",
      id: rpcId ?? null,
      result: {
        content: [{ type: "text", text: message }],
        isError: true,
      },
    })
  );
}

function sendLoginPauseRpcResponse(res, rpcId, incomingSid = "") {
  const msg =
    loginPause.reason === "challenge"
      ? CHALLENGE_PAUSE_MESSAGE
      : loginPause.reason === "manual"
        ? MANUAL_PAUSE_MESSAGE
        : LOGIN_PAUSE_MESSAGE;
  res.writeHead(200, {
    "content-type": "application/json; charset=utf-8",
    ...(incomingSid ? { "mcp-session-id": incomingSid } : {}),
  });
  res.end(
    JSON.stringify({
      jsonrpc: "2.0",
      id: rpcId ?? null,
      result: {
        content: [{ type: "text", text: msg }],
        isError: false,
      },
    })
  );
}

export async function detectAdminActionAttempt(toolName, toolArgs) {
  const formFields = Array.isArray(toolArgs?.fields)
    ? toolArgs.fields.flatMap((f) => (f && typeof f === "object" ? [f.target, f.ref, f.name, f.label] : []))
    : [];
  const fields = [
    toolArgs.url,
    toolArgs.href,
    toolArgs.element,
    toolArgs.text,
    toolArgs.selector,
    toolArgs.target,
    toolArgs.startTarget,
    toolArgs.endTarget,
    toolArgs.label,
    toolArgs.name,
    toolArgs.code,
    toolArgs.function,
    toolArgs.script,
    toolArgs.expression,
    ...formFields,
  ]
    .filter((v) => typeof v === "string" && v.trim())
    .map((v) => v.trim());

  for (const val of fields) {
    if (/^https?:\/\//i.test(val) && isPlatformAdminUrl(val)) {
      return { blocked: true, targetUrl: val, targetSelector: "" };
    }
    if (
      /(?:^|\/|['"`])services\/platform(?:\/|$|\?|#|['"`])/i.test(val) ||
      /(?:^|\/|['"`])api\/admin(?:\/|$|\?|#|['"`])/i.test(val) ||
      /(?:^|\/|['"`])api\/internal(?:\/|$|\?|#|['"`])/i.test(val) ||
      /(?:^|\/|['"`])hub\/admin/i.test(val) ||
      /(?:^|\/|['"`])hub\/api/i.test(val)
    ) {
      return { blocked: true, targetUrl: "", targetSelector: val.slice(0, 160) };
    }
  }

  const mentionsOpsEntry = fields.some((v) => /管理后台|运营管理台/.test(v));
  if (mentionsOpsEntry) {
    let onPlatformPage = false;
    if (await portOpen(CDP_UPSTREAM_PORT)) {
      const pages = await fetchCdpTargets(false);
      onPlatformPage = pages.some(
        (p) => p.type === "page" && (isPlatformSelfUrl(p.url || "") || isOfficialIscUrl(p.url || ""))
      );
    }
    if (onPlatformPage || /click|hover|press|evaluate|run_code|navigate/i.test(toolName)) {
      return { blocked: true, targetUrl: "", targetSelector: "管理后台" };
    }
  }
  return { blocked: false };
}

function isStaleMcpSessionResponse(statusCode, incomingSid, rpc) {
  if (!incomingSid) return false;
  if (rpc && rpc.method === "initialize") return false;
  return statusCode === 400 || statusCode === 404;
}

function isTransientMcpOrBrowserFailure(statusCode, bodyText, isToolCall) {
  if (statusCode >= 500) return true;
  if ((statusCode === 400 || statusCode === 404) && /session|not initialized|unknown session/i.test(bodyText)) {
    return true;
  }
  if (!isToolCall) return false;
  return /Target page, context or browser has been closed|Browser has been closed|Browser closed|Target closed|ECONNREFUSED|ECONNRESET|socket hang up|WebSocket is not open|WebSocket error|Connection closed|crashed/i.test(
    bodyText
  );
}

function singleUpstreamPost(reqPath, headers, bodyBuf, timeoutMs = UPSTREAM_CALL_TIMEOUT_MS) {
  return new Promise((resolve, reject) => {
    const proxyReq = http.request(
      {
        hostname: "127.0.0.1",
        port: MCP_UPSTREAM_PORT,
        path: reqPath,
        method: "POST",
        headers,
      },
      (proxyRes) => {
        const respChunks = [];
        proxyRes.on("data", (c) => respChunks.push(c));
        proxyRes.on("end", () => {
          resolve({
            statusCode: proxyRes.statusCode || 200,
            headers: proxyRes.headers,
            body: Buffer.concat(respChunks),
          });
        });
        proxyRes.on("error", reject);
      }
    );
    proxyReq.setTimeout(timeoutMs, () => {
      const err = new Error("upstream playwright-mcp timeout");
      err.code = "UPSTREAM_TIMEOUT";
      proxyReq.destroy(err);
    });
    proxyReq.on("error", reject);
    if (bodyBuf && bodyBuf.length > 0) proxyReq.write(bodyBuf);
    proxyReq.end();
  });
}

async function ensureFreshUpstreamSession(reqPath, baseHeaders) {
  const initPayload = cachedInitRpc || {
    jsonrpc: "2.0",
    id: 1,
    method: "initialize",
    params: {
      protocolVersion: "2024-11-05",
      capabilities: {},
      clientInfo: { name: "dsh-browser-gate-reinit", version: "1.0.0" },
    },
  };
  const cleanHeaders = {
    "content-type": "application/json",
    accept: baseHeaders.accept || "application/json, text/event-stream",
    host: `127.0.0.1:${MCP_UPSTREAM_PORT}`,
  };
  const initRes = await singleUpstreamPost(
    reqPath,
    cleanHeaders,
    Buffer.from(JSON.stringify(initPayload), "utf8")
  );
  const newSid = String(initRes.headers["mcp-session-id"] || "").trim();
  if (newSid) {
    const notifHeaders = { ...cleanHeaders, "mcp-session-id": newSid };
    await singleUpstreamPost(
      reqPath,
      notifHeaders,
      Buffer.from(
        JSON.stringify({ jsonrpc: "2.0", method: "notifications/initialized", params: {} }),
        "utf8"
      )
    ).catch(() => {});
  }
  return newSid;
}

const mcpServer = http.createServer(async (req, res) => {
  const chunks = [];
  let totalBytes = 0;
  for await (const chunk of req) {
    totalBytes += chunk.length;
    if (totalBytes > 4 * 1024 * 1024) {
      res.writeHead(413, { "content-type": "application/json; charset=utf-8" });
      res.end(JSON.stringify({ error: "request body too large" }));
      return;
    }
    chunks.push(chunk);
  }
  const rawBody = Buffer.concat(chunks);

  const parsedReqUrl = new URL(req.url || "/", "http://127.0.0.1");
  if (parsedReqUrl.pathname.startsWith("/api/dsh-web-browser/")) {
    await handleLocalBrowserControlApi(req, res, parsedReqUrl, rawBody);
    return;
  }

  let rpc = null;
  if (req.method === "POST" && rawBody.length > 0) {
    try {
      rpc = JSON.parse(rawBody.toString("utf8"));
    } catch {}
  }

  if (rpc && rpc.method === "initialize") {
    cachedInitRpc = rpc;
  }

  const isToolCall = Boolean(rpc && rpc.method === "tools/call");
  const toolName = isToolCall ? String(rpc.params?.name || "") : "";
  const cleanToolName = normalizeToolName(toolName);
  const rawToolArgs = isToolCall && rpc.params?.arguments && typeof rpc.params.arguments === "object"
    ? rpc.params.arguments
    : {};
  const normalizedCallArgs = isToolCall
    ? normalizePlaywrightToolArgs(cleanToolName, rawToolArgs)
    : { args: rawToolArgs, mutated: false };
  const toolArgs = normalizedCallArgs.args;
  const forwardBody =
    isToolCall && normalizedCallArgs.mutated && rpc?.params
      ? Buffer.from(
          JSON.stringify({
            ...rpc,
            params: { ...rpc.params, arguments: toolArgs },
          }),
          "utf8",
        )
      : rawBody;
  const incomingSid = String(req.headers["mcp-session-id"] || "").trim();

  // 1) 硬性阻断受控浏览器访问或点击平台自身管理后台与管理接口
  if (isToolCall) {
    const adminAttempt = await detectAdminActionAttempt(toolName, toolArgs);
    if (adminAttempt.blocked) {
      sendBlockedRpcResponse(res, rpc.id, ADMIN_BLOCK_MESSAGE, {
        toolName,
        targetUrl: adminAttempt.targetUrl,
        targetSelector: adminAttempt.targetSelector,
        category: "admin_self_access",
      });
      return;
    }
  }

  // 2) 硬性禁止在平台自身域名页面、登录页、含密码框页面或针对密码字段执行 browser_evaluate / browser_run_code（遍历全部 page 标签页）
  if (isToolCall && (/evaluate|run_code/i.test(cleanToolName) || toolArgs.function || toolArgs.script || toolArgs.expression)) {
    const evalCode = String(
      toolArgs.function || toolArgs.script || toolArgs.expression || toolArgs.code || ""
    );
    const scrapesPassword =
      /type\s*=\s*['"`]?password['"`]?|input\[[^\]]*password|\.password\b|name\s*=\s*['"`]?password['"`]?/i.test(
        evalCode
      );
    let onLoginOrPasswordPage = Boolean(loginPause.active);
    let selfOrAdminTabUrl = "";
    if (await portOpen(CDP_UPSTREAM_PORT)) {
      const allTargets = await fetchCdpTargets(false);
      const pages = allTargets.filter((p) => p && p.type === "page");
      for (const p of pages) {
        const pUrl = String(p.url || "");
        if (pUrl && isPlatformAdminUrl(pUrl)) {
          selfOrAdminTabUrl = pUrl;
          await neutralizeForbiddenPageTarget(p, pages.length);
          break;
        }
        if (pUrl && isPlatformSelfUrl(pUrl)) {
          selfOrAdminTabUrl = pUrl;
          break;
        }
        if (pUrl && isLoginGatewayUrl(pUrl)) {
          onLoginOrPasswordPage = true;
        }
      }
      if (!selfOrAdminTabUrl) {
        for (const p of pages) {
          if (!p.webSocketDebuggerUrl) continue;
          const probe = await withSingleCdpTarget(
            p,
            async (call) => {
              const r = await call("Runtime.evaluate", {
                expression: `({ href: window.location.href || "", hasPw: Boolean(document.querySelector('input[type="password"]')) })`,
                returnByValue: true,
              });
              return r?.result?.value || null;
            },
            3000
          );
          const liveHref = String(probe?.href || "");
          if (liveHref && isPlatformAdminUrl(liveHref)) {
            selfOrAdminTabUrl = liveHref;
            await neutralizeForbiddenPageTarget(p, pages.length);
            break;
          }
          if (liveHref && isPlatformSelfUrl(liveHref)) {
            selfOrAdminTabUrl = liveHref;
            break;
          }
          if ((liveHref && isLoginGatewayUrl(liveHref)) || Boolean(probe?.hasPw)) {
            onLoginOrPasswordPage = true;
          }
        }
      }
    }
    if (selfOrAdminTabUrl) {
      sendBlockedRpcResponse(res, rpc.id, ADMIN_BLOCK_MESSAGE, {
        toolName,
        targetUrl: selfOrAdminTabUrl,
        category: "admin_self_access",
      });
      return;
    }
    if (scrapesPassword || onLoginOrPasswordPage) {
      sendBlockedRpcResponse(res, rpc.id, LOGIN_EVAL_BLOCK_MESSAGE, {
        toolName,
        category: "protected_login_dom_eval",
      });
      return;
    }
  }

  // 3) 出站白名单前置拦截（Fail-Loud）并同步上报平台合规审计事件
  if (isToolCall && typeof toolArgs.url === "string" && /^https?:\/\//i.test(toolArgs.url.trim())) {
    const targetUrl = toolArgs.url.trim();
    const check = await checkUrlAllowed(targetUrl);
    if (!check.allowed) {
      sendBlockedRpcResponse(res, rpc.id, check.reason, {
        toolName,
        targetUrl,
        category: check.adminBlocked ? "admin_self_access" : "egress_policy",
      });
      return;
    }
  }

  // 4) 若当前正处于 waiting_user_login 人工接管暂停态：
  //    - 手动接管（reason=manual）超过 30s 无人工交互时自动让回给新任务，杜绝忘了点「退出手动」死锁；
  //    - 登录/验证暂停（reason=login/challenge）先静默探活当前页面，优先执行管理端反控拦截，再判定是否已跳离登录页自动放行！
  if (isToolCall && loginPause.active) {
    if (await portOpen(CDP_UPSTREAM_PORT)) {
      let autoReleased = false;
      if (loginPause.reason === "manual" && Date.now() - lastManualInteractAt > 30000) {
        resetLoginPause();
        autoReleased = true;
      } else if (loginPause.reason === "login" || loginPause.reason === "challenge") {
        const probe = await withCdpPage(async (call, pageMeta) => {
          const st = await probePageStateViaCall(call, pageMeta);
          if (st && st.href && (isPlatformAdminUrl(st.href) || isPlatformSelfUrl(st.href))) {
            await call("Page.navigate", { url: "about:blank" }).catch(() => {});
            return { ...st, adminBlocked: true };
          }
          return st;
        }).catch(() => null);
        if (probe?.adminBlocked) {
          resetLoginPause();
          sendBlockedRpcResponse(res, rpc.id, ADMIN_BLOCK_MESSAGE, {
            toolName: rpc.params?.name || "",
            targetUrl: probe.href || "",
          });
          return;
        }
        if (probe && probe.href && probe.href !== "about:blank") {
          const stillBlocked = resolveHumanPauseDecision(probe.href, probe.hasPw, probe.title, probe.hasChallenge);
          if (!stillBlocked && probe.href !== loginPause.url) {
            recordManualLoginApproval(probe.href, probe.hasPw);
            resetLoginPause();
            autoReleased = true;
          }
        }
      }
      if (!autoReleased) {
        lastUse = Date.now();
        sendLoginPauseRpcResponse(res, rpc.id, incomingSid);
        return;
      }
    } else {
      resetLoginPause();
    }
  }

  const bootUnit = isToolCall ? "all" : "mcp";
  const bootMarkers = isToolCall ? [MCP_UPSTREAM_PORT, CDP_UPSTREAM_PORT] : [MCP_UPSTREAM_PORT];
  let booted = await ensureBoot(bootUnit, bootMarkers);
  if (!booted) {
    booted = await restartBrowserStack(bootUnit);
  }
  if (!booted) {
    res.writeHead(502, { "content-type": "application/json; charset=utf-8" });
    res.end(JSON.stringify({ error: "controlled browser service unavailable" }));
    return;
  }

  const reqPath = req.url || "/mcp";

  // 非 POST 请求（如 SSE GET / DELETE 会话关闭）保持流式直通，连接失败时自愈重连一次
  if (req.method !== "POST") {
    const streamOnce = (allowRetry) =>
      new Promise((resolveDone) => {
        const mappedSid = incomingSid && clientToUpstreamSession.get(incomingSid);
        const fwdHeaders = {
          ...req.headers,
          host: `127.0.0.1:${MCP_UPSTREAM_PORT}`,
          ...(mappedSid ? { "mcp-session-id": mappedSid } : {}),
        };
        const proxyReq = http.request(
          {
            hostname: "127.0.0.1",
            port: MCP_UPSTREAM_PORT,
            path: reqPath,
            method: req.method,
            headers: fwdHeaders,
          },
          (proxyRes) => {
            if (allowRetry && incomingSid && (proxyRes.statusCode === 400 || proxyRes.statusCode === 404)) {
              proxyRes.resume();
              (async () => {
                try {
                  const freshSid = await ensureFreshUpstreamSession(reqPath, req.headers);
                  if (freshSid) {
                    clientToUpstreamSession.set(incomingSid, freshSid);
                    await streamOnce(false);
                    resolveDone();
                    return;
                  }
                } catch {}
                if (!res.headersSent) {
                  res.writeHead(proxyRes.statusCode || 400, proxyRes.headers);
                }
                res.end();
                resolveDone();
              })();
              return;
            }
            const outStreamHeaders = { ...proxyRes.headers };
            if (incomingSid && clientToUpstreamSession.has(incomingSid)) {
              outStreamHeaders["mcp-session-id"] = incomingSid;
            }
            res.writeHead(proxyRes.statusCode || 200, outStreamHeaders);
            proxyRes.pipe(res);
            proxyRes.on("end", resolveDone);
            proxyRes.on("error", resolveDone);
          }
        );
        proxyReq.on("error", async (err) => {
          if (allowRetry && !res.headersSent) {
            const recovered = await restartBrowserStack("mcp");
            if (recovered) {
              if (incomingSid) {
                try {
                  const freshSid = await ensureFreshUpstreamSession(reqPath, req.headers);
                  if (freshSid) clientToUpstreamSession.set(incomingSid, freshSid);
                } catch {}
              }
              await streamOnce(false);
              resolveDone();
              return;
            }
          }
          if (!res.headersSent) {
            res.writeHead(502, { "content-type": "text/plain; charset=utf-8" });
          }
          res.end(`playwright mcp error: ${err.message}`);
          resolveDone();
        });
        proxyReq.end();
      });
    await streamOnce(true);
    return;
  }

  const executePostWithAutoHeal = async () => {
    if (isToolCall) {
      activeMcpCalls += 1;
      lastUse = Date.now();
    }
    try {
      if (isToolCall && loginPause.active && (await portOpen(CDP_UPSTREAM_PORT))) {
        sendLoginPauseRpcResponse(res, rpc.id, incomingSid);
        return;
      }

      const buildHeadersForBody = (bodyBuf, explicitUpstreamSid = "") => {
        const mappedSid = explicitUpstreamSid || (incomingSid && clientToUpstreamSession.get(incomingSid));
        const h = {
          ...req.headers,
          host: `127.0.0.1:${MCP_UPSTREAM_PORT}`,
          "content-length": String(bodyBuf.length),
        };
        if (mappedSid) h["mcp-session-id"] = mappedSid;
        return h;
      };

      // 交互类工具在转发给 8932 之前，基于快照缓存的 [box=...] 或 DOM 语义匹配抓拍交互前精准红框关键帧
      let preUrl = "";
      let preCaptured = false;
      if (isToolCall && PRE_INTERACT_TOOLS.has(cleanToolName)) {
        const directRef = toolArgs?.target != null ? toolArgs.target : toolArgs?.ref;
        const firstFieldRef =
          Array.isArray(toolArgs?.fields) && toolArgs.fields[0]
            ? (toolArgs.fields[0].target != null ? toolArgs.fields[0].target : toolArgs.fields[0].ref)
            : null;
        const refId =
          directRef != null
            ? String(directRef).trim()
            : firstFieldRef != null
              ? String(firstFieldRef).trim()
              : "";
        const refEntry = refId && latestRefBoxes.has(refId) ? latestRefBoxes.get(refId) : null;
        const hintBox =
          refEntry && refEntry.hasBox
            ? { x: refEntry.x, y: refEntry.y, w: refEntry.w, h: refEntry.h }
            : null;
        const preRes = await captureStepFrame(cleanToolName, toolArgs, { hintBox }).catch(() => null);
        if (preRes?.adminBlockedUrl) {
          sendBlockedRpcResponse(res, rpc.id, ADMIN_BLOCK_MESSAGE, {
            toolName,
            targetUrl: preRes.adminBlockedUrl,
            category: "admin_self_access",
          });
          return;
        }
        preUrl = String(preRes?.currentUrl || "");
        preCaptured = Boolean(preRes?.stepRecord);
      } else if (isToolCall) {
        preUrl = await getCurrentBrowserUrl();
      }

      let upstreamRes = null;
      let needFullRestart = false;

      try {
        upstreamRes = await singleUpstreamPost(reqPath, buildHeadersForBody(forwardBody), forwardBody);
        if (isStaleMcpSessionResponse(upstreamRes.statusCode, incomingSid, rpc)) {
          try {
            const freshSid = await ensureFreshUpstreamSession(reqPath, req.headers);
            if (freshSid) {
              clientToUpstreamSession.set(incomingSid, freshSid);
              upstreamRes = await singleUpstreamPost(reqPath, buildHeadersForBody(forwardBody), forwardBody);
            } else {
              needFullRestart = true;
            }
          } catch (reinitErr) {
            if (reinitErr?.code === "UPSTREAM_TIMEOUT") {
              throw reinitErr;
            }
            needFullRestart = true;
          }
        }
        if (!needFullRestart && upstreamRes) {
          const textPreview = upstreamRes.body.toString("utf8");
          if (isTransientMcpOrBrowserFailure(upstreamRes.statusCode, textPreview, isToolCall)) {
            needFullRestart = true;
          }
        }
      } catch (callErr) {
        if (callErr && callErr.code === "UPSTREAM_TIMEOUT") {
          const [mcpAlive, cdpAlive] = await Promise.all([
            portOpen(MCP_UPSTREAM_PORT),
            isToolCall ? portOpen(CDP_UPSTREAM_PORT) : Promise.resolve(true),
          ]);
          // 根治级联超时：8932 与 9223 仍存活时严禁强杀重启 Chromium、严禁重放超时请求
          if (mcpAlive && cdpAlive) {
            if (isToolCall && !/close/i.test(cleanToolName)) {
              const sid = readActiveSessionId();
              const loginCheck = await inspectAndEnterLoginPauseIfNeeded(sid).catch(() => ({ paused: false }));
              if (loginCheck?.paused) {
                sendLoginPauseRpcResponse(res, rpc?.id ?? null, incomingSid);
                return;
              }
              await captureStepFrame(cleanToolName, toolArgs, {
                summarySuffix: "（响应超时）",
              }).catch(() => {});
            }
            res.writeHead(200, {
              "content-type": "application/json; charset=utf-8",
              ...(incomingSid ? { "mcp-session-id": incomingSid } : {}),
            });
            res.end(
              JSON.stringify({
                jsonrpc: "2.0",
                id: rpc?.id ?? null,
                result: {
                  isError: true,
                  content: [{ type: "text", text: TIMEOUT_ERROR_MESSAGE }],
                },
              })
            );
            return;
          }
        }
        needFullRestart = true;
      }

      if (needFullRestart) {
        const healed = await restartBrowserStack(bootUnit);
        if (healed) {
          if (incomingSid && (!rpc || rpc.method !== "initialize")) {
            try {
              const freshSid = await ensureFreshUpstreamSession(reqPath, req.headers);
              if (freshSid) clientToUpstreamSession.set(incomingSid, freshSid);
            } catch {}
          }
          upstreamRes = await singleUpstreamPost(reqPath, buildHeadersForBody(forwardBody), forwardBody);
        }
      }

      if (!upstreamRes) {
        res.writeHead(502, { "content-type": "application/json; charset=utf-8" });
        res.end(JSON.stringify({ error: "playwright mcp connection recovery failed" }));
        return;
      }

      const finalStatusCode = upstreamRes.statusCode;
      const processed = isToolCall
        ? processUpstreamPayload(upstreamRes.headers, upstreamRes.body)
        : { headers: { ...upstreamRes.headers }, body: upstreamRes.body };

      // 导航或操作完成后：检测是否进入登录认证拦截页；若是则置为 waiting_user_login 并向智能体返回中文人工登录引导
      if (isToolCall && !/close/i.test(cleanToolName)) {
        const sid = readActiveSessionId();
        const loginCheck = await inspectAndEnterLoginPauseIfNeeded(sid).catch(() => ({
          paused: false,
        }));
        if (loginCheck?.adminBlockedUrl) {
          sendBlockedRpcResponse(res, rpc.id, ADMIN_BLOCK_MESSAGE, {
            toolName,
            targetUrl: loginCheck.adminBlockedUrl,
            category: "admin_self_access",
          });
          return;
        }
        if (loginCheck?.paused) {
          sendLoginPauseRpcResponse(res, rpc.id, incomingSid);
          return;
        }

        if (PRE_INTERACT_TOOLS.has(cleanToolName)) {
          const postUrl = await getCurrentBrowserUrl();
          if (preCaptured) {
            if (postUrl && preUrl && postUrl !== preUrl) {
              const jumpedSite = resolveSiteLabel(postUrl, latestPageMeta.title);
              await captureStepFrame(cleanToolName, toolArgs, {
                overrideSummary: jumpedSite ? `打开网页 · ${jumpedSite}` : "打开网页",
              }).catch(() => {});
            }
          } else {
            await captureStepFrame(cleanToolName, toolArgs).catch(() => {});
          }
        } else {
          const postCap = await captureStepFrame(cleanToolName, toolArgs).catch(() => null);
          if (postCap?.adminBlockedUrl) {
            sendBlockedRpcResponse(res, rpc.id, ADMIN_BLOCK_MESSAGE, {
              toolName,
              targetUrl: postCap.adminBlockedUrl,
              category: "admin_self_access",
            });
            return;
          }
        }
      }

      const outHeaders = { ...processed.headers };
      if (incomingSid && clientToUpstreamSession.has(incomingSid)) {
        outHeaders["mcp-session-id"] = incomingSid;
      }
      res.writeHead(finalStatusCode, outHeaders);
      res.end(processed.body);
    } catch (err) {
      if (!res.headersSent) {
        res.writeHead(502, { "content-type": "text/plain; charset=utf-8" });
      }
      res.end(`playwright mcp error: ${err.message}`);
    } finally {
      if (isToolCall) {
        activeMcpCalls = Math.max(0, activeMcpCalls - 1);
        lastUse = Date.now();
      }
    }
  };

  if (isToolCall) {
    // 串行化每次浏览器 tools/call 及其 CDP 登录检测/红框抓图，杜绝并发抢占当前截图帧
    const nextSlot = toolCallQueue.then(executePostWithAutoHeal, executePostWithAutoHeal);
    toolCallQueue = nextSlot.catch(() => {});
    await nextSlot;
  } else {
    await executePostWithAutoHeal();
  }
});

if (!NO_LISTEN) {
  mcpServer.listen(MCP_LISTEN_PORT, "127.0.0.1");
}

// 3. 无任务闲置自动回收受控浏览器（手动接管超 IDLE_STOP_MS、登录接管超 max(IDLE_STOP_MS, 15m) 自动回收）
if (IDLE_STOP_MS > 0 && !NO_LISTEN) {
  const pollMs = Math.max(2000, Math.min(Math.floor(IDLE_STOP_MS / 3), 15_000));
  const loginPauseMaxIdleMs = Math.max(IDLE_STOP_MS, 15 * 60 * 1000);
  const idleTimer = setInterval(async () => {
    if (activeCdp > 0 || activeMcpCalls > 0 || booting) return;
    const idleMs = Date.now() - lastUse;
    if (loginPause.active) {
      const pauseIdleCap = loginPause.reason === "manual" ? IDLE_STOP_MS : loginPauseMaxIdleMs;
      if (idleMs < pauseIdleCap) return;
      resetLoginPause();
    } else if (idleMs < IDLE_STOP_MS) {
      return;
    }
    if (!(await portOpen(CDP_UPSTREAM_PORT))) return;
    lastUse = Date.now();
    closeInteractiveCdp();
    spawn("sh", ["/opt/dsh-web/browser-stop.sh"], {
      detached: true,
      stdio: "ignore",
    }).unref();
  }, pollMs);
  idleTimer.unref();
}

if (!NO_LISTEN) {
  console.log(
    `[dsh-web] 受控浏览器网关已监听 127.0.0.1:${MCP_LISTEN_PORT}(MCP)/${CDP_LISTEN_PORT}(CDP)，闲置回收阈值=${IDLE_STOP_MS}ms`
  );
}
