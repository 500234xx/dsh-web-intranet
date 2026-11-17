// dsh-web-branding: 内网版产品名。index.html 里的 <title> 是静态资源，
// 官方给的口子就是 webServer.tapIndex 转换（structured injection 之后的
// 原始转义口），在这里把产品名换成 DSH，不动 DSH 包内文件。
export const name = 'dsh-web-branding'
// headless 没有 webServer；可选注入让本插件只在 web profile 生效
export const inject = { webServer: { required: false } }

export function apply(ctx) {
  ctx.webServer?.tapIndex((html) =>
    html.replace(/<title>[^<]*<\/title>/, '<title>DSH</title>'),
  )
}
