import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Button,
  EmptyState,
  Icon,
  SearchInput,
  Segmented,
  Skeleton,
  StatusDot,
  Tag,
  fmtTime,
  platformFetch,
  useDelayedLoading,
  useToast,
} from '@dsh-web/ui';
import { PBASE } from '../defaults.js';

const ARTIFACT_CATEGORIES = [
  { value: 'all', label: '全部' },
  { value: 'db-drivers', label: '数据库客户端与驱动' },
  { value: 'runtimes', label: '开发运行时与安装包' },
  { value: 'cli-tools', label: '命令行与编辑器插件' },
  { value: 'fonts-docs', label: '字体与办公组件' },
];

const CATEGORY_LABEL_MAP = {
  'db-drivers': '数据库客户端与驱动',
  runtimes: '开发运行时与安装包',
  'cli-tools': '命令行与编辑器插件',
  'fonts-docs': '字体与办公组件',
};

function formatBytes(bytes) {
  const n = Number(bytes);
  if (!Number.isFinite(n) || n <= 0) return '';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  return `${(n / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

async function copyTextToClipboard(text) {
  const value = String(text || '');
  if (!value) return false;
  if (typeof navigator !== 'undefined' && navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
    try {
      await navigator.clipboard.writeText(value);
      return true;
    } catch {
      // fallback to textarea copy for plain HTTP intranet origins
    }
  }
  if (typeof document === 'undefined') return false;
  const area = document.createElement('textarea');
  area.value = value;
  area.setAttribute('readonly', 'readonly');
  area.style.position = 'fixed';
  area.style.top = '-9999px';
  area.style.opacity = '0';
  document.body.appendChild(area);
  area.select();
  let ok = false;
  try {
    ok = document.execCommand('copy');
  } catch {
    ok = false;
  }
  document.body.removeChild(area);
  return ok;
}

function getBrowserLocationInfo() {
  const loc = typeof window !== 'undefined' && window.location ? window.location : null;
  const origin = loc && loc.origin && loc.origin !== 'null' ? String(loc.origin).replace(/\/+$/, '') : '';
  const hostname = (loc && loc.hostname) || 'localhost';
  const isHttp = Boolean(loc && loc.protocol === 'http:');
  return { origin, hostname, isHttp };
}

function resolveArtifactUrls(item, origin) {
  const raw = String((item && item.download_url) || '').trim();
  const fallbackPath = `/artifacts/${encodeURIComponent(item?.category || '')}/${encodeURIComponent(item?.filename || '')}`;
  if (/^https?:\/\//i.test(raw)) {
    return { href: raw, fullUrl: raw };
  }
  const relPath = raw.startsWith('/') ? raw : fallbackPath;
  return {
    href: relPath,
    fullUrl: origin ? `${origin}${relPath}` : relPath,
  };
}

export function IntranetMirrorsPanel() {
  const toast = useToast();

  const [subTab, setSubTab] = useState('pypi'); // 'pypi' | 'npm' | 'artifacts'
  const [artifactCat, setArtifactCat] = useState('all');
  const [keyword, setKeyword] = useState('');

  const [pypiData, setPypiData] = useState({ public_index_url: '', stats: {}, projects: [] });
  const [npmData, setNpmData] = useState({ public_registry_url: '', stats: {}, packages: [] });
  const [artData, setArtData] = useState({ public_base_url: '', categories: [], stats: {}, items: [] });

  const [loading, setLoading] = useState(true);
  const [errors, setErrors] = useState({ pypi: '', npm: '', artifacts: '' });
  const showSkel = useDelayedLoading(loading, 240);

  const loadMirrors = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    const nextErr = { pypi: '', npm: '', artifacts: '' };
    const [pypiRes, npmRes, artRes] = await Promise.all([
      platformFetch(PBASE, '/api/pypi/packages').catch((err) => {
        nextErr.pypi = err?.message || '读取 Python 离线源列表失败';
        return null;
      }),
      platformFetch(PBASE, '/api/mirrors/npm').catch((err) => {
        nextErr.npm = err?.message || '读取 Node (npm) 离线源列表失败';
        return null;
      }),
      platformFetch(PBASE, '/api/mirrors/artifacts').catch((err) => {
        nextErr.artifacts = err?.message || '读取驱动与离线工具包列表失败';
        return null;
      }),
    ]);

    if (pypiRes && typeof pypiRes === 'object') {
      setPypiData({
        public_index_url: pypiRes.public_index_url || '',
        stats: pypiRes.stats || {},
        projects: Array.isArray(pypiRes.projects) ? pypiRes.projects : [],
      });
    }
    if (npmRes && typeof npmRes === 'object') {
      setNpmData({
        public_registry_url: npmRes.public_registry_url || '',
        stats: npmRes.stats || {},
        packages: Array.isArray(npmRes.packages) ? npmRes.packages : [],
      });
    }
    if (artRes && typeof artRes === 'object') {
      setArtData({
        public_base_url: artRes.public_base_url || '',
        categories: Array.isArray(artRes.categories) ? artRes.categories : [],
        stats: artRes.stats || {},
        items: Array.isArray(artRes.items) ? artRes.items : [],
      });
    }
    setErrors(nextErr);
    if (!silent) setLoading(false);
  }, []);

  useEffect(() => {
    void loadMirrors(false);
  }, [loadMirrors]);

  const handleCopy = useCallback(
    async (cmdText) => {
      const ok = await copyTextToClipboard(cmdText);
      if (toast) {
        if (ok) toast('已复制安装命令');
        else toast('浏览器剪贴板受限，请手动选中命令复制', 'danger');
      }
    },
    [toast],
  );

  const { origin, hostname, isHttp } = useMemo(() => getBrowserLocationInfo(), []);
  const pypiIndexUrl = origin ? `${origin}/pypi/simple/` : pypiData.public_index_url || '/pypi/simple/';
  const npmRegistryUrl = origin ? `${origin}/npm/` : npmData.public_registry_url || '/npm/';
  const artifactsBaseUrl = origin ? `${origin}/artifacts/` : artData.public_base_url || '/artifacts/';

  const pypiPersistCmd = useMemo(() => {
    if (isHttp) {
      return `pip config set global.index-url ${pypiIndexUrl}\npip config set global.trusted-host ${hostname}`;
    }
    return `pip config set global.index-url ${pypiIndexUrl}`;
  }, [isHttp, pypiIndexUrl, hostname]);

  const samplePypiPkg = pypiData.projects[0]?.name || '<包名>';
  const pypiSingleCmd = useMemo(() => {
    const trustArg = isHttp ? ` --trusted-host ${hostname}` : '';
    return `pip install ${samplePypiPkg} -i ${pypiIndexUrl}${trustArg}`;
  }, [isHttp, hostname, pypiIndexUrl, samplePypiPkg]);

  const npmConfigCmd = `npm config set registry ${npmRegistryUrl}`;
  const pnpmConfigCmd = `pnpm config set registry ${npmRegistryUrl}`;
  const uiKitInstallCmd = `npm install @dsh-web/ui --registry ${npmRegistryUrl}`;

  const artifactCurlExample = useMemo(() => {
    if (artData.items.length > 0) {
      const { fullUrl } = resolveArtifactUrls(artData.items[0], origin);
      return `curl -fsSLO ${fullUrl}`;
    }
    return `curl -fsSLO ${artifactsBaseUrl}db-drivers/<驱动或工具包文件名>`;
  }, [artData.items, origin, artifactsBaseUrl]);

  const filteredPypi = useMemo(() => {
    const q = keyword.trim().toLowerCase();
    if (!q) return pypiData.projects;
    return pypiData.projects.filter((p) =>
      `${p.name || ''} ${p.summary || ''} ${p.latest_version || ''} ${p.requires_python || ''}`
        .toLowerCase()
        .includes(q),
    );
  }, [pypiData.projects, keyword]);

  const filteredNpm = useMemo(() => {
    const q = keyword.trim().toLowerCase();
    if (!q) return npmData.packages;
    return npmData.packages.filter((p) =>
      `${p.name || ''} ${p.description || ''} ${p.latest_version || ''}`.toLowerCase().includes(q),
    );
  }, [npmData.packages, keyword]);

  const artifactCountsByCat = useMemo(() => {
    const counts = { all: artData.items.length };
    for (const c of ARTIFACT_CATEGORIES) {
      if (c.value !== 'all') counts[c.value] = 0;
    }
    for (const it of artData.items) {
      const cat = it.category || '';
      counts[cat] = (counts[cat] || 0) + 1;
    }
    return counts;
  }, [artData.items]);

  const filteredArtifacts = useMemo(() => {
    const q = keyword.trim().toLowerCase();
    return artData.items.filter((it) => {
      if (artifactCat !== 'all' && it.category !== artifactCat) return false;
      if (!q) return true;
      const catLabel = it.category_label || CATEGORY_LABEL_MAP[it.category] || '';
      return `${it.filename || ''} ${it.description || ''} ${it.version || ''} ${catLabel}`
        .toLowerCase()
        .includes(q);
    });
  }, [artData.items, artifactCat, keyword]);

  const activeError = errors[subTab];

  return (
    <div className="q-mirror-panel" data-testid="intranet-mirrors-panel">
      <div className="q-mirror-subbar">
        <Segmented
          value={subTab}
          onChange={setSubTab}
          testId="mirrors-kind-seg"
          items={[
            { value: 'pypi', label: 'Python (pip)', count: pypiData.projects.length, testId: 'mirrors-tab-pypi' },
            { value: 'npm', label: 'Node (npm)', count: npmData.packages.length, testId: 'mirrors-tab-npm' },
            { value: 'artifacts', label: '驱动与工具包', count: artData.items.length, testId: 'mirrors-tab-artifacts' },
          ]}
        />
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <SearchInput
            value={keyword}
            onChange={setKeyword}
            data-testid="mirrors-search-input"
            placeholder={
              subTab === 'pypi'
                ? '搜索 Python 包名或功能说明…'
                : subTab === 'npm'
                  ? '搜索 npm 包名或功能说明…'
                  : '搜索文件名、版本或用途说明…'
            }
            style={{ width: 260 }}
          />
          <Button
            size="sm"
            variant="ghost"
            icon="refresh"
            data-testid="mirrors-refresh-btn"
            onClick={() => loadMirrors(false)}
          >
            刷新
          </Button>
        </div>
      </div>

      {/* 顶部：本机与智能体接入指南卡片 */}
      <section className="q-mirror-guide" data-testid="mirrors-guide-card">
        <div className="q-mirror-guide__head">
          <span className="q-mirror-guide__title">本机与智能体接入指南</span>
          {subTab === 'pypi' ? (
            <StatusDot
              tone="ok"
              className="q-mirror-guide__status"
              label="智能体对话与工坊沙箱已自动绑定本内网源，直接运行 pip install <包名> 即可使用"
            />
          ) : subTab === 'npm' ? (
            <StatusDot
              tone="ok"
              className="q-mirror-guide__status"
              label="含平台青衡 UI 组件库 @dsh-web/ui，可直接安装开发场景插件"
            />
          ) : (
            <StatusDot
              tone="ok"
              className="q-mirror-guide__status"
              label="纯内网托管只读软件库，支持网页一键直链下载与终端 curl -fsSLO 拉取"
            />
          )}
        </div>

        {subTab === 'pypi' ? (
          <div className="q-mirror-cmds">
            <div className="q-mirror-cmd-box" data-testid="mirrors-pypi-config-box">
              <div className="q-mirror-cmd-box__top">
                <span className="q-mirror-cmd-box__label">本机永久配置命令</span>
                <Button
                  size="sm"
                  variant="secondary"
                  icon="copy"
                  data-testid="mirrors-copy-pypi-config"
                  onClick={() => handleCopy(pypiPersistCmd)}
                >
                  复制配置命令
                </Button>
              </div>
              <pre className="q-mirror-cmd-box__code">{pypiPersistCmd}</pre>
            </div>
            <div className="q-mirror-cmd-box" data-testid="mirrors-pypi-once-box">
              <div className="q-mirror-cmd-box__top">
                <span className="q-mirror-cmd-box__label">单次安装示例</span>
                <Button
                  size="sm"
                  variant="secondary"
                  icon="copy"
                  data-testid="mirrors-copy-pypi-once"
                  onClick={() => handleCopy(pypiSingleCmd)}
                >
                  复制安装命令
                </Button>
              </div>
              <pre className="q-mirror-cmd-box__code">{pypiSingleCmd}</pre>
            </div>
          </div>
        ) : subTab === 'npm' ? (
          <>
            <div className="q-mirror-cmds">
              <div className="q-mirror-cmd-box" data-testid="mirrors-npm-config-box">
                <div className="q-mirror-cmd-box__top">
                  <span className="q-mirror-cmd-box__label">npm 本机永久配置命令</span>
                  <Button
                    size="sm"
                    variant="secondary"
                    icon="copy"
                    data-testid="mirrors-copy-npm-config"
                    onClick={() => handleCopy(npmConfigCmd)}
                  >
                    复制配置命令
                  </Button>
                </div>
                <pre className="q-mirror-cmd-box__code">{npmConfigCmd}</pre>
              </div>
              <div className="q-mirror-cmd-box" data-testid="mirrors-pnpm-config-box">
                <div className="q-mirror-cmd-box__top">
                  <span className="q-mirror-cmd-box__label">pnpm 本机永久配置命令</span>
                  <Button
                    size="sm"
                    variant="secondary"
                    icon="copy"
                    data-testid="mirrors-copy-pnpm-config"
                    onClick={() => handleCopy(pnpmConfigCmd)}
                  >
                    复制配置命令
                  </Button>
                </div>
                <pre className="q-mirror-cmd-box__code">{pnpmConfigCmd}</pre>
              </div>
            </div>
            <div className="q-mirror-note">
              <span>
                已同步收录平台青衡设计系统组件包 <code className="q-mirror-note__code">@dsh-web/ui</code>
                ，开发独立业务应用或场景插件时可直接安装复用：
              </span>
              <Button
                size="sm"
                variant="secondary"
                icon="copy"
                data-testid="mirrors-copy-uikit-install"
                onClick={() => handleCopy(uiKitInstallCmd)}
              >
                复制 @dsh-web/ui 安装命令
              </Button>
            </div>
          </>
        ) : (
          <div className="q-mirror-cmd-box" data-testid="mirrors-artifacts-curl-box">
            <div className="q-mirror-cmd-box__top">
              <span className="q-mirror-cmd-box__label">终端与 Dockerfile 免密拉取示例</span>
              <Button
                size="sm"
                variant="secondary"
                icon="copy"
                data-testid="mirrors-copy-artifacts-curl"
                onClick={() => handleCopy(artifactCurlExample)}
              >
                复制安装命令
              </Button>
            </div>
            <pre className="q-mirror-cmd-box__code">{artifactCurlExample}</pre>
          </div>
        )}
      </section>

      {subTab === 'artifacts' ? (
        <div className="q-mirror-catbar">
          <Segmented
            value={artifactCat}
            onChange={setArtifactCat}
            testId="mirrors-artifact-cat-seg"
            items={ARTIFACT_CATEGORIES.map((c) => ({
              value: c.value,
              label: c.label,
              count: artifactCountsByCat[c.value] ?? 0,
              testId: `mirrors-cat-${c.value}`,
            }))}
          />
        </div>
      ) : null}

      {/* 下方实时检索列表 */}
      {activeError ? (
        <EmptyState
          icon="alert"
          title="加载内网软件源清单失败"
          desc={activeError}
          action={
            <Button size="sm" onClick={() => loadMirrors(false)}>
              重试
            </Button>
          }
        />
      ) : loading && showSkel ? (
        <div className="q-mirror-list" aria-hidden="true">
          {Array.from({ length: 5 }).map((_, idx) => (
            <div key={idx} className="q-mirror-row">
              <div style={{ flex: 1, display: 'grid', gap: 8 }}>
                <Skeleton width="32%" height={15} />
                <Skeleton width="68%" height={12} />
              </div>
              <Skeleton width={116} height={30} />
            </div>
          ))}
        </div>
      ) : subTab === 'pypi' ? (
        filteredPypi.length === 0 ? (
          <EmptyState
            icon="inbox"
            title={keyword.trim() ? '未找到匹配的 Python 软件包' : '暂无已收录的 Python 软件包'}
            desc={
              keyword.trim()
                ? '请尝试更换包名或关键词，或联系平台管理员在运营管理台上传所需离线轮子包。'
                : '管理员可在「运营管理台 → 应用与能力中心 → 内网软件源」上传 .whl 或 .tar.gz 离线包供全员复用。'
            }
          />
        ) : (
          <div className="q-mirror-list" data-testid="mirrors-pypi-list">
            {filteredPypi.map((proj) => {
              const ver = proj.latest_version || proj.version || '';
              const sizeStr = formatBytes(proj.total_bytes ?? proj.size);
              const fileCount = proj.file_count ?? (Array.isArray(proj.files) ? proj.files.length : 0);
              const trustFlag = isHttp ? ` --trusted-host ${hostname}` : '';
              const installCmd = `pip install ${proj.name} -i ${pypiIndexUrl}${trustFlag}`;
              return (
                <div
                  key={proj.name}
                  className="q-mirror-row"
                  data-testid={`mirror-pypi-row-${proj.name}`}
                >
                  <div className="q-mirror-row__main">
                    <div className="q-mirror-row__head">
                      <span className="q-mirror-row__name">{proj.name}</span>
                      {ver ? <Tag>v{ver}</Tag> : null}
                      {proj.requires_python ? <Tag>Python {proj.requires_python}</Tag> : null}
                    </div>
                    <div className="q-mirror-row__desc">
                      {proj.summary || proj.description || '平台托管离线 Python 依赖库'}
                    </div>
                    <div className="q-mirror-row__meta">
                      {sizeStr ? <span>体积：{sizeStr}</span> : null}
                      {fileCount > 0 ? <span>发行文件：{fileCount} 个</span> : null}
                      {proj.updated_at ? <span>更新于 {fmtTime(proj.updated_at)}</span> : null}
                    </div>
                  </div>
                  <div className="q-mirror-row__actions">
                    <Button
                      size="sm"
                      variant="secondary"
                      icon="copy"
                      data-testid={`mirror-copy-pypi-${proj.name}`}
                      onClick={() => handleCopy(installCmd)}
                    >
                      复制安装命令
                    </Button>
                  </div>
                </div>
              );
            })}
          </div>
        )
      ) : subTab === 'npm' ? (
        filteredNpm.length === 0 ? (
          <EmptyState
            icon="inbox"
            title={keyword.trim() ? '未找到匹配的 Node (npm) 包' : '暂无已收录的 Node (npm) 包'}
            desc={
              keyword.trim()
                ? '请尝试更换包名或关键词，或联系平台管理员在运营管理台上传所需 .tgz 包。'
                : '管理员可在「运营管理台 → 应用与能力中心 → 内网软件源」上传标准 npm .tgz 包供全员安装。'
            }
          />
        ) : (
          <div className="q-mirror-list" data-testid="mirrors-npm-list">
            {filteredNpm.map((pkg) => {
              const ver =
                pkg.latest_version ||
                pkg.version ||
                (Array.isArray(pkg.versions) && pkg.versions.length > 0
                  ? pkg.versions[pkg.versions.length - 1]
                  : '');
              const verCount = Array.isArray(pkg.versions) ? pkg.versions.length : 0;
              const sizeStr = formatBytes(pkg.total_bytes ?? pkg.size);
              const installCmd = `npm install ${pkg.name} --registry ${npmRegistryUrl}`;
              return (
                <div
                  key={pkg.name}
                  className="q-mirror-row"
                  data-testid={`mirror-npm-row-${pkg.name}`}
                >
                  <div className="q-mirror-row__main">
                    <div className="q-mirror-row__head">
                      <span className="q-mirror-row__name">{pkg.name}</span>
                      {ver ? <Tag>v{ver}</Tag> : null}
                      {pkg.name === '@dsh-web/ui' ? (
                        <Tag>青衡 UI 组件库</Tag>
                      ) : pkg.is_system ? (
                        <Tag>平台预置</Tag>
                      ) : null}
                    </div>
                    <div className="q-mirror-row__desc">
                      {pkg.description || '平台内网托管前端与 Node 依赖包'}
                    </div>
                    <div className="q-mirror-row__meta">
                      {verCount > 0 ? <span>共 {verCount} 个版本</span> : null}
                      {sizeStr ? <span>体积：{sizeStr}</span> : null}
                      {pkg.updated_at ? <span>更新于 {fmtTime(pkg.updated_at)}</span> : null}
                    </div>
                  </div>
                  <div className="q-mirror-row__actions">
                    <Button
                      size="sm"
                      variant="secondary"
                      icon="copy"
                      data-testid={`mirror-copy-npm-${pkg.name}`}
                      onClick={() => handleCopy(installCmd)}
                    >
                      复制安装命令
                    </Button>
                  </div>
                </div>
              );
            })}
          </div>
        )
      ) : filteredArtifacts.length === 0 ? (
        <EmptyState
          icon="inbox"
          title={
            keyword.trim() || artifactCat !== 'all'
              ? '当前筛选条件下暂无匹配工具包'
              : '暂未收录离线驱动与工具包'
          }
          desc="管理员可在「运营管理台 → 应用与能力中心 → 内网软件源」上传数据库客户端驱动（如达梦 DM8）、开发运行时、编辑器插件与办公字体供全员直链下载。"
        />
      ) : (
        <div className="q-mirror-list" data-testid="mirrors-artifacts-list">
          {filteredArtifacts.map((item) => {
            const catLabel = item.category_label || CATEGORY_LABEL_MAP[item.category] || item.category || '通用工具';
            const sizeStr = formatBytes(item.size ?? item.total_bytes);
            const { href, fullUrl } = resolveArtifactUrls(item, origin);
            const curlCmd = `curl -fsSLO ${fullUrl}`;
            const rowKey = `${item.category}-${item.filename}`;
            return (
              <div
                key={rowKey}
                className="q-mirror-row"
                data-testid={`mirror-artifact-row-${rowKey}`}
              >
                <div className="q-mirror-row__main">
                  <div className="q-mirror-row__head">
                    <span className="q-mirror-row__name">{item.filename}</span>
                    <Tag>{catLabel}</Tag>
                    {item.version ? <Tag>v{item.version}</Tag> : null}
                  </div>
                  {item.description ? (
                    <div className="q-mirror-row__desc">{item.description}</div>
                  ) : null}
                  <div className="q-mirror-row__meta">
                    {sizeStr ? <span>体积：{sizeStr}</span> : null}
                    {item.sha256 ? (
                      <span title={`SHA256: ${item.sha256}`} style={{ fontFamily: 'var(--q-font-mono)' }}>
                        SHA256: {String(item.sha256).slice(0, 12)}…
                      </span>
                    ) : null}
                    {item.updated_at ? <span>更新于 {fmtTime(item.updated_at)}</span> : null}
                  </div>
                </div>
                <div className="q-mirror-row__actions">
                  <a
                    href={href}
                    download={item.filename}
                    className="q-btn q-btn--secondary q-btn--sm"
                    data-testid={`mirror-download-${rowKey}`}
                    style={{ textDecoration: 'none' }}
                  >
                    <Icon name="download" size={14} />
                    <span>下载</span>
                  </a>
                  <Button
                    size="sm"
                    variant="secondary"
                    icon="copy"
                    data-testid={`mirror-copy-artifact-${rowKey}`}
                    onClick={() => handleCopy(curlCmd)}
                  >
                    复制链接
                  </Button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
