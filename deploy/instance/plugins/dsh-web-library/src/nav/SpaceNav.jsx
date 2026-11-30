import React from 'react';
import { Button, DropdownMenu, Icon, IconButton, Tag } from '@dsh-web/ui';

export function SpaceNav({
  spaces = [],
  navMode,
  onSelectMode,
  isWritableTeamSpace = false,
  canCreateFolder,
  onNewDocx,
  onNewXlsx,
  onNewPptx,
  onNewMarkdown,
  onUploadClick,
  onNewFolder,
  onNewTeamSpace,
}) {
  const personalSpace = spaces.find((s) => s.kind === 'personal');
  const templateSpace = spaces.find((s) => s.kind === 'company_templates');
  const sharedSpaces = spaces.filter((s) => s.kind === 'dept' || s.kind === 'team');
  const createButtonLabel = isWritableTeamSpace ? '+ 新建 / 上传至本库' : '+ 新建 / 上传（我的空间）';

  const createItems = [
    { key: 'docx', icon: 'fileText', label: '新建 Word 文档 (.docx)', onClick: onNewDocx },
    { key: 'xlsx', icon: 'table', label: '新建 Excel 表格 (.xlsx)', onClick: onNewXlsx },
    { key: 'pptx', icon: 'layers', label: '新建 PPT 演示 (.pptx)', onClick: onNewPptx },
    { key: 'md', icon: 'penLine', label: '新建在线云文档', onClick: onNewMarkdown },
    { divider: true },
    {
      key: 'upload',
      icon: 'upload',
      label: isWritableTeamSpace ? '上传本地文件至本库' : '上传本地文件（我的空间）',
      onClick: onUploadClick,
    },
    canCreateFolder
      ? { key: 'folder', icon: 'folder', label: '新建文件夹', onClick: onNewFolder }
      : null,
  ];

  return (
    <aside className="q-lib-nav" data-testid="library-space-nav">
      <DropdownMenu
        align="left"
        label={createButtonLabel}
        testId="library-create-menu"
        items={createItems}
        trigger={
          <Button
            variant="primary"
            style={{ width: '100%', justifyContent: 'center', padding: '0 10px', fontSize: 13 }}
            data-testid="library-new-btn"
          >
            {createButtonLabel}
          </Button>
        }
      />

      <div className="q-lib-nav-group">
        <button
          type="button"
          className={`q-lib-nav-btn ${navMode.view === 'recent' ? 'active' : ''}`}
          data-testid="lib-nav-recent"
          onClick={() => onSelectMode({ view: 'recent', sub: 'recent', spaceId: '' })}
        >
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
            <Icon name="clock" size={15} />
            <span>最近与收藏</span>
          </span>
        </button>

        {templateSpace ? (
          <button
            type="button"
            className={`q-lib-nav-btn ${navMode.view === 'space' && navMode.spaceId === templateSpace.id ? 'active' : ''}`}
            data-testid="lib-nav-templates"
            onClick={() => onSelectMode({ view: 'space', sub: '', spaceId: templateSpace.id })}
          >
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
              <Icon name="layers" size={15} />
              <span className="q-nowrap" style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>
                模板中心
              </span>
            </span>
          </button>
        ) : null}

        {personalSpace ? (
          <button
            type="button"
            className={`q-lib-nav-btn ${navMode.view === 'space' && navMode.spaceId === personalSpace.id ? 'active' : ''}`}
            data-testid="lib-nav-personal"
            onClick={() => onSelectMode({ view: 'space', sub: '', spaceId: personalSpace.id })}
          >
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
              <Icon name="book" size={15} />
              <span>我的空间</span>
            </span>
          </button>
        ) : null}
      </div>

      <div className="q-lib-nav-group q-lib-nav-group--shared">
        <div className="q-lib-nav-head">
          <span className="q-lib-nav-head__title">
            <Icon name="users" size={15} />
            <span>团队知识库</span>
          </span>
          <IconButton
            icon="plus"
            size="sm"
            label="新建项目知识库"
            data-testid="library-create-team-space-btn"
            onClick={onNewTeamSpace}
          />
        </div>
        {sharedSpaces.length === 0 ? (
          <div className="q-subtle" style={{ padding: '4px 10px 4px 18px' }}>
            点击右上角加号创建项目知识库
          </div>
        ) : (
          sharedSpaces.map((sp) => (
            <button
              key={sp.id}
              type="button"
              className={`q-lib-nav-btn q-lib-nav-btn--sub ${navMode.view === 'space' && navMode.spaceId === sp.id ? 'active' : ''}`}
              data-testid={`lib-nav-space-${sp.id}`}
              title={sp.name}
              onClick={() => onSelectMode({ view: 'space', sub: '', spaceId: sp.id })}
            >
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
                <Icon name={sp.kind === 'dept' ? 'building' : 'folder'} size={15} />
                <span className="q-nowrap" style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>
                  {sp.name}
                </span>
              </span>
              {!sp.can_edit ? <Tag>只读</Tag> : null}
            </button>
          ))
        )}
      </div>
    </aside>
  );
}
