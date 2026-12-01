// dsh-web-branding: 内网版产品名与国网绿（#006B5B）工作台主题注入。
// 严守 docs/agents/customization.md（零侵入上游 node_modules）：经
// webserver/index-inject 注入国网绿主题变量并同步页面标题与标签页图标；
// 宿主侧冗余元素隐藏统一归口 dsh-web-nav/src/hostCleanupCss.js 单一事实源。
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
::-webkit-scrollbar { width: 7px; height: 7px; }
::-webkit-scrollbar-thumb { background: rgba(0, 107, 91, 0.22); border-radius: 999px; }
::-webkit-scrollbar-thumb:hover { background: rgba(0, 107, 91, 0.42); }
/* 欢迎页主标题文案收敛为内网产品名 */
[class*="_headline"] {
  gap: 12px !important;
}
[class*="_headline"] > [class*="_titleGroup"] > span:first-child {
  font-size: 0 !important;
  line-height: 0 !important;
}
[class*="_headline"] > [class*="_titleGroup"] > span:first-child::after {
  content: var(--dsh-product-text, "渝电光明");
  font-size: 27px;
  line-height: 36px;
  font-weight: 650;
  letter-spacing: 0.02em;
  color: var(--dsw-alias-label-primary, #111B19);
}
`

export function apply(ctx) {
  let product = '渝电光明'
  try {
    product =
      JSON.parse(fs.readFileSync('/tmp/dsh-platform-config.json', 'utf8'))
        .product_name || product
  } catch {}
  const cqSvgDataUri =
    'data:image/svg+xml;base64,' +
    'PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCA5NiA5NiIgZmlsbD0ibm9uZSI+' +
    'CiAgPGRlZnM+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9ImNxLWJnIiB4MT0iMTAiIHkxPSI2IiB4Mj0iODYiIHkyPSI5MCIg' +
    'Z3JhZGllbnRVbml0cz0idXNlclNwYWNlT25Vc2UiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjMEI5' +
    'NDdDIi8+CiAgICAgIDxzdG9wIG9mZnNldD0iNTIlIiBzdG9wLWNvbG9yPSIjMDA2QjVCIi8+CiAgICAgIDxzdG9wIG9mZnNl' +
    'dD0iMTAwJSIgc3RvcC1jb2xvcj0iIzAwNDkzRSIvPgogICAgPC9saW5lYXJHcmFkaWVudD4KICAgIDxsaW5lYXJHcmFkaWVu' +
    'dCBpZD0iY3EtcmltIiB4MT0iMTQiIHkxPSI2IiB4Mj0iODIiIHkyPSI5MCIgZ3JhZGllbnRVbml0cz0idXNlclNwYWNlT25V' +
    'c2UiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjOUFGOEUxIiBzdG9wLW9wYWNpdHk9IjAuMzgiLz4K' +
    'ICAgICAgPHN0b3Agb2Zmc2V0PSI1NSUiIHN0b3AtY29sb3I9IiNGRkZGRkYiIHN0b3Atb3BhY2l0eT0iMC4wNiIvPgogICAg' +
    'ICA8c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMwMDJFMjciIHN0b3Atb3BhY2l0eT0iMC4yOCIvPgogICAgPC9s' +
    'aW5lYXJHcmFkaWVudD4KICAgIDxsaW5lYXJHcmFkaWVudCBpZD0iY3EtdGFpbCIgeDE9IjY2IiB5MT0iNTIiIHgyPSI4MCIg' +
    'eTI9IjY2IiBncmFkaWVudFVuaXRzPSJ1c2VyU3BhY2VPblVzZSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29s' +
    'b3I9IiNGRkZGRkYiLz4KICAgICAgPHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjOUVGN0UyIi8+CiAgICA8L2xp' +
    'bmVhckdyYWRpZW50PgogIDwvZGVmcz4KICA8cmVjdCB4PSI0IiB5PSI0IiB3aWR0aD0iODgiIGhlaWdodD0iODgiIHJ4PSIy' +
    'MiIgZmlsbD0idXJsKCNjcS1iZykiLz4KICA8cmVjdCB4PSI0Ljc1IiB5PSI0Ljc1IiB3aWR0aD0iODYuNSIgaGVpZ2h0PSI4' +
    'Ni41IiByeD0iMjEuMjUiIHN0cm9rZT0idXJsKCNjcS1yaW0pIiBzdHJva2Utd2lkdGg9IjEuNSIvPgogIDxwYXRoIGQ9Ik0z' +
    'OC45IDM3LjJBMTQuNSAxNC41IDAgMSAwIDM4LjkgNTguOCIgc3Ryb2tlPSIjRkZGRkZGIiBzdHJva2Utd2lkdGg9IjcuNiIg' +
    'c3Ryb2tlLWxpbmVjYXA9InJvdW5kIi8+CiAgPGNpcmNsZSBjeD0iNjMuNiIgY3k9IjQ4IiByPSIxNC41IiBzdHJva2U9IiNG' +
    'RkZGRkYiIHN0cm9rZS13aWR0aD0iNy42Ii8+CiAgPHBhdGggZD0iTTY4LjYgNTMuNkw3OS4yIDY0LjIiIHN0cm9rZT0idXJs' +
    'KCNjcS10YWlsKSIgc3Ryb2tlLXdpZHRoPSI3LjYiIHN0cm9rZS1saW5lY2FwPSJyb3VuZCIvPgo8L3N2Zz4='
  const literal = JSON.stringify(product)
  const logoLiteral = JSON.stringify(cqSvgDataUri)
  const dynamicCss = `:root { --dsh-product-text: ${literal}; }\n` + SGCC_THEME_CSS

  ctx.on('webserver/index-inject', (table) => {
    table.push({
      kind: 'style',
      placement: 'head',
      text: dynamicCss,
    })
    table.push({
      kind: 'script',
      placement: 'head',
      // 注入全局产品名与 CQ 品牌矢量徽标供原生品牌槽位读取，并持续同步页面 document.title 与标签页图标
      text: `(function(){
        var t=${literal};
        var logo=${logoLiteral};
        window.__DSH_PRODUCT_NAME__=t;
        window.__DSH_BRAND_LOGO__=logo;
        function syncTitle(){ if(document.title!==t) document.title=t; }
        function syncIcon(){
          var links=document.querySelectorAll('link[rel*="icon"]');
          if(!links.length){
            var lk=document.createElement('link');
            lk.rel='icon';
            lk.type='image/svg+xml';
            lk.href=logo;
            document.head.appendChild(lk);
          } else {
            links.forEach(function(l){
              l.type='image/svg+xml';
              if(l.href!==logo) l.href=logo;
            });
          }
        }
        syncTitle();
        syncIcon();
        window.addEventListener('load',function(){ syncTitle(); syncIcon(); });
        var titleEl=document.querySelector('title');
        if(titleEl&&typeof MutationObserver!=='undefined'){
          new MutationObserver(syncTitle).observe(titleEl,{childList:true});
        }
      })();`,
    })
  })
}
