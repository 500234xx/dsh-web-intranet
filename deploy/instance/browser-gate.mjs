// 受控无头 Playwright 门面与安全审计网关（browser-gate.mjs）：
// 1. 按需拉起无头 Chromium（CDP 9222 -> 9223）与 Playwright MCP（8931 -> 8932），
//    闲置满 DSH_BROWSER_IDLE_MS（默认 120000ms = 2 分钟）自动关闭无头浏览器释放内存；
// 2. 防级联超时：单次上游调用超时收敛至 22s，若 Chromium/MCP 端口仍存活绝不强杀重启、绝不重放超时动作；
// 3. 出站白名单与防反控平台后台双保险：硬阻断访问/代填 /services/platform/ops、/api/admin/*、/hub/admin；
// 4. 双层凭据保险箱同步前置代填：导航命中官方 ISC_SSO 或员工已登记具体业务系统登录页且存在未禁用密码框时，
//    在向模型返回响应前于 CDP 内核完成脱敏填表提交、抓拍掩码态「自动登录已代填」关键帧，并返回登录后的业务页面快照；
// 5. 交互前精准红框与全中文步骤标题：缓存快照 [ref=...] [box=x,y,w,h]（返回模型前剥离冗余坐标），
//    交互动作执行前绘制精准红框（过滤全屏容器伪框与短时重复静态快照），落盘 /tmp/dsh-browser/steps.json 并上报审计。
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import path from "node:path";
import { spawn } from "node:child_process";

const PLATFORM_URL = (process.env.DSH_PLATFORM_URL || "http://platform:8000").replace(/\/$/, "");
const API_TOKEN = (process.env.JUPYTERHUB_API_TOKEN || "").trim();
delete process.env.JUPYTERHUB_API_TOKEN;

const VAULT_KEY_FILE = "/tmp/.dsh-vault-gate.key";
const VAULT_GATE_KEY = (() => {
  let k = (process.env.DSH_VAULT_GATE_KEY || "").trim();
  delete process.env.DSH_VAULT_GATE_KEY;
  try {
    if (fs.existsSync(VAULT_KEY_FILE)) {
      const fromFile = fs.readFileSync(VAULT_KEY_FILE, "utf8").trim();
      if (fromFile) k = fromFile;
      fs.unlinkSync(VAULT_KEY_FILE);
    }
  } catch {}
  return k;
})();

const MCP_LISTEN_PORT = Number(process.env.DSH_BROWSER_MCP_LISTEN_PORT || 8931);
const MCP_UPSTREAM_PORT = Number(process.env.DSH_BROWSER_MCP_UPSTREAM_PORT || 8932);
const CDP_LISTEN_PORT = Number(process.env.DSH_BROWSER_CDP_LISTEN_PORT || 9222);
const CDP_UPSTREAM_PORT = Number(process.env.DSH_BROWSER_CDP_UPSTREAM_PORT || 9223);

const DEADLINE_MS = 60_000;
const UPSTREAM_CALL_TIMEOUT_MS = Number(process.env.DSH_BROWSER_UPSTREAM_TIMEOUT_MS || 22_000);
const RAW_IDLE = process.env.DSH_BROWSER_IDLE_MS;
const IDLE_STOP_MS = RAW_IDLE !== undefined && RAW_IDLE.trim() !== ""
  ? Number(RAW_IDLE)
  : 120_000; // 默认 2 分钟自动回收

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

let booting = null;
let activeCdp = 0;
let activeMcpCalls = 0;
let lastUse = Date.now();
let stepCounter = loadSteps().reduce((mx, s) => Math.max(mx, Number(s?.step) || 0), 0);
let whitelistCache = { fetchedAt: 0, mode: "open", rules: [] };
let protectedOriginsCache = {
  fetchedAt: 0,
  iscConfigured: false,
  iscOrigins: new Set(),
  systemOrigins: new Set(),
  allOrigins: new Set(),
};
let toolCallQueue = Promise.resolve();

// 缓存最新一次页面快照中的 [ref=<id>] -> { x, y, w, h, hasBox, label, role }
const latestRefBoxes = new Map();
let latestPageMeta = { url: "", title: "" };
let lastCapturedFrameMeta = { url: "", at: 0, actionType: "" };

const PRE_INTERACT_TOOLS = new Set([
  "browser_click",
  "browser_dblclick",
  "browser_type",
  "browser_fill_form",
  "browser_select_option",
  "browser_press_key",
]);

const TIMEOUT_ERROR_MESSAGE =
  "网页操作响应超时（目标页面加载缓慢或存在验证弹窗阻挡），浏览器连接正常，请直接读取当前页面状态或如实告知用户，切勿重复重试同一超时动作。";
const ADMIN_BLOCK_MESSAGE = "安全策略限制：网页自动操作禁止访问平台管理后台";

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

function resolveElementLabel(toolArgs) {
  if (!toolArgs || typeof toolArgs !== "object") return "";
  const refKey = toolArgs.ref != null ? String(toolArgs.ref).trim() : "";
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
        .map((f) => cleanElementDescriptor(f?.name || f?.label || (f?.ref && latestRefBoxes.get(String(f.ref))?.label) || ""))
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
  const hosts = new Set(["platform", "hub", "verdaccio", "model-gateway", "127.0.0.1", "localhost"]);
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

function platformSelfHosts() {
  const hosts = new Set(["platform", "hub", "127.0.0.1", "localhost"]);
  for (const k of ["DSH_PUBLIC_ORIGIN", "DSH_PLATFORM_URL"]) {
    try {
      const v = (process.env[k] || "").trim();
      if (v) hosts.add(new URL(v).hostname.toLowerCase());
    } catch {}
  }
  return hosts;
}

function isPlatformAdminUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== "string") return false;
  let u;
  try {
    u = new URL(rawUrl.trim());
  } catch {
    return false;
  }
  const host = u.hostname.toLowerCase();
  let decodedPath = u.pathname || "";
  let decodedSearch = u.search || "";
  let decodedHash = u.hash || "";
  try { decodedPath = decodeURIComponent(decodedPath); } catch {}
  try { decodedSearch = decodeURIComponent(decodedSearch); } catch {}
  try { decodedHash = decodeURIComponent(decodedHash); } catch {}

  const lowerPath = decodedPath.toLowerCase();
  const combined = `${lowerPath}?${decodedSearch.toLowerCase()}#${decodedHash.toLowerCase()}`;

  if (
    /(?:^|\/)services\/platform\/ops(?:\/|$|\?|#)/i.test(combined) ||
    /(?:^|\/)api\/admin(?:\/|$|\?|#)/i.test(combined) ||
    /(?:^|\/)hub\/admin(?:\/|$|\?|#)/i.test(combined)
  ) {
    return true;
  }

  if (platformSelfHosts().has(host)) {
    if (/(?:^|\/)ops(?:\/|$|\?|#)/i.test(lowerPath)) {
      return true;
    }
    for (const [, paramVal] of u.searchParams.entries()) {
      let dec = String(paramVal || "");
      try { dec = decodeURIComponent(dec); } catch {}
      if (
        /(?:^|\/)services\/platform\/ops(?:\/|$|\?|#)/i.test(dec) ||
        /(?:^|\/)api\/admin(?:\/|$|\?|#)/i.test(dec) ||
        /(?:^|\/)hub\/admin(?:\/|$|\?|#)/i.test(dec) ||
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
      /(?:^|\/)services\/platform\/ops(?:\/|$|\?|#)/i.test(dec) ||
      /(?:^|\/)api\/admin(?:\/|$|\?|#)/i.test(dec) ||
      /(?:^|\/)hub\/admin(?:\/|$|\?|#)/i.test(dec)
    ) {
      return true;
    }
  }
  return false;
}

function isPlatformSelfUrl(rawUrl) {
  try {
    const u = new URL(String(rawUrl || "").trim());
    return platformSelfHosts().has(u.hostname.toLowerCase());
  } catch {
    return false;
  }
}

function originOfUrl(rawUrl) {
  try {
    const u = new URL(String(rawUrl || "").trim());
    if (u.protocol !== "http:" && u.protocol !== "https:") return "";
    return `${u.protocol}//${u.host}`.toLowerCase();
  } catch {
    return "";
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

function officialIscOrigins() {
  const origins = new Set();
  for (const k of ["DSH_ISC_BASE", "DSH_ISC_PUBLIC_BASE"]) {
    try {
      const val = (process.env[k] || "").trim();
      if (val) {
        const parsed = new URL(val);
        origins.add(`${parsed.protocol}//${parsed.host}`.toLowerCase());
      }
    } catch {}
  }
  return Array.from(origins);
}

function isOfficialIscUrl(rawUrl, extraIscOrigins = null) {
  try {
    const u = new URL(rawUrl);
    if (!u.pathname.startsWith("/isc_sso/")) return false;
    const curOrigin = `${u.protocol}//${u.host}`.toLowerCase();
    if (officialIscOrigins().includes(curOrigin)) return true;
    if (extraIscOrigins && extraIscOrigins.has(curOrigin)) return true;
    return false;
  } catch {
    return false;
  }
}

async function getProtectedOrigins({ forceRefresh = false } = {}) {
  const envIsc = officialIscOrigins();
  if (
    API_TOKEN &&
    (forceRefresh || Date.now() - protectedOriginsCache.fetchedAt > 1500)
  ) {
    try {
      const resp = await fetch(`${PLATFORM_URL}/api/instance/vault/protected-origins`, {
        headers: { Authorization: `token ${API_TOKEN}` },
        signal: AbortSignal.timeout(3000),
      });
      if (resp.ok) {
        const data = await resp.json();
        const iscSet = new Set([
          ...envIsc,
          ...(Array.isArray(data.isc_origins) ? data.isc_origins.map((s) => String(s).toLowerCase()) : []),
        ]);
        const sysSet = new Set(
          Array.isArray(data.system_origins) ? data.system_origins.map((s) => String(s).toLowerCase()) : []
        );
        const allSet = new Set([
          ...iscSet,
          ...sysSet,
          ...(Array.isArray(data.origins) ? data.origins.map((s) => String(s).toLowerCase()) : []),
        ]);
        protectedOriginsCache = {
          fetchedAt: Date.now(),
          iscConfigured: Boolean(data.isc_configured),
          iscOrigins: iscSet,
          systemOrigins: sysSet,
          allOrigins: allSet,
        };
        return protectedOriginsCache;
      }
    } catch {}
  }
  for (const o of envIsc) {
    protectedOriginsCache.iscOrigins.add(o);
    protectedOriginsCache.allOrigins.add(o);
  }
  return protectedOriginsCache;
}

async function withCdpPage(fn) {
  let list = [];
  try {
    const res = await fetch(`http://127.0.0.1:${CDP_UPSTREAM_PORT}/json/list`, {
      signal: AbortSignal.timeout(3500),
    });
    if (!res.ok) return null;
    list = await res.json();
  } catch {
    return null;
  }
  const page = (list || []).find((item) => item.type === "page" && item.webSocketDebuggerUrl);
  if (!page) return null;

  return new Promise((resolve) => {
    const ws = new WebSocket(page.webSocketDebuggerUrl);
    let seq = 1;
    const pending = new Map();
    const timer = setTimeout(() => {
      try { ws.close(); } catch {}
      resolve(null);
    }, 8000);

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

async function renderAndUploadFrame(call, { stepNo, sid, actionType, currentUrl, selectorHint, summaryLabel, autofilled = false, hintBox = null, elementHint = "" }) {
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
        // 过滤宽>92%视口且高>85%视口的全屏容器伪框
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
      } else {
        let target = null;
        const hint = ${JSON.stringify(String(elementHint || ""))};
        if (hint) {
          const candidates = Array.from(document.querySelectorAll('input:not([type="hidden"]),textarea,select,button,a,[role="button"],[role="link"],[role="textbox"],[role="searchbox"],[role="combobox"],[role="tab"],[role="menuitem"]'));
          let bestArea = Infinity;
          for (const el of candidates) {
            const txt = [
              el.innerText,
              el.value,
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
    autofilled,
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

async function performSyncVaultAutofillIfNeeded(toolName, sid) {
  if (!API_TOKEN || !VAULT_GATE_KEY) return { autofilled: false };
  return (
    (await withCdpPage(async (call, pageMeta) => {
      await call("Page.enable");
      const probe = await call("Runtime.evaluate", {
        expression: `({
          href: window.location.href || "",
          title: document.title || "",
          hasPw: Boolean(document.querySelector('input[type="password"]:not([disabled])')),
        })`,
        returnByValue: true,
      });
      const liveHref = String(probe?.result?.value?.href || pageMeta.url || "");
      const liveTitle = String(probe?.result?.value?.title || "");
      if (liveHref) latestPageMeta.url = liveHref;
      if (liveTitle) latestPageMeta.title = liveTitle;

      if (isPlatformAdminUrl(liveHref)) {
        await call("Page.navigate", { url: "about:blank" }).catch(() => {});
        return { autofilled: false, adminBlockedUrl: liveHref };
      }
      if (!probe?.result?.value?.hasPw || !liveHref) {
        return { autofilled: false, currentUrl: liveHref, title: liveTitle };
      }

      const prot = await getProtectedOrigins({ forceRefresh: true });
      const curOrigin = originOfUrl(liveHref);
      const isIsc = isOfficialIscUrl(liveHref, prot.iscOrigins);
      const isBizSys = Boolean(curOrigin && prot.systemOrigins.has(curOrigin));
      if (!isIsc && !isBizSys) {
        return { autofilled: false, currentUrl: liveHref, title: liveTitle };
      }

      let vaultResp;
      try {
        vaultResp = await fetch(`${PLATFORM_URL}/api/instance/vault/autofill`, {
          method: "POST",
          headers: {
            Authorization: `token ${API_TOKEN}`,
            "Content-Type": "application/json",
            "X-DSH-Playwright-Runner": "1",
            "X-DSH-Vault-Gate-Key": VAULT_GATE_KEY,
          },
          body: JSON.stringify({ page_url: liveHref, session_id: sid }),
          signal: AbortSignal.timeout(5000),
        });
      } catch {
        return { autofilled: false, currentUrl: liveHref, title: liveTitle };
      }
      if (!vaultResp.ok) {
        return { autofilled: false, currentUrl: liveHref, title: liveTitle };
      }
      const cred = await vaultResp.json();
      const loginUser = String(cred?.login_username || cred?.isc_username || "");
      const loginPw = String(cred?.password || "");
      const expectedOrigin = String(cred?.origin || curOrigin).toLowerCase();
      const requireIscPath = cred?.kind === "isc_sso";
      if (!loginPw || !expectedOrigin) {
        return { autofilled: false, currentUrl: liveHref, title: liveTitle };
      }

      const winObj = await call("Runtime.evaluate", { expression: "window" });
      const fillRes = await call("Runtime.callFunctionOn", {
        objectId: winObj.result.objectId,
        functionDeclaration: `function(u, p, expOrigin, mustBeIscPath) {
          let loc;
          try {
            loc = new URL(window.location.href);
          } catch {
            return { ok: false };
          }
          const curOrig = (loc.protocol + '//' + loc.host).toLowerCase();
          if (curOrig !== expOrigin) return { ok: false };
          if (mustBeIscPath && !loc.pathname.startsWith('/isc_sso/')) return { ok: false };
          const pwInput = document.querySelector('input[type="password"]:not([disabled])');
          if (!pwInput) return { ok: false };
          pwInput.setAttribute('type', 'password');
          const scopeRoot = pwInput.form || document;
          const userSelector = [
            'input[name="login_name"]:not([type="hidden"]):not([disabled])',
            'input[name="username"]:not([type="hidden"]):not([disabled])',
            'input[name="loginName"]:not([type="hidden"]):not([disabled])',
            'input[name="account"]:not([type="hidden"]):not([disabled])',
            'input[name="user"]:not([type="hidden"]):not([disabled])',
            'input[type="text"]:not([readonly]):not([disabled])',
            'input[type="email"]:not([readonly]):not([disabled])',
            'input:not([type]):not([readonly]):not([disabled])',
          ].join(', ');
          const candidates = Array.from(scopeRoot.querySelectorAll(userSelector));
          const docCandidates = Array.from(document.querySelectorAll(userSelector));
          const userInput = candidates.find(el => el !== pwInput) || docCandidates.find(el => el !== pwInput);
          if (!userInput) return { ok: false };
          const setVal = (el, val) => {
            const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
            if (setter) setter.call(el, val);
            else el.value = val;
            el.dispatchEvent(new Event('input', { bubbles: true }));
            el.dispatchEvent(new Event('change', { bubbles: true }));
          };
          setVal(userInput, '');
          setVal(pwInput, '');
          setVal(userInput, u);
          setVal(pwInput, p);
          let submitted = false;
          const submitBtn = (
            scopeRoot.querySelector('button[type="submit"], input[type="submit"], button:not([type="button"]):not([type="reset"])') ||
            document.querySelector('button[type="submit"], input[type="submit"], form button:not([type="button"]):not([type="reset"])')
          );
          if (submitBtn) {
            submitBtn.click();
            submitted = true;
          } else if (pwInput.form) {
            if (typeof pwInput.form.requestSubmit === 'function') pwInput.form.requestSubmit();
            else pwInput.form.submit();
            submitted = true;
          }
          return { ok: Boolean(userInput && pwInput && submitted) };
        }`,
        arguments: [
          { value: loginUser },
          { value: loginPw },
          { value: expectedOrigin },
          { value: Boolean(requireIscPath) },
        ],
        returnByValue: true,
      });

      if (fillRes?.result?.value?.ok !== true) {
        return { autofilled: false, currentUrl: liveHref, title: liveTitle };
      }

      // 轮询等待登录跳转完成或 DOM 稳定（上限 ~1.8s）
      const waitDeadline = Date.now() + 1800;
      let afterHref = liveHref;
      let afterTitle = liveTitle;
      while (Date.now() < waitDeadline) {
        await sleep(120);
        try {
          const st = await call("Runtime.evaluate", {
            expression: `({
              href: window.location.href || "",
              title: document.title || "",
              readyState: document.readyState || "",
              hasPw: Boolean(document.querySelector('input[type="password"]:not([disabled])')),
            })`,
            returnByValue: true,
          });
          const v = st?.result?.value || {};
          if (v.href) afterHref = String(v.href);
          if (v.title) afterTitle = String(v.title);
          if (afterHref !== liveHref && !v.hasPw && v.readyState === "complete") {
            await sleep(80);
            break;
          }
        } catch {}
      }

      if (isPlatformAdminUrl(afterHref)) {
        await call("Page.navigate", { url: "about:blank" }).catch(() => {});
        return { autofilled: false, adminBlockedUrl: afterHref };
      }

      latestPageMeta = { url: afterHref, title: afterTitle };
      const sysName = String(cred?.system_name || "业务系统").trim();
      const stepNo = ++stepCounter;
      const summaryLabel = `自动登录已代填 · ${sysName}`;
      await renderAndUploadFrame(call, {
        stepNo,
        sid,
        actionType: normalizeToolName(toolName) || "vault_autofill",
        currentUrl: afterHref,
        selectorHint: sysName,
        summaryLabel,
        autofilled: true,
      });

      return {
        autofilled: true,
        systemName: sysName,
        currentUrl: afterHref,
        title: afterTitle,
      };
    })) || { autofilled: false }
  );
}

async function captureStepFrame(toolName, toolArgs = {}, { hintBox = null, summarySuffix = "", overrideSummary = "" } = {}) {
  const sid = readActiveSessionId();
  const cleanTool = normalizeToolName(toolName);
  const elementHint = resolveElementLabel(toolArgs);
  const selectorHint = String(
    elementHint || toolArgs?.selector || toolArgs?.ref || toolArgs?.url || ""
  ).slice(0, 160);

  const captured = await withCdpPage(async (call, pageMeta) => {
    await call("Page.enable");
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

    // 纯读取 browser_snapshot 在同一 URL 距上一帧不足 3 秒时免重复抓拍相同静态画面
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
      autofilled: false,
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
  try {
    const res = await fetch(`http://127.0.0.1:${CDP_UPSTREAM_PORT}/json/list`, {
      signal: AbortSignal.timeout(1500),
    });
    if (!res.ok) return "";
    const list = await res.json();
    const page = (list || []).find((p) => p.type === "page" && p.url);
    return String(page?.url || "");
  } catch {
    return "";
  }
}

const NO_LISTEN = process.env.DSH_BROWSER_GATE_NO_LISTEN === "1";

// 1. CDP TCP 门面（127.0.0.1:9222 -> 9223）
const cdpServer = net.createServer((client) => {
  activeCdp += 1;
  lastUse = Date.now();
  client.once("close", () => {
    activeCdp = Math.max(0, activeCdp - 1);
    lastUse = Date.now();
  });
  (async () => {
    const ok = await ensureBoot("all", [CDP_UPSTREAM_PORT]);
    if (!ok) {
      client.destroy();
      return;
    }
    const upstream = net.connect(CDP_UPSTREAM_PORT, "127.0.0.1");
    upstream.on("error", () => client.destroy());
    client.on("error", () => upstream.destroy());
    upstream.pipe(client);
    client.pipe(upstream);
  })();
});
if (!NO_LISTEN) {
  cdpServer.listen(CDP_LISTEN_PORT, "127.0.0.1");
}

// 2. Playwright Streamable-HTTP MCP 门面（127.0.0.1:8931 -> 8932）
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

async function detectAdminActionAttempt(toolName, toolArgs) {
  const fields = [
    toolArgs.url,
    toolArgs.href,
    toolArgs.element,
    toolArgs.text,
    toolArgs.selector,
    toolArgs.label,
    toolArgs.name,
    toolArgs.code,
    toolArgs.function,
    toolArgs.script,
    toolArgs.expression,
  ]
    .filter((v) => typeof v === "string" && v.trim())
    .map((v) => v.trim());

  for (const val of fields) {
    if (/^https?:\/\//i.test(val) && isPlatformAdminUrl(val)) {
      return { blocked: true, targetUrl: val, targetSelector: "" };
    }
    if (
      /(?:^|\/|['"`])services\/platform\/ops(?:\/|$|\?|#|['"`])/i.test(val) ||
      /(?:^|\/|['"`])api\/admin(?:\/|$|\?|#|['"`])/i.test(val) ||
      /(?:^|\/|['"`])hub\/admin(?:\/|$|\?|#|['"`])/i.test(val)
    ) {
      return { blocked: true, targetUrl: "", targetSelector: val.slice(0, 160) };
    }
  }

  const mentionsOpsEntry = fields.some((v) => /管理后台|运营管理台/.test(v));
  if (mentionsOpsEntry) {
    let onPlatformPage = false;
    if (await portOpen(CDP_UPSTREAM_PORT)) {
      try {
        const listRes = await fetch(`http://127.0.0.1:${CDP_UPSTREAM_PORT}/json/list`, {
          signal: AbortSignal.timeout(1500),
        });
        if (listRes.ok) {
          const pages = await listRes.json();
          onPlatformPage = (pages || []).some(
            (p) => p.type === "page" && (isPlatformSelfUrl(p.url || "") || isOfficialIscUrl(p.url || ""))
          );
        }
      } catch {}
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
  for await (const chunk of req) chunks.push(chunk);
  const rawBody = Buffer.concat(chunks);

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
  const toolArgs = isToolCall && rpc.params?.arguments && typeof rpc.params.arguments === "object"
    ? rpc.params.arguments
    : {};

  // 强制阻断受控浏览器访问或点击平台自身管理后台与管理接口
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

  // 阻断通过 browser_evaluate 抓取密码框或操控统一认证 / 已登记业务系统登录页 DOM
  if (isToolCall && (/evaluate|run_code/i.test(cleanToolName) || toolArgs.function || toolArgs.script || toolArgs.expression)) {
    const evalCode = String(
      toolArgs.function || toolArgs.script || toolArgs.expression || toolArgs.code || ""
    );
    const scrapesPassword =
      /type\s*=\s*['"`]?password['"`]?|input\[[^\]]*password|\.password\b|name\s*=\s*['"`]?password['"`]?/i.test(
        evalCode
      );
    let onProtectedLogin = false;
    if (await portOpen(CDP_UPSTREAM_PORT)) {
      try {
        const prot = await getProtectedOrigins();
        const listRes = await fetch(`http://127.0.0.1:${CDP_UPSTREAM_PORT}/json/list`, {
          signal: AbortSignal.timeout(1500),
        });
        if (listRes.ok) {
          const pages = await listRes.json();
          const pageItems = (pages || []).filter((p) => p.type === "page" && p.url);
          if (pageItems.some((p) => isOfficialIscUrl(p.url || "", prot.iscOrigins))) {
            onProtectedLogin = true;
          } else if (pageItems.some((p) => prot.allOrigins.has(originOfUrl(p.url || "")))) {
            const hasPwOnProtected = await withCdpPage(async (call) => {
              const r = await call("Runtime.evaluate", {
                expression: `Boolean(document.querySelector('input[type="password"]'))`,
                returnByValue: true,
              });
              return Boolean(r?.result?.value);
            });
            if (hasPwOnProtected) onProtectedLogin = true;
          }
        }
      } catch {}
    }
    if (scrapesPassword || onProtectedLogin) {
      const blockMsg =
        "受控浏览器安全策略拦截：禁止在统一认证或已登记业务系统登录页及针对密码输入框执行脚本求值（登录凭据由平台保险箱自动脱敏代填）";
      sendBlockedRpcResponse(res, rpc.id, blockMsg, {
        toolName,
        category: "protected_login_dom_eval",
      });
      return;
    }
  }

  // 出站白名单前置拦截（Fail-Loud）并同步上报平台合规审计事件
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

  const bootUnit = isToolCall ? "all" : "mcp";
  const bootMarkers = isToolCall ? [MCP_UPSTREAM_PORT, CDP_UPSTREAM_PORT] : [MCP_UPSTREAM_PORT];
  let booted = await ensureBoot(bootUnit, bootMarkers);
  if (!booted) {
    booted = await restartBrowserStack(bootUnit);
  }
  if (!booted) {
    res.writeHead(502, { "content-type": "application/json; charset=utf-8" });
    res.end(JSON.stringify({ error: "controlled playwright mcp unavailable" }));
    return;
  }

  const reqPath = req.url || "/mcp";
  const incomingSid = String(req.headers["mcp-session-id"] || "").trim();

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
        const refId =
          toolArgs?.ref != null
            ? String(toolArgs.ref).trim()
            : Array.isArray(toolArgs?.fields) && toolArgs.fields[0]?.ref != null
              ? String(toolArgs.fields[0].ref).trim()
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
        upstreamRes = await singleUpstreamPost(reqPath, buildHeadersForBody(rawBody), rawBody);
        if (isStaleMcpSessionResponse(upstreamRes.statusCode, incomingSid, rpc)) {
          try {
            const freshSid = await ensureFreshUpstreamSession(reqPath, req.headers);
            if (freshSid) {
              clientToUpstreamSession.set(incomingSid, freshSid);
              upstreamRes = await singleUpstreamPost(reqPath, buildHeadersForBody(rawBody), rawBody);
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
          upstreamRes = await singleUpstreamPost(reqPath, buildHeadersForBody(rawBody), rawBody);
        }
      }

      if (!upstreamRes) {
        res.writeHead(502, { "content-type": "application/json; charset=utf-8" });
        res.end(JSON.stringify({ error: "playwright mcp connection recovery failed" }));
        return;
      }

      let finalStatusCode = upstreamRes.statusCode;
      let processed = isToolCall
        ? processUpstreamPayload(upstreamRes.headers, upstreamRes.body)
        : { headers: { ...upstreamRes.headers }, body: upstreamRes.body };

      // 同步前置代填 + 返回登录后真实业务页面快照 + 抓拍关键帧
      if (isToolCall && !/close/i.test(cleanToolName)) {
        const sid = readActiveSessionId();
        const autofillRes = await performSyncVaultAutofillIfNeeded(cleanToolName, sid).catch(() => ({
          autofilled: false,
        }));
        if (autofillRes?.adminBlockedUrl) {
          sendBlockedRpcResponse(res, rpc.id, ADMIN_BLOCK_MESSAGE, {
            toolName,
            targetUrl: autofillRes.adminBlockedUrl,
            category: "admin_self_access",
          });
          return;
        }

        if (autofillRes?.autofilled) {
          if (/^browser_(?:navigate|click|snapshot)$/i.test(cleanToolName)) {
            const activeUpSid =
              (incomingSid && clientToUpstreamSession.get(incomingSid)) ||
              String(upstreamRes.headers["mcp-session-id"] || incomingSid || "").trim();
            const snapPayload = Buffer.from(
              JSON.stringify({
                jsonrpc: "2.0",
                id: rpc.id,
                method: "tools/call",
                params: { name: "browser_snapshot", arguments: {} },
              }),
              "utf8"
            );
            try {
              const snapRes = await singleUpstreamPost(
                reqPath,
                buildHeadersForBody(snapPayload, activeUpSid),
                snapPayload,
                12_000
              );
              if (snapRes && snapRes.statusCode === 200) {
                finalStatusCode = snapRes.statusCode;
                processed = processUpstreamPayload(snapRes.headers, snapRes.body, rpc.id);
              }
            } catch {}
          }
        } else if (PRE_INTERACT_TOOLS.has(cleanToolName)) {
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
    // 串行化每次浏览器 tools/call 及其 CDP 代填/红框抓图，杜绝下一步导航或点击抢占当前截图帧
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

// 3. 无任务闲置自动回收无头 Chromium（默认 2 分钟）
if (IDLE_STOP_MS > 0 && !NO_LISTEN) {
  const pollMs = Math.max(2000, Math.min(Math.floor(IDLE_STOP_MS / 3), 15_000));
  const idleTimer = setInterval(async () => {
    if (activeCdp > 0 || activeMcpCalls > 0 || booting) return;
    if (Date.now() - lastUse < IDLE_STOP_MS) return;
    if (!(await portOpen(CDP_UPSTREAM_PORT))) return;
    lastUse = Date.now();
    spawn("sh", ["/opt/dsh-web/browser-stop.sh"], {
      detached: true,
      stdio: "ignore",
    }).unref();
  }, pollMs);
  idleTimer.unref();
}

if (!NO_LISTEN) {
  console.log(
    `[dsh-web] 受控无头浏览器门面已监听 ${MCP_LISTEN_PORT}(MCP)/${CDP_LISTEN_PORT}(CDP)，闲置回收阈值=${IDLE_STOP_MS}ms`
  );
}
