// 受控无头 Playwright 门面与安全审计网关（browser-gate.mjs）：
// 1. 按需拉起无头 Chromium（CDP 9222 -> 9223）与 Playwright MCP（8931 -> 8932），
//    闲置满 DSH_BROWSER_IDLE_MS（默认 120000ms = 2 分钟）自动关闭无头浏览器释放内存；
// 2. 出站白名单双保险：拦截 tools/call 中未在平台容器出站白名单登记的目标网址（Fail-Loud）；
// 3. 官方 ISC_SSO 凭据保险箱代填：导航命中官方单点登录源且存在密码框时，通过受控通道取用托管凭据
//    在 CDP 内核直接填表，密码框保持掩码，明文凭据零进上下文、零进截图；
// 4. 逐帧红框高亮截图留痕：每次浏览器工具动作完成后注入瞬态红框与步序角标，抓取 PNG 关键帧
//    落盘至 /tmp/dsh-browser/steps.json（供右侧「自动化执行实况」只读面板实时展示）并上报平台静态合规审计库。
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import path from "node:path";
import { spawn } from "node:child_process";

const PLATFORM_URL = (process.env.DSH_PLATFORM_URL || "http://platform:8000").replace(/\/$/, "");
const API_TOKEN = process.env.JUPYTERHUB_API_TOKEN || "";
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
const DEADLINE_MS = 60_000;
const RAW_IDLE = process.env.DSH_BROWSER_IDLE_MS;
const IDLE_STOP_MS = RAW_IDLE !== undefined && RAW_IDLE.trim() !== ""
  ? Number(RAW_IDLE)
  : 120_000; // 默认 2 分钟自动回收

const STATE_DIR = "/tmp/dsh-browser";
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
let toolCallQueue = Promise.resolve();

function portOpen(port) {
  return new Promise((resolve) => {
    const sock = net.connect(port, "127.0.0.1");
    sock.once("connect", () => { sock.destroy(); resolve(true); });
    sock.once("error", () => { sock.destroy(); resolve(false); });
  });
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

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

function readActiveSessionId() {
  try {
    if (fs.existsSync(ACTIVE_SESSION_FILE)) {
      const d = JSON.parse(fs.readFileSync(ACTIVE_SESSION_FILE, "utf8"));
      if (d && typeof d.sessionId === "string" && d.sessionId.trim()) {
        return d.sessionId.trim();
      }
    }
  } catch {}
  // 兜底：若用户从未展开右侧面板且尚未触发前端同步，递归扫描 $DSH_HOME/sessions/<workspace>/session-<uuid>/ 最新活跃会话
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

async function checkUrlAllowed(rawUrl) {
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

function isOfficialIscUrl(rawUrl) {
  try {
    const u = new URL(rawUrl);
    if (!u.pathname.startsWith("/isc_sso/")) return false;
    return officialIscOrigins().includes(`${u.protocol}//${u.host}`.toLowerCase());
  } catch {
    return false;
  }
}

async function withCdpPage(fn) {
  const res = await fetch("http://127.0.0.1:9223/json/list", {
    signal: AbortSignal.timeout(4000),
  });
  const list = await res.json();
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

async function tryVaultAutofill(call, currentUrl, sessionId) {
  if (!API_TOKEN || !VAULT_GATE_KEY || !isOfficialIscUrl(currentUrl)) return false;
  const checkRes = await call("Runtime.evaluate", {
    expression: `({ href: window.location.href, hasPw: Boolean(document.querySelector('input[type="password"]')) })`,
    returnByValue: true,
  });
  const liveHref = String(checkRes?.result?.value?.href || "");
  if (!checkRes?.result?.value?.hasPw || !isOfficialIscUrl(liveHref)) return false;

  const vaultResp = await fetch(`${PLATFORM_URL}/api/instance/vault/isc-autofill`, {
    method: "POST",
    headers: {
      Authorization: `token ${API_TOKEN}`,
      "Content-Type": "application/json",
      "X-DSH-Playwright-Runner": "1",
      "X-DSH-Vault-Gate-Key": VAULT_GATE_KEY,
    },
    body: JSON.stringify({ page_url: liveHref, session_id: sessionId }),
    signal: AbortSignal.timeout(5000),
  });
  if (!vaultResp.ok) return false;
  const cred = await vaultResp.json();
  if (!cred?.password) return false;

  const allowedOrigins = officialIscOrigins();
  const docObj = await call("Runtime.evaluate", { expression: "window" });
  const fillRes = await call("Runtime.callFunctionOn", {
    objectId: docObj.result.objectId,
    functionDeclaration: `function(u, p, origins) {
      let loc;
      try {
        loc = new URL(window.location.href);
      } catch {
        return { ok: false };
      }
      const curOrigin = (loc.protocol + '//' + loc.host).toLowerCase();
      if (!Array.isArray(origins) || !origins.includes(curOrigin) || !loc.pathname.startsWith('/isc_sso/')) {
        return { ok: false };
      }
      const pwInput = document.querySelector('input[type="password"]:not([disabled])') || document.querySelector('input[type="password"]');
      if (!pwInput) return { ok: false };
      pwInput.setAttribute('type', 'password');
      const scopeRoot = pwInput.form || document;
      const userSelector = [
        'input[name="login_name"]',
        'input[name="username"]',
        'input[name="loginName"]',
        'input[name="account"]',
        'input:not([type]):not([readonly]):not([disabled])',
        'input[type="text"]:not([readonly]):not([disabled])',
      ].join(', ');
      const userInput = scopeRoot.querySelector(userSelector) || document.querySelector(userSelector);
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
        scopeRoot.querySelector('button[type="submit"], input[type="submit"], button:not([type="button"])') ||
        document.querySelector('button[type="submit"], input[type="submit"], form button:not([type="button"])')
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
      { value: String(cred.isc_username || "") },
      { value: String(cred.password) },
      { value: allowedOrigins },
    ],
    returnByValue: true,
  });
  if (fillRes?.result?.value?.ok !== true) return false;
  await sleep(1200);
  return true;
}

async function captureHighlightedStep(toolName, toolArgs) {
  stepCounter += 1;
  const stepNo = stepCounter;
  const sid = readActiveSessionId();
  const selectorHint = String(
    toolArgs?.element || toolArgs?.selector || toolArgs?.ref || toolArgs?.text || ""
  ).slice(0, 160);

  const captured = await withCdpPage(async (call, pageMeta) => {
    await call("Page.enable");
    let currentUrl = String(pageMeta.url || toolArgs?.url || "");
    const autofilled = await tryVaultAutofill(call, currentUrl, sid);
    const locEval = await call("Runtime.evaluate", {
      expression: "location.href",
      returnByValue: true,
    });
    if (locEval?.result?.value) currentUrl = String(locEval.result.value);

    const summaryLabel = autofilled
      ? `官方 ISC_SSO 凭据保险箱自动代填 · #${stepNo}`
      : `${toolName}${selectorHint ? " · " + selectorHint : ""}`;

    const bboxEval = await call("Runtime.evaluate", {
      expression: `(() => {
        const old = document.getElementById('__dsh_step_overlay__');
        if (old) old.remove();
        // 确保所有密码框维持 password 掩码态，绝不抓拍明文
        document.querySelectorAll('input[type="password"]').forEach(el => { el.type = 'password'; });
        const root = document.createElement('div');
        root.id = '__dsh_step_overlay__';
        root.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483647;font-family:-apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif;';
        const badge = document.createElement('div');
        badge.textContent = ${JSON.stringify(`#${stepNo} ${summaryLabel}`)};
        badge.style.cssText = 'position:fixed;top:10px;right:12px;padding:4px 10px;border-radius:6px;background:rgba(17,27,25,0.86);color:#fff;font-size:12px;font-weight:600;border:1px solid #006B5B;box-shadow:0 2px 8px rgba(0,0,0,0.22);';
        root.appendChild(badge);

        let target = document.activeElement;
        if (!target || target === document.body || target === document.documentElement) {
          const hint = ${JSON.stringify(selectorHint)};
          if (hint) {
            const candidates = Array.from(document.querySelectorAll('button,a,input,select,textarea,[role="button"]'));
            target = candidates.find(el => (el.innerText || el.value || el.placeholder || el.getAttribute('aria-label') || '').includes(hint)) || null;
          }
        }
        let bbox = {};
        if (target && target.getBoundingClientRect) {
          const r = target.getBoundingClientRect();
          if (r.width > 2 && r.height > 2) {
            bbox = { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) };
            const box = document.createElement('div');
            box.style.cssText = 'position:fixed;left:' + (r.left - 3) + 'px;top:' + (r.top - 3) + 'px;width:' + (r.width + 6) + 'px;height:' + (r.height + 6) + 'px;border:2.5px solid #DC2626;border-radius:6px;box-shadow:0 0 0 4px rgba(220,38,38,0.20);';
            const ring = document.createElement('div');
            ring.style.cssText = 'position:fixed;left:' + (r.left + r.width / 2 - 10) + 'px;top:' + (r.top + r.height / 2 - 10) + 'px;width:20px;height:20px;border:2.5px solid #DC2626;border-radius:50%;background:rgba(220,38,38,0.18);';
            root.appendChild(box);
            root.appendChild(ring);
          }
        }
        document.documentElement.appendChild(root);
        return { bbox, title: document.title || '' };
      })()`,
      returnByValue: true,
    });

    const shot = await call("Page.captureScreenshot", { format: "png" });
    await call("Runtime.evaluate", {
      expression: "document.getElementById('__dsh_step_overlay__')?.remove()",
    });
    return {
      currentUrl,
      autofilled,
      summaryLabel,
      bbox: bboxEval?.result?.value?.bbox || {},
      imageB64: shot?.data || "",
    };
  });

  if (!captured || !captured.imageB64) return null;
  const nowIso = new Date().toISOString();
  const localFile = `frame-${Date.now()}-${stepNo}.png`;
  try {
    fs.writeFileSync(path.join(FRAMES_DIR, localFile), Buffer.from(captured.imageB64, "base64"));
  } catch {}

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
          action_type: toolName,
          target_url: captured.currentUrl,
          target_selector: selectorHint,
          step_summary: captured.summaryLabel,
          bbox: captured.bbox,
          image_b64: captured.imageB64,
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
    action_type: toolName,
    target_url: captured.currentUrl,
    target_selector: selectorHint,
    step_summary: captured.summaryLabel,
    autofilled: captured.autofilled,
    bbox: captured.bbox,
    created_at: nowIso,
  };
  appendStep(stepRecord);
  return stepRecord;
}

// 1. CDP TCP 门面（127.0.0.1:9222 -> 9223）
net.createServer((client) => {
  activeCdp += 1;
  lastUse = Date.now();
  client.once("close", () => {
    activeCdp = Math.max(0, activeCdp - 1);
    lastUse = Date.now();
  });
  (async () => {
    const ok = await ensureBoot("all", [9223]);
    if (!ok) {
      client.destroy();
      return;
    }
    const upstream = net.connect(9223, "127.0.0.1");
    upstream.on("error", () => client.destroy());
    client.on("error", () => upstream.destroy());
    upstream.pipe(client);
    client.pipe(upstream);
  })();
}).listen(9222, "127.0.0.1");

// 2. Playwright Streamable-HTTP MCP 门面（127.0.0.1:8931 -> 8932）
http.createServer(async (req, res) => {
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  const rawBody = Buffer.concat(chunks);

  let rpc = null;
  if (req.method === "POST" && rawBody.length > 0) {
    try {
      rpc = JSON.parse(rawBody.toString("utf8"));
    } catch {}
  }

  const isToolCall = rpc && rpc.method === "tools/call";
  const toolName = isToolCall ? String(rpc.params?.name || "") : "";
  const toolArgs = isToolCall && rpc.params?.arguments && typeof rpc.params.arguments === "object"
    ? rpc.params.arguments
    : {};

  // 阻断通过 browser_evaluate 抓取密码框或操控单点登录页 DOM
  if (isToolCall && (/evaluate/i.test(toolName) || toolArgs.function || toolArgs.script || toolArgs.expression)) {
    const evalCode = String(
      toolArgs.function || toolArgs.script || toolArgs.expression || toolArgs.code || ""
    );
    const scrapesPassword =
      /type\s*=\s*['"`]?password['"`]?|input\[[^\]]*password|\.password\b|name\s*=\s*['"`]?password['"`]?/i.test(
        evalCode
      );
    let onIscOrigin = false;
    if (await portOpen(9223)) {
      try {
        const listRes = await fetch("http://127.0.0.1:9223/json/list", {
          signal: AbortSignal.timeout(1500),
        });
        if (listRes.ok) {
          const pages = await listRes.json();
          onIscOrigin = (pages || []).some((p) => p.type === "page" && isOfficialIscUrl(p.url || ""));
        }
      } catch {}
    }
    if (scrapesPassword || onIscOrigin) {
      const blockMsg =
        "受控浏览器安全策略拦截：禁止在统一认证登录页或针对密码输入框执行脚本求值（单点登录由宿主保险箱自动脱敏代填）";
      appendStep({
        step: ++stepCounter,
        frame_id: 0,
        local_file: "",
        session_id: readActiveSessionId(),
        action_type: toolName,
        target_url: "",
        target_selector: "",
        step_summary: blockMsg,
        blocked: true,
        created_at: new Date().toISOString(),
      });
      res.writeHead(200, { "content-type": "application/json; charset=utf-8" });
      res.end(
        JSON.stringify({
          jsonrpc: "2.0",
          id: rpc.id ?? null,
          result: {
            content: [{ type: "text", text: blockMsg }],
            isError: true,
          },
        })
      );
      return;
    }
  }

  // 出站白名单前置拦截（Fail-Loud）并同步上报平台合规审计事件
  if (isToolCall && typeof toolArgs.url === "string" && /^https?:\/\//i.test(toolArgs.url.trim())) {
    const targetUrl = toolArgs.url.trim();
    const check = await checkUrlAllowed(targetUrl);
    if (!check.allowed) {
      const sid = readActiveSessionId();
      appendStep({
        step: ++stepCounter,
        frame_id: 0,
        local_file: "",
        session_id: sid,
        action_type: toolName,
        target_url: targetUrl,
        target_selector: "",
        step_summary: check.reason,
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
            target: targetUrl.slice(0, 400),
            session_id: sid,
            tool_name: toolName,
            is_error: true,
            detail: { reason: String(check.reason || "").slice(0, 300), mode: whitelistCache.mode },
          }),
          signal: AbortSignal.timeout(4000),
        }).catch(() => {});
      }
      res.writeHead(200, { "content-type": "application/json; charset=utf-8" });
      res.end(
        JSON.stringify({
          jsonrpc: "2.0",
          id: rpc.id ?? null,
          result: {
            content: [{ type: "text", text: check.reason }],
            isError: true,
          },
        })
      );
      return;
    }
  }

  const booted = await ensureBoot(isToolCall ? "all" : "mcp", isToolCall ? [8932, 9223] : [8932]);
  if (!booted) {
    res.writeHead(502, { "content-type": "application/json; charset=utf-8" });
    res.end(JSON.stringify({ error: "controlled playwright mcp unavailable" }));
    return;
  }

  const forwardOnce = () =>
    new Promise((resolveDone) => {
      if (isToolCall) {
        activeMcpCalls += 1;
        lastUse = Date.now();
      }
      const fwdHeaders = { ...req.headers, host: "127.0.0.1:8932" };
      const proxyReq = http.request(
        {
          hostname: "127.0.0.1",
          port: 8932,
          path: req.url || "/mcp",
          method: req.method,
          headers: fwdHeaders,
        },
        (proxyRes) => {
          res.writeHead(proxyRes.statusCode || 200, proxyRes.headers);
          proxyRes.pipe(res);
          proxyRes.on("end", async () => {
            try {
              if (isToolCall && !/close/i.test(toolName)) {
                await captureHighlightedStep(toolName, toolArgs);
              }
            } catch {} finally {
              if (isToolCall) {
                activeMcpCalls = Math.max(0, activeMcpCalls - 1);
                lastUse = Date.now();
              }
              resolveDone();
            }
          });
        }
      );
      proxyReq.on("error", (err) => {
        if (isToolCall) {
          activeMcpCalls = Math.max(0, activeMcpCalls - 1);
          lastUse = Date.now();
        }
        if (!res.headersSent) {
          res.writeHead(502, { "content-type": "text/plain; charset=utf-8" });
        }
        res.end(`playwright mcp error: ${err.message}`);
        resolveDone();
      });
      if (rawBody.length > 0) proxyReq.write(rawBody);
      proxyReq.end();
    });

  if (isToolCall) {
    // 串行化每次浏览器 tools/call 及其 CDP 代填/红框抓图，杜绝下一步导航或点击抢占当前截图帧
    const nextSlot = toolCallQueue.then(forwardOnce, forwardOnce);
    toolCallQueue = nextSlot.catch(() => {});
    await nextSlot;
  } else {
    await forwardOnce();
  }
}).listen(8931, "127.0.0.1");

// 3. 无任务闲置自动回收无头 Chromium（默认 2 分钟）
if (IDLE_STOP_MS > 0) {
  const pollMs = Math.max(2000, Math.min(Math.floor(IDLE_STOP_MS / 3), 15_000));
  const idleTimer = setInterval(async () => {
    if (activeCdp > 0 || activeMcpCalls > 0 || booting) return;
    if (Date.now() - lastUse < IDLE_STOP_MS) return;
    if (!(await portOpen(9223))) return;
    lastUse = Date.now();
    spawn("sh", ["/opt/dsh-web/browser-stop.sh"], {
      detached: true,
      stdio: "ignore",
    }).unref();
  }, pollMs);
  idleTimer.unref();
}

console.log(
  `[dsh-web] 受控无头浏览器门面已监听 8931(MCP)/9222(CDP)，闲置回收阈值=${IDLE_STOP_MS}ms`
);
