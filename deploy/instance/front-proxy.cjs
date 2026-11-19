const http = require("http");
const httpProxy = require("http-proxy");

const proxy = httpProxy.createProxyServer({ ws: true, xfwd: false });
proxy.on("error", (error, req, res) => {
  if (res && res.writeHead) {
    res.writeHead(502, { "content-type": "text/plain" });
    res.end("bad gateway");
  }
  console.error("[dsh-web] proxy", req && req.url, error.message);
});

function targetFor(url) {
  if (/\/browser\//.test(url || "")) {
    return {
      target: "http://127.0.0.1:6080",
      rewrite: (value) => value.replace(/^.*\/browser\//, "/"),
    };
  }
  return { target: "http://127.0.0.1:8889", rewrite: (value) => value };
}

const VIEW_HTML = `<!DOCTYPE html>
<meta charset="utf-8">
<title>浏览器</title>
<style>html,body{margin:0;height:100%;background:#111}iframe{border:0;width:100%;height:100%}</style>
<iframe id="screen"></iframe>
<script>
const prefix = location.pathname.split("browser/")[0];
const socketPath = (prefix + "browser/websockify").replace(/^\\//, "");
const frame = document.getElementById("screen");
frame.src = "vnc.html?autoconnect=1&resize=scale&reconnect=1&path=" + encodeURIComponent(socketPath);
frame.addEventListener("load", () => {
  try {
    const style = frame.contentDocument.createElement("style");
    style.textContent = "#noVNC_control_bar_anchor{display:none!important}";
    frame.contentDocument.head.appendChild(style);
  } catch (e) {}
});
const target = new URLSearchParams(location.search).get("url");
if (target && /^https?:\\/\\//i.test(target)) {
  const go = () => fetch(prefix + "browser/go", {
    method: "POST",
    headers: { "content-type": "text/plain" },
    body: target,
  }).catch(() => {});
  go();
  setTimeout(go, 1500);
}
</script>
`;

function readBody(req) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    req.on("data", (chunk) => chunks.push(chunk));
    req.on("end", () => resolve(Buffer.concat(chunks).toString("utf8")));
    req.on("error", reject);
  });
}

async function navigateChrome(url) {
  const list = await fetch("http://127.0.0.1:9222/json/list").then((r) => r.json());
  const page = (list || []).find((item) => item.type === "page" && item.webSocketDebuggerUrl);
  if (!page) {
    await fetch("http://127.0.0.1:9222/json/new?" + encodeURIComponent(url));
    return;
  }
  await new Promise((resolve, reject) => {
    const ws = new WebSocket(page.webSocketDebuggerUrl);
    const timer = setTimeout(() => {
      ws.close();
      reject(new Error("cdp timeout"));
    }, 4000);
    ws.addEventListener("open", () => {
      ws.send(JSON.stringify({
        id: 1,
        method: "Page.navigate",
        params: { url },
      }));
    });
    ws.addEventListener("message", () => {
      clearTimeout(timer);
      ws.close();
      resolve();
    });
    ws.addEventListener("error", () => {
      clearTimeout(timer);
      reject(new Error("cdp failed"));
    });
  });
}

const server = http.createServer((req, res) => {
  const path = (req.url || "").split("?")[0];
  if (path.endsWith("/browser/view.html")) {
    res.writeHead(200, { "content-type": "text/html; charset=utf-8" });
    res.end(VIEW_HTML);
    return;
  }
  if (req.method === "POST" && path.endsWith("/browser/go")) {
    readBody(req).then(async (body) => {
      const url = body.trim();
      if (!/^https?:\/\//i.test(url)) {
        res.writeHead(400, { "content-type": "text/plain" });
        res.end("bad url");
        return;
      }
      try {
        await navigateChrome(url);
        res.writeHead(200, { "content-type": "text/plain" });
        res.end("ok");
      } catch (error) {
        res.writeHead(502, { "content-type": "text/plain" });
        res.end("browser unavailable");
      }
    }).catch(() => {
      res.writeHead(400);
      res.end();
    });
    return;
  }
  const route = targetFor(req.url);
  req.url = route.rewrite(req.url);
  proxy.web(req, res, { target: route.target });
});
server.on("upgrade", (req, socket, head) => {
  const route = targetFor(req.url);
  req.url = route.rewrite(req.url);
  proxy.ws(req, socket, head, { target: route.target });
});
server.listen(8888, "0.0.0.0");
