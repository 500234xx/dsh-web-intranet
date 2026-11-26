import { useEffect, useState } from 'react';
import { platformFetch, warmSession } from '@dsh-web/ui';

export const PBASE = '/services/platform';

export function expectedUrlUser() {
  if (typeof location === 'undefined') return '';
  const m = location.pathname.match(/^\/user\/([^/]+)(?:\/|$)/);
  return m ? decodeURIComponent(m[1]) : '';
}

let cachedMe = null;
let inflightMe = null;

export async function loadIdentity(force = false) {
  const expected = expectedUrlUser();
  if (!force && cachedMe && (!expected || cachedMe.username === expected)) {
    return cachedMe;
  }
  if (!force && inflightMe) return inflightMe;

  inflightMe = (async () => {
    try {
      await warmSession(PBASE, force);
      const me = await platformFetch(PBASE, '/api/whoami');
      if (me && (!expected || me.username === expected)) {
        cachedMe = me;
        return me;
      }
      await warmSession(PBASE, true);
      const retry = await platformFetch(PBASE, '/api/whoami');
      if (retry && (!expected || retry.username === expected)) {
        cachedMe = retry;
        return retry;
      }
    } catch {
      // ignore transient network failure on initial boot
    }
    return null;
  })().finally(() => {
    setTimeout(() => {
      inflightMe = null;
    }, 5000);
  });

  return inflightMe;
}

export function useIdentity() {
  const expected = expectedUrlUser();
  const initial = cachedMe && (!expected || cachedMe.username === expected) ? cachedMe : null;
  const [me, setMe] = useState(initial);

  useEffect(() => {
    let cancelled = false;
    loadIdentity(false).then((res) => {
      if (!cancelled && res) setMe(res);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  return { me };
}
