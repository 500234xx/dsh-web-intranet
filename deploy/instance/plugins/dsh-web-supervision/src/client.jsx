// 督办插件浏览器侧：侧栏入口 + 督办页面（类别区块/任务表/建单侧边面板）。
// 由 build.mjs 经 esbuild 打包成 lib/client.js 的模块工厂形式。
// 表格用 spec 指定的 TanStack Table（@tanstack/react-table）；侧边滑出
// 面板用固定定位自绘——DSH 没有现成的 drawer/日期控件，S 系列沿用此做法。
import React, { useEffect, useMemo, useState } from 'react';
import {
    createColumnHelper,
    flexRender,
    getCoreRowModel,
    useReactTable,
} from '@tanstack/react-table';
// spec 要求按钮/输入用 DSH 自带控件；Select/Textarea/日期
// 该包在 0.2.2-rc.2 没有导出，维持原生（spec 允许原生日期）。
import { Button, Input } from '@deepseek-ai/dsh-client-ui-primitives';

const NS = 'dsh-web-supervision';
const PANEL_ID = 'dsh-web-supervision';
const API = 'api/dsh-web-supervision';

const COLUMNS = [
    { key: 'assign_date', label: '交办时间' },
    { key: 'title', label: '任务内容' },
    { key: 'lead_leader', label: '牵头领导' },
    { key: 'dept_name', label: '责任部门' },
    { key: 'deadline', label: '完成时限' },
    { key: 'progress', label: '完成情况' },
    { key: 'status', label: '完成状态' },
    { key: 'remark', label: '备注' },
];

const ST = {
    block: { border: '1px solid var(--border-color,#e1e4e8)', borderRadius: 8, margin: '0 0 12px' },
    blockHead: {
        display: 'flex', alignItems: 'center', gap: 8, cursor: 'pointer',
        padding: '8px 12px', fontWeight: 600, userSelect: 'none',
    },
    table: { width: '100%', borderCollapse: 'collapse', fontSize: 13 },
    th: { textAlign: 'left', padding: '6px 10px', borderTop: '1px solid var(--border-color,#e1e4e8)', color: 'var(--fg-muted,#666)', fontWeight: 500 },
    td: { padding: '6px 10px', borderTop: '1px solid var(--border-color,#f0f0f0)', verticalAlign: 'top' },
    detail: { background: 'var(--bg-muted,#fafafa)', fontSize: 12, lineHeight: 1.7 },
    drawer: {
        position: 'fixed', top: 0, right: 0, bottom: 0, width: 380,
        background: 'var(--bg-color,#fff)', borderLeft: '1px solid var(--border-color,#e1e4e8)',
        boxShadow: '-4px 0 16px rgba(0,0,0,.12)', zIndex: 1000,
        padding: 16, overflowY: 'auto',
    },
    field: { marginBottom: 10 },
    label: { display: 'block', fontSize: 12, marginBottom: 4, color: 'var(--fg-muted,#666)' },
    input: { width: '100%', padding: '6px 8px', border: '1px solid var(--border-color,#d0d7de)', borderRadius: 6, boxSizing: 'border-box' },
    btn: { padding: '6px 14px', borderRadius: 6, border: '1px solid var(--border-color,#d0d7de)', background: 'var(--bg-color,#fff)', cursor: 'pointer' },
    btnPrimary: { padding: '6px 14px', borderRadius: 6, border: 'none', background: '#1f6feb', color: '#fff', cursor: 'pointer' },
};

async function api(path, opts) {
    const r = await fetch(`${API}${path}`, {
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        ...opts,
    });
    const body = await r.json().catch(() => ({}));
    if (!r.ok) throw Object.assign(new Error(body.error || `HTTP ${r.status}`), { status: r.status });
    return body;
}

function Field({ label, children }) {
    return (
        <div style={ST.field}>
            <span style={ST.label}>{label}</span>
            {children}
        </div>
    );
}

function CreateDrawer({ t, categories, onClose, onCreated }) {
    const [depts, setDepts] = useState(null);
    const [form, setForm] = useState({
        category_id: categories[0]?.id, assign_date: '', title: '',
        dept_id: '', lead_leader: '', dept_admin: '', dept_head: '',
        issue_leader: '', principal: '', executor: '',
        deadline: '', progress: '', status: '推进中', remark: '',
    });
    const [err, setErr] = useState(null);
    const [busy, setBusy] = useState(false);
    const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });

    useEffect(() => {
        api('/depts').then((b) => setDepts(b)).catch((e) => setErr(e.message));
    }, []);
    const pickDept = (e) => {
        const id = Number(e.target.value);
        const d = (depts?.departments || []).find((x) => x.id === id);
        setForm({
            ...form, dept_id: id,
            // 选定责任部门自动带出三角色，仍可改
            lead_leader: d?.roles?.leader || '',
            dept_admin: d?.roles?.admin || '',
            dept_head: d?.roles?.head || '',
            principal: depts?.principal || '',
        });
    };
    const submit = async () => {
        setBusy(true); setErr(null);
        try {
            await api('/tasks', { method: 'POST', body: JSON.stringify(form) });
            onCreated();
        } catch (e) { setErr(e.message); } finally { setBusy(false); }
    };
    return (
        <div style={ST.drawer} data-testid="sup-drawer">
            <h3 style={{ marginTop: 0 }}>{t('createTask')}</h3>
            <Field label={t('category')}>
                <select style={ST.input} value={form.category_id} onChange={set('category_id')}>
                    {categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                </select>
            </Field>
            <Field label={t('assignDate')}><input type="date" style={ST.input} value={form.assign_date} onChange={set('assign_date')} /></Field>
            <Field label={t('title')}><textarea style={{ ...ST.input, minHeight: 60 }} value={form.title} onChange={set('title')} /></Field>
            <Field label={t('dept')}>
                <select style={ST.input} value={form.dept_id} onChange={pickDept}>
                    <option value="">{t('pickDept')}</option>
                    {(depts?.departments || []).map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
                </select>
            </Field>
            <Field label={t('deptAdmin')}><Input style={ST.input} value={form.dept_admin} onChange={set('dept_admin')} /></Field>
            <Field label={t('deptHead')}><Input style={ST.input} value={form.dept_head} onChange={set('dept_head')} /></Field>
            <Field label={t('leadLeader')}><Input style={ST.input} value={form.lead_leader} onChange={set('lead_leader')} /></Field>
            <Field label={t('issueLeader')}><Input style={ST.input} value={form.issue_leader} onChange={set('issue_leader')} /></Field>
            <Field label={t('principal')}><Input style={ST.input} value={form.principal} onChange={set('principal')} /></Field>
            <Field label={t('executor')}><Input style={ST.input} value={form.executor} onChange={set('executor')} /></Field>
            <Field label={t('deadline')}><input type="date" style={ST.input} value={form.deadline} onChange={set('deadline')} /></Field>
            <Field label={t('remark')}><Input style={ST.input} value={form.remark} onChange={set('remark')} /></Field>
            {err && <div style={{ color: '#cf222e', fontSize: 12, marginBottom: 8 }}>{err}</div>}
            <div style={{ display: 'flex', gap: 8 }}>
                <Button variant="primary" disabled={busy} onClick={submit}>{t('submit')}</Button>
                <Button variant="outline" onClick={onClose}>{t('cancel')}</Button>
            </div>
        </div>
    );
}

function TaskTable({ tasks, deptNames }) {
    const [open, setOpen] = useState(null);
    const col = createColumnHelper();
    const columns = useMemo(
        () => COLUMNS.map((c) =>
            col.accessor((r) => (c.key === 'dept_name' ? deptNames[r.dept_id] || r.dept_id : r[c.key]), { id: c.key, header: c.label })),
        [deptNames],
    );
    const table = useReactTable({ data: tasks, columns, getCoreRowModel: getCoreRowModel() });
    return (
        <table style={ST.table}>
            <thead>
                {table.getHeaderGroups().map((hg) => (
                    <tr key={hg.id}>{hg.headers.map((h) => <th key={h.id} style={ST.th}>{flexRender(h.column.columnDef.header, h.getContext())}</th>)}</tr>
                ))}
            </thead>
            <tbody>
                {table.getRowModel().rows.map((row) => (
                    <React.Fragment key={row.id}>
                        <tr style={{ cursor: 'pointer' }} onClick={() => setOpen(open === row.original.id ? null : row.original.id)} data-testid={`sup-task-${row.original.id}`}>
                            {row.getVisibleCells().map((c) => <td key={c.id} style={ST.td}>{flexRender(c.column.columnDef.cell ?? c.column.columnDef.header, c.getContext())}</td>)}
                        </tr>
                        {open === row.original.id && (
                            <tr><td colSpan={COLUMNS.length} style={{ ...ST.td, ...ST.detail }}>
                                <div>编号 {row.original.code} · 流水号 {row.original.seq} · {row.original.category_name}</div>
                                <div>部门管理员：{row.original.dept_admin || '—'} · 部门负责人：{row.original.dept_head || '—'} · 下达领导：{row.original.issue_leader || '—'} · 主要负责人：{row.original.principal || '—'} · 执行人：{row.original.executor || '—'}</div>
                                <div>创建：{row.original.created_by} {row.original.created_at}</div>
                            </td></tr>
                        )}
                    </React.Fragment>
                ))}
            </tbody>
        </table>
    );
}

function CategoryBlock({ cat, tasks, deptNames }) {
    const [folded, setFolded] = useState(false);
    return (
        <div style={ST.block} data-testid={`sup-cat-${cat.id}`}>
            <div style={ST.blockHead} onClick={() => setFolded(!folded)}>
                <span>{folded ? '▸' : '▾'}</span>
                <span>{cat.name}</span>
                <span style={{ color: 'var(--fg-muted,#888)', fontWeight: 400 }}>({tasks.length})</span>
            </div>
            {!folded && <TaskTable tasks={tasks} deptNames={deptNames} />}
        </div>
    );
}

function Panel({ t }) {
    const [cats, setCats] = useState(null);
    const [tasks, setTasks] = useState(null);
    const [me, setMe] = useState(null);
    const [deptNames, setDeptNames] = useState({});
    const [drawer, setDrawer] = useState(false);
    const load = () => {
        api('/categories').then((b) => setCats(b.categories));
        api('/tasks').then((b) => setTasks(b.tasks));
        api('/me').then((b) => setMe(b));
    };
    useEffect(load, []);
    // 部门名展示：走插件宿主代理（实例令牌），不要求用户先有平台会话
    useEffect(() => {
        fetch('api/dsh-web-supervision/org', { credentials: 'same-origin' })
            .then((r) => (r.ok ? r.json() : null))
            .then((b) => {
                if (b) setDeptNames(Object.fromEntries((b.departments || []).map((d) => [d.id, d.name])));
            })
            .catch(() => {});
    }, [tasks]);
    if (!cats || !tasks) return <div style={{ padding: 16 }}>{t('loading')}</div>;
    return (
        <div style={{ padding: 16 }} data-testid="sup-panel">
            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 12 }}>
                <h2 style={{ margin: 0 }}>{t('panel')}</h2>
                {me?.inspector && <Button variant="primary" onClick={() => setDrawer(true)} data-testid="sup-create">{t('createTask')}</Button>}
            </div>
            {cats.map((c) => (
                <CategoryBlock key={c.id} cat={c} deptNames={deptNames}
                    tasks={tasks.filter((x) => x.category_id === c.id)} />
            ))}
            {drawer && (
                <CreateDrawer t={t} categories={cats.filter((c) => c.enabled)}
                    onClose={() => setDrawer(false)}
                    onCreated={() => { setDrawer(false); load(); }} />
            )}
        </div>
    );
}

function PanelIcon() {
    return <span aria-hidden="true">督</span>;
}

export function apply(ctx) {
    ctx.locale.register(NS, {
        zh: {
            panel: '督办', loading: '加载中…', createTask: '新建任务',
            category: '任务类别', assignDate: '交办时间', title: '任务内容',
            dept: '责任部门', pickDept: '选择部门', deptAdmin: '部门管理员',
            deptHead: '部门负责人', leadLeader: '牵头领导',
            issueLeader: '下达领导', principal: '主要负责人',
            executor: '执行人', deadline: '完成时限', remark: '备注',
            submit: '提交', cancel: '取消',
        },
        en: {
            panel: 'Supervision', loading: 'Loading…', createTask: 'New task',
            category: 'Category', assignDate: 'Assigned', title: 'Task',
            dept: 'Department', pickDept: 'Pick…', deptAdmin: 'Dept admin',
            deptHead: 'Dept head', leadLeader: 'Lead',
            issueLeader: 'Issued by', principal: 'Principal',
            executor: 'Assignee', deadline: 'Deadline', remark: 'Note',
            submit: 'Submit', cancel: 'Cancel',
        },
    });
    const t = ctx.locale.bind(NS);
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
