// dsh-web-branding: 内网版产品名。上游 index.html 的 <title> 是静态资源，
// 服务端 tapIndex 对静态分发不生效，用已验证的 webserver/index-inject
// 行注入（与 dsh-web-recover 看门狗同一通道）在客户端改写 title。
// 产品名来自 /tmp/dsh-platform-config.json（admin-patch.mjs 按部署 env 落盘）。
import fs from 'node:fs'

export const name = 'dsh-web-branding'
// headless 没有 webServer/index-inject；可选注入让本插件只在 web profile 生效
export const inject = { webServer: { required: false } }

const escHtml = (s) =>
  String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]))

export function apply(ctx) {
  let product = 'DSH'
  try {
    product =
      JSON.parse(fs.readFileSync('/tmp/dsh-platform-config.json', 'utf8'))
        .product_name || product
  } catch {}
  const literal = JSON.stringify(product)
  const safe = escHtml(product)
  ctx.webServer?.tapIndex((html) =>
    html.replace(/<title>[^<]*<\/title>/, `<title>${safe}</title>`),
  )
  ctx.on('webserver/index-inject', (table) => {
    table.push({
      kind: 'script',
      placement: 'head',
      // SPA 引导会在首屏后重置 document.title：注入后前 10s 内每 250ms
      // 校正一次，load 后再补一次，之后停表不常驻
      text: `(function(){var t=${literal};function set(){if(document.title!==t)document.title=t}set();window.addEventListener('load',set);var n=0;var iv=setInterval(function(){set();if(++n>40)clearInterval(iv)},250)})();`,
    })
  })
}
