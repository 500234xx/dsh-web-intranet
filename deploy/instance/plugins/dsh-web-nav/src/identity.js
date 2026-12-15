import { useEffect, useState } from 'react';
import {
  DEFAULT_PRODUCT_NAME,
  expectedUrlUser,
  getInspectContext,
  instanceApiUrl,
  platformFetch,
  setInspectContext,
  warmSession,
} from '@dsh-web/ui';

export { expectedUrlUser };
export const PBASE = '/services/platform';

function getIdentityState() {
  if (!globalThis.__dshNavIdentityState) {
    globalThis.__dshNavIdentityState = {
      cachedMe: null,
      inflightMe: null,
      publicConfig: null,
      inspectStatus: null,
      inspectOwner: '',
      inflightInspect: null,
    };
  }
  return globalThis.__dshNavIdentityState;
}

function mergePublicConfig(me, pubCfg) {
  const merged = {
    product_name:
      (me && me.product_name) ||
      (pubCfg && pubCfg.product_name) ||
      (typeof window !== 'undefined' && window.__DSH_PRODUCT_NAME__) ||
      DEFAULT_PRODUCT_NAME,
    is_admin: Boolean(
      (me && (me.is_admin || (Array.isArray(me.roles) && me.roles.includes('platform-admin')))) ||
        (pubCfg && pubCfg.is_admin),
    ),
    announcement: (me && me.announcement) || (pubCfg && pubCfg.announcement) || null,
    library_quota_mb:
      Number((me && me.library_quota_mb) ?? (pubCfg && pubCfg.library_quota_mb) ?? 2048) || 2048,
    fast_mode_ptc_default:
      me && me.fast_mode_ptc_default !== undefined
        ? Boolean(me.fast_mode_ptc_default)
        : pubCfg && pubCfg.fast_mode_ptc_default !== undefined
          ? Boolean(pubCfg.fast_mode_ptc_default)
          : false,
    tls_ca_available: Boolean(
      (me && me.tls_ca_available) ?? (pubCfg && pubCfg.tls_ca_available),
    ),
  };
  globalThis.__dshPublicConfig = merged;
  if (typeof window !== 'undefined' && merged.product_name) {
    window.__DSH_PRODUCT_NAME__ = merged.product_name;
    if (typeof document !== 'undefined') {
      if (document.documentElement) {
        document.documentElement.style.setProperty(
          '--dsh-product-text',
          JSON.stringify(merged.product_name),
        );
      }
      if (document.title !== merged.product_name) {
        document.title = merged.product_name;
      }
    }
  }
  return merged;
}

function isCacheValidForCurrentPage(cachedMe) {
  if (!cachedMe) return false;
  const expected = expectedUrlUser();
  if (!expected || cachedMe.username === expected) return true;
  const inspect = getInspectContext();
  return Boolean(
    inspect.active &&
      inspect.targetOwner === expected &&
      cachedMe.username === inspect.inspector,
  );
}

export async function loadInspectStatus(force = false) {
  const st = getIdentityState();
  const expected = expectedUrlUser();
  if (!force && st.inspectStatus && st.inspectOwner === expected) return st.inspectStatus;
  if (st.inflightInspect) return st.inflightInspect;

  st.inflightInspect = (async () => {
    try {
      const r = await fetch(instanceApiUrl('api/dsh-web-inspect/status'), {
        credentials: 'same-origin',
      });
      if (r.ok) {
        const data = await r.json().catch(() => null);
        if (data && typeof data === 'object') {
          const owner = String(data.owner || expected || '');
          const inspector = String(data.inspector || '');
          const isRealInspect = Boolean(
            data.inspect_mode &&
              (!expected || !owner || owner === expected) &&
              (!inspector || !owner || inspector !== owner),
          );
          st.inspectStatus = { ...data, inspect_mode: isRealInspect };
          st.inspectOwner = expected;
          if (isRealInspect) {
            setInspectContext({
              active: true,
              inspector,
              targetOwner: owner,
            });
          } else {
            setInspectContext({
              active: false,
              inspector: '',
              targetOwner: expected || owner,
            });
          }
          return st.inspectStatus;
        }
      }
    } catch {
      // ignore transient status check error
    }
    const fallback = getInspectContext();
    return {
      inspect_mode: Boolean(fallback.active),
      owner: fallback.targetOwner || expected || '',
      inspector: fallback.inspector || '',
    };
  })().finally(() => {
    st.inflightInspect = null;
  });

  return st.inflightInspect;
}

export async function loadIdentity(force = false) {
  const st = getIdentityState();
  const expected = expectedUrlUser();
  if (!force && isCacheValidForCurrentPage(st.cachedMe)) {
    return st.cachedMe;
  }
  if (st.inflightMe) return st.inflightMe;

  st.inflightMe = (async () => {
    try {
      const pubPromise = fetch(`${PBASE}/api/public-config`, { credentials: 'include' })
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null);

      await warmSession(PBASE, force);
      const [me, pubCfg] = await Promise.all([
        platformFetch(PBASE, '/api/whoami').catch(() => null),
        pubPromise,
      ]);

      const cfg = mergePublicConfig(me, pubCfg);
      st.publicConfig = cfg;

      if (me && me.username) {
        const isAdmin = Boolean(
          me.is_admin || (Array.isArray(me.roles) && me.roles.includes('platform-admin')),
        );
        if (!expected || me.username === expected) {
          setInspectContext({ active: false, inspector: '', targetOwner: expected || me.username });
          st.cachedMe = { ...cfg, ...me, is_admin: isAdmin };
          return st.cachedMe;
        }
        // 管理员跨实例巡检态：绝不把 verifiedUser 或 cachedMe 篡改为被巡检员工名！
        if (isAdmin) {
          setInspectContext({
            active: true,
            inspector: me.username,
            targetOwner: expected,
          });
          st.cachedMe = {
            ...cfg,
            ...me,
            is_admin: true,
            inspect_mode: true,
            inspect_target_owner: expected,
          };
          return st.cachedMe;
        }
      }

      await warmSession(PBASE, true);
      const retry = await platformFetch(PBASE, '/api/whoami').catch(() => null);
      if (retry && retry.username) {
        const isAdmin = Boolean(
          retry.is_admin || (Array.isArray(retry.roles) && retry.roles.includes('platform-admin')),
        );
        const retryCfg = mergePublicConfig(retry, pubCfg);
        st.publicConfig = retryCfg;
        if (!expected || retry.username === expected) {
          setInspectContext({ active: false, inspector: '', targetOwner: expected || retry.username });
          st.cachedMe = { ...retryCfg, ...retry, is_admin: isAdmin };
          return st.cachedMe;
        }
        if (isAdmin) {
          setInspectContext({ active: true, inspector: retry.username, targetOwner: expected });
          st.cachedMe = {
            ...retryCfg,
            ...retry,
            is_admin: true,
            inspect_mode: true,
            inspect_target_owner: expected,
          };
          return st.cachedMe;
        }
      }
    } catch {
      // ignore transient network failure on initial boot
    }
    return null;
  })().finally(() => {
    st.inflightMe = null;
  });

  return st.inflightMe;
}

export function useIdentity() {
  const st = getIdentityState();
  const initial = isCacheValidForCurrentPage(st.cachedMe) ? st.cachedMe : null;
  const [me, setMe] = useState(initial);
  const [publicConfig, setPublicConfig] = useState(
    () => st.publicConfig || globalThis.__dshPublicConfig || null,
  );
  const [inspectCtx, setInspectCtx] = useState(() => getInspectContext());

  useEffect(() => {
    let cancelled = false;
    loadInspectStatus(true).then(() => {
      if (!cancelled) setInspectCtx(getInspectContext());
    });
    loadIdentity(!initial).then((res) => {
      if (cancelled) return;
      if (res) setMe(res);
      setPublicConfig(st.publicConfig || globalThis.__dshPublicConfig || null);
      setInspectCtx(getInspectContext());
    });
    const onInspectChange = () => {
      if (!cancelled) setInspectCtx(getInspectContext());
    };
    if (typeof window !== 'undefined') {
      window.addEventListener('dsh:inspect-context', onInspectChange);
    }
    return () => {
      cancelled = true;
      if (typeof window !== 'undefined') {
        window.removeEventListener('dsh:inspect-context', onInspectChange);
      }
    };
  }, []);

  return { me, publicConfig, inspectCtx };
}
