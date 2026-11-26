const http = require("http");
const httpProxy = require("http-proxy");

const proxy = httpProxy.createProxyServer({ ws: true, xfwd: false });
proxy.on("error", (error, req, res) => {
  if (res && res.writeHead && !res.headersSent) {
    res.writeHead(502, { "content-type": "text/plain; charset=utf-8" });
    res.end("bad gateway");
  }
  console.error("[dsh-web] proxy", req && req.url, error.message);
});

function verifyInstanceSession(req) {
  return new Promise((resolve) => {
    const cookie = req.headers.cookie || "";
    const auth = req.headers.authorization || "";
    if (!cookie && !auth) {
      resolve(false);
      return;
    }
    const prefix = (req.url || "/").split("browser/")[0] || "/";
    const headers = { host: req.headers.host || "127.0.0.1:8889" };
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
  const path = (req.url || "").split("?")[0];
  // 历史人机交互远程画面路由（/browser/*）已随 Platform 2.0 彻底退役，未授权回 403，已授权回 410
  if (/\/browser\//.test(path)) {
    const ok = await verifyInstanceSession(req);
    if (!ok) {
      res.writeHead(403, { "content-type": "text/plain; charset=utf-8" });
      res.end("forbidden");
      return;
    }
    res.writeHead(410, { "content-type": "application/json; charset=utf-8" });
    res.end(
      JSON.stringify({
        error:
          "人机交互远程浏览器已退役，请使用绑定「受控网页自动化」的数字员工并通过「自动化执行实况」面板查看逐帧留痕",
      })
    );
    return;
  }
  proxy.web(req, res, { target: "http://127.0.0.1:8889" });
});

server.on("upgrade", async (req, socket, head) => {
  if (/\/browser\//.test(req.url || "")) {
    socket.write("HTTP/1.1 410 Gone\r\nConnection: close\r\n\r\n");
    socket.destroy();
    return;
  }
  proxy.ws(req, socket, head, { target: "http://127.0.0.1:8889" });
});

server.listen(8888, "0.0.0.0");
