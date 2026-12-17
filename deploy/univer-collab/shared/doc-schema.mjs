/**
 * Univer Core 1.6.3 原生文档/工作簿数据结构（Schema v2）与历史 v1 blocks/sheets 无损迁移共享模块。
 * 纯 ESM 零浏览器依赖，供 server.mjs、浏览器客户端与 Node 并发单测共用。
 */

export const SCHEMA_VERSION = 2

export const TOK = {
  PARAGRAPH: '\r',
  SECTION_BREAK: '\n',
  TABLE_START: '\x1A',
  TABLE_ROW_START: '\x1B',
  TABLE_CELL_START: '\x1C',
  TABLE_CELL_END: '\x1D',
  TABLE_ROW_END: '\x0E',
  TABLE_END: '\x0F',
}

export const DOC_FLAVOR_TRADITIONAL = 1
export const ALIGN_MAP = {
  unspecified: 0,
  left: 1,
  center: 2,
  right: 3,
  justified: 4,
  justify: 4,
  both: 5,
}

const DEFAULT_PAGE_WIDTH = 595
const DEFAULT_PAGE_HEIGHT = 842
const DEFAULT_MARGIN_LR = 48
const DEFAULT_MARGIN_TB = 56
const DEFAULT_CONTENT_WIDTH = DEFAULT_PAGE_WIDTH - DEFAULT_MARGIN_LR * 2 // 499pt

export function sanitizeText(val) {
  return String(val ?? '')
    .replace(/\r\n/g, '\n')
    .replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g, '')
}

function defaultCellBorder() {
  return {
    color: { rgb: '#bfc9c6' },
    width: { v: 1 },
    dashStyle: 0,
  }
}

export function defaultTableBorderDefaults() {
  const b = defaultCellBorder()
  return {
    top: { ...b },
    bottom: { ...b },
    left: { ...b },
    right: { ...b },
    insideHorizontal: { ...b },
    insideVertical: { ...b },
  }
}

export function makeDefaultDocumentStyle() {
  return {
    pageSize: { width: DEFAULT_PAGE_WIDTH, height: DEFAULT_PAGE_HEIGHT },
    documentFlavor: DOC_FLAVOR_TRADITIONAL,
    marginTop: DEFAULT_MARGIN_TB,
    marginBottom: DEFAULT_MARGIN_TB,
    marginLeft: DEFAULT_MARGIN_LR,
    marginRight: DEFAULT_MARGIN_LR,
    renderConfig: { vertexAngle: 0, centerAngle: 0 },
  }
}

function headingFontSize(level) {
  const n = Math.max(1, Math.min(6, Number(level) || 1))
  const sizes = { 1: 20, 2: 16, 3: 14, 4: 13, 5: 12, 6: 11 }
  return sizes[n] || 14
}

function headingNamedStyleType(level) {
  const n = Math.max(1, Math.min(5, Number(level) || 1))
  // Univer NamedStyleType: HEADING_1=2 .. HEADING_5=6
  return n + 1
}

function makeTableObject(tableId, tableRows, colWidthsPt) {
  const colCount = Math.max(
    1,
    colWidthsPt.length,
    tableRows.reduce((m, r) => Math.max(m, (r.tableCells || []).length), 0),
  )
  const widths =
    colWidthsPt.length === colCount
      ? colWidthsPt
      : Array.from({ length: colCount }, () => Math.max(40, Math.floor(DEFAULT_CONTENT_WIDTH / colCount)))
  const totalW = widths.reduce((a, b) => a + b, 0) || DEFAULT_CONTENT_WIDTH
  return {
    tableId,
    tableRows,
    tableColumns: widths.map((w) => ({
      size: { type: 1, width: { v: w } },
    })),
    align: 0,
    indent: { v: 0 },
    textWrap: 0,
    position: {
      positionH: { relativeFrom: 0, posOffset: 0 },
      positionV: { relativeFrom: 0, posOffset: 0 },
    },
    dist: { distB: 0, distL: 0, distR: 0, distT: 0 },
    cellMargin: {
      start: { v: 6 },
      end: { v: 6 },
      top: { v: 4 },
      bottom: { v: 4 },
    },
    borderDefaults: defaultTableBorderDefaults(),
    size: { type: 1, width: { v: totalW } },
  }
}

/**
 * 将历史 v1 `{ kind: 'docx', title, blocks }` 无损迁移为标准 Univer `IDocumentData`。
 */
export function legacyBlocksToUniverDoc(state, unitId = 'doc-1', fallbackTitle = '未命名协同文档') {
  const title = String((state && state.title) || fallbackTitle || '未命名协同文档')
  const rawBlocks =
    state && Array.isArray(state.blocks) && state.blocks.length > 0
      ? state.blocks
      : [{ id: 'b1', type: 'paragraph', text: '' }]

  let ds = ''
  const paragraphs = []
  const textRuns = []
  const tables = []
  const sectionBreaks = []
  const tableSource = {}

  const appendTextLines = (rawText, baseTs = {}, paraStyle = {}, explicitRuns = null) => {
    const textStr = sanitizeText(rawText)
    if (Array.isArray(explicitRuns) && explicitRuns.length > 0) {
      const joined = explicitRuns.map((r) => sanitizeText(r && r.text)).join('')
      if (joined === textStr && !textStr.includes('\n')) {
        for (const r of explicitRuns) {
          const piece = sanitizeText(r && r.text)
          if (!piece) continue
          const st = ds.length
          ds += piece
          const ed = ds.length
          const ts = { ...baseTs }
          if (r.bold) ts.bl = 1
          if (r.italic) ts.it = 1
          if (r.underline) ts.ul = { s: 1 }
          if (r.strike) ts.st = { s: 1 }
          if (r.fontSize) ts.fs = Number(r.fontSize)
          if (r.fontFamily) ts.ff = String(r.fontFamily)
          if (r.color) ts.cl = { rgb: String(r.color) }
          if (r.bgColor) ts.bg = { rgb: String(r.bgColor) }
          if (Object.keys(ts).length > 0) textRuns.push({ st, ed, ts })
        }
        paragraphs.push({
          startIndex: ds.length,
          ...(Object.keys(paraStyle).length > 0 ? { paragraphStyle: { ...paraStyle } } : {}),
        })
        ds += TOK.PARAGRAPH
        return
      }
    }

    const lines = textStr.split('\n')
    for (const line of lines) {
      const st = ds.length
      ds += line
      const ed = ds.length
      if (ed > st && Object.keys(baseTs).length > 0) {
        textRuns.push({ st, ed, ts: { ...baseTs } })
      }
      paragraphs.push({
        startIndex: ds.length,
        ...(Object.keys(paraStyle).length > 0 ? { paragraphStyle: { ...paraStyle } } : {}),
      })
      ds += TOK.PARAGRAPH
    }
  }

  let tblSeq = 0
  for (const blk of rawBlocks) {
    if (!blk || typeof blk !== 'object') continue
    const btype = String(blk.type || 'paragraph').toLowerCase()
    if (btype === 'heading') {
      const lvl = Math.max(1, Math.min(6, Number(blk.level) || 1))
      const align = ALIGN_MAP[String(blk.align || '').toLowerCase()]
      const pStyle = {
        namedStyleType: headingNamedStyleType(lvl),
        spaceAbove: { v: lvl === 1 ? 10 : 6 },
        spaceBelow: { v: 4 },
        ...(align ? { horizontalAlign: align } : {}),
      }
      appendTextLines(blk.text || '', { fs: headingFontSize(lvl), bl: 1 }, pStyle)
    } else if (btype === 'table') {
      const rawRows = Array.isArray(blk.rows) && blk.rows.length > 0 ? blk.rows : [['', '']]
      const colCount = Math.max(
        1,
        rawRows.reduce((m, r) => Math.max(m, Array.isArray(r) ? r.length : 0), 0),
      )
      tblSeq += 1
      const tableId = String(blk.tableId || `tbl_${tblSeq}`)
      const spans = blk.spans && typeof blk.spans === 'object' ? blk.spans : {}
      const tableStart = ds.length
      ds += TOK.TABLE_START
      const tableRows = []

      for (let r = 0; r < rawRows.length; r += 1) {
        const rowArr = Array.isArray(rawRows[r]) ? rawRows[r] : []
        ds += TOK.TABLE_ROW_START
        const tableCells = []
        for (let c = 0; c < colCount; c += 1) {
          ds += TOK.TABLE_CELL_START
          const spInfo = spans[`${r}:${c}`]
          const isCovered = spInfo && (spInfo.rowSpan === 0 || spInfo.columnSpan === 0)
          const rawVal = isCovered ? '' : rowArr[c] ?? ''
          const cellText = sanitizeText(rawVal)
          const cellLines = cellText.split('\n')
          const cellTs = r === 0 ? { fs: 10.5, bl: 1 } : { fs: 10.5 }
          for (const ln of cellLines) {
            const st = ds.length
            ds += ln
            const ed = ds.length
            if (ed > st) {
              textRuns.push({ st, ed, ts: { ...cellTs } })
            }
            paragraphs.push({ startIndex: ds.length })
            ds += TOK.PARAGRAPH
          }
          sectionBreaks.push({ startIndex: ds.length })
          ds += TOK.SECTION_BREAK
          ds += TOK.TABLE_CELL_END

          const cellObj = {
            margin: { start: { v: 6 }, end: { v: 6 }, top: { v: 4 }, bottom: { v: 4 } },
          }
          if (r === 0 && !isCovered) {
            cellObj.backgroundColor = { rgb: '#eef4f2' }
          }
          if (spInfo) {
            if (spInfo.rowSpan !== undefined) cellObj.rowSpan = Number(spInfo.rowSpan)
            if (spInfo.columnSpan !== undefined) cellObj.columnSpan = Number(spInfo.columnSpan)
          }
          tableCells.push(cellObj)
        }
        ds += TOK.TABLE_ROW_END
        tableRows.push({
          tableCells,
          trHeight: { val: { v: 26 }, hRule: 0 },
          ...(r === 0 ? { isFirstRow: 1, repeatHeaderRow: 1 } : {}),
        })
      }

      ds += TOK.TABLE_END
      const tableEnd = ds.length
      tables.push({ startIndex: tableStart, endIndex: tableEnd, tableId })
      const colWidths = Array.isArray(blk.colWidths) ? blk.colWidths.map(Number).filter((x) => x > 0) : []
      tableSource[tableId] = makeTableObject(tableId, tableRows, colWidths)

      // 表格后必须留一个段落以便光标定位与继续输入
      paragraphs.push({ startIndex: ds.length })
      ds += TOK.PARAGRAPH
    } else {
      const align = ALIGN_MAP[String(blk.align || '').toLowerCase()]
      const pStyle = {
        lineSpacing: 1.4,
        ...(align ? { horizontalAlign: align } : {}),
      }
      appendTextLines(blk.text || '', { fs: 11 }, pStyle, blk.runs)
    }
  }

  if (!ds.endsWith(TOK.PARAGRAPH)) {
    paragraphs.push({ startIndex: ds.length })
    ds += TOK.PARAGRAPH
  }
  sectionBreaks.push({ startIndex: ds.length })
  ds += TOK.SECTION_BREAK

  return {
    id: String(unitId || 'doc-1'),
    title,
    body: {
      dataStream: ds,
      paragraphs,
      textRuns,
      tables,
      sectionBreaks,
    },
    tableSource,
    documentStyle: makeDefaultDocumentStyle(),
  }
}

export function defaultUniverDocData(unitId = 'doc-1', title = '未命名协同文档') {
  return legacyBlocksToUniverDoc(
    {
      kind: 'docx',
      title,
      blocks: [
        { id: 'b1', type: 'heading', level: 1, text: title },
        { id: 'b2', type: 'paragraph', text: '' },
      ],
    },
    unitId,
    title,
  )
}

/**
 * 从 Univer `IDocumentData` 提取轻量 v1 `blocks` 投影（仅用于向后兼容旧查询/日志视图，真相源仍为 `univerDoc`）。
 */
export function univerDocToLegacyBlocks(docData, fallbackTitle = '未命名协同文档') {
  const title = String((docData && docData.title) || fallbackTitle || '未命名协同文档')
  const body = (docData && docData.body) || {}
  const ds = String(body.dataStream || '')
  const paraByIdx = new Map()
  for (const p of Array.isArray(body.paragraphs) ? body.paragraphs : []) {
    if (p && typeof p.startIndex === 'number') paraByIdx.set(p.startIndex, p)
  }

  const blocks = []
  let seq = 0
  let i = 0
  let curText = ''
  const flushPara = (paraIdx) => {
    const pObj = paraByIdx.get(paraIdx)
    const nst = pObj && pObj.paragraphStyle ? Number(pObj.paragraphStyle.namedStyleType || 0) : 0
    seq += 1
    if (nst >= 2 && nst <= 7) {
      blocks.push({ id: `b${seq}`, type: 'heading', level: Math.min(6, nst - 1), text: curText })
    } else {
      blocks.push({ id: `b${seq}`, type: 'paragraph', text: curText })
    }
    curText = ''
  }

  while (i < ds.length) {
    const ch = ds[i]
    if (ch === TOK.TABLE_START) {
      if (curText) {
        flushPara(i)
      }
      i += 1
      const rows = []
      let curRow = null
      let inCell = false
      let cellBuf = ''
      while (i < ds.length && ds[i] !== TOK.TABLE_END) {
        const tc = ds[i]
        if (tc === TOK.TABLE_ROW_START) {
          curRow = []
        } else if (tc === TOK.TABLE_ROW_END) {
          if (curRow) rows.push(curRow)
          curRow = null
        } else if (tc === TOK.TABLE_CELL_START) {
          inCell = true
          cellBuf = ''
        } else if (tc === TOK.TABLE_CELL_END) {
          if (curRow) curRow.push(cellBuf.replace(/\n+$/, ''))
          inCell = false
          cellBuf = ''
        } else if (inCell) {
          if (tc === TOK.PARAGRAPH) cellBuf += '\n'
          else if (tc !== TOK.SECTION_BREAK) cellBuf += tc
        }
        i += 1
      }
      if (i < ds.length && ds[i] === TOK.TABLE_END) i += 1
      seq += 1
      blocks.push({ id: `b${seq}`, type: 'table', rows })
      continue
    }
    if (ch === TOK.PARAGRAPH) {
      flushPara(i)
    } else if (ch !== TOK.SECTION_BREAK && ch !== '\x00') {
      curText += ch
    }
    i += 1
  }

  if (blocks.length === 0) {
    blocks.push({ id: 'b1', type: 'paragraph', text: '' })
  }
  return { kind: 'docx', title, blocks }
}

// ---- Excel / Univer Sheets（IWorkbookData）双向转换与迁移 ----

export function colLettersToIndex(letters) {
  const s = String(letters || '').toUpperCase().trim()
  let n = 0
  for (let i = 0; i < s.length; i += 1) {
    const code = s.charCodeAt(i)
    if (code < 65 || code > 90) return -1
    n = n * 26 + (code - 64)
  }
  return n - 1
}

export function indexToColLetters(idx) {
  let n = Number(idx) + 1
  let s = ''
  while (n > 0) {
    const r = (n - 1) % 26
    s = String.fromCharCode(65 + r) + s
    n = Math.floor((n - 1) / 26)
  }
  return s || 'A'
}

export function parseA1Range(rngStr) {
  const m = String(rngStr || '')
    .trim()
    .match(/^([A-Za-z]+)(\d+):([A-Za-z]+)(\d+)$/)
  if (!m) return null
  const c1 = colLettersToIndex(m[1])
  const r1 = Number(m[2]) - 1
  const c2 = colLettersToIndex(m[3])
  const r2 = Number(m[4]) - 1
  if (c1 < 0 || c2 < 0 || r1 < 0 || r2 < 0) return null
  return {
    startRow: Math.min(r1, r2),
    endRow: Math.max(r1, r2),
    startColumn: Math.min(c1, c2),
    endColumn: Math.max(c1, c2),
  }
}

export function formatA1Range(m) {
  if (!m || typeof m !== 'object') return ''
  const sr = Number(m.startRow)
  const er = Number(m.endRow)
  const sc = Number(m.startColumn)
  const ec = Number(m.endColumn)
  if (![sr, er, sc, ec].every(Number.isFinite)) return ''
  return `${indexToColLetters(sc)}${sr + 1}:${indexToColLetters(ec)}${er + 1}`
}

export function primitiveToUniverCell(val) {
  if (val === '' || val === null || val === undefined) return null
  if (typeof val === 'boolean') return { v: val ? 1 : 0, t: 3 }
  if (typeof val === 'number' && Number.isFinite(val)) return { v: val, t: 2 }
  const s = String(val)
  if (!s) return null
  if (s.startsWith('=')) return { f: s }
  return { v: s, t: 1 }
}

export function legacySheetsToUniverWorkbook(state, unitId = 'wb-1', fallbackTitle = '未命名协同表格') {
  const name = String((state && state.title) || fallbackTitle || '未命名协同表格')
  const rawSheets =
    state && Array.isArray(state.sheets) && state.sheets.length > 0
      ? state.sheets
      : [{ id: 'sheet-1', name: 'Sheet1', rows: [], merges: [], colWidths: {} }]

  const sheetOrder = []
  const sheets = {}
  for (let i = 0; i < rawSheets.length; i += 1) {
    const sh = rawSheets[i] || {}
    const sid = String(sh.id || `sheet-${i + 1}`)
    sheetOrder.push(sid)
    const rows = Array.isArray(sh.rows) ? sh.rows : []
    const usedRows = rows.length
    const usedCols = rows.reduce((m, r) => Math.max(m, Array.isArray(r) ? r.length : 0), 0)
    const cellData = {}
    for (let r = 0; r < rows.length; r += 1) {
      const rowArr = Array.isArray(rows[r]) ? rows[r] : []
      for (let c = 0; c < rowArr.length; c += 1) {
        const cell = primitiveToUniverCell(rowArr[c])
        if (cell) {
          if (!cellData[r]) cellData[r] = {}
          cellData[r][c] = cell
        }
      }
    }
    const mergeData = []
    for (const rng of Array.isArray(sh.merges) ? sh.merges : []) {
      const parsed = typeof rng === 'string' ? parseA1Range(rng) : rng
      if (parsed && Number.isFinite(parsed.startRow)) {
        mergeData.push({
          startRow: Number(parsed.startRow),
          endRow: Number(parsed.endRow),
          startColumn: Number(parsed.startColumn),
          endColumn: Number(parsed.endColumn),
        })
      }
    }
    const columnData = {}
    if (sh.colWidths && typeof sh.colWidths === 'object') {
      for (const [k, w] of Object.entries(sh.colWidths)) {
        const ci = /^\d+$/.test(k) ? Number(k) : colLettersToIndex(k)
        const numW = Number(w)
        if (ci >= 0 && Number.isFinite(numW) && numW > 0) {
          columnData[ci] = { w: Math.max(36, Math.min(600, Math.round(numW * 8))) }
        }
      }
    }
    sheets[sid] = {
      id: sid,
      name: String(sh.name || `Sheet${i + 1}`).slice(0, 31),
      rowCount: Math.max(100, usedRows + 40),
      columnCount: Math.max(26, usedCols + 10),
      defaultColumnWidth: 100,
      defaultRowHeight: 24,
      cellData,
      mergeData,
      columnData,
      rowData: {},
    }
  }

  return {
    id: String(unitId || 'wb-1'),
    name,
    appVersion: '3.0.0-alpha',
    locale: 'zhCN',
    styles: {},
    sheetOrder,
    sheets,
    resources: [],
  }
}

export function defaultUniverWorkbookData(unitId = 'wb-1', title = '未命名协同表格') {
  return legacySheetsToUniverWorkbook(
    {
      kind: 'xlsx',
      title,
      sheets: [{ id: 'sheet-1', name: 'Sheet1', rows: [], merges: [], colWidths: {} }],
    },
    unitId,
    title,
  )
}

export function univerWorkbookToLegacySheets(wbData, fallbackTitle = '未命名协同表格') {
  const title = String((wbData && wbData.name) || fallbackTitle || '未命名协同表格')
  const order = Array.isArray(wbData && wbData.sheetOrder) ? wbData.sheetOrder : Object.keys((wbData && wbData.sheets) || {})
  const sheetsObj = (wbData && wbData.sheets) || {}
  const sheets = []

  for (const sid of order) {
    const sh = sheetsObj[sid]
    if (!sh || typeof sh !== 'object') continue
    const cellData = sh.cellData && typeof sh.cellData === 'object' ? sh.cellData : {}
    let maxR = 0
    let maxC = 0
    for (const [rk, rowMap] of Object.entries(cellData)) {
      const r = Number(rk)
      if (!Number.isFinite(r) || !rowMap || typeof rowMap !== 'object') continue
      for (const [ck, cell] of Object.entries(rowMap)) {
        const c = Number(ck)
        if (!Number.isFinite(c) || !cell || typeof cell !== 'object') continue
        const hasVal = cell.f || (cell.v !== undefined && cell.v !== null && cell.v !== '')
        if (hasVal) {
          if (r + 1 > maxR) maxR = r + 1
          if (c + 1 > maxC) maxC = c + 1
        }
      }
    }
    const rows = []
    for (let r = 0; r < Math.max(1, maxR); r += 1) {
      const rowArr = []
      const rowMap = cellData[r] || {}
      for (let c = 0; c < Math.max(1, maxC); c += 1) {
        const cell = rowMap[c]
        if (!cell) {
          rowArr.push('')
        } else if (cell.f) {
          rowArr.push(String(cell.f))
        } else if (cell.t === 3) {
          rowArr.push(Boolean(cell.v))
        } else if (cell.v !== undefined && cell.v !== null) {
          rowArr.push(cell.v)
        } else {
          rowArr.push('')
        }
      }
      rows.push(rowArr)
    }
    const merges = (Array.isArray(sh.mergeData) ? sh.mergeData : []).map(formatA1Range).filter(Boolean)
    const colWidths = {}
    if (sh.columnData && typeof sh.columnData === 'object') {
      for (const [ck, colObj] of Object.entries(sh.columnData)) {
        const ci = Number(ck)
        if (Number.isFinite(ci) && colObj && Number.isFinite(Number(colObj.w))) {
          colWidths[indexToColLetters(ci)] = Math.round((Number(colObj.w) / 8) * 10) / 10
        }
      }
    }
    sheets.push({
      id: String(sid),
      name: String(sh.name || 'Sheet1'),
      rows,
      merges,
      colWidths,
    })
  }
  return { kind: 'xlsx', title, sheets }
}

/**
 * 统一规范化任意传入状态（兼容历史 v1 `blocks`/`sheets` 与新 v2 `univerDoc`/`univerWorkbook`）。
 */
export function normalizeCollabStateToV2(state, docType, unitId, fallbackTitle) {
  const dtype = docType === 'xlsx' ? 'xlsx' : 'docx'
  const title = String((state && state.title) || fallbackTitle || (dtype === 'xlsx' ? '未命名协同表格' : '未命名协同文档'))

  if (dtype === 'xlsx') {
    let wb
    if (state && state.univerWorkbook && typeof state.univerWorkbook === 'object' && state.univerWorkbook.sheets) {
      wb = structuredClone(state.univerWorkbook)
      wb.id = String(unitId || wb.id || 'wb-1')
      wb.name = wb.name || title
      wb.locale = wb.locale || 'zhCN'
      wb.styles = wb.styles && typeof wb.styles === 'object' ? wb.styles : {}
      wb.sheetOrder = Array.isArray(wb.sheetOrder) && wb.sheetOrder.length > 0 ? wb.sheetOrder : Object.keys(wb.sheets)
      wb.resources = Array.isArray(wb.resources) ? wb.resources : []
    } else {
      wb = legacySheetsToUniverWorkbook(state, unitId, title)
    }
    return {
      schemaVersion: SCHEMA_VERSION,
      kind: 'xlsx',
      title,
      univerWorkbook: wb,
    }
  }

  let doc
  if (state && state.univerDoc && typeof state.univerDoc === 'object' && state.univerDoc.body && typeof state.univerDoc.body.dataStream === 'string') {
    doc = structuredClone(state.univerDoc)
    doc.id = String(unitId || doc.id || 'doc-1')
    doc.title = doc.title || title
    if (!doc.documentStyle || typeof doc.documentStyle !== 'object') {
      doc.documentStyle = makeDefaultDocumentStyle()
    } else if (!doc.documentStyle.pageSize) {
      doc.documentStyle = { ...makeDefaultDocumentStyle(), ...doc.documentStyle }
    }
    if (!doc.body.paragraphs) doc.body.paragraphs = []
    if (!doc.body.sectionBreaks) doc.body.sectionBreaks = []
    if (!doc.body.textRuns) doc.body.textRuns = []
    if (!doc.body.tables) doc.body.tables = []
    if (!doc.tableSource) doc.tableSource = {}
  } else {
    doc = legacyBlocksToUniverDoc(state, unitId, title)
  }
  return {
    schemaVersion: SCHEMA_VERSION,
    kind: 'docx',
    title,
    univerDoc: doc,
  }
}

export function exportCollabStatePayload(v2State, docType, fallbackTitle) {
  const dtype = docType === 'xlsx' ? 'xlsx' : 'docx'
  const title = String((v2State && v2State.title) || fallbackTitle || '未命名协同文档')
  if (dtype === 'xlsx') {
    const wb = (v2State && v2State.univerWorkbook) || defaultUniverWorkbookData('wb-1', title)
    const legacy = univerWorkbookToLegacySheets(wb, title)
    return {
      schemaVersion: SCHEMA_VERSION,
      kind: 'xlsx',
      title,
      univerWorkbook: wb,
      sheets: legacy.sheets,
    }
  }
  const doc = (v2State && v2State.univerDoc) || defaultUniverDocData('doc-1', title)
  const legacy = univerDocToLegacyBlocks(doc, title)
  return {
    schemaVersion: SCHEMA_VERSION,
    kind: 'docx',
    title,
    univerDoc: doc,
    blocks: legacy.blocks,
  }
}

// ---- Y.Doc <-> Univer Workbook (Sheets CRDT) 双向映射 ----

export function populateYDocFromWorkbook(Y, ydoc, wbData, title) {
  const wb = wbData && wbData.sheets ? wbData : defaultUniverWorkbookData('wb-1', title)
  ydoc.transact(() => {
    const meta = ydoc.getMap('meta')
    meta.set('schemaVersion', SCHEMA_VERSION)
    meta.set('kind', 'xlsx')
    meta.set('title', String(title || wb.name || '未命名协同表格'))
    meta.set('unitId', String(wb.id || 'wb-1'))

    const stylesMap = ydoc.getMap('styles')
    for (const k of Array.from(stylesMap.keys())) stylesMap.delete(k)
    if (wb.styles && typeof wb.styles === 'object') {
      for (const [sk, sv] of Object.entries(wb.styles)) {
        if (sv && typeof sv === 'object') {
          stylesMap.set(String(sk), JSON.stringify(sv))
        }
      }
    }

    const resMap = ydoc.getMap('resources')
    for (const k of Array.from(resMap.keys())) resMap.delete(k)
    if (Array.isArray(wb.resources)) {
      for (const res of wb.resources) {
        if (res && res.name) {
          resMap.set(String(res.name), String(res.data || ''))
        }
      }
    }

    const sheetOrder = ydoc.getArray('sheetOrder')
    if (sheetOrder.length > 0) sheetOrder.delete(0, sheetOrder.length)
    const sheetsMap = ydoc.getMap('sheets')
    for (const k of Array.from(sheetsMap.keys())) sheetsMap.delete(k)

    const order = Array.isArray(wb.sheetOrder) && wb.sheetOrder.length > 0 ? wb.sheetOrder : Object.keys(wb.sheets || {})
    for (const rawSid of order) {
      const sid = String(rawSid)
      const sh = wb.sheets[sid]
      if (!sh || typeof sh !== 'object') continue
      sheetOrder.push([sid])
      const sm = new Y.Map()
      sm.set('name', String(sh.name || sid))
      sm.set('rowCount', Math.max(20, Number(sh.rowCount || 100)))
      sm.set('columnCount', Math.max(8, Number(sh.columnCount || 26)))
      sm.set('defaultColumnWidth', Number(sh.defaultColumnWidth || 100))
      sm.set('defaultRowHeight', Number(sh.defaultRowHeight || 24))
      sm.set('mergeData', JSON.stringify(Array.isArray(sh.mergeData) ? sh.mergeData : []))
      sm.set('columnData', JSON.stringify(sh.columnData && typeof sh.columnData === 'object' ? sh.columnData : {}))
      sm.set('rowData', JSON.stringify(sh.rowData && typeof sh.rowData === 'object' ? sh.rowData : {}))
      if (sh.freeze) sm.set('freeze', JSON.stringify(sh.freeze))
      if (sh.tabColor) sm.set('tabColor', String(sh.tabColor))
      if (sh.hidden !== undefined) sm.set('hidden', Number(sh.hidden))

      const cells = new Y.Map()
      const cd = sh.cellData && typeof sh.cellData === 'object' ? sh.cellData : {}
      for (const [rk, rowObj] of Object.entries(cd)) {
        if (!rowObj || typeof rowObj !== 'object') continue
        for (const [ck, cell] of Object.entries(rowObj)) {
          if (!cell || typeof cell !== 'object') continue
          const hasData =
            cell.f !== undefined ||
            (cell.v !== undefined && cell.v !== null && cell.v !== '') ||
            cell.s !== undefined ||
            cell.p !== undefined
          if (hasData) {
            cells.set(`${rk}:${ck}`, JSON.stringify(cell))
          }
        }
      }
      sm.set('cells', cells)
      sheetsMap.set(sid, sm)
    }
  })
}

export function extractWorkbookFromYDoc(ydoc, fallbackUnitId = 'wb-1', fallbackTitle = '未命名协同表格') {
  const meta = ydoc.getMap('meta')
  const unitId = String(meta.get('unitId') || fallbackUnitId || 'wb-1')
  const title = String(meta.get('title') || fallbackTitle || '未命名协同表格')
  const styles = {}
  const stylesMap = ydoc.getMap('styles')
  stylesMap.forEach((v, k) => {
    try {
      styles[k] = typeof v === 'string' ? JSON.parse(v) : v
    } catch {}
  })
  const resources = []
  const resMap = ydoc.getMap('resources')
  resMap.forEach((v, k) => {
    resources.push({ name: String(k), data: String(v || '') })
  })

  const sheetOrder = []
  const sheets = {}
  const rawOrder = ydoc.getArray('sheetOrder').toArray()
  const sheetsMap = ydoc.getMap('sheets')

  for (const rawSid of rawOrder) {
    const sid = String(rawSid)
    const sm = sheetsMap.get(sid)
    if (!sm) continue
    sheetOrder.push(sid)
    const cellData = {}
    const cells = sm.get('cells')
    if (cells && typeof cells.forEach === 'function') {
      cells.forEach((rawVal, key) => {
        const parts = String(key).split(':')
        if (parts.length !== 2) return
        const r = Number(parts[0])
        const c = Number(parts[1])
        if (!Number.isFinite(r) || !Number.isFinite(c)) return
        let cellObj = null
        if (typeof rawVal === 'string') {
          try {
            const parsed = JSON.parse(rawVal)
            cellObj = parsed && typeof parsed === 'object' ? parsed : primitiveToUniverCell(parsed)
          } catch {
            cellObj = primitiveToUniverCell(rawVal)
          }
        } else if (rawVal && typeof rawVal === 'object') {
          cellObj = rawVal
        } else {
          cellObj = primitiveToUniverCell(rawVal)
        }
        if (cellObj) {
          if (!cellData[r]) cellData[r] = {}
          cellData[r][c] = cellObj
        }
      })
    }

    let mergeData = []
    let columnData = {}
    let rowData = {}
    let freeze
    try {
      const mRaw = sm.get('mergeData') || sm.get('merges')
      const mParsed = typeof mRaw === 'string' ? JSON.parse(mRaw) : mRaw
      if (Array.isArray(mParsed)) {
        mergeData = mParsed
          .map((m) => (typeof m === 'string' ? parseA1Range(m) : m))
          .filter((m) => m && Number.isFinite(m.startRow))
      }
    } catch {}
    try {
      const cRaw = sm.get('columnData')
      const cParsed = typeof cRaw === 'string' ? JSON.parse(cRaw) : cRaw
      if (cParsed && typeof cParsed === 'object') columnData = cParsed
    } catch {}
    try {
      const rRaw = sm.get('rowData')
      const rParsed = typeof rRaw === 'string' ? JSON.parse(rRaw) : rRaw
      if (rParsed && typeof rParsed === 'object') rowData = rParsed
    } catch {}
    try {
      const fRaw = sm.get('freeze')
      if (fRaw) freeze = typeof fRaw === 'string' ? JSON.parse(fRaw) : fRaw
    } catch {}

    const shObj = {
      id: sid,
      name: String(sm.get('name') || sid),
      rowCount: Math.max(20, Number(sm.get('rowCount') || 100)),
      columnCount: Math.max(8, Number(sm.get('columnCount') || sm.get('colCount') || 26)),
      defaultColumnWidth: Number(sm.get('defaultColumnWidth') || 100),
      defaultRowHeight: Number(sm.get('defaultRowHeight') || 24),
      cellData,
      mergeData,
      columnData,
      rowData,
    }
    if (freeze) shObj.freeze = freeze
    const tabColor = sm.get('tabColor')
    if (tabColor) shObj.tabColor = String(tabColor)
    const hidden = sm.get('hidden')
    if (hidden !== undefined) shObj.hidden = Number(hidden)
    sheets[sid] = shObj
  }

  if (sheetOrder.length === 0) {
    return defaultUniverWorkbookData(unitId, title)
  }

  return {
    id: unitId,
    name: title,
    appVersion: '3.0.0-alpha',
    locale: 'zhCN',
    styles,
    sheetOrder,
    sheets,
    resources,
  }
}
