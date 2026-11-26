// dsh-web-market 客户端（Platform 2.0）：
// 一、工具箱整页（左侧栏「工具箱」order: -10）：
//   1. 「能力广场」（数字员工 | 技能 | MCP）：组织树授权可见、支持默认启用标签与 0 秒热启停；
//   2. 「我的工坊」：0 秒热组装个人数字员工、上传个人 Skill（.md/.zip）、接入白名单远程 HTTP MCP（Fail-Loud 校验）、一键「申请审核上架」（本部门/全公司）。
// 二、对话三幕式数字员工体验与左侧栏按数字员工折叠分组：
//   1. 空白新对话顶部（conversation.hero.agentPreset）：横向数字员工卡片墙，支持选定/取消回退通用助手与推荐开场白；
//   2. 首轮发送锁定后（conversation.session.header.actions）：顶部退化为极简「[专属头像 + 数字员工名]」，悬浮查看已绑定技能与 MCP；
//   3. 输入框底栏（conversation.input.left）：「@资料库引用」│ 单轮可点亮/移除的「[ ⚡ 技能 × ]」「[ 🌐 网页自动化 × ]」绿色胶囊；
//   4. 左侧会话列表：支持「按员工 | 按时间」切换，每个数字员工分组头自带「+」快捷发起专属新对话。
window.__ModuleLoader__.load({
    id: 'dsh-web-market',
    factory: (require) => {
        var module = { exports: {} };
        var exports = module.exports;
        const React = require('react');
        const { jsx, jsxs, Fragment } = require('react/jsx-runtime');

        const NS = 'dsh-web-market';
        const PANEL_ID = 'plugins';
        const PBASE = '/services/platform';

        const MARKET_CSS = `
.dsh-mkt-page {
    padding: 24px 32px 48px;
    max-width: 920px;
    margin: 0 auto;
    width: 100%;
    box-sizing: border-box;
    overflow-y: auto;
    height: 100%;
    color: var(--dsw-alias-label-primary, #111B19);
    font-size: 13.5px;
}
.dsh-mkt-top-switch {
    display: inline-flex;
    padding: 3px;
    border-radius: 9px;
    background: var(--dsw-alias-bg-layer-1, #F2F5F4);
    border: 1px solid var(--dsw-alias-border-l3, #E2E8E6);
}
.dsh-mkt-top-btn {
    height: 30px;
    padding: 0 16px;
    border: 0;
    border-radius: 7px;
    background: transparent;
    color: var(--dsw-alias-label-secondary, #5A6966);
    font-size: 13px;
    font-weight: 500;
    cursor: pointer;
    font-family: inherit;
}
.dsh-mkt-top-btn.on {
    background: var(--dsw-alias-bg-layer-2, #FFFFFF);
    color: #006B5B;
    font-weight: 600;
    box-shadow: 0 1px 4px rgba(0, 0, 0, 0.07);
}
.dsh-mkt-btn {
    height: 30px;
    padding: 0 13px;
    border-radius: 7px;
    border: 1px solid var(--dsw-alias-border-l2, #D5DFDC);
    background: var(--dsw-alias-bg-layer-2, #FFFFFF);
    color: var(--dsw-alias-label-primary, #243330);
    font-size: 12.5px;
    font-weight: 500;
    cursor: pointer;
    font-family: inherit;
    display: inline-flex;
    align-items: center;
    gap: 5px;
}
.dsh-mkt-btn:hover { border-color: #006B5B; color: #006B5B; }
.dsh-mkt-btn.pri { background: #006B5B; border-color: #006B5B; color: #FFFFFF; }
.dsh-mkt-btn.pri:hover { color: #FFFFFF; opacity: .92; }
.dsh-mkt-btn.danger { border-color: rgba(220, 38, 38, 0.30); color: #DC2626; }
.dsh-mkt-card {
    display: flex;
    align-items: center;
    gap: 14px;
    padding: 13px 16px;
    border-radius: 12px;
    border: 1px solid var(--dsw-alias-border-l3, #E6ECEA);
    background: var(--dsw-alias-bg-layer-2, #FFFFFF);
    margin-bottom: 10px;
    transition: border-color .14s;
}
.dsh-mkt-card:hover { border-color: rgba(0, 107, 91, 0.35); }
.dsh-mkt-tag {
    display: inline-flex;
    align-items: center;
    padding: 1px 7px;
    border-radius: 4px;
    font-size: 11px;
    font-weight: 600;
    background: rgba(0, 0, 0, 0.05);
    color: var(--dsw-alias-label-secondary, #55625F);
}
.dsh-mkt-tag.ok { background: rgba(0, 107, 91, 0.11); color: #006B5B; }
.dsh-mkt-tag.warn { background: rgba(217, 119, 6, 0.12); color: #9A5B00; }
.dsh-mkt-tag.err { background: rgba(220, 38, 38, 0.11); color: #DC2626; }

/* 第一幕：新对话顶部数字员工横向卡片墙 */
.dsh-hero-presets {
    width: 100%;
    max-width: 780px;
    margin: 0 auto 14px;
    display: flex;
    flex-direction: column;
    gap: 10px;
}
.dsh-hero-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(176px, 1fr));
    gap: 10px;
}
.dsh-hero-card {
    text-align: left;
    padding: 11px 13px;
    border-radius: 11px;
    border: 1px solid var(--dsw-alias-border-l2, #DFE7E4);
    background: var(--dsw-alias-bg-layer-2, #FFFFFF);
    cursor: pointer;
    display: flex;
    flex-direction: column;
    gap: 5px;
    font-family: inherit;
    transition: border-color .14s, background-color .14s, box-shadow .14s;
}
.dsh-hero-card:hover {
    border-color: rgba(0, 107, 91, 0.45);
}
.dsh-hero-card.selected {
    border-color: #006B5B;
    background: rgba(0, 107, 91, 0.055);
    box-shadow: 0 0 0 1px #006B5B;
}

/* 第二幕：会话锁定顶部极简身份徽标 */
.dsh-locked-badge-wrap {
    position: relative;
    display: inline-flex;
    align-items: center;
}
.dsh-locked-badge {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: 28px;
    padding: 0 10px 0 6px;
    border-radius: 999px;
    border: 1px solid rgba(0, 107, 91, 0.24);
    background: rgba(0, 107, 91, 0.065);
    color: var(--dsw-alias-label-primary, #111B19);
    font-size: 12.5px;
    font-weight: 600;
    cursor: default;
}
.dsh-locked-pop {
    display: none;
    position: absolute;
    top: 34px;
    left: 0;
    z-index: 80;
    min-width: 250px;
    max-width: 320px;
    padding: 12px 14px;
    border-radius: 10px;
    background: var(--dsw-alias-bg-layer-2, #FFFFFF);
    border: 1px solid var(--dsw-alias-border-l2, #D5DFDC);
    box-shadow: 0 10px 28px rgba(17, 27, 25, 0.14);
    font-size: 12px;
    line-height: 1.6;
}
.dsh-locked-badge-wrap:hover .dsh-locked-pop {
    display: block;
}

/* 第三幕：输入框底栏技能 / MCP / @资料库 胶囊行 */
.dsh-composer-bar {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    flex-wrap: wrap;
}
.dsh-composer-div {
    width: 1px;
    height: 14px;
    background: var(--dsw-alias-border-l2, rgba(0, 0, 0, 0.14));
    margin: 0 2px;
}
.dsh-equip-pill {
    height: 26px;
    padding: 0 9px;
    border-radius: 999px;
    border: 1px solid var(--dsw-alias-border-l2, #D5DFDC);
    background: transparent;
    color: var(--dsw-alias-label-secondary, #4E5E5B);
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    gap: 4px;
    font-family: inherit;
    white-space: nowrap;
}
.dsh-equip-pill:hover {
    border-color: #006B5B;
    color: #006B5B;
}
.dsh-equip-pill.armed {
    background: rgba(0, 107, 91, 0.11);
    border-color: #006B5B;
    color: #006B5B;
    font-weight: 600;
}

/* 左侧栏数字员工会话分组头 */
.dsh-emp-group-hd {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 5px 8px 4px;
    margin-top: 4px;
    border-radius: 6px;
    font-size: 11.5px;
    font-weight: 600;
    color: var(--dsw-alias-label-secondary, #4A5956);
    cursor: pointer;
    user-select: none;
}
.dsh-emp-group-hd:hover {
    background: var(--dsw-alias-interactive-bg-hover, rgba(0, 0, 0, 0.04));
}
.dsh-emp-plus {
    border: 0;
    background: transparent;
    color: #006B5B;
    font-size: 14px;
    font-weight: 700;
    cursor: pointer;
    padding: 0 5px;
    border-radius: 4px;
    line-height: 18px;
}
.dsh-emp-plus:hover {
    background: rgba(0, 107, 91, 0.12);
}
.dsh-reply-emp-badge {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    padding: 4px 10px 4px 6px;
    margin-bottom: 6px;
    border-radius: 999px;
    background: rgba(0, 107, 91, 0.06);
    border: 1px solid rgba(0, 107, 91, 0.16);
    font-size: 12px;
    color: var(--dsw-alias-label-secondary, #4A5956);
    width: fit-content;
}
/* 隐藏消息操作栏冗余分支/分享按钮与底栏 tok/s 速率指标，保持政企办公界面纯粹克制 */
button[aria-label="创建分支"],
button[aria-label="Branch"],
button[aria-label="Fork"],
button[title="创建分支"],
button[aria-label*="分享"],
button[aria-label*="Share"],
[data-composer-stat="speed"],
[data-composer-stat] {
    display: none !important;
}
`;

        function ensureStyle() {
            if (typeof document === 'undefined' || document.getElementById('dsh-web-market-v2-css')) return;
            const s = document.createElement('style');
            s.id = 'dsh-web-market-v2-css';
            s.textContent = MARKET_CSS;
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
                            const f = document.createElement('iframe');
                            f.style.display = 'none';
                            const done = () => {
                                setTimeout(() => {
                                    try { f.remove(); } catch {}
                                    resolve(null);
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

        // 跨组件共享实时运行时能力状态（数字员工名册、可用技能与可用 MCP）
        const runtimeBus = {
            presets: [
                {
                    presetId: 'standard',
                    title: '通用助手',
                    avatar: '智',
                    avatarColor: '#006B5B',
                    roleTitle: '全能日常办公默认身份',
                    description: '日常办公问答、材料分析与全能协作默认身份',
                    welcomePrompt: '您好！我是信通千问通用助手，可直接帮您分析文档、检索资料库或起草材料。',
                    starterPrompts: [],
                    skills: [],
                    mcps: ['platform'],
                    playwright: false,
                },
            ],
            skills: [],
            mcps: [],
            listeners: new Set(),
            subscribe(fn) {
                this.listeners.add(fn);
                return () => this.listeners.delete(fn);
            },
            notify() {
                for (const fn of this.listeners) {
                    try { fn(); } catch {}
                }
            },
            async refresh(triggerHotSync = false) {
                try {
                    const r = triggerHotSync
                        ? await fetch('api/dsh-web-market/hot-sync', {
                              method: 'POST',
                              credentials: 'same-origin',
                              headers: { 'content-type': 'application/json' },
                              body: '{}',
                          })
                        : await fetch('api/dsh-web-market/runtime-state', {
                              credentials: 'same-origin',
                          });
                    if (r.ok) {
                        const b = await r.json();
                        const list = b.presets || b.roster;
                        if (Array.isArray(list) && list.length) this.presets = list;
                        if (Array.isArray(b.skills)) this.skills = b.skills;
                        if (Array.isArray(b.mcps)) this.mcps = b.mcps;
                        this.notify();
                    }
                } catch {}
            },
        };

        function useRuntimeRoster() {
            const [, setTick] = React.useState(0);
            React.useEffect(() => {
                const off = runtimeBus.subscribe(() => setTick((n) => n + 1));
                if (runtimeBus.presets.length <= 1) {
                    runtimeBus.refresh(false);
                }
                return off;
            }, []);
            return {
                presets: runtimeBus.presets,
                skills: runtimeBus.skills,
                mcps: runtimeBus.mcps,
            };
        }

        function AvatarBadge({ text, color, size = 36 }) {
            return jsx('span', {
                style: {
                    width: size,
                    height: size,
                    borderRadius: Math.round(size * 0.28),
                    background: color || '#006B5B',
                    color: '#FFFFFF',
                    fontSize: Math.round(size * 0.42),
                    fontWeight: 700,
                    display: 'inline-flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    flexShrink: 0,
                    userSelect: 'none',
                },
                children: (text || '专').slice(0, 1),
            });
        }

        // ==================== 第一幕：空白新对话顶部数字员工选择卡片墙 ====================
        function HeroAgentPresetCards({ sessionId, sessions, remote, uiWorkspace }) {
            ensureStyle();
            const { presets } = useRuntimeRoster();
            const [, setSnapVer] = React.useState(0);
            const [selecting, setSelecting] = React.useState('');

            React.useEffect(() => {
                if (!sessions || !sessions.list || !sessions.list.subscribe) return;
                return sessions.list.subscribe(() => setSnapVer((v) => v + 1));
            }, [sessions]);

            const sessionMap = (sessions && sessions.list && sessions.list.getSnapshot && sessions.list.getSnapshot().byId) || {};
            const curSession =
                (sessionId && sessionMap[sessionId]) ||
                Object.values(sessionMap).find((s) => s.blank && ((s.retainedBy && s.retainedBy.mainView) || 0) > 0);
            const activePresetId =
                (curSession && curSession.projectionValues && curSession.projectionValues.agentPreset) || 'standard';
            const activeMeta = presets.find((p) => p.presetId === activePresetId) || presets[0];

            const onPickPreset = async (targetId) => {
                const nextId = targetId === activePresetId && targetId !== 'standard' ? 'standard' : targetId;
                setSelecting(nextId);
                try {
                    const sid = (curSession && curSession.id) || sessionId;
                    if (sid && remote && remote.agentPresets && remote.agentPresets.select) {
                        await remote.agentPresets.select(sid, nextId);
                    } else if (uiWorkspace && uiWorkspace.startSession) {
                        await uiWorkspace.startSession(undefined, {
                            clearPreviousDraft: false,
                            agentPreset: nextId,
                        });
                    }
                } catch {
                    if (uiWorkspace && uiWorkspace.startSession) {
                        await uiWorkspace.startSession(undefined, {
                            clearPreviousDraft: false,
                            agentPreset: nextId,
                        }).catch(() => {});
                    }
                } finally {
                    setSelecting('');
                }
            };

            const fillStarter = (promptText) => {
                const ce =
                    document.querySelector('[data-composer-seat] [contenteditable="true"]') ||
                    document.querySelector('[contenteditable="true"][role="textbox"]') ||
                    document.querySelector('[contenteditable="true"]');
                if (ce) {
                    ce.focus();
                    try {
                        const sel = window.getSelection && window.getSelection();
                        if (sel && document.createRange) {
                            const range = document.createRange();
                            range.selectNodeContents(ce);
                            sel.removeAllRanges();
                            sel.addRange(range);
                        }
                        const ok =
                            typeof document.execCommand === 'function' &&
                            document.execCommand('insertText', false, promptText);
                        if (!ok) {
                            ce.textContent = promptText;
                            ce.dispatchEvent(
                                typeof InputEvent === 'function'
                                    ? new InputEvent('input', {
                                          bubbles: true,
                                          inputType: 'insertText',
                                          data: promptText,
                                      })
                                    : new Event('input', { bubbles: true }),
                            );
                        }
                    } catch {
                        ce.textContent = promptText;
                        ce.dispatchEvent(new Event('input', { bubbles: true }));
                    }
                    return;
                }
                const ta = document.querySelector('textarea');
                if (!ta) return;
                const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value')?.set;
                if (setter) setter.call(ta, promptText);
                else ta.value = promptText;
                ta.dispatchEvent(new Event('input', { bubbles: true }));
                ta.focus();
            };

            return jsxs('div', {
                className: 'dsh-hero-presets',
                'data-testid': 'digital-employee-hero-cards',
                children: [
                    jsxs('div', {
                        style: {
                            display: 'flex',
                            justifyContent: 'space-between',
                            alignItems: 'center',
                            fontSize: 12.5,
                            color: 'var(--dsw-alias-label-tertiary, #64726F)',
                            padding: '0 2px',
                        },
                        children: [
                            jsx('span', {
                                children:
                                    activePresetId === 'standard'
                                        ? '选择一位数字员工开展专项工作（未选择则默认以「通用助手」对话）：'
                                        : `当前已选定数字员工「${activeMeta.title}」（再次点击卡片可切回通用助手）：`,
                            }),
                            selecting && jsx('span', { style: { color: '#006B5B' }, children: '切换身份中…' }),
                        ],
                    }),
                    jsx('div', {
                        className: 'dsh-hero-grid',
                        children: presets.map((p) => {
                            const isSel = p.presetId === activePresetId;
                            return jsxs(
                                'button',
                                {
                                    type: 'button',
                                    className: `dsh-hero-card ${isSel ? 'selected' : ''}`,
                                    'data-testid': `hero-preset-card-${p.presetId}`,
                                    onClick: () => onPickPreset(p.presetId),
                                    children: [
                                        jsxs('div', {
                                            style: { display: 'flex', alignItems: 'center', gap: 9 },
                                            children: [
                                                jsx(AvatarBadge, { text: p.avatar, color: p.avatarColor, size: 30 }),
                                                jsxs('div', {
                                                    style: { minWidth: 0, flex: 1 },
                                                    children: [
                                                        jsx('div', {
                                                            style: {
                                                                fontSize: 13.5,
                                                                fontWeight: 600,
                                                                color: 'var(--dsw-alias-label-primary, #111B19)',
                                                                overflow: 'hidden',
                                                                textOverflow: 'ellipsis',
                                                                whiteSpace: 'nowrap',
                                                            },
                                                            children: p.title,
                                                        }),
                                                        jsx('div', {
                                                            style: {
                                                                fontSize: 11,
                                                                color: isSel ? '#006B5B' : 'var(--dsw-alias-label-tertiary, #788783)',
                                                                overflow: 'hidden',
                                                                textOverflow: 'ellipsis',
                                                                whiteSpace: 'nowrap',
                                                            },
                                                            children: p.roleTitle || '专属数字员工',
                                                        }),
                                                    ],
                                                }),
                                            ],
                                        }),
                                        jsx('div', {
                                            style: {
                                                fontSize: 12,
                                                lineHeight: '17px',
                                                color: 'var(--dsw-alias-label-secondary, #55625F)',
                                                display: '-webkit-box',
                                                WebkitLineClamp: 2,
                                                WebkitBoxOrient: 'vertical',
                                                overflow: 'hidden',
                                            },
                                            children: p.description || p.welcomePrompt,
                                        }),
                                    ],
                                },
                                p.presetId,
                            );
                        }),
                    }),
                    activeMeta &&
                        Array.isArray(activeMeta.starterPrompts) &&
                        activeMeta.starterPrompts.length > 0 &&
                        jsxs('div', {
                            style: { display: 'flex', gap: 8, flexWrap: 'wrap', paddingTop: 2 },
                            children: activeMeta.starterPrompts.map((sp, i) =>
                                jsx(
                                    'button',
                                    {
                                        type: 'button',
                                        className: 'dsh-equip-pill',
                                        onClick: () => fillStarter(sp),
                                        children: `💡 ${sp}`,
                                    },
                                    i,
                                ),
                            ),
                        }),
                ],
            });
        }

        // ==================== 第二幕：会话锁定后顶部极简数字员工徽标 ====================
        function LockedSessionHeaderBadge({ sessionId, sessions }) {
            ensureStyle();
            const { presets } = useRuntimeRoster();
            const [, setVer] = React.useState(0);

            React.useEffect(() => {
                if (!sessions || !sessions.list || !sessions.list.subscribe) return;
                return sessions.list.subscribe(() => setVer((v) => v + 1));
            }, [sessions]);

            React.useEffect(() => {
                if (!sessionId) return;
                fetch('api/dsh-web-market/session-equip', {
                    method: 'POST',
                    credentials: 'same-origin',
                    headers: { 'content-type': 'application/json' },
                    body: JSON.stringify({ sessionId, activeOnly: true }),
                }).catch(() => {});
            }, [sessionId]);

            const sessionMap = (sessions && sessions.list && sessions.list.getSnapshot && sessions.list.getSnapshot().byId) || {};
            const s = sessionId ? sessionMap[sessionId] : null;
            if (!s || s.blank) return null;
            const pid = (s.projectionValues && s.projectionValues.agentPreset) || 'standard';
            const meta = presets.find((p) => p.presetId === pid) || {
                presetId: pid,
                title: pid === 'standard' ? '通用助手' : pid,
                avatar: '专',
                avatarColor: '#006B5B',
                roleTitle: '会话绑定身份',
                skills: [],
                mcps: ['platform'],
                playwright: false,
            };

            return jsxs('div', {
                className: 'dsh-locked-badge-wrap',
                'data-testid': 'locked-digital-employee-badge',
                children: [
                    jsxs('div', {
                        className: 'dsh-locked-badge',
                        children: [
                            jsx(AvatarBadge, { text: meta.avatar, color: meta.avatarColor, size: 20 }),
                            jsx('span', { children: meta.title }),
                        ],
                    }),
                    jsxs('div', {
                        className: 'dsh-locked-pop',
                        children: [
                            jsx('div', {
                                style: { fontWeight: 600, color: '#111B19', marginBottom: 4 },
                                children: `${meta.title} · ${meta.roleTitle || '本会话锁定身份'}`,
                            }),
                            jsx('div', {
                                style: { color: '#5A6966', marginBottom: 6 },
                                children: '本会话首轮已锁定该数字员工身份；如需切换其他专员，请发起新对话。',
                            }),
                            jsx('div', {
                                children: `已绑定工具：${(meta.mcps || ['platform']).join('、')}${meta.playwright ? '、受控网页自动化' : ''}`,
                            }),
                            meta.skills && meta.skills.length > 0 &&
                                jsx('div', { children: `专属技能：${meta.skills.join('、')}` }),
                            meta.playwright &&
                                jsx('button', {
                                    type: 'button',
                                    className: 'dsh-mkt-btn',
                                    style: { marginTop: 8, height: 26, fontSize: 11.5 },
                                    onClick: (e) => {
                                        if (typeof window.__dshOpenBrowserLive === 'function') {
                                            window.__dshOpenBrowserLive(e.currentTarget);
                                        }
                                    },
                                    children: '打开自动化执行实况',
                                }),
                        ],
                    }),
                ],
            });
        }

        // ==================== 第二幕扩展：助手回复气泡数字员工专属头像与头衔铭牌 ====================
        function AssistantReplyEmployeeBadge({ sessionId, sessions }) {
            ensureStyle();
            const { presets } = useRuntimeRoster();
            const [, setVer] = React.useState(0);

            React.useEffect(() => {
                if (!sessions || !sessions.list || !sessions.list.subscribe) return;
                return sessions.list.subscribe(() => setVer((v) => v + 1));
            }, [sessions]);

            const sessionMap = (sessions && sessions.list && sessions.list.getSnapshot && sessions.list.getSnapshot().byId) || {};
            const s = sessionId ? sessionMap[sessionId] : null;
            const pid = (s && s.projectionValues && s.projectionValues.agentPreset) || 'standard';
            const meta = presets.find((p) => p.presetId === pid) || {
                presetId: pid,
                title: pid === 'standard' ? '通用助手' : pid,
                avatar: pid === 'standard' ? '智' : '专',
                avatarColor: '#006B5B',
                roleTitle: pid === 'standard' ? '全能日常办公默认身份' : '专属数字员工',
            };

            return jsxs('div', {
                className: 'dsh-reply-emp-badge',
                'data-testid': 'assistant-employee-badge',
                children: [
                    jsx(AvatarBadge, { text: meta.avatar, color: meta.avatarColor, size: 18 }),
                    jsx('span', {
                        style: { fontWeight: 600, color: 'var(--dsw-alias-label-primary, #111B19)' },
                        children: meta.title,
                    }),
                    meta.roleTitle &&
                        jsx('span', {
                            style: { color: 'var(--dsw-alias-label-tertiary, #64726F)' },
                            children: `· ${meta.roleTitle}`,
                        }),
                ],
            });
        }

        // ==================== 第三幕：输入框底栏（@资料库 │ 技能与MCP胶囊，严格按会话隔离） ====================
        const clientSessionEquip = new Map();
        function ComposerEquipmentBar({ sessionId }) {
            ensureStyle();
            const { skills, mcps } = useRuntimeRoster();
            const sessionKey = sessionId || 'draft';
            const initial = clientSessionEquip.get(sessionKey) || { skills: [], mcps: [], citations: [] };
            const [armedSkills, setArmedSkills] = React.useState(initial.skills);
            const [armedMcps, setArmedMcps] = React.useState(initial.mcps);
            const [citations, setCitations] = React.useState(initial.citations);
            const [moreOpen, setMoreOpen] = React.useState(false);

            React.useEffect(() => {
                const cur = clientSessionEquip.get(sessionKey) || { skills: [], mcps: [], citations: [] };
                setArmedSkills(cur.skills);
                setArmedMcps(cur.mcps);
                setCitations(cur.citations);
                if (sessionId) {
                    fetch('api/dsh-web-market/session-equip', {
                        method: 'POST',
                        credentials: 'same-origin',
                        headers: { 'content-type': 'application/json' },
                        body: JSON.stringify({ sessionId, activeOnly: true }),
                    }).catch(() => {});
                }
            }, [sessionKey, sessionId]);

            const syncToHost = React.useCallback(
                (nextSkills, nextMcps, nextCites) => {
                    clientSessionEquip.set(sessionKey, {
                        skills: nextSkills,
                        mcps: nextMcps,
                        citations: nextCites,
                    });
                    fetch('api/dsh-web-market/session-equip', {
                        method: 'POST',
                        credentials: 'same-origin',
                        headers: { 'content-type': 'application/json' },
                        body: JSON.stringify({
                            sessionId: sessionKey,
                            skills: nextSkills,
                            mcps: nextMcps,
                            citations: nextCites,
                        }),
                    }).catch(() => {});
                },
                [sessionKey],
            );

            React.useEffect(() => {
                window.__dshInsertLibraryCitation = (docMeta) => {
                    if (!docMeta || !docMeta.id) return;
                    setCitations((prev) => {
                        if (prev.some((x) => x.id === docMeta.id)) return prev;
                        const next = [...prev, docMeta];
                        syncToHost(armedSkills, armedMcps, next);
                        return next;
                    });
                };
            }, [armedSkills, armedMcps, syncToHost]);

            const toggleSkill = (id) => {
                const next = armedSkills.includes(id)
                    ? armedSkills.filter((x) => x !== id)
                    : [...armedSkills, id];
                setArmedSkills(next);
                syncToHost(next, armedMcps, citations);
            };

            const toggleMcp = (id) => {
                const next = armedMcps.includes(id)
                    ? armedMcps.filter((x) => x !== id)
                    : [...armedMcps, id];
                setArmedMcps(next);
                syncToHost(armedSkills, next, citations);
                if (id === 'browser' && !armedMcps.includes('browser') && typeof window.__dshOpenBrowserLive === 'function') {
                    window.__dshOpenBrowserLive();
                }
            };

            const removeCitation = (docId) => {
                const next = citations.filter((c) => c.id !== docId);
                setCitations(next);
                syncToHost(armedSkills, armedMcps, next);
            };

            const openLibraryPicker = () => {
                if (typeof window.__dshLibraryPickModal === 'function') {
                    window.__dshLibraryPickModal((picked) => {
                        if (window.__dshInsertLibraryCitation) {
                            window.__dshInsertLibraryCitation(picked);
                        }
                    });
                }
            };

            const toggleableMcps = mcps.filter((m) => m.id !== 'platform');
            const allCaps = [
                ...skills.map((s) => ({ kind: 'skill', id: s.id, title: s.title })),
                ...toggleableMcps.map((m) => ({ kind: 'mcp', id: m.id, title: m.title })),
            ];
            const inlineCaps = allCaps.slice(0, 3);
            const overflowCaps = allCaps.slice(3);

            return jsxs('div', {
                className: 'dsh-composer-bar',
                'data-testid': 'composer-equipment-bar',
                children: [
                    jsx('button', {
                        type: 'button',
                        className: 'dsh-equip-pill',
                        'data-testid': 'composer-cite-library-btn',
                        title: '从企业资料库引用制度文档或公文/PPT母版',
                        onClick: openLibraryPicker,
                        children: '📚 @资料库',
                    }),
                    citations.map((c) =>
                        jsx(
                            'button',
                            {
                                type: 'button',
                                className: 'dsh-equip-pill armed',
                                onClick: () => removeCitation(c.id),
                                children: `📚 ${c.title} ×`,
                            },
                            c.id,
                        ),
                    ),
                    allCaps.length > 0 && jsx('span', { className: 'dsh-composer-div', 'aria-hidden': true }),
                    inlineCaps.map((cap) => {
                        const armed =
                            cap.kind === 'skill'
                                ? armedSkills.includes(cap.id)
                                : armedMcps.includes(cap.id);
                        const icon = cap.kind === 'skill' ? '⚡' : cap.id === 'browser' ? '🌐' : '🔌';
                        return jsx(
                            'button',
                            {
                                type: 'button',
                                className: `dsh-equip-pill ${armed ? 'armed' : ''}`,
                                onClick: () =>
                                    cap.kind === 'skill' ? toggleSkill(cap.id) : toggleMcp(cap.id),
                                children: `${icon} ${cap.title}${armed ? ' ×' : ''}`,
                            },
                            `${cap.kind}:${cap.id}`,
                        );
                    }),
                    overflowCaps.length > 0 &&
                        jsxs('div', {
                            style: { position: 'relative' },
                            children: [
                                jsx('button', {
                                    type: 'button',
                                    className: 'dsh-equip-pill',
                                    onClick: () => setMoreOpen(!moreOpen),
                                    children: `⊞ 更多 (${overflowCaps.length})`,
                                }),
                                moreOpen &&
                                    jsx('div', {
                                        style: {
                                            position: 'absolute',
                                            bottom: 32,
                                            left: 0,
                                            zIndex: 90,
                                            minWidth: 200,
                                            padding: 6,
                                            borderRadius: 10,
                                            background: 'var(--dsw-alias-bg-layer-2, #FFFFFF)',
                                            border: '1px solid #D5DFDC',
                                            boxShadow: '0 10px 28px rgba(0,0,0,0.15)',
                                            display: 'flex',
                                            flexDirection: 'column',
                                            gap: 4,
                                        },
                                        children: overflowCaps.map((cap) => {
                                            const armed =
                                                cap.kind === 'skill'
                                                    ? armedSkills.includes(cap.id)
                                                    : armedMcps.includes(cap.id);
                                            return jsx(
                                                'button',
                                                {
                                                    type: 'button',
                                                    className: `dsh-equip-pill ${armed ? 'armed' : ''}`,
                                                    style: { justifyContent: 'space-between', width: '100%' },
                                                    onClick: () => {
                                                        if (cap.kind === 'skill') toggleSkill(cap.id);
                                                        else toggleMcp(cap.id);
                                                    },
                                                    children: `${cap.kind === 'skill' ? '⚡' : '🔌'} ${cap.title}${armed ? ' ×' : ''}`,
                                                },
                                                `${cap.kind}:${cap.id}`,
                                            );
                                        }),
                                    }),
                            ],
                        }),
                ],
            });
        }

        // ==================== 左侧栏「按员工 | 按时间」可折叠会话聚簇分组增强 ====================
        function safeAvatarColor(c) {
            const s = String(c || '').trim();
            return /^#[0-9a-fA-F]{3,8}$/.test(s) ? s : '#006B5B';
        }

        function installSidebarEmployeeGrouping(ctx) {
            if (typeof document === 'undefined' || window.__dshEmpGroupInstalled) return;
            window.__dshEmpGroupInstalled = true;
            let groupMode = 'employee'; // 'employee' | 'time'
            try {
                if (typeof localStorage !== 'undefined') {
                    groupMode = localStorage.getItem('dsh.sidebar.empGroupMode') || 'employee';
                }
            } catch {}
            const collapsedGroups = {};
            const firstSeenOrder = new Map();
            let seqCounter = 0;
            let lastAppliedSig = '';
            let isApplying = false;

            const startForEmployee = (presetId) => {
                if (ctx.layout && typeof ctx.layout.selectPanel === 'function') {
                    ctx.layout.selectPanel(null);
                }
                if (ctx.uiWorkspace && typeof ctx.uiWorkspace.startSession === 'function') {
                    ctx.uiWorkspace
                        .startSession(undefined, {
                            clearPreviousDraft: false,
                            agentPreset: presetId,
                        })
                        .catch(() => {});
                }
            };

            const buildModeSwitch = (header) => {
                let modeSwitch = header.querySelector('#dsh-emp-mode-switch');
                if (!modeSwitch) {
                    modeSwitch = document.createElement('div');
                    modeSwitch.id = 'dsh-emp-mode-switch';
                    modeSwitch.setAttribute('data-testid', 'sidebar-session-group-switch');
                    modeSwitch.style.cssText = 'display:inline-flex;align-items:center;gap:6px;margin-right:auto;font-size:12px;';

                    const btnEmp = document.createElement('button');
                    btnEmp.type = 'button';
                    btnEmp.setAttribute('data-m', 'employee');
                    btnEmp.textContent = '按员工';
                    btnEmp.onclick = (ev) => {
                        ev.stopPropagation();
                        if (groupMode === 'employee') return;
                        groupMode = 'employee';
                        try {
                            if (typeof localStorage !== 'undefined') {
                                localStorage.setItem('dsh.sidebar.empGroupMode', groupMode);
                            }
                        } catch {}
                        lastAppliedSig = '';
                        syncGroupingDom(true);
                    };

                    const sep = document.createElement('span');
                    sep.style.color = '#D5DFDC';
                    sep.textContent = '|';

                    const btnTime = document.createElement('button');
                    btnTime.type = 'button';
                    btnTime.setAttribute('data-m', 'time');
                    btnTime.textContent = '按时间';
                    btnTime.onclick = (ev) => {
                        ev.stopPropagation();
                        if (groupMode === 'time') return;
                        groupMode = 'time';
                        try {
                            if (typeof localStorage !== 'undefined') {
                                localStorage.setItem('dsh.sidebar.empGroupMode', groupMode);
                            }
                        } catch {}
                        lastAppliedSig = '';
                        syncGroupingDom(true);
                    };

                    modeSwitch.appendChild(btnEmp);
                    modeSwitch.appendChild(sep);
                    modeSwitch.appendChild(btnTime);
                    header.insertBefore(modeSwitch, header.firstChild);
                }
                modeSwitch.querySelectorAll('button[data-m]').forEach((b) => {
                    const active = b.getAttribute('data-m') === groupMode;
                    b.style.cssText = `border:0;background:transparent;cursor:pointer;padding:2px 4px;font-size:12px;font-weight:${active ? '600' : '400'};color:${active ? '#006B5B' : '#788783'}`;
                });
                return modeSwitch;
            };

            const syncGroupingDom = (force = false) => {
                if (isApplying) return;
                const header = document.querySelector('[data-sidebar-workspace-header]');
                if (!header) return;
                const rail = header.closest('aside, nav') || header.parentElement;
                const isNarrow = Boolean(rail && rail.getBoundingClientRect().width < 125);

                const rows = Array.from(document.querySelectorAll('[data-row-key^="session:"]'));
                const byId = (ctx.sessions && ctx.sessions.list && ctx.sessions.list.getSnapshot && ctx.sessions.list.getSnapshot().byId) || {};
                const presetTitleMap = {};
                const presetRankMap = {};
                runtimeBus.presets.forEach((p, idx) => {
                    presetTitleMap[p.presetId] = p;
                    presetRankMap[p.presetId] = idx;
                });

                const rowMetas = rows.map((rowEl) => {
                    const key = rowEl.getAttribute('data-row-key') || '';
                    if (!firstSeenOrder.has(key)) {
                        firstSeenOrder.set(key, seqCounter++);
                    }
                    const sid = key.replace(/^session:/, '');
                    const sObj = byId[sid];
                    const pid = (sObj && sObj.projectionValues && sObj.projectionValues.agentPreset) || 'standard';
                    const ts = Number((sObj && (sObj.updatedAt || sObj.createdAt)) || 0);
                    return { rowEl, key, sid, pid, ts, origIdx: firstSeenOrder.get(key) || 0 };
                });

                const collapsedSig = Object.keys(collapsedGroups)
                    .filter((k) => collapsedGroups[k])
                    .sort()
                    .join(',');
                const rosterSig = runtimeBus.presets.map((p) => `${p.presetId}:${p.title}:${p.avatar}`).join(',');
                const rowsSig = rowMetas.map((m) => `${m.key}@${m.pid}`).join(',');
                const sig = `${isNarrow ? 'N' : 'W'}|${groupMode}|${collapsedSig}|${rosterSig}|${rowsSig}`;
                const hasSwitch = Boolean(header.querySelector('#dsh-emp-mode-switch'));
                const existingHeaders = document.querySelectorAll('.dsh-emp-group-hd').length;
                if (
                    !force &&
                    sig === lastAppliedSig &&
                    (isNarrow || hasSwitch) &&
                    (groupMode !== 'employee' || rows.length === 0 || existingHeaders > 0)
                ) {
                    return;
                }

                isApplying = true;
                try {
                    lastAppliedSig = sig;
                    if (isNarrow) {
                        const ms = header.querySelector('#dsh-emp-mode-switch');
                        if (ms) ms.style.display = 'none';
                        return;
                    }
                    const modeSwitch = buildModeSwitch(header);
                    modeSwitch.style.display = 'inline-flex';

                    document.querySelectorAll('.dsh-emp-group-hd').forEach((el) => el.remove());

                    if (rows.length === 0) return;
                    let listParent = null;
                    if (rowMetas.length >= 2) {
                        const ancestors = new Set();
                        let cur = rowMetas[0].rowEl.parentElement;
                        while (cur) {
                            ancestors.add(cur);
                            cur = cur.parentElement;
                        }
                        let cur2 = rowMetas[1].rowEl.parentElement;
                        while (cur2) {
                            if (ancestors.has(cur2)) {
                                listParent = cur2;
                                break;
                            }
                            cur2 = cur2.parentElement;
                        }
                    } else {
                        const p0 = rowMetas[0].rowEl.parentElement;
                        listParent =
                            p0 && p0.tagName === 'SPAN' && p0.parentElement
                                ? p0.parentElement
                                : p0;
                    }
                    if (!listParent) return;

                    for (const m of rowMetas) {
                        let itemEl = m.rowEl;
                        while (itemEl && itemEl.parentElement && itemEl.parentElement !== listParent) {
                            itemEl = itemEl.parentElement;
                        }
                        m.itemEl = itemEl;
                    }

                    // 先按时间倒序（无时间戳时按首次出现顺序）排列
                    const chronoSorted = rowMetas.slice().sort((a, b) => {
                        if (a.ts && b.ts && a.ts !== b.ts) return b.ts - a.ts;
                        return a.origIdx - b.origIdx;
                    });

                    if (groupMode !== 'employee') {
                        for (const m of chronoSorted) {
                            m.rowEl.style.display = '';
                            if (m.itemEl) {
                                m.itemEl.style.display = '';
                                if (m.itemEl.parentElement === listParent) {
                                    listParent.appendChild(m.itemEl);
                                }
                            }
                        }
                        return;
                    }

                    // 按数字员工聚簇分桶，保证每位数字员工分组头全局最多出现一次
                    const buckets = new Map();
                    for (const m of chronoSorted) {
                        if (!buckets.has(m.pid)) buckets.set(m.pid, []);
                        buckets.get(m.pid).push(m);
                    }
                    const orderedPids = Array.from(buckets.keys()).sort((a, b) => {
                        const ra = a in presetRankMap ? presetRankMap[a] : 500;
                        const rb = b in presetRankMap ? presetRankMap[b] : 500;
                        // 将专项数字员工排在「通用助手(standard)」之前，更贴合业务专员优先触达
                        const adjust = (pid, r) => (pid === 'standard' ? 999 : r);
                        return adjust(a, ra) - adjust(b, rb) || a.localeCompare(b);
                    });

                    for (const pid of orderedPids) {
                        const groupRows = buckets.get(pid) || [];
                        const isCollapsed = !!collapsedGroups[pid];
                        const pMeta = presetTitleMap[pid] || {
                            presetId: pid,
                            title: pid === 'standard' ? '通用助手' : pid,
                            avatar: pid === 'standard' ? '智' : '专',
                            avatarColor: '#006B5B',
                        };

                        const hd = document.createElement('div');
                        hd.className = 'dsh-emp-group-hd';
                        hd.setAttribute('data-emp-group', pid);

                        const leftWrap = document.createElement('span');
                        leftWrap.style.cssText = 'display:inline-flex;align-items:center;gap:6px;min-width:0';

                        const arrow = document.createElement('span');
                        arrow.style.cssText = 'font-size:10px;color:#788783';
                        arrow.textContent = isCollapsed ? '▸' : '▾';

                        const badge = document.createElement('span');
                        badge.style.cssText = `width:16px;height:16px;border-radius:4px;background:${safeAvatarColor(pMeta.avatarColor)};color:#fff;font-size:10px;display:inline-flex;align-items:center;justify-content:center;flex-shrink:0`;
                        badge.textContent = String(pMeta.avatar || '专').slice(0, 1);

                        const titleSpan = document.createElement('span');
                        titleSpan.style.cssText = 'overflow:hidden;text-overflow:ellipsis;white-space:nowrap';
                        titleSpan.textContent = String(pMeta.title || pid);

                        leftWrap.appendChild(arrow);
                        leftWrap.appendChild(badge);
                        leftWrap.appendChild(titleSpan);

                        const plusBtn = document.createElement('button');
                        plusBtn.type = 'button';
                        plusBtn.className = 'dsh-emp-plus';
                        plusBtn.title = `以「${String(pMeta.title || pid)}」发起新对话`;
                        plusBtn.textContent = '+';
                        plusBtn.onclick = (ev) => {
                            ev.stopPropagation();
                            startForEmployee(pid);
                        };

                        hd.appendChild(leftWrap);
                        hd.appendChild(plusBtn);
                        hd.onclick = () => {
                            collapsedGroups[pid] = !collapsedGroups[pid];
                            lastAppliedSig = '';
                            syncGroupingDom(true);
                        };

                        listParent.appendChild(hd);
                        for (const m of groupRows) {
                            m.rowEl.style.display = '';
                            if (m.itemEl) {
                                m.itemEl.style.display = isCollapsed ? 'none' : '';
                                if (m.itemEl.parentElement === listParent) {
                                    listParent.appendChild(m.itemEl);
                                }
                            }
                        }
                    }
                } finally {
                    isApplying = false;
                }
            };

            let scheduled = false;
            const scheduleSync = () => {
                if (scheduled || isApplying) return;
                scheduled = true;
                requestAnimationFrame(() => {
                    scheduled = false;
                    syncGroupingDom(false);
                });
            };

            let observedRail = null;
            const attachObserver = () => {
                const header = document.querySelector('[data-sidebar-workspace-header]');
                const rail = header && (header.closest('aside, nav') || header.parentElement);
                if (rail && rail !== observedRail) {
                    observedRail = rail;
                    if (bootMo) {
                        bootMo.disconnect();
                        bootMo = null;
                    }
                    const railMo = new MutationObserver((mutations) => {
                        if (isApplying) return;
                        // 忽略本插件自身节点的属性微调，仅响应侧栏会话条目变化
                        const externalChange = mutations.some((mu) => {
                            const tgt = mu.target;
                            if (tgt && tgt.id === 'dsh-emp-mode-switch') return false;
                            if (tgt && tgt.classList && tgt.classList.contains('dsh-emp-group-hd')) return false;
                            return true;
                        });
                        if (externalChange) scheduleSync();
                    });
                    railMo.observe(rail, { childList: true, subtree: true });
                }
                scheduleSync();
            };

            let bootMo = new MutationObserver(() => {
                if (!observedRail && document.querySelector('[data-sidebar-workspace-header]')) {
                    attachObserver();
                }
            });
            if (document.documentElement) {
                bootMo.observe(document.documentElement, { childList: true, subtree: true });
            }
            runtimeBus.subscribe(() => {
                lastAppliedSig = '';
                scheduleSync();
            });
            if (ctx.sessions && ctx.sessions.list && ctx.sessions.list.subscribe) {
                ctx.sessions.list.subscribe(scheduleSync);
            }
            setTimeout(attachObserver, 400);
        }

        // ==================== 工具箱整页：能力广场 + 我的工坊 ====================
        function ToolboxPage({ layout, uiWorkspace }) {
            ensureStyle();
            const [mainTab, setMainTab] = React.useState('plaza'); // 'plaza' | 'workshop'
            const [catFilter, setCatFilter] = React.useState('preset'); // 'preset' | 'skill' | 'mcp' | ''
            const [catalogItems, setCatalogItems] = React.useState([]);
            const [workshopItems, setWorkshopItems] = React.useState([]);
            const [pubRequests, setPubRequests] = React.useState([]);
            const [query, setQuery] = React.useState('');
            const [loading, setLoading] = React.useState(true);
            const [busyKey, setBusyKey] = React.useState('');
            const [msg, setMsg] = React.useState(null);
            const [modal, setModal] = React.useState(null); // { type: 'preset'|'skill'|'mcp'|'publish', data?: any }

            const loadAll = React.useCallback(async () => {
                setLoading(true);
                await warmPlatformSession();
                try {
                    const [catR, wsR] = await Promise.all([
                        fetch(`${PBASE}/api/catalog`, { credentials: 'same-origin' }),
                        fetch(`${PBASE}/api/workshop/items`, { credentials: 'same-origin' }),
                    ]);
                    if (catR.ok) {
                        setCatalogItems((await catR.json()).items || []);
                    }
                    if (wsR.ok) {
                        const wb = await wsR.json();
                        setWorkshopItems(wb.items || []);
                        setPubRequests(wb.publish_requests || []);
                    }
                    await runtimeBus.refresh(false);
                } finally {
                    setLoading(false);
                }
            }, []);

            React.useEffect(() => {
                loadAll();
            }, [loadAll]);

            const toggleCatalog = async (row) => {
                setBusyKey(row.item);
                setMsg(null);
                try {
                    const r = await fetch(`${PBASE}/api/catalog/toggle`, {
                        method: 'POST',
                        credentials: 'same-origin',
                        headers: { 'content-type': 'application/json' },
                        body: JSON.stringify({ item: row.item, enabled: !row.enabled }),
                    });
                    const b = await r.json().catch(() => ({}));
                    if (!r.ok) {
                        setMsg({ kind: 'err', text: b.error || '切换失败' });
                    } else {
                        await runtimeBus.refresh(true);
                        await loadAll();
                        setMsg({
                            kind: 'ok',
                            text: `${row.title} 已${!row.enabled ? '启用并即时生效' : '停用'}`,
                        });
                    }
                } finally {
                    setBusyKey('');
                }
            };

            const launchPresetChat = (presetId) => {
                if (layout && typeof layout.selectPanel === 'function') layout.selectPanel(null);
                if (uiWorkspace && typeof uiWorkspace.startSession === 'function') {
                    uiWorkspace
                        .startSession(undefined, {
                            clearPreviousDraft: false,
                            agentPreset: presetId,
                        })
                        .catch(() => {});
                }
            };

            const deleteWorkshopItem = async (ws) => {
                setBusyKey(`ws-${ws.id}`);
                try {
                    const r = await fetch(`${PBASE}/api/workshop/items/${ws.id}`, {
                        method: 'DELETE',
                        credentials: 'same-origin',
                    });
                    if (r.ok) {
                        await fetch('api/dsh-web-market/hot-sync', {
                            method: 'POST',
                            credentials: 'same-origin',
                            headers: { 'content-type': 'application/json' },
                            body: JSON.stringify({ deleteSlug: ws.category === 'preset' ? ws.slug : '' }),
                        });
                        await runtimeBus.refresh(false);
                        await loadAll();
                    }
                } finally {
                    setBusyKey('');
                }
            };

            const q = query.trim().toLowerCase();
            const filteredCatalog = catalogItems.filter((it) => {
                if (catFilter && it.category !== catFilter) return false;
                if (!q) return true;
                return (
                    (it.title || '').toLowerCase().includes(q) ||
                    (it.description || '').toLowerCase().includes(q) ||
                    (it.item || '').toLowerCase().includes(q)
                );
            });

            return jsxs('div', {
                className: 'dsh-mkt-page',
                'data-testid': 'toolbox-page',
                children: [
                    // 页头与双顶栏切换
                    jsxs('div', {
                        style: {
                            display: 'flex',
                            justifyContent: 'space-between',
                            alignItems: 'center',
                            gap: 12,
                            marginBottom: 18,
                            flexWrap: 'wrap',
                        },
                        children: [
                            jsxs('div', {
                                children: [
                                    jsx('h2', {
                                        style: { margin: 0, fontSize: 20, fontWeight: 600 },
                                        'data-testid': 'toolbox-page-title',
                                        children: '工具箱',
                                    }),
                                    jsx('div', {
                                        style: { fontSize: 13, color: '#64726F', marginTop: 3 },
                                        children: '按组织授权启用数字员工、技能与受控 MCP，或在我的工坊 0 秒热组装专属能力',
                                    }),
                                ],
                            }),
                            jsxs('div', {
                                className: 'dsh-mkt-top-switch',
                                children: [
                                    jsx('button', {
                                        type: 'button',
                                        className: `dsh-mkt-top-btn ${mainTab === 'plaza' ? 'on' : ''}`,
                                        'data-testid': 'toolbox-tab-plaza',
                                        onClick: () => setMainTab('plaza'),
                                        children: '能力广场',
                                    }),
                                    jsx('button', {
                                        type: 'button',
                                        className: `dsh-mkt-top-btn ${mainTab === 'workshop' ? 'on' : ''}`,
                                        'data-testid': 'toolbox-tab-workshop',
                                        onClick: () => setMainTab('workshop'),
                                        children: `我的工坊 (${workshopItems.length})`,
                                    }),
                                ],
                            }),
                        ],
                    }),

                    msg &&
                        jsx('div', {
                            'data-testid': 'toolbox-feedback',
                            style: {
                                padding: '9px 14px',
                                borderRadius: 8,
                                marginBottom: 14,
                                fontSize: 13,
                                background: msg.kind === 'ok' ? 'rgba(0,107,91,0.09)' : 'rgba(220,38,38,0.09)',
                                color: msg.kind === 'ok' ? '#006B5B' : '#DC2626',
                            },
                            children: msg.text,
                        }),

                    mainTab === 'plaza'
                        ? jsxs(Fragment, {
                              children: [
                                  jsxs('div', {
                                      style: {
                                          display: 'flex',
                                          justifyContent: 'space-between',
                                          alignItems: 'center',
                                          gap: 10,
                                          marginBottom: 14,
                                          flexWrap: 'wrap',
                                      },
                                      children: [
                                          jsxs('div', {
                                              style: { display: 'flex', gap: 6 },
                                              'data-testid': 'toolbox-filters',
                                              children: [
                                                  [
                                                      ['preset', '数字员工'],
                                                      ['skill', '技能'],
                                                      ['mcp', '受控 MCP'],
                                                      ['', '全部'],
                                                  ].map(([k, label]) =>
                                                      jsx(
                                                          'button',
                                                          {
                                                              type: 'button',
                                                              className: `dsh-mkt-btn ${catFilter === k ? 'pri' : ''}`,
                                                              'data-kind': k || 'all',
                                                              onClick: () => setCatFilter(k),
                                                              children: label,
                                                          },
                                                          k || 'all',
                                                      ),
                                                  ),
                                              ],
                                          }),
                                          jsx('input', {
                                              value: query,
                                              onChange: (e) => setQuery(e.target.value),
                                              placeholder: '搜索数字员工、技能或工具…',
                                              style: {
                                                  width: 230,
                                                  height: 32,
                                                  padding: '0 12px',
                                                  borderRadius: 8,
                                                  border: '1px solid #D5DFDC',
                                                  fontSize: 13,
                                              },
                                          }),
                                      ],
                                  }),
                                  loading
                                      ? jsx('div', { style: { padding: 48, textAlign: 'center', color: '#788783' }, children: '加载能力目录中…' })
                                      : filteredCatalog.length === 0
                                        ? jsx('div', {
                                              style: { padding: 48, textAlign: 'center', color: '#788783' },
                                              children: '当前分类暂无已授权给您所属组织的能力项',
                                          })
                                        : filteredCatalog.map((it) => {
                                              const pSpec = (it.spec && it.spec.preset) || {};
                                              const pid = pSpec.presetId || it.item;
                                              return jsxs(
                                                  'div',
                                                  {
                                                      className: 'dsh-mkt-card',
                                                      'data-testid': `toolbox-card-${it.item}`,
                                                      children: [
                                                          jsx(AvatarBadge, {
                                                              text: pSpec.avatar || it.title,
                                                              color: pSpec.avatarColor || '#006B5B',
                                                              size: 42,
                                                          }),
                                                          jsxs('div', {
                                                              style: { flex: 1, minWidth: 0 },
                                                              children: [
                                                                  jsxs('div', {
                                                                      style: { display: 'flex', alignItems: 'center', gap: 7, flexWrap: 'wrap' },
                                                                      children: [
                                                                          jsx('span', { style: { fontWeight: 600, fontSize: 14.5 }, children: it.title }),
                                                                          jsx('span', {
                                                                              className: 'dsh-mkt-tag',
                                                                              children:
                                                                                  it.category === 'preset'
                                                                                      ? '数字员工'
                                                                                      : it.category === 'skill'
                                                                                        ? '技能'
                                                                                        : 'MCP 工具',
                                                                          }),
                                                                          it.default_enabled &&
                                                                              jsx('span', { className: 'dsh-mkt-tag ok', children: '官方默认启用' }),
                                                                          it.enabled &&
                                                                              jsx('span', {
                                                                                  className: 'dsh-mkt-tag ok',
                                                                                  'data-testid': 'badge-installed',
                                                                                  children: '已启用',
                                                                              }),
                                                                      ],
                                                                  }),
                                                                  jsx('div', {
                                                                      style: { fontSize: 12.5, color: '#5A6966', marginTop: 4 },
                                                                      children: it.description,
                                                                  }),
                                                              ],
                                                          }),
                                                          jsxs('div', {
                                                              style: { display: 'flex', gap: 8, flexShrink: 0 },
                                                              children: [
                                                                  it.category === 'preset' &&
                                                                      it.enabled &&
                                                                      jsx('button', {
                                                                          type: 'button',
                                                                          className: 'dsh-mkt-btn pri',
                                                                          onClick: () => launchPresetChat(pid),
                                                                          children: '去对话',
                                                                      }),
                                                                  jsx('button', {
                                                                      type: 'button',
                                                                      className: it.enabled ? 'dsh-mkt-btn' : 'dsh-mkt-btn pri',
                                                                      disabled: busyKey === it.item,
                                                                      onClick: () => toggleCatalog(it),
                                                                      children: it.enabled ? '停用' : '启用',
                                                                  }),
                                                              ],
                                                          }),
                                                      ],
                                                  },
                                                  it.item,
                                              );
                                          }),
                              ],
                          })
                        : jsxs(Fragment, {
                              children: [
                                  // 我的工坊创作操作栏
                                  jsxs('div', {
                                      style: {
                                          display: 'flex',
                                          gap: 10,
                                          marginBottom: 16,
                                          flexWrap: 'wrap',
                                      },
                                      children: [
                                          jsx('button', {
                                              type: 'button',
                                              className: 'dsh-mkt-btn pri',
                                              'data-testid': 'workshop-create-preset-btn',
                                              onClick: () => setModal({ type: 'preset' }),
                                              children: '+ 0 秒组装数字员工',
                                          }),
                                          jsx('button', {
                                              type: 'button',
                                              className: 'dsh-mkt-btn',
                                              'data-testid': 'workshop-create-skill-btn',
                                              onClick: () => setModal({ type: 'skill' }),
                                              children: '+ 上传/编写个人技能 (Skill)',
                                          }),
                                          jsx('button', {
                                              type: 'button',
                                              className: 'dsh-mkt-btn',
                                              'data-testid': 'workshop-create-mcp-btn',
                                              onClick: () => setModal({ type: 'mcp' }),
                                              children: '+ 接入白名单远程 MCP',
                                          }),
                                      ],
                                  }),

                                  workshopItems.length === 0
                                      ? jsx('div', {
                                            style: {
                                                padding: '44px 20px',
                                                textAlign: 'center',
                                                borderRadius: 12,
                                                border: '1px dashed #D5DFDC',
                                                color: '#64726F',
                                            },
                                            children:
                                                '您尚未创建个人数字员工或技能。点击上方「+ 0 秒组装数字员工」，无需重启容器即可在个人会话中立即可用，验证成熟后可申请上架共享给本部门或全公司。',
                                        })
                                      : workshopItems.map((ws) => {
                                            const banned = ws.status === 'banned';
                                            const pid = (ws.spec && ws.spec.presetId) || `custom-${ws.slug}`;
                                            return jsxs(
                                                'div',
                                                {
                                                    className: 'dsh-mkt-card',
                                                    'data-testid': `workshop-item-${ws.slug}`,
                                                    children: [
                                                        jsx(AvatarBadge, {
                                                            text: (ws.spec && ws.spec.avatar) || ws.title,
                                                            color: banned ? '#94A3A0' : '#0D9488',
                                                            size: 40,
                                                        }),
                                                        jsxs('div', {
                                                            style: { flex: 1, minWidth: 0 },
                                                            children: [
                                                                jsxs('div', {
                                                                    style: { display: 'flex', alignItems: 'center', gap: 7, flexWrap: 'wrap' },
                                                                    children: [
                                                                        jsx('span', { style: { fontWeight: 600, fontSize: 14 }, children: ws.title }),
                                                                        jsx('span', {
                                                                            className: 'dsh-mkt-tag',
                                                                            children:
                                                                                ws.category === 'preset'
                                                                                    ? '自建数字员工'
                                                                                    : ws.category === 'skill'
                                                                                      ? '个人技能'
                                                                                      : '远程 MCP',
                                                                        }),
                                                                        banned
                                                                            ? jsx('span', {
                                                                                  className: 'dsh-mkt-tag err',
                                                                                  children: `已封禁：${ws.ban_reason || '合规拦截'}`,
                                                                              })
                                                                            : jsx('span', { className: 'dsh-mkt-tag ok', children: '0秒热挂载中' }),
                                                                    ],
                                                                }),
                                                                jsx('div', {
                                                                    style: { fontSize: 12.5, color: '#5A6966', marginTop: 3 },
                                                                    children: ws.description || ws.slug,
                                                                }),
                                                            ],
                                                        }),
                                                        jsxs('div', {
                                                            style: { display: 'flex', gap: 8, flexShrink: 0 },
                                                            children: [
                                                                ws.category === 'preset' &&
                                                                    !banned &&
                                                                    jsx('button', {
                                                                        type: 'button',
                                                                        className: 'dsh-mkt-btn pri',
                                                                        onClick: () => launchPresetChat(pid),
                                                                        children: '立即试用',
                                                                    }),
                                                                !banned &&
                                                                    jsx('button', {
                                                                        type: 'button',
                                                                        className: 'dsh-mkt-btn',
                                                                        'data-testid': `workshop-edit-btn-${ws.slug}`,
                                                                        onClick: () => setModal({ type: ws.category, data: ws }),
                                                                        children: '编辑',
                                                                    }),
                                                                !banned &&
                                                                    jsx('button', {
                                                                        type: 'button',
                                                                        className: 'dsh-mkt-btn',
                                                                        'data-testid': `workshop-publish-btn-${ws.slug}`,
                                                                        onClick: () => setModal({ type: 'publish', data: ws }),
                                                                        children: '申请审核上架',
                                                                    }),
                                                                jsx('button', {
                                                                    type: 'button',
                                                                    className: 'dsh-mkt-btn danger',
                                                                    disabled: busyKey === `ws-${ws.id}`,
                                                                    onClick: () => deleteWorkshopItem(ws),
                                                                    children: '删除',
                                                                }),
                                                            ],
                                                        }),
                                                    ],
                                                },
                                                ws.id,
                                            );
                                        }),

                                  pubRequests.length > 0 &&
                                      jsxs('div', {
                                          style: { marginTop: 24 },
                                          children: [
                                              jsx('div', {
                                                  style: { fontSize: 13.5, fontWeight: 600, marginBottom: 10 },
                                                  children: '我的上架审核进度',
                                              }),
                                              pubRequests.map((r) =>
                                                  jsxs(
                                                      'div',
                                                      {
                                                          style: {
                                                              display: 'flex',
                                                              justifyContent: 'space-between',
                                                              alignItems: 'center',
                                                              padding: '9px 14px',
                                                              borderRadius: 8,
                                                              background: '#F7F8FA',
                                                              marginBottom: 6,
                                                              fontSize: 12.5,
                                                          },
                                                          children: [
                                                              jsx('span', {
                                                                  children: `${r.title} · 拟共享范围：${r.target_scope === 'company' ? '全公司' : '本部门'}`,
                                                              }),
                                                              jsx('span', {
                                                                  className: `dsh-mkt-tag ${
                                                                      r.status === 'approved'
                                                                          ? 'ok'
                                                                          : r.status === 'rejected'
                                                                            ? 'err'
                                                                            : 'warn'
                                                                  }`,
                                                                  children:
                                                                      r.status === 'approved'
                                                                          ? '已批准上架'
                                                                          : r.status === 'rejected'
                                                                            ? `已驳回：${r.review_note}`
                                                                            : '待管理员审核',
                                                              }),
                                                          ],
                                                      },
                                                      r.id,
                                                  ),
                                              ),
                                          ],
                                      }),
                              ],
                          }),

                    modal &&
                        jsx(WorkshopModal, {
                            modal,
                            catalogItems,
                            workshopItems,
                            onClose: () => setModal(null),
                            onSaved: async (okText) => {
                                setModal(null);
                                await runtimeBus.refresh(true);
                                await loadAll();
                                setMsg({ kind: 'ok', text: okText });
                            },
                        }),
                ],
            });
        }

        function WorkshopModal({ modal, catalogItems = [], workshopItems = [], onClose, onSaved }) {
            const isEdit = Boolean(modal.data && modal.type !== 'publish');
            const editSpec = (isEdit && modal.data && modal.data.spec) || {};
            const { skills: runtimeSkills, mcps: runtimeMcps } = useRuntimeRoster();

            const [slug, setSlug] = React.useState(isEdit ? modal.data.slug || '' : '');
            const [title, setTitle] = React.useState(isEdit ? modal.data.title || '' : '');
            const [desc, setDesc] = React.useState(isEdit ? modal.data.description || '' : '');
            const [avatar, setAvatar] = React.useState(editSpec.avatar || '专');
            const [roleTitle, setRoleTitle] = React.useState(editSpec.roleTitle || '部门业务专员');
            const [systemPrompt, setSystemPrompt] = React.useState(editSpec.systemPrompt || '');
            const [selectedSkills, setSelectedSkills] = React.useState(
                Array.isArray(editSpec.skills) ? editSpec.skills : [],
            );
            const [selectedMcps, setSelectedMcps] = React.useState(
                Array.isArray(editSpec.mcps) && editSpec.mcps.length > 0 ? editSpec.mcps : ['platform'],
            );
            const [playwright, setPlaywright] = React.useState(Boolean(editSpec.playwright));
            const [skillMd, setSkillMd] = React.useState(editSpec.skill_md || '');
            const [archiveB64, setArchiveB64] = React.useState('');
            const [archiveName, setArchiveName] = React.useState('');
            const [mcpUrl, setMcpUrl] = React.useState(editSpec.url || '');
            const [scope, setScope] = React.useState('dept');
            const [note, setNote] = React.useState('');
            const [errText, setErrText] = React.useState('');
            const [submitting, setSubmitting] = React.useState(false);

            const skillChoices = React.useMemo(() => {
                const map = new Map();
                map.set('office-docx', { id: 'office-docx', title: 'Word 公文排版技能 (office-docx)' });
                map.set('office-pptx', { id: 'office-pptx', title: 'PPT 课件制作技能 (office-pptx)' });
                for (const s of runtimeSkills || []) {
                    if (s && s.id) map.set(s.id, { id: s.id, title: s.title || s.id });
                }
                for (const c of catalogItems || []) {
                    if (c && c.category === 'skill' && c.enabled) {
                        map.set(c.item, { id: c.item, title: c.title || c.item });
                    }
                }
                for (const w of workshopItems || []) {
                    if (w && w.category === 'skill' && w.status === 'active') {
                        const sid = `custom-${w.slug}`;
                        map.set(sid, { id: sid, title: `${w.title}（个人工坊）` });
                    }
                }
                return Array.from(map.values());
            }, [runtimeSkills, catalogItems, workshopItems]);

            const mcpChoices = React.useMemo(() => {
                const map = new Map();
                map.set('platform', { id: 'platform', title: '企业资料库与母版检索通道 (platform)' });
                for (const m of runtimeMcps || []) {
                    if (m && m.id && m.id !== 'browser') {
                        map.set(m.id, { id: m.id, title: m.title || m.id });
                    }
                }
                for (const c of catalogItems || []) {
                    if (c && c.category === 'mcp' && c.enabled) {
                        map.set(c.item, { id: c.item, title: c.title || c.item });
                    }
                }
                for (const w of workshopItems || []) {
                    if (w && w.category === 'mcp' && w.status === 'active') {
                        const mid = `custom-${w.slug}`;
                        map.set(mid, { id: mid, title: `${w.title}（个人工坊）` });
                    }
                }
                return Array.from(map.values());
            }, [runtimeMcps, catalogItems, workshopItems]);

            const toggleSkillChoice = (id) => {
                setSelectedSkills((prev) =>
                    prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id],
                );
            };

            const toggleMcpChoice = (id) => {
                setSelectedMcps((prev) =>
                    prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id],
                );
            };

            const handleFilePick = (e) => {
                const f = e.target.files && e.target.files[0];
                if (!f) return;
                setArchiveName(f.name);
                const reader = new FileReader();
                reader.onload = () => {
                    const b64 = String(reader.result || '').split(',')[1] || '';
                    setArchiveB64(b64);
                };
                reader.readAsDataURL(f);
            };

            const onSubmit = async (e) => {
                e.preventDefault();
                setSubmitting(true);
                setErrText('');
                try {
                    let url = '';
                    let body = {};
                    let okMsg = '';
                    if (modal.type === 'preset') {
                        url = `${PBASE}/api/workshop/presets`;
                        body = {
                            slug,
                            title,
                            description: desc,
                            avatar,
                            roleTitle,
                            systemPrompt,
                            skills: selectedSkills,
                            mcps: selectedMcps,
                            playwright,
                        };
                        okMsg = `数字员工「${title}」已${isEdit ? '更新' : '保存'}并 0 秒热挂载就绪！`;
                    } else if (modal.type === 'skill') {
                        url = `${PBASE}/api/workshop/skills`;
                        body = {
                            slug,
                            title,
                            description: desc,
                            skill_md: skillMd,
                            ...(archiveB64 ? { archive_b64: archiveB64, filename: archiveName } : {}),
                        };
                        okMsg = `个人技能「${title}」已${isEdit ? '更新并' : ''}装载至实例技能目录！`;
                    } else if (modal.type === 'mcp') {
                        url = `${PBASE}/api/workshop/mcps`;
                        body = { slug, title, description: desc, transport: 'streamable-http', url: mcpUrl };
                        okMsg = `白名单远程 MCP「${title}」已${isEdit ? '更新并' : ''}热注册生效！`;
                    } else if (modal.type === 'publish') {
                        url = `${PBASE}/api/workshop/publish-requests`;
                        body = { workshop_item_id: modal.data.id, target_scope: scope, note };
                        okMsg = `已提交「${modal.data.title}」的上架审核单，等待管理员审批。`;
                    }
                    const r = await fetch(url, {
                        method: 'POST',
                        credentials: 'same-origin',
                        headers: { 'content-type': 'application/json' },
                        body: JSON.stringify(body),
                    });
                    const b = await r.json().catch(() => ({}));
                    if (!r.ok) {
                        setErrText(b.error || `提交失败（HTTP ${r.status}）`);
                        return;
                    }
                    await onSaved(okMsg);
                } finally {
                    setSubmitting(false);
                }
            };

            const inpStyle = {
                width: '100%',
                height: 34,
                padding: '0 10px',
                borderRadius: 7,
                border: '1px solid #D5DFDC',
                fontSize: 13,
                boxSizing: 'border-box',
            };

            return jsx('div', {
                onClick: (e) => { if (e.target === e.currentTarget) onClose(); },
                style: {
                    position: 'fixed',
                    inset: 0,
                    zIndex: 9999,
                    background: 'rgba(17,27,25,0.38)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    padding: 20,
                },
                children: jsxs('form', {
                    onSubmit,
                    'data-testid': `workshop-modal-${modal.type}`,
                    style: {
                        width: 540,
                        maxWidth: '94vw',
                        maxHeight: '88vh',
                        overflowY: 'auto',
                        background: 'var(--dsw-alias-bg-layer-2, #FFFFFF)',
                        borderRadius: 14,
                        padding: '22px 24px',
                        display: 'flex',
                        flexDirection: 'column',
                        gap: 12,
                        boxShadow: '0 20px 50px rgba(0,0,0,0.22)',
                    },
                    children: [
                        jsx('div', {
                            style: { fontSize: 16, fontWeight: 600 },
                            children:
                                modal.type === 'preset'
                                    ? isEdit
                                        ? `编辑数字员工 · ${modal.data.title}`
                                        : '0 秒热组装个人数字员工'
                                    : modal.type === 'skill'
                                      ? isEdit
                                          ? `编辑个人技能 · ${modal.data.title}`
                                          : '上传或编写个人技能 (Skill)'
                                      : modal.type === 'mcp'
                                        ? isEdit
                                            ? `编辑远程 MCP · ${modal.data.title}`
                                            : '接入白名单远程 HTTP MCP'
                                        : `申请审核上架 · ${modal.data.title}`,
                        }),

                        modal.type !== 'publish' &&
                            jsxs(Fragment, {
                                children: [
                                    jsx('input', {
                                        required: true,
                                        readOnly: isEdit,
                                        value: slug,
                                        onChange: (e) => setSlug(e.target.value),
                                        placeholder: '英文短标识（如 weekly-auditor）',
                                        'data-testid': 'ws-input-slug',
                                        style: {
                                            ...inpStyle,
                                            ...(isEdit ? { background: '#F4F7F6', color: '#64726F' } : {}),
                                        },
                                    }),
                                    jsx('input', {
                                        required: true,
                                        value: title,
                                        onChange: (e) => setTitle(e.target.value),
                                        placeholder: '中文显示名称（如 周报合规审查员）',
                                        'data-testid': 'ws-input-title',
                                        style: inpStyle,
                                    }),
                                    jsx('input', {
                                        value: desc,
                                        onChange: (e) => setDesc(e.target.value),
                                        placeholder: '一句话能力说明',
                                        style: inpStyle,
                                    }),
                                ],
                            }),

                        modal.type === 'preset' &&
                            jsxs(Fragment, {
                                children: [
                                    jsxs('div', {
                                        style: { display: 'grid', gridTemplateColumns: '90px 1fr', gap: 10 },
                                        children: [
                                            jsx('input', {
                                                value: avatar,
                                                maxLength: 2,
                                                onChange: (e) => setAvatar(e.target.value),
                                                placeholder: '头像字',
                                                style: inpStyle,
                                            }),
                                            jsx('input', {
                                                value: roleTitle,
                                                onChange: (e) => setRoleTitle(e.target.value),
                                                placeholder: '岗位头衔（如 信通部周报专员）',
                                                style: inpStyle,
                                            }),
                                        ],
                                    }),
                                    jsx('textarea', {
                                        required: true,
                                        rows: 5,
                                        value: systemPrompt,
                                        onChange: (e) => setSystemPrompt(e.target.value),
                                        'data-testid': 'ws-input-prompt',
                                        placeholder: '填写角色职责指令（System Prompt）：明确工作边界、输出文风、调用资料库母版规则…',
                                        style: { ...inpStyle, height: 'auto', padding: 10, fontFamily: 'inherit' },
                                    }),
                                    jsxs('div', {
                                        'data-testid': 'ws-preset-skills-box',
                                        style: {
                                            padding: '10px 12px',
                                            borderRadius: 8,
                                            border: '1px solid #E2E8E6',
                                            background: '#FAFCFB',
                                            display: 'flex',
                                            flexDirection: 'column',
                                            gap: 6,
                                        },
                                        children: [
                                            jsx('div', {
                                                style: { fontSize: 12.5, fontWeight: 600, color: '#243330' },
                                                children: '勾选绑定专属技能（Skills · 多选）：',
                                            }),
                                            jsxs('div', {
                                                style: { display: 'flex', flexWrap: 'wrap', gap: '6px 14px' },
                                                children: skillChoices.map((sk) =>
                                                    jsxs(
                                                        'label',
                                                        {
                                                            style: {
                                                                display: 'inline-flex',
                                                                alignItems: 'center',
                                                                gap: 5,
                                                                fontSize: 12.5,
                                                                cursor: 'pointer',
                                                            },
                                                            children: [
                                                                jsx('input', {
                                                                    type: 'checkbox',
                                                                    checked: selectedSkills.includes(sk.id),
                                                                    onChange: () => toggleSkillChoice(sk.id),
                                                                }),
                                                                jsx('span', { children: sk.title }),
                                                            ],
                                                        },
                                                        sk.id,
                                                    ),
                                                ),
                                            }),
                                        ],
                                    }),
                                    jsxs('div', {
                                        'data-testid': 'ws-preset-mcps-box',
                                        style: {
                                            padding: '10px 12px',
                                            borderRadius: 8,
                                            border: '1px solid #E2E8E6',
                                            background: '#FAFCFB',
                                            display: 'flex',
                                            flexDirection: 'column',
                                            gap: 6,
                                        },
                                        children: [
                                            jsx('div', {
                                                style: { fontSize: 12.5, fontWeight: 600, color: '#243330' },
                                                children: '勾选绑定受控工具通道（MCP · 多选）：',
                                            }),
                                            jsxs('div', {
                                                style: { display: 'flex', flexWrap: 'wrap', gap: '6px 14px' },
                                                children: mcpChoices.map((mc) =>
                                                    jsxs(
                                                        'label',
                                                        {
                                                            style: {
                                                                display: 'inline-flex',
                                                                alignItems: 'center',
                                                                gap: 5,
                                                                fontSize: 12.5,
                                                                cursor: 'pointer',
                                                            },
                                                            children: [
                                                                jsx('input', {
                                                                    type: 'checkbox',
                                                                    checked: selectedMcps.includes(mc.id),
                                                                    onChange: () => toggleMcpChoice(mc.id),
                                                                }),
                                                                jsx('span', { children: mc.title }),
                                                            ],
                                                        },
                                                        mc.id,
                                                    ),
                                                ),
                                            }),
                                        ],
                                    }),
                                    jsxs('label', {
                                        style: { display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, cursor: 'pointer' },
                                        children: [
                                            jsx('input', {
                                                type: 'checkbox',
                                                checked: playwright,
                                                onChange: (e) => setPlaywright(e.target.checked),
                                            }),
                                            jsx('span', { children: '绑定受控无头网页自动化（Playwright · 支持白名单系统与 ISC 保险箱代填）' }),
                                        ],
                                    }),
                                ],
                            }),

                        modal.type === 'skill' &&
                            jsxs(Fragment, {
                                children: [
                                    jsxs('label', {
                                        style: { fontSize: 12.5, color: '#4A5956' },
                                        children: [
                                            '上传 .md 或包含 SKILL.md 的 .zip 压缩包（可选）：',
                                            jsx('input', {
                                                type: 'file',
                                                accept: '.md,.zip',
                                                onChange: handleFilePick,
                                                style: { marginTop: 6, display: 'block' },
                                            }),
                                        ],
                                    }),
                                    jsx('textarea', {
                                        rows: 5,
                                        value: skillMd,
                                        onChange: (e) => setSkillMd(e.target.value),
                                        'data-testid': 'ws-input-skill-md',
                                        placeholder: '或直接在此粘贴 SKILL.md 技能指导正文…',
                                        style: { ...inpStyle, height: 'auto', padding: 10, fontFamily: 'inherit' },
                                    }),
                                ],
                            }),

                        modal.type === 'mcp' &&
                            jsxs(Fragment, {
                                children: [
                                    jsx('input', {
                                        required: true,
                                        value: mcpUrl,
                                        onChange: (e) => setMcpUrl(e.target.value),
                                        'data-testid': 'ws-input-mcp-url',
                                        placeholder: 'https://intranet-mcp.sgcc.local:8443/mcp（须已在 /ops 出站白名单放行）',
                                        style: inpStyle,
                                    }),
                                    jsx('div', {
                                        style: { fontSize: 12, color: '#64726F' },
                                        children: '安全门禁：仅支持 Streamable-HTTP 远程服务，未在平台容器出站白名单登记的目标主机将被立即拦截。',
                                    }),
                                ],
                            }),

                        modal.type === 'publish' &&
                            jsxs(Fragment, {
                                children: [
                                    jsxs('select', {
                                        value: scope,
                                        onChange: (e) => setScope(e.target.value),
                                        style: inpStyle,
                                        children: [
                                            jsx('option', { value: 'dept', children: '拟共享范围：本部门可见（ISC 部门子树）' }),
                                            jsx('option', { value: 'company', children: '拟共享范围：全公司可见' }),
                                        ],
                                    }),
                                    jsx('textarea', {
                                        rows: 3,
                                        value: note,
                                        onChange: (e) => setNote(e.target.value),
                                        placeholder: '补充业务场景说明与测试情况，便于管理员安全审查…',
                                        style: { ...inpStyle, height: 'auto', padding: 10, fontFamily: 'inherit' },
                                    }),
                                ],
                            }),

                        errText &&
                            jsx('div', {
                                'data-testid': 'workshop-modal-error',
                                style: {
                                    padding: '8px 12px',
                                    borderRadius: 8,
                                    background: 'rgba(220,38,38,0.09)',
                                    color: '#DC2626',
                                    fontSize: 12.5,
                                },
                                children: errText,
                            }),

                        jsxs('div', {
                            style: { display: 'flex', justifyContent: 'flex-end', gap: 8, paddingTop: 4 },
                            children: [
                                jsx('button', { type: 'button', className: 'dsh-mkt-btn', onClick: onClose, children: '取消' }),
                                jsx('button', {
                                    type: 'submit',
                                    disabled: submitting,
                                    'data-testid': 'ws-modal-submit',
                                    className: 'dsh-mkt-btn pri',
                                    children: submitting ? '处理中…' : '保存并生效',
                                }),
                            ],
                        }),
                    ],
                }),
            });
        }

        function NavPanelIcon() {
            return jsx('span', {
                style: { display: 'inline-flex' },
                children: jsxs('svg', {
                    'aria-hidden': true,
                    width: 16,
                    height: 16,
                    viewBox: '0 0 16 16',
                    fill: 'none',
                    children: [
                        jsx('rect', { x: 2.5, y: 6, width: 11, height: 8.5, rx: 1.5, stroke: 'currentColor' }),
                        jsx('path', { d: 'M5.5 6V4.5a2.5 2.5 0 0 1 5 0V6', stroke: 'currentColor' }),
                    ],
                }),
            });
        }

        exports.inject = {
            slots: { required: true },
            locale: { required: true },
            remote: { required: false },
            layout: { required: false },
            sessions: { required: false },
            uiWorkspace: { required: false },
        };

        exports.apply = (ctx) => {
            ensureStyle();
            ctx.locale.register(NS, {
                zh: { navPanel: '工具箱' },
                en: { navPanel: 'Toolbox' },
            });
            const t = ctx.locale.bind(NS);

            // 1. 工具箱整页与左侧栏导航（order: -10，紧随「资料库」order: -20 之后，排在所有业务应用之前）
            ctx.slots.register(
                {
                    name: 'main',
                    key: PANEL_ID,
                    locale: NS,
                    inject: () => ({ layout: ctx.layout, uiWorkspace: ctx.uiWorkspace }),
                },
                ToolboxPage,
            );
            ctx.slots.inject('sidebar.panellist', () =>
                ctx.slots.register(
                    {
                        name: 'sidebar.panellist',
                        id: PANEL_ID,
                        order: -10,
                        label: () => t('navPanel'),
                        locale: NS,
                    },
                    NavPanelIcon,
                ),
            );

            // 2. 第一幕（新对话顶部数字员工卡片）与第二幕（锁定后顶部极简员工身份）
            ctx.slots.inject('conversation.hero.agentPreset', () =>
                ctx.slots.register(
                    {
                        name: 'conversation.hero.agentPreset',
                        locale: NS,
                        inject: (sessionId) => ({
                            sessionId,
                            sessions: ctx.sessions,
                            remote: ctx.remote,
                            uiWorkspace: ctx.uiWorkspace,
                        }),
                    },
                    HeroAgentPresetCards,
                ),
            );

            ctx.slots.inject('conversation.session.header.actions', () =>
                ctx.slots.register(
                    {
                        name: 'conversation.session.header.actions',
                        id: 'digital-employee-badge',
                        order: -10,
                        locale: NS,
                        inject: (sessionId) => ({ sessionId, sessions: ctx.sessions }),
                    },
                    LockedSessionHeaderBadge,
                ),
            );

            ctx.slots.inject('conversation.chat.turnTail', () =>
                ctx.slots.register(
                    {
                        name: 'conversation.chat.turnTail',
                        id: 'digital-employee-reply-badge',
                        order: -100,
                        locale: NS,
                        inject: (sessionId) => ({ sessionId, sessions: ctx.sessions }),
                    },
                    AssistantReplyEmployeeBadge,
                ),
            );

            // 3. 第三幕：输入框底部装备栏（@资料库引用 │ 可移除技能与 MCP 胶囊）
            ctx.slots.inject('conversation.input.left', () =>
                ctx.slots.register(
                    {
                        name: 'conversation.input.left',
                        id: 'dsh-equipment-bar',
                        order: 20,
                        locale: NS,
                        inject: (sessionId) => ({ sessionId }),
                    },
                    ComposerEquipmentBar,
                ),
            );

            // 4. 左侧栏数字员工可折叠会话分组与「+」快捷发起
            installSidebarEmployeeGrouping(ctx);
            void runtimeBus.refresh(false);
        };
        return module.exports;
    },
});
