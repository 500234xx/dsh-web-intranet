import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Button, Field, Input, Modal, Tag, platformFetch } from '@dsh-web/ui';

function arrayBufferToBase64(buf) {
  const bytes = new Uint8Array(buf);
  let bin = '';
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
  }
  return btoa(bin);
}

/**
 * 原地发起共享 / 调整成员弹窗：
 * - 结构化成员权限表（可协同编辑 / 仅查看 / 移除），绝不使用裸文本框；
 * - 支持按人检索点选 + 按部门一键展开成员（复用 /api/idp/directory）；
 * - 完整守护中文输入法 composition 态。
 */
export function ShareDialog({
  open = false,
  mode = 'create', // 'create' | 'edit'
  target = null, // create: { kind, relPath, title, downloadUrl? } | edit: shareObj
  onClose,
  onSaved,
}) {
  const [directory, setDirectory] = useState({ users: [], orgs: [] });
  const [dirLoading, setDirLoading] = useState(false);
  const [dirErr, setDirErr] = useState('');

  const [members, setMembers] = useState([]);
  const [defaultRole, setDefaultRole] = useState('editor');
  const [searchText, setSearchText] = useState('');
  const [filterQ, setFilterQ] = useState('');
  const [selectedDept, setSelectedDept] = useState('');
  const [saving, setSaving] = useState(false);
  const [saveErr, setSaveErr] = useState('');
  const composingRef = useRef(false);

  useEffect(() => {
    if (!open) return;
    setSaveErr('');
    setSearchText('');
    setFilterQ('');
    setSelectedDept('');
    if (mode === 'edit' && target && Array.isArray(target.acl)) {
      setMembers(
        target.acl.map((a) => ({
          username: a.username,
          real_name: a.real_name || a.username,
          dept_label: a.dept_label || '',
          role: a.role === 'editor' ? 'editor' : 'viewer',
        })),
      );
    } else {
      setMembers([]);
    }

    let cancelled = false;
    setDirLoading(true);
    setDirErr('');
    platformFetch('/services/platform', '/api/idp/directory')
      .then((res) => {
        if (cancelled) return;
        setDirectory({
          users: Array.isArray(res?.users) ? res.users.filter((u) => u.enabled !== false) : [],
          orgs: Array.isArray(res?.orgs) ? res.orgs : [],
        });
      })
      .catch((err) => {
        if (!cancelled) setDirErr(err?.message || '读取组织人员名录失败');
      })
      .finally(() => {
        if (!cancelled) setDirLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, mode, target]);

  const userNameMap = useMemo(() => {
    const m = new Map();
    for (const u of directory.users) {
      if (u && u.username) m.set(u.username, u);
    }
    return m;
  }, [directory.users]);

  const deptOptions = useMemo(() => {
    const opts = [];
    const seen = new Set();
    for (const o of directory.orgs) {
      const id = String(o.bizorg_id || '').trim();
      const name = String(o.bizorg_name || o.short_name || id).trim();
      if (id && !seen.has(id)) {
        seen.add(id);
        opts.push({ id, label: name });
      }
    }
    if (!opts.length) {
      for (const u of directory.users) {
        const d = String(u.dept || u.dept_path || '').trim();
        if (d && !seen.has(d)) {
          seen.add(d);
          opts.push({ id: d, label: d });
        }
      }
    }
    return opts;
  }, [directory]);

  const filteredCandidates = useMemo(() => {
    const q = filterQ.trim().toLowerCase();
    const existing = new Set(members.map((m) => m.username));
    return directory.users
      .filter((u) => {
        if (!u?.username || existing.has(u.username)) return false;
        if (!q) return true;
        return (
          String(u.username).toLowerCase().includes(q) ||
          String(u.real_name || '').toLowerCase().includes(q) ||
          String(u.dept || u.dept_path || '').toLowerCase().includes(q)
        );
      })
      .slice(0, 30);
  }, [directory.users, filterQ, members]);

  const addUser = (u, roleOverride) => {
    const uname = String(u.username || '').trim();
    if (!uname) return;
    setMembers((prev) => {
      if (prev.some((m) => m.username === uname)) return prev;
      return [
        ...prev,
        {
          username: uname,
          real_name: u.real_name || uname,
          dept_label: u.dept || u.dept_path || '',
          role: roleOverride || defaultRole,
        },
      ];
    });
  };

  const handleAddDepartment = () => {
    if (!selectedDept) return;
    const deptObj = deptOptions.find((d) => d.id === selectedDept);
    const label = deptObj ? deptObj.label : selectedDept;
    const matched = directory.users.filter((u) => {
      const oids = Array.isArray(u.bizorg_ids) ? u.bizorg_ids.map(String) : [];
      if (u.bizorg_id) oids.push(String(u.bizorg_id));
      return (
        oids.includes(selectedDept) ||
        String(u.dept || '').trim() === selectedDept ||
        String(u.dept_path || '').trim() === selectedDept
      );
    });
    if (!matched.length) {
      setSaveErr(`部门「${label}」下暂无可添加的有效成员`);
      return;
    }
    setSaveErr('');
    setMembers((prev) => {
      const next = [...prev];
      const existing = new Set(next.map((m) => m.username));
      for (const u of matched) {
        if (!existing.has(u.username)) {
          existing.add(u.username);
          next.push({
            username: u.username,
            real_name: u.real_name || u.username,
            dept_label: label,
            role: defaultRole,
          });
        }
      }
      return next;
    });
    setSelectedDept('');
  };

  const handleSubmit = async () => {
    if (!target || saving) return;
    if (members.length === 0) {
      setSaveErr('请至少选择一名协作成员或按部门展开添加');
      return;
    }
    setSaving(true);
    setSaveErr('');
    try {
      const aclPayload = members.map((m) => ({
        username: m.username,
        role: m.role,
        dept_label: m.dept_label || '',
      }));
      let res;
      if (mode === 'edit') {
        res = await platformFetch(
          '/services/platform',
          `/api/library/shares/${encodeURIComponent(target.share_id)}/acl`,
          {
            method: 'PUT',
            body: { acl: aclPayload },
          },
        );
      } else {
        let contentB64 = '';
        if (target.kind === 'file' && target.downloadUrl) {
          const fileResp = await fetch(target.downloadUrl, { credentials: 'same-origin' });
          if (!fileResp.ok) throw new Error('读取待共享文件原件失败');
          contentB64 = arrayBufferToBase64(await fileResp.arrayBuffer());
        }
        res = await platformFetch('/services/platform', '/api/library/shares', {
          method: 'POST',
          body: {
            kind: target.kind || 'file',
            source_rel_path: target.relPath || '',
            title: target.title || '',
            filename: target.title || '',
            content_b64: contentB64 || undefined,
            acl: aclPayload,
          },
        });
      }
      if (onSaved) onSaved(res?.share || null);
      if (onClose) onClose();
    } catch (err) {
      setSaveErr(err?.message || '保存共享配置失败');
    } finally {
      setSaving(false);
    }
  };

  const modalTitle =
    mode === 'edit'
      ? `调整协作成员 · ${target?.title || ''}`
      : `发起共享协同 · ${target?.title || ''}`;

  return (
    <Modal
      open={open}
      size="m"
      title={modalTitle}
      onClose={onClose}
      testId="library-share-modal"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            取消
          </Button>
          <Button
            variant="primary"
            busy={saving}
            onClick={handleSubmit}
            data-testid="library-share-submit"
          >
            {mode === 'edit' ? '保存成员与权限' : '确认发起共享'}
          </Button>
        </>
      }
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
          <span style={{ fontSize: 13, color: 'var(--q-text-2)' }}>新增成员默认权限：</span>
          <select
            value={defaultRole}
            onChange={(e) => setDefaultRole(e.target.value)}
            style={{
              height: 32,
              borderRadius: 6,
              border: '1px solid var(--q-line)',
              padding: '0 8px',
              background: 'var(--q-surface-1)',
              color: 'var(--q-text-1)',
              fontSize: 13,
            }}
            data-testid="share-default-role-select"
          >
            <option value="editor">可协同编辑</option>
            <option value="viewer">仅查看</option>
          </select>
        </div>

        <Field label="按部门一键展开添加">
          <div style={{ display: 'flex', gap: 8 }}>
            <select
              value={selectedDept}
              onChange={(e) => setSelectedDept(e.target.value)}
              style={{
                flex: 1,
                height: 34,
                borderRadius: 6,
                border: '1px solid var(--q-line)',
                padding: '0 8px',
                background: 'var(--q-surface-1)',
                color: 'var(--q-text-1)',
                fontSize: 13,
              }}
              data-testid="share-dept-select"
            >
              <option value="">{dirLoading ? '加载组织部门中…' : '选择部门一键添加全员'}</option>
              {deptOptions.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.label}
                </option>
              ))}
            </select>
            <Button
              size="sm"
              variant="secondary"
              disabled={!selectedDept}
              onClick={handleAddDepartment}
              data-testid="share-dept-add-btn"
            >
              展开添加
            </Button>
          </div>
        </Field>

        <Field label="按人员检索点选">
          <Input
            value={searchText}
            onCompositionStart={() => {
              composingRef.current = true;
            }}
            onCompositionEnd={(e) => {
              composingRef.current = false;
              setFilterQ(e.target.value);
            }}
            onChange={(e) => {
              const v = e.target.value;
              setSearchText(v);
              if (!composingRef.current) setFilterQ(v);
            }}
            placeholder="输入姓名、域账号或部门筛选…"
            data-testid="share-user-search"
          />
          {dirErr ? (
            <div style={{ color: 'var(--q-danger)', fontSize: 12, marginTop: 4 }}>{dirErr}</div>
          ) : (
            <div
              style={{
                display: 'flex',
                flexWrap: 'wrap',
                gap: 6,
                marginTop: 8,
                maxHeight: 112,
                overflowY: 'auto',
              }}
            >
              {filteredCandidates.map((u) => (
                <button
                  key={u.username}
                  type="button"
                  onClick={() => addUser(u)}
                  data-testid={`share-pick-user-${u.username}`}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 4,
                    padding: '4px 10px',
                    borderRadius: 999,
                    border: '1px solid var(--q-line)',
                    background: 'var(--q-surface-1)',
                    color: 'var(--q-text-1)',
                    fontSize: 12,
                    cursor: 'pointer',
                  }}
                >
                  <span>+ {u.real_name || u.username}</span>
                  {u.dept ? <span style={{ color: 'var(--q-text-3)' }}>({u.dept})</span> : null}
                </button>
              ))}
              {!dirLoading && !filteredCandidates.length ? (
                <span style={{ fontSize: 12, color: 'var(--q-text-3)' }}>暂无更多匹配人员</span>
              ) : null}
            </div>
          )}
        </Field>

        <Field label={`已授权成员（${members.length} 人）`}>
          {members.length === 0 ? (
            <div style={{ fontSize: 12.5, color: 'var(--q-text-3)', padding: '10px 0' }}>
              暂未添加成员，请从上方按人员或部门添加。
            </div>
          ) : (
            <div style={{ maxHeight: 200, overflowY: 'auto', border: '1px solid var(--q-line)', borderRadius: 6 }}>
              <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
                <thead>
                  <tr style={{ background: 'var(--q-surface-2)', textAlign: 'left' }}>
                    <th style={{ padding: '6px 10px' }}>成员</th>
                    <th style={{ padding: '6px 10px' }}>部门</th>
                    <th style={{ padding: '6px 10px', width: 132 }}>权限</th>
                    <th style={{ padding: '6px 10px', width: 64 }}>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {members.map((m) => {
                    const info = userNameMap.get(m.username);
                    return (
                      <tr key={m.username} style={{ borderTop: '1px solid var(--q-line)' }}>
                        <td style={{ padding: '6px 10px', fontWeight: 500 }}>
                          {info?.real_name || m.real_name || m.username}
                          <span style={{ color: 'var(--q-text-3)', marginLeft: 4, fontSize: 12 }}>
                            ({m.username})
                          </span>
                        </td>
                        <td style={{ padding: '6px 10px', color: 'var(--q-text-2)' }}>
                          {m.dept_label || info?.dept || '—'}
                        </td>
                        <td style={{ padding: '6px 10px' }}>
                          <select
                            value={m.role}
                            onChange={(e) => {
                              const nextRole = e.target.value;
                              setMembers((prev) =>
                                prev.map((x) => (x.username === m.username ? { ...x, role: nextRole } : x)),
                              );
                            }}
                            style={{
                              height: 28,
                              borderRadius: 4,
                              border: '1px solid var(--q-line)',
                              background: 'var(--q-surface-1)',
                              color: 'var(--q-text-1)',
                              fontSize: 12,
                            }}
                          >
                            <option value="editor">可协同编辑</option>
                            <option value="viewer">仅查看</option>
                          </select>
                        </td>
                        <td style={{ padding: '6px 10px' }}>
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => setMembers((prev) => prev.filter((x) => x.username !== m.username))}
                          >
                            移除
                          </Button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Field>

        {saveErr ? (
          <Tag tone="danger">{saveErr}</Tag>
        ) : null}
      </div>
    </Modal>
  );
}
