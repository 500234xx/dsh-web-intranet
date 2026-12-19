import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Icon, QinghengRoot } from '@dsh-web/ui';
import { expectedUrlUser, loadInspectStatus, useIdentity } from './identity.js';

const NOTICE_STORAGE_KEY = 'dsh.notice.dismissed';

function parseInspectSessionFromHash() {
  if (typeof window === 'undefined') return '';
  const raw = String(window.location.hash || '').replace(/^#/, '');
  if (!raw) return '';
  const params = new URLSearchParams(raw.replace(/^[/?]+/, ''));
  const byParam = params.get('inspect_session');
  if (byParam) return String(byParam).trim();
  const m = raw.match(/(?:^|[&#?])inspect_session=([^&#]+)/);
  return m ? decodeURIComponent(m[1]).trim() : '';
}

function readDismissedVersion(inspectActive) {
  try {
    if (inspectActive) {
      return sessionStorage.getItem(NOTICE_STORAGE_KEY) || '';
    }
    return localStorage.getItem(NOTICE_STORAGE_KEY) || '';
  } catch {
    return '';
  }
}

function writeDismissedVersion(version, inspectActive) {
  const val = String(version || '1');
  try {
    if (inspectActive) {
      sessionStorage.setItem(NOTICE_STORAGE_KEY, val);
    } else {
      localStorage.setItem(NOTICE_STORAGE_KEY, val);
    }
  } catch {
    // ignore storage write errors
  }
}

function tryClickTrajectoryTab() {
  if (typeof document === 'undefined') return false;
  const candidates = document.querySelectorAll(
    'main [role="tab"], main button, #root [role="tab"], #root header button',
  );
  for (const el of candidates) {
    if (el.closest('aside, nav, .q-drawer, .q-modal, .dsh-st-overlay')) continue;
    const text = String(el.textContent || '').trim();
    const aria = String(el.getAttribute('aria-label') || '').trim();
    const val = String(el.getAttribute('data-value') || el.getAttribute('value') || '').toLowerCase();
    const isTrajectory =
      text === '轨迹' ||
      text.toLowerCase() === 'trajectory' ||
      aria === '轨迹' ||
      aria.toLowerCase() === 'trajectory' ||
      val === 'trajectory';
    if (!isTrajectory) continue;
    const alreadyActive =
      el.getAttribute('aria-selected') === 'true' ||
      el.getAttribute('data-state') === 'active' ||
      el.getAttribute('aria-pressed') === 'true';
    if (!alreadyActive) {
      el.click();
    }
    return true;
  }
  return false;
}

async function openSessionAndActivateTrajectory(targetSid, { layout, uiWorkspace, uiSession, sessions }) {
  const sid = String(targetSid || '').trim();
  if (!sid || typeof document === 'undefined') return;

  // 1) 关闭全屏面板回到对话主工作区
  try {
    if (layout?.closePanel) layout.closePanel();
    else if (layout?.selectPanel) layout.selectPanel(null);
  } catch {
    // ignore
  }

  // 2) 单通道幂等打开目标会话（成功打开后绝不重复 click 或每轮重调 openSession，避免释放活跃会话引用）
  let sessionOpened = false;
  for (let attempt = 0; attempt < 45; attempt += 1) {
    const byIdBefore = sessions?.list?.getSnapshot?.()?.byId || {};
    const snapBefore = byIdBefore[sid];
    const alreadyMounted =
      Boolean(snapBefore && ((snapBefore.retainedBy && snapBefore.retainedBy.mainView) || 0) > 0);
    if (alreadyMounted) sessionOpened = true;

    if (!sessionOpened) {
      try {
        if (uiWorkspace && typeof uiWorkspace.openSession === 'function') {
          await uiWorkspace.openSession(sid);
          sessionOpened = true;
        } else if (uiWorkspace && typeof uiWorkspace.selectSession === 'function') {
          await uiWorkspace.selectSession(sid);
          sessionOpened = true;
        } else if (uiSession && typeof uiSession.open === 'function') {
          await uiSession.open(sid);
          sessionOpened = true;
        }
      } catch {
        // fallback to sidebar row below
      }
      if (!sessionOpened) {
        const rowEl = document.querySelector(`[data-row-key="session:${CSS.escape ? CSS.escape(sid) : sid}"]`);
        if (rowEl && rowEl.getAttribute('aria-selected') !== 'true') {
          rowEl.click();
          sessionOpened = true;
        }
      }
    }

    const byId = sessions?.list?.getSnapshot?.()?.byId || {};
    const targetSnap = byId[sid];
    const isMountedInMain =
      targetSnap && ((targetSnap.retainedBy && targetSnap.retainedBy.mainView) || 0) > 0;

    if (sessionOpened || isMountedInMain) {
      // 等待会话头部渲染后切到原生「轨迹」页签
      for (let tabTry = 0; tabTry < 20; tabTry += 1) {
        if (tryClickTrajectoryTab()) return;
        await new Promise((r) => setTimeout(r, 120));
      }
      if (isMountedInMain || sessionOpened) return;
    }
    await new Promise((r) => setTimeout(r, 220));
  }
}

export function WorkbenchTopBanners({ layout, uiWorkspace, uiSession, sessions }) {
  const { me, publicConfig, inspectCtx } = useIdentity();
  const wrapRef = useRef(null);
  const locatedSidRef = useRef('');

  const [hashInspectSid, setHashInspectSid] = useState(() => parseInspectSessionFromHash());
  const curUrlUser = expectedUrlUser();
  const inspectActive = Boolean(
    inspectCtx?.active &&
      (!curUrlUser || !inspectCtx?.targetOwner || inspectCtx.targetOwner === curUrlUser),
  );

  const announcement = (me && me.announcement) || (publicConfig && publicConfig.announcement) || null;
  const noticeText = String((announcement && (announcement.text || announcement.message)) || '').trim();
  const noticeVersion = String((announcement && (announcement.version || announcement.id)) || '1');
  const [dismissedVer, setDismissedVer] = useState(() => readDismissedVersion(inspectActive));

  useEffect(() => {
    setDismissedVer(readDismissedVersion(inspectActive));
  }, [inspectActive, noticeVersion]);

  // 启动时强制查询实例本机巡检状态口（非巡检态自动清理 sessionStorage 残留）并监听 URL #inspect_session 变化
  useEffect(() => {
    void loadInspectStatus(true);
    const onHash = () => {
      const sid = parseInspectSessionFromHash();
      if (sid) {
        setHashInspectSid(sid);
      }
    };
    onHash();
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);

  useEffect(() => {
    if (!inspectActive || !hashInspectSid) return;
    try {
      sessionStorage.setItem('dsh.inspect.target_session', hashInspectSid);
    } catch {
      // ignore
    }
  }, [inspectActive, hashInspectSid]);

  // 巡检态前端硬护栏：HTML 属性标记 + Capture 级拦截发送/输入/删除
  useEffect(() => {
    if (typeof document === 'undefined') return undefined;
    if (!inspectActive) {
      document.documentElement.removeAttribute('data-dsh-inspect-mode');
      return undefined;
    }
    document.documentElement.setAttribute('data-dsh-inspect-mode', 'true');

    const blockComposerWrite = (e) => {
      const t = e.target;
      if (!t || typeof t.closest !== 'function') return;
      if (
        t.closest('[data-composer-card]') ||
        t.closest('[data-composer-seat]') ||
        t.closest('[data-testid="session-delete-btn"]') ||
        t.closest('button[aria-label="Send message"]') ||
        t.closest('button[aria-label*="发送"]')
      ) {
        e.preventDefault();
        e.stopPropagation();
      }
    };

    document.addEventListener('submit', blockComposerWrite, true);
    document.addEventListener('beforeinput', blockComposerWrite, true);
    document.addEventListener('paste', blockComposerWrite, true);
    document.addEventListener('drop', blockComposerWrite, true);
    document.addEventListener('click', blockComposerWrite, true);
    return () => {
      document.removeEventListener('submit', blockComposerWrite, true);
      document.removeEventListener('beforeinput', blockComposerWrite, true);
      document.removeEventListener('paste', blockComposerWrite, true);
      document.removeEventListener('drop', blockComposerWrite, true);
      document.removeEventListener('click', blockComposerWrite, true);
    };
  }, [inspectActive]);

  // 自动打开 #inspect_session=<sid> 并切换激活顶部「轨迹（trajectory）」页签
  useEffect(() => {
    const targetSid =
      hashInspectSid ||
      (() => {
        try {
          return inspectActive ? sessionStorage.getItem('dsh.inspect.target_session') || '' : '';
        } catch {
          return '';
        }
      })();
    if (!targetSid || locatedSidRef.current === targetSid) return;
    locatedSidRef.current = targetSid;
    void openSessionAndActivateTrajectory(targetSid, { layout, uiWorkspace, uiSession, sessions });
  }, [hashInspectSid, inspectActive, layout, uiWorkspace, uiSession, sessions]);

  const showAnnouncement = Boolean(
    announcement &&
      announcement.enabled !== false &&
      noticeText &&
      dismissedVer !== noticeVersion,
  );

  const hasAnyBanner = inspectActive || showAnnouncement;

  // 动态同步顶栏高度至 html，避免遮挡左侧栏顶部 Logo、收起按钮与「新会话」按钮
  useEffect(() => {
    if (typeof document === 'undefined') return undefined;
    const html = document.documentElement;
    if (!hasAnyBanner) {
      html.removeAttribute('data-dsh-has-top-banner');
      html.style.setProperty('--q-top-banner-h', '0px');
      return undefined;
    }
    html.setAttribute('data-dsh-has-top-banner', 'true');
    const syncHeight = () => {
      const h = wrapRef.current ? Math.ceil(wrapRef.current.getBoundingClientRect().height) : 38;
      html.style.setProperty('--q-top-banner-h', `${Math.max(36, h)}px`);
    };
    syncHeight();
    const rafId = typeof requestAnimationFrame === 'function' ? requestAnimationFrame(syncHeight) : 0;
    let ro = null;
    if (typeof ResizeObserver !== 'undefined' && wrapRef.current) {
      ro = new ResizeObserver(syncHeight);
      ro.observe(wrapRef.current);
    }
    window.addEventListener('resize', syncHeight);
    return () => {
      if (rafId && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(rafId);
      if (ro) ro.disconnect();
      window.removeEventListener('resize', syncHeight);
      html.removeAttribute('data-dsh-has-top-banner');
      html.style.setProperty('--q-top-banner-h', '0px');
    };
  }, [hasAnyBanner, inspectActive, showAnnouncement]);

  const handleDismissAnnouncement = useCallback(() => {
    writeDismissedVersion(noticeVersion, inspectActive);
    setDismissedVer(noticeVersion);
  }, [noticeVersion, inspectActive]);

  if (!hasAnyBanner) return null;

  const ownerLabel = inspectCtx?.targetOwner || expectedUrlUser() || '';
  const noticeTone = String(announcement?.level || 'info').toLowerCase();

  return (
    <QinghengRoot overlay>
      <div ref={wrapRef} className="q-wb-top-banners" data-testid="workbench-top-banners">
        {inspectActive ? (
          <div
            className="q-wb-banner q-wb-banner--inspect"
            role="status"
            data-testid="admin-inspect-readonly-banner"
          >
            <span className="q-wb-banner__main">
              <Icon name="shield" size={15} />
              <span>
                管理员只读巡检模式 · 正在巡检成员实例（已锁定发言、终端与文件修改）
              </span>
              {ownerLabel ? (
                <span className="q-wb-banner__pill">被巡检实例：{ownerLabel}</span>
              ) : null}
            </span>
            {hashInspectSid ? (
              <button
                type="button"
                className="q-wb-banner__link"
                onClick={() => {
                  locatedSidRef.current = '';
                  void openSessionAndActivateTrajectory(hashInspectSid, {
                    layout,
                    uiWorkspace,
                    uiSession,
                    sessions,
                  });
                }}
              >
                重新定位巡检轨迹
              </button>
            ) : null}
          </div>
        ) : null}

        {showAnnouncement ? (
          <div
            className="q-wb-banner q-wb-banner--notice"
            data-tone={noticeTone}
            role="region"
            aria-label="系统通知"
            data-testid="workbench-announcement-banner"
          >
            <span className="q-wb-banner__main">
              <Icon name="megaphone" size={15} />
              <span className="q-wb-banner__text">{noticeText}</span>
            </span>
            <span className="q-wb-banner__actions">
              {announcement.link_url ? (
                <a
                  className="q-wb-banner__link"
                  href={announcement.link_url}
                  target={
                    String(announcement.link_url).endsWith('.crt') ? undefined : '_blank'
                  }
                  download={
                    String(announcement.link_url).endsWith('.crt')
                      ? 'dsh-intranet-root-ca.crt'
                      : undefined
                  }
                  rel="noopener noreferrer"
                  data-testid="announcement-action-link"
                >
                  {announcement.link_label || '查看详情'}
                </a>
              ) : null}
              <button
                type="button"
                className="q-wb-banner__close"
                aria-label="关闭公告"
                data-testid="announcement-dismiss-btn"
                onClick={handleDismissAnnouncement}
              >
                <Icon name="x" size={14} />
              </button>
            </span>
          </div>
        ) : null}
      </div>
    </QinghengRoot>
  );
}
