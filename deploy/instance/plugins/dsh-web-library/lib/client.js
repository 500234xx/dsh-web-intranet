// 企业资料库整页客户端（dsh-web-library）：
// 1. 左侧一级导航「资料库」（order: -20，位于「新对话」正下方、「工具箱」上方）；
// 2. 双栏工作区（左侧：+新建、最近[最近浏览/与我共享/我的收藏]、对话产物、我的资料、团队空间[标准母版库/部门空间/项目空间]；
//    右侧：全文分块检索、文件夹层级列表、.md 协同富文本编辑、.csv 协同数据表、划词评论、历史版本回滚、Fail-Loud AI 润色、
//    以及 .docx / .xlsx / .pptx / .pdf / .html 零下载高清预览）；
// 3. 原生接入 DSH 对话输入框 `@` 触发器（ctx.inputTriggers）与全局母版/资料选择弹窗（window.__dshLibraryPickModal）。
window.__ModuleLoader__.load({
    id: 'dsh-web-library',
    factory: (require) => {
        var module = { exports: {} };
        var exports = module.exports;
        const React = require('react');
        const { jsx, jsxs, Fragment } = require('react/jsx-runtime');

        const NS = 'dsh-web-library';
        const PANEL_ID = 'library';
        const PBASE = '/services/platform';

        const LIB_CSS = `
.dsh-lib-shell {
    display: grid;
    grid-template-columns: 236px minmax(0, 1fr);
    height: 100%;
    width: 100%;
    background: var(--dsw-alias-bg-base, #FFFFFF);
    color: var(--dsw-alias-label-primary, #111B19);
    font-size: 13.5px;
}
.dsh-lib-rail {
    background: var(--dsw-alias-bg-layer-1, rgba(0, 107, 91, 0.025));
    border-right: 1px solid var(--dsw-alias-border-l3, rgba(120, 135, 131, 0.20));
    padding: 16px 12px;
    display: flex;
    flex-direction: column;
    gap: 14px;
    overflow-y: auto;
}
.dsh-lib-new-wrap { position: relative; }
.dsh-lib-new-btn {
    width: 100%;
    height: 36px;
    border-radius: 8px;
    border: 1px solid #006B5B;
    background: #006B5B;
    color: #FFFFFF;
    font-size: 13.5px;
    font-weight: 600;
    cursor: pointer;
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    font-family: inherit;
    transition: opacity .12s;
}
.dsh-lib-new-btn:hover { opacity: .92; }
.dsh-lib-new-menu {
    position: absolute;
    top: 42px;
    left: 0;
    right: 0;
    z-index: 40;
    background: var(--dsw-alias-bg-layer-2, #FFFFFF);
    border: 1px solid var(--dsw-alias-border-l2, rgba(120, 135, 131, 0.28));
    border-radius: 10px;
    padding: 5px;
    box-shadow: 0 10px 28px rgba(0, 0, 0, 0.18);
}
.dsh-lib-new-item {
    width: 100%;
    text-align: left;
    border: 0;
    background: transparent;
    padding: 8px 10px;
    border-radius: 7px;
    font-size: 13px;
    color: var(--dsw-alias-label-primary, #182220);
    cursor: pointer;
    font-family: inherit;
}
.dsh-lib-new-item:hover {
    background: rgba(0, 107, 91, 0.10);
    color: #006B5B;
}
.dsh-lib-sec-label {
    font-size: 11.5px;
    font-weight: 600;
    color: var(--dsw-alias-label-tertiary, #788783);
    padding: 0 8px;
    margin-bottom: 4px;
    display: flex;
    align-items: center;
    justify-content: space-between;
}
.dsh-lib-nav-btn {
    width: 100%;
    height: 34px;
    padding: 0 10px;
    border: 0;
    border-radius: 8px;
    background: transparent;
    color: var(--dsw-alias-label-secondary, #4A5956);
    font-size: 13px;
    font-weight: 500;
    cursor: pointer;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    text-align: left;
    font-family: inherit;
    margin-bottom: 2px;
}
.dsh-lib-nav-btn:hover {
    background: var(--dsw-alias-interactive-bg-hover, rgba(0, 107, 91, 0.06));
    color: var(--dsw-alias-label-primary, #111B19);
}
.dsh-lib-nav-btn.on {
    background: rgba(0, 107, 91, 0.11);
    color: #008773;
    font-weight: 600;
}
.dsh-lib-main {
    display: flex;
    flex-direction: column;
    height: 100%;
    min-width: 0;
    overflow: hidden;
}
.dsh-lib-topbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 14px 24px;
    border-bottom: 1px solid var(--dsw-alias-border-l3, rgba(120, 135, 131, 0.20));
    flex-wrap: wrap;
}
.dsh-lib-body {
    flex: 1;
    overflow-y: auto;
    padding: 18px 24px 36px;
}
.dsh-lib-btn {
    height: 30px;
    padding: 0 12px;
    border-radius: 7px;
    border: 1px solid var(--dsw-alias-border-l2, rgba(120, 135, 131, 0.28));
    background: var(--dsw-alias-bg-layer-2, rgba(255, 255, 255, 0.04));
    color: var(--dsw-alias-label-primary, #243330);
    font-size: 12.5px;
    font-weight: 500;
    cursor: pointer;
    font-family: inherit;
    display: inline-flex;
    align-items: center;
    gap: 5px;
    flex-shrink: 0;
    white-space: nowrap;
    transition: border-color .14s, color .14s;
}
.dsh-lib-btn:hover { border-color: #006B5B; color: #006B5B; }
.dsh-lib-btn.pri { background: #006B5B; border-color: #006B5B; color: #FFFFFF; }
.dsh-lib-btn.pri:hover { color: #FFFFFF; opacity: .92; }
.dsh-lib-btn.danger { border-color: rgba(220,38,38,.34); color: #DC2626; }
.dsh-lib-btn.danger:hover { border-color: #DC2626; background: rgba(220,38,38,.08); }
.dsh-lib-inp {
    height: 32px;
    padding: 0 11px;
    border-radius: 8px;
    border: 1px solid var(--dsw-alias-border-l2, rgba(120, 135, 131, 0.30));
    background: var(--dsw-alias-bg-layer-1, transparent);
    color: var(--dsw-alias-label-primary, #111B19);
    font-size: 13px;
    font-family: inherit;
    box-sizing: border-box;
}
.dsh-lib-inp:focus {
    outline: none;
    border-color: #006B5B;
    box-shadow: 0 0 0 2px rgba(0, 107, 91, 0.14);
}
.dsh-lib-list-head,
.dsh-lib-row {
    display: grid;
    grid-template-columns: minmax(180px, 1fr) minmax(100px, 140px) 84px 136px auto;
    align-items: center;
    gap: 12px;
}
.dsh-lib-list-head {
    padding: 6px 12px;
    font-size: 12px;
    color: var(--dsw-alias-label-tertiary, #788783);
    border-bottom: 1px solid var(--dsw-alias-border-l3, rgba(120, 135, 131, 0.22));
}
.dsh-lib-row {
    padding: 10px 12px;
    border-bottom: 0.5px solid var(--dsw-alias-border-l3, rgba(120, 135, 131, 0.16));
    border-radius: 8px;
    cursor: pointer;
}
.dsh-lib-row:hover {
    background: var(--dsw-alias-interactive-bg-hover, rgba(0, 107, 91, 0.05));
}
.dsh-lib-ext {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 40px;
    height: 22px;
    padding: 0 6px;
    border-radius: 5px;
    font-size: 10.5px;
    font-weight: 700;
    letter-spacing: .02em;
    flex-shrink: 0;
}
.dsh-lib-grid-table {
    border-collapse: collapse;
    width: 100%;
    font-size: 13px;
}
.dsh-lib-grid-table th, .dsh-lib-grid-table td {
    border: 1px solid var(--dsw-alias-border-l2, rgba(120, 135, 131, 0.28));
    padding: 0;
}
.dsh-lib-grid-table thead th {
    position: sticky;
    top: 0;
    z-index: 2;
    background: var(--dsw-alias-bg-layer-2, #F4F7F6);
    font-weight: 600;
}
.dsh-lib-grid-table .row-idx {
    width: 38px;
    min-width: 38px;
    text-align: center;
    font-size: 11.5px;
    color: var(--dsw-alias-label-tertiary, #788783);
    background: var(--dsw-alias-bg-layer-1, rgba(0, 107, 91, 0.03));
    padding: 6px 4px;
    user-select: none;
}
.dsh-lib-grid-table input {
    width: 100%;
    border: 0;
    padding: 7px 9px;
    font-size: 13px;
    background: transparent;
    color: inherit;
    outline: none;
    box-sizing: border-box;
    font-family: inherit;
}
.dsh-lib-grid-table thead input {
    font-weight: 600;
}
.dsh-lib-grid-table input:focus {
    background: rgba(0, 107, 91, 0.08);
}
`;

        function ensureLibStyle() {
            if (typeof document === 'undefined' || document.getElementById('dsh-web-library-css')) return;
            const s = document.createElement('style');
            s.id = 'dsh-web-library-css';
            s.textContent = LIB_CSS;
            document.head.appendChild(s);
        }

        function warmPlatformSession() {
            const m = location.pathname.match(/^\/user\/([^/]+)(?:\/|$)/);
            const expected = m ? decodeURIComponent(m[1]) : '';
            if (!window.__dshPlatformWarm) {
                window.__dshPlatformWarm = fetch(`${PBASE}/api/whoami`, { credentials: 'same-origin' })
                    .then((r) => (r.ok ? r.json() : null))
                    .catch(() => null)
                    .then((me) => {
                        if (me && (!expected || me.username === expected)) return me;
                        return new Promise((resolve) => {
                            let settled = false;
                            const f = document.createElement('iframe');
                            f.style.display = 'none';
                            const done = () => {
                                if (settled) return;
                                settled = true;
                                setTimeout(() => {
                                    try { f.remove(); } catch {}
                                    fetch(`${PBASE}/api/whoami`, { credentials: 'same-origin' })
                                        .then((r) => (r.ok ? r.json() : null))
                                        .catch(() => null)
                                        .then(resolve);
                                }, 250);
                            };
                            f.onload = done;
                            f.onerror = done;
                            f.src = `${PBASE}/oauth_login?next=${encodeURIComponent(`${PBASE}/api/whoami`)}`;
                            document.body.appendChild(f);
                            setTimeout(done, 8000);
                        });
                    })
                    .finally(() => {
                        setTimeout(() => { window.__dshPlatformWarm = null; }, 15000);
                    });
            }
            return window.__dshPlatformWarm;
        }

        function fmtBytes(n) {
            if (!n) return '—';
            if (n < 1024) return `${n} B`;
            if (n < 1048576) return `${(n / 1024).toFixed(1)} KB`;
            return `${(n / 1048576).toFixed(1)} MB`;
        }

        function extStyle(ext, isFolder) {
            if (isFolder) return { label: '目录', bg: 'rgba(0,107,91,0.14)', fg: '#008773' };
            const e = String(ext || '').replace(/^\./, '').toUpperCase() || 'FILE';
            if (e === 'DOCX') return { label: 'DOCX', bg: 'rgba(37,99,235,0.14)', fg: '#3B82F6' };
            if (e === 'PPTX') return { label: 'PPTX', bg: 'rgba(217,119,6,0.16)', fg: '#D97706' };
            if (e === 'XLSX' || e === 'CSV') return { label: e, bg: 'rgba(5,150,105,0.15)', fg: '#059669' };
            if (e === 'PDF') return { label: 'PDF', bg: 'rgba(220,38,38,0.14)', fg: '#EF4444' };
            return { label: e, bg: 'rgba(120,135,131,0.16)', fg: 'var(--dsw-alias-label-secondary, #4A5956)' };
        }

        // RFC-4180 标准 CSV 解析器（完整支持双引号内嵌逗号、转义双引号 "" 与多行单元格）
        function parseCsvGrid(raw) {
            const src = String(raw || '');
            if (!src.trim()) return [['列 1', '列 2', '列 3'], ['', '', '']];
            const rows = [];
            let curRow = [];
            let curCell = '';
            let inQuotes = false;
            for (let i = 0; i < src.length; i += 1) {
                const ch = src[i];
                if (inQuotes) {
                    if (ch === '"') {
                        if (src[i + 1] === '"') {
                            curCell += '"';
                            i += 1;
                        } else {
                            inQuotes = false;
                        }
                    } else {
                        curCell += ch;
                    }
                } else if (ch === '"') {
                    inQuotes = true;
                } else if (ch === ',') {
                    curRow.push(curCell);
                    curCell = '';
                } else if (ch === '\r') {
                    if (src[i + 1] === '\n') i += 1;
                    curRow.push(curCell);
                    rows.push(curRow);
                    curRow = [];
                    curCell = '';
                } else if (ch === '\n') {
                    curRow.push(curCell);
                    rows.push(curRow);
                    curRow = [];
                    curCell = '';
                } else {
                    curCell += ch;
                }
            }
            if (curCell.length > 0 || curRow.length > 0) {
                curRow.push(curCell);
                rows.push(curRow);
            }
            return rows.length ? rows : [['列 1', '列 2', '列 3'], ['', '', '']];
        }

        function serializeCsvGrid(grid) {
            return grid
                .map((row) =>
                    row
                        .map((cell) => {
                            const s = String(cell ?? '');
                            return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
                        })
                        .join(','),
                )
                .join('\n');
        }

        function CsvTableEditor({ text, canEdit, onChange }) {
            const grid = React.useMemo(() => parseCsvGrid(text), [text]);
            const colCount = Math.max(1, ...grid.map((r) => r.length));
            const headRow = grid[0] || ['列 1'];
            const bodyRows = grid.length > 1 ? grid.slice(1) : [];

            const updateCell = (rIdx, cIdx, val) => {
                const next = grid.map((r) => {
                    const copy = r.slice();
                    while (copy.length < colCount) copy.push('');
                    return copy;
                });
                next[rIdx][cIdx] = val;
                onChange(serializeCsvGrid(next));
            };

            const addRow = () => {
                const next = grid.concat([new Array(colCount).fill('')]);
                onChange(serializeCsvGrid(next));
            };

            const addCol = () => {
                const next = grid.map((r, idx) => {
                    const copy = r.slice();
                    while (copy.length < colCount) copy.push('');
                    copy.push(idx === 0 ? `列 ${colCount + 1}` : '');
                    return copy;
                });
                onChange(serializeCsvGrid(next));
            };

            return jsxs('div', {
                style: { display: 'flex', flexDirection: 'column', gap: 10 },
                children: [
                    canEdit &&
                        jsxs('div', {
                            style: { display: 'flex', gap: 8, alignItems: 'center' },
                            children: [
                                jsx('button', { type: 'button', className: 'dsh-lib-btn', onClick: addRow, children: '+ 新增行' }),
                                jsx('button', { type: 'button', className: 'dsh-lib-btn', onClick: addCol, children: '+ 新增列' }),
                                jsx('span', {
                                    style: { fontSize: 12, color: 'var(--dsw-alias-label-tertiary, #788783)' },
                                    children: `共 ${bodyRows.length} 行数据 · ${colCount} 列`,
                                }),
                            ],
                        }),
                    jsx('div', {
                        style: { overflow: 'auto', maxHeight: '64vh', borderRadius: 8 },
                        children: jsxs('table', {
                            className: 'dsh-lib-grid-table',
                            children: [
                                jsx('thead', {
                                    children: jsxs('tr', {
                                        children: [
                                            jsx('th', { className: 'row-idx', children: '#' }),
                                            Array.from({ length: colCount }).map((_, cIdx) =>
                                                jsx(
                                                    'th',
                                                    {
                                                        children: jsx('input', {
                                                            value: headRow[cIdx] ?? '',
                                                            readOnly: !canEdit,
                                                            onChange: (e) => updateCell(0, cIdx, e.target.value),
                                                        }),
                                                    },
                                                    cIdx,
                                                ),
                                            ),
                                        ],
                                    }),
                                }),
                                jsx('tbody', {
                                    children: bodyRows.map((row, bIdx) => {
                                        const rIdx = bIdx + 1;
                                        return jsxs(
                                            'tr',
                                            {
                                                children: [
                                                    jsx('td', { className: 'row-idx', children: bIdx + 1 }),
                                                    Array.from({ length: colCount }).map((_, cIdx) =>
                                                        jsx(
                                                            'td',
                                                            {
                                                                children: jsx('input', {
                                                                    value: row[cIdx] ?? '',
                                                                    readOnly: !canEdit,
                                                                    onChange: (e) => updateCell(rIdx, cIdx, e.target.value),
                                                                }),
                                                            },
                                                            cIdx,
                                                        ),
                                                    ),
                                                ],
                                            },
                                            rIdx,
                                        );
                                    }),
                                }),
                            ],
                        }),
                    }),
                ],
            });
        }

        function DocumentWorkspace({ docId, onBack, onCiteInChat, onRefreshList, onDirtyChange }) {
            const [doc, setDoc] = React.useState(null);
            const [draft, setDraft] = React.useState('');
            const [titleDraft, setTitleDraft] = React.useState('');
            const [saving, setSaving] = React.useState(false);
            const [feedback, setFeedback] = React.useState(null);
            const [aiInstruction, setAiInstruction] = React.useState('');
            const [polishing, setPolishing] = React.useState(false);
            const [drawerTab, setDrawerTab] = React.useState('closed'); // comments | versions | closed
            const [quoteText, setQuoteText] = React.useState('');
            const [commentInput, setCommentInput] = React.useState('');

            const loadDoc = React.useCallback(async () => {
                await warmPlatformSession();
                const r = await fetch(`${PBASE}/api/library/docs/${encodeURIComponent(docId)}`, {
                    credentials: 'same-origin',
                });
                if (!r.ok) {
                    const b = await r.json().catch(() => ({}));
                    setFeedback({ kind: 'err', text: b.error || `读取文档失败（HTTP ${r.status}）` });
                    return;
                }
                const data = await r.json();
                const editable = Boolean(
                    data.doc && (data.doc.ext === '.md' || data.doc.ext === '.csv' || data.doc.ext === '.txt'),
                );
                setDoc(data.doc);
                setDraft(data.doc.content_text || '');
                setTitleDraft(data.doc.title || '');
                setDrawerTab(editable ? 'comments' : 'closed');
            }, [docId]);

            React.useEffect(() => {
                loadDoc();
            }, [loadDoc]);

            const isOnlineEditable = Boolean(doc && (doc.ext === '.md' || doc.ext === '.csv' || doc.ext === '.txt'));
            const isDirty = Boolean(
                doc &&
                    doc.can_edit &&
                    isOnlineEditable &&
                    (draft !== (doc.content_text || '') || titleDraft !== (doc.title || '')),
            );

            React.useEffect(() => {
                if (onDirtyChange) onDirtyChange(isDirty);
                return () => {
                    if (onDirtyChange) onDirtyChange(false);
                };
            }, [isDirty, onDirtyChange]);

            if (!doc) {
                return jsxs('div', {
                    style: { padding: 32, color: 'var(--dsw-alias-label-tertiary, #64726F)' },
                    children: [
                        feedback
                            ? jsxs('div', {
                                  style: { display: 'flex', alignItems: 'center', gap: 12, color: '#EF4444' },
                                  children: [
                                      jsx('span', { children: feedback.text }),
                                      jsx('button', { type: 'button', className: 'dsh-lib-btn', onClick: onBack, children: '‹ 返回列表' }),
                                  ],
                              })
                            : '正在加载文档内容…',
                    ],
                });
            }

            const saveRevision = async () => {
                setSaving(true);
                setFeedback(null);
                try {
                    const r = await fetch(`${PBASE}/api/library/docs/${encodeURIComponent(doc.id)}`, {
                        method: 'PUT',
                        credentials: 'same-origin',
                        headers: { 'content-type': 'application/json' },
                        body: JSON.stringify({
                            title: titleDraft,
                            content_text: draft,
                            base_version: doc.version_no,
                            note: '在线协同编辑保存',
                        }),
                    });
                    const b = await r.json().catch(() => ({}));
                    if (!r.ok) {
                        setFeedback({ kind: 'err', text: b.error || `保存失败（HTTP ${r.status}）` });
                    } else {
                        setDoc(b.doc);
                        setDraft(b.doc.content_text || '');
                        setTitleDraft(b.doc.title || '');
                        setFeedback({ kind: 'ok', text: `已保存为 v${b.doc.version_no}` });
                        if (onRefreshList) onRefreshList();
                    }
                } finally {
                    setSaving(false);
                }
            };

            const runAiPolish = async () => {
                const selText = draft.trim();
                if (!selText) {
                    setFeedback({ kind: 'err', text: '当前文档正文为空，无法执行 AI 润色' });
                    return;
                }
                setPolishing(true);
                setFeedback(null);
                try {
                    const r = await fetch(`${PBASE}/api/library/ai-polish`, {
                        method: 'POST',
                        credentials: 'same-origin',
                        headers: { 'content-type': 'application/json' },
                        body: JSON.stringify({
                            doc_id: doc.id,
                            text: selText,
                            instruction: aiInstruction.trim() || '保持原意，按规范精炼润色并优化排版结构',
                        }),
                    });
                    const b = await r.json().catch(() => ({}));
                    if (!r.ok) {
                        // Fail-Loud：明确展示真实网关错误，绝不静默伪造
                        setFeedback({ kind: 'err', text: b.error || `AI 润色失败（HTTP ${r.status}）` });
                    } else {
                        setDraft(b.text || '');
                        setFeedback({ kind: 'ok', text: 'AI 润色已完成，请审阅无误后点击「保存版本」落库' });
                    }
                } catch {
                    setFeedback({ kind: 'err', text: '模型网关请求异常，请检查网络后重试' });
                } finally {
                    setPolishing(false);
                }
            };

            const captureSelectionQuote = () => {
                const s = (window.getSelection && window.getSelection().toString().trim()) || '';
                if (s) setQuoteText(s.slice(0, 240));
                setDrawerTab('comments');
            };

            const submitComment = async (e) => {
                e.preventDefault();
                if (!commentInput.trim()) return;
                const r = await fetch(`${PBASE}/api/library/docs/${encodeURIComponent(doc.id)}/comments`, {
                    method: 'POST',
                    credentials: 'same-origin',
                    headers: { 'content-type': 'application/json' },
                    body: JSON.stringify({ quote_text: quoteText, comment_text: commentInput }),
                });
                if (r.ok) {
                    setCommentInput('');
                    setQuoteText('');
                    loadDoc();
                } else {
                    const b = await r.json().catch(() => ({}));
                    setFeedback({ kind: 'err', text: b.error || `发表批注失败（HTTP ${r.status}）` });
                }
            };

            const rollbackTo = async (verNo) => {
                if (!window.confirm(`确定回滚至历史版本 v${verNo} 吗？系统将基于 v${verNo} 生成最新修订版。`)) return;
                const r = await fetch(`${PBASE}/api/library/docs/${encodeURIComponent(doc.id)}/rollback`, {
                    method: 'POST',
                    credentials: 'same-origin',
                    headers: { 'content-type': 'application/json' },
                    body: JSON.stringify({ version_no: verNo }),
                });
                const b = await r.json().catch(() => ({}));
                if (r.ok && b.doc) {
                    setDoc(b.doc);
                    setDraft(b.doc.content_text || '');
                    setTitleDraft(b.doc.title || '');
                    setFeedback({ kind: 'ok', text: `已回滚至 v${verNo}（生成新版本 v${b.doc.version_no}）` });
                    if (onRefreshList) onRefreshList();
                } else {
                    setFeedback({ kind: 'err', text: b.error || `版本回滚失败（HTTP ${r.status}）` });
                }
            };

            const toggleStar = async () => {
                const r = await fetch(`${PBASE}/api/library/docs/${encodeURIComponent(doc.id)}/star`, {
                    method: 'POST',
                    credentials: 'same-origin',
                    headers: { 'content-type': 'application/json' },
                    body: JSON.stringify({ starred: !doc.starred }),
                });
                if (r.ok) {
                    loadDoc();
                } else {
                    setFeedback({ kind: 'err', text: `收藏状态更新失败（HTTP ${r.status}）` });
                }
            };

            const replaceBinaryUpload = () => {
                const inp = document.createElement('input');
                inp.type = 'file';
                inp.onchange = async () => {
                    const f = inp.files && inp.files[0];
                    if (!f) return;
                    const r = await fetch(
                        `${PBASE}/api/library/docs/${encodeURIComponent(doc.id)}?note=${encodeURIComponent('上传替换新版本')}`,
                        { method: 'PUT', credentials: 'same-origin', body: f },
                    );
                    if (r.ok) {
                        setFeedback({ kind: 'ok', text: '已上传新版本并完成分块索引更新' });
                        loadDoc();
                    } else {
                        const b = await r.json().catch(() => ({}));
                        setFeedback({ kind: 'err', text: b.error || `上传新版本失败（HTTP ${r.status}）` });
                    }
                };
                inp.click();
            };

            return jsxs('div', {
                'data-testid': 'library-doc-workspace',
                style: { display: 'flex', flexDirection: 'column', height: '100%' },
                children: [
                    // 文档顶栏
                    jsxs('div', {
                        style: {
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'space-between',
                            gap: '8px 12px',
                            paddingBottom: 12,
                            borderBottom: '1px solid var(--dsw-alias-border-l3, rgba(120, 135, 131, 0.22))',
                            flexWrap: 'wrap',
                        },
                        children: [
                            jsxs('div', {
                                style: {
                                    display: 'flex',
                                    alignItems: 'center',
                                    gap: 8,
                                    minWidth: 0,
                                    flex: '1 1 320px',
                                    flexWrap: 'wrap',
                                },
                                children: [
                                    jsx('button', {
                                        type: 'button',
                                        className: 'dsh-lib-btn',
                                        style: { flexShrink: 0, whiteSpace: 'nowrap' },
                                        onClick: onBack,
                                        children: '‹ 返回列表',
                                    }),
                                    doc.can_edit && isOnlineEditable
                                        ? jsx('input', {
                                              value: titleDraft,
                                              onChange: (e) => setTitleDraft(e.target.value),
                                              style: {
                                                  fontSize: 16,
                                                  fontWeight: 600,
                                                  border: '1px solid transparent',
                                                  borderRadius: 6,
                                                  padding: '3px 8px',
                                                  background: 'transparent',
                                                  color: 'inherit',
                                                  minWidth: 200,
                                                  flex: '1 1 200px',
                                              },
                                          })
                                        : jsx('span', {
                                              style: {
                                                  fontSize: 15.5,
                                                  fontWeight: 600,
                                                  minWidth: 0,
                                                  wordBreak: 'break-word',
                                              },
                                              children: doc.title,
                                          }),
                                    jsx('span', {
                                        style: {
                                            fontSize: 11.5,
                                            padding: '2px 8px',
                                            borderRadius: 999,
                                            whiteSpace: 'nowrap',
                                            flexShrink: 0,
                                            background: doc.can_edit ? 'rgba(0,107,91,0.12)' : 'var(--dsw-alias-bg-layer-3, rgba(120,135,131,0.14))',
                                            color: doc.can_edit ? '#008773' : 'var(--dsw-alias-label-secondary, #5A6966)',
                                        },
                                        children: `${doc.space_name} · v${doc.version_no}${doc.can_edit ? '' : ' · 只读'}`,
                                    }),
                                    isDirty &&
                                        jsx('span', {
                                            style: { fontSize: 11.5, color: '#D97706', fontWeight: 600, whiteSpace: 'nowrap', flexShrink: 0 },
                                            children: '● 未保存修改',
                                        }),
                                ],
                            }),
                            jsxs('div', {
                                style: { display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' },
                                children: [
                                    jsx('button', {
                                        type: 'button',
                                        className: 'dsh-lib-btn',
                                        onClick: toggleStar,
                                        children: doc.starred ? '★ 已收藏' : '☆ 收藏',
                                    }),
                                    jsx('button', {
                                        type: 'button',
                                        className: 'dsh-lib-btn',
                                        onClick: () => onCiteInChat(doc),
                                        children: '@ 对话引用',
                                    }),
                                    jsx('button', {
                                        type: 'button',
                                        className: 'dsh-lib-btn',
                                        onClick: captureSelectionQuote,
                                        children: `批注 (${(doc.comments || []).length})`,
                                    }),
                                    jsx('button', {
                                        type: 'button',
                                        className: 'dsh-lib-btn',
                                        onClick: () => setDrawerTab(drawerTab === 'versions' ? 'closed' : 'versions'),
                                        children: `历史版本 (${(doc.versions || []).length})`,
                                    }),
                                    jsx('a', {
                                        href: `${PBASE}/api/library/docs/${encodeURIComponent(doc.id)}/raw`,
                                        className: 'dsh-lib-btn',
                                        style: { textDecoration: 'none' },
                                        children: '下载',
                                    }),
                                    doc.can_edit && !isOnlineEditable &&
                                        jsx('button', {
                                            type: 'button',
                                            className: 'dsh-lib-btn',
                                            onClick: replaceBinaryUpload,
                                            children: '上传新版本',
                                        }),
                                    doc.can_edit && isOnlineEditable &&
                                        jsx('button', {
                                            type: 'button',
                                            className: 'dsh-lib-btn pri',
                                            disabled: saving,
                                            'data-testid': 'library-save-doc-btn',
                                            onClick: saveRevision,
                                            children: saving ? '保存中…' : '保存版本',
                                        }),
                                ],
                            }),
                        ],
                    }),

                    // AI 润色辅助栏（仅可编辑文本文档）
                    doc.can_edit && isOnlineEditable &&
                        jsxs('div', {
                            style: {
                                display: 'flex',
                                alignItems: 'center',
                                gap: 8,
                                padding: '10px 0',
                                borderBottom: '0.5px solid var(--dsw-alias-border-l3, #EAEFED)',
                            },
                            children: [
                                jsx('span', {
                                    style: { fontSize: 12.5, fontWeight: 600, color: '#006B5B', flexShrink: 0 },
                                    children: 'AI 协同改稿',
                                }),
                                jsx('input', {
                                    value: aiInstruction,
                                    onChange: (e) => setAiInstruction(e.target.value),
                                    placeholder: '输入改写指令，如：按国网正式请示公文语态精炼段落并补齐小标题…',
                                    style: {
                                        flex: 1,
                                        height: 30,
                                        padding: '0 10px',
                                        borderRadius: 6,
                                        border: '1px solid var(--dsw-alias-border-l2, #D5DFDC)',
                                        background: 'var(--dsw-alias-bg-base, #FFFFFF)',
                                        color: 'inherit',
                                        fontSize: 12.5,
                                    },
                                }),
                                jsx('button', {
                                    type: 'button',
                                    className: 'dsh-lib-btn',
                                    disabled: polishing,
                                    'data-testid': 'library-ai-polish-btn',
                                    onClick: runAiPolish,
                                    children: polishing ? '网关生成中…' : '执行润色',
                                }),
                            ],
                        }),

                    feedback &&
                        jsx('div', {
                            'data-testid': 'library-doc-feedback',
                            style: {
                                marginTop: 10,
                                padding: '8px 12px',
                                borderRadius: 8,
                                fontSize: 12.5,
                                background: feedback.kind === 'ok' ? 'rgba(0,107,91,0.09)' : 'rgba(220,38,38,0.09)',
                                color: feedback.kind === 'ok' ? '#006B5B' : '#DC2626',
                            },
                            children: feedback.text,
                        }),

                    // 主体 + 右侧评论/历史抽屉
                    jsxs('div', {
                        style: {
                            display: 'grid',
                            gridTemplateColumns: drawerTab === 'closed' ? '1fr' : 'minmax(0, 1fr) 290px',
                            gap: 16,
                            flex: 1,
                            minHeight: 0,
                            paddingTop: 12,
                        },
                        children: [
                            jsx('div', {
                                style: { minHeight: 420, display: 'flex', flexDirection: 'column', overflow: 'auto' },
                                children:
                                    doc.ext === '.csv'
                                        ? jsx(CsvTableEditor, {
                                              text: draft,
                                              canEdit: doc.can_edit,
                                              onChange: setDraft,
                                          })
                                        : isOnlineEditable
                                          ? jsx('textarea', {
                                                'data-testid': 'library-md-editor',
                                                value: draft,
                                                readOnly: !doc.can_edit,
                                                onMouseUp: () => {
                                                    const s = (window.getSelection && window.getSelection().toString().trim()) || '';
                                                    if (s) setQuoteText(s.slice(0, 240));
                                                },
                                                onChange: (e) => setDraft(e.target.value),
                                                style: {
                                                    flex: 1,
                                                    width: '100%',
                                                    minHeight: 420,
                                                    padding: '16px 18px',
                                                    borderRadius: 10,
                                                    border: '1px solid var(--dsw-alias-border-l2, #D5DFDC)',
                                                    background: 'var(--dsw-alias-bg-layer-2, #FFFFFF)',
                                                    color: 'inherit',
                                                    fontSize: 14,
                                                    lineHeight: 1.72,
                                                    fontFamily: 'inherit',
                                                    resize: 'vertical',
                                                    boxSizing: 'border-box',
                                                    outline: 'none',
                                                },
                                            })
                                          : jsx('iframe', {
                                                'data-testid': 'library-zero-download-preview',
                                                src: `${PBASE}/api/library/docs/${encodeURIComponent(doc.id)}/preview`,
                                                title: doc.title,
                                                style: {
                                                    flex: 1,
                                                    width: '100%',
                                                    minHeight: 500,
                                                    border: '1px solid var(--dsw-alias-border-l3, #E2E8E6)',
                                                    borderRadius: 10,
                                                    background: '#F4F6F8',
                                                },
                                            }),
                            }),

                            drawerTab !== 'closed' &&
                                jsxs('div', {
                                    style: {
                                        borderLeft: '1px solid var(--dsw-alias-border-l3, #E6ECEA)',
                                        paddingLeft: 14,
                                        display: 'flex',
                                        flexDirection: 'column',
                                        gap: 10,
                                        overflowY: 'auto',
                                    },
                                    children: [
                                        jsxs('div', {
                                            style: { display: 'flex', justifyContent: 'space-between', alignItems: 'center' },
                                            children: [
                                                jsxs('div', {
                                                    style: { display: 'flex', gap: 6 },
                                                    children: [
                                                        jsx('button', {
                                                            type: 'button',
                                                            className: `dsh-lib-btn ${drawerTab === 'comments' ? 'pri' : ''}`,
                                                            onClick: () => setDrawerTab('comments'),
                                                            children: '划词评论',
                                                        }),
                                                        jsx('button', {
                                                            type: 'button',
                                                            className: `dsh-lib-btn ${drawerTab === 'versions' ? 'pri' : ''}`,
                                                            onClick: () => setDrawerTab('versions'),
                                                            children: '版本历史',
                                                        }),
                                                    ],
                                                }),
                                                jsx('button', {
                                                    type: 'button',
                                                    onClick: () => setDrawerTab('closed'),
                                                    style: { border: 0, background: 'transparent', cursor: 'pointer', fontSize: 16 },
                                                    children: '×',
                                                }),
                                            ],
                                        }),
                                        drawerTab === 'comments'
                                            ? jsxs(Fragment, {
                                                  children: [
                                                      jsxs('form', {
                                                          onSubmit: submitComment,
                                                          style: { display: 'flex', flexDirection: 'column', gap: 6 },
                                                          children: [
                                                              quoteText &&
                                                                  jsx('div', {
                                                                      style: {
                                                                          fontSize: 11.5,
                                                                          padding: '5px 8px',
                                                                          borderLeft: '3px solid #006B5B',
                                                                          background: 'rgba(0,107,91,0.08)',
                                                                          color: 'var(--dsw-alias-label-secondary, #4A5956)',
                                                                      },
                                                                      children: `划词引用：「${quoteText}」`,
                                                                  }),
                                                              jsx('textarea', {
                                                                  className: 'dsh-lib-inp',
                                                                  value: commentInput,
                                                                  onChange: (e) => setCommentInput(e.target.value),
                                                                  placeholder: '选中正文文字后输入批注或修订意见…',
                                                                  rows: 2,
                                                                  style: { height: 'auto', padding: 8, fontSize: 12.5 },
                                                              }),
                                                              jsx('button', {
                                                                  type: 'submit',
                                                                  className: 'dsh-lib-btn pri',
                                                                  style: { alignSelf: 'flex-end' },
                                                                  children: '发表批注',
                                                              }),
                                                          ],
                                                      }),
                                                      (doc.comments || []).map((c) =>
                                                          jsxs(
                                                              'div',
                                                              {
                                                                  style: {
                                                                      padding: '8px 10px',
                                                                      borderRadius: 8,
                                                                      background: 'var(--dsw-alias-bg-layer-1, rgba(0, 107, 91, 0.04))',
                                                                      border: '1px solid var(--dsw-alias-border-l3, rgba(120, 135, 131, 0.18))',
                                                                      fontSize: 12.5,
                                                                  },
                                                                  children: [
                                                                      jsxs('div', {
                                                                          style: { display: 'flex', justifyContent: 'space-between', fontWeight: 600, marginBottom: 3 },
                                                                          children: [
                                                                              jsx('span', { children: c.author }),
                                                                              jsx('span', {
                                                                                  style: {
                                                                                      fontSize: 11,
                                                                                      color: 'var(--dsw-alias-label-tertiary, #788783)',
                                                                                  },
                                                                                  children: (c.created_at || '').slice(5, 16).replace('T', ' '),
                                                                              }),
                                                                          ],
                                                                      }),
                                                                      c.quote_text &&
                                                                          jsx('div', {
                                                                              style: { fontSize: 11.5, color: '#008773', marginBottom: 4 },
                                                                              children: `“${c.quote_text}”`,
                                                                          }),
                                                                      jsx('div', { children: c.comment_text }),
                                                                  ],
                                                              },
                                                              c.id,
                                                          ),
                                                      ),
                                                  ],
                                              })
                                            : (doc.versions || []).map((v) =>
                                                  jsxs(
                                                      'div',
                                                      {
                                                          style: {
                                                              padding: '8px 10px',
                                                              borderRadius: 8,
                                                              background: 'var(--dsw-alias-bg-layer-1, rgba(0, 107, 91, 0.04))',
                                                              border: '1px solid var(--dsw-alias-border-l3, rgba(120, 135, 131, 0.18))',
                                                              fontSize: 12.5,
                                                              display: 'flex',
                                                              justifyContent: 'space-between',
                                                              alignItems: 'center',
                                                              gap: 8,
                                                          },
                                                          children: [
                                                              jsxs('div', {
                                                                  children: [
                                                                      jsx('div', {
                                                                          style: { fontWeight: 600 },
                                                                          children: `v${v.version_no} · ${v.editor}`,
                                                                      }),
                                                                      jsx('div', {
                                                                          style: {
                                                                              fontSize: 11.5,
                                                                              color: 'var(--dsw-alias-label-tertiary, #64726F)',
                                                                          },
                                                                          children: `${v.note || '修订'} · ${(v.created_at || '').slice(5, 16).replace('T', ' ')}`,
                                                                      }),
                                                                  ],
                                                              }),
                                                              doc.can_edit &&
                                                                  v.version_no !== doc.version_no &&
                                                                  jsx('button', {
                                                                      type: 'button',
                                                                      className: 'dsh-lib-btn',
                                                                      onClick: () => rollbackTo(v.version_no),
                                                                      children: '回滚',
                                                                  }),
                                                          ],
                                                      },
                                                      v.version_no,
                                                  ),
                                              ),
                                    ],
                                }),
                        ],
                    }),
                ],
            });
        }

        function SpaceMembersModal({ space, directoryUsers, onClose }) {
            const [members, setMembers] = React.useState([]);
            const [pickUser, setPickUser] = React.useState('');
            const [pickRole, setPickRole] = React.useState('can_edit');
            const [errMsg, setErrMsg] = React.useState('');

            const loadMembers = React.useCallback(async () => {
                const r = await fetch(`${PBASE}/api/library/spaces/${encodeURIComponent(space.id)}/members`, {
                    credentials: 'same-origin',
                });
                if (r.ok) {
                    const b = await r.json();
                    setMembers(b.members || []);
                } else {
                    setErrMsg(`加载协作者失败（HTTP ${r.status}）`);
                }
            }, [space.id]);

            React.useEffect(() => {
                loadMembers();
            }, [loadMembers]);

            const addMember = async (e) => {
                e.preventDefault();
                if (!pickUser.trim()) return;
                setErrMsg('');
                const r = await fetch(`${PBASE}/api/library/spaces/${encodeURIComponent(space.id)}/members`, {
                    method: 'POST',
                    credentials: 'same-origin',
                    headers: { 'content-type': 'application/json' },
                    body: JSON.stringify({ username: pickUser.trim(), role: pickRole }),
                });
                if (r.ok) {
                    setPickUser('');
                    loadMembers();
                } else {
                    const b = await r.json().catch(() => ({}));
                    setErrMsg(b.error || `授权失败（HTTP ${r.status}）`);
                }
            };

            const removeMember = async (u) => {
                if (!window.confirm(`确定移除协作者「${u}」吗？`)) return;
                setErrMsg('');
                const r = await fetch(
                    `${PBASE}/api/library/spaces/${encodeURIComponent(space.id)}/members/${encodeURIComponent(u)}`,
                    {
                        method: 'DELETE',
                        credentials: 'same-origin',
                    },
                );
                if (!r.ok) {
                    const b = await r.json().catch(() => ({}));
                    setErrMsg(b.error || `移除失败（HTTP ${r.status}）`);
                }
                loadMembers();
            };

            return jsx('div', {
                onClick: (e) => { if (e.target === e.currentTarget) onClose(); },
                style: {
                    position: 'fixed',
                    inset: 0,
                    zIndex: 9999,
                    background: 'rgba(17,27,25,0.42)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                },
                children: jsxs('div', {
                    style: {
                        width: 480,
                        maxWidth: '92vw',
                        background: 'var(--dsw-alias-bg-layer-2, #FFFFFF)',
                        color: 'var(--dsw-alias-label-primary, #111B19)',
                        border: '1px solid var(--dsw-alias-border-l2, rgba(120, 135, 131, 0.26))',
                        borderRadius: 12,
                        padding: '20px 22px',
                        boxShadow: '0 18px 44px rgba(0,0,0,0.24)',
                    },
                    children: [
                        jsxs('div', {
                            style: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 },
                            children: [
                                jsx('div', { style: { fontSize: 15, fontWeight: 600 }, children: `空间协作者权限 · ${space.name}` }),
                                jsx('button', { type: 'button', className: 'dsh-lib-btn', onClick: onClose, children: '关闭' }),
                            ],
                        }),
                        errMsg &&
                            jsx('div', {
                                style: {
                                    padding: '7px 10px',
                                    borderRadius: 7,
                                    marginBottom: 10,
                                    fontSize: 12.5,
                                    background: 'rgba(220,38,38,0.11)',
                                    color: '#EF4444',
                                },
                                children: errMsg,
                            }),
                        Boolean(space.can_manage_members) &&
                            jsxs('form', {
                                onSubmit: addMember,
                                style: { display: 'flex', gap: 8, marginBottom: 14 },
                                children: [
                                    jsx('input', {
                                        className: 'dsh-lib-inp',
                                        list: 'dsh-lib-dir-users',
                                        value: pickUser,
                                        onChange: (e) => setPickUser(e.target.value),
                                        placeholder: '选择或输入同事账号',
                                        style: { flex: 1 },
                                    }),
                                    jsx('datalist', {
                                        id: 'dsh-lib-dir-users',
                                        children: (directoryUsers || []).map((u) =>
                                            jsx('option', { value: u.username, children: `${u.real_name} (${u.dept})` }, u.username),
                                        ),
                                    }),
                                    jsxs('select', {
                                        className: 'dsh-lib-inp',
                                        value: pickRole,
                                        onChange: (e) => setPickRole(e.target.value),
                                        style: { padding: '0 8px', fontSize: 12.5 },
                                        children: [
                                            jsx('option', { value: 'can_edit', children: '可编辑' }),
                                            jsx('option', { value: 'view_only', children: '仅查看' }),
                                        ],
                                    }),
                                    jsx('button', { type: 'submit', className: 'dsh-lib-btn pri', children: '授权' }),
                                ],
                            }),
                        jsx('div', {
                            style: { maxHeight: 240, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 6 },
                            children: members.map((m) =>
                                jsxs(
                                    'div',
                                    {
                                        style: {
                                            display: 'flex',
                                            justifyContent: 'space-between',
                                            alignItems: 'center',
                                            padding: '7px 10px',
                                            borderRadius: 7,
                                            background: 'var(--dsw-alias-bg-layer-3, rgba(0, 107, 91, 0.04))',
                                            border: '1px solid var(--dsw-alias-border-l3, rgba(120, 135, 131, 0.18))',
                                            fontSize: 13,
                                        },
                                        children: [
                                            jsx('span', { children: `${m.real_name}（${m.username}）` }),
                                            jsxs('div', {
                                                style: { display: 'flex', alignItems: 'center', gap: 8 },
                                                children: [
                                                    jsx('span', {
                                                        style: {
                                                            fontSize: 11.5,
                                                            color: m.role === 'can_edit' ? '#008773' : 'var(--dsw-alias-label-tertiary, #64726F)',
                                                        },
                                                        children: m.role === 'can_edit' ? '可编辑' : '仅查看',
                                                    }),
                                                    Boolean(space.can_manage_members) &&
                                                        m.username !== space.owner &&
                                                        jsx('button', {
                                                            type: 'button',
                                                            className: 'dsh-lib-btn danger',
                                                            style: { height: 24, padding: '0 8px', fontSize: 11.5 },
                                                            onClick: () => removeMember(m.username),
                                                            children: '移除',
                                                        }),
                                                ],
                                            }),
                                        ],
                                    },
                                    m.username,
                                ),
                            ),
                        }),
                    ],
                }),
            });
        }

        function LibraryPage({ layout }) {
            ensureLibStyle();
            const [spaces, setSpaces] = React.useState([]);
            const [dirUsers, setDirUsers] = React.useState([]);
            const [navMode, setNavMode] = React.useState({ view: 'recent', sub: 'recent', spaceId: '' });
            const [folderStack, setFolderStack] = React.useState([]); // [{id, title}]
            const [docs, setDocs] = React.useState([]);
            const [searchQ, setSearchQ] = React.useState('');
            const [chunkHits, setChunkHits] = React.useState(null);
            const [openDocId, setOpenDocId] = React.useState('');
            const [newMenuOpen, setNewMenuOpen] = React.useState(false);
            const [memberModalSpace, setMemberModalSpace] = React.useState(null);
            const [promptModal, setPromptModal] = React.useState(null); // {kind, title, value}
            const [pageBanner, setPageBanner] = React.useState(null); // {kind: 'ok'|'info'|'err', text}
            const docDirtyRef = React.useRef(false);
            const newWrapRef = React.useRef(null);

            const confirmLeaveIfDirty = () => {
                if (docDirtyRef.current) {
                    const ok = window.confirm('当前文档有未保存的修改，确定放弃修改并离开吗？');
                    if (!ok) return false;
                    docDirtyRef.current = false;
                }
                return true;
            };

            React.useEffect(() => {
                if (!newMenuOpen) return;
                const onDocClick = (ev) => {
                    if (newWrapRef.current && !newWrapRef.current.contains(ev.target)) {
                        setNewMenuOpen(false);
                    }
                };
                const onKeyDown = (ev) => {
                    if (ev.key === 'Escape') setNewMenuOpen(false);
                };
                document.addEventListener('mousedown', onDocClick);
                document.addEventListener('keydown', onKeyDown);
                return () => {
                    document.removeEventListener('mousedown', onDocClick);
                    document.removeEventListener('keydown', onKeyDown);
                };
            }, [newMenuOpen]);

            const personalSpace = spaces.find((s) => s.kind === 'personal');
            const sharedSpaces = spaces.filter((s) => s.kind !== 'personal');
            const activeSpaceObj =
                navMode.view === 'space'
                    ? spaces.find((s) => s.id === navMode.spaceId) || personalSpace
                    : personalSpace;
            const currentParentId = folderStack.length ? folderStack[folderStack.length - 1].id : '';

            const loadSpaces = React.useCallback(async () => {
                await warmPlatformSession();
                const r = await fetch(`${PBASE}/api/library/spaces`, { credentials: 'same-origin' });
                if (r.ok) {
                    const b = await r.json();
                    setSpaces(b.spaces || []);
                    setDirUsers(b.directory_users || []);
                } else {
                    setPageBanner({ kind: 'err', text: `资料空间列表读取失败（HTTP ${r.status}）` });
                }
            }, []);

            const loadDocs = React.useCallback(async () => {
                await warmPlatformSession();
                const params = new URLSearchParams();
                if (navMode.view === 'recent') {
                    params.set('view', navMode.sub || 'recent');
                } else if (navMode.view === 'artifacts') {
                    params.set('view', 'artifacts');
                } else {
                    params.set('view', 'space');
                    if (navMode.spaceId) params.set('space_id', navMode.spaceId);
                    params.set('parent_id', currentParentId);
                }
                const r = await fetch(`${PBASE}/api/library/docs?${params.toString()}`, {
                    credentials: 'same-origin',
                });
                if (r.ok) {
                    const b = await r.json();
                    setDocs(b.docs || []);
                } else {
                    setPageBanner({ kind: 'err', text: `资料列表读取失败（HTTP ${r.status}）` });
                }
            }, [navMode, currentParentId]);

            React.useEffect(() => {
                loadSpaces();
            }, [loadSpaces]);

            React.useEffect(() => {
                loadDocs();
            }, [loadDocs]);

            const runChunkSearch = async (e) => {
                e.preventDefault();
                const q = searchQ.trim();
                if (!q) {
                    setChunkHits(null);
                    return;
                }
                const r = await fetch(`${PBASE}/api/library/search?q=${encodeURIComponent(q)}`, {
                    credentials: 'same-origin',
                });
                if (r.ok) {
                    const b = await r.json();
                    setChunkHits(b.hits || []);
                } else {
                    setPageBanner({ kind: 'err', text: `全文检索失败（HTTP ${r.status}）` });
                }
            };

            const resolveWritableTarget = () => {
                if (navMode.view === 'space' && activeSpaceObj && activeSpaceObj.can_edit) {
                    return {
                        spaceId: activeSpaceObj.id,
                        parentId: currentParentId,
                        switchedFromReadOnly: false,
                        readOnlyName: '',
                    };
                }
                const fallbackId = personalSpace ? personalSpace.id : '';
                const wasReadOnlySpace = Boolean(navMode.view === 'space' && activeSpaceObj && !activeSpaceObj.can_edit);
                const roName = wasReadOnlySpace ? activeSpaceObj.name : '';
                if (fallbackId && (wasReadOnlySpace || navMode.view !== 'space')) {
                    setFolderStack([]);
                    setNavMode({ view: 'space', sub: '', spaceId: fallbackId });
                }
                return {
                    spaceId: fallbackId,
                    parentId: '',
                    switchedFromReadOnly: wasReadOnlySpace,
                    readOnlyName: roName,
                };
            };

            const handleCreateOnline = async (kind, inputTitle) => {
                const clean = inputTitle.trim();
                if (!clean) return;
                if (!confirmLeaveIfDirty()) return;
                if (kind === 'space') {
                    const r = await fetch(`${PBASE}/api/library/spaces`, {
                        method: 'POST',
                        credentials: 'same-origin',
                        headers: { 'content-type': 'application/json' },
                        body: JSON.stringify({ name: clean }),
                    });
                    const b = await r.json().catch(() => ({}));
                    if (r.ok && b.space) {
                        await loadSpaces();
                        setNavMode({ view: 'space', sub: '', spaceId: b.space.id });
                        setFolderStack([]);
                        setOpenDocId('');
                        setPageBanner({ kind: 'ok', text: `已创建团队协同空间「${b.space.name}」` });
                    } else {
                        setPageBanner({ kind: 'err', text: b.error || `创建团队空间失败（HTTP ${r.status}）` });
                    }
                    return;
                }
                const target = resolveWritableTarget();
                if (target.switchedFromReadOnly) {
                    setPageBanner({
                        kind: 'info',
                        text: `「${target.readOnlyName}」为只读空间，已自动切换至「我的资料」为您创建`,
                    });
                }
                const payload =
                    kind === 'folder'
                        ? { space_id: target.spaceId, parent_id: target.parentId, is_folder: true, title: clean }
                        : kind === 'csv'
                          ? {
                                space_id: target.spaceId,
                                parent_id: target.parentId,
                                title: clean,
                                ext: '.csv',
                                content_text: '序号,任务事项,责任部门,计划完成时间,当前进展\n1,示例工作项,信通部,2026-12-31,推进中',
                            }
                          : {
                                space_id: target.spaceId,
                                parent_id: target.parentId,
                                title: clean,
                                ext: '.md',
                                content_text: `# ${clean}\n\n在此编写团队协同文档，支持划词评论、历史版本回滚与 AI 润色。\n`,
                            };
                const r = await fetch(`${PBASE}/api/library/docs`, {
                    method: 'POST',
                    credentials: 'same-origin',
                    headers: { 'content-type': 'application/json' },
                    body: JSON.stringify(payload),
                });
                const b = await r.json().catch(() => ({}));
                if (r.ok && b.doc) {
                    await loadDocs();
                    if (!b.doc.is_folder) setOpenDocId(b.doc.id);
                } else {
                    setPageBanner({ kind: 'err', text: b.error || `新建失败（HTTP ${r.status}）` });
                }
            };

            const triggerBinaryUpload = () => {
                setNewMenuOpen(false);
                if (!confirmLeaveIfDirty()) return;
                const inp = document.createElement('input');
                inp.type = 'file';
                inp.accept = '.docx,.xlsx,.pptx,.pdf,.md,.csv,.txt,.html';
                inp.onchange = async () => {
                    const f = inp.files && inp.files[0];
                    if (!f) return;
                    const target = resolveWritableTarget();
                    if (target.switchedFromReadOnly) {
                        setPageBanner({
                            kind: 'info',
                            text: `「${target.readOnlyName}」为只读空间，已自动切换至「我的资料」为您上传「${f.name}」`,
                        });
                    }
                    const q = new URLSearchParams({
                        space_id: target.spaceId,
                        parent_id: target.parentId,
                        title: f.name,
                    });
                    const r = await fetch(`${PBASE}/api/library/docs?${q.toString()}`, {
                        method: 'POST',
                        credentials: 'same-origin',
                        body: f,
                    });
                    const b = await r.json().catch(() => ({}));
                    if (r.ok && b.doc) {
                        await loadDocs();
                        setOpenDocId(b.doc.id);
                    } else {
                        setPageBanner({ kind: 'err', text: b.error || `上传文档失败（HTTP ${r.status}）` });
                    }
                };
                inp.click();
            };

            const syncArtifactsNow = async () => {
                await fetch('api/dsh-web-library/scan-artifacts', {
                    method: 'POST',
                    credentials: 'same-origin',
                }).catch(() => {});
                loadDocs();
            };

            const citeDocInChat = (doc) => {
                if (!confirmLeaveIfDirty()) return;
                const tokenStr = `@[${doc.title}](library://${doc.id}) `;
                if (typeof window.__dshInsertLibraryCitation === 'function') {
                    window.__dshInsertLibraryCitation({ id: doc.id, title: doc.title, ext: doc.ext });
                } else if (navigator.clipboard) {
                    navigator.clipboard.writeText(tokenStr).catch(() => {});
                }
                if (layout && typeof layout.selectPanel === 'function') {
                    layout.selectPanel(null);
                }
            };

            const deleteDocItem = async (e, doc) => {
                e.stopPropagation();
                const warn = doc.is_folder
                    ? `确定删除文件夹「${doc.title}」及其内部全部子目录与文档吗？`
                    : `确定删除文档「${doc.title}」吗？`;
                if (!window.confirm(warn)) return;
                const r = await fetch(`${PBASE}/api/library/docs/${encodeURIComponent(doc.id)}`, {
                    method: 'DELETE',
                    credentials: 'same-origin',
                });
                if (!r.ok) {
                    const b = await r.json().catch(() => ({}));
                    setPageBanner({ kind: 'err', text: b.error || `删除失败（HTTP ${r.status}）` });
                    return;
                }
                loadDocs();
            };

            return jsxs('div', {
                className: 'dsh-lib-shell',
                'data-testid': 'library-page',
                children: [
                    // 左栏导航
                    jsxs('aside', {
                        className: 'dsh-lib-rail',
                        children: [
                            jsxs('div', {
                                ref: newWrapRef,
                                className: 'dsh-lib-new-wrap',
                                children: [
                                    jsx('button', {
                                        type: 'button',
                                        className: 'dsh-lib-new-btn',
                                        'data-testid': 'library-new-btn',
                                        'aria-expanded': newMenuOpen,
                                        onClick: () => setNewMenuOpen(!newMenuOpen),
                                        children: '+ 新建 / 上传',
                                    }),
                                    newMenuOpen &&
                                        jsxs('div', {
                                            className: 'dsh-lib-new-menu',
                                            children: [
                                                jsx('button', {
                                                    type: 'button',
                                                    className: 'dsh-lib-new-item',
                                                    'data-testid': 'library-new-md',
                                                    onClick: () => {
                                                        setNewMenuOpen(false);
                                                        setPromptModal({ kind: 'md', title: '新建在线协同文档 (.md)', value: '未命名协同文档' });
                                                    },
                                                    children: '新建协同文档 (.md)',
                                                }),
                                                jsx('button', {
                                                    type: 'button',
                                                    className: 'dsh-lib-new-item',
                                                    'data-testid': 'library-new-csv',
                                                    onClick: () => {
                                                        setNewMenuOpen(false);
                                                        setPromptModal({ kind: 'csv', title: '新建在线协同表格 (.csv)', value: '工作进度台账' });
                                                    },
                                                    children: '新建协同表格 (.csv)',
                                                }),
                                                jsx('button', {
                                                    type: 'button',
                                                    className: 'dsh-lib-new-item',
                                                    onClick: triggerBinaryUpload,
                                                    children: '上传办公文档 / 母版 (.docx/.pptx/.xlsx/.pdf)',
                                                }),
                                                jsx('button', {
                                                    type: 'button',
                                                    className: 'dsh-lib-new-item',
                                                    onClick: () => {
                                                        setNewMenuOpen(false);
                                                        setPromptModal({ kind: 'folder', title: '新建目录文件夹', value: '项目材料归档' });
                                                    },
                                                    children: '新建文件夹',
                                                }),
                                                jsx('button', {
                                                    type: 'button',
                                                    className: 'dsh-lib-new-item',
                                                    onClick: () => {
                                                        setNewMenuOpen(false);
                                                        setPromptModal({ kind: 'space', title: '新建跨部门项目团队空间', value: '迎峰度冬专项协同组' });
                                                    },
                                                    children: '新建项目团队空间',
                                                }),
                                            ],
                                        }),
                                ],
                            }),

                            jsxs('div', {
                                children: [
                                    jsx('div', { className: 'dsh-lib-sec-label', children: '资料视图' }),
                                    jsx('button', {
                                        type: 'button',
                                        className: `dsh-lib-nav-btn ${navMode.view === 'recent' ? 'on' : ''}`,
                                        'data-testid': 'library-nav-recent',
                                        onClick: () => {
                                            if (!confirmLeaveIfDirty()) return;
                                            setOpenDocId('');
                                            setChunkHits(null);
                                            setNavMode({ view: 'recent', sub: 'recent', spaceId: '' });
                                        },
                                        children: jsx('span', { children: '最近' }),
                                    }),
                                    jsx('button', {
                                        type: 'button',
                                        className: `dsh-lib-nav-btn ${navMode.view === 'artifacts' ? 'on' : ''}`,
                                        'data-testid': 'library-nav-artifacts',
                                        onClick: () => {
                                            if (!confirmLeaveIfDirty()) return;
                                            setOpenDocId('');
                                            setChunkHits(null);
                                            setNavMode({ view: 'artifacts', sub: '', spaceId: '' });
                                        },
                                        children: jsx('span', { children: '对话产物' }),
                                    }),
                                    personalSpace &&
                                        jsx('button', {
                                            type: 'button',
                                            className: `dsh-lib-nav-btn ${navMode.view === 'space' && navMode.spaceId === personalSpace.id ? 'on' : ''}`,
                                            'data-testid': 'library-nav-personal',
                                            onClick: () => {
                                                if (!confirmLeaveIfDirty()) return;
                                                setOpenDocId('');
                                                setChunkHits(null);
                                                setFolderStack([]);
                                                setNavMode({ view: 'space', sub: '', spaceId: personalSpace.id });
                                            },
                                            children: jsx('span', { children: '我的资料' }),
                                        }),
                                ],
                            }),

                            jsxs('div', {
                                children: [
                                    jsxs('div', {
                                        className: 'dsh-lib-sec-label',
                                        children: [
                                            jsx('span', { children: '团队空间' }),
                                            jsx('button', {
                                                type: 'button',
                                                onClick: () => setPromptModal({ kind: 'space', title: '新建跨部门项目团队空间', value: '' }),
                                                style: { border: 0, background: 'transparent', color: '#006B5B', cursor: 'pointer', fontWeight: 700 },
                                                title: '新建团队空间',
                                                children: '+',
                                            }),
                                        ],
                                    }),
                                    sharedSpaces.map((sp) =>
                                        jsxs(
                                            'button',
                                            {
                                                type: 'button',
                                                className: `dsh-lib-nav-btn ${navMode.view === 'space' && navMode.spaceId === sp.id ? 'on' : ''}`,
                                                'data-testid': `library-space-${sp.id}`,
                                                onClick: () => {
                                                    if (!confirmLeaveIfDirty()) return;
                                                    setOpenDocId('');
                                                    setChunkHits(null);
                                                    setFolderStack([]);
                                                    setNavMode({ view: 'space', sub: '', spaceId: sp.id });
                                                },
                                                children: [
                                                    jsx('span', {
                                                        style: { overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' },
                                                        children: sp.name,
                                                    }),
                                                    jsx('span', {
                                                        style: { fontSize: 10.5, opacity: 0.72, flexShrink: 0 },
                                                        children: sp.kind === 'company_templates' ? '母版' : sp.can_edit ? '协同' : '只读',
                                                    }),
                                                ],
                                            },
                                            sp.id,
                                        ),
                                    ),
                                ],
                            }),
                        ],
                    }),

                    // 右侧主工作区
                    jsxs('section', {
                        className: 'dsh-lib-main',
                        children: [
                            jsxs('div', {
                                className: 'dsh-lib-topbar',
                                children: [
                                    jsxs('div', {
                                        style: { display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' },
                                        children: [
                                            jsx('span', {
                                                style: { fontSize: 17, fontWeight: 600 },
                                                children:
                                                    navMode.view === 'recent'
                                                        ? '最近与收藏'
                                                        : navMode.view === 'artifacts'
                                                          ? '对话产物（自动归档）'
                                                          : (activeSpaceObj && activeSpaceObj.name) || '资料库',
                                            }),
                                            navMode.view === 'recent' &&
                                                jsxs('div', {
                                                    style: { display: 'inline-flex', gap: 6 },
                                                    children: [
                                                        [
                                                            ['recent', '最近浏览'],
                                                            ['shared', '与我共享'],
                                                            ['starred', '我的收藏'],
                                                        ].map(([k, label]) =>
                                                            jsx(
                                                                'button',
                                                                {
                                                                    type: 'button',
                                                                    className: `dsh-lib-btn ${navMode.sub === k ? 'pri' : ''}`,
                                                                    onClick: () => setNavMode({ view: 'recent', sub: k, spaceId: '' }),
                                                                    children: label,
                                                                },
                                                                k,
                                                            ),
                                                        ),
                                                    ],
                                                }),
                                            navMode.view === 'artifacts' &&
                                                jsx('button', {
                                                    type: 'button',
                                                    className: 'dsh-lib-btn',
                                                    onClick: syncArtifactsNow,
                                                    children: '立即扫描工作区产物',
                                                }),
                                            navMode.view === 'space' &&
                                                activeSpaceObj &&
                                                activeSpaceObj.kind === 'team' &&
                                                jsx('button', {
                                                    type: 'button',
                                                    className: 'dsh-lib-btn',
                                                    onClick: () => setMemberModalSpace(activeSpaceObj),
                                                    children: '协作者权限管理',
                                                }),
                                        ],
                                    }),

                                    jsxs('form', {
                                        onSubmit: runChunkSearch,
                                        style: { display: 'flex', gap: 6 },
                                        children: [
                                            jsx('input', {
                                                className: 'dsh-lib-inp',
                                                value: searchQ,
                                                onChange: (e) => {
                                                    setSearchQ(e.target.value);
                                                    if (!e.target.value.trim()) setChunkHits(null);
                                                },
                                                placeholder: '跨空间全文检索制度、条款或母版…',
                                                style: { width: 250 },
                                            }),
                                            jsx('button', { type: 'submit', className: 'dsh-lib-btn', children: '检索' }),
                                        ],
                                    }),
                                ],
                            }),

                            jsxs('div', {
                                className: 'dsh-lib-body',
                                children: [
                                    pageBanner &&
                                        jsxs('div', {
                                            'data-testid': 'library-page-banner',
                                            style: {
                                                marginBottom: 12,
                                                padding: '8px 13px',
                                                borderRadius: 8,
                                                fontSize: 12.5,
                                                display: 'flex',
                                                alignItems: 'center',
                                                justifyContent: 'space-between',
                                                gap: 10,
                                                background:
                                                    pageBanner.kind === 'err'
                                                        ? 'rgba(220,38,38,0.11)'
                                                        : pageBanner.kind === 'info'
                                                          ? 'rgba(217,119,6,0.12)'
                                                          : 'rgba(0,107,91,0.11)',
                                                color:
                                                    pageBanner.kind === 'err'
                                                        ? '#EF4444'
                                                        : pageBanner.kind === 'info'
                                                          ? '#D97706'
                                                          : '#008773',
                                            },
                                            children: [
                                                jsx('span', { children: pageBanner.text }),
                                                jsx('button', {
                                                    type: 'button',
                                                    onClick: () => setPageBanner(null),
                                                    style: {
                                                        border: 0,
                                                        background: 'transparent',
                                                        color: 'inherit',
                                                        cursor: 'pointer',
                                                        fontSize: 15,
                                                    },
                                                    children: '×',
                                                }),
                                            ],
                                        }),
                                    openDocId
                                        ? jsx(DocumentWorkspace, {
                                              docId: openDocId,
                                              onBack: () => {
                                                  if (!confirmLeaveIfDirty()) return;
                                                  setOpenDocId('');
                                              },
                                              onCiteInChat: citeDocInChat,
                                              onRefreshList: loadDocs,
                                              onDirtyChange: (d) => {
                                                  docDirtyRef.current = d;
                                              },
                                          })
                                        : chunkHits !== null
                                          ? jsxs('div', {
                                                children: [
                                                    jsxs('div', {
                                                        style: { display: 'flex', justifyContent: 'space-between', marginBottom: 12 },
                                                        children: [
                                                            jsx('span', {
                                                                style: { fontWeight: 600 },
                                                                children: `全文分块检索命中（${chunkHits.length} 条）`,
                                                            }),
                                                            jsx('button', {
                                                                type: 'button',
                                                                className: 'dsh-lib-btn',
                                                                onClick: () => setChunkHits(null),
                                                                children: '清除检索',
                                                            }),
                                                        ],
                                                    }),
                                                    chunkHits.map((h, idx) =>
                                                        jsxs(
                                                            'div',
                                                            {
                                                                onClick: () => setOpenDocId(h.doc_id),
                                                                style: {
                                                                    padding: '12px 14px',
                                                                    marginBottom: 8,
                                                                    borderRadius: 10,
                                                                    border: '1px solid var(--dsw-alias-border-l3, rgba(120, 135, 131, 0.22))',
                                                                    background: 'var(--dsw-alias-bg-layer-2, transparent)',
                                                                    cursor: 'pointer',
                                                                },
                                                                children: [
                                                                    jsx('div', {
                                                                        style: { fontWeight: 600, color: '#008773', marginBottom: 4 },
                                                                        children: `${h.doc_title} · ${h.space_name}${h.heading ? ` › ${h.heading}` : ''}`,
                                                                    }),
                                                                    jsx('div', {
                                                                        style: {
                                                                            fontSize: 12.5,
                                                                            color: 'var(--dsw-alias-label-secondary, #4A5956)',
                                                                            lineHeight: 1.6,
                                                                        },
                                                                        children: h.snippet || h.content || '',
                                                                    }),
                                                                ],
                                                            },
                                                            idx,
                                                        ),
                                                    ),
                                                ],
                                            })
                                          : jsxs(Fragment, {
                                                children: [
                                                    // 文件夹面包屑
                                                    navMode.view === 'space' &&
                                                        folderStack.length > 0 &&
                                                        jsxs('div', {
                                                            style: { display: 'flex', alignItems: 'center', gap: 6, marginBottom: 12, fontSize: 12.5 },
                                                            children: [
                                                                jsx('button', {
                                                                    type: 'button',
                                                                    className: 'dsh-lib-btn',
                                                                    onClick: () => setFolderStack([]),
                                                                    children: '根目录',
                                                                }),
                                                                folderStack.map((f, idx) =>
                                                                    jsxs(
                                                                        Fragment,
                                                                        {
                                                                            children: [
                                                                                jsx('span', { children: '/' }),
                                                                                jsx('button', {
                                                                                    type: 'button',
                                                                                    className: 'dsh-lib-btn',
                                                                                    onClick: () => setFolderStack(folderStack.slice(0, idx + 1)),
                                                                                    children: f.title,
                                                                                }),
                                                                            ],
                                                                        },
                                                                        f.id,
                                                                    ),
                                                                ),
                                                            ],
                                                        }),

                                                    docs.length === 0
                                                        ? jsx('div', {
                                                              style: {
                                                                  textAlign: 'center',
                                                                  padding: '64px 0',
                                                                  color: 'var(--dsw-alias-label-tertiary, #788783)',
                                                              },
                                                              children: '当前空间暂无文档，可点击左上角「+ 新建 / 上传」创建在线协同文档或上传办公文件',
                                                          })
                                                        : jsxs('div', {
                                                              children: [
                                                                  jsxs('div', {
                                                                      className: 'dsh-lib-list-head',
                                                                      children: [
                                                                          jsx('span', { children: '名称' }),
                                                                          jsx('span', { children: '所属空间' }),
                                                                          jsx('span', { children: '大小 / 版本' }),
                                                                          jsx('span', { children: '最近更新' }),
                                                                          jsx('span', { style: { textAlign: 'right' }, children: '操作' }),
                                                                      ],
                                                                  }),
                                                                  docs.map((d) => {
                                                                      const badge = extStyle(d.ext, d.is_folder);
                                                                      return jsxs(
                                                                          'div',
                                                                          {
                                                                              className: 'dsh-lib-row',
                                                                              'data-testid': `library-row-${d.id}`,
                                                                              onClick: () => {
                                                                                  if (d.is_folder) {
                                                                                      setFolderStack([...folderStack, { id: d.id, title: d.title }]);
                                                                                  } else {
                                                                                      setOpenDocId(d.id);
                                                                                  }
                                                                              },
                                                                              children: [
                                                                                  jsxs('div', {
                                                                                      style: { display: 'flex', alignItems: 'center', gap: 9, minWidth: 0 },
                                                                                      children: [
                                                                                          jsx('span', {
                                                                                              className: 'dsh-lib-ext',
                                                                                              style: { background: badge.bg, color: badge.fg },
                                                                                              children: badge.label,
                                                                                          }),
                                                                                          jsx('span', {
                                                                                              style: {
                                                                                                  fontWeight: 500,
                                                                                                  overflow: 'hidden',
                                                                                                  textOverflow: 'ellipsis',
                                                                                                  whiteSpace: 'nowrap',
                                                                                              },
                                                                                              children: d.title,
                                                                                          }),
                                                                                          d.starred && jsx('span', { style: { color: '#D97706' }, children: '★' }),
                                                                                      ],
                                                                                  }),
                                                                                  jsx('span', {
                                                                                      style: {
                                                                                          fontSize: 12,
                                                                                          color: 'var(--dsw-alias-label-tertiary, #64726F)',
                                                                                          overflow: 'hidden',
                                                                                          textOverflow: 'ellipsis',
                                                                                          whiteSpace: 'nowrap',
                                                                                      },
                                                                                      children: d.space_name,
                                                                                  }),
                                                                                  jsx('span', {
                                                                                      style: {
                                                                                          fontSize: 12,
                                                                                          color: 'var(--dsw-alias-label-tertiary, #64726F)',
                                                                                      },
                                                                                      children: d.is_folder ? '—' : `${fmtBytes(d.size_bytes)} · v${d.version_no}`,
                                                                                  }),
                                                                                  jsx('span', {
                                                                                      style: {
                                                                                          fontSize: 12,
                                                                                          color: 'var(--dsw-alias-label-tertiary, #788783)',
                                                                                      },
                                                                                      children: (d.updated_at || '').slice(0, 16).replace('T', ' '),
                                                                                  }),
                                                                                  jsxs('div', {
                                                                                      style: { display: 'flex', justifyContent: 'flex-end', gap: 6 },
                                                                                      onClick: (e) => e.stopPropagation(),
                                                                                      children: [
                                                                                          !d.is_folder &&
                                                                                              jsx('button', {
                                                                                                  type: 'button',
                                                                                                  className: 'dsh-lib-btn',
                                                                                                  style: { height: 26, padding: '0 8px', fontSize: 11.5 },
                                                                                                  onClick: () => citeDocInChat(d),
                                                                                                  children: '引用',
                                                                                              }),
                                                                                          d.can_edit &&
                                                                                              jsx('button', {
                                                                                                  type: 'button',
                                                                                                  className: 'dsh-lib-btn danger',
                                                                                                  style: { height: 26, padding: '0 8px', fontSize: 11.5 },
                                                                                                  onClick: (e) => deleteDocItem(e, d),
                                                                                                  children: '删除',
                                                                                              }),
                                                                                      ],
                                                                                  }),
                                                                              ],
                                                                          },
                                                                          d.id,
                                                                      );
                                                                  }),
                                                              ],
                                                          }),
                                                ],
                                            }),
                                ],
                            }),
                        ],
                    }),

                    memberModalSpace &&
                        jsx(SpaceMembersModal, {
                            space: memberModalSpace,
                            directoryUsers: dirUsers,
                            onClose: () => setMemberModalSpace(null),
                        }),

                    promptModal &&
                        jsx('div', {
                            onClick: (e) => { if (e.target === e.currentTarget) setPromptModal(null); },
                            style: {
                                position: 'fixed',
                                inset: 0,
                                zIndex: 9999,
                                background: 'rgba(17,27,25,0.42)',
                                display: 'flex',
                                alignItems: 'center',
                                justifyContent: 'center',
                            },
                            children: jsxs('form', {
                                onSubmit: (e) => {
                                    e.preventDefault();
                                    const v = promptModal.value;
                                    const k = promptModal.kind;
                                    setPromptModal(null);
                                    handleCreateOnline(k, v);
                                },
                                style: {
                                    width: 400,
                                    maxWidth: '90vw',
                                    background: 'var(--dsw-alias-bg-layer-2, #FFFFFF)',
                                    color: 'var(--dsw-alias-label-primary, #111B19)',
                                    border: '1px solid var(--dsw-alias-border-l2, rgba(120, 135, 131, 0.26))',
                                    borderRadius: 12,
                                    padding: '20px 22px',
                                    boxShadow: '0 18px 44px rgba(0,0,0,0.24)',
                                },
                                children: [
                                    jsx('div', { style: { fontSize: 15, fontWeight: 600, marginBottom: 12 }, children: promptModal.title }),
                                    jsx('input', {
                                        autoFocus: true,
                                        className: 'dsh-lib-inp',
                                        value: promptModal.value,
                                        onChange: (e) => setPromptModal({ ...promptModal, value: e.target.value }),
                                        placeholder: '请输入名称',
                                        style: {
                                            width: '100%',
                                            height: 36,
                                            fontSize: 13.5,
                                            marginBottom: 14,
                                        },
                                    }),
                                    jsxs('div', {
                                        style: { display: 'flex', justifyContent: 'flex-end', gap: 8 },
                                        children: [
                                            jsx('button', {
                                                type: 'button',
                                                className: 'dsh-lib-btn',
                                                onClick: () => setPromptModal(null),
                                                children: '取消',
                                            }),
                                            jsx('button', { type: 'submit', className: 'dsh-lib-btn pri', children: '确认创建' }),
                                        ],
                                    }),
                                ],
                            }),
                        }),
                ],
            });
        }

        function LibraryNavIcon() {
            return jsx('span', {
                style: { display: 'inline-flex' },
                children: jsxs('svg', {
                    'aria-hidden': true,
                    width: 16,
                    height: 16,
                    viewBox: '0 0 16 16',
                    fill: 'none',
                    children: [
                        jsx('path', {
                            d: 'M2.5 3.5A1.5 1.5 0 0 1 4 2h8.5A1 1 0 0 1 13.5 3v10a1 1 0 0 1-1 1H4a1.5 1.5 0 0 1-1.5-1.5v-9Z',
                            stroke: 'currentColor',
                            strokeWidth: 1.25,
                        }),
                        jsx('path', { d: 'M5.5 5.5h5M5.5 8h5M5.5 10.5h3', stroke: 'currentColor', strokeWidth: 1.2, strokeLinecap: 'round' }),
                    ],
                }),
            });
        }

        // 全局弹窗：供对话输入框底部「+ -> 引用 @资料库」调用（纯 DOM API 构建，零 innerHTML 注入风险）
        function installGlobalPickerModal() {
            if (typeof window === 'undefined') return;
            window.__dshLibraryPickModal = async (onPick) => {
                await warmPlatformSession();
                const r = await fetch(`${PBASE}/api/library/docs?view=recent`, { credentials: 'same-origin' }).catch(() => null);
                const docs = r && r.ok ? ((await r.json()).docs || []) : [];
                const mask = document.createElement('div');
                mask.style.cssText = 'position:fixed;inset:0;z-index:99999;background:rgba(17,27,25,0.42);display:flex;align-items:center;justify-content:center;';
                const card = document.createElement('div');
                card.style.cssText = 'width:520px;max-width:92vw;max-height:76vh;background:var(--dsw-alias-bg-layer-2,#fff);color:var(--dsw-alias-label-primary,#111B19);border:1px solid var(--dsw-alias-border-l2,rgba(120,135,131,0.26));border-radius:12px;padding:18px 20px;display:flex;flex-direction:column;gap:10px;box-shadow:0 18px 48px rgba(0,0,0,0.26);';

                const topRow = document.createElement('div');
                topRow.style.cssText = 'display:flex;justify-content:space-between;align-items:center';
                const heading = document.createElement('span');
                heading.style.cssText = 'font-size:15px;font-weight:600';
                heading.textContent = '选择要引用的资料库文档或标准母版';
                const closeBtn = document.createElement('button');
                closeBtn.type = 'button';
                closeBtn.style.cssText = 'border:0;background:transparent;color:inherit;font-size:18px;cursor:pointer';
                closeBtn.textContent = '×';
                closeBtn.onclick = () => mask.remove();
                topRow.appendChild(heading);
                topRow.appendChild(closeBtn);

                const searchInp = document.createElement('input');
                searchInp.type = 'text';
                searchInp.placeholder = '输入名称过滤（如：公文母版、汇报母版、规程）…';
                searchInp.className = 'dsh-lib-inp';
                searchInp.style.cssText = 'width:100%;height:34px;padding:0 12px;font-size:13px';

                const listEl = document.createElement('div');
                listEl.style.cssText = 'overflow-y:auto;max-height:46vh;display:flex;flex-direction:column;gap:4px';

                card.appendChild(topRow);
                card.appendChild(searchInp);
                card.appendChild(listEl);

                const renderItems = (kw) => {
                    const q = (kw || '').toLowerCase();
                    const filtered = docs.filter((d) => !d.is_folder && (!q || String(d.title || '').toLowerCase().includes(q) || String(d.space_name || '').toLowerCase().includes(q)));
                    while (listEl.firstChild) listEl.removeChild(listEl.firstChild);
                    if (!filtered.length) {
                        const empty = document.createElement('div');
                        empty.style.cssText = 'padding:24px;text-align:center;color:var(--dsw-alias-label-tertiary,#788783);font-size:13px';
                        empty.textContent = '没有匹配的资料文档';
                        listEl.appendChild(empty);
                        return;
                    }
                    filtered.forEach((d) => {
                        const btn = document.createElement('button');
                        btn.type = 'button';
                        btn.style.cssText = 'display:flex;justify-content:space-between;align-items:center;gap:10px;padding:9px 10px;border:0;border-radius:8px;background:transparent;color:inherit;cursor:pointer;text-align:left;font-size:13px;';
                        btn.onmouseenter = () => { btn.style.background = 'rgba(0,107,91,0.10)'; };
                        btn.onmouseleave = () => { btn.style.background = 'transparent'; };

                        const titleSpan = document.createElement('span');
                        titleSpan.style.cssText = 'font-weight:500;color:var(--dsw-alias-label-primary,#111B19);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;';
                        titleSpan.textContent = String(d.title || '');

                        const spaceSpan = document.createElement('span');
                        spaceSpan.style.cssText = 'font-size:11.5px;color:#008773;flex-shrink:0;';
                        spaceSpan.textContent = String(d.space_name || '');

                        btn.appendChild(titleSpan);
                        btn.appendChild(spaceSpan);
                        btn.onclick = () => {
                            mask.remove();
                            if (onPick) onPick({ id: d.id, title: d.title, ext: d.ext, space_name: d.space_name });
                        };
                        listEl.appendChild(btn);
                    });
                };
                renderItems('');
                searchInp.addEventListener('input', (ev) => renderItems(ev.target.value));
                mask.addEventListener('click', (ev) => {
                    if (ev.target === mask) mask.remove();
                });
                mask.appendChild(card);
                document.body.appendChild(mask);
            };
        }

        exports.inject = {
            slots: { required: true },
            locale: { required: true },
            layout: { required: false },
            inputTriggers: { required: false },
        };

        exports.apply = (ctx) => {
            ensureLibStyle();
            installGlobalPickerModal();

            ctx.locale.register(NS, {
                zh: { navPanel: '资料库' },
                en: { navPanel: 'Library' },
            });
            const t = ctx.locale.bind(NS);

            ctx.slots.register(
                {
                    name: 'main',
                    key: PANEL_ID,
                    locale: NS,
                    inject: () => ({ layout: ctx.layout }),
                },
                LibraryPage,
            );

            ctx.slots.inject('sidebar.panellist', () =>
                ctx.slots.register(
                    {
                        name: 'sidebar.panellist',
                        id: PANEL_ID,
                        order: -20,
                        label: () => t('navPanel'),
                        locale: NS,
                    },
                    LibraryNavIcon,
                ),
            );

            // 原生接入对话输入框 `@` 引用资料库触发器
            if (ctx.inputTriggers && typeof ctx.inputTriggers.registerSource === 'function') {
                ctx.effect(
                    () =>
                        ctx.inputTriggers.registerSource({
                            trigger: '@',
                            name: 'library',
                            async candidates(_session, { query, signal }) {
                                try {
                                    await warmPlatformSession();
                                    const r = await fetch(
                                        `${PBASE}/api/library/docs?view=recent&q=${encodeURIComponent(query || '')}`,
                                        { credentials: 'same-origin', signal },
                                    );
                                    if (!r.ok) return [];
                                    const b = await r.json();
                                    return (b.docs || [])
                                        .filter((d) => !d.is_folder)
                                        .slice(0, 12)
                                        .map((d) => ({
                                            key: `library:${d.id}`,
                                            label: `📚 ${d.title}`,
                                            detail: d.space_name,
                                            data: d,
                                        }));
                                } catch {
                                    return [];
                                }
                            },
                            onPick({ candidate }) {
                                const d = candidate.data;
                                if (
                                    typeof window.__dshInsertLibraryCitation === 'function' &&
                                    window.__dshInsertLibraryCitation({
                                        id: d.id,
                                        title: d.title,
                                        ext: d.ext,
                                    })
                                ) {
                                    return { text: '' };
                                }
                                return { text: `@[${d.title}](library://${d.id}) ` };
                            },
                        }),
                    'dsh-web-library: @library input trigger',
                );
            }
        };
        return module.exports;
    },
});
