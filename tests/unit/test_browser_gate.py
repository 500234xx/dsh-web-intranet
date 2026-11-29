"""受控浏览器门面 browser-gate.mjs 断连与空响应体 400 会话自愈单元测试。"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path


def test_browser_gate_auto_heals_empty_400_stale_mcp_session(tmp_path: Path):
    """验证上游 @playwright/mcp 重启后对旧 Mcp-Session-Id 返回 HTTP 400 空响应体 '' 时，
    browser-gate.mjs 能透明重握手换取新上游 Session、重放 tools/call 并对客户端保持原 Session ID 不变。
    """
    repo_root = Path(__file__).resolve().parents[2]
    gate_src = (repo_root / "deploy/instance/browser-gate.mjs").read_text(encoding="utf-8")
    assert "isStaleMcpSessionResponse" in gate_src

    harness = tmp_path / "run_gate_test.mjs"
    harness.write_text(
        r"""
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import path from "node:path";
import { pathToFileURL } from "node:url";

const [gateOrigPath, workDir] = process.argv.slice(2);

function getFreePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.listen(0, "127.0.0.1", () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
    srv.on("error", reject);
  });
}

const pMcpListen = await getFreePort();
const pMcpUp = await getFreePort();
const pCdpListen = await getFreePort();
const pCdpUp = await getFreePort();

// 模拟 CDP 9223 端口在线（/json/list 返回空页面列表）
const mockCdp = http.createServer((req, res) => {
  res.writeHead(200, { "content-type": "application/json" });
  res.end("[]");
});
await new Promise((r) => mockCdp.listen(pCdpUp, "127.0.0.1", r));

// 模拟真实 @playwright/mcp Streamable-HTTP：未知 sessionId 返回 HTTP 400 且响应体为空字符串 ''
let generation = 1;
const activeSessions = new Set();
const upstreamLog = [];

const mockMcp = http.createServer(async (req, res) => {
  const chunks = [];
  for await (const c of req) chunks.push(c);
  const bodyStr = Buffer.concat(chunks).toString("utf8");
  const rpc = bodyStr ? JSON.parse(bodyStr) : {};
  const sid = String(req.headers["mcp-session-id"] || "").trim();
  upstreamLog.push({ method: rpc.method || req.method, sid, generation });

  if (rpc.method === "initialize") {
    const newSid = `up-sid-gen${generation}`;
    activeSessions.add(newSid);
    res.writeHead(200, {
      "content-type": "application/json",
      "mcp-session-id": newSid,
    });
    res.end(
      JSON.stringify({
        jsonrpc: "2.0",
        id: rpc.id,
        result: { protocolVersion: "2024-11-05", serverInfo: { name: "mock-playwright-mcp" } },
      })
    );
    return;
  }

  if (!sid || !activeSessions.has(sid)) {
    // 精确复现真实 @playwright/mcp 重启后收到旧 Mcp-Session-Id 的行为：HTTP 400 + 空响应体 ''
    res.writeHead(400);
    res.end("");
    return;
  }

  if (rpc.method === "notifications/initialized") {
    res.writeHead(202);
    res.end("");
    return;
  }

  if (rpc.method === "tools/call") {
    res.writeHead(200, {
      "content-type": "application/json",
      "mcp-session-id": sid,
    });
    res.end(
      JSON.stringify({
        jsonrpc: "2.0",
        id: rpc.id,
        result: {
          content: [{ type: "text", text: `ok:${rpc.params?.name}@${sid}` }],
          isError: false,
        },
      })
    );
    return;
  }

  res.writeHead(200, { "content-type": "application/json", "mcp-session-id": sid });
  res.end(JSON.stringify({ jsonrpc: "2.0", id: rpc.id, result: { tools: [] } }));
});
await new Promise((r) => mockMcp.listen(pMcpUp, "127.0.0.1", r));

// 基于真实 browser-gate.mjs 源码替换临时测试端口与状态目录启动门面
const stateDir = path.join(workDir, "state");
let src = fs.readFileSync(gateOrigPath, "utf8");
src = src
  .replaceAll('"/tmp/dsh-browser"', JSON.stringify(stateDir))
  .replaceAll("8931", String(pMcpListen))
  .replaceAll("8932", String(pMcpUp))
  .replaceAll("9222", String(pCdpListen))
  .replaceAll("9223", String(pCdpUp));

process.env.DSH_BROWSER_IDLE_MS = "0";
const patchedGate = path.join(workDir, "browser-gate.test.mjs");
fs.writeFileSync(patchedGate, src, "utf8");
await import(pathToFileURL(patchedGate).href);

// 等待门面端口就绪
for (let i = 0; i < 30; i++) {
  const open = await new Promise((r) => {
    const s = net.connect(pMcpListen, "127.0.0.1");
    s.once("connect", () => { s.destroy(); r(true); });
    s.once("error", () => { s.destroy(); r(false); });
  });
  if (open) break;
  await new Promise((r) => setTimeout(r, 50));
}

// 1. 首次握手获取客户端 Session ID
const rInit = await fetch(`http://127.0.0.1:${pMcpListen}/mcp`, {
  method: "POST",
  headers: {
    "Content-Type": "application/json",
    Accept: "application/json, text/event-stream",
  },
  body: JSON.stringify({
    jsonrpc: "2.0",
    id: 1,
    method: "initialize",
    params: { protocolVersion: "2024-11-05", capabilities: {}, clientInfo: { name: "pytest", version: "1.0" } },
  }),
});
if (rInit.status !== 200) throw new Error(`init failed: ${rInit.status}`);
const clientSid = rInit.headers.get("mcp-session-id");
if (clientSid !== "up-sid-gen1") throw new Error(`unexpected initial sid: ${clientSid}`);

// 2. 模拟 @playwright/mcp 进程被强杀并由 ensureBoot 重新拉起（清空上游内存会话，进入 gen2）
activeSessions.clear();
generation = 2;

// 3. 客户端继续携带旧 clientSid 发起 tools/call：上游首轮返回 400 ''，门面必须自愈重绑并成功返回 200
const rCall1 = await fetch(`http://127.0.0.1:${pMcpListen}/mcp`, {
  method: "POST",
  headers: {
    "Content-Type": "application/json",
    Accept: "application/json, text/event-stream",
    "Mcp-Session-Id": clientSid,
  },
  body: JSON.stringify({
    jsonrpc: "2.0",
    id: 2,
    method: "tools/call",
    params: { name: "browser_snapshot", arguments: {} },
  }),
});
const call1Body = await rCall1.json();
if (rCall1.status !== 200) {
  throw new Error(`expected 200 after empty-400 heal, got ${rCall1.status}: ${JSON.stringify(call1Body)}`);
}
if (rCall1.headers.get("mcp-session-id") !== clientSid) {
  throw new Error(`client session header mutated: ${rCall1.headers.get("mcp-session-id")} !== ${clientSid}`);
}
if (call1Body?.result?.content?.[0]?.text !== "ok:browser_snapshot@up-sid-gen2") {
  throw new Error(`unexpected healed payload: ${JSON.stringify(call1Body)}`);
}

// 4. 后续请求复用已重绑映射，一次直达 gen2 会话不再触发重握手
const logLenBefore = upstreamLog.length;
const rCall2 = await fetch(`http://127.0.0.1:${pMcpListen}/mcp`, {
  method: "POST",
  headers: {
    "Content-Type": "application/json",
    Accept: "application/json, text/event-stream",
    "Mcp-Session-Id": clientSid,
  },
  body: JSON.stringify({
    jsonrpc: "2.0",
    id: 3,
    method: "tools/call",
    params: { name: "browser_tabs", arguments: {} },
  }),
});
const call2Body = await rCall2.json();
if (rCall2.status !== 200 || call2Body?.result?.content?.[0]?.text !== "ok:browser_tabs@up-sid-gen2") {
  throw new Error(`subsequent call failed: ${rCall2.status} ${JSON.stringify(call2Body)}`);
}
if (upstreamLog.length - logLenBefore !== 1) {
  throw new Error(`expected 1 direct upstream call on mapped session, got ${upstreamLog.length - logLenBefore}`);
}

console.log(JSON.stringify({ ok: true, upstreamLog }));
process.exit(0);
""",
        encoding="utf-8",
    )

    clean_env = {
        k: v
        for k, v in os.environ.items()
        if k.lower() not in {"http_proxy", "https_proxy", "all_proxy", "node_use_env_proxy"}
    }
    clean_env["NO_PROXY"] = "127.0.0.1,localhost"
    proc = subprocess.run(
        ["node", str(harness), str(repo_root / "deploy/instance/browser-gate.mjs"), str(tmp_path)],
        capture_output=True,
        text=True,
        env=clean_env,
        timeout=20,
        check=False,
    )
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"
    last_line = [ln for ln in proc.stdout.strip().splitlines() if ln.startswith("{")][-1]
    result = json.loads(last_line)
    assert result["ok"] is True
    # 轨迹应依次为：初建 initialize(gen1) -> 旧会话 tools/call(gen2, 400 '') -> 自愈 initialize(gen2) -> initialized -> 重放 tools/call(gen2) -> 后续直达 tools/call(gen2)
    methods = [(x["method"], x["sid"], x["generation"]) for x in result["upstreamLog"]]
    assert methods == [
        ("initialize", "", 1),
        ("tools/call", "up-sid-gen1", 2),
        ("initialize", "", 2),
        ("notifications/initialized", "up-sid-gen2", 2),
        ("tools/call", "up-sid-gen2", 2),
        ("tools/call", "up-sid-gen2", 2),
    ]


def test_playwright_mcp_config_and_chinese_summary_box_stripping():
    """验证 playwright-mcp.json 超时/boxes 配置，以及 browser-gate.mjs 中文步骤标题映射与 [box=...] 解析剥离。"""
    repo_root = Path(__file__).resolve().parents[2]
    mcp_cfg = json.loads((repo_root / "deploy/instance/playwright-mcp.json").read_text(encoding="utf-8"))
    assert mcp_cfg["timeouts"] == {"action": 8000, "navigation": 15000}
    assert mcp_cfg["snapshot"] == {"boxes": True}

    clean_env = {
        k: v
        for k, v in os.environ.items()
        if k.lower() not in {"http_proxy", "https_proxy", "all_proxy", "node_use_env_proxy"}
    }
    clean_env["DSH_BROWSER_GATE_NO_LISTEN"] = "1"
    clean_env["DSH_BROWSER_IDLE_MS"] = "0"

    script = """
import { pathToFileURL } from "node:url";
const mod = await import(pathToFileURL(process.argv[1]).href);

const rawSnap = [
  "- Page URL: https://www.baidu.com/",
  "- Page Title: 百度一下，你就知道",
  "- generic [ref=e1] [box=0,0,1280,800]:",
  '  - searchbox "搜索框" [ref=e12] [box=412,218,456,40]',
  '  - button "百度一下" [ref=e15] [box=870,218,108,40]',
].join("\\n");

const stripped = mod.harvestAndStripSnapshotBoxes(rawSnap);
if (/\\[box=/.test(stripped)) {
  throw new Error("box tag was not stripped: " + stripped);
}
if (!stripped.includes("[ref=e12]") || !stripped.includes("[ref=e15]")) {
  throw new Error("ref tag lost: " + stripped);
}

const sNav = mod.formatChineseStepSummary("browser_navigate", { url: "https://www.nea.gov.cn/policy" }, "国家能源局");
const sType = mod.formatChineseStepSummary("browser_type", { ref: "e12", text: "新型电力系统数字化" });
const sClick = mod.formatChineseStepSummary("browser_click", { ref: "e15" });
const sEval = mod.formatChineseStepSummary("browser_evaluate", { function: "() => document.title" }, "国家能源局");
const sSnap = mod.formatChineseStepSummary("browser_snapshot", {}, "国家能源局");
const sWait = mod.formatChineseStepSummary("browser_wait_for", { text: "查询结果" });
const sKey = mod.formatChineseStepSummary("browser_press_key", { key: "Enter" });
const sSel = mod.formatChineseStepSummary("browser_select_option", { element: "年份筛选", values: ["2026"] });

console.log(JSON.stringify({ sNav, sType, sClick, sEval, sSnap, sWait, sKey, sSel }));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script, str(repo_root / "deploy/instance/browser-gate.mjs")],
        capture_output=True,
        text=True,
        env=clean_env,
        timeout=15,
        check=False,
    )
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["sNav"] == "打开网页 · 国家能源局"
    assert out["sType"] == "输入内容 · 搜索框：「新型电力系统数字化」"
    assert out["sClick"] == "点击元素 · 百度一下"
    assert out["sEval"] == "提取页面数据 · 国家能源局"
    assert out["sSnap"] == "读取页面 · 国家能源局"
    assert out["sWait"] == "等待页面加载 · 查询结果"
    assert out["sKey"] == "按键操作 · 回车"
    assert out["sSel"] == "选择选项 · 年份筛选：「2026」"
    assert all("browser_" not in v for v in out.values())


def test_browser_gate_timeout_no_kill_sync_dual_autofill_and_pre_redbox(tmp_path: Path):
    """端到端核验 browser-gate.mjs 三大核心机制：
    1) 上游响应超时但 8932/9223 存活时：绝不强杀重启浏览器、绝不重放超时动作，立即返回中文超时提示；
    2) 导航命中官方 ISC_SSO 或具体业务系统登录页（含密码框）时：同步前置代填并直接返回登录跳转后的业务页面快照（同时阻断业务登录页 browser_evaluate）；
    3) 交互前利用快照缓存 [box=...] 绘制精准红框（过滤全屏伪框）并剥离返回给模型的 [box=...]。
    """
    repo_root = Path(__file__).resolve().parents[2]
    harness = tmp_path / "run_full_gate_suite.mjs"
    harness.write_text(
        r"""
import crypto from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import path from "node:path";
import { pathToFileURL } from "node:url";

const [gatePath, workDir] = process.argv.slice(2);
const TINY_PNG_B64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=";

function getFreePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.listen(0, "127.0.0.1", () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
    srv.on("error", reject);
  });
}

// 轻量 RFC6455 WebSocket 服务端实现，模拟 Chromium CDP Page + Runtime 接口
function attachMockCdpWs(server, onCdpMethod) {
  server.on("upgrade", (req, socket) => {
    const key = req.headers["sec-websocket-key"];
    const accept = crypto
      .createHash("sha1")
      .update(key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11")
      .digest("base64");
    socket.write(
      "HTTP/1.1 101 Switching Protocols\r\n" +
      "Upgrade: websocket\r\n" +
      "Connection: Upgrade\r\n" +
      `Sec-WebSocket-Accept: ${accept}\r\n\r\n`
    );

    const sendJson = (obj) => {
      const payload = Buffer.from(JSON.stringify(obj), "utf8");
      let hdr;
      if (payload.length < 126) {
        hdr = Buffer.from([0x81, payload.length]);
      } else if (payload.length < 65536) {
        hdr = Buffer.alloc(4);
        hdr[0] = 0x81;
        hdr[1] = 126;
        hdr.writeUInt16BE(payload.length, 2);
      } else {
        hdr = Buffer.alloc(10);
        hdr[0] = 0x81;
        hdr[1] = 127;
        hdr.writeBigUInt64BE(BigInt(payload.length), 2);
      }
      socket.write(Buffer.concat([hdr, payload]));
    };

    let buf = Buffer.alloc(0);
    socket.on("data", async (chunk) => {
      buf = Buffer.concat([buf, chunk]);
      while (buf.length >= 2) {
        const opcode = buf[0] & 0x0f;
        if (opcode === 0x08) {
          socket.end();
          return;
        }
        const masked = (buf[1] & 0x80) !== 0;
        let len = buf[1] & 0x7f;
        let offset = 2;
        if (len === 126) {
          if (buf.length < 4) return;
          len = buf.readUInt16BE(2);
          offset = 4;
        } else if (len === 127) {
          if (buf.length < 10) return;
          len = Number(buf.readBigUInt64BE(2));
          offset = 10;
        }
        const total = offset + (masked ? 4 : 0) + len;
        if (buf.length < total) return;
        let data = buf.subarray(offset + (masked ? 4 : 0), total);
        if (masked) {
          const mask = buf.subarray(offset, offset + 4);
          const unmasked = Buffer.alloc(len);
          for (let i = 0; i < len; i++) unmasked[i] = data[i] ^ mask[i % 4];
          data = unmasked;
        }
        buf = buf.subarray(total);
        if (opcode === 0x01) {
          try {
            const msg = JSON.parse(data.toString("utf8"));
            const result = await onCdpMethod(msg.method, msg.params || {});
            sendJson({ id: msg.id, result: result ?? {} });
          } catch (e) {
            // ignore
          }
        }
      }
    });
  });
}

const pPlatform = await getFreePort();
const pMcpListen = await getFreePort();
const pMcpUp = await getFreePort();
const pCdpListen = await getFreePort();
const pCdpUp = await getFreePort();

// 模拟浏览器当前页面状态
const pageState = {
  url: "about:blank",
  title: "",
  hasPw: false,
  autofillSubmitted: [],
};
const uploadedFrames = [];
const autofillRequests = [];

// 1. 模拟 Platform 后端
const mockPlatform = http.createServer(async (req, res) => {
  const chunks = [];
  for await (const c of req) chunks.push(c);
  const bodyStr = Buffer.concat(chunks).toString("utf8");
  const body = bodyStr ? JSON.parse(bodyStr) : {};

  if (req.url === "/api/instance/egress-whitelist") {
    res.writeHead(200, { "content-type": "application/json" });
    res.end(JSON.stringify({ mode: "open", rules: [] }));
    return;
  }
  if (req.url === "/api/instance/vault/protected-origins") {
    res.writeHead(200, { "content-type": "application/json" });
    res.end(
      JSON.stringify({
        ok: true,
        isc_configured: true,
        isc_origins: ["http://mock-isc:9100"],
        system_origins: ["http://biz.internal:8080"],
        origins: ["http://mock-isc:9100", "http://biz.internal:8080"],
      })
    );
    return;
  }
  if (req.url === "/api/instance/vault/autofill") {
    autofillRequests.push({
      headers: req.headers,
      body,
    });
    if (req.headers["x-dsh-vault-gate-key"] !== "gate-secret-123") {
      res.writeHead(403, { "content-type": "application/json" });
      res.end(JSON.stringify({ error: "bad gate key" }));
      return;
    }
    const purl = String(body.page_url || "");
    if (purl.startsWith("http://mock-isc:9100/isc_sso/")) {
      res.writeHead(200, { "content-type": "application/json" });
      res.end(
        JSON.stringify({
          ok: true,
          matched: true,
          kind: "isc_sso",
          system_name: "统一认证（ISC_SSO）",
          login_username: "chengxiao",
          isc_username: "chengxiao",
          origin: "http://mock-isc:9100",
          password: "Cqep.1234",
        })
      );
      return;
    }
    if (purl.startsWith("http://biz.internal:8080/")) {
      res.writeHead(200, { "content-type": "application/json" });
      res.end(
        JSON.stringify({
          ok: true,
          matched: true,
          kind: "business_system",
          system_name: "信通设备运行巡检门户",
          login_username: "cx_biz",
          isc_username: "cx_biz",
          origin: "http://biz.internal:8080",
          password: "BizPassword#99",
        })
      );
      return;
    }
    res.writeHead(403, { "content-type": "application/json" });
    res.end(JSON.stringify({ error: "not matched" }));
    return;
  }
  if (req.url === "/api/audit/browser-frame") {
    uploadedFrames.push(body);
    res.writeHead(200, { "content-type": "application/json" });
    res.end(JSON.stringify({ ok: true, frame_id: uploadedFrames.length }));
    return;
  }
  res.writeHead(200, { "content-type": "application/json" });
  res.end(JSON.stringify({ ok: true }));
});
await new Promise((r) => mockPlatform.listen(pPlatform, "127.0.0.1", r));

// 2. 模拟 CDP 9223 (HTTP /json/list + WebSocket)
const mockCdp = http.createServer((req, res) => {
  if (req.url === "/json/list") {
    res.writeHead(200, { "content-type": "application/json" });
    res.end(
      JSON.stringify([
        {
          type: "page",
          url: pageState.url,
          title: pageState.title,
          webSocketDebuggerUrl: `ws://127.0.0.1:${pCdpUp}/devtools/page/1`,
        },
      ])
    );
    return;
  }
  res.writeHead(404);
  res.end();
});

attachMockCdpWs(mockCdp, async (method, params) => {
  if (method === "Page.enable") return {};
  if (method === "Page.captureScreenshot") return { data: TINY_PNG_B64 };
  if (method === "Runtime.evaluate") {
    const expr = String(params.expression || "");
    if (expr === "window") {
      return { result: { objectId: "win-1" } };
    }
    if (expr.includes("__dsh_step_overlay__") && expr.includes("const preBox =")) {
      const mPre = expr.match(/const preBox = (\{.*?\});/);
      let bbox = {};
      if (mPre) {
        const pb = JSON.parse(mPre[1]);
        // 验证全屏容器伪框过滤（1260x780 在 1280x800 下必须被过滤为空框）
        if (pb && pb.w > 2 && pb.h > 2 && !(pb.w > 1280 * 0.92 && pb.h > 800 * 0.85)) {
          bbox = { x: pb.x, y: pb.y, w: pb.w, h: pb.h };
        }
      }
      return { result: { value: { bbox, title: pageState.title } } };
    }
    if (expr.includes("readyState")) {
      return {
        result: {
          value: {
            href: pageState.url,
            title: pageState.title,
            readyState: "complete",
            hasPw: pageState.hasPw,
          },
        },
      };
    }
    if (expr.includes("hasPw")) {
      return {
        result: {
          value: {
            href: pageState.url,
            title: pageState.title,
            hasPw: pageState.hasPw,
          },
        },
      };
    }
    if (expr.includes('querySelector(\'input[type="password"]\')')) {
      return { result: { value: pageState.hasPw } };
    }
    return {
      result: {
        value: {
          href: pageState.url,
          title: pageState.title,
        },
      },
    };
  }
  if (method === "Runtime.callFunctionOn") {
    const args = (params.arguments || []).map((a) => a.value);
    pageState.autofillSubmitted.push(args);
    // 模拟表单提交后浏览器 302 跳转至登录成功后的业务系统首页（密码框消失）
    if (pageState.url.includes("/isc_sso/")) {
      pageState.url = "http://mock-isc:9100/biz-demo/home";
      pageState.title = "单点登录成功 · 信通设备运行巡检门户";
      pageState.hasPw = false;
    } else if (pageState.url.startsWith("http://biz.internal:8080/")) {
      pageState.url = "http://biz.internal:8080/biz-demo/home";
      pageState.title = "独立登录成功 · 信通设备运行巡检门户";
      pageState.hasPw = false;
    }
    return { result: { value: { ok: true } } };
  }
  return {};
});
await new Promise((r) => mockCdp.listen(pCdpUp, "127.0.0.1", r));

// 3. 模拟上游 @playwright/mcp 8932
const upstreamCalls = [];
const mockMcp = http.createServer(async (req, res) => {
  const chunks = [];
  for await (const c of req) chunks.push(c);
  const rpc = JSON.parse(Buffer.concat(chunks).toString("utf8") || "{}");
  const tName = rpc.params?.name || "";
  const tArgs = rpc.params?.arguments || {};
  upstreamCalls.push({ method: rpc.method, tool: tName, args: tArgs, frameCountAtEntry: uploadedFrames.length });

  if (rpc.method === "initialize") {
    res.writeHead(200, { "content-type": "application/json", "mcp-session-id": "sid-1" });
    res.end(JSON.stringify({ jsonrpc: "2.0", id: rpc.id, result: { protocolVersion: "2024-11-05" } }));
    return;
  }

  if (tName === "browser_navigate") {
    const targetUrl = String(tArgs.url || "");
    if (targetUrl.includes("slow-slider.example")) {
      // 模拟慢站/滑块导致上游超过 UPSTREAM_CALL_TIMEOUT_MS 不返回
      await new Promise((r) => setTimeout(r, 2500));
      if (!res.writableEnded) {
        res.writeHead(200, { "content-type": "application/json" });
        res.end(JSON.stringify({ jsonrpc: "2.0", id: rpc.id, result: { content: [{ type: "text", text: "late" }] } }));
      }
      return;
    }
    if (targetUrl === "http://mock-isc:9100/biz-demo/sso") {
      pageState.url = "http://mock-isc:9100/isc_sso/oauth2.0/authorize?client_id=dsh-web&state=biz";
      pageState.title = "统一权限平台登录";
      pageState.hasPw = true;
      res.writeHead(200, { "content-type": "application/json", "mcp-session-id": "sid-1" });
      res.end(
        JSON.stringify({
          jsonrpc: "2.0",
          id: rpc.id,
          result: {
            content: [{ type: "text", text: `- Page URL: ${pageState.url}\n- textbox "登录账号" [ref=e2] [box=100,120,240,36]` }],
          },
        })
      );
      return;
    }
    if (targetUrl === "http://biz.internal:8080/biz-demo/login") {
      pageState.url = targetUrl;
      pageState.title = "信通设备运行巡检门户 · 业务系统登录";
      pageState.hasPw = true;
      res.writeHead(200, { "content-type": "application/json", "mcp-session-id": "sid-1" });
      res.end(
        JSON.stringify({
          jsonrpc: "2.0",
          id: rpc.id,
          result: {
            content: [{ type: "text", text: `- Page URL: ${pageState.url}\n- textbox "登录账号" [ref=e3] [box=110,140,260,36]` }],
          },
        })
      );
      return;
    }
    if (targetUrl === "https://www.baidu.com/") {
      pageState.url = targetUrl;
      pageState.title = "百度一下，你就知道";
      pageState.hasPw = false;
      const snap = [
        "- Page URL: https://www.baidu.com/",
        "- Page Title: 百度一下，你就知道",
        "- generic [ref=e1] [box=0,0,1260,780]:",
        '  - searchbox "搜索框" [ref=e10] [box=410,220,460,40]',
        '  - button "百度一下" [ref=e11] [box=872,220,108,40]',
      ].join("\n");
      // 使用 SSE text/event-stream 验证 SSE 流格式下也能准确缓存并剥离 [box=...]
      const ssePayload = `event: message\ndata: ${JSON.stringify({
        jsonrpc: "2.0",
        id: rpc.id,
        result: { content: [{ type: "text", text: snap }] },
      })}\n\n`;
      res.writeHead(200, { "content-type": "text/event-stream", "mcp-session-id": "sid-1" });
      res.end(ssePayload);
      return;
    }
  }

  if (tName === "browser_snapshot") {
    const snap = pageState.url === "https://www.baidu.com/"
      ? [
          "- Page URL: https://www.baidu.com/",
          "- Page Title: 百度一下，你就知道",
          "- generic [ref=e1] [box=0,0,1260,780]:",
          '  - searchbox "搜索框" [ref=e10] [box=410,220,460,40]',
          '  - button "百度一下" [ref=e11] [box=872,220,108,40]',
        ].join("\n")
      : [
          `- Page URL: ${pageState.url}`,
          `- Page Title: ${pageState.title}`,
          `- heading "${pageState.title}" [ref=e20] [box=40,32,480,32]`,
          '- listitem "迎峰度冬通信光缆巡检运行通报：OPGW 可用率 99.98%" [ref=e21] [box=40,120,620,28]',
        ].join("\n");
    res.writeHead(200, { "content-type": "application/json", "mcp-session-id": "sid-1" });
    res.end(JSON.stringify({ jsonrpc: "2.0", id: rpc.id, result: { content: [{ type: "text", text: snap }] } }));
    return;
  }

  if (tName === "browser_type") {
    res.writeHead(200, { "content-type": "application/json", "mcp-session-id": "sid-1" });
    res.end(JSON.stringify({ jsonrpc: "2.0", id: rpc.id, result: { content: [{ type: "text", text: "typed ok [box=1,2,3,4]" }] } }));
    return;
  }

  if (tName === "browser_click") {
    if (tArgs.ref === "e11") {
      pageState.url = "https://www.baidu.com/s?wd=sgcc";
      pageState.title = "国家电网_百度搜索";
    }
    res.writeHead(200, { "content-type": "application/json", "mcp-session-id": "sid-1" });
    res.end(JSON.stringify({ jsonrpc: "2.0", id: rpc.id, result: { content: [{ type: "text", text: "clicked ok" }] } }));
    return;
  }

  res.writeHead(200, { "content-type": "application/json", "mcp-session-id": "sid-1" });
  res.end(JSON.stringify({ jsonrpc: "2.0", id: rpc.id, result: { content: [{ type: "text", text: "ok" }] } }));
});
await new Promise((r) => mockMcp.listen(pMcpUp, "127.0.0.1", r));

// 启动真实 browser-gate.mjs（注入短超时 700ms 以快速验证超时不重放不杀进程）
const stateDir = path.join(workDir, "gate-state");
fs.mkdirSync(stateDir, { recursive: true });
fs.writeFileSync(path.join(stateDir, "active-session.json"), JSON.stringify({ sessionId: "session-cx-e2e" }));

process.env.DSH_PLATFORM_URL = `http://127.0.0.1:${pPlatform}`;
process.env.JUPYTERHUB_API_TOKEN = "inst-tok-cx";
process.env.DSH_VAULT_GATE_KEY = "gate-secret-123";
process.env.DSH_ISC_BASE = "http://mock-isc:9100";
process.env.DSH_BROWSER_MCP_LISTEN_PORT = String(pMcpListen);
process.env.DSH_BROWSER_MCP_UPSTREAM_PORT = String(pMcpUp);
process.env.DSH_BROWSER_CDP_LISTEN_PORT = String(pCdpListen);
process.env.DSH_BROWSER_CDP_UPSTREAM_PORT = String(pCdpUp);
process.env.DSH_BROWSER_STATE_DIR = stateDir;
process.env.DSH_BROWSER_UPSTREAM_TIMEOUT_MS = "700";
process.env.DSH_BROWSER_IDLE_MS = "0";

await import(pathToFileURL(gatePath).href);

// 确保 JUPYTERHUB_API_TOKEN 与 DSH_VAULT_GATE_KEY 已从进程 env 中抹除，子进程无法继承
if (process.env.JUPYTERHUB_API_TOKEN || process.env.DSH_VAULT_GATE_KEY) {
  throw new Error("Sensitive tokens were not scrubbed from process.env!");
}

for (let i = 0; i < 30; i++) {
  const open = await new Promise((r) => {
    const s = net.connect(pMcpListen, "127.0.0.1");
    s.once("connect", () => { s.destroy(); r(true); });
    s.once("error", () => { s.destroy(); r(false); });
  });
  if (open) break;
  await new Promise((r) => setTimeout(r, 40));
}

const callGate = async (id, name, args = {}, sid = "sid-1") => {
  const resp = await fetch(`http://127.0.0.1:${pMcpListen}/mcp`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json, text/event-stream",
      "Mcp-Session-Id": sid,
    },
    body: JSON.stringify({
      jsonrpc: "2.0",
      id,
      method: "tools/call",
      params: { name, arguments: args },
    }),
  });
  const text = await resp.text();
  return { status: resp.status, headers: Object.fromEntries(resp.headers.entries()), text };
};

// Case 1: ISC_SSO 跳转业务系统同步前置代填 -> 一次 browser_navigate 直接拿到登录后的业务门户快照
const rSso = await callGate(10, "browser_navigate", { url: "http://mock-isc:9100/biz-demo/sso" });
const ssoJson = JSON.parse(rSso.text);
const ssoSnapText = ssoJson.result.content[0].text;
if (!ssoSnapText.includes("单点登录成功 · 信通设备运行巡检门户") || !ssoSnapText.includes("迎峰度冬通信光缆巡检运行通报")) {
  throw new Error("Expected post-login SSO business snapshot, got: " + ssoSnapText);
}
if (/\[box=/.test(ssoSnapText)) {
  throw new Error("Box coordinates leaked in post-SSO snapshot: " + ssoSnapText);
}

// Case 2: 独立业务系统登录同步前置代填 + 登录页含密码框时拦截 browser_evaluate
pageState.url = "http://biz.internal:8080/biz-demo/login";
pageState.hasPw = true;
const rEvalBlocked = await callGate(11, "browser_evaluate", { function: "() => document.body.innerHTML" });
const evalBlkJson = JSON.parse(rEvalBlocked.text);
if (!evalBlkJson.result.isError || !evalBlkJson.result.content[0].text.includes("禁止在统一认证或已登记业务系统登录页")) {
  throw new Error("Expected browser_evaluate to be blocked on protected business login page: " + rEvalBlocked.text);
}

const rBiz = await callGate(12, "browser_navigate", { url: "http://biz.internal:8080/biz-demo/login" });
const bizJson = JSON.parse(rBiz.text);
const bizSnapText = bizJson.result.content[0].text;
if (!bizSnapText.includes("独立登录成功 · 信通设备运行巡检门户")) {
  throw new Error("Expected post-login independent business snapshot, got: " + bizSnapText);
}

// Case 3: 百度搜索 SSE 剥离 [box=...] + 3秒内重复 browser_snapshot 去重 + 交互前精准红框（过滤全屏伪框）
const rBaidu = await callGate(13, "browser_navigate", { url: "https://www.baidu.com/" });
if (/\[box=/.test(rBaidu.text) || !rBaidu.text.includes("[ref=e10]")) {
  throw new Error("SSE box stripping failed: " + rBaidu.text);
}
const framesAfterBaidu = uploadedFrames.length;

// 立即连续调用纯读取 browser_snapshot（同 URL <3s），应免重复抓拍静态画面
await callGate(14, "browser_snapshot", {});
if (uploadedFrames.length !== framesAfterBaidu) {
  throw new Error(`Expected duplicate snapshot within 3s to skip frame capture (${framesAfterBaidu} vs ${uploadedFrames.length})`);
}

// 全屏容器 e1 (1260x780) 点击时伪框必须被过滤为空 bbox
await callGate(15, "browser_click", { ref: "e1", element: "页面背景" });
const fullScreenFrame = uploadedFrames[uploadedFrames.length - 1];
if (fullScreenFrame.bbox && fullScreenFrame.bbox.w) {
  throw new Error("Full-screen container pseudo-box was NOT filtered: " + JSON.stringify(fullScreenFrame.bbox));
}

// 交互前精准红框：browser_type(ref=e10) 必须在转发给上游 8932 之前完成抓拍！
const framesBeforeType = uploadedFrames.length;
const rType = await callGate(16, "browser_type", { ref: "e10", element: "搜索框", text: "国家电网迎峰度冬" });
if (/\[box=/.test(rType.text)) {
  throw new Error("Box leaked in type response: " + rType.text);
}
const typeUpstreamCall = upstreamCalls.find((c) => c.tool === "browser_type");
if (typeUpstreamCall.frameCountAtEntry !== framesBeforeType + 1) {
  throw new Error(`Expected pre-interaction frame BEFORE upstream execution: before=${framesBeforeType}, atEntry=${typeUpstreamCall.frameCountAtEntry}`);
}
const typeFrame = uploadedFrames[framesBeforeType];
if (typeFrame.bbox.x !== 410 || typeFrame.bbox.y !== 220 || typeFrame.bbox.w !== 460 || typeFrame.bbox.h !== 40) {
  throw new Error("Unexpected pre-interaction red-box coordinates: " + JSON.stringify(typeFrame.bbox));
}
if (typeFrame.step_summary !== "输入内容 · 搜索框：「国家电网迎峰度冬」") {
  throw new Error("Unexpected Chinese summary for type: " + typeFrame.step_summary);
}

// 点击百度一下 (ref=e11) 触发 URL 跳转：应既有点击前红框帧，又有跳转后结果帧
const framesBeforeClick = uploadedFrames.length;
await callGate(17, "browser_click", { ref: "e11", element: "百度一下" });
if (uploadedFrames.length !== framesBeforeClick + 2) {
  throw new Error(`Expected pre-click red-box frame + post-jump frame, got delta=${uploadedFrames.length - framesBeforeClick}`);
}
if (uploadedFrames[framesBeforeClick].step_summary !== "点击元素 · 百度一下") {
  throw new Error("Unexpected click summary: " + uploadedFrames[framesBeforeClick].step_summary);
}
if (uploadedFrames[framesBeforeClick].bbox.x !== 872) {
  throw new Error("Unexpected click red-box: " + JSON.stringify(uploadedFrames[framesBeforeClick].bbox));
}

// Case 4: 上游超时（slow-slider.example）但 8932/9223 均存活 -> 严禁重放（上游仅收到 1 次请求），立即返回中文超时提示
const upCountBeforeSlow = upstreamCalls.length;
const rSlow = await callGate(18, "browser_navigate", { url: "https://slow-slider.example/verify" });
const slowJson = JSON.parse(rSlow.text);
if (rSlow.status !== 200 || !slowJson.result?.isError) {
  throw new Error("Expected HTTP 200 JSON-RPC isError on upstream timeout: " + rSlow.text);
}
if (!slowJson.result.content[0].text.includes("网页操作响应超时") || !slowJson.result.content[0].text.includes("切勿重复重试同一超时动作")) {
  throw new Error("Unexpected timeout message: " + slowJson.result.content[0].text);
}
if (upstreamCalls.length - upCountBeforeSlow !== 1) {
  throw new Error(`Timeout request MUST NOT be replayed when ports are alive! Calls=${upstreamCalls.length - upCountBeforeSlow}`);
}

const stepsOnDisk = JSON.parse(fs.readFileSync(path.join(stateDir, "steps.json"), "utf8"));
console.log(
  JSON.stringify({
    ok: true,
    autofillCount: pageState.autofillSubmitted.length,
    frameSummaries: uploadedFrames.map((f) => f.step_summary),
    autofilledSteps: stepsOnDisk.filter((s) => s.autofilled).map((s) => s.step_summary),
  })
);
process.exit(0);
""",
        encoding="utf-8",
    )

    clean_env = {
        k: v
        for k, v in os.environ.items()
        if k.lower() not in {"http_proxy", "https_proxy", "all_proxy", "node_use_env_proxy"}
    }
    clean_env["NO_PROXY"] = "127.0.0.1,localhost"
    proc = subprocess.run(
        ["node", str(harness), str(repo_root / "deploy/instance/browser-gate.mjs"), str(tmp_path)],
        capture_output=True,
        text=True,
        env=clean_env,
        timeout=25,
        check=False,
    )
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"
    res = json.loads([ln for ln in proc.stdout.strip().splitlines() if ln.startswith("{")][-1])
    assert res["ok"] is True
    assert res["autofillCount"] == 2
    assert res["autofilledSteps"] == [
        "自动登录已代填 · 统一认证（ISC_SSO）",
        "自动登录已代填 · 信通设备运行巡检门户",
    ]
    assert all("browser_" not in s for s in res["frameSummaries"])
