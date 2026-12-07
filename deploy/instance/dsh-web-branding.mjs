// dsh-web-branding: 内网版产品名（「渝电小信」）、青衡 2.0 主题变量注入及 /opt/dsh-fonts 49 款真公文字库按 mtime 缓存与异步流式投喂。
// 严守 docs/agents/customization.md（零侵入上游 node_modules）：经
// webserver/index-inject 注入主题变量、公文字库 @font-face 样式表并同步页面标题与标签页图标；
// 宿主侧冗余元素隐藏统一归口 dsh-web-nav/src/hostCleanupCss.js 单一事实源。
import { execFile } from 'node:child_process'
import fs from 'node:fs'
import fsp from 'node:fs/promises'
import path from 'node:path'
import { Readable } from 'node:stream'
import { promisify } from 'node:util'

const execFileAsync = promisify(execFile)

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

// 单字库文件字族扫描结果缓存：key = fullPath -> { mtimeMs, size, families }
const fontFileFamilyCache = new Map()
// 目录级 fonts.css 内存缓存：按 /opt/dsh-fonts 目录 mtimeMs + 字体文件数命中
let fontsCssCache = {
  dirMtimeMs: -1,
  fontCount: -1,
  fingerprint: '',
  css: '',
  etag: '',
  inflight: null,
}

async function queryFontconfigFamilies(fullPath) {
  try {
    const { stdout } = await execFileAsync('fc-scan', ['--format=%{family}\\n', fullPath], {
      encoding: 'utf8',
      timeout: 2500,
      windowsHide: true,
    })
    const families = new Set()
    for (const line of String(stdout || '').split(/\r?\n/)) {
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

async function inferFamiliesForFontFile(fullPath, filename, st) {
  const mtimeMs = Math.trunc(st.mtimeMs)
  const size = st.size
  const cached = fontFileFamilyCache.get(fullPath)
  if (cached && cached.mtimeMs === mtimeMs && cached.size === size) {
    return cached.families
  }

  const ext = path.extname(filename).toLowerCase()
  const stem = filename.slice(0, filename.length - ext.length).trim()
  const lowerStem = stem.toLowerCase()
  const families = await queryFontconfigFamilies(fullPath)
  if (stem) families.add(stem)

  const joined = [...families].join('|').toLowerCase()

  // 方正小标宋（FZXBSJW / 方正小标宋简体 / 方正小标宋_GBK）
  if (
    joined.includes('小标宋') ||
    joined.includes('xiaobiaosong') ||
    lowerStem.includes('fzxbs')
  ) {
    families.add('FZXBSJW')
    families.add('FZXBSJW--GB1-0')
    families.add('FZXBSK')
    families.add('方正小标宋简体')
    families.add('方正小标宋_GBK')
    families.add('方正小标宋')
    families.add('FZXiaoBiaoSong-B05S')
    families.add('FZXiaoBiaoSong-B05')
  }

  // 方正超粗黑（FZCCHK / 方正超粗黑_GBK / 方正超粗黑简体）
  if (
    joined.includes('超粗黑') ||
    joined.includes('chaocuhei') ||
    lowerStem.includes('fzcch')
  ) {
    families.add('FZCCHK')
    families.add('FZCCHK--GBK1-0')
    families.add('FZCCHJW')
    families.add('方正超粗黑_GBK')
    families.add('方正超粗黑简体')
    families.add('方正超粗黑')
    families.add('FZChaoCuHei-M10S')
    families.add('FZChaoCuHei-M10')
  }

  // 方正书宋 / 宋体（FZSSK / 方正书宋_GBK / 宋体 / SimSun）
  if (
    joined.includes('书宋') ||
    joined.includes('shusong') ||
    lowerStem.includes('fzss') ||
    lowerStem === 'simsun' ||
    joined.includes('simsun')
  ) {
    families.add('FZSSK')
    families.add('FZSSK--GBK1-0')
    families.add('FZSSJW')
    families.add('方正书宋_GBK')
    families.add('方正书宋简体')
    families.add('宋体')
    families.add('SimSun')
    families.add('NSimSun')
  }

  // 仿宋（仿宋_GB2312 / FZFSK / simfang）
  if (
    joined.includes('仿宋') ||
    joined.includes('fangsong') ||
    lowerStem.includes('fzfs') ||
    lowerStem === 'simfang'
  ) {
    families.add('FZFSK')
    families.add('仿宋_GB2312')
    families.add('仿宋')
    families.add('方正仿宋简体')
    families.add('方正仿宋_GBK')
    families.add('FangSong_GB2312')
    families.add('FangSong')
    families.add('STFangsong')
    families.add('simfang')
  }

  // 楷体（楷体_GB2312 -> FZKTK / simkai）
  if (
    joined.includes('楷体') ||
    joined.includes('kaiti') ||
    lowerStem.includes('fzkt') ||
    lowerStem === 'simkai'
  ) {
    families.add('FZKTK')
    families.add('simkai')
    families.add('楷体_GB2312')
    families.add('楷体')
    families.add('方正楷体_GBK')
    families.add('方正楷体简体')
    families.add('KaiTi_GB2312')
    families.add('KaiTi')
    families.add('STKaiti')
  }

  // 黑体（FZHTK / 黑体 / SimHei）
  if (
    (joined.includes('黑体') && !joined.includes('超粗黑') && !joined.includes('雅黑')) ||
    joined.includes('heiti') ||
    lowerStem.includes('fzht') ||
    lowerStem === 'simhei'
  ) {
    families.add('FZHTK')
    families.add('方正黑体_GBK')
    families.add('方正黑体简体')
    families.add('黑体')
    families.add('SimHei')
    families.add('STHeiti')
  }

  // 华文中宋（STZhongsong）
  if (
    joined.includes('华文中宋') ||
    joined.includes('zhongsong') ||
    lowerStem.includes('stzhong') ||
    lowerStem === 'hwzs'
  ) {
    families.add('华文中宋')
    families.add('STZhongsong')
  }

  // 等线（DengXian）
  if (
    joined.includes('等线') ||
    joined.includes('dengxian') ||
    lowerStem === 'deng' ||
    lowerStem.startsWith('deng')
  ) {
    if (lowerStem.includes('l') && joined.includes('light')) {
      families.add('等线 Light')
      families.add('DengXian Light')
    } else {
      families.add('等线')
      families.add('DengXian')
    }
  }

  // 微软雅黑（Microsoft YaHei）
  if (
    joined.includes('微软雅黑') ||
    joined.includes('microsoft yahei') ||
    joined.includes('yahei') ||
    lowerStem.startsWith('msyh')
  ) {
    families.add('微软雅黑')
    families.add('Microsoft YaHei')
    families.add('Microsoft YaHei UI')
  }

  const list = [...families]
  fontFileFamilyCache.set(fullPath, { mtimeMs, size, families: list })
  return list
}

async function mapWithConcurrency(items, concurrency, mapper) {
  const results = new Array(items.length)
  let cursor = 0
  const workers = Array.from({ length: Math.min(concurrency, items.length) }, async () => {
    while (cursor < items.length) {
      const idx = cursor++
      results[idx] = await mapper(items[idx], idx)
    }
  })
  await Promise.all(workers)
  return results
}

async function getCachedFontsCss() {
  const dirStat = await fsp.stat(FONTS_DIR).catch(() => null)
  if (!dirStat || !dirStat.isDirectory()) {
    return {
      css: '/* /opt/dsh-fonts not mounted */\n',
      etag: '"fonts-unmounted"',
    }
  }

  let entries = []
  try {
    entries = await fsp.readdir(FONTS_DIR, { withFileTypes: true })
  } catch {
    return {
      css: '/* /opt/dsh-fonts unreadable */\n',
      etag: '"fonts-unreadable"',
    }
  }

  const candidateNames = entries
    .filter((ent) => {
      if (!ent.isFile() && !ent.isSymbolicLink()) return false
      if (ent.name.startsWith('.')) return false
      return ALLOWED_FONT_EXTS.has(path.extname(ent.name).toLowerCase())
    })
    .map((ent) => ent.name)
    .sort((a, b) => a.localeCompare(b))

  const dirMtimeMs = Math.trunc(dirStat.mtimeMs)
  const fontCount = candidateNames.length

  if (
    fontsCssCache.css &&
    fontsCssCache.dirMtimeMs === dirMtimeMs &&
    fontsCssCache.fontCount === fontCount
  ) {
    return { css: fontsCssCache.css, etag: fontsCssCache.etag }
  }

  if (fontsCssCache.inflight) {
    return fontsCssCache.inflight
  }

  const buildPromise = (async () => {
    try {
      const ruleGroups = await mapWithConcurrency(candidateNames, 6, async (fileName) => {
        const ext = path.extname(fileName).toLowerCase()
        const fmtInfo = ALLOWED_FONT_EXTS.get(ext)
        if (!fmtInfo) return []
        const full = path.join(FONTS_DIR, fileName)
        const st = await fsp.stat(full).catch(() => null)
        if (!st || !st.isFile() || st.size <= 0) return []
        const [, formatName] = fmtInfo
        const verTag = `${st.size.toString(36)}_${Math.trunc(st.mtimeMs).toString(36)}`
        const fileUrl = `./file?name=${encodeURIComponent(fileName)}&v=${verTag}`
        const fams = await inferFamiliesForFontFile(full, fileName, st)
        const fileRules = []
        for (const fam of fams) {
          const safeFam = fam.replace(/["\\\r\n]/g, '').trim()
          if (!safeFam) continue
          fileRules.push(
            `@font-face{font-family:"${safeFam}";src:local("${safeFam}"),url("${fileUrl}") format("${formatName}");font-display:swap;}`,
          )
        }
        return fileRules
      })

      const rules = ruleGroups.flat()
      const css =
        rules.length > 0
          ? rules.join('\n') + '\n'
          : '/* /opt/dsh-fonts: using built-in open-source SGCC aliases */\n'
      const etag = `"fonts-${dirMtimeMs.toString(16)}-${fontCount}-${Buffer.byteLength(css).toString(16)}"`
      fontsCssCache = {
        dirMtimeMs,
        fontCount,
        fingerprint: `${dirMtimeMs}:${fontCount}`,
        css,
        etag,
        inflight: null,
      }
      return { css, etag }
    } finally {
      if (fontsCssCache.inflight === buildPromise) {
        fontsCssCache.inflight = null
      }
    }
  })()

  fontsCssCache.inflight = buildPromise
  return buildPromise
}

function matchesIfNoneMatch(req, etag) {
  if (!etag) return false
  const raw = String(
    req?.headers?.get?.('if-none-match') ?? req?.headers?.['if-none-match'] ?? '',
  ).trim()
  if (!raw) return false
  if (raw === '*') return true
  return raw
    .split(',')
    .map((part) => part.trim())
    .some((part) => part === etag || part === `W/${etag}`)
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
  content: var(--dsh-product-text, "渝电小信");
  font-size: 27px;
  line-height: 36px;
  font-weight: 650;
  letter-spacing: 0.02em;
  color: var(--dsw-alias-label-primary, #111B19);
}
`

export function apply(ctx) {
  let product = process.env.DSH_PRODUCT_NAME || '渝电小信'
  try {
    product =
      JSON.parse(fs.readFileSync('/tmp/dsh-platform-config.json', 'utf8'))
        .product_name || product
  } catch {}

  const registerWebServerFontRoutes = (scope) => {
    const webServer = scope && scope.webServer
    if (!webServer || typeof webServer.register !== 'function') return false
    scope.effect(
      () =>
        webServer.register({
          kind: 'exact',
          path: '/api/dsh-web-fonts/fonts.css',
          handler: async (req, res) => {
            const method = String(req?.method || 'GET').toUpperCase()
            if (method !== 'GET' && method !== 'HEAD') {
              res.writeHead(405, { Allow: 'GET, HEAD' })
              res.end()
              return
            }
            const { css, etag } = await getCachedFontsCss()
            if (matchesIfNoneMatch(req, etag)) {
              res.writeHead(304, {
                ETag: etag,
                'Cache-Control': 'public, max-age=300',
                'X-Content-Type-Options': 'nosniff',
              })
              res.end()
              return
            }
            const buf = Buffer.from(css, 'utf8')
            res.writeHead(200, {
              'Content-Type': 'text/css; charset=utf-8',
              'Content-Length': String(buf.length),
              ETag: etag,
              'Cache-Control': 'public, max-age=300',
              'X-Content-Type-Options': 'nosniff',
            })
            res.end(method === 'HEAD' ? undefined : buf)
          },
        }),
      'dsh-web-branding: webServer GET /api/dsh-web-fonts/fonts.css',
    )
    scope.effect(
      () =>
        webServer.register({
          kind: 'exact',
          path: '/api/dsh-web-fonts/file',
          handler: async (req, res) => {
            const method = String(req?.method || 'GET').toUpperCase()
            if (method !== 'GET' && method !== 'HEAD') {
              res.writeHead(405, { Allow: 'GET, HEAD' })
              res.end()
              return
            }
            const u = new URL(req.url || '/', 'http://127.0.0.1')
            const rawName = String(u.searchParams.get('name') || '').trim()
            if (
              !rawName ||
              rawName.startsWith('.') ||
              rawName.includes('/') ||
              rawName.includes('\\') ||
              rawName.includes('..')
            ) {
              res.writeHead(400, { 'Content-Type': 'text/plain; charset=utf-8' })
              res.end('bad font name')
              return
            }
            const ext = path.extname(rawName).toLowerCase()
            const fmtInfo = ALLOWED_FONT_EXTS.get(ext)
            if (!fmtInfo) {
              res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' })
              res.end('unsupported font')
              return
            }
            const full = path.resolve(FONTS_DIR, rawName)
            if (!full.startsWith(`${FONTS_DIR}${path.sep}`)) {
              res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' })
              res.end('not found')
              return
            }
            const st = await fsp.stat(full).catch(() => null)
            if (!st || !st.isFile() || st.size <= 0) {
              res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' })
              res.end('not found')
              return
            }
            const etag = `"font-${st.size.toString(16)}-${Math.trunc(st.mtimeMs).toString(16)}"`
            if (matchesIfNoneMatch(req, etag)) {
              res.writeHead(304, {
                ETag: etag,
                'Cache-Control': 'public, max-age=604800, immutable',
                'X-Content-Type-Options': 'nosniff',
              })
              res.end()
              return
            }
            res.writeHead(200, {
              'Content-Type': fmtInfo[0],
              'Content-Length': String(st.size),
              ETag: etag,
              'Cache-Control': 'public, max-age=604800, immutable',
              'X-Content-Type-Options': 'nosniff',
            })
            if (method === 'HEAD') {
              res.end()
              return
            }
            const stream = fs.createReadStream(full)
            stream.on('error', () => {
              if (!res.headersSent) res.writeHead(500)
              res.end()
            })
            stream.pipe(res)
          },
        }),
      'dsh-web-branding: webServer GET /api/dsh-web-fonts/file',
    )
    return true
  }

  const registerFontRoutes = (scope) => {
    if (!scope?.connection?.fetch?.register) return
    scope.effect(
      () =>
        scope.connection.fetch.register({
          path: '/api/dsh-web-fonts/fonts.css',
          methods: ['GET', 'HEAD'],
          fetch: async (req) => {
            const { css, etag } = await getCachedFontsCss()
            if (matchesIfNoneMatch(req, etag)) {
              return new Response(null, {
                status: 304,
                headers: {
                  etag,
                  'cache-control': 'public, max-age=300',
                  'x-content-type-options': 'nosniff',
                },
              })
            }
            return new Response(req?.method === 'HEAD' ? null : css, {
              status: 200,
              headers: {
                'content-type': 'text/css; charset=utf-8',
                etag,
                'cache-control': 'public, max-age=300',
                'x-content-type-options': 'nosniff',
              },
            })
          },
        }),
      'dsh-web-branding: GET /api/dsh-web-fonts/fonts.css',
    )
    scope.effect(
      () =>
        scope.connection.fetch.register({
          path: '/api/dsh-web-fonts/file',
          methods: ['GET', 'HEAD'],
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
            if (!full.startsWith(`${FONTS_DIR}${path.sep}`)) {
              return new Response('not found', { status: 404 })
            }
            const st = await fsp.stat(full).catch(() => null)
            if (!st || !st.isFile() || st.size <= 0) {
              return new Response('not found', { status: 404 })
            }
            const etag = `"font-${st.size.toString(16)}-${Math.trunc(st.mtimeMs).toString(16)}"`
            const commonHeaders = {
              'content-type': fmtInfo[0],
              'content-length': String(st.size),
              etag,
              'cache-control': 'public, max-age=604800, immutable',
              'x-content-type-options': 'nosniff',
            }
            if (matchesIfNoneMatch(req, etag)) {
              return new Response(null, {
                status: 304,
                headers: {
                  etag,
                  'cache-control': 'public, max-age=604800, immutable',
                  'x-content-type-options': 'nosniff',
                },
              })
            }
            if (req?.method === 'HEAD') {
              return new Response(null, { status: 200, headers: commonHeaders })
            }
            const nodeStream = fs.createReadStream(full)
            return new Response(Readable.toWeb(nodeStream), {
              status: 200,
              headers: commonHeaders,
            })
          },
        }),
      'dsh-web-branding: GET /api/dsh-web-fonts/file',
    )
  }

  // 启动后后台异步预热一次公文字库样式表缓存，避免首个页面请求等待 fc-scan
  getCachedFontsCss().catch(() => {})

  if (ctx.webServer && typeof ctx.webServer.register === 'function') {
    registerWebServerFontRoutes(ctx)
  } else if (typeof ctx.inject === 'function') {
    ctx.inject(['webServer'], registerWebServerFontRoutes)
  } else if (ctx.connection?.fetch?.register) {
    registerFontRoutes(ctx)
  }

  // 「灵犀电波 × 信通能量棱镜」高清几何科技矢量徽标（与 @dsh-web/ui BRAND_LOGO_DATA_URI 同源）
  const brandSvgDataUri =
    'data:image/svg+xml;base64,' +
    'PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCA5NiA5NiIgZmlsbD0ibm9uZSI+' +
    'CiAgPGRlZnM+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9Inl4LWJnIiB4MT0iOCIgeTE9IjYiIHgyPSI4OCIgeTI9IjkwIiBn' +
    'cmFkaWVudFVuaXRzPSJ1c2VyU3BhY2VPblVzZSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29sb3I9IiMwRUE4' +
    'OEQiLz4KICAgICAgPHN0b3Agb2Zmc2V0PSI1MCUiIHN0b3AtY29sb3I9IiMwMDZCNUIiLz4KICAgICAgPHN0b3Agb2Zmc2V0' +
    'PSIxMDAlIiBzdG9wLWNvbG9yPSIjMDAzRDMzIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogICAgPGxpbmVhckdyYWRpZW50' +
    'IGlkPSJ5eC1yaW0iIHgxPSIxMiIgeTE9IjYiIHgyPSI4NCIgeTI9IjkwIiBncmFkaWVudFVuaXRzPSJ1c2VyU3BhY2VPblVz' +
    'ZSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29sb3I9IiNCMEZGRjAiIHN0b3Atb3BhY2l0eT0iMC40OCIvPgog' +
    'ICAgICA8c3RvcCBvZmZzZXQ9IjUyJSIgc3RvcC1jb2xvcj0iI0ZGRkZGRiIgc3RvcC1vcGFjaXR5PSIwLjEwIi8+CiAgICAg' +
    'IDxzdG9wIG9mZnNldD0iMTAwJSIgc3RvcC1jb2xvcj0iIzAwMjgyMSIgc3RvcC1vcGFjaXR5PSIwLjM1Ii8+CiAgICA8L2xp' +
    'bmVhckdyYWRpZW50PgogICAgPGxpbmVhckdyYWRpZW50IGlkPSJ5eC1wcmlzbSIgeDE9IjI2IiB5MT0iMTgiIHgyPSI3MCIg' +
    'eTI9Ijc4IiBncmFkaWVudFVuaXRzPSJ1c2VyU3BhY2VPblVzZSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29s' +
    'b3I9IiM4REZDRTYiIHN0b3Atb3BhY2l0eT0iMC4yNiIvPgogICAgICA8c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9' +
    'IiMwMEI4OUMiIHN0b3Atb3BhY2l0eT0iMC4wNiIvPgogICAgPC9saW5lYXJHcmFkaWVudD4KICAgIDxsaW5lYXJHcmFkaWVu' +
    'dCBpZD0ieXgtd2F2ZSIgeDE9IjE4IiB5MT0iNDgiIHgyPSI3OCIgeTI9IjQ4IiBncmFkaWVudFVuaXRzPSJ1c2VyU3BhY2VP' +
    'blVzZSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29sb3I9IiNEN0ZGRjYiLz4KICAgICAgPHN0b3Agb2Zmc2V0' +
    'PSI0OCUiIHN0b3AtY29sb3I9IiNGRkZGRkYiLz4KICAgICAgPHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjOUJG' +
    'OEU0Ii8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogIDwvZGVmcz4KICA8cmVjdCB4PSI0IiB5PSI0IiB3aWR0aD0iODgiIGhl' +
    'aWdodD0iODgiIHJ4PSIyMiIgZmlsbD0idXJsKCN5eC1iZykiLz4KICA8cmVjdCB4PSI0Ljc1IiB5PSI0Ljc1IiB3aWR0aD0i' +
    'ODYuNSIgaGVpZ2h0PSI4Ni41IiByeD0iMjEuMjUiIHN0cm9rZT0idXJsKCN5eC1yaW0pIiBzdHJva2Utd2lkdGg9IjEuNSIv' +
    'PgogIDxwb2x5Z29uIHBvaW50cz0iNDgsMTUgNzYsMzEuNSA3Niw2NC41IDQ4LDgxIDIwLDY0LjUgMjAsMzEuNSIgZmlsbD0i' +
    'dXJsKCN5eC1wcmlzbSkiIHN0cm9rZT0iIzlDRjlFNiIgc3Ryb2tlLW9wYWNpdHk9IjAuMzQiIHN0cm9rZS13aWR0aD0iMS42' +
    'IiBzdHJva2UtbGluZWpvaW49InJvdW5kIi8+CiAgPGNpcmNsZSBjeD0iNDgiIGN5PSI0OCIgcj0iMjIiIHN0cm9rZT0iIzhF' +
    'RjdFMiIgc3Ryb2tlLW9wYWNpdHk9IjAuMjIiIHN0cm9rZS13aWR0aD0iMS41Ii8+CiAgPHBhdGggZD0iTTE5IDUxSDMxLjVM' +
    'NDEuNSAyN0w1My41IDY4TDYzIDQyTDY4LjUgNDhINzciIHN0cm9rZT0idXJsKCN5eC13YXZlKSIgc3Ryb2tlLXdpZHRoPSI2' +
    'LjIiIHN0cm9rZS1saW5lY2FwPSJyb3VuZCIgc3Ryb2tlLWxpbmVqb2luPSJyb3VuZCIvPgogIDxjaXJjbGUgY3g9IjE5IiBj' +
    'eT0iNTEiIHI9IjQuMiIgZmlsbD0iI0ZGRkZGRiIvPgogIDxjaXJjbGUgY3g9IjQxLjUiIGN5PSIyNyIgcj0iMy42IiBmaWxs' +
    'PSIjQjhGRkYwIi8+CiAgPGNpcmNsZSBjeD0iNzciIGN5PSI0OCIgcj0iNSIgZmlsbD0iI0ZGRkZGRiIvPgogIDxjaXJjbGUg' +
    'Y3g9Ijc3IiBjeT0iNDgiIHI9IjguNSIgc3Ryb2tlPSIjOUVGQkU3IiBzdHJva2Utb3BhY2l0eT0iMC40NiIgc3Ryb2tlLXdp' +
    'ZHRoPSIxLjgiLz4KPC9zdmc+'
  const literal = JSON.stringify(product)
  const logoLiteral = JSON.stringify(brandSvgDataUri)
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
      // 注入全局产品名、品牌矢量徽标与同源公文字库样式表，并持续同步页面 document.title 与标签页图标
      text: `(function(){
        var t=${literal};
        var logo=${logoLiteral};
        window.__DSH_PRODUCT_NAME__=t;
        window.__DSH_BRAND_LOGO__=logo;
        var rootEl=document.documentElement;
        if(rootEl){
          rootEl.lang='zh-CN';
          rootEl.setAttribute('translate','no');
          rootEl.classList.add('notranslate');
        }
        if(document.head&&!document.querySelector('meta[name="google"][content="notranslate"]')){
          var gm=document.createElement('meta');
          gm.name='google';
          gm.content='notranslate';
          document.head.appendChild(gm);
        }
        var jhp=(location.pathname.match(/^\\/user\\/[^/]+/)||[''])[0];
        if(!document.getElementById('dsh-sgcc-fonts-css')){
          var fl=document.createElement('link');
          fl.id='dsh-sgcc-fonts-css';
          fl.rel='stylesheet';
          fl.href=jhp+'/api/dsh-web-fonts/fonts.css';
          document.head.appendChild(fl);
        }
        function syncTitle(){ var cur=(window.__DSH_PRODUCT_NAME__||t); if(document.title!==cur) document.title=cur; }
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
