// dsh-web-branding: 内网版产品名。index.html 里的 <title> 是静态资源，
// 官方给的口子是 webServer.tapIndex 转换，在这里把产品名换掉，不动 DSH 包内文件。
// 产品名来自 /tmp/dsh-platform-config.json（admin-patch.mjs 按部署 env 落盘）。
import fs from 'node:fs'

export const name = 'dsh-web-branding'
// headless 没有 webServer；可选注入让本插件只在 web profile 生效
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
  const safe = escHtml(product)
  ctx.webServer?.tapIndex((html) =>
    html.replace(/<title>[^<]*<\/title>/, `<title>${safe}</title>`),
  )
}
