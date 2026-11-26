// 右侧栏只读「自动化执行实况」面板：一对一顶替上游 ui-sidebar-browser。
// 严守 docs/specs/platform.md 与 ADR 0003：
// - 彻底移除自由地址栏与远程桌面交互 iframe（noVNC 已退役），杜绝人机抢占焦点与绕过审计；
// - 实时轮询受控无头 Playwright 的执行步骤与红框高亮关键帧截图，支持按步回看与大图检视。
window.__ModuleLoader__.load({
    id: 'dsh-web-browser-sidebar',
    factory: (require) => {
        var module = { exports: {} };
        var exports = module.exports;
        const React = require('react');
        const { jsx, jsxs, Fragment } = require('react/jsx-runtime');
        const P = require('@deepseek-ai/dsh-client-ui-primitives');
        const { defineStore } = require('@deepseek-ai/dsh-client-store');

        const NS = 'dsh-web-browser-sidebar';
        const BROWSER_ID = 'dsh-web-browser-sidebar';
        const PBASE = '/services/platform';

        const store = defineStore({
            init: () => ({ selectedStep: null }),
            actions: {
                selectStep: (draft, stepNo) => {
                    draft.selectedStep = stepNo;
                },
            },
        });

        function frameSrc(step) {
            if (!step) return '';
            if (step.local_file) {
                return `api/dsh-web-browser/frame?file=${encodeURIComponent(step.local_file)}`;
            }
            if (step.frame_id) {
                return `${PBASE}/api/me/browser-frames/${step.frame_id}.png`;
            }
            return '';
        }

        function LiveExecutionBody({ sessionId, useStore, actions }) {
            const selectedStep = useStore((s) => s.selectedStep);
            const [live, setLive] = React.useState({
                chromiumRunning: false,
                steps: [],
                loading: true,
            });
            const [zoomSrc, setZoomSrc] = React.useState('');

            const fetchLive = React.useCallback(async () => {
                try {
                    const q = sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : '';
                    const r = await fetch(`api/dsh-web-browser/live${q}`, {
                        credentials: 'same-origin',
                    });
                    if (r.ok) {
                        const data = await r.json();
                        setLive({
                            chromiumRunning: !!data.chromiumRunning,
                            steps: Array.isArray(data.steps) ? data.steps : [],
                            loading: false,
                        });
                        return;
                    }
                } catch {}
                setLive((prev) => ({ ...prev, loading: false }));
            }, [sessionId]);

            React.useEffect(() => {
                if (sessionId) {
                    fetch('api/dsh-web-browser/active-session', {
                        method: 'POST',
                        credentials: 'same-origin',
                        headers: { 'content-type': 'application/json' },
                        body: JSON.stringify({ sessionId }),
                    }).catch(() => {});
                }
                fetchLive();
                const timer = setInterval(fetchLive, 2500);
                return () => clearInterval(timer);
            }, [sessionId, fetchLive]);

            const steps = live.steps;
            const current =
                (selectedStep != null && steps.find((s) => s.step === selectedStep)) ||
                (steps.length ? steps[steps.length - 1] : null);
            const curImg = frameSrc(current);

            return jsxs('div', {
                'data-testid': 'controlled-browser-live-panel',
                style: {
                    display: 'flex',
                    flexDirection: 'column',
                    height: '100%',
                    background: 'var(--dsw-alias-bg-base, #FFFFFF)',
                    color: 'var(--dsw-alias-label-primary, #182220)',
                    fontSize: 13,
                },
                children: [
                    // 顶部只读状态栏（零自由地址栏）
                    jsxs('div', {
                        style: {
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'space-between',
                            gap: 8,
                            padding: '9px 12px',
                            background: 'var(--dsw-alias-bg-layer-1, #F7F8FA)',
                            borderBottom: '1px solid var(--dsw-alias-border-l3, #E6ECEA)',
                        },
                        children: [
                            jsxs('div', {
                                style: { display: 'flex', alignItems: 'center', gap: 7, minWidth: 0 },
                                children: [
                                    jsx('span', {
                                        style: {
                                            width: 8,
                                            height: 8,
                                            borderRadius: '50%',
                                            background: live.chromiumRunning ? '#006B5B' : '#94A3A0',
                                            flexShrink: 0,
                                        },
                                    }),
                                    jsx('span', {
                                        style: { fontWeight: 600, fontSize: 12.5 },
                                        children: live.chromiumRunning
                                            ? '受控无头引擎运行中'
                                            : '无头引擎已休眠（按需唤醒 · 闲置 2 分钟回收）',
                                    }),
                                ],
                            }),
                            jsx('button', {
                                type: 'button',
                                onClick: fetchLive,
                                style: {
                                    height: 26,
                                    padding: '0 10px',
                                    borderRadius: 6,
                                    border: '1px solid var(--dsw-alias-border-l2, #D5DFDC)',
                                    background: 'var(--dsw-alias-bg-layer-2, #FFFFFF)',
                                    color: 'var(--dsw-alias-label-secondary, #4A5956)',
                                    fontSize: 12,
                                    cursor: 'pointer',
                                    flexShrink: 0,
                                },
                                children: '刷新',
                            }),
                        ],
                    }),

                    // 主视窗：当前步骤红框高亮截图或空态说明
                    current
                        ? jsxs(Fragment, {
                              children: [
                                  jsxs('div', {
                                      style: {
                                          padding: '10px 12px',
                                          borderBottom: '1px solid var(--dsw-alias-border-l3, #E6ECEA)',
                                          background: 'var(--dsw-alias-bg-layer-2, #FFFFFF)',
                                      },
                                      children: [
                                          jsxs('div', {
                                              style: {
                                                  display: 'flex',
                                                  alignItems: 'center',
                                                  gap: 6,
                                                  flexWrap: 'wrap',
                                                  marginBottom: 4,
                                              },
                                              children: [
                                                  jsx('span', {
                                                      style: {
                                                          fontSize: 11,
                                                          fontWeight: 700,
                                                          padding: '1px 7px',
                                                          borderRadius: 4,
                                                          background: current.blocked
                                                              ? 'rgba(220,38,38,0.12)'
                                                              : 'rgba(0,107,91,0.10)',
                                                          color: current.blocked ? '#DC2626' : '#006B5B',
                                                      },
                                                      children: `步骤 #${current.step}`,
                                                  }),
                                                  current.autofilled &&
                                                      jsx('span', {
                                                          style: {
                                                              fontSize: 11,
                                                              fontWeight: 600,
                                                              padding: '1px 7px',
                                                              borderRadius: 4,
                                                              background: 'rgba(0,107,91,0.14)',
                                                              color: '#006B5B',
                                                          },
                                                          children: 'ISC 保险箱隔离代填',
                                                      }),
                                                  current.blocked &&
                                                      jsx('span', {
                                                          style: {
                                                              fontSize: 11,
                                                              fontWeight: 600,
                                                              padding: '1px 7px',
                                                              borderRadius: 4,
                                                              background: 'rgba(220,38,38,0.12)',
                                                              color: '#DC2626',
                                                          },
                                                          children: '白名单拦截',
                                                      }),
                                                  jsx('span', {
                                                      style: {
                                                          fontSize: 12.5,
                                                          fontWeight: 600,
                                                          color: 'var(--dsw-alias-label-primary, #111B19)',
                                                      },
                                                      children: current.step_summary || current.action_type,
                                                  }),
                                              ],
                                          }),
                                          current.target_url &&
                                              jsx('div', {
                                                  style: {
                                                      fontSize: 11.5,
                                                      fontFamily: 'ui-monospace, SFMono-Regular, monospace',
                                                      color: 'var(--dsw-alias-label-tertiary, #64726F)',
                                                      overflow: 'hidden',
                                                      textOverflow: 'ellipsis',
                                                      whiteSpace: 'nowrap',
                                                  },
                                                  title: current.target_url,
                                                  children: current.target_url,
                                              }),
                                      ],
                                  }),
                                  jsx('div', {
                                      style: {
                                          padding: 12,
                                          background: '#111B19',
                                          display: 'flex',
                                          alignItems: 'center',
                                          justifyContent: 'center',
                                          minHeight: 200,
                                          maxHeight: '52%',
                                          overflow: 'hidden',
                                      },
                                      children: curImg
                                          ? jsx('img', {
                                                src: curImg,
                                                alt: current.step_summary || '执行关键帧',
                                                onClick: () => setZoomSrc(curImg),
                                                style: {
                                                    maxWidth: '100%',
                                                    maxHeight: '100%',
                                                    objectFit: 'contain',
                                                    borderRadius: 6,
                                                    border: '1px solid rgba(255,255,255,0.14)',
                                                    cursor: 'zoom-in',
                                                },
                                            })
                                          : jsx('div', {
                                                style: {
                                                    color: '#CBD5D2',
                                                    fontSize: 12.5,
                                                    textAlign: 'center',
                                                    padding: 20,
                                                },
                                                children: current.blocked
                                                    ? current.step_summary
                                                    : '该步骤无截图画面',
                                            }),
                                  }),
                                  // 步骤时间轴列表
                                  jsxs('div', {
                                      style: {
                                          flex: 1,
                                          overflowY: 'auto',
                                          padding: '8px 10px 14px',
                                      },
                                      children: [
                                          jsx('div', {
                                              style: {
                                                  fontSize: 11.5,
                                                  fontWeight: 600,
                                                  color: 'var(--dsw-alias-label-tertiary, #64726F)',
                                                  padding: '2px 4px 6px',
                                              },
                                              children: `执行关键帧时间轴（共 ${steps.length} 步 · 只读审计留痕）`,
                                          }),
                                          steps
                                              .slice()
                                              .reverse()
                                              .map((st) => {
                                                  const isSel = current && current.step === st.step;
                                                  return jsxs(
                                                      'div',
                                                      {
                                                          onClick: () => actions.selectStep(st.step),
                                                          style: {
                                                              display: 'flex',
                                                              alignItems: 'center',
                                                              justifyContent: 'space-between',
                                                              gap: 8,
                                                              padding: '7px 9px',
                                                              marginBottom: 4,
                                                              borderRadius: 7,
                                                              cursor: 'pointer',
                                                              background: isSel
                                                                  ? 'rgba(0, 107, 91, 0.09)'
                                                                  : 'transparent',
                                                              border: isSel
                                                                  ? '1px solid rgba(0, 107, 91, 0.28)'
                                                                  : '1px solid transparent',
                                                          },
                                                          children: [
                                                              jsxs('div', {
                                                                  style: { minWidth: 0, flex: 1 },
                                                                  children: [
                                                                      jsx('div', {
                                                                          style: {
                                                                              fontSize: 12.5,
                                                                              fontWeight: isSel ? 600 : 500,
                                                                              color: st.blocked
                                                                                  ? '#DC2626'
                                                                                  : 'var(--dsw-alias-label-primary, #182220)',
                                                                              overflow: 'hidden',
                                                                              textOverflow: 'ellipsis',
                                                                              whiteSpace: 'nowrap',
                                                                          },
                                                                          children: `#${st.step} ${st.step_summary || st.action_type}`,
                                                                      }),
                                                                      st.target_url &&
                                                                          jsx('div', {
                                                                              style: {
                                                                                  fontSize: 11,
                                                                                  color: 'var(--dsw-alias-label-tertiary, #788783)',
                                                                                  overflow: 'hidden',
                                                                                  textOverflow: 'ellipsis',
                                                                                  whiteSpace: 'nowrap',
                                                                              },
                                                                              children: st.target_url,
                                                                          }),
                                                                  ],
                                                              }),
                                                              jsx('span', {
                                                                  style: {
                                                                      fontSize: 11,
                                                                      color: 'var(--dsw-alias-label-tertiary, #788783)',
                                                                      flexShrink: 0,
                                                                  },
                                                                  children: (st.created_at || '').slice(11, 19),
                                                              }),
                                                          ],
                                                      },
                                                      st.step,
                                                  );
                                              }),
                                      ],
                                  }),
                              ],
                          })
                        : jsxs('div', {
                              style: {
                                  flex: 1,
                                  display: 'flex',
                                  flexDirection: 'column',
                                  alignItems: 'center',
                                  justifyContent: 'center',
                                  gap: 8,
                                  padding: 28,
                                  textAlign: 'center',
                                  color: 'var(--dsw-alias-label-tertiary, #64726F)',
                              },
                              children: [
                                  jsx('div', {
                                      style: {
                                          fontSize: 14,
                                          fontWeight: 600,
                                          color: 'var(--dsw-alias-label-secondary, #3F4E4B)',
                                      },
                                      children: '只读自动化执行实况',
                                  }),
                                  jsx('div', {
                                      style: { fontSize: 12.5, lineHeight: '19px', maxWidth: 280 },
                                      children:
                                          '当数字员工调用受控网页自动化工具访问白名单内网系统时，此处实时展示每一步动作说明与红框高亮关键帧截图，并同步归档合规审计库。',
                                  }),
                              ],
                          }),

                    zoomSrc &&
                        jsx('div', {
                            onClick: () => setZoomSrc(''),
                            style: {
                                position: 'fixed',
                                inset: 0,
                                zIndex: 99999,
                                background: 'rgba(0,0,0,0.76)',
                                display: 'flex',
                                alignItems: 'center',
                                justifyContent: 'center',
                                padding: 24,
                                cursor: 'zoom-out',
                            },
                            children: jsx('img', {
                                src: zoomSrc,
                                alt: '高清执行关键帧',
                                style: {
                                    maxWidth: '94vw',
                                    maxHeight: '90vh',
                                    borderRadius: 8,
                                    boxShadow: '0 16px 48px rgba(0,0,0,0.45)',
                                },
                            }),
                        }),
                ],
            });
        }

        function LiveTitle() {
            return jsx('span', {
                style: {
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                    fontSize: 12,
                },
                children: '自动化执行实况',
            });
        }

        exports.inject = ['slots', 'locale', 'sidebarRight', 'sidebarRightTabs'];
        exports.apply = (ctx) => {
            const t = ctx.locale.bind(NS);
            ctx.locale.register(NS, {
                zh: {
                    'type.label': '自动化执行实况',
                    'guide.title': '打开自动化执行实况',
                    'guide.description': '查看受控无头浏览器逐帧红框高亮截图与步骤留痕',
                    'shortcut.noSession': '当前没有可打开实况面板的会话区',
                },
                en: {
                    'type.label': 'Automation Live',
                    'guide.title': 'Open Automation Live',
                    'guide.description': 'Inspect controlled headless browser step keyframes',
                    'shortcut.noSession': 'No session pane available',
                },
            });

            if (typeof window !== 'undefined') {
                window.__dshOpenBrowserLive = (el) => {
                    try {
                        const target = ctx.sidebarRight.commandTarget(el || document.body);
                        if (target !== undefined) {
                            ctx.sidebarRight.openTabFromTarget('browser', target);
                        }
                    } catch {}
                };
            }

            ctx.effect(
                () =>
                    ctx.sidebarRightTabs.register({
                        id: BROWSER_ID,
                        kind: 'browser',
                        multiple: false,
                        priority: 'builtin',
                        title: () => t('type.label'),
                        guide: [
                            {
                                id: 'new',
                                order: 30,
                                title: () => t('guide.title'),
                                description: () => t('guide.description'),
                                icon: P.GuideArtworkBrowser,
                            },
                        ],
                    }),
                'dsh-web-browser-sidebar: type',
            );
            ctx.slots.inject('sidebar.right.pane.tab', () =>
                ctx.slots.register(
                    {
                        name: 'sidebar.right.pane.tab',
                        key: BROWSER_ID,
                        locale: NS,
                        store,
                        inject: (sessionId) => ({ sessionId }),
                    },
                    LiveExecutionBody,
                ),
            );
            ctx.slots.inject('sidebar.right.pane.tab.title', () =>
                ctx.slots.register(
                    {
                        name: 'sidebar.right.pane.tab.title',
                        key: BROWSER_ID,
                        locale: NS,
                        store,
                    },
                    LiveTitle,
                ),
            );
        };
        return module.exports;
    },
});
