// 资料库本地文件夹直接上传辅助（支持目录选择框 webkitdirectory 与拖拽文件夹 webkitGetAsEntry 递归展开）

const IGNORED_BASENAMES_LOWER = new Set([
  '.ds_store',
  'thumbs.db',
  'desktop.ini',
  '__macosx',
  '.git',
  '.svn',
  '.hg',
  'node_modules',
  '__pycache__',
  '资料库引用',
]);

export function normalizeUploadRelativePath(rawPath) {
  return String(rawPath || '')
    .replace(/\\/g, '/')
    .trim()
    .replace(/^\/+|\/+$/g, '');
}

/**
 * 过滤操作系统隐藏文件、临时锁文件与版本库垃圾目录，避免污染个人资料库或弹出误报警。
 */
export function isIgnoredUploadPath(rawPath) {
  const norm = normalizeUploadRelativePath(rawPath);
  if (!norm) return true;
  const parts = norm.split('/').filter(Boolean);
  if (parts.length === 0) return true;
  for (const seg of parts) {
    const lower = seg.toLowerCase();
    if (IGNORED_BASENAMES_LOWER.has(lower)) return true;
    if (seg.startsWith('.') || seg.startsWith('~$')) return true;
    if (lower.endsWith('.tmp') || lower.endsWith('.temp') || lower.endsWith('.part')) return true;
  }
  return false;
}

function topFolderOf(paths) {
  const tops = new Set();
  for (const p of paths) {
    const norm = normalizeUploadRelativePath(p);
    if (!norm.includes('/')) continue;
    const first = norm.split('/')[0];
    if (first) tops.add(first);
  }
  return tops.size === 1 ? Array.from(tops)[0] : '';
}

/**
 * 解析 `<input type="file" multiple>` 或 `<input type="file" webkitdirectory multiple>` 的选择结果。
 */
export function extractPickerUploadBatch(fileList) {
  const rawFiles = Array.from(fileList || []);
  const entries = [];
  let ignoredCount = 0;
  let hasFolderPath = false;

  for (const file of rawFiles) {
    if (!file) continue;
    const rel = normalizeUploadRelativePath(file.webkitRelativePath || '');
    const targetPath = rel || normalizeUploadRelativePath(file.name || '');
    if (rel && rel.includes('/')) hasFolderPath = true;
    if (isIgnoredUploadPath(targetPath)) {
      ignoredCount += 1;
      continue;
    }
    entries.push({
      file,
      name: file.name || targetPath.split('/').pop() || 'file',
      relativePath: rel && rel.includes('/') ? rel : '',
    });
  }

  return {
    entries,
    emptyDirs: [],
    ignoredCount,
    isFolderBatch: hasFolderPath,
    topFolderName: topFolderOf(entries.map((e) => e.relativePath)),
  };
}

function readAllDirectoryEntries(dirEntry) {
  return new Promise((resolve, reject) => {
    const reader = dirEntry.createReader();
    const collected = [];
    const step = () => {
      reader.readEntries(
        (batch) => {
          if (!batch || batch.length === 0) {
            resolve(collected);
            return;
          }
          for (const item of batch) collected.push(item);
          step();
        },
        (err) => reject(err),
      );
    };
    step();
  });
}

function readFileEntry(fileEntry) {
  return new Promise((resolve, reject) => {
    fileEntry.file(resolve, reject);
  });
}

/**
 * 递归解析拖拽进入资料库区域的文件与多级文件夹（兼容 Chrome 109 / 国网安全浏览器 `webkitGetAsEntry`）。
 */
export async function extractDropUploadBatch(dataTransfer) {
  const items = Array.from((dataTransfer && dataTransfer.items) || []);
  const rootEntries = [];
  for (const item of items) {
    if (item && typeof item.webkitGetAsEntry === 'function') {
      const entry = item.webkitGetAsEntry();
      if (entry) rootEntries.push(entry);
    }
  }

  if (rootEntries.length === 0) {
    return extractPickerUploadBatch(dataTransfer && dataTransfer.files);
  }

  const entries = [];
  const emptyDirs = [];
  let ignoredCount = 0;
  let hasDir = false;

  const walk = async (entry, prefix) => {
    if (!entry || !entry.name) return;
    const relPath = prefix ? `${prefix}/${entry.name}` : entry.name;
    if (isIgnoredUploadPath(relPath)) {
      ignoredCount += 1;
      return;
    }
    if (entry.isFile) {
      const file = await readFileEntry(entry);
      entries.push({
        file,
        name: file.name || entry.name,
        relativePath: prefix ? relPath : '',
      });
      return;
    }
    if (entry.isDirectory) {
      hasDir = true;
      const children = await readAllDirectoryEntries(entry);
      const validChildren = children.filter((ch) => ch && ch.name && !isIgnoredUploadPath(`${relPath}/${ch.name}`));
      ignoredCount += children.length - validChildren.length;
      if (validChildren.length === 0) {
        emptyDirs.push(relPath);
        return;
      }
      for (const ch of validChildren) {
        await walk(ch, relPath);
      }
    }
  };

  for (const rootEntry of rootEntries) {
    await walk(rootEntry, '');
  }

  return {
    entries,
    emptyDirs,
    ignoredCount,
    isFolderBatch: hasDir,
    topFolderName: topFolderOf([
      ...entries.map((e) => e.relativePath),
      ...emptyDirs.map((d) => `${d}/_`),
    ]),
  };
}

/**
 * 同步检测拖拽事件中是否包含至少一个本地文件夹（纯文件拖拽返回 false，保持宿主原生单/多文件拖拽零干扰）。
 */
export function hasDroppedDirectory(dataTransfer) {
  const items = Array.from((dataTransfer && dataTransfer.items) || []);
  for (const item of items) {
    if (item && typeof item.webkitGetAsEntry === 'function') {
      try {
        const entry = item.webkitGetAsEntry();
        if (entry && entry.isDirectory) return true;
      } catch {
        // ignore
      }
    }
  }
  return false;
}

/**
 * 共享批量上传执行器（资料库页与对话输入框同源复用：3 路并发、空目录建档、>300 文件二次确认、实时进度回调）。
 */
export async function uploadFolderBatchToLibrary(
  batch,
  {
    baseFolder = '',
    libraryFetchFn,
    confirmFn = null,
    formatBytesFn = (b) => `${(Number(b || 0) / (1024 * 1024)).toFixed(1)} MB`,
    onProgress = null,
  } = {},
) {
  const entries = Array.isArray(batch?.entries) ? batch.entries : [];
  const emptyDirs = Array.isArray(batch?.emptyDirs) ? batch.emptyDirs : [];
  const ignoredCount = Number(batch?.ignoredCount || 0);
  const isFolderBatch = Boolean(batch?.isFolderBatch);
  const topFolderName = String(batch?.topFolderName || '').trim();

  if (entries.length === 0 && emptyDirs.length === 0) {
    return {
      empty: true,
      cancelled: false,
      uploadedCount: 0,
      createdEmptyDirs: 0,
      ignoredCount,
      failedNames: [],
      firstErrorMsg: '',
      lastFile: null,
      targetFolderRel: '',
      topFolderName,
      isFolderBatch,
    };
  }

  if (entries.length > 300 && typeof confirmFn === 'function') {
    const totalBytes = entries.reduce((sum, item) => sum + Number(item?.file?.size || 0), 0);
    const ok = await confirmFn({
      title: '确认上传大文件夹？',
      body: `即将上传 ${entries.length} 个文件（共 ${formatBytesFn(totalBytes)}），过程可能耗时较长并占用个人资料库配额。确认继续？`,
      confirmText: '开始上传',
      cancelText: '取消',
    });
    if (!ok) {
      return {
        empty: false,
        cancelled: true,
        uploadedCount: 0,
        createdEmptyDirs: 0,
        ignoredCount,
        failedNames: [],
        firstErrorMsg: '',
        lastFile: null,
        targetFolderRel: '',
        topFolderName,
        isFolderBatch,
      };
    }
  }

  const totalSteps = entries.length + emptyDirs.length;
  let doneSteps = 0;
  const progressLabel = topFolderName || (isFolderBatch ? '文件夹' : '文件');
  const reportProgress = () => {
    if (typeof onProgress === 'function') {
      onProgress({ done: doneSteps, total: totalSteps, label: progressLabel });
    }
  };
  reportProgress();

  let lastFile = null;
  let firstFile = null;
  let uploadedCount = 0;
  let createdEmptyDirs = 0;
  let firstCreatedDirRel = '';
  const failedNames = [];
  let firstErrorMsg = '';
  const cleanBase = normalizeUploadRelativePath(baseFolder);

  for (const dirRel of emptyDirs) {
    try {
      const mkRes = await libraryFetchFn('mkdir', {
        method: 'POST',
        body: { parentPath: cleanBase, name: dirRel },
      });
      if (!firstCreatedDirRel && mkRes && mkRes.relPath) {
        firstCreatedDirRel = normalizeUploadRelativePath(mkRes.relPath);
      }
      createdEmptyDirs += 1;
    } catch (err) {
      const msg = String(err?.message || '');
      if (!msg.includes('已存在同名')) {
        failedNames.push(dirRel);
        if (!firstErrorMsg) firstErrorMsg = msg || `创建子目录 ${dirRel} 失败`;
      }
    } finally {
      doneSteps += 1;
      reportProgress();
    }
  }

  const concurrency = Math.min(3, Math.max(1, entries.length));
  let cursor = 0;
  const worker = async () => {
    while (cursor < entries.length) {
      const idx = cursor;
      cursor += 1;
      const item = entries[idx];
      const f = item.file;
      const displayName = item.relativePath || item.name || f.name;
      try {
        if (f.size > 200 * 1024 * 1024) {
          throw new Error(`文件《${displayName}》超过 200 MB 上限`);
        }
        const qs = new URLSearchParams({
          parentPath: cleanBase,
          filename: item.name || f.name,
        });
        if (item.relativePath) {
          qs.set('relativePath', item.relativePath);
        }
        const res = await libraryFetchFn(`upload?${qs.toString()}`, {
          method: 'POST',
          headers: { 'content-type': f.type || 'application/octet-stream' },
          body: f,
        });
        if (res && res.file) {
          if (!firstFile) firstFile = res.file;
          lastFile = res.file;
          uploadedCount += 1;
        }
      } catch (err) {
        failedNames.push(displayName);
        if (!firstErrorMsg) firstErrorMsg = err?.message || `上传 ${displayName} 失败`;
      } finally {
        doneSteps += 1;
        reportProgress();
      }
    }
  };
  await Promise.all(Array.from({ length: concurrency }, () => worker()));

  // 优先从服务端实际落盘的清洗后路径提取单顶层目录，避免含特殊字符或尾点目录名跳回根目录；多平级目录停留在原目录
  const resolveSanitizedTopRel = () => {
    const sampleParent = normalizeUploadRelativePath(
      (firstFile && firstFile.parentPath) || firstCreatedDirRel || '',
    );
    if (!isFolderBatch) return sampleParent || cleanBase;
    if (!topFolderName) return cleanBase;
    if (sampleParent) {
      const baseSegs = cleanBase ? cleanBase.split('/') : [];
      const sampleSegs = sampleParent.split('/');
      if (sampleSegs.length > baseSegs.length) {
        return sampleSegs.slice(0, baseSegs.length + 1).join('/');
      }
    }
    return [cleanBase, topFolderName].filter(Boolean).join('/');
  };
  const targetFolderRel = resolveSanitizedTopRel();

  return {
    empty: false,
    cancelled: false,
    uploadedCount,
    createdEmptyDirs,
    ignoredCount,
    failedNames,
    firstErrorMsg,
    lastFile,
    targetFolderRel,
    topFolderName,
    isFolderBatch,
  };
}

/**
 * 安装对话输入框与资料库共享的全局文件夹上传桥接（window.__dshPickFolderForChat / __dshHandleChatFolderDrop）。
 */
export function installGlobalFolderUploadBridge({ libraryFetchFn, formatBytesFn, onTreeDirty }) {
  if (typeof window === 'undefined' || typeof document === 'undefined') return;
  window.__dshHasDroppedDirectory = hasDroppedDirectory;

  let chatUploadBusy = false;

  const runChatFolderBatch = async (batch, opts = {}) => {
    if (chatUploadBusy) {
      return { busy: true };
    }
    chatUploadBusy = true;
    try {
      const res = await uploadFolderBatchToLibrary(batch, {
        baseFolder: '个人上传与笔记',
        libraryFetchFn,
        formatBytesFn,
        confirmFn: opts.confirmFn || null,
        onProgress: opts.onProgress || null,
      });
      if ((res.uploadedCount > 0 || res.createdEmptyDirs > 0) && typeof onTreeDirty === 'function') {
        onTreeDirty();
      }
      const folderRel = res.targetFolderRel || '';
      const citation =
        folderRel && (res.uploadedCount > 0 || res.createdEmptyDirs > 0)
          ? {
              id: `__folder__:${folderRel}`,
              scope: 'folder',
              relPath: folderRel,
              title: res.topFolderName || folderRel.split('/').pop() || '已上传文件夹',
            }
          : null;
      return { ...res, citation };
    } finally {
      chatUploadBusy = false;
    }
  };

  window.__dshPickFolderForChat = (opts = {}) => {
    if (chatUploadBusy) {
      if (typeof opts.onBusy === 'function') opts.onBusy();
      return false;
    }
    let inp = document.getElementById('dsh-global-chat-folder-input');
    if (!inp) {
      inp = document.createElement('input');
      inp.id = 'dsh-global-chat-folder-input';
      inp.type = 'file';
      inp.multiple = true;
      inp.setAttribute('webkitdirectory', '');
      inp.setAttribute('directory', '');
      inp.style.display = 'none';
      document.body.appendChild(inp);
    }
    inp.value = '';
    inp.onchange = async (ev) => {
      const files = ev && ev.target ? ev.target.files : null;
      if (ev && ev.target) ev.target.value = '';
      const batch = extractPickerUploadBatch(files);
      try {
        const res = await runChatFolderBatch(batch, opts);
        if (typeof opts.onDone === 'function') opts.onDone(res);
      } catch (err) {
        if (typeof opts.onError === 'function') opts.onError(err);
      }
    };
    inp.click();
    return true;
  };

  window.__dshHandleChatFolderDrop = async (dataTransfer, opts = {}) => {
    if (!hasDroppedDirectory(dataTransfer)) return false;
    const batch = await extractDropUploadBatch(dataTransfer);
    const res = await runChatFolderBatch(batch, opts);
    if (typeof opts.onDone === 'function') opts.onDone(res);
    return true;
  };
}
