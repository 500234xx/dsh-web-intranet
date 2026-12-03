// dsh-web-branding: 内网版产品名、国网绿（#006B5B）工作台主题注入及 /opt/dsh-fonts 免重构建公文字库同源投喂。
// 严守 docs/agents/customization.md（零侵入上游 node_modules）：经
// webserver/index-inject 注入国网绿主题变量、公文字库 @font-face 样式表并同步页面标题与标签页图标；
// 宿主侧冗余元素隐藏统一归口 dsh-web-nav/src/hostCleanupCss.js 单一事实源。
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'

export const name = 'dsh-web-branding'
// headless 没有 webServer/index-inject；可选注入让本插件只在 web profile 生效
export const inject = {
  webServer: { required: false },
  connection: { required: false },
}

const FONTS_DIR = path.resolve(process.env.DSH_FONTS_DIR || '/opt/dsh-fonts')
const ALLOWED_FONT_EXTS = new Map([
  ['.woff2', ['font/woff2', 'woff2']],
  ['.woff', ['font/woff', 'woff']],
  ['.ttf', ['font/ttf', 'truetype']],
  ['.otf', ['font/otf', 'opentype']],
  ['.ttc', ['font/collection', 'truetype']],
])

function queryFontconfigFamilies(fullPath) {
  try {
    const out = execFileSync('fc-scan', ['--format=%{family}\\n', fullPath], {
      encoding: 'utf8',
      timeout: 2000,
      stdio: ['ignore', 'pipe', 'ignore'],
    })
    const families = new Set()
    for (const line of String(out || '').split(/\r?\n/)) {
      for (const part of line.split(',')) {
        const clean = part.replace(/[\x00-\x1f\x7f"\\]/g, '').trim()
        if (clean && clean.length <= 80) families.add(clean)
      }
    }
    return families
  } catch {
    return new Set()
  }
}

function inferFamiliesForFontFile(fullPath, filename) {
  const ext = path.extname(filename).toLowerCase()
  const stem = filename.slice(0, filename.length - ext.length).trim()
  const families = queryFontconfigFamilies(fullPath)
  if (stem) families.add(stem)

  const joined = [...families].join('|').toLowerCase()
  if (joined.includes('小标宋') || joined.includes('xiaobiaosong')) {
    families.add('方正小标宋简体')
    families.add('方正小标宋_GBK')
    families.add('FZXiaoBiaoSong-B05S')
  }
  if (joined.includes('仿宋') || joined.includes('fangsong') || stem.toLowerCase() === 'simfang') {
    families.add('仿宋_GB2312')
    families.add('仿宋')
    families.add('方正仿宋简体')
    families.add('方正仿宋_GBK')
    families.add('FangSong_GB2312')
    families.add('FangSong')
  }
  if (joined.includes('楷体') || joined.includes('kaiti') || stem.toLowerCase() === 'simkai') {
    families.add('楷体_GB2312')
    families.add('楷体')
    families.add('方正楷体_GBK')
    families.add('KaiTi_GB2312')
    families.add('KaiTi')
  }
  if (joined.includes('黑体') || joined.includes('heiti') || stem.toLowerCase() === 'simhei') {
    families.add('方正黑体_GBK')
    families.add('方正黑体简体')
    families.add('黑体')
    families.add('SimHei')
  }
  if (joined.includes('书宋') || stem.toLowerCase() === 'simsun') {
    families.add('宋体')
    families.add('SimSun')
    families.add('方正书宋简体')
  }
  return [...families]
}

function buildFontsCss() {
  if (!fs.existsSync(FONTS_DIR)) {
    return '/* /opt/dsh-fonts not mounted */\n'
  }
  let entries = []
  try {
    entries = fs.readdirSync(FONTS_DIR, { withFileTypes: true })
  } catch {
    return '/* /opt/dsh-fonts unreadable */\n'
  }
  const rules = []
  for (const ent of entries) {
    if (!ent.isFile() && !ent.isSymbolicLink()) continue
    if (ent.name.startsWith('.')) continue
    const ext = path.extname(ent.name).toLowerCase()
    const fmtInfo = ALLOWED_FONT_EXTS.get(ext)
    if (!fmtInfo) continue
    const full = path.join(FONTS_DIR, ent.name)
    let st
    try {
      st = fs.statSync(full)
    } catch {
      continue
    }
    if (!st.isFile() || st.size <= 0) continue
    const [, formatName] = fmtInfo
    const fileUrl = `./file?name=${encodeURIComponent(ent.name)}`
    for (const fam of inferFamiliesForFontFile(full, ent.name)) {
      const safeFam = fam.replace(/["\\\r\n]/g, '').trim()
      if (!safeFam) continue
      rules.push(
        `@font-face{font-family:"${safeFam}";src:local("${safeFam}"),url("${fileUrl}") format("${formatName}");font-display:swap;}`,
      )
    }
  }
  return rules.length > 0 ? rules.join('\n') + '\n' : '/* /opt/dsh-fonts: using built-in open-source SGCC aliases */\n'
}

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

  const registerFontRoutes = (scope) => {
    if (!scope?.connection?.fetch?.register) return
    scope.effect(
      () =>
        scope.connection.fetch.register({
          path: '/api/dsh-web-fonts/fonts.css',
          methods: ['GET'],
          fetch: async () =>
            new Response(buildFontsCss(), {
              status: 200,
              headers: {
                'content-type': 'text/css; charset=utf-8',
                'cache-control': 'public, max-age=300',
                'x-content-type-options': 'nosniff',
              },
            }),
        }),
      'dsh-web-branding: GET /api/dsh-web-fonts/fonts.css',
    )
    scope.effect(
      () =>
        scope.connection.fetch.register({
          path: '/api/dsh-web-fonts/file',
          methods: ['GET'],
          fetch: async (req) => {
            const u = new URL(req.url || '/', 'http://127.0.0.1')
            const rawName = String(u.searchParams.get('name') || '').trim()
            if (
              !rawName ||
              rawName.startsWith('.') ||
              rawName.includes('/') ||
              rawName.includes('\\') ||
              rawName.includes('..')
            ) {
              return new Response('bad font name', { status: 400 })
            }
            const ext = path.extname(rawName).toLowerCase()
            const fmtInfo = ALLOWED_FONT_EXTS.get(ext)
            if (!fmtInfo) return new Response('unsupported font', { status: 404 })
            const full = path.resolve(FONTS_DIR, rawName)
            if (!full.startsWith(`${FONTS_DIR}${path.sep}`) || !fs.existsSync(full)) {
              return new Response('not found', { status: 404 })
            }
            const buf = fs.readFileSync(full)
            return new Response(buf, {
              status: 200,
              headers: {
                'content-type': fmtInfo[0],
                'cache-control': 'public, max-age=86400',
                'x-content-type-options': 'nosniff',
              },
            })
          },
        }),
      'dsh-web-branding: GET /api/dsh-web-fonts/file',
    )
  }

  if (ctx.connection?.fetch?.register) {
    registerFontRoutes(ctx)
  } else if (typeof ctx.inject === 'function') {
    ctx.inject(['connection'], registerFontRoutes)
  }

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
      // 注入全局产品名、CQ 品牌矢量徽标与同源公文字库样式表，并持续同步页面 document.title 与标签页图标
      text: `(function(){
        var t=${literal};
        var logo=${logoLiteral};
        window.__DSH_PRODUCT_NAME__=t;
        window.__DSH_BRAND_LOGO__=logo;
        var jhp=(location.pathname.match(/^\\/user\\/[^/]+/)||[''])[0];
        if(!document.getElementById('dsh-sgcc-fonts-css')){
          var fl=document.createElement('link');
          fl.id='dsh-sgcc-fonts-css';
          fl.rel='stylesheet';
          fl.href=jhp+'/api/dsh-web-fonts/fonts.css';
          document.head.appendChild(fl);
        }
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
