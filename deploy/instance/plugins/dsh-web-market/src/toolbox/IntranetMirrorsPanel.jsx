import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Button,
  Drawer,
  EmptyState,
  Field,
  Icon,
  InlineNotice,
  Input,
  SearchInput,
  Segmented,
  Skeleton,
  StatusDot,
  Switch,
  Tag,
  Textarea,
  copyToClipboard,
  fmtTime,
  formatBytes,
  platformFetch,
  useToast,
} from '@dsh-web/ui';
import { PBASE, resolveProductName } from '../defaults.js';

const PYPI_CATEGORIES = [
  { value: 'all', label: '全部' },
  { value: 'data', label: '数据分析与表格' },
  { value: 'office', label: '文档与办公处理' },
  { value: 'web', label: 'Web 与接口开发' },
  { value: 'db', label: '数据库与存储' },
  { value: 'parse', label: '网络爬虫与解析' },
  { value: 'deps', label: '基础依赖库' },
];

const PYPI_CATEGORY_LABEL = {
  data: '数据分析与表格',
  office: '文档与办公处理',
  web: 'Web 与接口开发',
  db: '数据库与存储',
  parse: '网络爬虫与解析',
  deps: '基础依赖库',
};

const NPM_CATEGORIES_BASE = [
  { value: 'all', label: '全部' },
  { value: 'ui', label: 'UI 组件与图标' },
  { value: 'viz', label: '图表与可视化' },
  { value: 'office', label: '文档与表格' },
  { value: 'utils', label: '网络与工具函数' },
  { value: 'build', label: '构建与工程化' },
];

const NPM_CATEGORY_LABEL = {
  ui: 'UI 组件与图标',
  viz: '图表与可视化',
  office: '文档与表格',
  utils: '网络与工具函数',
  build: '构建与工程化',
  deps: '底层依赖库',
};

const ARTIFACT_CATEGORIES = [
  { value: 'all', label: '全部' },
  { value: 'db-drivers', label: '数据库客户端与驱动' },
  { value: 'runtimes', label: '开发运行时与安装包' },
  { value: 'cli-tools', label: '命令行与编辑器插件' },
  { value: 'fonts-docs', label: '字体与办公组件' },
];

const ARTIFACT_CATEGORY_LABEL = {
  'db-drivers': '数据库客户端与驱动',
  runtimes: '开发运行时与安装包',
  'cli-tools': '命令行与编辑器插件',
  'fonts-docs': '字体与办公组件',
};

const ECOSYSTEM_LABEL = {
  pypi: 'Python (pip)',
  npm: 'Node (npm)',
  artifacts: '驱动与工具包',
};

function triggerTextDownload(filename, content, mimeType = 'text/plain;charset=utf-8') {
  if (typeof document === 'undefined' || typeof Blob === 'undefined') return;
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.style.display = 'none';
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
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

function resolvePkgDownloadHref(rawUrl) {
  const val = String(rawUrl || '').trim();
  if (!val) return '';
  if (/^https?:\/\//i.test(val) || val.startsWith('/')) return val;
  return `/${val}`;
}

export function IntranetMirrorsPanel() {
  const toast = useToast();

  const [subTab, setSubTab] = useState('pypi'); // 'pypi' | 'npm' | 'artifacts'
  const [guideOpen, setGuideOpen] = useState(false);
  const [guideMode, setGuideMode] = useState('terminal'); // 'terminal' | 'sandbox' | 'direct'
  const [osMode, setOsMode] = useState('unix'); // 'unix' | 'win'

  const [pypiCat, setPypiCat] = useState('all');
  const [npmCat, setNpmCat] = useState('all');
  const [artifactCat, setArtifactCat] = useState('all');
  const [showDeps, setShowDeps] = useState(false);
  const depsFoldResolved = useRef(false);
  const [keyword, setKeyword] = useState('');

  const [selectedPypi, setSelectedPypi] = useState([]);
  const [selectedNpm, setSelectedNpm] = useState([]);
  const [copiedKey, setCopiedKey] = useState('');
  const copiedTimerRef = useRef(null);

  const [pypiData, setPypiData] = useState({
    public_index_url: '',
    mirror_public_origin: '',
    stats: {},
    projects: [],
  });
  const [npmData, setNpmData] = useState({
    public_registry_url: '',
    mirror_public_origin: '',
    stats: {},
    packages: [],
  });
  const [artData, setArtData] = useState({
    public_base_url: '',
    mirror_public_origin: '',
    categories: [],
    stats: {},
    items: [],
  });

  const [loading, setLoading] = useState(true);
  const [errors, setErrors] = useState({ pypi: '', npm: '', artifacts: '' });

  // 缺包需求申请抽屉状态
  const [reqDrawerOpen, setReqDrawerOpen] = useState(false);
  const [myRequests, setMyRequests] = useState([]);
  const [myPendingCount, setMyPendingCount] = useState(0);
  const [reqEco, setReqEco] = useState('pypi');
  const [reqPkgName, setReqPkgName] = useState('');
  const [reqVerHint, setReqVerHint] = useState('');
  const [reqReason, setReqReason] = useState('');
  const [reqSubmitting, setReqSubmitting] = useState(false);

  const loadMyRequests = useCallback(async () => {
    try {
      const res = await platformFetch(PBASE, '/api/mirrors/requests');
      if (res && typeof res === 'object') {
        setMyRequests(Array.isArray(res.requests) ? res.requests : []);
        setMyPendingCount(Number(res.pending_count || 0));
      }
    } catch {
      // ignore background fetch error
    }
  }, []);

  const loadMirrors = useCallback(
    async (silent = false) => {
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
        loadMyRequests(),
      ]);

      if (pypiRes && typeof pypiRes === 'object') {
        setPypiData({
          public_index_url: pypiRes.public_index_url || '',
          mirror_public_origin: pypiRes.mirror_public_origin || '',
          stats: pypiRes.stats || {},
          projects: Array.isArray(pypiRes.projects) ? pypiRes.projects : [],
        });
      }
      if (npmRes && typeof npmRes === 'object') {
        setNpmData({
          public_registry_url: npmRes.public_registry_url || '',
          mirror_public_origin: npmRes.mirror_public_origin || '',
          stats: npmRes.stats || {},
          packages: Array.isArray(npmRes.packages) ? npmRes.packages : [],
        });
      }
      if (artRes && typeof artRes === 'object') {
        setArtData({
          public_base_url: artRes.public_base_url || '',
          mirror_public_origin: artRes.mirror_public_origin || '',
          categories: Array.isArray(artRes.categories) ? artRes.categories : [],
          stats: artRes.stats || {},
          items: Array.isArray(artRes.items) ? artRes.items : [],
        });
      }
      setErrors(nextErr);
      if (!depsFoldResolved.current && (pypiRes || npmRes)) {
        const projects = pypiRes && Array.isArray(pypiRes.projects) ? pypiRes.projects : [];
        const packages = npmRes && Array.isArray(npmRes.packages) ? npmRes.packages : [];
        const loadedButUnfeatured =
          (projects.length > 0 && projects.every((p) => p && p.featured === false)) ||
          (packages.length > 0 && packages.every((p) => p && p.featured === false));
        if (loadedButUnfeatured) setShowDeps(true);
        depsFoldResolved.current = true;
      }
      if (!silent) setLoading(false);
    },
    [loadMyRequests],
  );

  useEffect(() => {
    void loadMirrors(false);
    return () => {
      if (copiedTimerRef.current) clearTimeout(copiedTimerRef.current);
    };
  }, [loadMirrors]);

  const handleCopy = useCallback(
    async (cmdText, keyId = 'cmd') => {
      const ok = await copyToClipboard(cmdText);
      if (ok) {
        setCopiedKey(keyId);
        if (copiedTimerRef.current) clearTimeout(copiedTimerRef.current);
        copiedTimerRef.current = setTimeout(() => {
          setCopiedKey((prev) => (prev === keyId ? '' : prev));
        }, 1800);
        if (toast) toast('已复制到剪贴板');
      } else if (toast) {
        toast('浏览器剪贴板受限，请手动选中命令复制', 'danger');
      }
    },
    [toast],
  );

  const openRequestDrawer = useCallback(
    (prefillPkg = '') => {
      setReqEco(subTab === 'npm' ? 'npm' : subTab === 'artifacts' ? 'artifacts' : 'pypi');
      if (prefillPkg) setReqPkgName(prefillPkg);
      setReqDrawerOpen(true);
      void loadMyRequests();
    },
    [subTab, loadMyRequests],
  );

  const handleSubmitRequest = useCallback(
    async (e) => {
      if (e && e.preventDefault) e.preventDefault();
      const pkg = reqPkgName.trim();
      const reason = reqReason.trim();
      if (!pkg) {
        if (toast) toast('请填写需要补充的软件包或驱动名称', 'danger');
        return;
      }
      if (reason.length < 2) {
        if (toast) toast('请简要说明业务场景与用途（至少 2 个字）', 'danger');
        return;
      }
      setReqSubmitting(true);
      try {
        await platformFetch(PBASE, '/api/mirrors/requests', {
          method: 'POST',
          body: {
            ecosystem: reqEco,
            pkg_name: pkg,
            version_hint: reqVerHint.trim(),
            reason,
          },
        });
        setReqPkgName('');
        setReqVerHint('');
        setReqReason('');
        await loadMyRequests();
        if (toast) toast('已提交补包需求，管理员审核入库后将更新进度');
      } catch (err) {
        if (toast) toast(err?.message || '提交补包申请失败', 'danger');
      } finally {
        setReqSubmitting(false);
      }
    },
    [reqEco, reqPkgName, reqVerHint, reqReason, loadMyRequests, toast],
  );

  const { origin, hostname, isHttp } = useMemo(() => getBrowserLocationInfo(), []);
  const mirrorOverride = useMemo(
    () =>
      String(
        pypiData.mirror_public_origin ||
          npmData.mirror_public_origin ||
          artData.mirror_public_origin ||
          '',
      )
        .trim()
        .replace(/\/+$/, ''),
    [pypiData.mirror_public_origin, npmData.mirror_public_origin, artData.mirror_public_origin],
  );
  const effectiveOrigin = mirrorOverride || origin;
  const { effectiveHostname, effectiveIsHttp } = useMemo(() => {
    if (mirrorOverride) {
      try {
        const u = new URL(mirrorOverride);
        return {
          effectiveHostname: u.hostname || hostname,
          effectiveIsHttp: u.protocol === 'http:',
        };
      } catch {
        // ignore malformed override URL
      }
    }
    return { effectiveHostname: hostname, effectiveIsHttp: isHttp };
  }, [mirrorOverride, hostname, isHttp]);

  const pypiIndexUrl = effectiveOrigin
    ? `${effectiveOrigin}/pypi/simple/`
    : pypiData.public_index_url || '/pypi/simple/';
  const npmRegistryUrl = effectiveOrigin
    ? `${effectiveOrigin}/npm/`
    : npmData.public_registry_url || '/npm/';
  const artifactsBaseUrl = effectiveOrigin
    ? `${effectiveOrigin}/artifacts/`
    : artData.public_base_url || '/artifacts/';

  const pypiPersistCmd = useMemo(() => {
    if (osMode === 'win') {
      if (effectiveIsHttp) {
        return `pip config set global.index-url "${pypiIndexUrl}"\npip config set global.trusted-host "${effectiveHostname}"`;
      }
      return `pip config set global.index-url "${pypiIndexUrl}"`;
    }
    if (effectiveIsHttp) {
      return `pip config set global.index-url ${pypiIndexUrl}\npip config set global.trusted-host ${effectiveHostname}`;
    }
    return `pip config set global.index-url ${pypiIndexUrl}`;
  }, [osMode, effectiveIsHttp, pypiIndexUrl, effectiveHostname]);

  const samplePypiPkg = useMemo(() => {
    const firstFeatured = pypiData.projects.find((p) => p.featured !== false);
    return firstFeatured?.name || pypiData.projects[0]?.name || 'pandas';
  }, [pypiData.projects]);

  const pypiSingleCmd = useMemo(() => {
    const trustArg = effectiveIsHttp ? ` --trusted-host ${effectiveHostname}` : '';
    if (osMode === 'win') {
      return `pip install ${samplePypiPkg} -i "${pypiIndexUrl}"${trustArg}`;
    }
    return `pip install ${samplePypiPkg} -i ${pypiIndexUrl}${trustArg}`;
  }, [osMode, effectiveIsHttp, effectiveHostname, pypiIndexUrl, samplePypiPkg]);

  const npmConfigCmd = `npm config set registry ${npmRegistryUrl}\npnpm config set registry ${npmRegistryUrl}`;
  const uiKitInstallCmd = `npm install @dsh-web/ui --registry ${npmRegistryUrl}`;

  const artifactTerminalCmd = useMemo(() => {
    if (artData.items.length > 0) {
      const { fullUrl } = resolveArtifactUrls(artData.items[0], effectiveOrigin);
      if (osMode === 'win') {
        return `Invoke-WebRequest -Uri "${fullUrl}" -OutFile "${artData.items[0].filename}"`;
      }
      return `curl -fsSLO ${fullUrl}`;
    }
    if (osMode === 'win') {
      return `Invoke-WebRequest -Uri "${artifactsBaseUrl}db-drivers/<文件名>" -OutFile "<文件名>"`;
    }
    return `curl -fsSLO ${artifactsBaseUrl}db-drivers/<驱动或工具包文件名>`;
  }, [artData.items, effectiveOrigin, artifactsBaseUrl, osMode]);

  // 计算推荐主包与底层依赖数量及分类计数
  const pypiDepCount = useMemo(
    () => pypiData.projects.filter((p) => p.featured === false).length,
    [pypiData.projects],
  );
  const npmDepCount = useMemo(
    () => npmData.packages.filter((p) => p.featured === false).length,
    [npmData.packages],
  );

  const hasKeyword = keyword.trim().length > 0;

  const pypiCountsByCat = useMemo(() => {
    const basePool =
      showDeps || hasKeyword
        ? pypiData.projects
        : pypiData.projects.filter((p) => p.featured !== false);
    const counts = { all: basePool.length };
    for (const c of PYPI_CATEGORIES) {
      if (c.value !== 'all') counts[c.value] = 0;
    }
    for (const p of basePool) {
      const cat = p.category || 'deps';
      counts[cat] = (counts[cat] || 0) + 1;
    }
    return counts;
  }, [pypiData.projects, showDeps, hasKeyword]);

  const npmCategoryItems = useMemo(() => {
    if (showDeps || hasKeyword || npmCat === 'deps') {
      return [...NPM_CATEGORIES_BASE, { value: 'deps', label: '底层依赖库' }];
    }
    return NPM_CATEGORIES_BASE;
  }, [showDeps, hasKeyword, npmCat]);

  const npmCountsByCat = useMemo(() => {
    const basePool =
      showDeps || hasKeyword
        ? npmData.packages
        : npmData.packages.filter((p) => p.featured !== false);
    const counts = { all: basePool.length, deps: 0 };
    for (const c of NPM_CATEGORIES_BASE) {
      if (c.value !== 'all') counts[c.value] = 0;
    }
    for (const p of basePool) {
      const cat = p.category || 'deps';
      counts[cat] = (counts[cat] || 0) + 1;
    }
    return counts;
  }, [npmData.packages, showDeps, hasKeyword]);

  const filteredPypiResult = useMemo(() => {
    const q = keyword.trim().toLowerCase();
    let matchedDeps = 0;
    const rows = pypiData.projects.filter((p) => {
      const isDep = p.featured === false;
      if (!showDeps && !q && isDep) return false;
      const cat = p.category || 'deps';
      if (pypiCat !== 'all' && cat !== pypiCat) return false;
      if (q) {
        const hay = `${p.name || ''} ${p.normalized_name || ''} ${p.summary_zh || ''} ${p.summary || ''} ${p.raw_summary || ''} ${p.latest_version || ''} ${p.category_label || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      if (isDep) matchedDeps += 1;
      return true;
    });
    return { rows, matchedDeps };
  }, [pypiData.projects, keyword, showDeps, pypiCat]);

  const filteredNpmResult = useMemo(() => {
    const q = keyword.trim().toLowerCase();
    let matchedDeps = 0;
    const rows = npmData.packages.filter((p) => {
      const isDep = p.featured === false;
      if (!showDeps && !q && isDep) return false;
      const cat = p.category || 'deps';
      if (npmCat !== 'all' && cat !== npmCat) return false;
      if (q) {
        const hay = `${p.name || ''} ${p.summary_zh || ''} ${p.description || ''} ${p.raw_description || ''} ${p.latest_version || ''} ${p.category_label || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      if (isDep) matchedDeps += 1;
      return true;
    });
    return { rows, matchedDeps };
  }, [npmData.packages, keyword, showDeps, npmCat]);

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
      const catLabel = it.category_label || ARTIFACT_CATEGORY_LABEL[it.category] || '';
      return `${it.filename || ''} ${it.description || ''} ${it.version || ''} ${catLabel}`
        .toLowerCase()
        .includes(q);
    });
  }, [artData.items, artifactCat, keyword]);

  // 购物车勾选逻辑
  const selectedPypiSet = useMemo(() => new Set(selectedPypi), [selectedPypi]);
  const selectedNpmSet = useMemo(() => new Set(selectedNpm), [selectedNpm]);

  const toggleSelectPypi = useCallback((pkgName) => {
    setSelectedPypi((prev) =>
      prev.includes(pkgName) ? prev.filter((x) => x !== pkgName) : [...prev, pkgName],
    );
  }, []);

  const toggleSelectNpm = useCallback((pkgName) => {
    setSelectedNpm((prev) =>
      prev.includes(pkgName) ? prev.filter((x) => x !== pkgName) : [...prev, pkgName],
    );
  }, []);

  const activeSelectedList = subTab === 'pypi' ? selectedPypi : subTab === 'npm' ? selectedNpm : [];

  const batchInstallCmd = useMemo(() => {
    if (subTab === 'pypi' && selectedPypi.length > 0) {
      const trustFlag = effectiveIsHttp ? ` --trusted-host ${effectiveHostname}` : '';
      return `pip install ${selectedPypi.join(' ')} -i ${pypiIndexUrl}${trustFlag}`;
    }
    if (subTab === 'npm' && selectedNpm.length > 0) {
      return `npm install ${selectedNpm.join(' ')} --registry ${npmRegistryUrl}`;
    }
    return '';
  }, [subTab, selectedPypi, selectedNpm, effectiveIsHttp, effectiveHostname, pypiIndexUrl, npmRegistryUrl]);

  const batchSnippetPayload = useMemo(() => {
    const productName = resolveProductName();
    if (subTab === 'pypi' && selectedPypi.length > 0) {
      const byName = new Map(pypiData.projects.map((p) => [p.name, p]));
      const lines = [
        `# ${productName}内网 Python 软件源依赖清单`,
        `--index-url ${pypiIndexUrl}`,
        ...(effectiveIsHttp ? [`--trusted-host ${effectiveHostname}`] : []),
        '',
        ...selectedPypi.map((name) => {
          const ver = byName.get(name)?.latest_version;
          return ver ? `${name}>=${ver}` : name;
        }),
        '',
      ];
      return {
        filename: 'requirements.txt',
        content: lines.join('\n'),
        mimeType: 'text/plain;charset=utf-8',
        exportToast: '已导出 requirements.txt',
      };
    }
    if (subTab === 'npm' && selectedNpm.length > 0) {
      const byName = new Map(npmData.packages.map((p) => [p.name, p]));
      const deps = {};
      for (const name of selectedNpm) {
        const ver = byName.get(name)?.latest_version;
        deps[name] = ver ? `^${ver}` : '*';
      }
      return {
        filename: 'package.dependencies.json',
        content: `${JSON.stringify({ dependencies: deps }, null, 2)}\n`,
        mimeType: 'application/json;charset=utf-8',
        exportToast: '已导出 package.json 依赖片段',
      };
    }
    return null;
  }, [
    subTab,
    selectedPypi,
    selectedNpm,
    pypiData.projects,
    npmData.packages,
    pypiIndexUrl,
    effectiveIsHttp,
    effectiveHostname,
  ]);

  const handleBatchExport = useCallback(() => {
    if (!batchSnippetPayload) return;
    triggerTextDownload(
      batchSnippetPayload.filename,
      batchSnippetPayload.content,
      batchSnippetPayload.mimeType,
    );
    if (toast) toast(batchSnippetPayload.exportToast);
  }, [batchSnippetPayload, toast]);

  const activeError = errors[subTab];
  const filteredPypi = filteredPypiResult.rows;
  const filteredNpm = filteredNpmResult.rows;
  const penetratedDepCount =
    !showDeps && hasKeyword
      ? subTab === 'pypi'
        ? filteredPypiResult.matchedDeps
        : subTab === 'npm'
          ? filteredNpmResult.matchedDeps
          : 0
      : 0;

  return (
    <div className="q-mirror-panel" data-testid="intranet-mirrors-panel">
      <div className="q-mirror-subbar">
        <Segmented
          value={subTab}
          onChange={setSubTab}
          testId="mirrors-kind-seg"
          items={[
            {
              value: 'pypi',
              label: 'Python (pip)',
              count: loading ? null : pypiData.projects.length,
              testId: 'mirrors-tab-pypi',
            },
            {
              value: 'npm',
              label: 'Node (npm)',
              count: loading ? null : npmData.packages.length,
              testId: 'mirrors-tab-npm',
            },
            {
              value: 'artifacts',
              label: '驱动与工具包',
              count: loading ? null : artData.items.length,
              testId: 'mirrors-tab-artifacts',
            },
          ]}
        />
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <SearchInput
            value={keyword}
            onChange={setKeyword}
            data-testid="mirrors-search-input"
            placeholder={
              subTab === 'pypi'
                ? '搜索 Python 包名或中文用途（自动检索底层包）…'
                : subTab === 'npm'
                  ? '搜索 npm 包名或中文用途（自动检索底层包）…'
                  : '搜索驱动文件名、版本或用途说明…'
            }
            style={{ width: 280 }}
          />
          <Button
            size="sm"
            variant={guideOpen ? 'secondary' : 'ghost'}
            icon="book"
            data-testid="mirrors-guide-toggle-btn"
            aria-expanded={guideOpen ? 'true' : 'false'}
            onClick={() => setGuideOpen((v) => !v)}
          >
            接入说明
          </Button>
          <Button
            size="sm"
            variant="ghost"
            icon="refresh"
            data-testid="mirrors-refresh-btn"
            onClick={() => loadMirrors(false)}
          >
            刷新
          </Button>
          <Button
            size="sm"
            variant="primary"
            icon="plus"
            data-testid="mirrors-request-btn"
            onClick={() => openRequestDrawer('')}
          >
            {myPendingCount > 0 ? `申请补充新包 (${myPendingCount})` : '申请补充新包'}
          </Button>
        </div>
      </div>

      {/* 默认收折的渐进披露「接入说明」卡片（点击顶栏「接入说明」按需展开） */}
      {guideOpen ? (
        <section className="q-mirror-guide" data-testid="mirrors-guide-card">
          <div className="q-mirror-guide__head">
            <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
              <span className="q-mirror-guide__title">接入说明</span>
              <Segmented
                value={guideMode}
                onChange={setGuideMode}
                testId="mirrors-guide-mode-seg"
                items={[
                  { value: 'terminal', label: '本机终端配源', testId: 'mirrors-guide-terminal' },
                  { value: 'sandbox', label: '平台对话与工坊直用', testId: 'mirrors-guide-sandbox' },
                  { value: 'direct', label: '离线文件直链说明', testId: 'mirrors-guide-direct' },
                ]}
              />
              {effectiveOrigin ? (
                <Tag>
                  {mirrorOverride
                    ? `固定源地址 · ${effectiveOrigin}`
                    : `当前源地址 · ${effectiveOrigin}`}
                </Tag>
              ) : null}
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              {guideMode === 'terminal' ? (
                <Segmented
                  value={osMode}
                  onChange={setOsMode}
                  testId="mirrors-os-seg"
                  items={[
                    { value: 'unix', label: 'macOS / Linux', testId: 'mirrors-os-unix' },
                    { value: 'win', label: 'Windows PowerShell', testId: 'mirrors-os-win' },
                  ]}
                />
              ) : null}
              <Button
                size="sm"
                variant="ghost"
                icon="chevronUp"
                data-testid="mirrors-guide-collapse-btn"
                onClick={() => setGuideOpen(false)}
              >
                收起
              </Button>
            </div>
          </div>

        {guideMode === 'terminal' ? (
          subTab === 'pypi' ? (
            <div className="q-mirror-cmds">
              <div className="q-mirror-cmd-box" data-testid="mirrors-pypi-config-box">
                <div className="q-mirror-cmd-box__top">
                  <span className="q-mirror-cmd-box__label">
                    本机永久配源（{osMode === 'win' ? 'Windows PowerShell' : 'macOS / Linux'}）
                  </span>
                  <Button
                    size="sm"
                    variant="secondary"
                    icon={copiedKey === 'pypi-config' ? 'check' : 'copy'}
                    data-testid="mirrors-copy-pypi-config"
                    onClick={() => handleCopy(pypiPersistCmd, 'pypi-config')}
                  >
                    {copiedKey === 'pypi-config' ? '已复制' : '复制一键配源命令'}
                  </Button>
                </div>
                <pre className="q-mirror-cmd-box__code">{pypiPersistCmd}</pre>
              </div>
              <div className="q-mirror-cmd-box" data-testid="mirrors-pypi-once-box">
                <div className="q-mirror-cmd-box__top">
                  <span className="q-mirror-cmd-box__label">单次指定源安装示例</span>
                  <Button
                    size="sm"
                    variant="secondary"
                    icon={copiedKey === 'pypi-once' ? 'check' : 'copy'}
                    data-testid="mirrors-copy-pypi-once"
                    onClick={() => handleCopy(pypiSingleCmd, 'pypi-once')}
                  >
                    {copiedKey === 'pypi-once' ? '已复制' : '复制安装命令'}
                  </Button>
                </div>
                <pre className="q-mirror-cmd-box__code">{pypiSingleCmd}</pre>
              </div>
            </div>
          ) : subTab === 'npm' ? (
            <div className="q-mirror-cmds">
              <div className="q-mirror-cmd-box" data-testid="mirrors-npm-config-box">
                <div className="q-mirror-cmd-box__top">
                  <span className="q-mirror-cmd-box__label">
                    npm / pnpm 本机永久配源（{osMode === 'win' ? 'Windows PowerShell' : 'macOS / Linux'}）
                  </span>
                  <Button
                    size="sm"
                    variant="secondary"
                    icon={copiedKey === 'npm-config' ? 'check' : 'copy'}
                    data-testid="mirrors-copy-npm-config"
                    onClick={() => handleCopy(npmConfigCmd, 'npm-config')}
                  >
                    {copiedKey === 'npm-config' ? '已复制' : '复制一键配源命令'}
                  </Button>
                </div>
                <pre className="q-mirror-cmd-box__code">{npmConfigCmd}</pre>
              </div>
              <div className="q-mirror-cmd-box" data-testid="mirrors-pnpm-config-box">
                <div className="q-mirror-cmd-box__top">
                  <span className="q-mirror-cmd-box__label">青衡设计系统组件库 @dsh-web/ui 安装示例</span>
                  <Button
                    size="sm"
                    variant="secondary"
                    icon={copiedKey === 'uikit-install' ? 'check' : 'copy'}
                    data-testid="mirrors-copy-uikit-install"
                    onClick={() => handleCopy(uiKitInstallCmd, 'uikit-install')}
                  >
                    {copiedKey === 'uikit-install' ? '已复制' : '复制安装命令'}
                  </Button>
                </div>
                <pre className="q-mirror-cmd-box__code">{uiKitInstallCmd}</pre>
              </div>
            </div>
          ) : (
            <div className="q-mirror-cmd-box" data-testid="mirrors-artifacts-curl-box">
              <div className="q-mirror-cmd-box__top">
                <span className="q-mirror-cmd-box__label">
                  终端免密直链拉取示例（{osMode === 'win' ? 'Windows PowerShell' : 'macOS / Linux'}）
                </span>
                <Button
                  size="sm"
                  variant="secondary"
                  icon={copiedKey === 'artifacts-curl' ? 'check' : 'copy'}
                  data-testid="mirrors-copy-artifacts-curl"
                  onClick={() => handleCopy(artifactTerminalCmd, 'artifacts-curl')}
                >
                  {copiedKey === 'artifacts-curl' ? '已复制' : '复制拉取命令'}
                </Button>
              </div>
              <pre className="q-mirror-cmd-box__code">{artifactTerminalCmd}</pre>
            </div>
          )
        ) : guideMode === 'sandbox' ? (
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 12,
              flexWrap: 'wrap',
              fontSize: 'var(--q-fs-body-sm)',
              color: 'var(--q-text-2)',
              lineHeight: 1.6,
            }}
            data-testid="mirrors-guide-sandbox-body"
          >
            <div>
              <StatusDot
                tone="ok"
                label={
                  subTab === 'pypi'
                    ? '对话工作空间、我的工坊与全栈应用构建已预置绑定内网 pip 源（含 Python 3.11 / 3.12 双版本轮子），无需附带 -i 参数，直接运行 pip install <包名> 即可秒装。'
                    : subTab === 'npm'
                      ? '工作台实例与独立业务应用构建环境已默认指向本内网源，直接执行 npm install <包名> 或 pnpm add <包名> 即可离线解析完整依赖树。'
                      : '在平台应用容器与构建脚本中可直接拉取下方数据库客户端驱动（如达梦 DM8）及命令行工具，全程纯内网零公网依赖。'
                }
              />
            </div>
          </div>
        ) : (
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 12,
              flexWrap: 'wrap',
              fontSize: 'var(--q-fs-body-sm)',
              color: 'var(--q-text-2)',
            }}
            data-testid="mirrors-guide-direct-body"
          >
            <span>
              当前只读软件源同源地址：
              <code
                style={{
                  marginLeft: 6,
                  fontFamily: 'var(--q-font-mono)',
                  fontSize: '12.5px',
                  padding: '2px 6px',
                  borderRadius: 'var(--q-radius-xs)',
                  background: 'var(--q-surface-2)',
                  color: 'var(--q-text-1)',
                }}
              >
                {subTab === 'pypi' ? pypiIndexUrl : subTab === 'npm' ? npmRegistryUrl : artifactsBaseUrl}
              </code>
              （下方每款包均支持直接点击「离线包」下载标准归档文件，导入隔离环境离线安装）
            </span>
            <Button
              size="sm"
              variant="secondary"
              icon={copiedKey === 'source-url' ? 'check' : 'copy'}
              data-testid="mirrors-copy-source-url"
              onClick={() =>
                handleCopy(
                  subTab === 'pypi' ? pypiIndexUrl : subTab === 'npm' ? npmRegistryUrl : artifactsBaseUrl,
                  'source-url',
                )
              }
            >
              {copiedKey === 'source-url' ? '已复制' : '复制源地址'}
            </Button>
          </div>
        )}
        </section>
      ) : null}

      {/* 分类胶囊筛选 + 右上角「显示底层依赖包（N）」开关 */}
      <div className="q-mirror-catbar">
        {subTab === 'pypi' ? (
          <>
            <Segmented
              value={pypiCat}
              onChange={setPypiCat}
              testId="mirrors-pypi-cat-seg"
              items={PYPI_CATEGORIES.map((c) => ({
                value: c.value,
                label: c.label,
                count: loading ? null : (pypiCountsByCat[c.value] ?? 0),
                testId: `mirrors-pypi-cat-${c.value}`,
              }))}
            />
            <label
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: 8,
                fontSize: 'var(--q-fs-body-sm)',
                color: 'var(--q-text-2)',
                cursor: 'pointer',
                userSelect: 'none',
              }}
              data-testid="mirrors-pypi-deps-switch-wrap"
            >
              <Switch
                checked={showDeps}
                onChange={setShowDeps}
                label="显示底层依赖包"
                testId="mirrors-toggle-deps"
              />
              <span>显示底层依赖包（{pypiDepCount}）</span>
            </label>
          </>
        ) : subTab === 'npm' ? (
          <>
            <Segmented
              value={npmCat}
              onChange={setNpmCat}
              testId="mirrors-npm-cat-seg"
              items={npmCategoryItems.map((c) => ({
                value: c.value,
                label: c.label,
                count: loading ? null : (npmCountsByCat[c.value] ?? 0),
                testId: `mirrors-npm-cat-${c.value}`,
              }))}
            />
            <label
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: 8,
                fontSize: 'var(--q-fs-body-sm)',
                color: 'var(--q-text-2)',
                cursor: 'pointer',
                userSelect: 'none',
              }}
              data-testid="mirrors-npm-deps-switch-wrap"
            >
              <Switch
                checked={showDeps}
                onChange={setShowDeps}
                label="显示底层依赖包"
                testId="mirrors-toggle-deps"
              />
              <span>显示底层依赖包（{npmDepCount}）</span>
            </label>
          </>
        ) : (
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
        )}
      </div>

      {/* 关键词自动穿透检索底层依赖提示条 */}
      {penetratedDepCount > 0 ? (
        <InlineNotice
          tone="brand"
          testId="mirrors-search-deps-notice"
          action={
            <Button size="sm" variant="secondary" onClick={() => setShowDeps(true)}>
              保持展开全部依赖
            </Button>
          }
        >
          已自动穿透检索全量软件源，当前结果包含 {penetratedDepCount} 个底层支撑依赖匹配项。
        </InlineNotice>
      ) : null}

      {/* 购物车式多选组合拉取条 */}
      {(subTab === 'pypi' || subTab === 'npm') && activeSelectedList.length > 0 ? (
        <div
          data-testid="mirrors-batch-bar"
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 12,
            flexWrap: 'wrap',
            padding: '10px 14px',
            borderRadius: 'var(--q-r-md)',
            border: '1px solid var(--q-line-strong)',
            background: 'var(--q-brand-subtle)',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', minWidth: 0 }}>
            <span
              style={{
                fontWeight: 600,
                fontSize: 'var(--q-fs-body-sm)',
                color: 'var(--q-brand-text)',
                whiteSpace: 'nowrap',
              }}
              data-testid="mirrors-batch-count"
            >
              已选 {activeSelectedList.length} 个包
            </span>
            {activeSelectedList.slice(0, 6).map((pkgName) => (
              <Tag
                key={pkgName}
                onRemove={() =>
                  subTab === 'pypi' ? toggleSelectPypi(pkgName) : toggleSelectNpm(pkgName)
                }
              >
                {pkgName}
              </Tag>
            ))}
            {activeSelectedList.length > 6 ? (
              <span className="q-subtle">等共 {activeSelectedList.length} 项</span>
            ) : null}
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <Button
              size="sm"
              variant="primary"
              icon={copiedKey === 'batch-cmd' ? 'check' : 'copy'}
              data-testid="mirrors-batch-copy-cmd"
              onClick={() => handleCopy(batchInstallCmd, 'batch-cmd')}
            >
              {copiedKey === 'batch-cmd' ? '已复制' : '复制合并安装命令'}
            </Button>
            {batchSnippetPayload ? (
              <Button
                size="sm"
                variant="secondary"
                icon={copiedKey === 'batch-snippet' ? 'check' : 'copy'}
                data-testid="mirrors-batch-copy-snippet"
                onClick={() => handleCopy(batchSnippetPayload.content, 'batch-snippet')}
              >
                {copiedKey === 'batch-snippet' ? '已复制' : '复制依赖片段'}
              </Button>
            ) : null}
            <Button
              size="sm"
              variant="secondary"
              icon="download"
              data-testid="mirrors-batch-export-btn"
              onClick={handleBatchExport}
            >
              {subTab === 'pypi' ? '下载 requirements.txt' : '下载 package.json 片段'}
            </Button>
            <Button
              size="sm"
              variant="ghost"
              data-testid="mirrors-batch-clear-btn"
              onClick={() => (subTab === 'pypi' ? setSelectedPypi([]) : setSelectedNpm([]))}
            >
              清空
            </Button>
          </div>
        </div>
      ) : null}

      {/* 下方软件包与工具列表 */}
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
      ) : loading ? (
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
            title={hasKeyword ? '未找到匹配的 Python 软件包' : '当前分类暂无推荐主包'}
            desc={
              hasKeyword
                ? '如果内网软件源暂未收录您所需的依赖库，可点击下方按钮提交补包申请，由平台管理员统一审核入库。'
                : pypiDepCount > 0 && !showDeps
                  ? `已收折 ${pypiDepCount} 个底层依赖轮子，您可开启右上角「显示底层依赖包」查看，或申请补充新包。`
                  : '管理员可在「运营管理台 → 基础管控 → 离线软件源与数据备份」上传离线轮子包供全员复用。'
            }
            action={
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', justifyContent: 'center' }}>
                {!hasKeyword && pypiDepCount > 0 && !showDeps ? (
                  <Button size="sm" variant="secondary" onClick={() => setShowDeps(true)}>
                    展开底层依赖包（{pypiDepCount}）
                  </Button>
                ) : null}
                <Button
                  size="sm"
                  variant="primary"
                  icon="plus"
                  onClick={() => openRequestDrawer(keyword.trim())}
                >
                  申请补充新包
                </Button>
              </div>
            }
          />
        ) : (
          <div className="q-mirror-list" data-testid="mirrors-pypi-list">
            {filteredPypi.map((proj) => {
              const ver = proj.latest_version || proj.version || '';
              const sizeStr = formatBytes(proj.total_bytes ?? proj.size, { emptyOnZero: true });
              const fileCount = proj.file_count ?? (Array.isArray(proj.files) ? proj.files.length : 0);
              const trustFlag = effectiveIsHttp ? ` --trusted-host ${effectiveHostname}` : '';
              const installCmd = `pip install ${proj.name} -i ${pypiIndexUrl}${trustFlag}`;
              const catLabel = proj.category_label || PYPI_CATEGORY_LABEL[proj.category] || '基础依赖库';
              const isChecked = selectedPypiSet.has(proj.name);
              const dlHref = resolvePkgDownloadHref(
                proj.latest_download_url || (Array.isArray(proj.files) && proj.files[0]?.download_url) || '',
              );
              const latestFn = (Array.isArray(proj.files) && proj.files[0]?.filename) || '';

              return (
                <div
                  key={proj.name}
                  className="q-mirror-row"
                  data-testid={`mirror-pypi-row-${proj.name}`}
                >
                  <div style={{ display: 'flex', alignItems: 'flex-start', gap: 12, flex: 1, minWidth: 0 }}>
                    <input
                      type="checkbox"
                      checked={isChecked}
                      onChange={() => toggleSelectPypi(proj.name)}
                      aria-label={`选择 ${proj.name}`}
                      data-testid={`mirror-check-pypi-${proj.name}`}
                      style={{
                        width: 16,
                        height: 16,
                        marginTop: 4,
                        accentColor: 'var(--q-brand)',
                        cursor: 'pointer',
                        flexShrink: 0,
                      }}
                    />
                    <div className="q-mirror-row__main">
                      <div className="q-mirror-row__head">
                        <span className="q-mirror-row__name">{proj.name}</span>
                        {ver ? <Tag>v{ver}</Tag> : null}
                        <Tag>{catLabel}</Tag>
                        {proj.featured === false ? <Tag>底层依赖</Tag> : null}
                        {proj.requires_python ? <Tag>Python {proj.requires_python}</Tag> : null}
                      </div>
                      <div className="q-mirror-row__desc">
                        {proj.summary_zh || proj.summary || proj.description || '平台托管离线 Python 依赖库'}
                      </div>
                      <div className="q-mirror-row__meta">
                        {sizeStr ? <span>体积：{sizeStr}</span> : null}
                        {fileCount > 0 ? <span>轮子文件：{fileCount} 个</span> : null}
                        {proj.updated_at ? <span>更新于 {fmtTime(proj.updated_at)}</span> : null}
                      </div>
                    </div>
                  </div>
                  <div className="q-mirror-row__actions">
                    {dlHref ? (
                      <a
                        href={dlHref}
                        download={latestFn || undefined}
                        className="q-btn q-btn--ghost q-btn--sm"
                        data-testid={`mirror-dl-pypi-${proj.name}`}
                        style={{ textDecoration: 'none' }}
                      >
                        <Icon name="download" size={14} />
                        <span>离线包</span>
                      </a>
                    ) : null}
                    <Button
                      size="sm"
                      variant="secondary"
                      icon={copiedKey === `pypi:${proj.name}` ? 'check' : 'copy'}
                      data-testid={`mirror-copy-pypi-${proj.name}`}
                      onClick={() => handleCopy(installCmd, `pypi:${proj.name}`)}
                    >
                      {copiedKey === `pypi:${proj.name}` ? '已复制' : '复制安装命令'}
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
            title={hasKeyword ? '未找到匹配的 Node (npm) 软件包' : '当前分类暂无推荐前端包'}
            desc={
              hasKeyword
                ? '如果内网软件源暂未收录您所需的前端或 Node 开发包，可点击下方按钮提交补包申请（DSH 工作台增强插件请切至「工作台插件」栏目启停）。'
                : npmDepCount > 0 && !showDeps
                  ? `已收折 ${npmDepCount} 个底层支撑子包，您可开启右上角「显示底层依赖包」查看，或申请补充新包。`
                  : '管理员可在「运营管理台 → 基础管控 → 离线软件源与数据备份」上传标准 npm .tgz 包供全员安装。'
            }
            action={
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', justifyContent: 'center' }}>
                {!hasKeyword && npmDepCount > 0 && !showDeps ? (
                  <Button size="sm" variant="secondary" onClick={() => setShowDeps(true)}>
                    展开底层依赖包（{npmDepCount}）
                  </Button>
                ) : null}
                <Button
                  size="sm"
                  variant="primary"
                  icon="plus"
                  onClick={() => openRequestDrawer(keyword.trim())}
                >
                  申请补充新包
                </Button>
              </div>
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
              const sizeStr = formatBytes(pkg.total_bytes ?? pkg.size, { emptyOnZero: true });
              const installCmd = `npm install ${pkg.name} --registry ${npmRegistryUrl}`;
              const catLabel = pkg.category_label || NPM_CATEGORY_LABEL[pkg.category] || '底层依赖库';
              const isChecked = selectedNpmSet.has(pkg.name);
              const dlHref = resolvePkgDownloadHref(pkg.download_url);

              return (
                <div
                  key={pkg.name}
                  className="q-mirror-row"
                  data-testid={`mirror-npm-row-${pkg.name}`}
                >
                  <div style={{ display: 'flex', alignItems: 'flex-start', gap: 12, flex: 1, minWidth: 0 }}>
                    <input
                      type="checkbox"
                      checked={isChecked}
                      onChange={() => toggleSelectNpm(pkg.name)}
                      aria-label={`选择 ${pkg.name}`}
                      data-testid={`mirror-check-npm-${pkg.name}`}
                      style={{
                        width: 16,
                        height: 16,
                        marginTop: 4,
                        accentColor: 'var(--q-brand)',
                        cursor: 'pointer',
                        flexShrink: 0,
                      }}
                    />
                    <div className="q-mirror-row__main">
                      <div className="q-mirror-row__head">
                        <span className="q-mirror-row__name">{pkg.name}</span>
                        {ver ? <Tag>v{ver}</Tag> : null}
                        <Tag>{catLabel}</Tag>
                        {pkg.name === '@dsh-web/ui' ? (
                          <Tag>青衡 UI 组件库</Tag>
                        ) : pkg.featured === false ? (
                          <Tag>底层依赖</Tag>
                        ) : null}
                      </div>
                      <div className="q-mirror-row__desc">
                        {pkg.summary_zh || pkg.description || '平台内网托管前端与 Node 依赖包'}
                      </div>
                      <div className="q-mirror-row__meta">
                        {verCount > 0 ? <span>共 {verCount} 个版本</span> : null}
                        {sizeStr ? <span>体积：{sizeStr}</span> : null}
                        {pkg.updated_at ? <span>更新于 {fmtTime(pkg.updated_at)}</span> : null}
                      </div>
                    </div>
                  </div>
                  <div className="q-mirror-row__actions">
                    {dlHref ? (
                      <a
                        href={dlHref}
                        download
                        className="q-btn q-btn--ghost q-btn--sm"
                        data-testid={`mirror-dl-npm-${pkg.name}`}
                        style={{ textDecoration: 'none' }}
                      >
                        <Icon name="download" size={14} />
                        <span>离线包</span>
                      </a>
                    ) : null}
                    <Button
                      size="sm"
                      variant="secondary"
                      icon={copiedKey === `npm:${pkg.name}` ? 'check' : 'copy'}
                      data-testid={`mirror-copy-npm-${pkg.name}`}
                      onClick={() => handleCopy(installCmd, `npm:${pkg.name}`)}
                    >
                      {copiedKey === `npm:${pkg.name}` ? '已复制' : '复制安装命令'}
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
            hasKeyword || artifactCat !== 'all'
              ? '当前筛选条件下暂无匹配工具包'
              : '暂未收录离线驱动与工具包'
          }
          desc="管理员可在「运营管理台 → 基础管控 → 离线软件源与数据备份」上传数据库客户端驱动（如达梦 DM8）、开发运行时、编辑器插件与办公字体供全员直链下载。"
          action={
            <Button
              size="sm"
              variant="primary"
              icon="plus"
              onClick={() => openRequestDrawer(keyword.trim())}
            >
              申请补充驱动或工具包
            </Button>
          }
        />
      ) : (
        <div className="q-mirror-list" data-testid="mirrors-artifacts-list">
          {filteredArtifacts.map((item) => {
            const catLabel =
              item.category_label || ARTIFACT_CATEGORY_LABEL[item.category] || item.category || '通用工具';
            const sizeStr = formatBytes(item.size ?? item.total_bytes, { emptyOnZero: true });
            const { href, fullUrl } = resolveArtifactUrls(item, effectiveOrigin);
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
                    icon={copiedKey === `art:${rowKey}` ? 'check' : 'copy'}
                    data-testid={`mirror-copy-artifact-${rowKey}`}
                    onClick={() => handleCopy(curlCmd, `art:${rowKey}`)}
                  >
                    {copiedKey === `art:${rowKey}` ? '已复制' : '复制链接'}
                  </Button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* 缺包需求提报与本人进度查看抽屉 */}
      <Drawer
        open={reqDrawerOpen}
        size="s"
        eyebrow="内网软件源 · 缺包补录"
        title="申请补充内网软件包或驱动"
        testId="mirrors-request-drawer"
        onClose={() => setReqDrawerOpen(false)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setReqDrawerOpen(false)}>
              关闭
            </Button>
            <Button
              variant="primary"
              busy={reqSubmitting}
              data-testid="mirror-req-submit-btn"
              onClick={handleSubmitRequest}
            >
              提交补包申请
            </Button>
          </>
        }
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
          <form onSubmit={handleSubmitRequest} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <div className="q-subtle">
              内网软件源实行纯离线安全准入。提交所需包名与用途后，平台管理员将在外网完成安全核验并导入内网源。
            </div>
            <Field label="所属软件生态" required>
              <Segmented
                value={reqEco}
                onChange={setReqEco}
                testId="mirror-req-eco-seg"
                items={[
                  { value: 'pypi', label: 'Python (pip)' },
                  { value: 'npm', label: 'Node (npm)' },
                  { value: 'artifacts', label: '驱动与工具包' },
                ]}
              />
            </Field>
            <Field label="软件包或驱动名称" required>
              <Input
                value={reqPkgName}
                onChange={(e) => setReqPkgName(e.target.value)}
                placeholder="例如：polars、pinia 或 达梦JDBC驱动"
                maxLength={120}
                data-testid="mirror-req-pkg-input"
              />
            </Field>
            <Field label="期望版本范围（可选）">
              <Input
                value={reqVerHint}
                onChange={(e) => setReqVerHint(e.target.value)}
                placeholder="例如：>=1.0.0 或 最新稳定版"
                maxLength={64}
                data-testid="mirror-req-ver-input"
              />
            </Field>
            <Field label="业务场景与用途说明" required>
              <Textarea
                rows={3}
                value={reqReason}
                onChange={(e) => setReqReason(e.target.value)}
                placeholder="请简要说明该依赖包用于哪项数据处理、脚本任务或业务应用研发…"
                maxLength={500}
                data-testid="mirror-req-reason-input"
              />
            </Field>
          </form>

          <section
            style={{
              paddingTop: 16,
              borderTop: '1px solid var(--q-line)',
              display: 'flex',
              flexDirection: 'column',
              gap: 10,
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <span style={{ fontWeight: 600, fontSize: 'var(--q-fs-body)' }}>
                我的申请记录（{myRequests.length}）
              </span>
            </div>
            {myRequests.length === 0 ? (
              <div className="q-subtle" style={{ padding: '12px 0' }}>
                暂无历史补包申请记录
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column' }} data-testid="mirror-my-requests-list">
                {myRequests.map((req) => {
                  const stTone =
                    req.status === 'fulfilled' ? 'ok' : req.status === 'rejected' ? 'danger' : 'warn';
                  const stLabel =
                    req.status === 'fulfilled'
                      ? '已上线'
                      : req.status === 'rejected'
                        ? '已驳回'
                        : '待处理';
                  return (
                    <div
                      key={req.id}
                      data-testid={`mirror-my-req-${req.id}`}
                      style={{
                        display: 'flex',
                        flexDirection: 'column',
                        gap: 4,
                        padding: '10px 4px',
                        borderBottom: '1px solid var(--q-line)',
                      }}
                    >
                      <div
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          gap: 8,
                          flexWrap: 'wrap',
                        }}
                      >
                        <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                          <span style={{ fontFamily: 'var(--q-font-mono)', fontWeight: 600 }}>
                            {req.pkg_name}
                          </span>
                          {req.version_hint ? <Tag>{req.version_hint}</Tag> : null}
                          <Tag>{ECOSYSTEM_LABEL[req.ecosystem] || req.ecosystem}</Tag>
                        </div>
                        <StatusDot tone={stTone} label={stLabel} />
                      </div>
                      <div className="q-muted" style={{ fontSize: 'var(--q-fs-caption)' }}>
                        用途：{req.reason}
                      </div>
                      {req.admin_note ? (
                        <div
                          style={{
                            fontSize: 'var(--q-fs-caption)',
                            color: req.status === 'rejected' ? 'var(--q-danger)' : 'var(--q-brand-text)',
                          }}
                        >
                          管理员反馈：{req.admin_note}
                        </div>
                      ) : null}
                      <div className="q-subtle" style={{ fontSize: 'var(--q-fs-caption)' }}>
                        提交于 {fmtTime(req.created_at)}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </section>
        </div>
      </Drawer>
    </div>
  );
}
