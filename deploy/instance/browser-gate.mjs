// 社区浏览器按需拉起。Chrome+Xvfb+noVNC 空转约占 500MiB，不值得随实例常驻：
// 这里占住对外的三个门面端口，首个 TCP 连接到达才跑 browser-start.sh，
// 就绪后把连接透明转发到内部端口。
//
//   8931 (Playwright MCP, dsh MCP 客户端) -> mcp 单元 -> 8932
//   9222 (Chrome CDP, front-proxy /browser/go 及 playwright-mcp) -> 全栈 -> 9223
//   6080 (noVNC/websockify, front-proxy /browser/*)  -> 全栈 -> 6081
//
// 两个拉起单元：dsh 启动时会探测已注册的 MCP，8931 只拉 playwright-mcp
// （轻量），它按 cdpEndpoint 连门面 9222，首个真实浏览器调用才把
// Chrome/Xvfb/noVNC 全套拉起来。
import net from "node:net";
import { spawn } from "node:child_process";

const ROUTES = {
  8931: { internal: 8932, unit: "mcp", markers: [8932] },
  9222: { internal: 9223, unit: "all", markers: [9223] },
  6080: { internal: 6081, unit: "all", markers: [6081] },
};
const DEADLINE_MS = 60000;
// 无连接闲置后停掉画面栈（Chrome/Xvfb/noVNC），playwright-mcp 常驻不在回收
// 范围。DSH_BROWSER_IDLE_MS=0 关闭；未设默认 15 分钟。
const IDLE_STOP_MS = Number(process.env.DSH_BROWSER_IDLE_MS || 15 * 60 * 1000);
let booting = null;
let active = 0;
let lastUse = Date.now();

function portOpen(port) {
  return new Promise((resolve) => {
    const sock = net.connect(port, "127.0.0.1");
    sock.once("connect", () => { sock.destroy(); resolve(true); });
    sock.once("error", () => { sock.destroy(); resolve(false); });
  });
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function ensureBoot(unit, markers) {
  // 单飞：别的连接触发的拉起先等它完；自己的端口还没起就补拉一次。
  // browser-start.sh 各组件带 pgrep 查活，重跑幂等。
  const deadline = Date.now() + DEADLINE_MS;
  while (Date.now() < deadline) {
    if ((await Promise.all(markers.map(portOpen))).every(Boolean)) return;
    if (!booting) {
      booting = (async () => {
        spawn("sh", ["/opt/dsh-web/browser-start.sh", unit], {
          detached: true, stdio: "ignore",
        }).unref();
        while (Date.now() < deadline) {
          if ((await Promise.all(markers.map(portOpen))).every(Boolean)) return;
          await sleep(500);
        }
      })().finally(() => { booting = null; });
    }
    await booting;
  }
}

function handle(client, route) {
  if (route.unit === "all") {
    active += 1;
    lastUse = Date.now();
    client.once("close", () => {
      active -= 1;
      lastUse = Date.now();
    });
  }
  (async () => {
    const deadline = Date.now() + DEADLINE_MS;
    for (;;) {
      if (await portOpen(route.internal)) {
        const upstream = net.connect(route.internal, "127.0.0.1");
        upstream.on("error", () => client.destroy());
        client.on("error", () => upstream.destroy());
        upstream.pipe(client);
        client.pipe(upstream);
        return;
      }
      ensureBoot(route.unit, route.markers);
      if (Date.now() > deadline) {
        client.destroy();
        return;
      }
      await sleep(400);
    }
  })();
}

if (IDLE_STOP_MS > 0) {
  const idleTimer = setInterval(async () => {
    if (active > 0 || booting || Date.now() - lastUse < IDLE_STOP_MS) return;
    if (!(await Promise.all([9223, 6081].map(portOpen))).some(Boolean)) return;
    lastUse = Date.now();
    spawn("sh", ["/opt/dsh-web/browser-stop.sh"], {
      detached: true, stdio: "ignore",
    }).unref();
  }, Math.min(IDLE_STOP_MS, 30000));
  idleTimer.unref();
}

for (const [publicPort, route] of Object.entries(ROUTES)) {
  net.createServer((client) => handle(client, route))
    .listen(Number(publicPort), "127.0.0.1");
}
console.log("[dsh-web] browser gate 已监听 8931/9222/6080，浏览器栈按需拉起");
