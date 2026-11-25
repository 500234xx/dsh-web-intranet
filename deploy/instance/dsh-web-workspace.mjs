// dsh-web-workspace: 固定单一工作空间（/home/dsh/工作空间）+ 左侧栏「会话区 / 文件区」切换。
// 严守 docs/agents/customization.md（零侵入上游 node_modules）：
//   1. 宿主侧经 ctx.connection.fetch.register 暴露受限于 /home/dsh/工作空间 的目录浏览、预览、新建目录与上传接口；
//   2. 客户端经 webserver/index-inject 将会话分组锁定为扁平单列表（不再套一层「工作区」文件夹），
//      并将左侧栏头部升级为纯粹的「会话区 / 文件区」分段切换。
import fs from 'node:fs'
import path from 'node:path'

export const name = 'dsh-web-workspace'
export const inject = {
  connection: { required: false },
  webServer: { required: false },
}

const WS_ROOT = path.resolve(process.env.DSH_WORKSPACE_ROOT || '/home/dsh/工作空间')
const AUDIT_URL = `${(process.env.DSH_PLATFORM_URL || '').replace(/\/$/, '')}/api/audit`
const AUDIT_TOKEN = process.env.JUPYTERHUB_API_TOKEN || ''

function recordWorkspaceAudit(action, target, detail = {}) {
  if (!AUDIT_TOKEN || !AUDIT_URL.startsWith('http')) return
  fetch(AUDIT_URL, {
    method: 'POST',
    headers: {
      Authorization: `token ${AUDIT_TOKEN}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ action, target, detail }),
    signal: AbortSignal.timeout(5000),
  }).catch(() => {})
}
const TEXT_EXTS = new Set([
  '.md', '.txt', '.json', '.yml', '.yaml', '.csv', '.tsv', '.xml',
  '.html', '.css', '.js', '.mjs', '.cjs', '.ts', '.jsx', '.tsx',
  '.py', '.sh', '.sql', '.log', '.ini', '.conf', '.env',
])

function resolveSafe(rel) {
  const cleaned = String(rel || '').replace(/^\/+/, '').replace(/\\/g, '/')
  const abs = path.resolve(WS_ROOT, cleaned)
  if (abs !== WS_ROOT && !abs.startsWith(WS_ROOT + path.sep)) return null
  return abs
}

function jsonResp(obj, status = 200) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { 'content-type': 'application/json; charset=utf-8' },
  })
}

const WORKSPACE_CSS = `
/* 彻底隐藏原生「工作区 / 会话」文字标题与「添加工作区」按钮，展开态展示极简「会话 | 文件」，窄栏收起态完全隐藏 */
[data-sidebar-workspace-header] {
  justify-content: flex-start !important;
  overflow: hidden !important;
}
[data-sidebar-workspace-header][data-ws-collapsed="1"],
#dsh-ws-files-pane[data-ws-collapsed="1"] {
  display: none !important;
}
[data-sidebar-workspace-header] > span {
  display: none !important;
}
[data-sidebar-workspace-header] button[aria-label*="工作区"],
[data-sidebar-workspace-header] button[aria-label*="workspace" i] {
  display: none !important;
}
[data-sidebar-workspace-header][data-ws-mode="files"] > *:not(.dsh-ws-tabs) {
  display: none !important;
}
[data-sidebar-workspace-header]:has(button[aria-expanded="true"]) .dsh-ws-tabs {
  display: none !important;
}
/* 欢迎页工作空间徽标：单一固定工作空间下彻底隐藏冗余的多工作区切换胶囊 */
button[aria-label="选择工作区"],
button[aria-label="Choose workspace"] {
  display: none !important;
}
/* 扁平会话列表行视觉优化：收起空闲态左侧多余的 24px 文件夹缩进留白，与上方侧栏入口整齐对齐 */
[data-row-key^="session:"] {
  height: 34px !important;
  padding-inline: 10px !important;
  border-radius: 8px !important;
  font-size: 13.5px !important;
  transition: background-color .12s ease, color .12s ease;
}
[data-row-key^="session:"] > span:first-child:empty {
  display: none !important;
}
[data-row-key^="session:"] > span:first-child:empty + span {
  margin-left: 0 !important;
}
[data-row-key^="session:"][aria-selected="true"] {
  background-color: var(--sgcc-green-soft, rgba(0, 107, 91, 0.085)) !important;
  color: var(--sgcc-green, #006B5B) !important;
  font-weight: 500;
}
[data-row-key^="session:"]:not(:has(> span:nth-child(3)))::after {
  content: '草稿';
  margin-left: auto;
  padding-left: 8px;
  font-size: 11px;
  font-weight: 400;
  color: var(--dsw-alias-label-tertiary, #7A8784);
  opacity: 0.85;
  flex-shrink: 0;
}
.dsh-ws-tabs {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: transparent;
  padding: 0 2px;
  font-size: 12px;
  line-height: 20px;
  flex-shrink: 0;
  margin-right: auto;
  white-space: nowrap;
}
.dsh-ws-sep {
  width: 1px;
  height: 11px;
  background: var(--dsw-alias-border-l2, rgba(0, 0, 0, 0.12));
  flex-shrink: 0;
}
.dsh-ws-tab {
  position: relative;
  border: 0;
  background: transparent;
  color: var(--dsw-alias-label-tertiary, #7a8784);
  padding: 2px 3px;
  border-radius: 0;
  cursor: pointer;
  font-size: 12px;
  font-weight: 400;
  line-height: 18px;
  font-family: inherit;
  white-space: nowrap;
  transition: color .14s ease;
}
.dsh-ws-tab:hover {
  color: var(--dsw-alias-label-primary, #111b19);
}
.dsh-ws-tab.active {
  color: var(--dsw-alias-label-primary, #111b19);
  font-weight: 600;
}
.dsh-ws-tab.active::after {
  content: '';
  position: absolute;
  left: 2px;
  right: 2px;
  bottom: -1px;
  height: 1.5px;
  border-radius: 1px;
  background: var(--sgcc-green, #006B5B);
}
.dsh-ws-files-pane {
  padding: 4px 8px 14px;
  font-size: 12.5px;
  color: var(--dsw-alias-label-primary, #1a2422);
}
.dsh-ws-files-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 3px;
  padding: 2px 4px 7px;
  border-bottom: 1px solid var(--dsw-alias-border-l3, rgba(0, 0, 0, 0.06));
  margin-bottom: 5px;
}
.dsh-ws-files-path {
  font-size: 11px;
  font-weight: 500;
  color: var(--dsw-alias-label-tertiary, #64726f);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
}
.dsh-ws-icon-btn {
  border: 0;
  background: transparent;
  color: var(--dsw-alias-label-secondary, #5a6966);
  cursor: pointer;
  padding: 2px 6px;
  border-radius: 5px;
  font-size: 11.5px;
  line-height: 17px;
  transition: background .12s, color .12s;
}
.dsh-ws-icon-btn:hover {
  background: var(--dsw-alias-interactive-bg-hover, rgba(0, 0, 0, 0.05));
  color: var(--sgcc-green, #006B5B);
}
.dsh-ws-node {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4.5px 6px;
  border-radius: 6px;
  cursor: pointer;
  user-select: none;
  line-height: 19px;
  transition: background .1s;
}
.dsh-ws-node:hover {
  background: var(--dsw-alias-interactive-bg-hover, rgba(0, 0, 0, 0.045));
}
.dsh-ws-node-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12.5px;
}
.dsh-ws-node-meta {
  font-size: 10.5px;
  color: var(--dsw-alias-label-tertiary, #84928e);
  flex-shrink: 0;
  font-variant-numeric: tabular-nums;
}
.dsh-ws-preview-mask {
  position: fixed;
  inset: 0;
  background: rgba(17, 27, 25, 0.24);
  z-index: 9998;
  display: flex;
  justify-content: flex-end;
}
.dsh-ws-preview {
  width: min(640px, 90vw);
  height: 100%;
  background: var(--dsw-alias-bg-primary, #fff);
  border-left: 1px solid var(--dsw-alias-border-l3, #dce4e1);
  display: flex;
  flex-direction: column;
  box-shadow: -8px 0 28px rgba(0, 0, 0, 0.10);
}
.dsh-ws-preview-hd {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 14px 18px;
  border-bottom: 1px solid var(--dsw-alias-border-l3, #e6ecea);
}
.dsh-ws-preview-body {
  flex: 1;
  overflow: auto;
  padding: 16px 20px;
  font-size: 13px;
  line-height: 1.68;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  color: var(--dsw-alias-label-primary, #1a2422);
}
`

const WORKSPACE_CLIENT_JS = `(function(){
  // 在 React 挂载前把会话列表视图固定为扁平单列表（groupBy: 'flat'），
  // 消除多余的「工作空间」折叠分组头，让「会话区」直接展示纯净会话流。
  try {
    var raw = localStorage.getItem('dsh.workspace.view.v5');
    var st = raw ? JSON.parse(raw) : {};
    if (!st || typeof st !== 'object') st = {};
    if (st.groupBy !== 'flat') {
      st.groupBy = 'flat';
      if (!st.orderBy) st.orderBy = 'updated';
      if (!st.groupExpansion) st.groupExpansion = {};
      if (!st.sessionOrderByAccount) st.sessionOrderByAccount = {};
      if (!st.archivedFilter) st.archivedFilter = 'default';
      localStorage.setItem('dsh.workspace.view.v5', JSON.stringify(st));
    }
  } catch (e) {}

  var mode = 'sessions'; // 'sessions' | 'files'
  var expanded = {'': true};
  var cache = {};
  var rendering = false;

  function esc(s){
    return String(s||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
  }
  function fmtSize(n){
    if(n==null) return '';
    if(n<1024) return n+' B';
    if(n<1048576) return (n/1024).toFixed(1)+' KB';
    return (n/1048576).toFixed(1)+' MB';
  }
  async function loadDir(rel){
    try {
      var r = await fetch('api/dsh-web-workspace/files?path='+encodeURIComponent(rel||''), {credentials:'same-origin'});
      if(!r.ok) return [];
      var b = await r.json();
      cache[rel||''] = b.items || [];
      return cache[rel||''];
    } catch (e) {
      return [];
    }
  }
  async function openFile(rel, name){
    var r = await fetch('api/dsh-web-workspace/file?path='+encodeURIComponent(rel), {credentials:'same-origin'});
    if(!r.ok) return;
    var b = await r.json();
    if(b.binary){
      window.open('api/dsh-web-workspace/file?path='+encodeURIComponent(rel)+'&download=1', '_blank');
      return;
    }
    var mask = document.createElement('div');
    mask.className = 'dsh-ws-preview-mask';
    mask.setAttribute('data-testid', 'dsh-ws-preview-drawer');
    mask.innerHTML =
      '<div class="dsh-ws-preview">' +
        '<div class="dsh-ws-preview-hd">' +
          '<div style="min-width:0;flex:1">' +
            '<div style="font-weight:600;font-size:14px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">'+esc(name)+'</div>' +
            '<div style="font-size:11.5px;color:#64726f;margin-top:2px">'+esc('工作空间 / '+rel)+'</div>' +
          '</div>' +
          '<a href="api/dsh-web-workspace/file?path='+encodeURIComponent(rel)+'&download=1" class="dsh-ws-icon-btn" style="text-decoration:none;border:1px solid #d5dfdc;padding:3px 10px">下载</a>' +
          '<button type="button" class="dsh-ws-icon-btn" data-close="1" style="border:1px solid #d5dfdc;padding:3px 10px">关闭</button>' +
        '</div>' +
        '<div class="dsh-ws-preview-body">'+esc(b.content||'')+'</div>' +
      '</div>';
    mask.addEventListener('click', function(ev){
      if(ev.target === mask || (ev.target.dataset && ev.target.dataset.close)) mask.remove();
    });
    document.body.appendChild(mask);
  }
  function promptMkdir(parentRel){
    var ym = new Date().toISOString().slice(0,7);
    var initVal = parentRel ? '' : ym+'/';
    var mask = document.createElement('div');
    mask.className = 'dsh-ws-preview-mask';
    mask.style.justifyContent = 'center';
    mask.style.alignItems = 'center';
    mask.innerHTML =
      '<div style="width:380px;max-width:90vw;background:var(--dsw-alias-bg-layer-2,#fff);border:1px solid var(--dsw-alias-border-l2,#E5EBE9);border-radius:10px;padding:18px 20px;box-shadow:0 8px 28px rgba(0,0,0,.18)">' +
        '<div style="font-weight:600;font-size:14px;color:var(--dsw-alias-label-primary,#111B19);margin-bottom:6px">'+(parentRel ? '在 '+esc(parentRel)+' 下新建目录' : '新建工作空间项目目录')+'</div>' +
        '<div style="font-size:12px;color:var(--dsw-alias-label-tertiary,#687673);margin-bottom:10px">建议按「月份/中文项目名」归档，将自动初始化项目 README 并登记总表</div>' +
        '<input type="text" data-inp="1" value="'+esc(initVal)+'" placeholder="如 '+ym+'/电网调度知识整理" style="width:100%;height:32px;padding:4px 10px;border:1px solid var(--dsw-alias-border-l2,#D5DFDC);background:var(--dsw-alias-bg-base,#fff);color:var(--dsw-alias-label-primary,#111B19);border-radius:7px;font-size:12.5px;margin-bottom:14px;box-sizing:border-box">' +
        '<div style="display:flex;justify-content:flex-end;gap:8px">' +
          '<button type="button" data-cancel="1" style="height:30px;padding:0 13px;border:1px solid var(--dsw-alias-border-l2,#D5DFDC);border-radius:6px;background:transparent;color:var(--dsw-alias-label-primary,#243330);font-size:12px;cursor:pointer">取消</button>' +
          '<button type="button" data-ok="1" style="height:30px;padding:0 14px;border:1px solid #006B5B;border-radius:6px;background:#006B5B;color:#fff;font-size:12px;font-weight:500;cursor:pointer">创建</button>' +
        '</div>' +
      '</div>';
    document.body.appendChild(mask);
    var inp = mask.querySelector('[data-inp]');
    if(inp){ inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length); }
    async function doCreate(){
      var val = inp ? inp.value.trim() : '';
      if(!val) return;
      var target = parentRel ? (parentRel+'/'+val) : val;
      var r = await fetch('api/dsh-web-workspace/mkdir', {
        method:'POST', credentials:'same-origin',
        headers:{'content-type':'application/json'},
        body: JSON.stringify({path: target})
      });
      mask.remove();
      if(r.ok){
        expanded[parentRel||''] = true;
        var parts = target.split('/');
        if(parts.length > 1) expanded[parts[0]] = true;
        cache = {};
        renderFilesPane();
      }
    }
    mask.addEventListener('click', function(ev){
      if(ev.target === mask || (ev.target.dataset && ev.target.dataset.cancel)) mask.remove();
      else if(ev.target.dataset && ev.target.dataset.ok) doCreate();
    });
    if(inp) inp.addEventListener('keydown', function(ev){
      if(ev.key === 'Enter') doCreate();
      else if(ev.key === 'Escape') mask.remove();
    });
  }
  function triggerUpload(dirRel){
    var inp = document.createElement('input');
    inp.type = 'file';
    inp.onchange = async function(){
      var f = inp.files && inp.files[0];
      if(!f) return;
      var url = 'api/dsh-web-workspace/upload?path='+encodeURIComponent(dirRel||'知识收件箱')+'&name='+encodeURIComponent(f.name);
      var r = await fetch(url, {method:'POST', credentials:'same-origin', body: f});
      if(r.ok){
        expanded[dirRel||'知识收件箱'] = true;
        cache = {};
        renderFilesPane();
      }
    };
    inp.click();
  }
  function renderTreeRows(rel, depth, out){
    var items = cache[rel||''] || [];
    for(var i=0;i<items.length;i++){
      var it = items[i];
      var isDir = it.kind === 'dir';
      var isOpen = !!expanded[it.path];
      var pad = 6 + depth * 14;
      var icon = isDir
        ? '<svg width="13" height="13" viewBox="0 0 16 16" fill="none" style="flex-shrink:0;color:'+(isOpen?'#006B5B':'#5a6966')+'"><path d="M2 4.5A1.5 1.5 0 0 1 3.5 3h3l1.3 1.5h4.7A1.5 1.5 0 0 1 14 6v5.5a1.5 1.5 0 0 1-1.5 1.5h-9A1.5 1.5 0 0 1 2 11.5v-7Z" stroke="currentColor" stroke-width="1.3"/></svg>'
        : '<svg width="13" height="13" viewBox="0 0 16 16" fill="none" style="flex-shrink:0;color:#788783"><path d="M4 2.5h5.5L12.5 5.5v8a1 1 0 0 1-1 1h-7.5a1 1 0 0 1-1-1v-10a1 1 0 0 1 1-1Z" stroke="currentColor" stroke-width="1.2"/></svg>';
      out.push(
        '<div class="dsh-ws-node" style="padding-left:'+pad+'px" data-kind="'+it.kind+'" data-path="'+esc(it.path)+'" data-name="'+esc(it.name)+'">' +
          '<span style="width:10px;font-size:10px;color:#7b8885;text-align:center">'+(isDir ? (isOpen ? '▾' : '▸') : '')+'</span>' +
          icon +
          '<span class="dsh-ws-node-name" title="'+esc(it.path)+'">'+esc(it.name)+'</span>' +
          (!isDir ? '<span class="dsh-ws-node-meta">'+fmtSize(it.size)+'</span>' : '') +
        '</div>'
      );
      if(isDir && isOpen){
        renderTreeRows(it.path, depth+1, out);
      }
    }
  }
  async function renderFilesPane(){
    if(rendering) return;
    var pane = document.getElementById('dsh-ws-files-pane');
    if(!pane) return;
    rendering = true;
    try {
      if(!cache['']) await loadDir('');
      var dirsToLoad = Object.keys(expanded).filter(function(k){ return expanded[k] && !cache[k]; });
      for(var i=0;i<dirsToLoad.length;i++) await loadDir(dirsToLoad[i]);
      var rows = [];
      renderTreeRows('', 0, rows);
      pane.innerHTML =
        '<div class="dsh-ws-files-bar">' +
          '<span class="dsh-ws-files-path" title="/home/dsh/工作空间">工作空间</span>' +
          '<button type="button" class="dsh-ws-icon-btn" data-act="mkdir" title="新建项目目录">+新建</button>' +
          '<button type="button" class="dsh-ws-icon-btn" data-act="upload" title="上传资料到知识收件箱">上传</button>' +
          '<button type="button" class="dsh-ws-icon-btn" data-act="refresh" title="刷新目录">刷新</button>' +
        '</div>' +
        (rows.length ? rows.join('') : '<div style="padding:12px 6px;color:#7b8885;font-size:12px">目录为空</div>');
      pane.querySelectorAll('[data-act]').forEach(function(btn){
        btn.onclick = function(){
          var a = btn.dataset.act;
          if(a==='mkdir') promptMkdir('');
          else if(a==='upload') triggerUpload('知识收件箱');
          else { cache = {}; renderFilesPane(); }
        };
      });
      pane.querySelectorAll('.dsh-ws-node').forEach(function(el){
        el.onclick = async function(){
          var p = el.dataset.path, k = el.dataset.kind, n = el.dataset.name;
          if(k === 'dir'){
            expanded[p] = !expanded[p];
            if(expanded[p] && !cache[p]) await loadDir(p);
            renderFilesPane();
          } else {
            openFile(p, n);
          }
        };
      });
    } finally {
      rendering = false;
    }
  }
  var observedRail = null;
  function isSidebarCollapsed(header){
    var rail = header.closest('aside, nav') || header.parentElement;
    if(!rail) return false;
    var w = rail.getBoundingClientRect().width;
    return w > 0 && w < 125;
  }
  function syncCollapsed(header){
    if(!header) return false;
    var col = isSidebarCollapsed(header) ? '1' : '0';
    if(header.getAttribute('data-ws-collapsed') !== col){
      header.setAttribute('data-ws-collapsed', col);
    }
    var pane = document.getElementById('dsh-ws-files-pane');
    if(pane && pane.getAttribute('data-ws-collapsed') !== col){
      pane.setAttribute('data-ws-collapsed', col);
    }
    return col === '1';
  }
  function applyMode(header, triggerRender){
    var container = header.parentElement;
    if(!container) return;
    var collapsed = syncCollapsed(header);
    if(header.getAttribute('data-ws-mode') !== mode){
      header.setAttribute('data-ws-mode', mode);
    }
    var pane = document.getElementById('dsh-ws-files-pane');
    if(!pane){
      pane = document.createElement('div');
      pane.id = 'dsh-ws-files-pane';
      pane.className = 'dsh-ws-files-pane';
      pane.setAttribute('data-ws-collapsed', collapsed ? '1' : '0');
      pane.style.display = (mode === 'files' && !collapsed) ? '' : 'none';
      header.insertAdjacentElement('afterend', pane);
      triggerRender = triggerRender || (mode === 'files');
    } else {
      var wantPane = (mode === 'files' && !collapsed) ? '' : 'none';
      if(pane.style.display !== wantPane) pane.style.display = wantPane;
    }
    var sibs = container.children;
    for(var i=0;i<sibs.length;i++){
      var el = sibs[i];
      if(el === header || el === pane) continue;
      var want = (mode === 'files' && !collapsed) ? 'none' : '';
      if(el.style.display !== want) el.style.display = want;
    }
    var tabs = header.querySelectorAll('.dsh-ws-tab');
    for(var j=0;j<tabs.length;j++){
      var isAct = tabs[j].dataset.mode === mode;
      if(tabs[j].classList.contains('active') !== isAct){
        tabs[j].classList.toggle('active', isAct);
      }
    }
    if(triggerRender && mode === 'files' && !collapsed) renderFilesPane();
  }
  function ensurePatched(){
    var header = document.querySelector('[data-sidebar-workspace-header]');
    if(!header) return;
    var rail = header.closest('aside, nav') || header.parentElement;
    if(rail && rail !== observedRail && typeof ResizeObserver !== 'undefined'){
      observedRail = rail;
      var ro = new ResizeObserver(function(){
        var h = document.querySelector('[data-sidebar-workspace-header]');
        if(h) applyMode(h, false);
      });
      ro.observe(rail);
    }
    syncCollapsed(header);
    var mounted = !!header.querySelector('.dsh-ws-tabs');
    if(!mounted){
      var tabs = document.createElement('div');
      tabs.className = 'dsh-ws-tabs';
      tabs.setAttribute('data-testid', 'dsh-sidebar-ws-tabs');
      tabs.innerHTML =
        '<button type="button" class="dsh-ws-tab active" data-mode="sessions">会话</button>' +
        '<span class="dsh-ws-sep" aria-hidden="true"></span>' +
        '<button type="button" class="dsh-ws-tab" data-mode="files">文件</button>';
      tabs.querySelectorAll('.dsh-ws-tab').forEach(function(btn){
        btn.onclick = function(ev){
          ev.stopPropagation();
          if(mode === btn.dataset.mode && mode === 'sessions') return;
          mode = btn.dataset.mode;
          applyMode(header, mode === 'files');
        };
      });
      header.insertBefore(tabs, header.firstChild);
      applyMode(header, mode === 'files');
      return;
    }
    if(mode === 'files') applyMode(header, false);
  }
  ensurePatched();
  window.addEventListener('load', ensurePatched);
  var mo = new MutationObserver(ensurePatched);
  if(document.documentElement) mo.observe(document.documentElement, {childList:true, subtree:true});
})();`

export function apply(ctx) {
  if (ctx.connection) {
    ctx.effect(() =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-workspace/files',
        methods: ['GET'],
        requestBody: 'buffered',
        fetch: async (req) => {
          const u = new URL(req.url, 'http://localhost')
          const rel = u.searchParams.get('path') || ''
          const abs = resolveSafe(rel)
          if (!abs) return jsonResp({ error: 'invalid path' }, 400)
          try {
            if (!fs.existsSync(abs)) fs.mkdirSync(WS_ROOT, { recursive: true })
            const entries = fs.readdirSync(abs, { withFileTypes: true })
            const items = []
            for (const ent of entries) {
              if (ent.name.startsWith('.')) continue
              const full = path.join(abs, ent.name)
              const st = fs.statSync(full)
              items.push({
                name: ent.name,
                path: path.relative(WS_ROOT, full).replace(/\\/g, '/'),
                kind: ent.isDirectory() ? 'dir' : 'file',
                size: ent.isDirectory() ? null : st.size,
                mtime: st.mtime.toISOString(),
              })
            }
            items.sort((a, b) => {
              if (a.kind !== b.kind) return a.kind === 'dir' ? -1 : 1
              return a.name.localeCompare(b.name, 'zh-CN')
            })
            return jsonResp({ root: WS_ROOT, path: rel, items })
          } catch (e) {
            return jsonResp({ error: String(e) }, 500)
          }
        },
      }),
      'dsh-web-workspace: GET /api/dsh-web-workspace/files',
    )

    ctx.effect(() =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-workspace/file',
        methods: ['GET'],
        requestBody: 'buffered',
        fetch: async (req) => {
          const u = new URL(req.url, 'http://localhost')
          const rel = u.searchParams.get('path') || ''
          const dl = u.searchParams.get('download') === '1'
          const abs = resolveSafe(rel)
          if (!abs || !fs.existsSync(abs) || fs.statSync(abs).isDirectory()) {
            return jsonResp({ error: 'file not found' }, 404)
          }
          const base = path.basename(abs)
          if (dl) {
            const buf = fs.readFileSync(abs)
            recordWorkspaceAudit('workspace_download', rel || base, {
              path: rel || base,
              bytes: buf.length,
            })
            return new Response(buf, {
              status: 200,
              headers: {
                'content-type': 'application/octet-stream',
                'content-disposition': `attachment; filename*=UTF-8''${encodeURIComponent(base)}`,
              },
            })
          }
          const ext = path.extname(base).toLowerCase()
          if (!TEXT_EXTS.has(ext) && ext !== '') {
            return jsonResp({ path: rel, name: base, binary: true })
          }
          const buf = fs.readFileSync(abs)
          const truncated = buf.length > 200_000
          const content = buf.subarray(0, 200_000).toString('utf8')
          return jsonResp({ path: rel, name: base, binary: false, truncated, content })
        },
      }),
      'dsh-web-workspace: GET /api/dsh-web-workspace/file',
    )

    ctx.effect(() =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-workspace/mkdir',
        methods: ['POST'],
        requestBody: 'buffered',
        fetch: async (req) => {
          let body = {}
          try { body = await req.json() } catch {}
          const rel = String(body.path || '').trim().replace(/^\/+|\/+$/g, '')
          const abs = resolveSafe(rel)
          if (!rel || !abs || abs === WS_ROOT) return jsonResp({ error: 'invalid path' }, 400)
          fs.mkdirSync(abs, { recursive: true })
          recordWorkspaceAudit('workspace_mkdir', rel, { path: rel })
          const m = rel.match(/^(\d{4}-\d{2})\/([^/]+)$/)
          if (m) {
            const projReadme = path.join(abs, 'README.md')
            if (!fs.existsSync(projReadme)) {
              fs.writeFileSync(projReadme, `# ${m[2]}\n\n- **启动月份**：${m[1]}\n- **进展与交付物**：在此维护项目记录与成果链接。\n`, 'utf8')
            }
            const rootReadme = path.join(WS_ROOT, 'README.md')
            if (fs.existsSync(rootReadme)) {
              const cur = fs.readFileSync(rootReadme, 'utf8')
              const link = `(${m[1]}/${m[2]}/README.md)`
              if (!cur.includes(link)) {
                fs.appendFileSync(rootReadme, `| ${m[1]} | [${m[2]}]${link} | 新建项目 |\n`, 'utf8')
              }
            }
          }
          return jsonResp({ ok: true, path: rel })
        },
      }),
      'dsh-web-workspace: POST /api/dsh-web-workspace/mkdir',
    )

    ctx.effect(() =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-workspace/upload',
        methods: ['POST'],
        requestBody: 'buffered',
        fetch: async (req) => {
          const u = new URL(req.url, 'http://localhost')
          const dirRel = String(u.searchParams.get('path') || '知识收件箱').trim()
          const fileName = path.basename(String(u.searchParams.get('name') || '').trim())
          if (!fileName || fileName.startsWith('.')) return jsonResp({ error: 'invalid filename' }, 400)
          const dirAbs = resolveSafe(dirRel)
          if (!dirAbs) return jsonResp({ error: 'invalid dir' }, 400)
          fs.mkdirSync(dirAbs, { recursive: true })
          const target = resolveSafe(path.join(dirRel, fileName))
          if (!target) return jsonResp({ error: 'invalid target' }, 400)
          const buf = Buffer.from(await req.arrayBuffer())
          fs.writeFileSync(target, buf)
          const savedRel = path.relative(WS_ROOT, target).replace(/\\/g, '/')
          recordWorkspaceAudit('workspace_upload', savedRel, {
            path: savedRel,
            bytes: buf.length,
          })
          return jsonResp({ ok: true, path: savedRel, size: buf.length })
        },
      }),
      'dsh-web-workspace: POST /api/dsh-web-workspace/upload',
    )
  }

  if (ctx.webServer) {
    ctx.on('webserver/index-inject', (table) => {
      table.push({ kind: 'style', placement: 'head', text: WORKSPACE_CSS })
      table.push({ kind: 'script', placement: 'head', text: WORKSPACE_CLIENT_JS })
    })
  }
}
