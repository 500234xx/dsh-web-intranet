// dsh-web-branding: 内网版产品名。index.html 里的 <title> 是静态资源，
// 官方给的口子就是 webServer.tapIndex 转换（structured injection 之后的
// 原始转义口），在这里把产品名换掉，不动 DSH 包内文件。
// 产品名来自 /tmp/dsh-platform-config.json（admin-patch.mjs 按部署 env 落盘）（admin-patch 启动时拉取落到 /tmp）。
import fs from 'node:fs'

export const name = 'dsh-web-branding'
// headless 没有 webServer；可选注入让本插件只在 web profile 生效
export const inject = { webServer: { required: false } }

export function apply(ctx) {
  let product = 'DSH'
  try {
    product =
      JSON.parse(fs.readFileSync('/tmp/dsh-platform-config.json', 'utf8'))
        .product_name || product
  } catch {}
  ctx.webServer?.tapIndex((html) =>
    html
      .replace(/<title>[^<]*<\/title>/, `<title>${product}</title>`)
      // 隐藏上游「添加插件」组（docs/adr/0001：发现页是唯一安装入口，
      // 上游无配置开关，只能用结构类名选择器隐藏；上游改类名会在
      // 走查里暴露）。安装源收敛见 admin-patch（fallbackRegistries 空）。
      .replace(
        '</head>',
        '<style>[class*="_addGroup"]{display:none!important}</style></head>',
      ),
  )
}
