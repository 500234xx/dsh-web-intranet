import React, { useCallback, useEffect, useState } from 'react';
import { Button, Combobox, Drawer, EmptyState, Field, PersonPicker, Tag, platformFetch, useToast } from '@dsh-web/ui';
import { PBASE } from '../libraryStyles.js';

export function SpaceMembersDrawer({ space, directoryUsers = [], onClose }) {
  const toast = useToast();
  const [members, setMembers] = useState([]);
  const [pickedUser, setPickedUser] = useState('');
  const [role, setRole] = useState('can_edit');
  const [busy, setBusy] = useState(false);

  const loadMembers = useCallback(async () => {
    if (!space) return;
    try {
      const res = await platformFetch(PBASE, `/api/library/spaces/${encodeURIComponent(space.id)}/members`);
      setMembers(Array.isArray(res.members) ? res.members : []);
    } catch {
      // ignore
    }
  }, [space]);

  useEffect(() => {
    void loadMembers();
  }, [loadMembers]);

  if (!space) return null;

  const handleAdd = async () => {
    if (!pickedUser) return;
    setBusy(true);
    try {
      const res = await platformFetch(PBASE, `/api/library/spaces/${encodeURIComponent(space.id)}/members`, {
        method: 'POST',
        body: { username: pickedUser, role },
      });
      setMembers(Array.isArray(res.members) ? res.members : []);
      setPickedUser('');
      if (toast) toast('协作者权限已更新');
    } catch (err) {
      if (toast) toast(err.message || '添加协作者失败', 'danger');
    } finally {
      setBusy(false);
    }
  };

  const handleRemove = async (username) => {
    try {
      await platformFetch(
        PBASE,
        `/api/library/spaces/${encodeURIComponent(space.id)}/members/${encodeURIComponent(username)}`,
        { method: 'DELETE' },
      );
      await loadMembers();
      if (toast) toast('已移除协作者');
    } catch (err) {
      if (toast) toast(err.message || '移除失败', 'danger');
    }
  };

  const normalizedUsers = directoryUsers.map((u) => ({
    username: u.username,
    display_name: u.real_name || u.username,
    dept_name: u.dept || '',
  }));

  return (
    <Drawer
      open={Boolean(space)}
      size="m"
      eyebrow="团队空间"
      title={`${space.name} · 成员权限`}
      onClose={onClose}
      testId="space-members-drawer"
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
        {space.can_manage_members ? (
          <div
            style={{
              display: 'flex',
              flexDirection: 'column',
              gap: 12,
              paddingBottom: 16,
              borderBottom: '1px solid var(--q-line)',
            }}
          >
            <Field label="添加协作者">
              <PersonPicker
                users={normalizedUsers}
                value={pickedUser}
                onChange={setPickedUser}
                placeholder="搜索姓名或部门添加成员…"
              />
            </Field>
            <div style={{ display: 'flex', gap: 8, alignItems: 'flex-end' }}>
              <div style={{ flex: 1 }}>
                <Field label="访问权限">
                  <Combobox
                    value={role}
                    onChange={(v) => setRole(v || 'can_edit')}
                    options={[
                      { value: 'can_edit', label: '可编辑' },
                      { value: 'view_only', label: '仅查看' },
                    ]}
                  />
                </Field>
              </div>
              <Button variant="primary" busy={busy} disabled={!pickedUser} onClick={handleAdd}>
                保存成员
              </Button>
            </div>
          </div>
        ) : null}

        {members.length === 0 ? (
          <EmptyState icon="users" title="暂无协作者" />
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column' }}>
            {members.map((m) => (
              <div
                key={m.username}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: 12,
                  padding: '10px 0',
                  borderBottom: '1px solid var(--q-line)',
                }}
              >
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontWeight: 500, fontSize: 13.5 }} title={`${m.real_name} (${m.username})`}>
                    {m.real_name || m.username}
                  </div>
                  {m.dept_path ? <div className="q-subtle">{m.dept_path}</div> : null}
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <Tag>{m.role === 'can_edit' ? '可编辑' : '仅查看'}</Tag>
                  {space.can_manage_members && m.username !== space.owner ? (
                    <Button size="sm" variant="ghost" onClick={() => handleRemove(m.username)}>
                      移除
                    </Button>
                  ) : null}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </Drawer>
  );
}
