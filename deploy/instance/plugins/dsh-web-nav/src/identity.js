import { useEffect, useState } from 'react';
import { platformFetch, warmSession } from '@dsh-web/ui';

export const PBASE = '/services/platform';

export function expectedUrlUser() {
  if (typeof location === 'undefined') return '';
  const m = location.pathname.match(/^\/user\/([^/]+)(?:\/|$)/);
  return m ? decodeURIComponent(m[1]) : '';
}

function getIdentityState() {
  if (!globalThis.__dshNavIdentityState) {
    globalThis.__dshNavIdentityState = { cachedMe: null, inflightMe: null };
  }
  return globalThis.__dshNavIdentityState;
}

export async function loadIdentity(force = false) {
  const st = getIdentityState();
  const expected = expectedUrlUser();
  if (!force && st.cachedMe && (!expected || st.cachedMe.username === expected)) {
    return st.cachedMe;
  }
  if (st.inflightMe) return st.inflightMe;

  st.inflightMe = (async () => {
    try {
      await warmSession(PBASE, force);
      const me = await platformFetch(PBASE, '/api/whoami');
      if (me && (!expected || me.username === expected)) {
        st.cachedMe = me;
        return me;
      }
      await warmSession(PBASE, true);
      const retry = await platformFetch(PBASE, '/api/whoami');
      if (retry && (!expected || retry.username === expected)) {
        st.cachedMe = retry;
        return retry;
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
  const expected = expectedUrlUser();
  const initial = st.cachedMe && (!expected || st.cachedMe.username === expected) ? st.cachedMe : null;
  const [me, setMe] = useState(initial);

  useEffect(() => {
    let cancelled = false;
    loadIdentity(!initial).then((res) => {
      if (!cancelled && res) setMe(res);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  return { me };
}
