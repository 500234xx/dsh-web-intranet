// 实例宿主插件共享跨站写保护校验（host-csrf.mjs）：
// 统一校验 Sec-Fetch-Site 与 Origin，允许同源、DSH_PUBLIC_ORIGIN、DSH_TRUSTED_HOSTS 及同主机名负载均衡转发。

function extractHostname(hostStr) {
  const raw = String(hostStr || '').trim().toLowerCase()
  if (!raw) return ''
  try {
    return new URL(`http://${raw}`).hostname.toLowerCase()
  } catch {
    return raw.split(':')[0]
  }
}

function readTrustedHosts() {
  let publicHost = ''
  const pubOrigin = String(process.env.DSH_PUBLIC_ORIGIN || '').trim()
  if (pubOrigin) {
    try {
      publicHost = new URL(pubOrigin).host.toLowerCase()
    } catch {}
  }
  const trusted = new Set(
    [
      publicHost,
      ...String(process.env.DSH_TRUSTED_HOSTS || '')
        .split(',')
        .map((s) => s.trim().toLowerCase())
        .filter(Boolean),
    ].filter(Boolean),
  )
  return { publicHost, trusted }
}

export function isCrossSiteWrite(req) {
  const secSite = String(req?.headers?.get?.('sec-fetch-site') || '').trim().toLowerCase()
  if (secSite && secSite !== 'same-origin' && secSite !== 'none') {
    return true
  }
  const origin = String(req?.headers?.get?.('origin') || '').trim()
  if (origin) {
    if (origin.toLowerCase() === 'null') return true
    let originUrl
    try {
      originUrl = new URL(origin)
    } catch {
      return true
    }
    const originHost = originUrl.host.toLowerCase()
    const originName = originUrl.hostname.toLowerCase()
    const { publicHost, trusted } = readTrustedHosts()
    const candidates = [
      ...String(req?.headers?.get?.('x-forwarded-host') || '')
        .split(',')
        .map((s) => s.trim().toLowerCase())
        .filter(Boolean),
      ...String(req?.headers?.get?.('host') || '')
        .split(',')
        .map((s) => s.trim().toLowerCase())
        .filter(Boolean),
    ]
    if (candidates.includes(originHost) || trusted.has(originHost)) {
      return false
    }
    const candidateNames = new Set(candidates.map(extractHostname).filter(Boolean))
    for (const th of trusted) {
      const hn = extractHostname(th)
      if (hn) candidateNames.add(hn)
    }
    if (publicHost) {
      const ph = extractHostname(publicHost)
      if (ph) candidateNames.add(ph)
    }
    if (originName && candidateNames.has(originName)) {
      return false
    }
    return true
  }
  return false
}
