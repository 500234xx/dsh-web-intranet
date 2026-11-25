// dsh-web-branding: 内网版产品名与国网绿（#006B5B）工作台主题注入。
// 严守 docs/agents/customization.md（零侵入上游 node_modules）：经
// webserver/index-inject 注入国网绿样式变量并替换标题与开发态徽标。
// 产品名来自 /tmp/dsh-platform-config.json（admin-patch.mjs 按部署 env 落盘）。
import fs from 'node:fs'

export const name = 'dsh-web-branding'
// headless 没有 webServer/index-inject；可选注入让本插件只在 web profile 生效
export const inject = { webServer: { required: false } }

const SGCC_THEME_CSS = `
:root {
  --sgcc-green: #006B5B;
  --sgcc-green-hover: #008773;
  --sgcc-green-dark: #004E42;
  --sgcc-green-soft: rgba(0, 107, 91, 0.09);
  --sgcc-green-ring: rgba(0, 107, 91, 0.22);
  --accent: #006B5B;
  --dsh-accent: #006B5B;
  --primary: #006B5B;
}
::selection { background: rgba(0, 107, 91, 0.20); }
*:focus-visible { outline-color: var(--sgcc-green) !important; }
aside, [data-sidebar], nav {
  --bg-accent: rgba(0, 107, 91, 0.08);
}
[data-active="true"], [aria-current="page"], [aria-selected="true"] {
  --accent: #006B5B;
}
button[data-variant="primary"], [data-slot="button"][data-variant="primary"] {
  background-color: var(--sgcc-green) !important;
  border-color: var(--sgcc-green) !important;
}
button[data-variant="primary"]:hover, [data-slot="button"][data-variant="primary"]:hover {
  background-color: var(--sgcc-green-hover) !important;
}
.sgcc-brand-pill {
  display: inline-flex;
  align-items: center;
  font-weight: 600;
  font-size: 14.5px;
  color: var(--dsw-alias-label-primary, #111B19);
  letter-spacing: 0.2px;
}
::-webkit-scrollbar { width: 7px; height: 7px; }
::-webkit-scrollbar-thumb { background: rgba(0, 107, 91, 0.22); border-radius: 999px; }
::-webkit-scrollbar-thumb:hover { background: rgba(0, 107, 91, 0.42); }
`

export function apply(ctx) {
  let product = '信通千问'
  try {
    product =
      JSON.parse(fs.readFileSync('/tmp/dsh-platform-config.json', 'utf8'))
        .product_name || product
  } catch {}
  const literal = JSON.stringify(product)
  const dynamicCss = `:root { --dsh-product-text: ${literal}; }\n` + SGCC_THEME_CSS + `
/* 欢迎页主标题：将上游「探索未至之境 + 预览版」统一替换为内网品牌名 */
[class*="_previewBadge"] {
  display: none !important;
}
[class*="_headline"] > [class*="_titleGroup"] > span:first-child {
  font-size: 0 !important;
  line-height: 0 !important;
}
[class*="_headline"] > [class*="_titleGroup"] > span:first-child::after {
  content: var(--dsh-product-text, "信通千问");
  font-size: 26px;
  line-height: 34px;
  font-weight: 600;
  letter-spacing: 0.5px;
  color: var(--dsw-alias-label-primary, #111B19);
}
`
  ctx.on('webserver/index-inject', (table) => {
    table.push({
      kind: 'style',
      placement: 'head',
      text: dynamicCss,
    })
    table.push({
      kind: 'script',
      placement: 'head',
      // 注入全局产品名供 sidebar.brand.name 原生槽位读取，并持续同步页面 document.title
      text: `(function(){
        var t=${literal};
        window.__DSH_PRODUCT_NAME__=t;
        function syncTitle(){ if(document.title!==t) document.title=t; }
        syncTitle();
        window.addEventListener('load',syncTitle);
        var titleEl=document.querySelector('title');
        if(titleEl&&typeof MutationObserver!=='undefined'){
          new MutationObserver(syncTitle).observe(titleEl,{childList:true});
        }
      })();`,
    })
  })
}
