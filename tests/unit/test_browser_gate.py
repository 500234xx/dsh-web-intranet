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
