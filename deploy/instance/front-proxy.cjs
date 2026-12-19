const crypto = require("crypto");
const fs = require("fs");
const http = require("http");
const https = require("https");
const path = require("path");

let httpProxy = null;
try {
  httpProxy = require("http-proxy");
} catch (err) {
  if (require.main === module) throw err;
}

const proxy = httpProxy
  ? httpProxy.createProxyServer({ ws: true, xfwd: false })
  : { web() {}, ws() {}, on() {} };
proxy.on("error", (error, req, res) => {
  if (res && res.writeHead && !res.headersSent) {
    try {
      res.writeHead(502, { "content-type": "text/plain; charset=utf-8" });
      res.end("bad gateway");
    } catch {}
  } else if (res && !res.writeHead && typeof res.destroy === "function") {
    try {
      res.destroy();
    } catch {}
  }
  console.error("[dsh-web] proxy", req && req.url, error.message);
});

const OWNER_USER = String(process.env.JUPYTERHUB_USER || "").trim();
const PLATFORM_URL = String(process.env.DSH_PLATFORM_URL || "").trim().replace(/\/+$/, "");
const PUBLIC_ORIGIN = String(process.env.DSH_PUBLIC_ORIGIN || "").trim().replace(/\/+$/, "");
const UPSTREAM_AUTHORITY = PUBLIC_ORIGIN.replace(/^https?:\/\//i, "").split("/")[0];

function loadAndUnlinkProxyHubToken() {
  const tokFile = String(process.env.DSH_PROXY_HUB_TOKEN_FILE || "").trim();
  if (tokFile) {
    try {
      const val = fs.readFileSync(tokFile, "utf8").trim();
      try {
        fs.unlinkSync(tokFile);
      } catch {}
      if (val) return val;
    } catch {}
  }
  return String(process.env.JUPYTERHUB_API_TOKEN || "").trim();
}

const HUB_TOKEN = loadAndUnlinkProxyHubToken();

let PUBLIC_HOST = "";
try {
  if (PUBLIC_ORIGIN) PUBLIC_HOST = new URL(PUBLIC_ORIGIN).host.toLowerCase();
} catch {}
const TRUSTED_HOSTS = new Set(
  [
    PUBLIC_HOST,
    ...String(process.env.DSH_TRUSTED_HOSTS || "")
      .split(",")
      .map((s) => s.trim().toLowerCase())
      .filter(Boolean),
  ].filter(Boolean)
);

function isAllowedOrigin(req) {
  const rawOrigin = req.headers.origin;
  if (!rawOrigin) return true;
  try {
    const originHost = new URL(String(rawOrigin)).host.toLowerCase();
    const reqHost = String(req.headers.host || "").trim().toLowerCase();
    if (reqHost && originHost === reqHost) return true;
    if (TRUSTED_HOSTS.has(originHost)) return true;
    // 允许同主机名不同负载均衡端口转发（如 ELB 80/443 -> 31081）
    const originName = originHost.split(":")[0];
    const reqName = reqHost.split(":")[0];
    const pubName = PUBLIC_HOST.split(":")[0];
    if (originName && (originName === reqName || (pubName && originName === pubName))) {
      return true;
    }
    return false;
  } catch {
    return false;
  }
}

function normalizeSubPath(rawSub) {
  let decoded = String(rawSub || "/");
  try {
    decoded = decodeURIComponent(decoded);
  } catch {
    // 非法百分号编码保留原样供后续归一化拦截
  }
  let norm = path.posix.normalize(decoded.startsWith("/") ? decoded : `/${decoded}`);
  if (norm.length > 1 && norm.endsWith("/")) {
    norm = norm.replace(/\/+$/, "") || "/";
  }
  return norm;
}

function splitUrlPath(rawUrl) {
  const full = String(rawUrl || "/");
  const pathname = full.split("?")[0] || "/";
  const m = pathname.match(/^(\/user\/[^/]+)(\/.*)?$/);
  if (m) {
    return {
      pathname,
      userPrefix: m[1],
      subPath: normalizeSubPath(m[2] || "/"),
    };
  }
  return {
    pathname,
    userPrefix: "",
    subPath: normalizeSubPath(pathname),
  };
}

function sendJson(res, statusCode, payload) {
  const body = JSON.stringify(payload);
  res.writeHead(statusCode, {
    "content-type": "application/json; charset=utf-8",
    "cache-control": "no-store",
    "x-content-type-options": "nosniff",
  });
  res.end(body);
}

function rejectSocketJson(socket, statusCode, statusText, payload) {
  try {
    const body = JSON.stringify(payload);
    socket.write(
      `HTTP/1.1 ${statusCode} ${statusText}\r\n` +
        "Content-Type: application/json; charset=utf-8\r\n" +
        `Content-Length: ${Buffer.byteLength(body)}\r\n` +
        "Connection: close\r\n\r\n" +
        body
    );
  } catch {}
  try {
    socket.destroy();
  } catch {}
}

function fetchInternalJson(targetUrl, headers = {}, timeoutMs = 2500) {
  return new Promise((resolve) => {
    let parsed;
    try {
      parsed = new URL(targetUrl);
    } catch {
      resolve(null);
      return;
    }
    const client = parsed.protocol === "https:" ? https : http;
    const req = client.request(
      parsed,
      {
        method: "GET",
        headers: {
          accept: "application/json",
          ...headers,
        },
        timeout: timeoutMs,
      },
      (resp) => {
        const status = resp.statusCode || 500;
        const chunks = [];
        let total = 0;
        resp.on("data", (chunk) => {
          total += chunk.length;
          if (total <= 65536) chunks.push(chunk);
        });
        resp.on("end", () => {
          if (status < 200 || status >= 300) {
            resolve(null);
            return;
          }
          try {
            const parsedBody = JSON.parse(Buffer.concat(chunks).toString("utf8"));
            resolve(parsedBody && typeof parsedBody === "object" ? parsedBody : null);
          } catch {
            resolve(null);
          }
        });
      }
    );
    req.on("error", () => resolve(null));
    req.on("timeout", () => {
      req.destroy();
      resolve(null);
    });
    req.end();
  });
}

// 15s 来访身份核验内存缓存：避免高频静态资源与 API 请求重复往返平台服务
const VISITOR_CACHE_TTL_MS = 15_000;
const VISITOR_CACHE_MAX = 512;
const visitorCache = new Map();
const visitorInflight = new Map();

function pruneVisitorCache(now) {
  if (visitorCache.size <= VISITOR_CACHE_MAX) return;
  for (const [k, v] of visitorCache.entries()) {
    if (now - v.ts > VISITOR_CACHE_TTL_MS) visitorCache.delete(k);
  }
  while (visitorCache.size > VISITOR_CACHE_MAX) {
    const oldest = visitorCache.keys().next().value;
    if (!oldest) break;
    visitorCache.delete(oldest);
  }
}

async function resolveVisitorIdentity(req) {
  const cookie = String(req.headers.cookie || "").trim();
  const auth = String(req.headers.authorization || "").trim();
  if (!cookie && !auth) {
    return { authenticated: false, username: "", isAdmin: false };
  }

  const { userPrefix } = splitUrlPath(req.url);
  const cacheKey = crypto
    .createHash("sha256")
    .update(`${userPrefix}\n${cookie}\n${auth}`)
    .digest("hex");

  const now = Date.now();
  const hit = visitorCache.get(cacheKey);
  if (hit && now - hit.ts < hit.ttl) {
    return hit.value;
  }

  if (visitorInflight.has(cacheKey)) {
    return visitorInflight.get(cacheKey);
  }

  const task = (async () => {
    try {
      // 1) 优先用 dsh-platform-session / Authorization 调平台 /api/whoami 核验真实身份与管理员角色
      if (PLATFORM_URL && (cookie.includes("dsh-platform-session") || auth)) {
        const hdrs = {};
        if (cookie) hdrs.cookie = cookie;
        if (auth) hdrs.authorization = auth;
        const me = await fetchInternalJson(`${PLATFORM_URL}/api/whoami`, hdrs, 2500);
        if (me && typeof me.username === "string" && me.username.trim()) {
          const username = me.username.trim();
          const roles = Array.isArray(me.roles) ? me.roles : [];
          const isAdmin = Boolean(me.is_admin || roles.includes("platform-admin"));
          const res = { authenticated: true, username, isAdmin };
          pruneVisitorCache(Date.now());
          visitorCache.set(cacheKey, { value: res, ts: Date.now(), ttl: VISITOR_CACHE_TTL_MS });
          return res;
        }
      }

      // 2) 优先探测本机 1ms standaloneproxy 已验签的 Hub OAuth Cookie 身份：
      //    属主正常访问直接命中返回，彻底消除无 dsh-platform-session 时误刷 /api/internal/verify-inspector 403
      if (cookie) {
        const probePath = `${userPrefix || ""}/__dsh_hub_visitor__`;
        const hubProbe = await fetchInternalJson(
          `http://127.0.0.1:8889${probePath.startsWith("/") ? probePath : `/${probePath}`}`,
          {
            cookie,
            host: req.headers.host || PUBLIC_HOST || "127.0.0.1:8889",
          },
          1800
        );
        if (hubProbe && hubProbe.authenticated && hubProbe.username) {
          const username = String(hubProbe.username).trim();
          const roles = Array.isArray(hubProbe.roles) ? hubProbe.roles : [];
          const groups = Array.isArray(hubProbe.groups) ? hubProbe.groups : [];
          let isAdmin = Boolean(
            hubProbe.admin ||
              roles.includes("platform-admin") ||
              roles.includes("admin") ||
              groups.includes("platform-admin")
          );
          // 仅当真正出现跨人访问（访客 !== 属主）且本机未判定管理员时，才向平台核验巡检授权
          if (!isAdmin && OWNER_USER && username !== OWNER_USER && PLATFORM_URL) {
            const hdrs = { cookie };
            if (HUB_TOKEN) hdrs.authorization = `token ${HUB_TOKEN}`;
            const checkUrl =
              `${PLATFORM_URL}/api/internal/verify-inspector?owner=${encodeURIComponent(OWNER_USER)}` +
              `&inspector=${encodeURIComponent(username)}&username=${encodeURIComponent(username)}`;
            const pCheck = await fetchInternalJson(checkUrl, hdrs, 2000);
            if (pCheck) {
              isAdmin = Boolean(pCheck.is_admin || pCheck.inspect_mode || pCheck.allowed);
            }
          }
          const res = { authenticated: true, username, isAdmin };
          pruneVisitorCache(Date.now());
          visitorCache.set(cacheKey, { value: res, ts: Date.now(), ttl: VISITOR_CACHE_TTL_MS });
          return res;
        }
      }

      // 3) 仅在携带平台会话 Cookie 且前述探针未命中的跨实例巡检场景，兜底调用 /api/internal/verify-inspector
      if (PLATFORM_URL && cookie && cookie.includes("dsh-platform-session")) {
        const hdrs = { cookie };
        if (HUB_TOKEN) hdrs.authorization = `token ${HUB_TOKEN}`;
        if (OWNER_USER) hdrs["x-dsh-owner"] = OWNER_USER;
        const q = OWNER_USER ? `?owner=${encodeURIComponent(OWNER_USER)}` : "";
        const verified = await fetchInternalJson(
          `${PLATFORM_URL}/api/internal/verify-inspector${q}`,
          hdrs,
          2500
        );
        const vUser = String(
          verified?.username || verified?.inspector || verified?.visitor || ""
        ).trim();
        if (verified && vUser) {
          const roles = Array.isArray(verified.roles) ? verified.roles : [];
          const isAdmin = Boolean(
            verified.is_admin || verified.inspect_mode || roles.includes("platform-admin")
          );
          const res = { authenticated: true, username: vUser, isAdmin };
          pruneVisitorCache(Date.now());
          visitorCache.set(cacheKey, { value: res, ts: Date.now(), ttl: VISITOR_CACHE_TTL_MS });
          return res;
        }
      }

      const anon = { authenticated: false, username: "", isAdmin: false };
      visitorCache.set(cacheKey, { value: anon, ts: Date.now(), ttl: 600 });
      return anon;
    } finally {
      visitorInflight.delete(cacheKey);
    }
  })();

  visitorInflight.set(cacheKey, task);
  return task;
}

// 管理员跨实例巡检审计留痕（同一管理员 10 分钟内进入不重复刷屏，首次进入立即异步上报）
const reportedInspectors = new Map();
const AUDIT_DEDUP_TTL_MS = 10 * 60 * 1000;

function reportAdminInspectAudit(inspector, req) {
  if (!PLATFORM_URL || !inspector || !OWNER_USER) return;
  const now = Date.now();
  const lastTs = reportedInspectors.get(inspector) || 0;
  if (now - lastTs < AUDIT_DEDUP_TTL_MS) return;
  reportedInspectors.set(inspector, now);

  try {
    const verifyUrl =
      `${PLATFORM_URL}/api/internal/verify-inspector?target_user=${encodeURIComponent(OWNER_USER)}` +
      `&inspector=${encodeURIComponent(inspector)}`;
    const headers = {};
    if (HUB_TOKEN) headers.authorization = `token ${HUB_TOKEN}`;
    if (req && req.headers && req.headers.cookie) headers.cookie = req.headers.cookie;
    void fetchInternalJson(verifyUrl, headers, 4000);
  } catch {}
}

function checkInspectGuardrail(methodRaw, rawPath, subPath, isUpgrade = false) {
  const readonlyPostPaths =
    checkInspectGuardrail._readonlyPostPaths ||
    (checkInspectGuardrail._readonlyPostPaths = new Set([
      // Univer 瞬态只读页图、缓冲关闭与权限查询
      "/univer-api/buffer-close",
      "/univer-api/buffer-pages",
      "/universer-api/authz/-/object/-/batch_allowed",
      // DSH 0.3.0 客户端只读 Typert RPC（严禁放入 create/prompt/rename/fork/selectModel/cancel/set/unset/mutate/delete/archive 等任何写操作）
      "/api/dynamicCordisRunner/inventory",
      "/api/dynamicCordisRunner/syncInspectManifest",
      "/api/remoteConnection/status",
      "/api/remoteAccess/follow",
      "/api/session/list",
      "/api/session/search",
      "/api/session/events",
      "/api/session/projections",
      "/api/session/state",
      "/api/session/wait",
      "/api/session/follow",
      "/api/session/control",
      "/api/session/assistantOutput",
      "/api/session/attachment",
      "/api/settings/describe",
      "/api/settings/catalog",
      "/api/schedule/catalog",
      "/api/commands/list",
      "/api/skills/list",
      "/api/workspace/list",
      "/api/workspaceFiles/list",
      "/api/workspaceFiles/stat",
      "/api/workspaceFiles/read",
      "/api/workspaceFiles/readBytes",
      "/api/workspaceFiles/search",
      "/api/workspaceFiles/canOpen",
      "/api/workspaceFiles/applications",
      "/api/job/list",
      "/api/job/follow",
      "/api/speechToText/catalog",
      "/api/speechToText/follow",
      "/api/agentPresets/list",
      "/api/agentPresets/get",
      "/api/agentPresets/resolve",
    ]));
  const method = String(methodRaw || "GET").toUpperCase();
  const isReadMethod = method === "GET" || method === "HEAD";

  // 1) 拦截一切含 terminal 字样的终端 HTTP/WebSocket RPC 与路由（仅放行非 WS 升级的静态 /plugins/ 前端 JS 资源打包拉取，避免 combo 模块名误伤）
  const isStaticPluginAssetGet =
    !isUpgrade &&
    isReadMethod &&
    (subPath === "/plugins" ||
      subPath === "/plugins/" ||
      /^\/plugins\/.*\.(?:m?js|css|json|map|svg|png|woff2?)$/i.test(subPath));
  if (!isStaticPluginAssetGet && (/terminal/i.test(rawPath) || /terminal/i.test(subPath))) {
    return {
      blocked: true,
      reason: "terminal_disabled_in_inspect_mode",
      message: "管理员只读巡检模式下已硬拦截终端访问",
    };
  }

  // 2) 拦截受控浏览器实时手登交互口与活动接管口
  if (
    subPath === "/api/dsh-web-browser/active-session" ||
    subPath === "/api/dsh-web-browser/interact" ||
    subPath.startsWith("/api/dsh-web-browser/interact/")
  ) {
    return {
      blocked: true,
      reason: "browser_interact_disabled_in_inspect_mode",
      message: "管理员只读巡检模式下禁止接管或操作成员受控浏览器",
    };
  }

  // 3) 拦截内网 SSO 与邮箱凭据口（零口令/会话泄露与改动）
  if (subPath === "/api/dsh-sgcc-sso" || subPath.startsWith("/api/dsh-sgcc-sso/")) {
    return {
      blocked: true,
      reason: "sso_credentials_disabled_in_inspect_mode",
      message: "管理员只读巡检模式下禁止访问或修改成员内网认证凭据",
    };
  }

  // 4) 拦截 Univer 在线套件一切写保存/动作接口（只读巡检仅放行全部 editable 参数均为 false/0 的瞬态缓冲查看、buffer-pages 瞬态页图与 buffer-close）
  let isReadOnlyBufferOpen = false;
  if (subPath === "/univer-api/buffer-open") {
    try {
      const parsedBufferUrl = new URL(String(rawPath || "/"), "http://localhost");
      const editableVals = parsedBufferUrl.searchParams
        .getAll("editable")
        .map((v) => String(v || "").trim().toLowerCase());
      isReadOnlyBufferOpen =
        editableVals.length > 0 && editableVals.every((v) => v === "false" || v === "0");
    } catch {
      isReadOnlyBufferOpen = false;
    }
  }
  const isUniverAuthzQuery =
    method === "POST" &&
    (subPath === "/universer-api/authz/-/object/-/batch_allowed" ||
      /^\/uf\/[^/]+\/universer-api\/authz\/-\/object\/-\/batch_allowed$/.test(subPath));
  if (
    subPath === "/univer-api/office-save" ||
    subPath === "/univer-api/worktree-action" ||
    subPath === "/univer-api/office-reload" ||
    subPath === "/univer-api/buffer-export" ||
    (subPath === "/univer-api/buffer-open" && !isReadOnlyBufferOpen) ||
    (subPath !== "/univer-api/buffer-pages" &&
      /^\/univer-api\/.*(save|write|import|create|new|delete|remove|patch|put|action)/i.test(subPath)) ||
    (!isReadMethod &&
      !isUniverAuthzQuery &&
      (subPath === "/uf" ||
        subPath.startsWith("/uf/") ||
        subPath === "/univer-viewer" ||
        subPath.startsWith("/univer-viewer/")))
  ) {
    return {
      blocked: true,
      reason: "univer_write_disabled_in_inspect_mode",
      message: "管理员只读巡检模式下禁止保存或修改成员办公文档",
    };
  }

  // 5) 管理员只读巡检模式：除显式只读白名单外，默认拒绝一切非 GET/HEAD 写删请求（防未登记原生/插件 POST 写逃逸）
  if (!isReadMethod) {
    const isInspectSafePost =
      method === "POST" &&
      (readonlyPostPaths.has(subPath) || isReadOnlyBufferOpen || isUniverAuthzQuery);
    if (!isInspectSafePost) {
      return {
        blocked: true,
        reason: "workspace_write_disabled_in_inspect_mode",
        message: "管理员只读巡检模式下禁止新建、上传、编辑或删除成员数据",
      };
    }
  }

  return { blocked: false, reason: "", message: "" };
}

const TRACE_EXPORT_SUBPATH = "/api/dsh-web-nav/session-trace/export";
const DSH_UPSTREAM_PORT =
  Number.parseInt(String(process.env.DSH_UPSTREAM_PORT || "3080"), 10) || 3080;
const UPSTREAM_COOKIE_FILE =
  String(process.env.DSH_UPSTREAM_COOKIE_FILE || "").trim() || "/tmp/.dsh-upstream-cookie";
let cachedUpstreamCookie = "";
let cachedUpstreamCookieMtimeMs = -1;

function readUpstreamCookie(cookieFile = UPSTREAM_COOKIE_FILE) {
  const target = String(cookieFile || "").trim();
  if (!target) return "";
  try {
    const st = fs.statSync(target);
    if (
      target === UPSTREAM_COOKIE_FILE &&
      cachedUpstreamCookie &&
      st.mtimeMs === cachedUpstreamCookieMtimeMs
    ) {
      return cachedUpstreamCookie;
    }
    const val = fs.readFileSync(target, "utf8").trim();
    if (val) {
      if (target === UPSTREAM_COOKIE_FILE) {
        cachedUpstreamCookie = val;
        cachedUpstreamCookieMtimeMs = st.mtimeMs;
      }
      return val;
    }
  } catch {}
  return "";
}

function buildUpstreamTraceUrl(rawUrl) {
  const full = String(rawUrl || "");
  const qIdx = full.indexOf("?");
  const query = qIdx >= 0 ? full.slice(qIdx) : "";
  return `${TRACE_EXPORT_SUBPATH}${query}`;
}

const INTERNAL_VISITOR_HEADERS = [
  "x-dsh-visitor-admin",
  "x-dsh-visitor-user",
  "x-dsh-inspect-mode",
];

function stripSpoofedVisitorHeaders(headers) {
  if (!headers || typeof headers !== "object") return;
  for (const key of Object.keys(headers)) {
    if (INTERNAL_VISITOR_HEADERS.includes(String(key).toLowerCase())) {
      delete headers[key];
    }
  }
}

function checkTraceExportAccess(subPath, identity) {
  if (subPath !== TRACE_EXPORT_SUBPATH) {
    return { allowed: true, status: 200, code: "", error: "" };
  }
  if (!identity || !identity.authenticated) {
    return {
      allowed: false,
      status: 401,
      code: "unauthorized",
      error: "请先登录后再导出会话诊断轨迹",
    };
  }
  if (!identity.isAdmin) {
    return {
      allowed: false,
      status: 403,
      code: "admin_only_trace_export",
      error: "会话诊断轨迹导出仅对平台管理员开放",
    };
  }
  return { allowed: true, status: 200, code: "", error: "" };
}

function verifyInstanceSession(req) {
  return new Promise((resolve) => {
    const cookie = req.headers.cookie || "";
    const auth = req.headers.authorization || "";
    if (!cookie && !auth) {
      resolve(false);
      return;
    }
    const prefix = (req.url || "/").split("browser/")[0] || "/";
    const headers = { host: req.headers.host || PUBLIC_HOST || "127.0.0.1:8889" };
    if (cookie) headers.cookie = cookie;
    if (auth) headers.authorization = auth;
    const probe = http.request(
      {
        hostname: "127.0.0.1",
        port: 8889,
        path: prefix,
        method: "GET",
        headers,
        timeout: 4000,
      },
      (resp) => {
        resp.destroy();
        const code = resp.statusCode || 500;
        const loc = String(resp.headers.location || "");
        if (code === 401 || code === 403) {
          resolve(false);
          return;
        }
        if (code >= 300 && code < 400 && /\/hub\/(login|api\/oauth2)/i.test(loc)) {
          resolve(false);
          return;
        }
        resolve(code < 500);
      }
    );
    probe.on("error", () => resolve(false));
    probe.on("timeout", () => {
      probe.destroy();
      resolve(false);
    });
    probe.end();
  });
}

const server = http.createServer(async (req, res) => {
  stripSpoofedVisitorHeaders(req.headers);
  const { pathname, subPath } = splitUrlPath(req.url);

  // 屏蔽内部身份探针被外部直接访问
  if (subPath === "/__dsh_hub_visitor__") {
    res.writeHead(404, { "content-type": "text/plain; charset=utf-8" });
    res.end("not found");
    return;
  }

  // 历史人机交互远程画面路由（/browser/*）已随 Platform 2.0 彻底退役，未授权回 403，已授权回 410
  if (/\/browser\//.test(pathname)) {
    const ok = await verifyInstanceSession(req);
    if (!ok) {
      res.writeHead(403, { "content-type": "text/plain; charset=utf-8" });
      res.end("forbidden");
      return;
    }
    sendJson(res, 410, {
      error:
        "人机交互远程浏览器已退役，请使用绑定「受控网页自动化」的数字员工并通过「网页操作」面板查看逐帧留痕",
    });
    return;
  }

  if (!isAllowedOrigin(req)) {
    res.writeHead(403, { "content-type": "text/plain; charset=utf-8" });
    res.end("cross-origin request blocked");
    return;
  }

  // 放行 Hub OAuth 回调与静态 Web Manifest，避免阻断初次握手
  if (subPath.startsWith("/oauth_callback") || subPath === "/manifest.webmanifest") {
    proxy.web(req, res, { target: "http://127.0.0.1:8889" });
    return;
  }

  let identity = await resolveVisitorIdentity(req);

  // 对轨迹导出接口：若仅通过本机 Hub Cookie 认证但尚未判定管理员，向平台补充核验一次管理员角色，避免自身容器误拒（严禁原地修改共享缓存对象）
  if (
    subPath === TRACE_EXPORT_SUBPATH &&
    identity.authenticated &&
    !identity.isAdmin &&
    PLATFORM_URL &&
    identity.username
  ) {
    const hdrs = {};
    if (req.headers.cookie) hdrs.cookie = req.headers.cookie;
    if (HUB_TOKEN) hdrs.authorization = `token ${HUB_TOKEN}`;
    const checkUrl =
      `${PLATFORM_URL}/api/internal/verify-inspector?owner=${encodeURIComponent(OWNER_USER || identity.username)}` +
      `&inspector=${encodeURIComponent(identity.username)}&username=${encodeURIComponent(identity.username)}`;
    const pCheck = await fetchInternalJson(checkUrl, hdrs, 2000);
    if (pCheck && pCheck.is_admin === true) {
      identity = { ...identity, isAdmin: true };
    }
  }

  const traceAccess = checkTraceExportAccess(subPath, identity);
  if (!traceAccess.allowed) {
    sendJson(res, traceAccess.status, {
      ok: false,
      code: traceAccess.code,
      error: traceAccess.error,
    });
    return;
  }

  if (
    identity.authenticated &&
    OWNER_USER &&
    identity.username &&
    identity.username !== OWNER_USER &&
    !identity.isAdmin
  ) {
    sendJson(res, 403, {
      code: "forbidden_cross_user",
      error: "禁止跨账号访问其他成员的工作空间实例",
    });
    return;
  }

  const inspectMode = Boolean(
    identity.authenticated &&
      OWNER_USER &&
      identity.username &&
      identity.username !== OWNER_USER &&
      identity.isAdmin
  );

  // 本机只读巡检状态查询接口（支持 /api/dsh-web-inspect/status 与 /user/<u_enc>/api/dsh-web-inspect/status）
  if (subPath === "/api/dsh-web-inspect/status") {
    const method = String(req.method || "GET").toUpperCase();
    if (method !== "GET" && method !== "HEAD") {
      sendJson(res, 405, { error: "method not allowed" });
      return;
    }
    if (!identity.authenticated) {
      const sessionOk = await verifyInstanceSession(req);
      if (!sessionOk) {
        sendJson(res, 401, { error: "unauthorized" });
        return;
      }
      sendJson(res, 200, { inspect_mode: false, owner: OWNER_USER });
      return;
    }
    if (inspectMode) {
      reportAdminInspectAudit(identity.username, req);
      sendJson(res, 200, {
        inspect_mode: true,
        owner: OWNER_USER,
        inspector: identity.username,
      });
      return;
    }
    sendJson(res, 200, {
      inspect_mode: false,
      owner: OWNER_USER || identity.username,
    });
    return;
  }

  if (inspectMode) {
    reportAdminInspectAudit(identity.username, req);
    const guard = checkInspectGuardrail(req.method, req.url || pathname, subPath);
    if (guard.blocked) {
      sendJson(res, 403, {
        code: "inspect_readonly",
        reason: guard.reason,
        inspect_mode: true,
        owner: OWNER_USER,
        inspector: identity.username,
        error: guard.message,
      });
      return;
    }
  } else if (
    identity.authenticated &&
    (!OWNER_USER || identity.username === OWNER_USER) &&
    !BACKGROUND_TELEMETRY_SUBPATHS.has(subPath)
  ) {
    recordHumanActivity();
  }

  if (identity.authenticated) {
    req.headers["x-dsh-visitor-user"] = identity.username;
    req.headers["x-dsh-visitor-admin"] = identity.isAdmin ? "1" : "0";
    if (inspectMode) {
      req.headers["x-dsh-inspect-mode"] = "1";
    }
  }

  // 已通过 front-proxy 严格管理员验权的会话轨迹导出请求直连本容器 DSH 上游，
  // 避免管理员首次从 /ops#audit 跨人导出时被 standaloneproxy 302 导向 Hub OAuth 导致 fetch 失败。
  // 重要：上游 BrowserAuth 将 cookie 名与签名绑定到 req.headers.host（即 start.sh 签发 /tmp/.dsh-upstream-cookie 时的 AUTHORITY），
  // 因此必须显式保持 Host=UPSTREAM_AUTHORITY 且 changeOrigin: false，防止 http-proxy 改写成 127.0.0.1:3080 导致 401。
  if (subPath === TRACE_EXPORT_SUBPATH) {
    const method = String(req.method || "GET").toUpperCase();
    if (method !== "GET") {
      sendJson(res, 405, { ok: false, error: "method not allowed" });
      return;
    }
    const upstreamCookie = readUpstreamCookie();
    if (!upstreamCookie) {
      sendJson(res, 503, {
        ok: false,
        code: "upstream_not_ready",
        error: "成员工作台服务尚未就绪，请稍后重试",
      });
      return;
    }
    req.url = buildUpstreamTraceUrl(req.url);
    if (UPSTREAM_AUTHORITY) {
      req.headers.host = UPSTREAM_AUTHORITY;
    }
    req.headers.cookie = upstreamCookie;
    delete req.headers.authorization;
    delete req.headers.origin;
    delete req.headers.referer;
    proxy.web(req, res, {
      target: `http://127.0.0.1:${DSH_UPSTREAM_PORT}`,
      changeOrigin: false,
    });
    return;
  }

  proxy.web(req, res, { target: "http://127.0.0.1:8889" });
});

const BACKGROUND_TELEMETRY_SUBPATHS = new Set([
  "/healthz",
  "/plugins/dsh-compaction-weave/rpc",
  "/api/dsh-web-recover/ping",
  "/api/dsh-web-inspect/status",
  "/api/dsh-web-browser/status",
]);

const HUMAN_ACTIVITY_FILE =
  process.env.DSH_HUMAN_ACTIVITY_FILE || "/tmp/dsh-last-human-activity";
const HUMAN_ACTIVITY_THROTTLE_MS = Math.max(
  1000,
  Number(process.env.DSH_HUMAN_ACTIVITY_THROTTLE_MS || 15000) || 15000
);
let lastHumanActivityWrittenMs = 0;

function recordHumanActivity(nowMs = Date.now(), filePath = HUMAN_ACTIVITY_FILE) {
  if (nowMs - lastHumanActivityWrittenMs < HUMAN_ACTIVITY_THROTTLE_MS && filePath === HUMAN_ACTIVITY_FILE) {
    return false;
  }
  if (filePath === HUMAN_ACTIVITY_FILE) {
    lastHumanActivityWrittenMs = nowMs;
  }
  try {
    require("node:fs").writeFileSync(filePath, `${new Date(nowMs).toISOString()}\n`, "utf8");
    return true;
  } catch {
    return false;
  }
}

function parseSupervisedPids(rawSpec) {
  return String(rawSpec || "")
    .split(",")
    .map((s) => Number.parseInt(s.trim(), 10))
    .filter((n) => Number.isInteger(n) && n > 1);
}

function startSupervisedPidMonitor(rawSpec, opts = {}) {
  const pids = parseSupervisedPids(rawSpec);
  if (!pids.length) return null;
  const intervalMs = Math.max(200, Number(opts.intervalMs) || 2000);
  const checkPid = typeof opts.checkPid === "function" ? opts.checkPid : (pid) => process.kill(pid, 0);
  const onDead =
    typeof opts.onDead === "function"
      ? opts.onDead
      : (pid) => {
          console.error(
            `[dsh-web] 关键子进程 (pid=${pid}) 已退出，front-proxy 立即退出以触发容器健康自愈`
          );
          process.exit(1);
        };
  const timer = setInterval(() => {
    for (const pid of pids) {
      try {
        checkPid(pid);
      } catch (err) {
        if (err && err.code === "ESRCH") {
          clearInterval(timer);
          onDead(pid);
          return;
        }
      }
    }
  }, intervalMs);
  return timer;
}

server.on("upgrade", async (req, socket, head) => {
  socket.on("error", () => {});
  try {
    stripSpoofedVisitorHeaders(req.headers);
    const { pathname, subPath } = splitUrlPath(req.url);
    if (/\/browser\//.test(pathname)) {
      if (!socket.destroyed && socket.writable) {
        socket.write("HTTP/1.1 410 Gone\r\nConnection: close\r\n\r\n");
      }
      socket.destroy();
      return;
    }
    if (!isAllowedOrigin(req)) {
      if (!socket.destroyed && socket.writable) {
        socket.write("HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n");
      }
      socket.destroy();
      return;
    }

    const identity = await resolveVisitorIdentity(req);
    if (socket.destroyed || !socket.writable) return;

    if (
      identity.authenticated &&
      OWNER_USER &&
      identity.username &&
      identity.username !== OWNER_USER &&
      !identity.isAdmin
    ) {
      rejectSocketJson(socket, 403, "Forbidden", {
        code: "forbidden_cross_user",
        error: "禁止跨账号连接其他成员的工作空间实例",
      });
      return;
    }

    const inspectMode = Boolean(
      identity.authenticated &&
        OWNER_USER &&
        identity.username &&
        identity.username !== OWNER_USER &&
        identity.isAdmin
    );

    if (inspectMode) {
      reportAdminInspectAudit(identity.username, req);
      const guard = checkInspectGuardrail("GET", req.url || pathname, subPath, true);
      if (guard.blocked) {
        rejectSocketJson(socket, 403, "Forbidden", {
          code: "inspect_readonly",
          reason: guard.reason,
          inspect_mode: true,
          error: guard.message,
        });
        return;
      }
    } else if (identity.authenticated && (!OWNER_USER || identity.username === OWNER_USER)) {
      recordHumanActivity();
    }

    if (identity.authenticated) {
      req.headers["x-dsh-visitor-user"] = identity.username;
      req.headers["x-dsh-visitor-admin"] = identity.isAdmin ? "1" : "0";
      if (inspectMode) {
        req.headers["x-dsh-inspect-mode"] = "1";
      }
    }

    if (socket.destroyed || !socket.writable) return;
    proxy.ws(req, socket, head, { target: "http://127.0.0.1:8889" });
  } catch (err) {
    console.error("[dsh-web] ws upgrade error", req && req.url, err && err.message);
    try {
      socket.destroy();
    } catch {}
  }
});

if (require.main === module) {
  startSupervisedPidMonitor(process.env.DSH_SUPERVISE_PIDS);
  server.listen(8888, "0.0.0.0");
}

module.exports = {
  server,
  splitUrlPath,
  stripSpoofedVisitorHeaders,
  checkTraceExportAccess,
  buildUpstreamTraceUrl,
  readUpstreamCookie,
  UPSTREAM_AUTHORITY,
  checkInspectGuardrail,
  resolveVisitorIdentity,
  parseSupervisedPids,
  startSupervisedPidMonitor,
  recordHumanActivity,
};
