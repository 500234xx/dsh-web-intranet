// 督办插件浏览器侧（场景插件，跑在 DSH 面板里——平台不管这里长什么样，
// 视觉只对齐 DSH 主题变量）。
// 由 build.mjs 经 esbuild 打包成 lib/client.js 的模块工厂形式。
// 表格用 TanStack Table（@tanstack/react-table）；抽屉/日历自绘，
// 样式走 apply() 注入的 .dws-* 命名空间样式表，跟随 DSH 深浅主题变量。
//
// 接口走 /services/supervision 直连（会话 cookie 与平台共用）;
// 写操作（建单/落实/审批）平台只认 browser 来源，实例内代理身份
// 会被 403，所以页面不经插件 host.js 代理。未建平台会话时 401
// 响应带 login_url，页面引导走一遍平台 OAuth 再回来。
import React, { useEffect, useMemo, useState } from 'react';
import {
    createColumnHelper,
    flexRender,
    getCoreRowModel,
    useReactTable,
} from '@tanstack/react-table';
// 按钮统一用 DSH 自带控件（主题一致）；Select/Textarea/日期该包
// 0.2.2-rc.2 没有导出，走 .dws-in 原生控件（spec 允许原生日期）。
import { Button } from '@deepseek-ai/dsh-client-ui-primitives';
import * as echarts from 'echarts/core';
import { BarChart, LineChart, PieChart } from 'echarts/charts';
import { GridComponent, LegendComponent, TooltipComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';

const NS = 'dsh-web-supervision';
const PANEL_ID = 'dsh-web-supervision';
const API = '/services/supervision/api/supervision';

const COLUMNS = [
    { key: 'assign_date', label: '交办时间' },
    { key: 'title', label: '任务内容' },
    { key: 'accept_criteria', label: '完成标准' },
    { key: 'lead_leader', label: '牵头领导' },
    { key: 'dept_name', label: '责任部门' },
    { key: 'assist_depts', label: '配合部门' },
    { key: 'deadline', label: '完成时限' },
    { key: 'progress', label: '完成情况' },
    { key: 'status', label: '完成状态' },
    { key: 'remark', label: '备注' },
];

const BUILTIN_FIELDS = COLUMNS.map((c) => c.label);
const FLOW_REQUIRED = ['任务内容', '责任部门', '完成时限', '完成状态'];
const SOURCE_NAMES = {
    upload: '上传文件识别', sheet: '表格导入',
    manual: '手工新建', dept: '部门自行申报',
};
const PERIOD_NAMES = { weekly: '周', monthly: '月', quarterly: '季' };
const STAGE_SECTIONS = [
    ['accept', '落实生效'],
    ['completion', '完成销项'],
    ['change', '变更延期'],
    ['assess', '考核'],
];

const STAGE_NAMES = {
    accept_fill: '待落实',
    accept_flow: '落实审批中',
    active: '已生效',
    archived: '已归档',
};

// 状态 → 徽标色调：红=超期/退回，绿=完成/通过，蓝=在办/审批中，
// 琥珀=待办，灰=归档/未分类。
const STAGE_TONES = {
    accept_fill: 'warn', accept_flow: 'info',
    active: 'info', archived: 'muted',
};
const STATUS_TONES = {
    '推进中': 'info', '已完成': 'ok',
    '延期': 'warn', '滞后': 'danger',
};
const LINE_TONES = {
    fill: 'warn', flow: 'info', active: 'info', done: 'ok',
};
const REP_STATE_TONES = { open: 'warn', flow: 'info', done: 'ok' };
const ASSESS_TONES = { flow: 'info', archived: 'muted', rejected: 'danger' };
const CHANGE_TONES = { flow: 'info', approved: 'ok', rejected: 'danger' };
const TODO_TONES = {
    directive: 'warn', accept_fill: 'warn',
    accept_approve: 'info', report_fill: 'info',
    report_approve: 'info', completion_approve: 'info',
    change_approve: 'info', read: 'muted',
};

const ASSESS_STATE_NAMES = {
    flow: '考核审批中', archived: '已归档', rejected: '已退回',
};
const CHANGE_STATE_NAMES = {
    flow: '审批中', approved: '已生效', rejected: '已退回',
};

const REPORT_STATUS_OPTIONS = ['推进中', '已完成', '延期', '滞后'];

const REPORT_STATE_NAMES = {
    open: '待填报',
    flow: '填报审批中',
    done: '已通过',
};

const SCORE_OPTIONS = ['优秀', '良好', '合格', '未完成'];

// 部门线状态（S7）：配合部门线恒 active（只看/补，不走流程）
const LINE_STATUS_NAMES = {
    fill: '待落实', flow: '落实审批中',
    active: '填报中', done: '已完成',
};

// 自定义字段六型（S6）
const CUSTOM_TYPE_NAMES = {
    text: '文本', number: '数字', date: '日期',
    select: '单选', user: '人员', dept: '部门',
};
const CUSTOM_TYPES = Object.keys(CUSTOM_TYPE_NAMES);

// 层级 i 的分组值：field:"dept" 级按责任部门，否则取任务存的分类值
function levelValue(task, lv, i, deptNames) {
    if (lv.field === 'dept') return deptNames[task.dept_id] || '';
    return (task.classify && task.classify[i]) || '';
}

// 筛选匹配：select/dept/user 全等，text 含子串，number/date 全等
function matchCustom(fd, actual, want) {
    if (!want) return true;
    const v = actual == null ? '' : String(actual);
    if (fd.type === 'text') return v.includes(want);
    return v === want;
}

const STEP_ROLE_NAMES = {
    dept_head: '部门负责人',
    lead_leader: '牵头领导',
    issue_leader: '下达领导',
    principal: '主要负责人',
};

const STEP_STATUS_NAMES = {
    pending: '等待',
    active: '待审批',
    approved: '已通过',
    rejected: '已退回',
    read: '已阅',
    voided: '已作废',
};

// ---------- 视觉基建：.dws-* 命名空间样式表（apply 时注入一次）。
// 颜色只锚 DSH 主题变量 + 少量场景语义色；深浅主题由变量自带。
const CSS = `
.dws-root{font-size:14px;line-height:1.65;color:var(--fg-color,#1f2328)}
.dws-root *,.dws-drawer *{box-sizing:border-box}
.dws-pagehead{display:flex;align-items:flex-start;justify-content:space-between;gap:10px;margin:0 0 16px;flex-wrap:wrap}
.dws-title{display:flex;align-items:center;gap:10px}
.dws-title h2{margin:0;font-size:19px;font-weight:700;line-height:1.3}
.dws-sub{font-size:12px;color:var(--fg-muted,#57606a);margin-top:3px;display:flex;gap:6px;align-items:center}
.dws-actions{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.dws-stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(104px,1fr));gap:10px;margin:0 0 14px}
.dws-stat{position:relative;display:flex;flex-direction:column;align-items:flex-start;gap:2px;
    padding:10px 12px;border:1px solid var(--border-color,#d0d7de);border-radius:10px;
    background:var(--bg-color,#fff);cursor:pointer;text-align:left;
    transition:border-color .15s,box-shadow .15s,transform .1s;
    font:inherit;color:inherit}
.dws-stat:hover{border-color:var(--accent,#2563eb)}
.dws-stat.on{border-color:var(--accent,#2563eb);box-shadow:inset 0 0 0 1px var(--accent,#2563eb);
    background:rgba(37,99,235,.06)}
.dws-stat-num{font-size:20px;font-weight:700;line-height:1.25;font-variant-numeric:tabular-nums}
.dws-stat-num.bad{color:#d1242f}
.dws-stat-num.warn{color:#9a6700}
.dws-stat-label{font-size:11px;color:var(--fg-muted,#57606a)}
.dws-toolbar{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:0 0 12px}
.dws-card{border:1px solid var(--border-color,#d0d7de);border-radius:12px;
    background:var(--bg-color,#fff);box-shadow:0 1px 2px rgba(31,35,40,.05);
    margin:0 0 14px;overflow:hidden}
.dws-card-head{display:flex;align-items:center;gap:8px;padding:10px 14px;
    cursor:pointer;user-select:none;flex-wrap:wrap}
.dws-card-head.static{cursor:default}
.dws-card-title{font-weight:600;font-size:14px}
.dws-card-body{padding:0 14px 14px}
.dws-count{font-size:12px;color:var(--fg-muted,#57606a);font-weight:400}
.dws-caret{color:var(--fg-muted,#57606a);font-size:11px;transition:transform .15s;display:inline-block;width:12px}
.dws-pill{display:inline-flex;align-items:center;gap:4px;padding:1px 9px;border-radius:999px;
    font-size:11px;font-weight:500;line-height:18px;white-space:nowrap}
.dws-pill.muted{background:var(--bg-muted,#eff1f3);color:var(--fg-muted,#57606a)}
.dws-pill.info{background:rgba(9,105,218,.10);color:#0969da}
.dws-pill.ok{background:rgba(26,127,55,.11);color:#1a7f37}
.dws-pill.warn{background:rgba(191,143,0,.16);color:#9a6700}
.dws-pill.danger{background:rgba(209,36,47,.09);color:#d1242f}
.dws-code{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;
    background:var(--bg-muted,#eff1f3);border-radius:6px;padding:1px 7px;white-space:nowrap}
.dws-lab{display:block;font-size:12px;color:var(--fg-muted,#57606a);margin:0 0 4px;font-weight:500}
.dws-fld{margin:0 0 10px}
.dws-in{width:100%;padding:6px 10px;border:1px solid var(--border-color,#d0d7de);border-radius:8px;
    background:var(--bg-color,#fff);color:var(--fg-color,#1f2328);font-size:13px;font-family:inherit}
.dws-in:focus{outline:2px solid rgba(37,99,235,.35);outline-offset:-1px;border-color:var(--accent,#2563eb)}
.dws-in.auto{width:auto}
textarea.dws-in{min-height:44px;resize:vertical;line-height:1.55}
.dws-err{color:#d1242f;font-size:12px;margin:6px 0}
.dws-mini{padding:2px 10px;font-size:12px;border:1px solid var(--border-color,#d0d7de);border-radius:6px;
    background:var(--bg-color,#fff);cursor:pointer;color:var(--fg-color,#1f2328);font-family:inherit}
.dws-mini:hover{border-color:var(--accent,#2563eb);color:var(--accent,#2563eb)}
.dws-table{width:100%;border-collapse:collapse;font-size:13px}
.dws-table th{text-align:left;padding:8px 10px;font-size:12px;font-weight:600;
    color:var(--fg-muted,#57606a);border-bottom:1px solid var(--border-color,#d0d7de);
    background:var(--bg-color,#fff);white-space:nowrap}
.dws-table td{padding:8px 10px;border-bottom:1px solid var(--border-color,#e7ecf0);vertical-align:top}
.dws-row{cursor:pointer;transition:background .1s}
.dws-row:hover{background:var(--bg-muted,#f6f8fa)}
.dws-group td{background:var(--bg-muted,#f6f8fa);font-weight:600;font-size:12.5px;
    border-bottom:1px solid var(--border-color,#d0d7de)}
.dws-detail-td{background:var(--bg-muted,#fafbfc);padding:12px 14px;border-bottom:1px solid var(--border-color,#d0d7de)}
.dws-late{color:#d1242f}
.dws-empty{padding:20px;text-align:center;color:var(--fg-muted,#57606a);font-size:13px}
.dws-attn{border:1px solid rgba(209,36,47,.35);background:rgba(209,36,47,.05);
    border-radius:12px;padding:10px 14px;margin:0 0 12px}
.dws-attn-title{font-weight:600;font-size:13px;display:flex;align-items:center;gap:6px;color:#d1242f}
.dws-attn-item{font-size:13px;margin-top:5px;line-height:1.6}
.dws-todo{display:flex;align-items:center;gap:8px;padding:7px 10px;
    border:1px solid var(--border-color,#e4e9ee);border-radius:8px;margin-top:8px;
    font-size:13px;flex-wrap:wrap}
.dws-todo-text{flex:1;min-width:200px;line-height:1.5}
.dws-chip{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--border-color,#d0d7de);
    border-radius:8px;padding:3px 10px;font-size:13px;cursor:pointer;user-select:none;
    background:var(--bg-color,#fff);margin:0 6px 6px 0;transition:all .12s}
.dws-chip:hover{border-color:var(--accent,#2563eb)}
.dws-chip.on{border-color:var(--accent,#2563eb);background:rgba(37,99,235,.07)}
.dws-chip input{margin:0;accent-color:var(--accent,#2563eb)}
.dws-kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));
    gap:4px 16px;margin:10px 0;font-size:12.5px}
.dws-kv-k{color:var(--fg-muted,#57606a)}
.dws-sec{display:flex;align-items:center;gap:6px;font-size:13px;font-weight:600;margin:12px 0 6px}
.dws-drawer{position:fixed;top:0;right:0;bottom:0;width:420px;
    background:var(--bg-color,#fff);border-left:1px solid var(--border-color,#d0d7de);
    box-shadow:-8px 0 24px rgba(31,35,40,.14);z-index:1000;
    display:flex;flex-direction:column}
.dws-drawer.wide{width:760px}
.dws-drawer.mid{width:520px}
.dws-drawer-head{display:flex;align-items:center;justify-content:space-between;gap:8px;
    padding:14px 16px;border-bottom:1px solid var(--border-color,#e7ecf0)}
.dws-drawer-head h3{margin:0;font-size:15px;font-weight:700}
.dws-drawer-body{flex:1;overflow-y:auto;padding:14px 16px}
.dws-drawer-foot{padding:12px 16px;border-top:1px solid var(--border-color,#e7ecf0);
    display:flex;gap:8px;align-items:center}
.dws-tl{margin:6px 0 0;display:flex;flex-direction:column}
.dws-tl-item{position:relative;padding:0 0 12px 24px;margin-left:9px;
    border-left:2px solid var(--border-color,#d0d7de);font-size:12.5px}
.dws-tl-item:last-child{padding-bottom:2px}
.dws-tl-item:before{content:'';position:absolute;left:-7px;top:3px;width:10px;height:10px;
    border-radius:50%;background:var(--border-color,#c6cfd6);border:2px solid var(--bg-color,#fff)}
.dws-tl-item.done:before{background:#1a7f37}
.dws-tl-item.act:before{background:var(--accent,#2563eb);box-shadow:0 0 0 3px rgba(37,99,235,.2)}
.dws-tl-item.rej:before{background:#d1242f;box-shadow:0 0 0 3px rgba(209,36,47,.15)}
.dws-tl-cm{color:var(--fg-muted,#57606a);margin-top:1px}
.dws-charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:14px}
.dws-chart-title{font-weight:600;font-size:13px;margin-bottom:6px}
.dws-cal{display:grid;grid-template-columns:repeat(7,1fr);gap:4px;font-size:12px;margin-top:4px}
.dws-cal-h{text-align:center;color:var(--fg-muted,#57606a);font-size:11px;padding:2px 0}
.dws-cal-d{text-align:center;padding:5px 0;border-radius:8px;border:1px solid transparent}
.dws-cal-d.has{cursor:pointer;background:rgba(209,36,47,.07);border-color:rgba(209,36,47,.28)}
.dws-cal-d.has:hover{background:rgba(209,36,47,.14)}
.dws-cal-d.on{background:var(--accent,#2563eb);color:#fff}
.dws-cal-n{font-size:10px;color:#d1242f;font-weight:600;margin-left:2px}
.dws-cal-d.on .dws-cal-n{color:#fff}
.dws-info{font-size:12px;padding:6px 10px;margin:4px 0;border-radius:8px;
    background:rgba(9,105,218,.07)}
.dws-directive{font-size:12px;padding:6px 10px;margin:4px 0;border-radius:8px;
    background:rgba(191,143,0,.10);border:1px solid rgba(191,143,0,.25)}
.dws-subcard{border:1px solid var(--border-color,#e4e9ee);border-radius:10px;
    padding:10px 12px;margin-bottom:8px}
.dws-muted{color:var(--fg-muted,#57606a)}
`;

// 部门名显示是面板必需数据（行/筛选/建单都靠它），实例代理经
// hub 链路偶发瞬断——失败静默会把整表退化成裸部门 ID（s1 浏览器
// 断言三轮撞上两次）。三次退避重试，仍拿不到才放弃。
async function fetchOrg(names, users) {
    for (let i = 0; i < 3; i++) {
        try {
            const r = await fetch('api/dsh-web-supervision/org',
                { credentials: 'same-origin' })
            if (r.ok) {
                const b = await r.json()
                if (!b) return
                names(Object.fromEntries(
                    (b.departments || []).map((d) => [d.id, d.name])))
                const s = new Set()
                for (const d of b.departments || []) {
                    for (const u of d.members || []) s.add(u)
                    for (const u of Object.values(d.roles || {})) if (u) s.add(u)
                }
                if (b.principal) s.add(b.principal)
                for (const u of b.inspectors || []) s.add(u)
                users([...s].sort())
                return
            }
        } catch { /* 瞬断：退避后重试 */ }
        await new Promise((res) => setTimeout(res, i ? 1500 : 300))
    }
}

async function api(path, opts) {
    const r = await fetch(`${API}${path}`, {
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        ...opts,
    });
    const body = await r.json().catch(() => ({}));
    if (!r.ok) {
        throw Object.assign(
            new Error(body.error || `HTTP ${r.status}`),
            {
                status: r.status,
                loginUrl: r.status === 401
                    ? body.login_url || '/services/supervision/oauth_login'
                    : body.login_url,
            },
        );
    }
    return body;
}

function Field({ label, children }) {
    return (
        <div className="dws-fld">
            <span className="dws-lab">{label}</span>
            {children}
        </div>
    );
}

function Pill({ tone, children, testid, style }) {
    return (
        <span className={`dws-pill ${tone || 'muted'}`}
            data-testid={testid} style={style}>{children}</span>
    );
}

function Section({ children }) {
    return <div className="dws-sec">{children}</div>;
}

// 抽屉骨架：头（标题+关闭）/可滚体/尾（动作条）。
// 根节点带 kind 宽度类与 testid。
function Drawer({ title, kind, testid, onClose, children, foot, width }) {
    return (
        <div className={`dws-drawer ${kind || ''}`} data-testid={testid}
            style={width ? { width } : undefined}>
            <div className="dws-drawer-head">
                <h3>{title}</h3>
                <button className="dws-mini" onClick={onClose} aria-label="close">✕</button>
            </div>
            <div className="dws-drawer-body">{children}</div>
            {foot && <div className="dws-drawer-foot">{foot}</div>}
        </div>
    );
}

function CreateDrawer({ t, categories, onClose, onCreated, me, deptNames: deptNamesProp }) {
    const declaring = !me?.inspector;
    const [depts, setDepts] = useState(null);
    const [form, setForm] = useState({
        category_id: categories[0]?.id, assign_date: '', title: '',
        dept_id: '', lead_leader: '', dept_admin: '', dept_head: '',
        issue_leader: '', principal: '', executor: '',
        deadline: '', progress: '', status: '推进中', remark: '',
    });
    // S7 多责任部门：resp 勾选集 / "各部门" / 配合部门勾选集
    const [resp, setResp] = useState([]);
    const [allDepts, setAllDepts] = useState(false);
    const [assist, setAssist] = useState([]);
    const [err, setErr] = useState(null);
    const [busy, setBusy] = useState(false);
    const [classify, setClassify] = useState({});
    const [extra, setExtra] = useState({});
    const [org, setOrg] = useState(null);
    const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
    // 字段显隐/必填随所选类别配置（角色字段属流程不受限）
    const curCat = categories.find((c) => c.id === Number(form.category_id));
    const cols = curCat?.config?.columns || BUILTIN_FIELDS;
    const req = curCat?.config?.required || [];
    const levels = curCat?.config?.levels || [];
    const cfields = curCat?.config?.custom_fields || [];
    const show = (label) => cols.includes(label);
    const star = (label) => (req.includes(label) ? ' *' : '');

    useEffect(() => {
        // 申报模式：部门管理员只能申报本部门，名单由 me+面板部门名凑
        if (declaring) {
            setDepts({
                departments: (me?.dept_admin_of || []).map(
                    (id) => ({ id, name: deptNamesProp?.[id] || `#${id}`, enabled: true })),
            });
        } else {
            api('/depts').then((b) => setDepts(b)).catch((e) => setErr(e.message));
        }
        // 人员型自定义字段的候选名单（登录即可查组织）
        fetch('/services/supervision/api/org', { credentials: 'same-origin' })
            .then((r) => (r.ok ? r.json() : null))
            .then((b) => b && setOrg(b)).catch(() => {});
    }, []);
    const deptNames = Object.fromEntries(
        (depts?.departments || []).map((d) => [d.id, d.name]));
    const orgUsers = (() => {
        const s = new Set();
        for (const d of org?.departments || []) {
            for (const u of d.members || []) s.add(u);
            for (const u of Object.values(d.roles || {})) if (u) s.add(u);
        }
        if (org?.principal) s.add(org.principal);
        for (const u of org?.inspectors || []) s.add(u);
        return [...s].sort();
    })();
    const toggleId = (list, setList, id) =>
        setList(list.includes(id)
            ? list.filter((x) => x !== id) : [...list, id]);
    // 只选一个责任部门时角色字段仍可手改（与旧行为一致）；多选
    // 时各部门角色由后端按 dept_roles 带出
    const effResp = allDepts
        ? (depts?.departments || []).filter((d) => d.enabled).map((d) => d.id)
        : resp;
    const single = !allDepts && resp.length === 1;
    useEffect(() => {
        if (declaring && resp.length === 0 && (me?.dept_admin_of || []).length > 0) {
            setResp([me.dept_admin_of[0]]);
        }
    }, [declaring, me, resp.length]);
    const submit = async () => {
        setBusy(true); setErr(null);
        try {
            if (declaring && resp.length !== 1) {
                throw new Error(t('declOneDept'));
            }
            const body = { ...form };
            if (allDepts) {
                body.all_depts = true;
            } else {
                body.dept_ids = resp;
            }
            delete body.dept_id;
            if (!single) {
                // 多部门：各线角色由部门自带，不带主部门角色覆盖
                delete body.lead_leader;
                delete body.dept_admin;
                delete body.dept_head;
            }
            if (assist.length) body.assist_dept_ids = assist;
            if (levels.length) {
                // classify 与 levels 位置对齐；field:"dept" 级由后端
                // 按责任部门带出，这里只收自填级
                body.classify = levels.map(
                    (lv, i) => (lv.field ? '' : (classify[i] || '')));
            }
            const ex = {};
            for (const fd of cfields) {
                if (extra[fd.key] !== '' && extra[fd.key] != null) {
                    ex[fd.key] = extra[fd.key];
                }
            }
            if (Object.keys(ex).length) body.extra = ex;
            await api('/tasks', { method: 'POST', body: JSON.stringify(body) });
            onCreated();
        } catch (e) { setErr(e.message); } finally { setBusy(false); }
    };
    return (
        <Drawer testid="sup-drawer"
            title={declaring ? t('declareTask') : t('createTask')}
            onClose={onClose}
            foot={<>
                <Button variant="primary" disabled={busy} onClick={submit}>{t('submit')}</Button>
                <Button variant="outline" onClick={onClose}>{t('cancel')}</Button>
            </>}>
            <Field label={t('category')}>
                <select className="dws-in" value={form.category_id} onChange={set('category_id')}>
                    {categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                </select>
            </Field>
            {show('交办时间') && <Field label={t('assignDate') + star('交办时间')}><input type="date" className="dws-in" value={form.assign_date} onChange={set('assign_date')} /></Field>}
            <Field label={t('title')}><textarea className="dws-in" style={{ minHeight: 64 }} value={form.title} onChange={set('title')} /></Field>
            <Field label={t('dept')}>
                <div data-testid="sup-resp-depts">
                    {!declaring && (
                        <label className={`dws-chip ${allDepts ? 'on' : ''}`}>
                            <input type="checkbox" checked={allDepts}
                                data-testid="sup-all-depts"
                                onChange={(e) => setAllDepts(e.target.checked)} />
                            {t('allDepts')}
                        </label>
                    )}
                    {!allDepts && (depts?.departments || []).map((d) => (
                        <label key={d.id}
                            className={`dws-chip ${resp.includes(d.id) ? 'on' : ''}`}>
                            <input type="checkbox" checked={resp.includes(d.id)}
                                data-testid={`sup-resp-${d.id}`}
                                onChange={() => {
                                    const next = resp.includes(d.id)
                                        ? resp.filter((x) => x !== d.id)
                                        : [...resp, d.id];
                                    setResp(next);
                                    // 恰好一个时带出该部门角色供修改
                                    if (next.length === 1) {
                                        const dd = (depts?.departments || [])
                                            .find((x) => x.id === next[0]);
                                        setForm({
                                            ...form,
                                            dept_admin: dd?.roles?.admin || '',
                                            dept_head: dd?.roles?.head || '',
                                            lead_leader: dd?.roles?.leader || '',
                                            principal: depts?.principal || '',
                                        });
                                    }
                                }} />
                            {d.name}
                        </label>
                    ))}
                </div>
            </Field>
            {single && !declaring && (
                <>
                    <Field label={t('deptAdmin')}><input className="dws-in" value={form.dept_admin} onChange={set('dept_admin')} /></Field>
                    <Field label={t('deptHead')}><input className="dws-in" value={form.dept_head} onChange={set('dept_head')} /></Field>
                    <Field label={t('leadLeader')}><input className="dws-in" value={form.lead_leader} onChange={set('lead_leader')} /></Field>
                </>
            )}
            {!single && effResp.length > 0 && (
                <div className="dws-info" data-testid="sup-resp-roles">
                    {effResp.map((id) => {
                        const d = (depts?.departments || []).find((x) => x.id === id);
                        return d ? (
                            <div key={id}>
                                {d.name}：{d.roles?.admin || '—'} / {d.roles?.head || '—'} / {d.roles?.leader || '—'}
                            </div>
                        ) : null;
                    })}
                </div>
            )}
            {!declaring && (
                <Field label={t('assistDepts')}>
                    <div data-testid="sup-assist-depts">
                        {(depts?.departments || []).filter((d) => !effResp.includes(d.id)).map((d) => (
                            <label key={d.id}
                                className={`dws-chip ${assist.includes(d.id) ? 'on' : ''}`}>
                                <input type="checkbox" checked={assist.includes(d.id)}
                                    data-testid={`sup-assist-${d.id}`}
                                    onChange={() => toggleId(assist, setAssist, d.id)} />
                                {d.name}
                            </label>
                        ))}
                    </div>
                </Field>
            )}
            {!declaring && (
                <Field label={t('issueLeader')}><input className="dws-in" value={form.issue_leader} onChange={set('issue_leader')} /></Field>
            )}
            {!declaring && (
                <Field label={t('principal')}><input className="dws-in" value={form.principal} onChange={set('principal')} /></Field>
            )}
            <Field label={t('deadline')}><input type="date" className="dws-in" value={form.deadline} onChange={set('deadline')} /></Field>
            {show('完成情况') && <Field label={t('progress') + star('完成情况')}><input className="dws-in" value={form.progress} onChange={set('progress')} data-testid="sup-create-progress" /></Field>}
            {show('备注') && <Field label={t('remark') + star('备注')}><input className="dws-in" value={form.remark} onChange={set('remark')} /></Field>}
            {levels.map((lv, i) => !lv.field && (
                <Field key={i} label={lv.name}>
                    <input className="dws-in" value={classify[i] || ''}
                        data-testid={`sup-cl-${i}`}
                        onChange={(e) => setClassify({ ...classify, [i]: e.target.value })} />
                </Field>
            ))}
            {cfields.map((fd) => (
                <Field key={fd.key} label={fd.label + (fd.required ? ' *' : '')}>
                    <CustomInput fd={fd} value={extra[fd.key] || ''} deptNames={deptNames}
                        orgUsers={orgUsers} testid={`sup-x-${fd.key}`}
                        onChange={(v) => setExtra({ ...extra, [fd.key]: v })} />
                </Field>
            ))}
            {err && <div className="dws-err">{err}</div>}
        </Drawer>
    );
}

// 落实表单：部门管理员填执行人/完成标准/完成时限/反馈频率后提交，
// 触发按类别配置生成审批步骤（退回后同一表单重新提交开新一轮）
function AcceptForm({ task, line, t, onDone }) {
    // line 是部门线（S7）：单部门任务 = 主责任部门线
    const [form, setForm] = useState({
        executor: line?.executor || task.executor || '',
        accept_criteria: line?.accept_criteria || task.accept_criteria || '',
        deadline: line?.deadline || task.deadline || '',
        feedback_freq: line?.feedback_freq || task.feedback_freq || '',
    });
    const [err, setErr] = useState(null);
    const [busy, setBusy] = useState(false);
    const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
    const submit = async () => {
        setBusy(true); setErr(null);
        try {
            const body = { ...form };
            if (line) body.dept_id = line.dept_id;
            await api(`/tasks/${task.id}/accept`, {
                method: 'POST', body: JSON.stringify(body),
            });
            onDone();
        } catch (e) { setErr(e.message); } finally { setBusy(false); }
    };
    return (
        <div className="dws-subcard" data-testid="sup-accept-form">
            {line && <div className="dws-lab" style={{ marginBottom: 8 }}>{line.dept_name}</div>}
            <Field label={t('executor')}><input className="dws-in" value={form.executor} onChange={set('executor')} /></Field>
            <Field label={t('acceptCriteria')}><textarea className="dws-in" value={form.accept_criteria} onChange={set('accept_criteria')} /></Field>
            <Field label={t('deadline')}><input type="date" className="dws-in" value={form.deadline} onChange={set('deadline')} /></Field>
            <Field label={t('feedbackFreq')}><input className="dws-in" value={form.feedback_freq} onChange={set('feedback_freq')} placeholder={t('feedbackFreqPh')} /></Field>
            {err && <div className="dws-err">{err}</div>}
            <Button variant="primary" disabled={busy} onClick={submit} data-testid="sup-accept-submit">{t('acceptSubmit')}</Button>
        </div>
    );
}

// 审批操作：当前步骤审批人可通过/退回（退回必须填意见）；
// 销项步骤在类别配置评分时必须选评分档
function ApproveBox({ step, t, onDone, scoreRequired, principal }) {
    const [comment, setComment] = useState('');
    const [score, setScore] = useState('');
    const [included, setIncluded] = useState(true);
    const [err, setErr] = useState(null);
    const [busy, setBusy] = useState(false);
    const isCompletion = step.stage === 'completion';
    // 主要负责人步：同人合并时按实际审批人识别
    const principalStep = step.stage === 'accept'
        && (step.role === 'principal' || step.approver === principal);
    const act = async (action) => {
        setBusy(true); setErr(null);
        try {
            const body = { action, comment, score };
            if (principalStep && !included) {
                body.included = false;
            }
            await api(`/steps/${step.id}`, {
                method: 'POST',
                body: JSON.stringify(body),
            });
            onDone();
        } catch (e) { setErr(e.message); } finally { setBusy(false); }
    };
    return (
        <div className="dws-subcard" data-testid="sup-approve-box">
            <div className="dws-lab" style={{ marginBottom: 6 }}>
                {t('myStep')}：{STEP_ROLE_NAMES[step.role] || step.role}
                {isCompletion ? `（${t('completionStage')}）` : ''}
            </div>
            {principalStep && (
                <label style={{ display: 'block', fontSize: 13, marginBottom: 6 }}
                    data-testid="sup-include-check">
                    <input type="checkbox" checked={included}
                        onChange={(e) => setIncluded(e.target.checked)} />
                    {' '}{t('includeInSup')}
                </label>
            )}
            {isCompletion && scoreRequired && (
                <Field label={t('score')}>
                    <select className="dws-in" value={score} onChange={(e) => setScore(e.target.value)} data-testid="sup-score">
                        <option value="">{t('pickScore')}</option>
                        {SCORE_OPTIONS.map((o) => <option key={o} value={o}>{o}</option>)}
                    </select>
                </Field>
            )}
            <Field label={t('comment')}>
                <input className="dws-in" value={comment} onChange={(e) => setComment(e.target.value)} />
            </Field>
            {err && <div className="dws-err">{err}</div>}
            <div style={{ display: 'flex', gap: 8 }}>
                <Button variant="primary" disabled={busy} onClick={() => act('approve')} data-testid="sup-approve">{t('approve')}</Button>
                <Button variant="outline" disabled={busy} onClick={() => act('reject')} data-testid="sup-reject">{t('reject')}</Button>
            </div>
        </div>
    );
}

// 配合部门补充本部门进展：不走审批，追加到本部门线（S7）
function DirectiveForm({ task, t, onDone }) {
    const [text, setText] = useState('');
    const [err, setErr] = useState(null);
    const submit = async () => {
        setErr(null);
        try {
            await api(`/tasks/${task.id}/directives`, {
                method: 'POST', body: JSON.stringify({ text }),
            });
            onDone();
        } catch (e) { setErr(e.message); }
    };
    return (
        <div style={{ margin: '8px 0' }} data-testid="sup-directive-form">
            <div style={{ display: 'flex', gap: 6 }}>
                <input className="dws-in" value={text} placeholder={t('directivePh')}
                    onChange={(e) => setText(e.target.value)} />
                <Button variant="outline" onClick={submit}
                    data-testid="sup-directive-add">{t('addDirective')}</Button>
            </div>
            {err && <span className="dws-err"> {err}</span>}
        </div>
    );
}

function NoteForm({ task, line, t, onDone }) {
    const [note, setNote] = useState('');
    const [err, setErr] = useState(null);
    const [busy, setBusy] = useState(false);
    const submit = async () => {
        setBusy(true); setErr(null);
        try {
            await api(`/tasks/${task.id}/notes`, {
                method: 'POST',
                body: JSON.stringify({ note, dept_id: line?.dept_id }),
            });
            onDone();
        } catch (e) { setErr(e.message); } finally { setBusy(false); }
    };
    return (
        <div data-testid="sup-note-form" style={{ marginTop: 6 }}>
            <div style={{ display: 'flex', gap: 6 }}>
                <input className="dws-in" value={note} placeholder={t('assistNotePh')}
                    data-testid="sup-note-input"
                    onChange={(e) => setNote(e.target.value)} />
                <button className="dws-mini" disabled={busy || !note.trim()}
                    onClick={submit} data-testid="sup-note-submit">
                    {t('assistNote')}
                </button>
            </div>
            {err && <div className="dws-err">{err}</div>}
        </div>
    );
}

// 变更/延期申请（S9）：部门线执行人对本线提出新标准或新时限，
// 至少填一项 + 理由必填；走类别 change.steps 审批
function ChangeForm({ task, line, t, onDone }) {
    const [form, setForm] = useState({
        new_criteria: '', new_deadline: '', reason: '',
    });
    const [err, setErr] = useState(null);
    const [busy, setBusy] = useState(false);
    const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
    const submit = async () => {
        setBusy(true); setErr(null);
        try {
            await api(`/tasks/${task.id}/changes`, {
                method: 'POST',
                body: JSON.stringify({ ...form, dept_id: line.dept_id }),
            });
            onDone();
        } catch (e) { setErr(e.message); } finally { setBusy(false); }
    };
    return (
        <div className="dws-subcard" data-testid={`sup-change-form-${line.dept_id}`}>
            <div className="dws-lab" style={{ marginBottom: 8 }}>
                {line.dept_name} · {t('submitChange')}
            </div>
            <Field label={t('newCriteria')}>
                <input className="dws-in" value={form.new_criteria}
                    data-testid="sup-change-criteria"
                    onChange={set('new_criteria')} />
            </Field>
            <Field label={t('newDeadline')}>
                <input type="date" className="dws-in" value={form.new_deadline}
                    data-testid="sup-change-deadline"
                    onChange={set('new_deadline')} />
            </Field>
            <Field label={`${t('changeReason')} *`}>
                <input className="dws-in" value={form.reason}
                    data-testid="sup-change-reason"
                    onChange={set('reason')} />
            </Field>
            {err && <div className="dws-err">{err}</div>}
            <Button variant="primary" disabled={busy}
                onClick={submit} data-testid="sup-change-submit">
                {t('submitChange')}
            </Button>
        </div>
    );
}

// 查阅步骤：进待阅不卡流程，点"已阅"消失
function ReadBox({ step, t, onDone }) {
    const [busy, setBusy] = useState(false);
    const [err, setErr] = useState(null);
    const mark = async () => {
        setBusy(true); setErr(null);
        try {
            await api(`/steps/${step.id}`, {
                method: 'POST', body: JSON.stringify({ action: 'read' }),
            });
            onDone();
        } catch (e) { setErr(e.message); } finally { setBusy(false); }
    };
    return (
        <div data-testid="sup-read-box" style={{ margin: '8px 0' }}>
            {err && <div className="dws-err">{err}</div>}
            <Button variant="outline" disabled={busy} onClick={mark} data-testid="sup-read">{t('markRead')}</Button>
        </div>
    );
}

// 填报表单：执行人填完成状态/完成情况/形象进度；选"延期"必须填延期情况
let _uiWorkspace = null;
let _workspaces = null;

const openAgentSession = async (prompt) => {
    // 草稿只能写进绑定工作区的会话：startSession(undefined) 在无
    // 工作区环境直接拒绝，未分组会话的输入框又被工作区选择器占住。
    // 先确保默认工作区存在，再走 startSession 的建会话+灌草稿路径。
    try {
        let ws = await (_workspaces?.initializeDefault?.()
            .catch?.(() => undefined) ?? Promise.resolve(undefined));
        if (!ws && _uiWorkspace?.listDirectory) {
            const home = await _uiWorkspace.listDirectory();
            if (home?.path) {
                ws = await _workspaces?.create?.({ path: home.path });
            }
        }
        if (ws?.workspaceId) {
            _uiWorkspace?.startSession(ws.workspaceId, {
                prompt, whenDraftExists: 'replace',
            });
            return;
        }
    } catch (e) {
        console.warn('[sup] workspace init failed', e);
    }
    _uiWorkspace?.startSession(undefined, {
        prompt, whenDraftExists: 'replace',
    });
};


function SimilarBox({ task, t, onDone }) {
    const cands = task.similar_candidates || [];
    const links = task.links || [];
    const [other, setOther] = useState('');
    return (
        <div data-testid="sup-similar" style={{ marginTop: 8 }}>
            <Section>{t('similar')}</Section>
            {cands.map((c) => (
                <div key={c.id} data-testid={`sup-sim-${c.id}`}
                    className="dws-todo">
                    <span className="dws-code">{c.other_code || `#${c.other_id}`}</span>
                    <span className="dws-todo-text">{c.reason}</span>
                    <button className="dws-mini"
                        data-testid={`sup-sim-ok-${c.id}`}
                        onClick={() => api(
                            `/tasks/${task.id}/similar/${c.other_id}`, {
                                method: 'POST',
                                body: JSON.stringify({ action: 'confirm' }),
                            }).then(onDone)}>{t('simConfirm')}</button>
                    <button className="dws-mini"
                        data-testid={`sup-sim-no-${c.id}`}
                        onClick={() => api(
                            `/tasks/${task.id}/similar/${c.other_id}`, {
                                method: 'POST',
                                body: JSON.stringify({ action: 'dismiss' }),
                            }).then(onDone)}>{t('simDismiss')}</button>
                </div>
            ))}
            {links.map((l) => (
                <div key={l.task_id} data-testid={`sup-linked-${l.task_id}`}
                    className="dws-todo">
                    <span className="dws-todo-text">
                        {t('linked')} <span className="dws-code">{l.code || `#${l.task_id}`}</span> {l.title}
                    </span>
                    <button className="dws-mini"
                        data-testid={`sup-unlink-${l.task_id}`}
                        onClick={() => api(`/tasks/${task.id}/links/${l.task_id}`, {
                            method: 'DELETE',
                        }).then(onDone)}>{t('unlink')}</button>
                </div>
            ))}
            <div style={{ display: 'flex', gap: 6, marginTop: 6 }}>
                <input className="dws-in" style={{ width: 160 }} placeholder={t('linkById')}
                    value={other} data-testid="sup-link-input"
                    onChange={(e) => setOther(e.target.value)} />
                <button className="dws-mini" data-testid="sup-link-add"
                    onClick={() => api(`/tasks/${task.id}/links`, {
                        method: 'POST',
                        body: JSON.stringify(
                            /^\d+$/.test(other.trim())
                                ? { other_id: Number(other.trim()) }
                                : { other_code: other.trim() }),
                    }).then(onDone).catch(() => {})}>{t('linkAdd')}</button>
            </div>
        </div>
    );
}

function AssessForm({ task, t, onDone, onClose }) {
    const [note, setNote] = useState('');
    const [file, setFile] = useState(null);
    const [err, setErr] = useState(null);
    const submit = async () => {
        setErr(null);
        let fileData = null;
        if (file) {
            const buf = await file.arrayBuffer();
            const bytes = new Uint8Array(buf);
            let bin = '';
            for (let i = 0; i < bytes.length; i += 8192) {
                bin += String.fromCharCode(...bytes.subarray(i, i + 8192));
            }
            fileData = btoa(bin);
        }
        try {
            await api(`/tasks/${task.id}/assess`, {
                method: 'POST',
                body: JSON.stringify({
                    note, file_name: file ? file.name : null,
                    file_data: fileData,
                }),
            });
            setNote(''); setFile(null); onDone();
        } catch (e) { setErr(e.message); }
    };
    return (
        <div className="dws-subcard" data-testid="sup-assess-form">
            <div className="dws-lab" style={{ marginBottom: 8 }}>{t('assessGo')}</div>
            <Field label={t('assessNote')}>
                <input className="dws-in" value={note} data-testid="sup-assess-note"
                    onChange={(e) => setNote(e.target.value)} />
            </Field>
            <Field label="附件">
                <input type="file" className="dws-in" data-testid="sup-assess-file"
                    onChange={(e) => setFile(e.target.files[0] || null)} />
            </Field>
            {err && <div className="dws-err">{err}</div>}
            <div style={{ display: 'flex', gap: 8 }}>
                <Button variant="primary" onClick={submit}
                    data-testid="sup-assess-submit">{t('assessGo')}</Button>
                <Button variant="outline" onClick={onClose}>{t('cancel')}</Button>
            </div>
        </div>
    );
}

function ReportForm({ report, t, directive, links, onDone }) {
    const [form, setForm] = useState(() => {
        const base = {
            report_status: '推进中', progress_note: '',
            progress_pct: '', delay_note: '',
        };
        if (!report.draft) return base;
        try {
            const d = JSON.parse(report.draft);
            for (const k of Object.keys(base)) {
                if (d[k] !== undefined && d[k] !== null) base[k] = String(d[k]);
            }
        } catch (e) { /* 坏草稿按空白处理 */ }
        return base;
    });
    const askAgent = () => openAgentSession([
        '请帮我起草督办任务的进展填报。步骤：',
        `1. 用 sup_task_detail 工具读取任务 id=${report.task_id} 的详情和历次进展；`,
        '2. 根据上面的材料起草本期进展（完成情况/进展说明/进度百分比/延期说明）；',
        `3. 用 sup_report_draft 工具把草稿写进填报 id=${report.id}（report_id=${report.id}）。`,
        '写好后告诉我，我会回督办页面检查后自己提交——不要替我提交。',
    ].join('\n'));
    const [err, setErr] = useState(null);
    const [busy, setBusy] = useState(false);
    const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
    const submit = async () => {
        setBusy(true); setErr(null);
        try {
            await api(`/reports/${report.id}/submit`, {
                method: 'POST',
                body: JSON.stringify({
                    ...form,
                    progress_pct: form.progress_pct === '' ? null : Number(form.progress_pct),
                }),
            });
            onDone();
        } catch (e) { setErr(e.message); } finally { setBusy(false); }
    };
    return (
        <div className="dws-subcard" data-testid="sup-report-form">
            <div style={{ fontWeight: 600, marginBottom: 6, display: 'flex', gap: 8, alignItems: 'center' }}>
                {t('reportTitle')} {report.period_start} ~ {report.period_end}
                {report.late && <Pill tone="danger">{t('late')}</Pill>}
            </div>
            {(links || []).map((l) => l.latest && (
                <div key={l.task_id} className="dws-info" data-testid={`sup-link-${l.task_id}`}>
                    {t('linkedLatest')} {l.title}（{l.code}）：
                    {l.latest.progress_note}
                    {l.latest.progress_pct != null && ` ${l.latest.progress_pct}%`}
                    <button className="dws-mini" style={{ marginLeft: 8 }}
                        data-testid={`sup-cite-${l.task_id}`}
                        onClick={() => setForm({
                            ...form,
                            progress_note: l.latest.progress_note || form.progress_note,
                            progress_pct: l.latest.progress_pct != null
                                ? String(l.latest.progress_pct) : form.progress_pct,
                        })}>{t('cite')}</button>
                </div>
            ))}
            {directive && (
                <div className="dws-directive" data-testid="sup-report-directive">
                    {t('directiveBy')}（{STEP_ROLE_NAMES[directive.role] || directive.role} {directive.author}）：{directive.text}
                    <span className="dws-muted"> {String(directive.created_at).slice(0, 16)}</span>
                </div>
            )}
            <Field label={t('reportStatus')}>
                <select className="dws-in" value={form.report_status} onChange={set('report_status')} data-testid="sup-report-status">
                    {REPORT_STATUS_OPTIONS.map((o) => <option key={o} value={o}>{o}</option>)}
                </select>
            </Field>
            <Field label={t('progressNote')}><textarea className="dws-in" value={form.progress_note} onChange={set('progress_note')} data-testid="sup-progress-note" /></Field>
            <Field label={t('progressPct')}><input type="number" min="0" max="100" className="dws-in" value={form.progress_pct} onChange={set('progress_pct')} /></Field>
            {form.report_status === '延期' && (
                <Field label={t('delayNote')}><textarea className="dws-in" value={form.delay_note} onChange={set('delay_note')} data-testid="sup-delay-note" /></Field>
            )}
            {err && <div className="dws-err">{err}</div>}
            <div style={{ display: 'flex', gap: 8 }}>
                <Button variant="primary" disabled={busy} onClick={submit} data-testid="sup-report-submit">{t('reportSubmit')}</Button>
                {_uiWorkspace && (
                    <Button variant="outline" disabled={busy} onClick={askAgent}
                        data-testid="sup-report-draft-by-agent">{t('draftByAgent')}</Button>
                )}
            </div>
        </div>
    );
}

// 审批链时间线：每步角色(审批人)：状态 + 意见气泡
function StepChain({ steps, t, testid }) {
    if (!steps.length) return null;
    return (
        <div style={{ marginTop: 6 }} data-testid={testid}>
            <span className="dws-muted" style={{ fontSize: 12 }}>{t('approvalChain')}</span>
            <div className="dws-tl">
                {steps.map((s) => (
                    <div key={s.id} className={`dws-tl-item ${
                        s.status === 'approved' || s.status === 'read' ? 'done'
                            : s.status === 'rejected' ? 'rej'
                                : s.status === 'active' ? 'act' : ''}`}>
                        <div>
                            {STEP_ROLE_NAMES[s.role] || s.role}（{s.approver}）：
                            <Pill tone={
                                s.status === 'approved' || s.status === 'read' ? 'ok'
                                    : s.status === 'rejected' ? 'danger'
                                        : s.status === 'active' ? 'info' : 'muted'}>
                                {STEP_STATUS_NAMES[s.status] || s.status}
                            </Pill>
                        </div>
                        {s.comment && <div className="dws-tl-cm">「{s.comment}」</div>}
                    </div>
                ))}
            </div>
        </div>
    );
}

function TaskDetail({ task, me, t, cat, onChanged, today }) {
    const [detail, setDetail] = useState(null);
    const [assessOpen, setAssessOpen] = useState(false);
    const load = () => api(`/tasks/${task.id}`).then(setDetail).catch(() => {});
    useEffect(() => { load(); }, [task.id]);
    if (!detail) return <div className="dws-muted">{t('loading')}</div>;
    const steps = detail.steps || [];
    // 落实环节最新一轮
    const acceptSteps = steps.filter((s) => s.stage === 'accept');
    // 轮次按部门线算——A 线重提到第 2 轮不盖掉 B 线还在的第 1 轮
    const accMax = new Map();
    for (const st of acceptSteps) {
        const k = st.dept_id || 0;
        accMax.set(k, Math.max(accMax.get(k) || 0, st.round));
    }
    const curAccept = acceptSteps.filter(
        (s) => s.round === accMax.get(s.dept_id || 0));
    // 未结填报（旧期 open/flow 与新一期可并存）：逐期渲染 +
    // 各自最新一轮审批，旧期也能补填/补批
    const rep = detail.current_report;
    const openReps = detail.open_reports || (rep ? [rep] : []);
    const directives = detail.directives || [];
    const latestDir = directives.length
        ? directives[directives.length - 1] : null;
    const canDirect = me && (
        [detail.lead_leader, detail.issue_leader, detail.principal]
            .includes(me.username)
        || (detail.dept_lines || [])
            .some((l) => l.lead_leader === me.username));
    const repRounds = openReps.map((rp) => {
        const rs = steps.filter(
            (s) => s.stage === 'report' && s.report_id === rp.id);
        const rr = Math.max(0, ...rs.map((s) => s.round));
        return { rep: rp, cur: rs.filter((s) => s.round === rr) };
    });
    const curRep = repRounds.flatMap((x) => x.cur);
    // 销项环节最新一轮（含查阅步骤）
    const compSteps = steps.filter((s) => s.stage === 'completion');
    const compRound = Math.max(0, ...compSteps.map((s) => s.round));
    const curComp = compSteps.filter((s) => s.round === compRound);
    const curChange = steps.filter(
        (s) => s.stage === 'change' && s.status === 'active');
    const allCur = [...curAccept, ...curRep, ...curComp, ...curChange];
    const myActiveStep = allCur.find(
        (s) => s.kind !== 'read' && s.status === 'active' &&
            s.approver === me?.username,
    );
    const isLastCompApprove = myActiveStep &&
        myActiveStep.stage === 'completion' &&
        !curComp.some(
            (s) => s.kind === 'approve' &&
                s.step_no > myActiveStep.step_no,
        );
    const myReadStep = allCur.find(
        (s) => s.kind === 'read' && s.status === 'active' &&
            s.approver === me?.username,
    );
    const lines = detail.dept_lines || [];
    const respLines = lines.filter((l) => l.kind === 'resp');
    const assistLines = lines.filter((l) => l.kind === 'assist');
    const multi = lines.length > 1;
    // 我可落实的部门线：线在待落实 + 我是该线管理员/该部门 admin
    const fillLines = respLines.filter(
        (l) => l.status === 'fill' &&
            (l.dept_admin === me?.username ||
                (me?.dept_admin_of || []).includes(l.dept_id)),
    );
    const fillable = !multi
        ? detail.stage === 'accept_fill' &&
            (detail.dept_admin === me?.username ||
                (me?.dept_admin_of || []).includes(detail.dept_id))
        : fillLines.length > 0;
    const reportable = (rp) =>
        rp.status === 'open' && detail.executor === me?.username;
    // 我可补充进展的配合部门线：mine 是后端按
    // admin+head 算的（负责人也有补充权）
    const noteLines = assistLines.filter((l) => l.mine);
    // 我可申请变更的责任线：线已生效 + 我是该线执行人 + 无在途申请
    const changes = detail.changes || [];
    const changeLines = respLines.filter(
        (l) => l.status === 'active' &&
            l.executor === me?.username &&
            !changes.some(
                (c) => c.dept_id === l.dept_id && c.status === 'flow'),
    );
    const lineName = (d) =>
        (lines.find((l) => l.dept_id === d) || {}).dept_name || d;
    const lineSteps = (d) => {
        const acc = steps.filter(
            (s) => s.stage === 'accept' && s.dept_id === d);
        const r = Math.max(0, ...acc.map((s) => s.round));
        return acc.filter((s) => s.round === r);
    };
    const repStepsOf = (rid) => {
        const rs = steps.filter(
            (s) => s.stage === 'report' && s.report_id === rid);
        const rr = Math.max(0, ...rs.map((x) => x.round));
        return rs.filter((x) => x.round === rr);
    };
    const repReportContent = (rp) => rp.submitted_by && (
        <div data-testid={`sup-report-content-${rp.id}`} style={{ marginTop: 4 }}>
            <Pill tone={STATUS_TONES[rp.report_status] || 'info'}
                style={{ marginRight: 6 }}>{rp.report_status}</Pill>
            {rp.progress_pct != null && <>· {rp.progress_pct}%{' '}</>}
            {rp.progress_note && <>{rp.progress_note}{' '}</>}
            {rp.delay_note && <>· {t('delayNote')}：{rp.delay_note}{' '}</>}
            <span className="dws-muted">
                （{rp.submitted_by} {rp.submitted_at}）
            </span>
        </div>
    );
    return (
        <div data-testid={`sup-detail-${task.id}`}>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                <span className="dws-code">{t('code')} {detail.code}</span>
                <span className="dws-muted" style={{ fontSize: 12 }}>{t('seq')} {detail.seq} · {detail.category_name}</span>
                <Pill tone={STAGE_TONES[detail.stage] || 'muted'}
                    testid="sup-stage">{STAGE_NAMES[detail.stage] || detail.stage}</Pill>
                {detail.included === false && (
                    <Pill tone="warn" testid="sup-not-included">〔{t('notIncluded')}〕</Pill>
                )}
            </div>
            <div className="dws-kv" style={{ marginTop: 8 }}>
                <div><span className="dws-kv-k">{t('deptAdmin')}：</span>{detail.dept_admin || '—'}</div>
                <div><span className="dws-kv-k">{t('deptHead')}：</span>{detail.dept_head || '—'}</div>
                <div><span className="dws-kv-k">{t('issueLeader')}：</span>{detail.issue_leader || '—'}</div>
                <div><span className="dws-kv-k">{t('principal')}：</span>{detail.principal || '—'}</div>
                <div><span className="dws-kv-k">{t('executor')}：</span>{detail.executor || '—'}</div>
                <div><span className="dws-kv-k">{t('feedbackFreq')}：</span>{detail.feedback_freq || '—'}</div>
            </div>
            {detail.accept_criteria && (
                <div style={{ fontSize: 13 }}>
                    <span className="dws-kv-k">{t('acceptCriteria')}：</span>{detail.accept_criteria}
                </div>
            )}
            {(cat?.config?.levels || []).length > 0 && detail.classify && (
                <div data-testid="sup-classify" style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 4 }}>
                    {(cat.config.levels).map((lv, i) => (
                        <span key={i} className="dws-pill muted">
                            {lv.name}：{detail.classify[i] || '—'}
                        </span>
                    ))}
                </div>
            )}
            {(cat?.config?.custom_fields || []).length > 0 && (
                <div data-testid="sup-extra" style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 4 }}>
                    {cat.config.custom_fields.map((fd) => (
                        <span key={fd.key} className="dws-pill muted">
                            {fd.label}：{detail.extra?.[fd.key] ?? '—'}
                        </span>
                    ))}
                </div>
            )}
            <div className="dws-muted" style={{ fontSize: 12, marginTop: 4 }}>
                {t('created')}：{detail.created_by} {detail.created_at}
            </div>
            {multi && (
                <div data-testid="sup-dept-lines" style={{ marginTop: 8 }}>
                    {lines.map((l) => (
                        <div key={l.dept_id} data-testid={`sup-line-${l.dept_id}`}
                            className="dws-subcard">
                            <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                                <b>{l.dept_name || l.dept_id}</b>
                                {l.kind === 'assist' && <Pill tone="muted">{t('assistDept')}</Pill>}
                                <Pill tone={LINE_TONES[l.status] || 'muted'}>
                                    {LINE_STATUS_NAMES[l.status] || l.status}
                                </Pill>
                                {l.executor && <span className="dws-muted" style={{ fontSize: 12 }}>{t('executor')}:{l.executor}</span>}
                            </div>
                            {l.accept_criteria && <div style={{ fontSize: 12, marginTop: 4 }}>
                                <span className="dws-kv-k">{t('acceptCriteria')}：</span>{l.accept_criteria}
                            </div>}
                            {(l.open_reports || []).map((rp) => (
                                <div key={rp.id} style={{ fontSize: 12, marginTop: 4 }}
                                    data-testid={`sup-line-rep-${l.dept_id}-${rp.id}`}>
                                    {t('currentReport')}：{rp.period_start} ~ {rp.period_end}{' '}
                                    <Pill tone={REP_STATE_TONES[rp.status] || 'muted'}
                                        style={{ marginRight: 4 }}>
                                        {REPORT_STATE_NAMES[rp.status] || rp.status}
                                    </Pill>
                                    {rp.late && <Pill tone="danger">{t('late')}</Pill>}
                                    <StepChain steps={repStepsOf(rp.id)} t={t}
                                        testid={`sup-line-rep-steps-${rp.id}`} />
                                    {rp.status === 'open' && l.executor === me?.username && (
                                        <ReportForm report={rp} t={t}
                                            directive={latestDir}
                                            links={detail.links}
                                            onDone={() => { load(); onChanged(); }} />
                                    )}
                                </div>
                            ))}
                            {!l.open_reports?.length && l.current_report && (
                                <div style={{ fontSize: 12, marginTop: 4 }} data-testid={`sup-line-rep-${l.dept_id}`}>
                                    {t('currentReport')} ~{l.current_report.period_end}{' '}
                                    <Pill tone={REP_STATE_TONES[l.current_report.status] || 'muted'}>
                                        {REPORT_STATE_NAMES[l.current_report.status] || l.current_report.status}
                                    </Pill>
                                    {l.current_report.late && <Pill tone="danger">{t('late')}</Pill>}
                                </div>
                            )}
                            <StepChain steps={lineSteps(l.dept_id)} t={t}
                                testid={`sup-line-steps-${l.dept_id}`} />
                            {(l.notes || []).map((n, i) => (
                                <div key={i} className="dws-muted" style={{ fontSize: 12 }}
                                    data-testid={`sup-note-${l.dept_id}-${i}`}>
                                    {n.author}：{n.note}
                                </div>
                            ))}
                            {noteLines.includes(l) && (
                                <NoteForm task={detail} line={l} t={t}
                                    onDone={() => { load(); onChanged(); }} />)}
                            {changeLines.includes(l) && (
                                <ChangeForm task={detail} line={l}
                                    t={t} onDone={() => { load(); onChanged(); }} />)}
                        </div>
                    ))}
                </div>
            )}
            {(directives.length > 0 || canDirect) && (
                <div style={{ marginTop: 8 }} data-testid="sup-directives">
                    <Section>{t('directives')}</Section>
                    {directives.map((d) => (
                        <div key={d.id} className="dws-info"
                            data-testid={`sup-directive-${d.id}`}>
                            <b>{STEP_ROLE_NAMES[d.role] || d.role} {d.author}</b>
                            <span className="dws-muted">（{String(d.created_at).slice(0, 16)}）</span>
                            ：{d.text}
                        </div>
                    ))}
                    {canDirect && <DirectiveForm task={detail} t={t}
                        onDone={() => { load(); onChanged(); }} />}
                </div>
            )}
            {!multi && <StepChain steps={curAccept} t={t} testid="sup-steps" />}
            {!multi && repRounds.map(({ rep: rp, cur }) => (
                <div key={rp.id}>
                    <div style={{ marginTop: 6 }} data-testid={`sup-report-${rp.id}`}>
                        {t('currentReport')}：{rp.period_start} ~ {rp.period_end}{' '}
                        <Pill tone={REP_STATE_TONES[rp.status] || 'muted'}
                            style={{ marginRight: 4 }}>
                            {REPORT_STATE_NAMES[rp.status] || rp.status}
                        </Pill>
                        {rp.late && <Pill tone="danger">{t('late')}</Pill>}
                        {rp.held_by && <span className="dws-muted"> · {t('heldBy')}：{rp.held_by}</span>}
                        {repReportContent(rp)}
                    </div>
                    <StepChain steps={cur} t={t} testid={`sup-report-steps-${rp.id}`} />
                    {reportable(rp) && <ReportForm report={rp} t={t} links={detail.links} directive={latestDir}
                        onDone={() => { load(); onChanged(); }} />}
                </div>
            ))}
            {rep && !multi && rep.status === 'done' && !openReps.some((o) => o.id === rep.id) && (
                <div style={{ marginTop: 6 }} data-testid="sup-current-report">
                    {t('currentReport')}：{rep.period_start} ~ {rep.period_end}{' '}
                    <Pill tone={REP_STATE_TONES[rep.status] || 'muted'}
                        style={{ marginRight: 4 }}>
                        {REPORT_STATE_NAMES[rep.status] || rep.status}
                    </Pill>
                    {rep.late && <Pill tone="danger">{t('late')}</Pill>}
                    {rep.held_by && <span className="dws-muted"> · {t('heldBy')}：{rep.held_by}</span>}
                    {repReportContent(rep)}
                </div>
            )}
            {curComp.length > 0 && (
                <div style={{ marginTop: 6 }} data-testid="sup-completion">
                    <Section>{t('completionStage')}</Section>
                </div>
            )}
            <StepChain steps={curComp} t={t} testid="sup-completion-steps" />
            {detail.score && (
                <div style={{ marginTop: 4 }}>{t('score')}：
                    <Pill tone="ok" style={{ marginLeft: 4 }}>{detail.score}</Pill>
                </div>
            )}
            {changes.length > 0 && (
                <div data-testid="sup-changes" style={{ marginTop: 8 }}>
                    <Section>{t('changeHistory')}</Section>
                    {changes.map((c) => {
                        const rej = steps.find(
                            (st) => st.stage === 'change' &&
                                st.report_id === c.id &&
                                st.status === 'rejected');
                        return (
                            <div key={c.id}
                                data-testid={`sup-change-${c.id}`}
                                className="dws-todo">
                                <span className="dws-code">{lineName(c.dept_id)}</span>
                                <Pill tone={CHANGE_TONES[c.status] || 'muted'}>
                                    {CHANGE_STATE_NAMES[c.status] || c.status}
                                </Pill>
                                <span className="dws-todo-text">
                                    {c.new_criteria && ` · ${t('acceptCriteria')}→${c.new_criteria}`}
                                    {c.new_deadline && ` · ${t('deadline')}→${c.new_deadline}`}
                                    {` · ${c.submitted_by}`}
                                    {c.reason && ` · ${t('changeReason')}：${c.reason}`}
                                    {rej?.comment && ` · ${t('rejectReason')}：${rej.comment}`}
                                </span>
                            </div>
                        );
                    })}
                </div>
            )}
            {(detail.checks || []).length > 0 && (
                <div data-testid="sup-checks" style={{ marginTop: 8 }}>
                    <Section>{t('checks')}</Section>
                    {(detail.checks || []).map((c) => (
                        <div key={c.id} data-testid={`sup-check-${c.id}`}
                            className="dws-todo">
                            <span className="dws-code">填报#{c.report_id}</span>
                            {c.has_issue
                                ? <span className="dws-todo-text">
                                    <Pill tone="danger" style={{ marginRight: 6 }}>
                                        {c.category || '?'}
                                    </Pill>{c.opinion || ''}
                                </span>
                                : <Pill tone="ok">{t('checkOk')}</Pill>}
                        </div>
                    ))}
                </div>
            )}
            {(detail.assessments || []).length > 0 && (
                <div data-testid="sup-assessments" style={{ marginTop: 8 }}>
                    <Section>{t('assessments')}</Section>
                    {(detail.assessments || []).map((a) => (
                        <div key={a.id} data-testid={`sup-assessment-${a.id}`}
                            className="dws-todo">
                            <Pill tone={ASSESS_TONES[a.status] || 'muted'}>
                                {ASSESS_STATE_NAMES[a.status] || a.status}
                            </Pill>
                            <span className="dws-todo-text">
                                {a.note}
                                {a.file_name ? (
                                    <>
                                        {' · '}
                                        <a href={`${API}/assessments/${a.id}/file`}
                                            data-testid={`sup-assess-file-${a.id}`}
                                            download>{a.file_name}</a>
                                    </>
                                ) : ''}
                                {` · ${a.created_by}`}
                            </span>
                        </div>
                    ))}
                </div>
            )}
            {me?.inspector && (
                <SimilarBox task={detail} t={t} onDone={onChanged} />
            )}
            {me?.inspector && !assessOpen && (
                <Button variant="outline" data-testid="sup-assess-open"
                    style={{ marginTop: 8 }}
                    onClick={() => setAssessOpen(true)}>
                    {t('assessGo')}</Button>
            )}
            {me?.inspector && assessOpen && (
                <AssessForm task={detail} t={t}
                    onDone={() => { setAssessOpen(false); onChanged(); }}
                    onClose={() => setAssessOpen(false)} />
            )}
            {!multi && changeLines.map((l) => (
                <ChangeForm key={l.dept_id} task={detail} line={l}
                    t={t} onDone={() => { load(); onChanged(); }} />))}
            {!multi && fillable && <AcceptForm task={detail} line={respLines[0]} t={t}
                onDone={() => { load(); onChanged(); }} />}
            {multi && fillLines.map((l) => (
                <AcceptForm key={l.dept_id} task={detail} line={l} t={t}
                    onDone={() => { load(); onChanged(); }} />))}
            {myActiveStep && (
                <ApproveBox step={myActiveStep} t={t}
                    onDone={() => { load(); onChanged(); }}
                    principal={detail.principal}
                    scoreRequired={detail.completion_score_required && isLastCompApprove} />
            )}
            {myReadStep && <ReadBox step={myReadStep} t={t}
                onDone={() => { load(); onChanged(); }} />}
        </div>
    );
}

// 把任务按 levels 配置分组：返回扁平行列表（组头行 + 任务行），
// collapsed 集合里的路径不展开。无分类值归入（未分类）。
function buildGroupRows(tasks, levels, deptNames, collapsed, t) {
    const rows = [];
    const walk = (list, depth, path) => {
        if (depth >= levels.length) {
            for (const tk of list) rows.push({ kind: 't', task: tk, depth });
            return;
        }
        const lv = levels[depth];
        const byVal = new Map();
        for (const tk of list) {
            const v = levelValue(tk, lv, depth, deptNames) || t('uncategorized');
            if (!byVal.has(v)) byVal.set(v, []);
            byVal.get(v).push(tk);
        }
        for (const [v, items] of byVal) {
            const key = [...path, v].join('\u0001');
            rows.push({
                kind: 'h', key, name: lv.name, value: v,
                count: items.length, depth,
            });
            if (!collapsed.has(key)) walk(items, depth + 1, [...path, v]);
        }
    };
    walk(tasks, 0, []);
    return rows;
}

function TaskTable({ tasks, deptNames, me, t, onChanged, cat, today }) {
    const [open, setOpen] = useState(null);
    const [collapsed, setCollapsed] = useState(new Set());
    const shownFields = cat?.config?.columns;
    const levels = cat?.config?.levels || [];
    const customFields = cat?.config?.custom_fields || [];
    const col = createColumnHelper();
    const cols = shownFields
        ? COLUMNS.filter((c) => shownFields.includes(c.label))
        : COLUMNS;
    const columns = useMemo(
        () => [
            ...cols.map((c) =>
                col.accessor((r) => {
                    if (c.key === 'title')
                        return r; // cell 渲染里拼徽标
                    if (c.key === 'dept_name')
                        return (r.dept_ids?.length ? r.dept_ids : [r.dept_id])
                            .map((d) => deptNames[d] || d).join('、');
                    if (c.key === 'assist_depts')
                        return (r.assist_ids || [])
                            .map((d) => deptNames[d] || d).join('、');
                    return r[c.key];
                }, {
                    id: c.key, header: c.label,
                    // title/status/deadline 有专属 cell；其余列不定义——
                    // 显式 undefined 会盖掉 tanstack 合并的默认
                    // renderValue，列里会渲染成列头文字
                    ...(c.key === 'title' && {
                        cell: (info) => {
                            const tk = info.getValue();
                            return <>
                                {tk.title}
                                {tk.included === false && (
                                    <span data-testid={`sup-notinc-${tk.id}`}>
                                        <Pill tone="warn" style={{ marginLeft: 6 }}>
                                            {t('notIncluded')}
                                        </Pill>
                                    </span>
                                )}
                            </>;
                        },
                    }),
                    ...(c.key === 'status' && {
                        cell: (info) => (
                            <Pill tone={STATUS_TONES[info.getValue()] || 'muted'}>
                                {info.getValue()}
                            </Pill>
                        ),
                    }),
                    ...(c.key === 'deadline' && {
                        cell: (info) => {
                            const v = info.getValue();
                            return <span className={
                                today && v && v < today ? 'dws-late' : ''}>{v}</span>;
                        },
                    }),
                })),
            // 自定义字段在任务表里也是列，值在 task.extra[key]
            ...customFields.map((f) =>
                col.accessor((r) => r.extra?.[f.key] ?? '', { id: `extra.${f.key}`, header: f.label })),
        ],
        [deptNames, shownFields, customFields, today],
    );
    const table = useReactTable({ data: tasks, columns, getCoreRowModel: getCoreRowModel() });
    const rowById = new Map(table.getRowModel().rows.map((r) => [r.original.id, r]));
    const flat = levels.length === 0;
    const rows = useMemo(
        () => (flat ? tasks.map((tk) => ({ kind: 't', task: tk, depth: 0 }))
                    : buildGroupRows(tasks, levels, deptNames, collapsed, t)),
        [tasks, levels, deptNames, collapsed, flat],
    );
    const nCols = cols.length + customFields.length;
    const taskRow = (tk, depth) => {
        const row = rowById.get(tk.id);
        if (!row) return null;
        return (
            <React.Fragment key={tk.id}>
                <tr className="dws-row" onClick={() => setOpen(open === tk.id ? null : tk.id)} data-testid={`sup-task-${tk.id}`}>
                    {row.getVisibleCells().map((c, ci) => (
                        <td key={c.id} style={ci === 0 ? { paddingLeft: 10 + depth * 16 } : undefined}>
                            {flexRender(c.column.columnDef.cell ?? c.column.columnDef.header, c.getContext())}
                        </td>
                    ))}
                </tr>
                {open === tk.id && (
                    <tr><td colSpan={nCols} className="dws-detail-td">
                        <TaskDetail task={tk} me={me} t={t} cat={cat} today={today}
                            onChanged={() => { setOpen(tk.id); onChanged(); }} />
                    </td></tr>
                )}
            </React.Fragment>
        );
    };
    const toggle = (key) => {
        const next = new Set(collapsed);
        if (next.has(key)) next.delete(key); else next.add(key);
        setCollapsed(next);
    };
    return (
        <div style={{ overflowX: 'auto' }}>
            <table className="dws-table">
                <thead>
                    {table.getHeaderGroups().map((hg) => (
                        <tr key={hg.id}>{hg.headers.map((h) => <th key={h.id}>{flexRender(h.column.columnDef.header, h.getContext())}</th>)}</tr>
                    ))}
                </thead>
                <tbody>
                    {rows.length === 0 && (
                        <tr><td colSpan={nCols} className="dws-empty">{t('noTasks')}</td></tr>
                    )}
                    {rows.map((it) => it.kind === 'h' ? (
                        <tr key={it.key} className="dws-group"
                            onClick={() => toggle(it.key)} data-testid={`sup-group-${it.key}`}>
                            <td colSpan={nCols} style={{ paddingLeft: 10 + it.depth * 16 }}>
                                <span className="dws-caret">{collapsed.has(it.key) ? '▸' : '▾'}</span>
                                {it.name}：{it.value}
                                <span className="dws-count" style={{ marginLeft: 6 }}>（{it.count}）</span>
                            </td>
                        </tr>
                    ) : taskRow(it.task, it.depth))}
                </tbody>
            </table>
        </div>
    );
}

// 类别内筛选条：每个层级一个下拉（distinct 值），每个自定义字段
// 按其类型给控件——全客户端过滤（台账量级 ~300，见 spec）
function CatFilter({ cat, tasks, deptNames, orgUsers, t, lvF, exF, setLvF, setExF }) {
    const levels = cat.config?.levels || [];
    const cfields = cat.config?.custom_fields || [];
    if (!levels.length && !cfields.length) return null;
    return (
        <div className="dws-toolbar" style={{ margin: '0 0 8px', padding: 0 }}
            data-testid="sup-filter">
            {levels.map((lv, i) => {
                const vals = [...new Set(tasks.map(
                    (tk) => levelValue(tk, lv, i, deptNames) || t('uncategorized')))].sort();
                return (
                    <select key={i} className="dws-in auto" value={lvF[i] || ''}
                        onChange={(e) => setLvF({ ...lvF, [i]: e.target.value })}
                        data-testid={`sup-filter-lv${i}`}>
                        <option value="">{lv.name}</option>
                        {vals.map((v) => <option key={v} value={v}>{v}</option>)}
                    </select>
                );
            })}
            {cfields.map((fd) => (
                <CustomInput key={fd.key} fd={fd} value={exF[fd.key] || ''}
                    deptNames={deptNames} orgUsers={orgUsers} filter
                    onChange={(v) => setExF({ ...exF, [fd.key]: v })} />
            ))}
        </div>
    );
}

// 自定义字段的输入控件（建单/筛选用同一个）：按类型渲染
function CustomInput({ fd, value, onChange, deptNames, orgUsers, filter, testid }) {
    const tid = testid || `sup-f-${fd.key}`;
    if (fd.type === 'select') {
        return (
            <select className="dws-in auto" value={value} data-testid={tid}
                onChange={(e) => onChange(e.target.value)}>
                <option value="">{fd.label}</option>
                {(fd.options || []).map((o) => <option key={o} value={o}>{o}</option>)}
            </select>
        );
    }
    if (fd.type === 'dept') {
        const names = Object.values(deptNames).sort();
        return (
            <select className="dws-in auto" value={value} data-testid={tid}
                onChange={(e) => onChange(e.target.value)}>
                <option value="">{fd.label}</option>
                {names.map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
        );
    }
    if (fd.type === 'user') {
        return (
            <select className="dws-in auto" value={value} data-testid={tid}
                onChange={(e) => onChange(e.target.value)}>
                <option value="">{fd.label}</option>
                {orgUsers.map((u) => <option key={u} value={u}>{u}</option>)}
            </select>
        );
    }
    const type = fd.type === 'number' ? 'number' : fd.type === 'date' ? 'date' : 'text';
    return (
        <input className={`dws-in ${filter ? 'auto' : ''}`} type={type} placeholder={fd.label} value={value}
            data-testid={tid} onChange={(e) => onChange(e.target.value)} />
    );
}

function CategoryBlock({ cat, tasks, deptNames, orgUsers, me, t, rate, onChanged, today }) {
    const [folded, setFolded] = useState(false);
    const [importOpen, setImportOpen] = useState(false);
    const [lvF, setLvF] = useState({});
    const [exF, setExF] = useState({});
    const levels = cat.config?.levels || [];
    const cfields = cat.config?.custom_fields || [];
    const cfByKey = Object.fromEntries(cfields.map((f) => [f.key, f]));
    const filtered = tasks.filter((tk) => {
        for (const [i, v] of Object.entries(lvF)) {
            const lv = levels[Number(i)];
            if (!v || !lv) continue;
            const actual = levelValue(tk, lv, Number(i), deptNames) || t('uncategorized');
            if (actual !== v) return false;
        }
        for (const [k, v] of Object.entries(exF)) {
            const fd = cfByKey[k];
            if (fd && !matchCustom(fd, tk.extra?.[k], v)) return false;
        }
        return true;
    });
    return (
        <div className="dws-card" data-testid={`sup-cat-${cat.id}`}>
            <div className="dws-card-head" onClick={() => setFolded(!folded)}>
                <span className="dws-caret">{folded ? '▸' : '▾'}</span>
                <span className="dws-card-title">{cat.name}</span>
                <span className="dws-count">({filtered.length}/{tasks.length})</span>
                {rate && rate.total > 0 && (
                    <span data-testid={`sup-rate-${cat.id}`}>
                        <Pill tone="info">{t('reportRate')} {rate.reported}/{rate.total}</Pill>
                    </span>
                )}
                <span style={{ flex: 1 }} />
                {me?.inspector && (cat.config?.sources || [])
                    .some((x) => x === 'sheet' || x === 'upload') && (
                    <Button variant="outline" data-testid={`sup-import-btn-${cat.id}`}
                        onClick={(e) => { e.stopPropagation(); setImportOpen(true); }}>
                        {(cat.config?.sources || []).includes('sheet')
                            ? t('importLedger') : t('importDoc')}
                    </Button>
                )}
                {me?.inspector && (
                    <a data-testid={`sup-export-${cat.id}`}
                        href={`${API}/export/tasks?category_id=${cat.id}`}
                        onClick={(e) => e.stopPropagation()}
                        className="dws-mini" style={{ textDecoration: 'none' }}>
                        {t('exportLedger')}
                    </a>
                )}
            </div>
            {importOpen && (
                <ImportDrawer t={t} cat={cat}
                    onClose={() => setImportOpen(false)}
                    onDone={() => { setImportOpen(false); onChanged(); }} />
            )}
            {!folded && (
                <>
                    <div style={{ padding: '0 14px' }}>
                        <CatFilter cat={cat} tasks={tasks} deptNames={deptNames} orgUsers={orgUsers}
                            t={t} lvF={lvF} exF={exF} setLvF={setLvF} setExF={setExF} />
                    </div>
                    <TaskTable tasks={filtered} deptNames={deptNames} me={me} t={t}
                        cat={cat} onChanged={onChanged} today={today} />
                </>
            )}
        </div>
    );
}

// S11 台账导入抽屉：上传 Excel → 平台规整 → 智能体经实例
// 会话交候选 → 页面增删改 → 确认入库。规整结果和候选都按
// 导入会话存平台，刷新/换端不丢。
function ImportDrawer({ t, cat, onClose, onDone }) {
    const isDoc = !(cat.config?.sources || []).includes('sheet');
    const [imp, setImp] = useState(null);   // {id,status,normalized,candidates,...}
    const [cands, setCands] = useState(null);
    const [err, setErr] = useState(null);
    const [busy, setBusy] = useState(false);
    const [done, setDone] = useState(null);
    const upload = async (e) => {
        const f = e.target.files && e.target.files[0];
        if (!f) return;
        setBusy(true); setErr(null);
        try {
            const fd = new FormData();
            fd.append('file', f);
            fd.append('category_id', String(cat.id));
            const r = await fetch(`${API}/imports`, {
                method: 'POST', credentials: 'same-origin', body: fd,
            });
            const b = await r.json().catch(() => ({}));
            if (!r.ok) throw new Error(b.error || `HTTP ${r.status}`);
            setImp({
                ...b, status: 'pending',
                normalized: b.kind === 'doc'
                    ? { kind: 'doc', text: b.text } : b.sheets,
            });
            setCands(null);
        } catch (e2) { setErr(e2.message); }
        setBusy(false);
    };
    const refresh = async () => {
        if (!imp) return;
        try {
            const b = await api(`/imports/${imp.id}`);
            setImp(b);
            if (b.status === 'candidates' && cands === null) {
                // ...c 保留 classify/extra 等未编辑字段，
                // 确认时原样回传，不丢层级和自定义列
                setCands(b.candidates.map((c) => ({
                    ...c,
                    title: c.title || '',
                    dept_names: (c.dept_names || []).join('/'),
                    assist_names: (c.assist_names || []).join('/'),
                    assign_date: c.assign_date || '',
                    classify: (c.classify || []).join('/'),
                    deadline: c.deadline || '',
                    status: c.status || '推进中',
                    progress_pct: c.progress?.progress_pct ?? '',
                    progress_note: c.progress?.progress_note || '',
                    report_status: c.progress?.report_status || '',
                    delay_note: c.progress?.delay_note || '',
                })));
            }
        } catch (e2) { setErr(e2.message); }
    };
    const edit = (i, k) => (e) => {
        const next = cands.slice();
        next[i] = { ...next[i], [k]: e.target.value };
        setCands(next);
    };
    const confirm = async () => {
        setBusy(true); setErr(null);
        try {
            const body = cands.map((c) => {
                const {
                    dept_names, assist_names, classify,
                    progress_pct, progress_note,
                    report_status, delay_note,
                    progress: origProgress, ...rest
                } = c;
                const hasProgress = progress_pct !== '' || progress_note
                    || report_status || delay_note;
                const names = (v) => String(v || '')
                    .split(/[/,，、]/).map((x) => x.trim())
                    .filter(Boolean);
                return {
                    ...rest,
                    dept_names: names(dept_names),
                    assist_names: names(assist_names),
                    classify: names(classify),
                    progress: hasProgress
                        ? {
                            ...(origProgress || {}),
                            progress_pct: progress_pct === ''
                                ? null : Number(progress_pct),
                            progress_note,
                            report_status: report_status
                                || origProgress?.report_status || null,
                            delay_note,
                        }
                        : null,
                };
            });
            await api(`/imports/${imp.id}`, {
                method: 'POST', body: JSON.stringify({ candidates: body }),
            });
            const b = await api(`/imports/${imp.id}/confirm`, { method: 'POST' });
            setDone(b.created || []);
        } catch (e2) { setErr(e2.message); }
        setBusy(false);
    };
    const discard = async () => {
        await api(`/imports/${imp.id}/discard`, { method: 'POST' })
            .catch(() => {});
        onClose();
    };
    return (
        <Drawer testid="sup-import" kind="wide"
            title={`${isDoc ? t('importDoc') : t('importLedger')} · ${cat.name}`}
            onClose={onClose}>
            {!imp && (
                <Field label={isDoc ? t('pickDoc') : t('pickXlsx')}>
                    <input type="file" accept=".xlsx,.xlsm,.docx,.pdf" className="dws-in"
                        data-testid="sup-import-file" onChange={upload} />
                </Field>
            )}
            {imp && !done && (
                <>
                    <div className="dws-muted" style={{ fontSize: 12, margin: '8px 0' }}>
                        {imp.kind === 'doc' ? t('normText') : t('normPreview')}
                        {imp.kind !== 'doc' && `（${(imp.normalized || []).length} ${t('sheetCount')}）`}
                    </div>
                    {imp.kind === 'doc' && (
                        <pre style={{ whiteSpace: 'pre-wrap', fontSize: 12, maxHeight: 240,
                            overflowY: 'auto', margin: 0,
                            border: '1px solid var(--border-color,#d0d7de)', borderRadius: 8,
                            padding: 10 }}
                            data-testid="sup-import-text">
                            {(imp.normalized || {}).text}
                        </pre>
                    )}
                    {imp.kind !== 'doc' && (imp.normalized || []).map((sh, si) => (
                        <div key={si} style={{ marginBottom: 10, fontSize: 12 }}>
                            <b>{sh.sheet}</b>
                            <div style={{ overflowX: 'auto' }}>
                                <table className="dws-table">
                                    <thead><tr>{sh.headers.map((h, hi) => (
                                        <th key={hi}>{h}</th>))}</tr></thead>
                                    <tbody>{sh.rows.slice(0, 3).map((r, ri) => (
                                        <tr key={ri}>{r.map((c, ci) => (
                                            <td key={ci}>{String(c ?? '')}</td>))}
                                        </tr>))}</tbody>
                                </table>
                            </div>
                        </div>
                    ))}
                    {imp.status === 'pending' && (
                        <div style={{ margin: '8px 0' }} data-testid="sup-import-wait">
                            {t('waitAgent')}{' '}
                            <Button variant="outline" onClick={refresh}
                                data-testid="sup-import-refresh">{t('refresh')}</Button>
                        </div>
                    )}
                    {imp.status === 'candidates' && (
                        <Button variant="outline" onClick={refresh}
                            data-testid="sup-import-refresh2">{t('refresh')}</Button>
                    )}
                    {cands && (
                        <>
                            <Section>{t('candidates')}</Section>
                            <div style={{ overflowX: 'auto' }}>
                                <table className="dws-table" data-testid="sup-import-cands">
                                    <thead><tr>
                                        <th>{t('colTitle')}</th>
                                        <th>{t('colDept')}</th>
                                        <th>{t('colAssist')}</th>
                                        <th>{t('colAssign')}</th>
                                        <th>{t('colClassify')}</th>
                                        <th>{t('colDeadline')}</th>
                                        <th>{t('colStatus')}</th>
                                        <th>{t('colPct')}</th>
                                        <th>{t('colNote')}</th>
                                        <th></th>
                                    </tr></thead>
                                    <tbody>
                                        {cands.map((c, i) => (
                                            <tr key={i}>
                                                <td><input className="dws-in" value={c.title} onChange={edit(i, 'title')} /></td>
                                                <td><input className="dws-in" value={c.dept_names} onChange={edit(i, 'dept_names')} /></td>
                                                <td><input className="dws-in" value={c.assist_names} onChange={edit(i, 'assist_names')} /></td>
                                                <td><input className="dws-in" value={c.assign_date} onChange={edit(i, 'assign_date')} /></td>
                                                <td><input className="dws-in" value={c.classify} onChange={edit(i, 'classify')} /></td>
                                                <td><input className="dws-in" value={c.deadline} onChange={edit(i, 'deadline')} /></td>
                                                <td><input className="dws-in" value={c.status} onChange={edit(i, 'status')} /></td>
                                                <td><input className="dws-in" value={c.progress_pct} onChange={edit(i, 'progress_pct')} /></td>
                                                <td><input className="dws-in" value={c.progress_note} onChange={edit(i, 'progress_note')} /></td>
                                                <td>
                                                    <button className="dws-mini" data-testid={`sup-import-del-${i}`}
                                                        onClick={() => setCands(cands.filter((_, j) => j !== i))}>×</button>
                                                </td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                            <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
                                <Button variant="outline" data-testid="sup-import-add"
                                    onClick={() => setCands([...cands, {
                                        title: '', dept_names: '', assist_names: '',
                                        assign_date: '', classify: '', deadline: '',
                                        status: '推进中', progress_pct: '',
                                        progress_note: '',
                                    }])}>{t('addRow')}</Button>
                                <Button variant="primary" disabled={busy || !cands.length}
                                    data-testid="sup-import-confirm"
                                    onClick={confirm}>{t('confirmImport')}</Button>
                                <Button variant="outline" onClick={discard}
                                    data-testid="sup-import-discard">{t('discardImport')}</Button>
                            </div>
                        </>
                    )}
                </>
            )}
            {done && (
                <div data-testid="sup-import-done" style={{ marginTop: 12 }}>
                    <div className="dws-info">
                        {t('importDone')}{done.length}：<span className="dws-code">{done.map((d) => d.code).join('、')}</span>
                    </div>
                    <div style={{ marginTop: 10 }}>
                        <Button variant="primary" onClick={() => { onDone(); }}>{t('close')}</Button>
                    </div>
                </div>
            )}
            {err && <div data-testid="sup-import-err" className="dws-err">{err}</div>}
        </Drawer>
    );
}

// S13 顶部数字点击过滤：口径与后端 sup_stats 一致
function applyFilters(tasks, statF, stats, fDept, fStatus) {
    // 边界用服务端 bounds（UTC），避免本地时区把月末/月初算歪
    const bounds = stats?.bounds || {};
    const today = bounds.today || '';
    const ids = stats?.ids || {};
    return tasks.filter((tk) => {
        // 数字口径：未纳入督办的任务一律不进数字明细
        if (statF && tk.included === false) return false;
        if (statF === 'active' && tk.stage === 'archived') return false;
        if (statF === 'due' && !(tk.deadline >= today
                && tk.deadline <= (bounds.month_end || '')
                && tk.stage !== 'archived')) return false;
        if (statF === 'overdue' && !(tk.deadline < today && tk.stage !== 'archived')) return false;
        if (statF === 'duer' && !(ids.due || []).includes(tk.id)) return false;
        if (statF === 'todo' && !(ids.todo || []).includes(tk.id)) return false;
        if (statF === 'read' && !(ids.read || []).includes(tk.id)) return false;
        if (fDept && !(tk.dept_ids || [tk.dept_id]).map(String).includes(fDept)) return false;
        if (fStatus && tk.stage !== fStatus) return false;
        return true;
    });
}

// S14 图表区：默认折叠，展开才取 /charts。ECharts 按需打包；
// 日历自绘月网格（库选型：无额外依赖、主题变量配色深浅通吃）。
echarts.use([BarChart, LineChart, PieChart, GridComponent,
    LegendComponent, TooltipComponent, CanvasRenderer]);

function EChart({ option, height }) {
    const ref = React.useRef(null);
    useEffect(() => {
        if (!ref.current) return undefined;
        const ch = echarts.init(ref.current);
        ch.setOption(option);
        const onR = () => ch.resize();
        window.addEventListener('resize', onR);
        return () => {
            window.removeEventListener('resize', onR);
            ch.dispose();
        };
    }, [JSON.stringify(option)]);
    return <div ref={ref} style={{ width: '100%', height }} />;
}

function ChartsSection({ t, tasks }) {
    const [open, setOpen] = useState(false);
    const [data, setData] = useState(null);
    const [chartErr, setChartErr] = useState(null);
    const [day, setDay] = useState(null);
    // 主题变量值变了（深浅切换）就重渲染——ECharts 走 canvas，
    // 不认 CSS 变量，颜色必须在 JS 侧解析成具体值
    const [themeTick, setThemeTick] = useState(0);
    useEffect(() => {
        const mo = new MutationObserver(
            () => setThemeTick((x) => x + 1));
        for (const el of [document.documentElement, document.body]) {
            mo.observe(el, {
                attributes: true,
                attributeFilter: ['class', 'style', 'data-theme'],
            });
        }
        return () => mo.disconnect();
    }, []);
    useEffect(() => {
        if (open && !data) {
            api('/charts').then(setData)
                .catch((e) => setChartErr(e.message || 'charts'));
        }
    }, [open]);
    const cs = getComputedStyle(document.body);
    const fg = cs.color || '#24292f';
    const mut = cs.getPropertyValue('--fg-muted').trim() || '#888';
    const acc = cs.getPropertyValue('--accent').trim() || '#2563eb';
    const grid = { left: 40, right: 20, top: 30, bottom: 28 };
    const base = { textStyle: { color: fg }, tooltip: { trigger: 'axis' } };
    const today = new Date();
    const year = today.getFullYear();
    const month = today.getMonth();
    const first = new Date(year, month, 1);
    const days = new Date(year, month + 1, 0).getDate();
    const offset = (first.getDay() + 6) % 7;   // 周一开头
    const dueMap = {};
    for (const d of (data?.due_days || [])) {
        const dayN = Number(d.date.slice(8, 10));
        dueMap[dayN] = d.task_ids;
    }
    const dayTasks = day
        ? (dueMap[day] || []).map((id) => tasks.find((x) => x.id === id)).filter(Boolean)
        : [];
    return (
        <div className="dws-card" data-testid="sup-charts">
            <div className="dws-card-head" onClick={() => setOpen(!open)}>
                <span className="dws-caret">{open ? '▾' : '▸'}</span>
                <span className="dws-card-title">{t('charts')}</span>
            </div>
            {open && (
                <div style={{ padding: 14 }}>
                    {!data && <div className="dws-muted">{chartErr || t('loading')}</div>}
                    {data && (
                        <div className="dws-charts">
                            <div data-testid="sup-chart-dept">
                                <div className="dws-chart-title">{t('chartDept')}</div>
                                <EChart height={220} option={{
                                    ...base, grid, color: [acc, '#1a7f37'],
                                    legend: { textStyle: { color: mut } },
                                    xAxis: {
                                        type: 'category',
                                        data: data.departments.map((d) => d.name),
                                        axisLabel: { color: mut },
                                    },
                                    yAxis: [
                                        { type: 'value', axisLabel: { color: mut }, splitLine: { lineStyle: { color: 'rgba(128,128,128,.18)' } } },
                                        { type: 'value', max: 100, axisLabel: { color: mut, formatter: '{value}%' }, splitLine: { show: false } },
                                    ],
                                    series: [
                                        { name: t('chartTotal'), type: 'bar', data: data.departments.map((d) => d.total), itemStyle: { borderRadius: [4, 4, 0, 0] } },
                                        { name: t('chartRate'), type: 'line', yAxisIndex: 1, data: data.departments.map((d) => d.rate), smooth: true },
                                    ],
                                }} />
                            </div>
                            <div data-testid="sup-chart-cat">
                                <div className="dws-chart-title">{t('chartCat')}</div>
                                <EChart height={220} option={{
                                    ...base,
                                    color: [acc, '#1a7f37', '#d1880d', '#d1242f', '#8250df', '#0969da', '#bf3989', '#57606a'],
                                    tooltip: { trigger: 'item' },
                                    series: [{
                                        type: 'pie', radius: '62%',
                                        data: data.categories.map((c) => ({ name: c.name, value: c.total })),
                                        label: { color: fg },
                                    }],
                                }} />
                            </div>
                            <div data-testid="sup-chart-trend">
                                <div className="dws-chart-title">{t('chartTrend')}</div>
                                <EChart height={220} option={{
                                    ...base, grid, color: [acc, '#1a7f37'],
                                    legend: { textStyle: { color: mut } },
                                    xAxis: {
                                        type: 'category',
                                        data: data.trend.map((w) => w.week.slice(5)),
                                        axisLabel: { color: mut },
                                    },
                                    yAxis: { type: 'value', axisLabel: { color: mut }, splitLine: { lineStyle: { color: 'rgba(128,128,128,.18)' } } },
                                    series: [
                                        { name: t('chartDue'), type: 'line', data: data.trend.map((w) => w.due), smooth: true },
                                        { name: t('chartDoneOnTime'), type: 'line', data: data.trend.map((w) => w.done), smooth: true },
                                    ],
                                }} />
                            </div>
                            <div data-testid="sup-chart-cal">
                                <div className="dws-chart-title">{t('chartCal')}</div>
                                <div className="dws-cal">
                                    {t('calWeekDays').split(',').map((w) => (
                                        <div key={w} className="dws-cal-h">{w}</div>
                                    ))}
                                    {Array.from({ length: offset }).map((_, i) => <div key={`e${i}`} />)}
                                    {Array.from({ length: days }).map((_, i) => {
                                        const d = i + 1;
                                        const n = (dueMap[d] || []).length;
                                        return (
                                            <div key={d} data-testid={`sup-cal-${d}`}
                                                className={`dws-cal-d ${n ? 'has' : ''} ${day === d ? 'on' : ''}`}
                                                onClick={() => n && setDay(day === d ? null : d)}>
                                                {d}{n ? <span className="dws-cal-n">●{n}</span> : ''}
                                            </div>
                                        );
                                    })}
                                </div>
                                {day && (
                                    <div style={{ marginTop: 8 }} data-testid="sup-cal-list">
                                        {dayTasks.length === 0 && <div className="dws-empty">{t('noTasks')}</div>}
                                        {dayTasks.map((x) => (
                                            <div key={x.id} className="dws-todo" style={{ marginTop: 4 }}>
                                                <span className="dws-code">{x.code}</span>
                                                <span>{x.title}</span>
                                            </div>
                                        ))}
                                    </div>
                                )}
                            </div>
                        </div>
                    )}
                </div>
            )}
        </div>
    );
}

const MR_STATUS = {
    draft: '未开始', editing: '编辑中', submitted: '已提交',
    rejected: '已退回',
};
const MR_TONES = {
    draft: 'muted', editing: 'info', submitted: 'ok', rejected: 'danger',
};

function MReportPanel({ me, t, cats, onOpen }) {
    const [items, setItems] = useState(null);
    const [tpls, setTpls] = useState([]);
    const [tplId, setTplId] = useState('');
    const [tplOpen, setTplOpen] = useState(false);
    const [month, setMonth] = useState(() => {
        const d = new Date();
        return `${d.getFullYear()}-${String(d.getMonth() + 1)
            .padStart(2, '0')}`;
    });
    const load = () => {
        api('/mreports')
            .then((b) => setItems(b.items)).catch(() => setItems([]));
        if (me?.inspector) {
            api('/mreport/templates')
                .then((b) => setTpls(b.templates)).catch(() => {});
        }
    };
    useEffect(load, [me?.inspector]);
    if (!items || (!me?.inspector && !items.length)) return null;
    return (
        <div className="dws-card" data-testid="sup-mreports">
            <div className="dws-card-head static">
                <span className="dws-card-title">{t('mreports')}</span>
                {me?.inspector && (
                    <span style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
                        <input className="dws-in auto" style={{ width: 100 }}
                            data-testid="sup-mr-month" value={month}
                            onChange={(e) => setMonth(e.target.value)} />
                        <select className="dws-in auto" style={{ width: 140 }}
                            data-testid="sup-mr-tpl" value={tplId}
                            onChange={(e) => setTplId(e.target.value)}>
                            <option value="">{t('mrTplDefault')}</option>
                            {tpls.filter((tp) => tp.enabled).map((tp) => (
                                <option key={tp.id} value={tp.id}>{tp.name}</option>
                            ))}
                        </select>
                        <Button variant="outline" data-testid="sup-mr-issue"
                            onClick={() => api('/mreport/issues', {
                                method: 'POST',
                                body: JSON.stringify({
                                    month,
                                    template_id: tplId ? Number(tplId) : undefined,
                                }),
                            }).then(load).catch(() => {})}>{t('mrIssue')}</Button>
                        <Button variant="outline" data-testid="sup-mr-tpl-admin"
                            onClick={() => setTplOpen(true)}>{t('mrTplAdmin')}</Button>
                    </span>
                )}
            </div>
            {items.map((m) => (
                <div key={m.id} data-testid={`sup-mr-${m.id}`}
                    className="dws-todo" style={{ margin: '0 14px 10px' }}>
                    <span className="dws-code">{m.month}</span>
                    <span>{m.dept_name}</span>
                    <Pill tone={MR_TONES[m.status] || 'muted'}>
                        {MR_STATUS[m.status] || m.status}
                    </Pill>
                    {m.editor && <span className="dws-muted" style={{ fontSize: 12 }}>
                        {m.editor} {t('mrEditing')}
                    </span>}
                    <span style={{ flex: 1 }} />
                    <button className="dws-mini"
                        data-testid={`sup-mr-open-${m.id}`}
                        onClick={() => onOpen(m.id)}>{t('mrOpen')}</button>
                </div>
            ))}
            {tplOpen && (
                <MRTemplateDrawer t={t} cats={cats}
                    onClose={() => { setTplOpen(false); load(); }} />
            )}
        </div>
    );
}

function MRTemplateDrawer({ t, cats, onClose }) {
    const [items, setItems] = useState(null);
    const [edit, setEdit] = useState(null);
    const [err, setErr] = useState(null);
    const load = () => {
        api('/mreport/templates')
            .then((b) => setItems(b.templates)).catch(() => setItems([]));
    };
    useEffect(load, []);
    const startEdit = (tp) => setEdit(tp ? {
        id: tp.id,
        name: tp.name,
        secs: (tp.config?.sections || []).join('\n'),
        tbls: (tp.config?.tables || []).map((tb) => ({
            name: tb.name || '',
            cols: (tb.columns || []).join(','),
            cats: tb.categories || [],
        })),
    } : {
        name: '',
        secs: '上月工作开展情况\n存在的问题\n需要协调的事项\n本月工作计划',
        tbls: [{
            name: '年度重点工作开展情况表',
            cols: '任务内容,牵头领导,责任部门,工作进展,完成时限,完成状态',
            cats: [],
        }],
    });
    const toCfg = () => ({
        sections: edit.secs.split('\n').map((x) => x.trim())
            .filter(Boolean),
        tables: edit.tbls.map((tb) => ({
            name: tb.name.trim(),
            columns: tb.cols.split(/[,，]/).map((x) => x.trim())
                .filter(Boolean),
            ...(tb.cats.length ? { categories: tb.cats } : {}),
        })),
    });
    const save = () => api(
        edit.id ? `/mreport/templates/${edit.id}` : '/mreport/templates',
        {
            method: edit.id ? 'PUT' : 'POST',
            body: JSON.stringify({ name: edit.name, config: toCfg() }),
        }).then(() => { setEdit(null); load(); })
        .catch((e) => setErr(e.message));
    const del = (id) => api(`/mreport/templates/${id}`, { method: 'DELETE' })
        .then(load).catch((e) => setErr(e.message));
    const toggle = (tp) => api(`/mreport/templates/${tp.id}`, {
        method: 'PUT',
        body: JSON.stringify({ enabled: !tp.enabled }),
    }).then(load).catch(() => {});
    const setTbl = (i, patch) => setEdit({
        ...edit,
        tbls: edit.tbls.map((tb, j) => (j === i ? { ...tb, ...patch } : tb)),
    });
    return (
        <Drawer testid="sup-mr-tpl-drawer" title={t('mrTplAdmin')} onClose={onClose}>
            {!edit && (
                <Button variant="primary" data-testid="sup-mr-tpl-new"
                    onClick={() => startEdit(null)}>{t('mrTplNew')}</Button>
            )}
            {(items || []).map((tp) => (
                <div key={tp.id} data-testid={`sup-mr-tpl-${tp.id}`}
                    className="dws-todo">
                    <span>{tp.name}</span>
                    {!tp.enabled && <Pill tone="muted">{t('mrTplDisabled')}</Pill>}
                    <span style={{ flex: 1 }} />
                    <button className="dws-mini"
                        data-testid={`sup-mr-tpl-edit-${tp.id}`}
                        onClick={() => startEdit(tp)}>{t('edit')}</button>
                    <button className="dws-mini"
                        data-testid={`sup-mr-tpl-toggle-${tp.id}`}
                        onClick={() => toggle(tp)}>
                        {tp.enabled ? t('mrTplDisable') : t('mrTplEnable')}
                    </button>
                    <button className="dws-mini"
                        data-testid={`sup-mr-tpl-del-${tp.id}`}
                        onClick={() => del(tp.id)}>{t('mrTplDel')}</button>
                </div>
            ))}
            {edit && (
                <div data-testid="sup-mr-tpl-form" style={{ marginTop: 10 }}>
                    <Field label={t('mrTplName')}>
                        <input className="dws-in"
                            data-testid="sup-mr-tpl-name" value={edit.name}
                            onChange={(e) => setEdit(
                                { ...edit, name: e.target.value })} />
                    </Field>
                    <Field label={t('mrTplSecs')}>
                        <textarea className="dws-in" style={{ minHeight: 88 }}
                            data-testid="sup-mr-tpl-secs" value={edit.secs}
                            onChange={(e) => setEdit(
                                { ...edit, secs: e.target.value })} />
                    </Field>
                    {edit.tbls.map((tb, i) => (
                        <div key={i} className="dws-subcard">
                            <Field label={t('mrTplTable')}>
                                <input className="dws-in"
                                    data-testid={`sup-mr-tbl-name-${i}`}
                                    value={tb.name}
                                    onChange={(e) => setTbl(i,
                                        { name: e.target.value })} />
                            </Field>
                            <Field label={t('mrTplCols')}>
                                <input className="dws-in"
                                    data-testid={`sup-mr-tbl-cols-${i}`}
                                    value={tb.cols}
                                    onChange={(e) => setTbl(i,
                                        { cols: e.target.value })} />
                            </Field>
                            {(cats || []).length > 0 && (
                                <Field label={t('mrTplCats')}>
                                    <div>
                                        {(cats || []).map((c) => (
                                            <label key={c.id}
                                                className={`dws-chip ${tb.cats.includes(c.id) ? 'on' : ''}`}>
                                                <input type="checkbox"
                                                    data-testid={
                                                        `sup-mr-tbl-cat-${i}-${c.id}`}
                                                    checked={tb.cats.includes(c.id)}
                                                    onChange={(e) => setTbl(i, {
                                                        cats: e.target.checked
                                                            ? [...tb.cats, c.id]
                                                            : tb.cats.filter(
                                                                (x) => x !== c.id),
                                                    })} />{c.name}
                                            </label>
                                        ))}
                                    </div>
                                </Field>
                            )}
                            <button className="dws-mini"
                                data-testid={`sup-mr-tbl-rm-${i}`}
                                onClick={() => setEdit({
                                    ...edit,
                                    tbls: edit.tbls.filter(
                                        (_, j) => j !== i),
                                })}>{t('mrTplRmTable')}</button>
                        </div>
                    ))}
                    <Button variant="outline" data-testid="sup-mr-tbl-add"
                        style={{ marginTop: 6 }}
                        onClick={() => setEdit({
                            ...edit,
                            tbls: [...edit.tbls,
                                { name: '', cols: '', cats: [] }],
                        })}>{t('mrTplAddTable')}</Button>
                    <div style={{ marginTop: 10, display: 'flex', gap: 8 }}>
                        <Button variant="primary"
                            data-testid="sup-mr-tpl-save"
                            onClick={save}>{t('save')}</Button>
                        <Button variant="outline"
                            onClick={() => setEdit(null)}>{t('cancel')}</Button>
                    </div>
                </div>
            )}
            {err && <div className="dws-err">{err}</div>}
        </Drawer>
    );
}

function MReportDrawer({ rid, me, t, onClose }) {
    const [d, setD] = useState(null);
    const [sections, setSections] = useState({});
    const [tables, setTables] = useState([]);
    const [err, setErr] = useState(null);
    const load = () => {
        api(`/mreports/${rid}`).then((r) => {
            setD(r);
            setSections(r.sections || {});
            setTables(r.tables || []);
        }).catch(() => {});
    };
    useEffect(load, [rid]);
    if (!d) return <Drawer testid="sup-mr-drawer" title={t('loading')}
        onClose={onClose}><div className="dws-muted">{t('loading')}</div></Drawer>;
    const mine = me?.inspector
        || (me?.dept_admin_of || []).includes(d.dept_id)
        || (me?.dept_head_of || []).includes(d.dept_id);
    const lockedByOther = d.editor && me && d.editor !== me.username;
    const canEdit = mine && d.status !== 'submitted' && !lockedByOther;
    const exportHref = `${API}/mreports/${rid}/export`;
    const lock = () => api(`/mreports/${rid}/lock`, { method: 'POST' })
        .then(load).catch((e) => setErr(e.message));
    const save = () => api(`/mreports/${rid}`, {
        method: 'PUT',
        body: JSON.stringify({ sections, tables }),
    }).then(load).catch((e) => setErr(e.message));
    const submit = (action) => api(`/mreports/${rid}/submit`, {
        method: 'POST',
        body: JSON.stringify({ action }),
    }).then(load).catch((e) => setErr(e.message));
    const draftByAgent = () => openAgentSession([
        '请帮我起草本月部门督办月报正文。步骤：',
        '1. 用 sup_tasks / sup_task_detail 读取本部门当月任务进展；',
        `2. 按章节起草正文（${Object.keys(sections).join('、')}）；`,
        `3. 用 sup_mreport_draft 工具把草稿写进月报（mreport_id=${rid}，sections 为 {"章节名":"正文"}）。首章开头统计句由平台直算，草稿里不用写。`,
        '写好后告诉我，我会在页面检查后提交——不要替我提交。',
    ].join('\n'));
    const planToTasks = () => {
        const plan = (sections['本月工作计划'] || '')
            .split('\n').map((x) => x.trim()).filter(Boolean);
        if (!plan.length) return;
        api(`/mreports/${rid}/plan-tasks`, {
            method: 'POST',
            body: JSON.stringify({ items: plan }),
        }).then(() => setErr(null)).catch((e) => setErr(e.message));
    };
    return (
        <Drawer testid="sup-mr-drawer"
            title={<>{d.month} · {d.dept_name}{' '}
                <Pill tone={MR_TONES[d.status] || 'muted'}>
                    {MR_STATUS[d.status]}
                </Pill></>}
            onClose={onClose}
            foot={<>
                {d.status !== 'submitted' && (me?.inspector
                    || (me?.dept_head_of || []).includes(d.dept_id)) && (
                    <Button variant="primary" data-testid="sup-mr-submit"
                        onClick={() => submit('submit')}>{t('mrSubmit')}</Button>
                )}
                {me?.inspector && d.status === 'submitted' && (
                    <Button variant="outline" data-testid="sup-mr-reject"
                        onClick={() => submit('reject')}>{t('mrReject')}</Button>
                )}
                {mine && d.status !== 'submitted' && (
                    <Button variant="outline" data-testid="sup-mr-plan"
                        onClick={planToTasks}>{t('mrPlan')}</Button>
                )}
                <span style={{ flex: 1 }} />
                <a data-testid="sup-mr-export" href={exportHref}
                    className="dws-mini" style={{ textDecoration: 'none' }}>
                    {t('exportWord')}
                </a>
            </>}>
            {lockedByOther && (
                <div data-testid="sup-mr-busy" className="dws-err">
                    {d.editor} {t('mrBusy')}
                </div>
            )}
            {canEdit && d.editor !== me?.username && (
                <Button variant="outline" data-testid="sup-mr-lock"
                    onClick={lock}>{t('mrEdit')}</Button>
            )}
            {d.editor === me?.username && (
                <div style={{ display: 'flex', gap: 8, margin: '0 0 10px' }}>
                    <Button variant="primary" data-testid="sup-mr-save"
                        onClick={save}>{t('mrSave')}</Button>
                    {_uiWorkspace && (
                        <Button variant="outline" data-testid="sup-mr-agent"
                            onClick={draftByAgent}>{t('draftByAgent')}</Button>
                    )}
                </div>
            )}
            {Object.keys(sections).map((sec) => {
                const first = (d.section_order || [])[0];
                const v = sections[sec] || '';
                const body = sec === first && d.stats
                    && v.startsWith(d.stats)
                    ? v.slice(d.stats.length).replace(/^\n+/, '')
                    : v;
                return (
                    <div key={sec} style={{ marginTop: 8 }}>
                        <div className="dws-lab" style={{ fontWeight: 600, color: 'inherit' }}>{sec}</div>
                        {sec === first && d.stats && (
                            <div data-testid="sup-mr-stats" className="dws-muted"
                                style={{ fontSize: 12, margin: '2px 0' }}>{d.stats}</div>
                        )}
                        <textarea className="dws-in" style={{ minHeight: 72 }}
                            data-testid={`sup-mr-sec-${sec}`}
                            value={body}
                            readOnly={d.editor !== me?.username}
                            onChange={(e) => setSections(
                                { ...sections, [sec]: e.target.value })} />
                    </div>
                );
            })}
            {tables.map((tb, ti) => (
                <div key={ti} style={{ marginTop: 8, overflowX: 'auto' }}>
                    <div className="dws-lab" style={{ fontWeight: 600, color: 'inherit' }}>{tb.name}</div>
                    <table className="dws-table" style={{ fontSize: 12 }}>
                        <thead><tr>{tb.columns.map((c) => (
                            <th key={c}>{c}</th>))}</tr></thead>
                        <tbody>{tb.rows.map((row, ri) => (
                            <tr key={ri}>{tb.columns.map((c) => (
                                <td key={c}>
                                    {c === '工作进展' && d.editor === me?.username ? (
                                        <input className="dws-in"
                                            data-testid={`sup-mr-cell-${ti}-${ri}`}
                                            value={row[c] || ''}
                                            onChange={(e) => {
                                                const nt = [...tables];
                                                nt[ti] = { ...nt[ti],
                                                    rows: nt[ti].rows.map(
                                                        (r, i) => i === ri
                                                            ? { ...r, [c]: e.target.value }
                                                            : r) };
                                                setTables(nt);
                                            }} />
                                    ) : (row[c] || '')}
                                </td>))}
                            </tr>))}
                        </tbody>
                    </table>
                </div>
            ))}
            {err && <div className="dws-err">{err}</div>}
        </Drawer>
    );
}

function Panel({ t }) {
    const [cats, setCats] = useState(null);
    const [tasks, setTasks] = useState(null);
    const [todos, setTodos] = useState(null);
    const [me, setMe] = useState(null);
    const [deptNames, setDeptNames] = useState({});
    const [orgUsers, setOrgUsers] = useState([]);
    const [drawer, setDrawer] = useState(false);
    const [catAdmin, setCatAdmin] = useState(false);
    const [login, setLogin] = useState(null);
    const [stats, setStats] = useState(null);
    const [statF, setStatF] = useState(null);
    const [fCat, setFCat] = useState('');
    const [fDept, setFDept] = useState('');
    const [fStatus, setFStatus] = useState('');
    const [picked, setPicked] = useState([]);
    const [attention, setAttention] = useState(null);
    const [mrOpen, setMrOpen] = useState(null);
    const [err, setErr] = useState(null);
    const load = () => {
        api('/categories').then((b) => setCats(b.categories)).catch((e) => e.loginUrl && setLogin(e.loginUrl));
        api('/tasks').then((b) => setTasks(b.tasks)).catch(() => {});
        api('/me').then((b) => setMe(b)).catch(() => {});
        api('/todos').then((b) => setTodos(b.todos)).catch(() => {});
        api('/stats').then(setStats).catch(() => {});
        api('/attention').then((b) => setAttention(b.items))
            .catch(() => setAttention([]));
        setPicked([]);
    };
    useEffect(load, []);
    // 部门名展示 + 人员型自定义字段候选：走插件宿主代理（实例令牌），
    // 不要求用户先有平台会话；瞬断三次退避重试（fetchOrg）
    useEffect(() => {
        fetchOrg(setDeptNames, setOrgUsers);
    }, [tasks]);
    if (login) {
        return (
            <div style={{ padding: 16 }} data-testid="sup-panel">
                {t('needLogin')}{' '}
                <a href={`${login}?next=${encodeURIComponent(location.pathname)}`} data-testid="sup-login">
                    {t('loginPlatform')}
                </a>
            </div>
        );
    }
    if (!cats || !tasks) return <div className="dws-muted" style={{ padding: 16 }}>{t('loading')}</div>;
    const today = stats?.bounds?.today || '';
    const myRole = me
        ? (me.inspector ? t('meRoleInsp')
            : (me.dept_admin_of || []).length ? t('meRoleDept')
                : (me.dept_head_of || []).length ? t('meRoleHead')
                    : t('meRoleMember'))
        : '';
    return (
        <div className="dws-root" style={{ padding: 16 }} data-testid="sup-panel">
            <div className="dws-pagehead">
                <div className="dws-title">
                    <svg aria-hidden="true" width="22" height="22" viewBox="0 0 16 16" fill="none"
                        style={{ color: 'var(--accent,#2563eb)', flexShrink: 0 }}>
                        <rect x="2.5" y="1.5" width="11" height="13" rx="2" stroke="currentColor" strokeWidth="1.2" />
                        <path d="M5 6.5h6M5 9.5h4" stroke="currentColor" strokeWidth="1.2" strokeLinecap="round" />
                    </svg>
                    <div>
                        <h2>{t('panel')}</h2>
                        {me && <div className="dws-sub">
                            <span className="dws-code">{me.username}</span>
                            {myRole}
                        </div>}
                    </div>
                </div>
                <div className="dws-actions">
                    {me?.inspector && <Button variant="outline" onClick={() => setCatAdmin(true)} data-testid="sup-cat-admin-btn">{t('catAdmin')}</Button>}
                    {(me?.inspector || (me?.dept_admin_of?.length > 0 && cats.some((c) => c.enabled && (c.config?.sources || []).includes('dept')))) && <Button variant="primary" onClick={() => setDrawer(true)} data-testid="sup-create">{me?.inspector ? t('createTask') : t('declareTask')}</Button>}
                </div>
            </div>
            {stats && (
                <div className="dws-stats" data-testid="sup-stats">
                    {[
                        ['active', t('stActive'), stats.counts.active, ''],
                        ['due', t('stDue'), `${stats.counts.due_week}/${stats.counts.due_month}`, ''],
                        ['overdue', t('stOverdue'), stats.counts.overdue, 'bad'],
                        ['duer', t('stDueReport'),
                            `${stats.counts.due_reported ?? 0}/${stats.counts.due}`, ''],
                        ['todo', t('stTodo'), stats.counts.todo, 'warn'],
                        ['read', t('stRead'), stats.counts.read, ''],
                    ].map(([k, label, n, tone]) => (
                        <button key={k} type="button"
                            data-testid={`sup-stat-${k}`}
                            onClick={() => setStatF(statF === k ? null : k)}
                            className={`dws-stat ${statF === k ? 'on' : ''}`}>
                            <span className={`dws-stat-num ${tone}`}>{n}</span>
                            <span className="dws-stat-label">{label}</span>
                        </button>
                    ))}
                </div>
            )}
            <div className="dws-toolbar" data-testid="sup-filters">
                <select className="dws-in auto" data-testid="sup-f-cat" value={fCat}
                    onChange={(e) => setFCat(e.target.value)}>
                    <option value="">{t('allCats')}</option>
                    {cats.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                </select>
                <select className="dws-in auto" data-testid="sup-f-dept" value={fDept}
                    onChange={(e) => setFDept(e.target.value)}>
                    <option value="">{t('allDepts')}</option>
                    {Object.entries(deptNames).map(([id, n]) => (
                        <option key={id} value={id}>{n}</option>))}
                </select>
                <select className="dws-in auto" data-testid="sup-f-status" value={fStatus}
                    onChange={(e) => setFStatus(e.target.value)}>
                    <option value="">{t('allStatus')}</option>
                    {Object.entries(STAGE_NAMES).map(([k, v]) => (
                        <option key={k} value={k}>{v}</option>))}
                </select>
                {statF && (
                    <button className="dws-mini"
                        onClick={() => setStatF(null)}>{t('clearFilter')}</button>
                )}
            </div>
            {err && (
                <div data-testid="sup-batch-err" className="dws-err">{err}</div>
            )}
            <MReportPanel me={me} t={t} cats={cats} onOpen={setMrOpen} />
            {mrOpen && (
                <MReportDrawer rid={mrOpen} me={me} t={t}
                    onClose={() => setMrOpen(null)} />
            )}
            {me?.inspector && attention && attention.length > 0 && (
                <div data-testid="sup-attention" className="dws-attn">
                    <div className="dws-attn-title">⚠ {t('attention')}</div>
                    {attention.map((a) => (
                        <div key={a.id} className="dws-attn-item"
                            data-testid={`sup-attn-${a.id}`}>
                            <span className="dws-code" style={{ marginRight: 6 }}>{a.category}</span>
                            {a.title} · {a.period_end}
                            {a.opinion ? ` — ${a.opinion}` : ''}
                        </div>
                    ))}
                </div>
            )}
            {todos && todos.length > 0 && (
                <div className="dws-card" data-testid="sup-todos">
                    <div className="dws-card-head static">
                        <span className="dws-card-title">{t('myTodos')}</span>
                        {picked.length > 0 && (
                            <Button variant="primary" data-testid="sup-batch-approve"
                                onClick={async () => {
                                    const failed = [];
                                    for (const id of picked) {
                                        try {
                                            await api(`/steps/${id}`, {
                                                method: 'POST',
                                                body: JSON.stringify({ action: 'approve' }),
                                            });
                                        } catch (e) {
                                            failed.push(`${id}: ${e.message}`);
                                        }
                                    }
                                    if (failed.length) setErr(
                                        `${t('batchFailed')} ${failed.join('；')}`);
                                    else setErr(null);
                                    load();
                                }}>
                                {t('batchApprove')}（{picked.length}）
                            </Button>
                        )}
                    </div>
                    <div style={{ padding: '0 14px 12px' }}>
                        {todos.map((td, i) => (
                            <div key={i} className="dws-todo"
                                data-testid={`sup-todo-${td.kind}-${td.report_id || td.step_id || td.task_id}`}>
                                {td.step_id && td.kind !== 'read'
                                        && !td.score_required && (
                                    <input type="checkbox"
                                        data-testid={`sup-todo-check-${td.step_id}`}
                                        checked={picked.includes(td.step_id)}
                                        onChange={() => setPicked(
                                            picked.includes(td.step_id)
                                                ? picked.filter((x) => x !== td.step_id)
                                                : [...picked, td.step_id])} />
                                )}
                                <Pill tone={TODO_TONES[td.kind] || 'muted'}>{
                                    {
                                        directive: t('todoDirective'),
                                        accept_fill: t('todoFill'),
                                        accept_approve: t('todoApprove'),
                                        report_fill: t('todoReport'),
                                        report_approve: t('todoApprove'),
                                        completion_approve: t('todoApprove'),
                                        change_approve: t('todoApprove'),
                                        read: t('todoRead'),
                                    }[td.kind] || td.kind}
                                </Pill>
                                {td.kind === 'directive' && (
                                    <Button variant="outline"
                                        data-testid={`sup-ack-${td.directive_id}`}
                                        onClick={() => api(
                                            `/directives/${td.directive_id}/ack`,
                                            { method: 'POST' }).then(load)}>
                                        {t('ack')}
                                    </Button>
                                )}
                                <span className="dws-todo-text">
                                    {td.code} {td.title}
                                    {td.role ? `（${STEP_ROLE_NAMES[td.role] || td.role}）` : ''}
                                    {td.period_end ? <span className="dws-muted"> · {t('due')} {td.period_end}</span> : ''}
                                    {td.late && <span className="dws-late"> · {t('late')}</span>}
                                </span>
                            </div>
                        ))}
                    </div>
                </div>
            )}
            {cats.filter((c) => !fCat || String(c.id) === fCat).map((c) => (
                <CategoryBlock key={c.id} cat={c} deptNames={deptNames} orgUsers={orgUsers} me={me} t={t}
                    tasks={applyFilters(
                        tasks.filter((x) => x.category_id === c.id),
                        statF, stats, fDept, fStatus)}
                    rate={stats?.rates?.[c.id]}
                    today={today}
                    onChanged={load} />
            ))}
            <ChartsSection t={t} tasks={tasks} />
            {drawer && (
                <CreateDrawer t={t} me={me} deptNames={deptNames}
                    categories={cats.filter(
                        (c) => c.enabled && (c.config?.sources || [])
                            .includes(me?.inspector ? 'manual' : 'dept'))}
                    onClose={() => setDrawer(false)}
                    onCreated={() => { setDrawer(false); load(); }} />
            )}
            {catAdmin && (
                <CatAdmin cats={cats} t={t}
                    onClose={() => setCatAdmin(false)}
                    onSaved={() => { setCatAdmin(false); load(); }} />
            )}
        </div>
    );
}

// ---------- 类别配置（S5）：专责自建/修改/停用，不改代码 ----------

function StepsEditor({ steps, onChange, t }) {
    const move = (i, d) => {
        const j = i + d;
        if (j < 0 || j >= steps.length) return;
        const next = [...steps];
        [next[i], next[j]] = [next[j], next[i]];
        onChange(next);
    };
    const setField = (i, k, v) =>
        onChange(steps.map((s, x) => (x === i ? { ...s, [k]: v } : s)));
    return (
        <div data-testid="sup-steps-editor">
            {steps.map((s, i) => (
                <div key={i} className="dws-todo" style={{ cursor: 'default' }}>
                    <select className="dws-in auto" style={{ width: 130 }} value={s.role}
                        onChange={(e) => setField(i, 'role', e.target.value)}>
                        {Object.entries(STEP_ROLE_NAMES).map(([k, v]) =>
                            <option key={k} value={k}>{v}</option>)}
                    </select>
                    <select className="dws-in auto" style={{ width: 90 }} value={s.kind || 'approve'}
                        onChange={(e) => setField(i, 'kind', e.target.value)}>
                        <option value="approve">{t('kindApprove')}</option>
                        <option value="read">{t('kindRead')}</option>
                    </select>
                    <span style={{ flex: 1 }} />
                    <button className="dws-mini" onClick={() => move(i, -1)}>↑</button>
                    <button className="dws-mini" onClick={() => move(i, 1)}>↓</button>
                    <button className="dws-mini"
                        onClick={() => onChange(steps.filter((_, x) => x !== i))}>✕</button>
                </div>
            ))}
            <Button variant="outline" data-testid="sup-add-step"
                onClick={() => onChange([...steps, { role: 'dept_head', kind: 'approve' }])}>
                {t('addStep')}
            </Button>
        </div>
    );
}

function PeriodsEditor({ periods, onChange, t }) {
    const setP = (i, k, v) =>
        onChange(periods.map((p, x) => (x === i ? { ...p, [k]: v } : p)));
    const num = (v) => (v === '' ? 1 : Math.max(1, Math.min(31, Number(v) || 1)));
    return (
        <div data-testid="sup-periods-editor">
            {periods.map((p, i) => (
                <div key={i} className="dws-subcard">
                    <div style={{ display: 'flex', gap: 6, marginBottom: 6, alignItems: 'center', flexWrap: 'wrap' }}>
                        <select className="dws-in auto" style={{ width: 70 }} value={p.period}
                            onChange={(e) => setP(i, 'period', e.target.value)}>
                            {Object.entries(PERIOD_NAMES).map(([k, v]) =>
                                <option key={k} value={k}>{v}</option>)}
                        </select>
                        <label style={{ fontSize: 12 }}>{t('genDay')}
                            <input type="number" className="dws-in auto" style={{ width: 56, marginLeft: 4 }}
                                value={p.gen_day} onChange={(e) => setP(i, 'gen_day', num(e.target.value))} /></label>
                        <label style={{ fontSize: 12 }}>{t('dueDay')}
                            <input type="number" className="dws-in auto" style={{ width: 56, marginLeft: 4 }}
                                value={p.due_day} onChange={(e) => setP(i, 'due_day', num(e.target.value))} /></label>
                        <span style={{ flex: 1 }} />
                        <button className="dws-mini"
                            onClick={() => onChange(periods.filter((_, x) => x !== i))}>✕</button>
                    </div>
                    <StepsEditor steps={p.steps || []}
                        onChange={(s) => setP(i, 'steps', s)} t={t} />
                </div>
            ))}
            <Button variant="outline" data-testid="sup-add-period"
                onClick={() => onChange([...periods, {
                    period: 'weekly', gen_day: 1, due_day: 5, steps: [],
                }])}>
                {t('addPeriod')}
            </Button>
        </div>
    );
}

// 分类层级编辑器：0-3 级，每级名字 + 取值方式（自填分类值 / 按责任部门）
function LevelsEditor({ levels, onChange, t }) {
    const setLv = (i, k, v) =>
        onChange(levels.map((lv, x) => (x === i ? { ...lv, [k]: v } : lv)));
    return (
        <div data-testid="sup-levels-editor">
            {levels.map((lv, i) => (
                <div key={i} className="dws-todo" style={{ cursor: 'default' }}>
                    <span className="dws-muted" style={{ fontSize: 12 }}>{i + 1}.</span>
                    <input className="dws-in" value={lv.name || ''} placeholder={t('levelNamePh')}
                        data-testid={`sup-lv-name-${i}`}
                        onChange={(e) => setLv(i, 'name', e.target.value)} />
                    <select className="dws-in auto" style={{ width: 130 }} value={lv.field || ''}
                        data-testid={`sup-lv-field-${i}`}
                        onChange={(e) => setLv(i, 'field', e.target.value || undefined)}>
                        <option value="">{t('levelCustom')}</option>
                        <option value="dept">{t('levelDept')}</option>
                    </select>
                    <button className="dws-mini"
                        onClick={() => onChange(levels.filter((_, x) => x !== i))}>✕</button>
                </div>
            ))}
            {levels.length < 3 && (
                <Button variant="outline" data-testid="sup-add-level"
                    onClick={() => onChange([...levels, { name: '' }])}>
                    {t('addLevel')}
                </Button>)}
        </div>
    );
}

// 自定义字段编辑器：key / 名称 / 类型（单选要给选项）/ 必填
function CustomFieldsEditor({ fields, onChange, t }) {
    const nextKey = () => {
        let n = 1;
        const used = new Set(fields.map((f) => f.key));
        while (used.has(`cf${n}`)) n += 1;
        return `cf${n}`;
    };
    const setF = (i, k, v) =>
        onChange(fields.map((f, x) => (x === i ? { ...f, [k]: v } : f)));
    return (
        <div data-testid="sup-cf-editor">
            {fields.map((f, i) => (
                <div key={i} className="dws-subcard">
                    <div style={{ display: 'flex', gap: 6, marginBottom: 6, alignItems: 'center', flexWrap: 'wrap' }}>
                        <input className="dws-in auto" style={{ width: 100 }} value={f.key} placeholder="key"
                            data-testid={`sup-cf-key-${i}`}
                            onChange={(e) => setF(i, 'key', e.target.value)} />
                        <input className="dws-in" style={{ flex: 1, minWidth: 120 }} value={f.label} placeholder={t('cfLabelPh')}
                            data-testid={`sup-cf-label-${i}`}
                            onChange={(e) => setF(i, 'label', e.target.value)} />
                        <select className="dws-in auto" style={{ width: 90 }} value={f.type}
                            data-testid={`sup-cf-type-${i}`}
                            onChange={(e) => setF(i, 'type', e.target.value)}>
                            {CUSTOM_TYPES.map((ty) => (
                                <option key={ty} value={ty}>{CUSTOM_TYPE_NAMES[ty]}</option>))}
                        </select>
                        <label style={{ fontSize: 12, whiteSpace: 'nowrap' }}>
                            <input type="checkbox" checked={Boolean(f.required)}
                                onChange={(e) => setF(i, 'required', e.target.checked)} />
                            {' '}{t('cfRequired')}
                        </label>
                        <button className="dws-mini"
                            onClick={() => onChange(fields.filter((_, x) => x !== i))}>✕</button>
                    </div>
                    {f.type === 'select' && (
                        <input className="dws-in" placeholder={t('cfOptionsPh')}
                            value={(f.options || []).join('，')}
                            data-testid={`sup-cf-opts-${i}`}
                            onChange={(e) => setF(i, 'options',
                                e.target.value.split(/[,，]/).map((s) => s.trim()).filter(Boolean))} />)}
                </div>
            ))}
            <Button variant="outline" data-testid="sup-add-cf"
                onClick={() => onChange([...fields,
                    { key: nextKey(), label: '', type: 'text' }])}>
                {t('addCustomField')}
            </Button>
        </div>
    );
}

function CatForm({ cat, t, onClose, onSaved }) {
    // cat 为 null → 新建；否则编辑
    const isNew = !cat;
    const [form, setForm] = useState({
        name: cat?.name || '',
        code: cat?.code || '',
        enabled: cat?.enabled ?? true,
        columns: cat?.config?.columns || [...BUILTIN_FIELDS],
        required: cat?.config?.required || [...FLOW_REQUIRED],
        sources: cat?.config?.sources || ['manual'],
        levels: cat?.config?.levels || [],
        customFields: cat?.config?.custom_fields || [],
        accept: cat?.config?.accept?.steps || [],
        periods: cat?.config?.report?.periods || [
            { period: 'weekly', gen_day: 1, due_day: 5, steps: [] },
        ],
        compSteps: cat?.config?.completion?.steps || [],
        score: Boolean(cat?.config?.completion?.score),
        change: cat?.config?.change?.steps || [],
        assess: cat?.config?.assess?.steps || [],
    });
    const [err, setErr] = useState(null);
    const [busy, setBusy] = useState(false);
    const toggle = (list, v) =>
        list.includes(v) ? list.filter((x) => x !== v) : [...list, v];
    const save = async () => {
        setBusy(true); setErr(null);
        const config = {
            columns: form.columns,
            required: form.required.filter((f) => form.columns.includes(f)),
            sources: form.sources,
            classify: cat?.config?.classify || [],
            levels: form.levels
                .filter((lv) => (lv.name || '').trim())
                .map((lv) => (lv.field ? { name: lv.name, field: lv.field } : { name: lv.name })),
            custom_fields: form.customFields
                .filter((f) => f.key.trim() && f.label.trim())
                .map((f) => {
                    const out = { key: f.key, label: f.label, type: f.type };
                    if (f.type === 'select') out.options = f.options || [];
                    if (f.required) out.required = true;
                    return out;
                }),
            accept: { steps: form.accept },
            report: { periods: form.periods },
            completion: { steps: form.compSteps, score: form.score },
            change: { steps: form.change },
            assess: { steps: form.assess },
        };
        try {
            if (isNew) {
                await api('/categories', {
                    method: 'POST',
                    body: JSON.stringify({
                        name: form.name, code: form.code, config,
                    }),
                });
            } else {
                await api(`/categories/${cat.id}`, {
                    method: 'PATCH',
                    body: JSON.stringify({
                        name: form.name, enabled: form.enabled, config,
                    }),
                });
            }
            onSaved();
        } catch (e) { setErr(e.message); } finally { setBusy(false); }
    };
    return (
        <div data-testid="sup-cat-form">
            <Field label={t('catName')}>
                <input className="dws-in" value={form.name} data-testid="sup-cat-name"
                    onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
            {isNew && (
                <Field label={t('catCode')}>
                    <input className="dws-in" value={form.code} data-testid="sup-cat-code"
                        placeholder="如 ZJH" onChange={(e) => setForm({ ...form, code: e.target.value })} /></Field>)}
            {!isNew && (
                <label style={{ fontSize: 13, display: 'block', marginBottom: 8 }}>
                    <input type="checkbox" checked={form.enabled} data-testid="sup-cat-enabled"
                        onChange={(e) => setForm({ ...form, enabled: e.target.checked })} />
                    {' '}{t('catEnabled')}
                </label>)}
            <Field label={t('showFields')}>
                <div data-testid="sup-cat-columns">
                    {BUILTIN_FIELDS.map((f) => (
                        <label key={f} className={`dws-chip ${form.columns.includes(f) ? 'on' : ''}`}>
                            <input type="checkbox" checked={form.columns.includes(f)}
                                disabled={FLOW_REQUIRED.includes(f)}
                                onChange={() => setForm({ ...form, columns: toggle(form.columns, f) })} />
                            {f}
                        </label>))}
                </div></Field>
            <Field label={t('requiredFields')}>
                <div data-testid="sup-cat-required">
                    {form.columns.map((f) => (
                        <label key={f} className={`dws-chip ${form.required.includes(f) ? 'on' : ''}`}>
                            <input type="checkbox" checked={form.required.includes(f)}
                                onChange={() => setForm({ ...form, required: toggle(form.required, f) })} />
                            {f}
                        </label>))}
                </div></Field>
            <Field label={t('sources')}>
                <div data-testid="sup-cat-sources">
                    {Object.entries(SOURCE_NAMES).map(([k, v]) => (
                        <label key={k} className={`dws-chip ${form.sources.includes(k) ? 'on' : ''}`}>
                            <input type="checkbox" checked={form.sources.includes(k)}
                                onChange={() => setForm({ ...form, sources: toggle(form.sources, k) })} />
                            {v}
                        </label>))}
                </div></Field>
            <Field label={t('levelsCfg')}>
                <LevelsEditor levels={form.levels}
                    onChange={(l) => setForm({ ...form, levels: l })} t={t} /></Field>
            <Field label={t('customFields')}>
                <CustomFieldsEditor fields={form.customFields}
                    onChange={(f) => setForm({ ...form, customFields: f })} t={t} /></Field>
            {STAGE_SECTIONS.map(([key, label]) => (
                <Field key={key} label={`${t('stageCfg')}：${label}`}>
                    <StepsEditor steps={form[key === 'completion' ? 'compSteps' : key]}
                        onChange={(s) => setForm({
                            ...form,
                            [key === 'completion' ? 'compSteps' : key]: s,
                        })} t={t} /></Field>))}
            <Field label={t('reportPeriods')}>
                <PeriodsEditor periods={form.periods}
                    onChange={(p) => setForm({ ...form, periods: p })} t={t} /></Field>
            <label style={{ fontSize: 13, display: 'block', marginBottom: 8 }}>
                <input type="checkbox" checked={form.score} data-testid="sup-cat-score"
                    onChange={(e) => setForm({ ...form, score: e.target.checked })} />
                {' '}{t('scoreOn')}
            </label>
            {err && <div className="dws-err">{err}</div>}
            <div style={{ display: 'flex', gap: 8 }}>
                <Button variant="primary" disabled={busy} onClick={save}
                    data-testid="sup-cat-save">{t('save')}</Button>
                <Button variant="outline" onClick={onClose}>{t('cancel')}</Button>
            </div>
        </div>
    );
}

function CatAdmin({ cats, t, onClose, onSaved }) {
    const [editing, setEditing] = useState(undefined); // undefined 列表 / null 新建
    return (
        <Drawer testid="sup-cat-admin" kind="mid" title={t('catAdmin')}
            onClose={onClose}>
            {editing === undefined ? (
                <>
                    {cats.map((c) => (
                        <div key={c.id} className="dws-todo" style={{ justifyContent: 'space-between' }}
                            data-testid={`sup-cat-row-${c.id}`}>
                            <span>{c.name}{c.enabled ? '' : <Pill tone="muted" style={{ marginLeft: 6 }}>{t('disabled')}</Pill>}</span>
                            <span style={{ display: 'flex', gap: 6 }}>
                                <button className="dws-mini" data-testid={`sup-cat-edit-${c.id}`}
                                    onClick={() => setEditing(c)}>{t('edit')}</button>
                            </span>
                        </div>
                    ))}
                    <Button variant="primary" data-testid="sup-cat-new"
                        style={{ marginTop: 8 }}
                        onClick={() => setEditing(null)}>{t('newCat')}</Button>
                </>
            ) : (
                <CatForm cat={editing} t={t}
                    onClose={() => setEditing(undefined)}
                    onSaved={() => { setEditing(undefined); onSaved(); }} />
            )}
        </Drawer>
    );
}

function SideBadge() {
    const [n, setN] = useState(0);
    useEffect(() => {
        let alive = true;
        const poll = () =>
            fetch('api/dsh-web-supervision/todos', {
                credentials: 'same-origin',
            })
                .then((r) => (r.ok ? r.json() : null))
                .then((b) => {
                    if (alive && b) setN((b.todos || []).length);
                })
                .catch(() => {});
        poll();
        const iv = setInterval(poll, 20000);
        return () => { alive = false; clearInterval(iv); };
    }, []);
    if (!n) return null;
    return (
        <span data-testid="sup-badge" style={{
            position: 'absolute', top: -5, right: -8,
            minWidth: 16, padding: '0 4px',
            borderRadius: 8, background: '#d1242f',
            color: '#fff', fontSize: 11, textAlign: 'center',
        }}>{n}</span>
    );
}

// S13 侧边栏角标：sidebar.toggle.badge 是全局单例槽（被
// settings-general 的更新角标占用），挂自己图标的右上角。
function PanelIcon() {
    return (
        <span style={{ position: 'relative', display: 'inline-flex' }}>
            <svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" fill="none">
                <rect x="2.5" y="1.5" width="11" height="13" rx="1.5" stroke="currentColor" />
                <path d="M5 6.5h6M5 9.5h4" stroke="currentColor" strokeLinecap="round" />
            </svg>
            <SideBadge />
        </span>
    );
}

// cordis 插件注入声明：模块级导出，列出本插件 apply 用到的服务名
// （package.json 的 dsh.client.inject 声明的是依赖包，两者都要）
export const inject = ['slots', 'locale', 'uiWorkspace', 'workspaces'];

export function apply(ctx) {
    _uiWorkspace = ctx.uiWorkspace || ctx.get('uiWorkspace') || null;
    _workspaces = ctx.workspaces || ctx.get('workspaces') || null;
    // 场景样式表：.dws- 命名空间注入一次，跟随 DSH 主题变量
    if (typeof document !== 'undefined'
        && !document.getElementById('dws-style')) {
        const el = document.createElement('style');
        el.id = 'dws-style';
        el.textContent = CSS;
        document.head.appendChild(el);
    }
    ctx.locale.register(NS, {
        zh: {
            panel: '督办', loading: '加载中…', createTask: '新建任务',
            stActive: '在办', stDue: '到期(周/月)',
            stOverdue: '超期', stDueReport: '本周应办',
            stTodo: '待办', stRead: '待阅',
            allCats: '全部类别', allStatus: '全部状态',
            batchApprove: '批量通过', reportRate: '本期上报',
            batchFailed: '以下未通过：',
            draftByAgent: '让智能体起草',
            attention: '需要关注', checks: '质检结果', checkOk: '无问题',
            mreports: '月报', mrIssue: '发起本期', mrOpen: '打开',
            mrEdit: '开始编辑', mrEditing: '编辑中', mrSave: '保存',
            mrSubmit: '确认提交', mrReject: '退回', mrBusy: '正在编辑',
            mrPlan: '计划转候选',
            exportWord: '导出 Word', exportLedger: '导出台账',
            similar: '相似任务', simConfirm: '确认', simDismiss: '排除',
            linked: '已绑定', linkedLatest: '已绑定任务的最新进展',
            cite: '引用', unlink: '解除', linkById: '任务编号或ID',
            linkAdd: '手工绑定',
            assessments: '考核记录', assessNote: '考核说明…',
            assessGo: '发起考核',
            directives: '历次要求', addDirective: '追加要求',
            directivePh: '给执行人的最新要求…',
            todoDirective: '新要求知晓', ack: '知晓',
            directiveBy: '最新要求',
            charts: '图表', chartDept: '各部门承办与办结率',
            chartCat: '各类别占比', chartTrend: '按时办结趋势',
            chartCal: '到期日历', chartTotal: '承办数',
            chartRate: '办结率', chartDue: '应办结',
            chartDoneOnTime: '按时办结',
            calWeekDays: '一,二,三,四,五,六,日',
            importLedger: '台账导入', importDoc: '文件识别',
            pickXlsx: '选择 Excel 台账', pickDoc: '选择 Word/PDF 文件',
            normPreview: '规整预览', normText: '文本预览',
            sheetCount: '张表',
            waitAgent: '已规整完成。让你的智能体读表交回候选，或直接等待。',
            refresh: '刷新', candidates: '候选任务表',
            colTitle: '任务内容', colDept: '责任部门',
            colAssist: '配合部门', colAssign: '交办时间',
            colClassify: '分类',
            colDeadline: '完成时限', colStatus: '完成状态',
            colPct: '进度%', colNote: '进展说明',
            addRow: '添加行', confirmImport: '确认导入',
            discardImport: '放弃',
            importDone: '已导入 ',
            category: '任务类别', assignDate: '交办时间', title: '任务内容',
            dept: '责任部门', pickDept: '选择部门', deptAdmin: '部门管理员',
            deptHead: '部门负责人', leadLeader: '牵头领导',
            issueLeader: '下达领导', principal: '主要负责人',
            executor: '执行人', deadline: '完成时限', remark: '备注', progress: '完成情况',
            submit: '提交', cancel: '取消',
            needLogin: '需要先登录平台', loginPlatform: '登录平台',
            myTodos: '待办', todoFill: '待落实', todoApprove: '待审批',
            code: '编号', seq: '流水号', stage: '环节', created: '创建',
            acceptCriteria: '完成标准', feedbackFreq: '反馈频率',
            feedbackFreqPh: '如：每周五',
            acceptSubmit: '落实并提交', approvalChain: '审批链',
            myStep: '轮到我审批', comment: '审批意见',
            approve: '通过', reject: '退回',
            todoReport: '待填报', due: '截止', late: '未按时反馈',
            currentReport: '本期填报', heldBy: '在办', reportContent: '填报内容',
            reportTitle: '本期填报', reportStatus: '完成状态',
            progressNote: '完成情况', progressPct: '形象进度%',
            delayNote: '延期情况', reportSubmit: '提交填报',
            todoRead: '待阅', markRead: '标为已阅',
            completionStage: '完成销项', score: '评分',
            pickScore: '选择评分',
            catAdmin: '类别配置', newCat: '新建类别', edit: '配置',
            disabled: '已停用', close: '关闭', save: '保存',
            catName: '类别名称', catCode: '编号前缀', catEnabled: '启用',
            showFields: '显示字段', requiredFields: '必填字段',
            sources: '允许来源', stageCfg: '环节审批步骤',
            reportPeriods: '填报周期', scoreOn: '完成时评分',
            genDay: '生成日', dueDay: '截止日', addPeriod: '加周期',
            addStep: '加步骤', kindApprove: '审批', kindRead: '查阅',
            levelsCfg: '分类层级', levelNamePh: '层级名称',
            levelCustom: '自填分类值', levelDept: '按责任部门',
            addLevel: '加层级', customFields: '自定义字段',
            cfLabelPh: '显示名称', cfRequired: '必填',
            cfOptionsPh: '选项，逗号分隔', addCustomField: '加字段',
            ctText: '文本', ctNumber: '数字', ctDate: '日期',
            ctSelect: '单选', ctUser: '人员', ctDept: '部门',
            uncategorized: '未分类', filterLabel: '筛选',
            allDepts: '各部门', assistDepts: '配合部门',
            declareTask: '部门申报', notIncluded: '未纳入督办',
            declOneDept: '申报须且只能选一个责任部门',
            includeInSup: '纳入督办',
            assistDept: '配合', assistNote: '补充进展',
            assistNotePh: '补充本部门进展（不走审批）',
            submitChange: '提交变更申请', newCriteria: '新完成标准',
            newDeadline: '新完成时限', changeReason: '申请理由',
            changeHistory: '变更记录', rejectReason: '退回意见',
            mrTplDefault: '默认模板', mrTplAdmin: '模板维护',
            mrTplNew: '新建模板', mrTplDisabled: '已停用',
            mrTplDisable: '停用', mrTplEnable: '启用',
            mrTplDel: '删除', mrTplName: '模板名',
            mrTplSecs: '章节（每行一个）',
            mrTplTable: '附表名',
            mrTplCols: '列名（逗号分隔）',
            mrTplCats: '限定类别（不选=全部）',
            mrTplAddTable: '加附表', mrTplRmTable: '删此表',
            noTasks: '暂无任务', clearFilter: '清除数字筛选',
            meRoleInsp: '督办专责', meRoleDept: '部门管理员',
            meRoleHead: '部门负责人', meRoleMember: '成员',
        },
        en: {
            panel: 'Supervision', loading: 'Loading…', createTask: 'New task',
            stActive: 'Active', stDue: 'Due(w/m)',
            stOverdue: 'Overdue', stDueReport: 'Due this week',
            stTodo: 'To-do', stRead: 'To-read',
            allCats: 'All categories', allStatus: 'All states',
            batchApprove: 'Approve all', reportRate: 'Reported',
            batchFailed: 'Failed:',
            draftByAgent: 'Draft by agent',
            directives: 'Directives', addDirective: 'Add directive',
            directivePh: 'Latest directive for the executor…',
            todoDirective: 'New directive', ack: 'Ack',
            directiveBy: 'Directive',
            charts: 'Charts', chartDept: 'By dept & done rate',
            chartCat: 'By category', chartTrend: 'On-time trend',
            chartCal: 'Due calendar', chartTotal: 'Total',
            chartRate: 'Done rate', chartDue: 'Due',
            chartDoneOnTime: 'Done on time',
            calWeekDays: 'Mon,Tue,Wed,Thu,Fri,Sat,Sun',
            importLedger: 'Ledger import', importDoc: 'File import',
            pickXlsx: 'Pick xlsx ledger', pickDoc: 'Pick Word/PDF',
            normPreview: 'Normalized preview', normText: 'Text preview',
            sheetCount: 'sheets',
            waitAgent: 'Normalized. Let your agent read it and post candidates.',
            refresh: 'Refresh', candidates: 'Candidate tasks',
            colTitle: 'Title', colDept: 'Departments',
            colAssist: 'Assist', colAssign: 'Assigned',
            colClassify: 'Classify',
            colDeadline: 'Deadline', colStatus: 'Status',
            colPct: 'Pct%', colNote: 'Progress note',
            addRow: 'Add row', confirmImport: 'Confirm import',
            discardImport: 'Discard',
            importDone: 'Imported ',
            category: 'Category', assignDate: 'Assigned', title: 'Task',
            dept: 'Department', pickDept: 'Pick…', deptAdmin: 'Dept admin',
            deptHead: 'Dept head', leadLeader: 'Lead',
            issueLeader: 'Issued by', principal: 'Principal',
            executor: 'Assignee', deadline: 'Deadline', remark: 'Note', progress: 'Progress',
            submit: 'Submit', cancel: 'Cancel',
            needLogin: 'Platform sign-in required',
            loginPlatform: 'Sign in to platform',
            myTodos: 'My todos', todoFill: 'To fill', todoApprove: 'To approve',
            code: 'Code', seq: 'Seq', stage: 'Stage', created: 'Created',
            acceptCriteria: 'Acceptance criteria', feedbackFreq: 'Feedback freq.',
            feedbackFreqPh: 'e.g. every Friday',
            acceptSubmit: 'Submit acceptance', approvalChain: 'Approval chain',
            myStep: 'My turn to approve', comment: 'Comment',
            approve: 'Approve', reject: 'Return',
            todoReport: 'To report', due: 'Due', late: 'Late',
            currentReport: 'Current report', heldBy: 'With', reportContent: 'Reported',
            reportTitle: 'Report', reportStatus: 'Status',
            progressNote: 'Progress', progressPct: 'Progress %',
            delayNote: 'Delay reason', reportSubmit: 'Submit report',
            todoRead: 'To read', markRead: 'Mark read',
            completionStage: 'Completion', score: 'Score',
            pickScore: 'Pick score',
            catAdmin: 'Categories', newCat: 'New category', edit: 'Config',
            disabled: 'Disabled', close: 'Close', save: 'Save',
            catName: 'Name', catCode: 'Code prefix', catEnabled: 'Enabled',
            showFields: 'Shown fields', requiredFields: 'Required',
            sources: 'Sources', stageCfg: 'Stage steps',
            reportPeriods: 'Report periods', scoreOn: 'Score on completion',
            genDay: 'Gen day', dueDay: 'Due day', addPeriod: 'Add period',
            addStep: 'Add step', kindApprove: 'Approve', kindRead: 'Read',
            levelsCfg: 'Classify levels', levelNamePh: 'Level name',
            levelCustom: 'Custom value', levelDept: 'By department',
            addLevel: 'Add level', customFields: 'Custom fields',
            cfLabelPh: 'Label', cfRequired: 'Required',
            cfOptionsPh: 'Options, comma-separated', addCustomField: 'Add field',
            ctText: 'Text', ctNumber: 'Number', ctDate: 'Date',
            ctSelect: 'Select', ctUser: 'Person', ctDept: 'Dept',
            uncategorized: 'Uncategorized', filterLabel: 'Filter',
            allDepts: 'All departments', assistDepts: 'Assisting',
            assistDept: 'assisting', assistNote: 'Add note',
            assistNotePh: 'Supplement progress (no approval)',
            submitChange: 'Request change', newCriteria: 'New criteria',
            newDeadline: 'New deadline', changeReason: 'Reason',
            changeHistory: 'Change history', rejectReason: 'Rejection',
            mrTplDefault: 'Default template',
            mrTplAdmin: 'Templates', mrTplNew: 'New template',
            mrTplDisabled: 'disabled', mrTplDisable: 'Disable',
            mrTplEnable: 'Enable', mrTplDel: 'Delete',
            mrTplName: 'Template name',
            mrTplSecs: 'Sections (one per line)',
            mrTplTable: 'Table name',
            mrTplCols: 'Columns (comma-separated)',
            mrTplCats: 'Limit categories (none = all)',
            mrTplAddTable: 'Add table', mrTplRmTable: 'Remove table',
            mreports: 'Monthly reports', mrIssue: 'Issue period',
            mrOpen: 'Open', mrEdit: 'Start editing', mrEditing: 'editing',
            mrSave: 'Save', mrSubmit: 'Submit', mrReject: 'Return',
            mrBusy: 'is editing', mrPlan: 'Plan to candidates',
            exportWord: 'Export Word', exportLedger: 'Export ledger',
            similar: 'Similar tasks', simConfirm: 'Confirm',
            simDismiss: 'Dismiss', linked: 'Linked',
            linkedLatest: 'Latest progress of linked task',
            cite: 'Cite', unlink: 'Unlink', linkById: 'Task code or ID',
            linkAdd: 'Link manually',
            assessments: 'Assessments', assessNote: 'Assessment note…',
            assessGo: 'Launch assessment',
            attention: 'Needs attention',
            checks: 'QC results', checkOk: 'No issues',
            declareTask: 'Dept declaration',
            declOneDept: 'Declare exactly one responsible department',
            notIncluded: 'Not supervised', includeInSup: 'Include in supervision',
            noTasks: 'No tasks yet', clearFilter: 'Clear stat filter',
            meRoleInsp: 'Inspector', meRoleDept: 'Dept admin',
            meRoleHead: 'Dept head', meRoleMember: 'Member',
        },
    });
    const t = ctx.locale.bind(NS);
    // S13 入口角标：侧边栏"督办"入口未办数量，20s 轮询更新
    ctx.slots.register(
        { name: 'main', key: PANEL_ID, locale: NS, inject: () => ({ t }) },
        Panel,
    );
    ctx.slots.inject('sidebar.panellist', () =>
        ctx.slots.register(
            {
                name: 'sidebar.panellist', id: PANEL_ID, order: 80,
                locale: NS, label: () => t('panel'),
            },
            PanelIcon,
        ),
    );
}
