// 青衡设计系统 React 组件集合（Portal 挂载宿主主题根，杜绝大屏 command 主题污染抽屉/弹窗）
import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Icon } from './icons.js';
import { avatarSlot, ensureQinghengStyles, fmtTime, useHostTheme } from './utils.js';

const ThemeRootContext = createContext({ theme: 'light', portalNode: null });
const ConfirmContext = createContext(null);
const ToastContext = createContext(null);

export function QinghengRoot({ children, className = '', style, themeOverride, overlay = false }) {
  ensureQinghengStyles();
  const hostTheme = useHostTheme();
  const activeTheme = themeOverride || hostTheme;
  const [portalNode, setPortalNode] = useState(null);

  useEffect(() => {
    if (typeof document === 'undefined') return undefined;
    let host = document.getElementById('q-portal-host');
    if (!host) {
      host = document.createElement('div');
      host.id = 'q-portal-host';
      host.className = 'q-portal-root';
      document.body.appendChild(host);
    }
    host.setAttribute('data-theme', hostTheme);
    setPortalNode(host);
    return undefined;
  }, [hostTheme]);

  const ctxVal = useMemo(() => ({ theme: activeTheme, portalNode }), [activeTheme, portalNode]);
  const rootCls = `q-root${overlay ? ' q-root--overlay' : ''} ${className}`.trim();

  return (
    <ThemeRootContext.Provider value={ctxVal}>
      <ToastProvider portalNode={portalNode}>
        <ConfirmProvider>
          <div className={rootCls} data-theme={activeTheme} style={style}>
            {children}
          </div>
        </ConfirmProvider>
      </ToastProvider>
    </ThemeRootContext.Provider>
  );
}

function Portal({ children }) {
  const { portalNode } = useContext(ThemeRootContext);
  if (typeof document === 'undefined') return children;
  let target = portalNode || document.getElementById('q-portal-host');
  if (!target && document.body) {
    target = document.createElement('div');
    target.id = 'q-portal-host';
    target.className = 'q-portal-root';
    target.setAttribute('data-theme', 'light');
    document.body.appendChild(target);
  }
  return target ? createPortal(children, target) : children;
}

export function Button({
  variant = 'secondary',
  size = 'md',
  icon,
  busy = false,
  disabled = false,
  type = 'button',
  className = '',
  onClick,
  children,
  ...rest
}) {
  const [autoBusy, setAutoBusy] = useState(false);
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const effectiveBusy = Boolean(busy || autoBusy);
  const handleClick = useCallback(
    (e) => {
      if (effectiveBusy || disabled) {
        e.preventDefault();
        return undefined;
      }
      if (typeof onClick !== 'function') return undefined;
      const ret = onClick(e);
      if (ret && typeof ret.then === 'function') {
        setAutoBusy(true);
        ret.finally(() => {
          if (mountedRef.current) setAutoBusy(false);
        });
      }
      return ret;
    },
    [effectiveBusy, disabled, onClick],
  );

  return (
    <button
      type={type}
      disabled={disabled || effectiveBusy}
      aria-busy={effectiveBusy ? 'true' : undefined}
      className={`q-btn q-btn--${variant} q-btn--${size} ${className}`.trim()}
      onClick={onClick ? handleClick : undefined}
      {...rest}
    >
      {effectiveBusy ? <span className="q-spin" aria-hidden="true" /> : icon ? <Icon name={icon} size={size === 'sm' ? 14 : 16} /> : null}
      {children != null && <span>{children}</span>}
    </button>
  );
}

export function IconButton({ icon, label, size = 'md', className = '', ...rest }) {
  return (
    <button
      type="button"
      className={`q-icon-btn ${size === 'sm' ? 'q-icon-btn--sm' : ''} ${className}`.trim()}
      aria-label={label}
      title={label}
      {...rest}
    >
      <Icon name={icon} size={16} />
    </button>
  );
}

export function Input({ size = 'md', invalid = false, className = '', ...rest }) {
  return (
    <input
      aria-invalid={invalid ? 'true' : undefined}
      className={`q-input ${size === 'sm' ? 'q-input--sm' : ''} ${className}`.trim()}
      {...rest}
    />
  );
}

export function SearchInput({ value, onChange, placeholder = '搜索…', className = '', ...rest }) {
  return (
    <div className={`q-search-wrap ${className}`.trim()}>
      <Icon name="search" size={16} className="q-search-wrap__icon" />
      <input
        type="search"
        className="q-input"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        {...rest}
      />
      {value ? (
        <button type="button" className="q-search-wrap__clear" aria-label="清除搜索" onClick={() => onChange('')}>
          <Icon name="x" size={14} />
        </button>
      ) : null}
    </div>
  );
}

export function Textarea({ mode = 'default', invalid = false, className = '', ...rest }) {
  const modeCls = mode === 'read' ? 'q-textarea--read' : mode === 'doc' ? 'q-textarea--doc' : '';
  return (
    <textarea
      aria-invalid={invalid ? 'true' : undefined}
      className={`q-textarea ${modeCls} ${className}`.trim()}
      {...rest}
    />
  );
}

export function Field({ label, helpTip, hint, error, required = false, className = '', children }) {
  return (
    <div className={`q-field ${className}`.trim()}>
      {label ? (
        <label className="q-field__label">
          <span>{label}{required ? ' *' : ''}</span>
          {helpTip ? <HelpTip text={helpTip} /> : null}
        </label>
      ) : null}
      {children}
      {error ? <div className="q-field__error">{error}</div> : hint ? <div className="q-field__hint">{hint}</div> : null}
    </div>
  );
}

export function HelpTip({ text, children, label = '查看说明', className = '', testId }) {
  const content = children ?? text;
  const [hoverOpen, setHoverOpen] = useState(false);
  const [pinned, setPinned] = useState(false);
  const [posStyle, setPosStyle] = useState(null);
  const btnRef = useRef(null);
  const popRef = useRef(null);
  const open = Boolean(hoverOpen || pinned);

  useEffect(() => {
    if (!open || typeof window === 'undefined') return undefined;
    const syncPos = () => {
      const el = btnRef.current;
      if (!el) return;
      const r = el.getBoundingClientRect();
      const vw = window.innerWidth || 1280;
      const vh = window.innerHeight || 800;
      const openUp = r.top > 140 && (vh - r.bottom < 160 || r.top >= vh - r.bottom);
      const centerX = r.left + r.width / 2;
      const next = {};
      if (openUp) {
        next.bottom = `${Math.max(8, vh - r.top + 8)}px`;
      } else {
        next.top = `${Math.min(vh - 36, r.bottom + 8)}px`;
      }
      if (centerX < 164) {
        next.left = `${Math.max(12, r.left)}px`;
      } else if (vw - centerX < 164) {
        next.right = `${Math.max(12, vw - r.right)}px`;
      } else {
        next.left = `${centerX}px`;
        next.transform = 'translateX(-50%)';
      }
      setPosStyle(next);
    };
    syncPos();
    window.addEventListener('scroll', syncPos, true);
    window.addEventListener('resize', syncPos);
    const onDocDown = (ev) => {
      const t = ev.target;
      if (btnRef.current && btnRef.current.contains(t)) return;
      if (popRef.current && popRef.current.contains(t)) return;
      setPinned(false);
      setHoverOpen(false);
    };
    const onKey = (ev) => {
      if (ev.key === 'Escape') {
        setPinned(false);
        setHoverOpen(false);
      }
    };
    document.addEventListener('mousedown', onDocDown);
    document.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('scroll', syncPos, true);
      window.removeEventListener('resize', syncPos);
      document.removeEventListener('mousedown', onDocDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  if (!content) return null;
  const ariaText = typeof text === 'string' && text.trim() ? text.trim() : label;
  return (
    <>
      <button
        ref={btnRef}
        type="button"
        className={`q-helptip ${className}`.trim()}
        aria-label={ariaText}
        aria-expanded={open ? 'true' : 'false'}
        data-testid={testId}
        onMouseEnter={() => setHoverOpen(true)}
        onMouseLeave={() => {
          if (!pinned) setHoverOpen(false);
        }}
        onFocus={() => setHoverOpen(true)}
        onBlur={() => {
          if (!pinned) setHoverOpen(false);
        }}
        onClick={(e) => {
          e.preventDefault();
          e.stopPropagation();
          setPinned((prev) => {
            const next = !prev;
            if (!next) setHoverOpen(false);
            return next;
          });
        }}
      >
        <Icon name="helpCircle" size={14} />
      </button>
      {open && posStyle ? (
        <Portal>
          <div
            ref={popRef}
            className="q-helptip__pop"
            role="tooltip"
            style={posStyle}
            onMouseEnter={() => setHoverOpen(true)}
            onMouseLeave={() => {
              if (!pinned) setHoverOpen(false);
            }}
          >
            {content}
          </div>
        </Portal>
      ) : null}
    </>
  );
}

function useFloatingAnchor(open, wrapRef) {
  const [rect, setRect] = useState(null);
  useEffect(() => {
    if (!open || typeof window === 'undefined') return undefined;
    const sync = () => {
      const el = wrapRef.current;
      if (!el) return;
      const r = el.getBoundingClientRect();
      const vh = window.innerHeight || 800;
      const spaceBelow = vh - r.bottom;
      const openUp = spaceBelow < 328 && r.top > spaceBelow;
      setRect({
        top: r.top,
        bottom: r.bottom,
        left: r.left,
        right: r.right,
        width: r.width,
        vh,
        vw: window.innerWidth || 1280,
        openUp,
      });
    };
    sync();
    window.addEventListener('scroll', sync, true);
    window.addEventListener('resize', sync);
    return () => {
      window.removeEventListener('scroll', sync, true);
      window.removeEventListener('resize', sync);
    };
  }, [open, wrapRef]);
  return rect;
}

export function Combobox({
  value,
  onChange,
  options = [],
  placeholder = '请选择',
  searchable = false,
  searchPlaceholder = '搜索…',
  allowClear = false,
  inline = false,
  multiple = false,
  disabled = false,
  className = '',
  testId,
}) {
  const { portalNode } = useContext(ThemeRootContext);
  const [open, setOpen] = useState(false);
  const [kw, setKw] = useState('');
  const wrapRef = useRef(null);
  const popRef = useRef(null);
  const anchorRect = useFloatingAnchor(open, wrapRef);

  useEffect(() => {
    if (!open || typeof document === 'undefined') return undefined;
    const onDoc = (e) => {
      const inWrap = wrapRef.current && wrapRef.current.contains(e.target);
      const inPop = popRef.current && popRef.current.contains(e.target);
      if (!inWrap && !inPop) setOpen(false);
    };
    const onKey = (e) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        e.stopImmediatePropagation?.();
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', onDoc);
    document.addEventListener('keydown', onKey, true);
    return () => {
      document.removeEventListener('mousedown', onDoc);
      document.removeEventListener('keydown', onKey, true);
    };
  }, [open]);

  const selectedSet = useMemo(() => {
    if (multiple) return new Set(Array.isArray(value) ? value.map(String) : []);
    return new Set(value != null && value !== '' ? [String(value)] : []);
  }, [value, multiple]);

  const filtered = useMemo(() => {
    const q = kw.trim().toLowerCase();
    if (!q) return options;
    return options.filter((o) => `${o.label || ''} ${o.sub || ''} ${o.keywords || ''}`.toLowerCase().includes(q));
  }, [options, kw]);

  const grouped = useMemo(() => {
    const map = new Map();
    for (const o of filtered) {
      const g = o.group || '';
      if (!map.has(g)) map.set(g, []);
      map.get(g).push(o);
    }
    return [...map.entries()];
  }, [filtered]);

  const triggerText = useMemo(() => {
    if (multiple) {
      const picked = options.filter((o) => selectedSet.has(String(o.value)));
      if (!picked.length) return null;
      return picked.map((o) => o.label).join('、');
    }
    const found = options.find((o) => String(o.value) === String(value ?? ''));
    return found || null;
  }, [options, value, multiple, selectedSet]);

  const pick = (optVal) => {
    if (multiple) {
      const cur = Array.isArray(value) ? [...value] : [];
      const idx = cur.findIndex((x) => String(x) === String(optVal));
      if (idx >= 0) cur.splice(idx, 1);
      else cur.push(optVal);
      onChange(cur);
    } else {
      onChange(optVal);
      setOpen(false);
      setKw('');
    }
  };

  return (
    <div ref={wrapRef} className={`q-combo ${inline ? 'q-combo--inline' : ''} ${className}`.trim()} data-testid={testId}>
      <button
        type="button"
        disabled={disabled}
        className="q-input q-combo__trigger"
        aria-haspopup="listbox"
        aria-expanded={open ? 'true' : 'false'}
        onClick={() => setOpen((p) => !p)}
      >
        <span className="q-combo__value">
          {triggerText ? (
            typeof triggerText === 'string' ? (
              triggerText
            ) : (
              <>
                {triggerText.label}
                {triggerText.sub ? <span className="q-combo__meta"> · {triggerText.sub}</span> : null}
              </>
            )
          ) : (
            <span className="q-combo__placeholder">{placeholder}</span>
          )}
        </span>
        <Icon name="chevronDown" size={14} />
      </button>
      {open && anchorRect && typeof document !== 'undefined'
        ? createPortal(
            <div
              ref={popRef}
              className="q-pop"
              role="listbox"
              style={{
                position: 'fixed',
                left: Math.max(8, Math.min(anchorRect.left, anchorRect.vw - Math.max(anchorRect.width, 220) - 8)),
                minWidth: Math.max(anchorRect.width, 220),
                maxWidth: Math.min(420, anchorRect.vw - 16),
                ...(anchorRect.openUp
                  ? { bottom: anchorRect.vh - anchorRect.top + 4 }
                  : { top: anchorRect.bottom + 4 }),
              }}
            >
              {searchable || options.length > 7 ? (
                <div className="q-combo__search-box">
                  <input
                    type="search"
                    className="q-input q-input--sm"
                    placeholder={searchPlaceholder}
                    value={kw}
                    onChange={(e) => setKw(e.target.value)}
                    autoFocus
                  />
                </div>
              ) : null}
              {allowClear && !multiple && value !== '' && value != null ? (
                <button type="button" className="q-combo__option" onClick={() => pick('')}>
                  <span className="q-muted">不限 / 清空</span>
                </button>
              ) : null}
              {grouped.length === 0 ? (
                <div className="q-subtle" style={{ padding: '12px 8px', textAlign: 'center' }}>无匹配项</div>
              ) : (
                grouped.map(([grp, rows]) => (
                  <React.Fragment key={grp || '_default'}>
                    {grp ? <div className="q-combo__group">{grp}</div> : null}
                    {rows.map((o) => {
                      const sel = selectedSet.has(String(o.value));
                      return (
                        <button
                          key={String(o.value)}
                          type="button"
                          role="option"
                          aria-selected={sel ? 'true' : 'false'}
                          title={o.title || undefined}
                          className="q-combo__option"
                          onClick={() => pick(o.value)}
                        >
                          <span className="q-nowrap">{o.label}</span>
                          {o.sub ? <span className="q-combo__option-sub">{o.sub}</span> : null}
                        </button>
                      );
                    })}
                  </React.Fragment>
                ))
              )}
            </div>,
            portalNode || document.body,
          )
        : null}
    </div>
  );
}

// 人员选择器：按本部门 -> 本单位分组，合并重复头衔，登录名仅放在 title
export function PersonPicker({
  users = [],
  preferDeptName = '',
  value,
  onChange,
  multiple = false,
  allowClear = true,
  placeholder = '选择人员',
  disabled = false,
  testId,
}) {
  const options = useMemo(() => {
    const cleanRole = (u) => {
      const parts = [u.dept_name || u.org_name || '', u.title || u.job_title || '']
        .map((s) => String(s || '').trim())
        .filter(Boolean);
      const dedup = [];
      for (const p of parts) {
        if (!dedup.some((x) => x.includes(p) || p.includes(x))) dedup.push(p);
      }
      return dedup.join(' · ');
    };
    const sorted = [...users].sort((a, b) => {
      const aPref = preferDeptName && (a.dept_name === preferDeptName || (a.dept_names || []).includes(preferDeptName)) ? 0 : 1;
      const bPref = preferDeptName && (b.dept_name === preferDeptName || (b.dept_names || []).includes(preferDeptName)) ? 0 : 1;
      if (aPref !== bPref) return aPref - bPref;
      return String(a.display_name || a.name || a.username || '').localeCompare(String(b.display_name || b.name || b.username || ''), 'zh-CN');
    });
    return sorted.map((u) => {
      const uname = u.username || u.login_name;
      const isPref = preferDeptName && (u.dept_name === preferDeptName || (u.dept_names || []).includes(preferDeptName));
      return {
        value: uname,
        label: u.display_name || u.name || uname,
        sub: cleanRole(u),
        group: preferDeptName ? (isPref ? `本部门 · ${preferDeptName}` : '本单位其他人员') : undefined,
        keywords: `${uname} ${u.dept_name || ''} ${u.title || ''}`,
        title: `${u.display_name || u.name || uname} (${uname})`,
      };
    });
  }, [users, preferDeptName]);

  return (
    <Combobox
      value={value}
      onChange={onChange}
      options={options}
      multiple={multiple}
      allowClear={allowClear}
      searchable
      searchPlaceholder="搜索姓名或部门…"
      placeholder={placeholder}
      disabled={disabled}
      testId={testId}
    />
  );
}

export function DropdownMenu({ items = [], trigger, align = 'right', label = '更多操作', footer = '', testId }) {
  const { portalNode } = useContext(ThemeRootContext);
  const [open, setOpen] = useState(false);
  const wrapRef = useRef(null);
  const popRef = useRef(null);
  const anchorRect = useFloatingAnchor(open, wrapRef);

  useEffect(() => {
    if (!open || typeof document === 'undefined') return undefined;
    const onDoc = (e) => {
      const inWrap = wrapRef.current && wrapRef.current.contains(e.target);
      const inPop = popRef.current && popRef.current.contains(e.target);
      if (!inWrap && !inPop) setOpen(false);
    };
    const onKey = (e) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        e.stopImmediatePropagation?.();
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', onDoc);
    document.addEventListener('keydown', onKey, true);
    return () => {
      document.removeEventListener('mousedown', onDoc);
      document.removeEventListener('keydown', onKey, true);
    };
  }, [open]);

  const visible = items.filter(Boolean);
  if (!visible.length) return null;

  return (
    <div ref={wrapRef} style={{ position: 'relative', display: 'inline-flex' }} data-testid={testId}>
      {trigger ? (
        <span style={{ display: 'inline-flex' }} onClick={(e) => { e.stopPropagation(); setOpen((p) => !p); }}>{trigger}</span>
      ) : (
        <IconButton
          icon="more"
          label={label}
          size="sm"
          onClick={(e) => {
            e.stopPropagation();
            setOpen((p) => !p);
          }}
        />
      )}
      {open && anchorRect && typeof document !== 'undefined'
        ? createPortal(
            <div
              ref={popRef}
              className="q-pop"
              role="menu"
              style={{
                position: 'fixed',
                minWidth: 156,
                ...(align === 'right'
                  ? { right: Math.max(8, anchorRect.vw - anchorRect.right) }
                  : { left: Math.max(8, anchorRect.left) }),
                ...(anchorRect.openUp
                  ? { bottom: anchorRect.vh - anchorRect.top + 4 }
                  : { top: anchorRect.bottom + 4 }),
              }}
              onClick={(e) => e.stopPropagation()}
            >
              {visible.map((it, idx) =>
                it.divider ? (
                  <div key={`sep-${idx}`} className="q-menu-sep" />
                ) : (
                  <button
                    key={it.key || idx}
                    type="button"
                    role="menuitem"
                    data-tone={it.tone || undefined}
                    disabled={it.disabled}
                    className="q-menu-item"
                    onClick={() => {
                      setOpen(false);
                      if (it.onClick) it.onClick();
                    }}
                  >
                    {it.icon ? <Icon name={it.icon} size={15} /> : null}
                    <span>{it.label}</span>
                  </button>
                ),
              )}
              {footer ? <div className="q-menu-footer">{footer}</div> : null}
            </div>,
            portalNode || document.body,
          )
        : null}
    </div>
  );
}

export function Tabs({ items = [], value, onChange, size = 'md', className = '', testId }) {
  return (
    <div className={`q-tabs ${size === 'sm' ? 'q-tabs--sm' : ''} ${className}`.trim()} role="tablist" data-testid={testId}>
      {items.map((it) => {
        const active = String(it.value) === String(value);
        return (
          <button
            key={String(it.value)}
            type="button"
            role="tab"
            aria-selected={active ? 'true' : 'false'}
            data-testid={it.testId}
            className="q-tab"
            onClick={() => onChange(it.value)}
          >
            <span>{it.label}</span>
            {it.count != null ? <CountBadge count={it.count} tone={it.countTone} /> : null}
          </button>
        );
      })}
    </div>
  );
}

export function Segmented({ items, options, value, onChange, className = '', testId }) {
  const resolvedItems = Array.isArray(items) ? items : Array.isArray(options) ? options : [];
  return (
    <div className={`q-seg ${className}`.trim()} role="group" data-testid={testId}>
      {resolvedItems.map((it) => {
        const active = String(it.value) === String(value);
        return (
          <button
            key={String(it.value)}
            type="button"
            aria-pressed={active ? 'true' : 'false'}
            data-testid={it.testId}
            disabled={it.disabled}
            className="q-seg__item"
            onClick={() => onChange(it.value)}
          >
            {it.icon ? <Icon name={it.icon} size={14} /> : null}
            <span>{it.label}</span>
            {it.count != null ? <span className="q-subtle">{it.count}</span> : null}
          </button>
        );
      })}
    </div>
  );
}

export function StatusDot({ tone = 'idle', label, children, className = '' }) {
  return (
    <span className={`q-status ${className}`.trim()} data-tone={tone}>
      <i className="q-status__dot" aria-hidden="true" />
      <span>{label ?? children}</span>
    </span>
  );
}

export function Tag({ icon, tone, onRemove, children, className = '' }) {
  return (
    <span className={`q-tag ${className}`.trim()} data-tone={tone || undefined}>
      {icon ? <Icon name={icon} size={13} /> : null}
      <span>{children}</span>
      {onRemove ? (
        <button type="button" className="q-tag__rm" aria-label="移除" onClick={(e) => { e.stopPropagation(); onRemove(); }}>
          <Icon name="x" size={12} />
        </button>
      ) : null}
    </span>
  );
}

export function CountBadge({ count, tone, className = '' }) {
  if (count == null) return null;
  return (
    <span className={`q-count ${className}`.trim()} data-tone={tone || undefined}>
      {count}
    </span>
  );
}

export function DataTable({
  columns = [],
  rows = [],
  rowKey = 'id',
  compact = false,
  loading = false,
  error = null,
  onRetry,
  emptyTitle = '暂无数据',
  emptyDesc,
  emptyAction,
  onRowClick,
  selectedKey,
  ariaLabel = '数据列表',
  testId,
}) {
  if (error) {
    return (
      <EmptyState
        icon="alert"
        title="加载失败"
        desc={error}
        action={onRetry ? <Button size="sm" onClick={onRetry}>重试</Button> : null}
      />
    );
  }

  // 首屏没有行时立刻进入骨架，避免延迟窗口把空表或「暂无数据」当成真实结果。
  if (loading && rows.length === 0) {
    return <TableSkeleton rows={6} />;
  }

  if (!loading && rows.length === 0) {
    return <EmptyState icon="inbox" title={emptyTitle} desc={emptyDesc} action={emptyAction} />;
  }

  return (
    <div className="q-table-wrap" role="region" aria-label={ariaLabel} data-testid={testId}>
      <table className={`q-table ${compact ? 'q-table--compact' : ''}`.trim()}>
        <thead>
          <tr>
            {columns.map((col) => {
              const alignCls =
                col.align === 'right' ? 'q-col-num' : col.align === 'center' ? 'q-col-center' : '';
              const thCls = col.isActions
                ? ['q-col-actions', col.className].filter(Boolean).join(' ')
                : [alignCls, col.className].filter(Boolean).join(' ');
              const colStyle =
                col.width || col.minWidth || col.maxWidth
                  ? {
                      ...(col.width ? { width: col.width } : null),
                      ...(col.minWidth ? { minWidth: col.minWidth } : null),
                      ...(col.maxWidth ? { maxWidth: col.maxWidth } : null),
                    }
                  : undefined;
              return (
                <th
                  key={col.key}
                  data-pri={col.priority || undefined}
                  className={thCls || undefined}
                  style={colStyle}
                >
                  {col.title || ''}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, idx) => {
            const key = typeof rowKey === 'function' ? rowKey(row, idx) : row[rowKey] ?? idx;
            const isSel = selectedKey != null && String(selectedKey) === String(key);
            return (
              <tr
                key={String(key)}
                aria-selected={isSel ? 'true' : undefined}
                tabIndex={onRowClick ? 0 : undefined}
                className={`q-row ${onRowClick ? 'q-row--clickable' : ''}`.trim()}
                onClick={onRowClick ? () => onRowClick(row) : undefined}
                onKeyDown={
                  onRowClick
                    ? (e) => {
                        if (e.key === 'Enter') onRowClick(row);
                      }
                    : undefined
                }
              >
                {columns.map((col) => {
                  const always = typeof col.alwaysShowActions === 'function' ? col.alwaysShowActions(row) : Boolean(col.alwaysShowActions);
                  const alignCls =
                    col.align === 'right' ? 'q-col-num' : col.align === 'center' ? 'q-col-center' : '';
                  const tdCls = col.isActions
                    ? ['q-col-actions', always ? '' : 'q-col-actions--hover', col.className]
                        .filter(Boolean)
                        .join(' ')
                    : [alignCls, col.className].filter(Boolean).join(' ');
                  const tdStyle =
                    col.minWidth || col.maxWidth
                      ? {
                          ...(col.minWidth ? { minWidth: col.minWidth } : null),
                          ...(col.maxWidth ? { maxWidth: col.maxWidth } : null),
                        }
                      : undefined;
                  const cellContent = col.render ? col.render(row, idx) : row[col.key];
                  const isWrappedActions =
                    React.isValidElement(cellContent) &&
                    typeof cellContent.type === 'string' &&
                    String(cellContent.props?.className || '').includes('q-actions');
                  return (
                    <td
                      key={col.key}
                      data-pri={col.priority || undefined}
                      data-always={col.isActions && always ? 'true' : undefined}
                      className={tdCls || undefined}
                      style={tdStyle}
                      onClick={col.isActions ? (e) => e.stopPropagation() : undefined}
                    >
                      {col.isActions && cellContent != null && !isWrappedActions ? (
                        <div className="q-actions">{cellContent}</div>
                      ) : (
                        cellContent
                      )}
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function Drawer({
  open = true,
  size = 'm',
  bodyFlush = false,
  eyebrow,
  title,
  holdBar,
  tools,
  footer,
  dirty = false,
  onClose,
  children,
  testId,
}) {
  const confirm = useConfirm();
  const drawerRef = useRef(null);

  const requestClose = useCallback(
    async (fromScrim = false) => {
      if (!onClose) return;
      if (dirty) {
        if (fromScrim) return;
        const ok = confirm
          ? await confirm({
              title: '放弃未保存的修改？',
              body: '当前表单存在尚未保存的内容，关闭后修改将丢失。',
              confirmText: '放弃修改',
              cancelText: '继续编辑',
              tone: 'danger',
            })
          : window.confirm('放弃未保存的修改？');
        if (!ok) return;
      }
      onClose();
    },
    [dirty, onClose, confirm],
  );

  useEffect(() => {
    if (!open || typeof document === 'undefined') return undefined;
    const onKey = (e) => {
      if (e.key !== 'Escape') return;
      if (
        e.defaultPrevented ||
        document.querySelector('.q-pop, .q-modal-wrap, .q-cmdk-scrim')
      ) {
        return;
      }
      const allDrawers = document.querySelectorAll('.q-drawer');
      if (
        allDrawers.length > 1 &&
        drawerRef.current &&
        allDrawers[allDrawers.length - 1] !== drawerRef.current
      ) {
        return;
      }
      e.preventDefault();
      e.stopPropagation();
      requestClose(false);
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [open, requestClose]);

  if (!open) return null;

  return (
    <Portal>
      <div className="q-scrim" onClick={() => requestClose(true)} />
      <aside
        ref={drawerRef}
        className={`q-drawer q-drawer--${size}`}
        role="dialog"
        aria-modal="true"
        aria-label={typeof title === 'string' ? title : '详情面板'}
        data-testid={testId}
      >
        <header className="q-drawer__head">
          {eyebrow ? <div className="q-drawer__eyebrow">{eyebrow}</div> : null}
          <h2 className="q-drawer__title">{title}</h2>
          {holdBar ? <div className="q-drawer__hold">{holdBar}</div> : null}
          <div className="q-drawer__tools">
            {tools}
            <IconButton icon="x" label="关闭" onClick={() => requestClose(false)} />
          </div>
        </header>
        <div className={`q-drawer__body ${bodyFlush ? 'q-drawer__body--flush' : ''}`.trim()}>{children}</div>
        {footer ? <footer className="q-drawer__foot">{footer}</footer> : null}
      </aside>
    </Portal>
  );
}

export function Modal({
  open = true,
  size = 's',
  title,
  dismissible = true,
  onClose,
  footer,
  children,
  testId,
}) {
  const modalRef = useRef(null);

  useEffect(() => {
    if (!open || !dismissible || typeof document === 'undefined') return undefined;
    const onKey = (e) => {
      if (e.key !== 'Escape' || !onClose) return;
      if (e.defaultPrevented || document.querySelector('.q-pop')) return;
      const allModals = document.querySelectorAll('.q-modal');
      if (allModals.length > 1 && modalRef.current && allModals[allModals.length - 1] !== modalRef.current) {
        return;
      }
      e.preventDefault();
      e.stopPropagation();
      onClose();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [open, dismissible, onClose]);

  if (!open) return null;

  return (
    <Portal>
      <div className="q-scrim q-scrim--modal" onClick={() => (dismissible && onClose ? onClose() : undefined)} />
      <div className="q-modal-wrap" onClick={() => (dismissible && onClose ? onClose() : undefined)}>
        <div
          ref={modalRef}
          className={`q-modal ${size === 'm' ? 'q-modal--m' : size === 'l' ? 'q-modal--l' : size === 'xl' ? 'q-modal--xl' : size === 'viewer' ? 'q-modal--viewer' : ''}`.trim()}
          role="dialog"
          aria-modal="true"
          data-testid={testId}
          onClick={(e) => e.stopPropagation()}
        >
          <div className="q-modal__head">
            <h3 className="q-modal__title">{title}</h3>
            {dismissible && onClose ? <IconButton icon="x" label="关闭" size="sm" onClick={onClose} /> : null}
          </div>
          <div className="q-modal__body">{children}</div>
          {footer ? <div className="q-modal__foot">{footer}</div> : null}
        </div>
      </div>
    </Portal>
  );
}

function ConfirmProvider({ children }) {
  const [state, setState] = useState(null);

  const confirm = useCallback((opts) => {
    return new Promise((resolve) => {
      setState({
        title: opts.title || '请确认操作',
        body: opts.body || '',
        confirmText: opts.confirmText || '确认',
        cancelText: opts.cancelText || '取消',
        tone: opts.tone || 'primary',
        dismissible: opts.dismissible !== false,
        resolve,
      });
    });
  }, []);

  const finish = (ans) => {
    if (state?.resolve) state.resolve(ans);
    setState(null);
  };

  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      {state ? (
        <Modal
          open
          size="s"
          title={state.title}
          dismissible={state.dismissible}
          onClose={() => finish(false)}
          footer={
            <>
              {state.cancelText ? (
                <Button variant="ghost" onClick={() => finish(false)}>
                  {state.cancelText}
                </Button>
              ) : null}
              <Button
                variant={state.tone === 'danger' ? 'danger-solid' : 'primary'}
                onClick={() => finish(true)}
              >
                {state.confirmText}
              </Button>
            </>
          }
        >
          <div className="q-confirm-body">{state.body}</div>
        </Modal>
      ) : null}
    </ConfirmContext.Provider>
  );
}

export function useConfirm() {
  return useContext(ConfirmContext);
}

function ToastProvider({ children, portalNode }) {
  const [items, setItems] = useState([]);

  const toast = useCallback((message, tone = 'default') => {
    const id = `${Date.now()}-${Math.random()}`;
    setItems((prev) => [...prev, { id, message, tone }]);
    setTimeout(() => {
      setItems((prev) => prev.filter((x) => x.id !== id));
    }, 3200);
  }, []);

  const stack = items.length ? (
    <div className="q-toast-stack" role="status" aria-live="polite">
      {items.map((t) => (
        <div key={t.id} className="q-toast" data-tone={t.tone}>
          <Icon name={t.tone === 'danger' ? 'alert' : 'check'} size={16} />
          <span>{t.message}</span>
        </div>
      ))}
    </div>
  ) : null;

  return (
    <ToastContext.Provider value={toast}>
      {children}
      {stack && typeof document !== 'undefined' ? createPortal(stack, portalNode || document.body) : stack}
    </ToastContext.Provider>
  );
}

export function useToast() {
  return useContext(ToastContext);
}

export function InlineNotice({ tone = 'default', title, action, children, className = '', testId }) {
  const iconName = tone === 'danger' || tone === 'warn' ? 'alert' : 'info';
  return (
    <div className={`q-notice ${className}`.trim()} data-tone={tone} role="status" data-testid={testId}>
      <Icon name={iconName} size={16} className="q-notice__icon" />
      <div style={{ minWidth: 0 }}>
        {title ? <div className="q-notice__title">{title}</div> : null}
        {children ? <div className="q-notice__body">{children}</div> : null}
      </div>
      {action ? <div>{action}</div> : null}
    </div>
  );
}

export function AttentionStrip({ segments = [], actionText = '查看', onClick, testId }) {
  const valid = segments.filter(Boolean);
  if (!valid.length) return null;
  return (
    <button type="button" className="q-strip" onClick={onClick} data-testid={testId}>
      {valid.map((seg, i) => (
        <React.Fragment key={seg.key || i}>
          {i > 0 ? <span className="q-sep">·</span> : null}
          {seg.tone ? <StatusDot tone={seg.tone} label={seg.label} /> : <span>{seg.label}</span>}
        </React.Fragment>
      ))}
      <span className="q-strip__go">
        <span>{actionText}</span>
        <Icon name="chevronRight" size={15} />
      </span>
    </button>
  );
}

export function MetricStrip({ items = [], activeKey, onSelect, className = '', testId }) {
  return (
    <div className={`q-metrics ${className}`.trim()} role="group" data-testid={testId}>
      {items.map((m) => {
        const isZero = m.value === 0 || m.value === '0' || m.value == null || m.value === '—';
        const display = m.value == null || Number.isNaN(m.value) ? '—' : m.value;
        const pressed = activeKey != null && activeKey === m.key;
        const clickable = Boolean(m.onClick || (onSelect && m.filterable !== false));
        return (
          <button
            key={m.key}
            type="button"
            aria-pressed={clickable ? (pressed ? 'true' : 'false') : undefined}
            data-tone={m.tone || undefined}
            data-zero={isZero ? 'true' : undefined}
            data-testid={m.testId}
            className={`q-metric ${clickable ? '' : 'q-metric--static'}`.trim()}
            onClick={() => {
              if (m.onClick) m.onClick();
              else if (clickable && onSelect) onSelect(pressed ? null : m.key);
            }}
          >
            <span className="q-metric__label">{m.label}</span>
            <span className="q-metric__value">{display}</span>
            {m.sub ? <span className="q-metric__sub">{m.sub}</span> : null}
          </button>
        );
      })}
    </div>
  );
}

export function EmptyState({ icon = 'inbox', title, desc, action, className = '' }) {
  return (
    <div className={`q-empty ${className}`.trim()}>
      <Icon name={icon} size={20} />
      {title ? <div className="q-empty__title">{title}</div> : null}
      {desc ? <div className="q-empty__desc">{desc}</div> : null}
      {action ? <div className="q-empty__actions">{action}</div> : null}
    </div>
  );
}

export function Skeleton({ width = '100%', height = 14, style }) {
  return <div className="q-skel" style={{ width, height, ...style }} aria-hidden="true" />;
}

export function TableSkeleton({ rows = 6 }) {
  return (
    <div style={{ display: 'grid', gap: 16, padding: '16px 0' }} aria-hidden="true">
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} style={{ display: 'grid', gap: 6 }}>
          <Skeleton width={`${58 + ((i * 11) % 24)}%`} height={14} />
          <Skeleton width={`${26 + ((i * 7) % 18)}%`} height={10} />
        </div>
      ))}
    </div>
  );
}

export function Timeline({ items = [], title = '流转记录', defaultCount = 3, testId }) {
  const [expanded, setExpanded] = useState(false);
  if (!items.length) return null;
  const shown = expanded ? items : items.slice(0, defaultCount);
  const hasMore = items.length > defaultCount;

  return (
    <section className="q-history" data-testid={testId}>
      <div className="q-section-head">
        <span className="q-section-title">{title} · {items.length} 条</span>
        {hasMore ? (
          <button type="button" className="q-history__toggle" onClick={() => setExpanded((p) => !p)}>
            <span>{expanded ? '收起' : `查看全部 ${items.length} 条`}</span>
            <Icon name={expanded ? 'chevronUp' : 'chevronDown'} size={14} />
          </button>
        ) : null}
      </div>
      <ol className="q-tl">
        {shown.map((it, idx) => (
          <li key={it.id || idx} className="q-tl__item" data-tone={it.tone || 'done'}>
            <time className="q-tl__time">{it.time ? fmtTime(it.time) : '—'}</time>
            <div className="q-tl__main">
              {it.actor ? <b>{it.actor} </b> : null}
              <span>{it.summary}</span>
            </div>
            {it.comment ? <div className="q-tl__comment">{it.comment}</div> : null}
          </li>
        ))}
      </ol>
    </section>
  );
}

export function Avatar({ name = '', char, seed, kind = 'person', size, className = '' }) {
  const glyph = char || String(name).trim().slice(0, 1) || '员';
  const slot = avatarSlot(seed || name || glyph);
  const cls = [
    'q-avatar',
    kind === 'employee' ? 'q-avatar--employee' : '',
    size === 'sm' ? 'q-avatar--sm' : '',
    className,
  ]
    .filter(Boolean)
    .join(' ');
  return (
    <span className={cls} data-slot={slot} aria-hidden="true">
      {glyph}
    </span>
  );
}

export function Switch({ checked = false, onChange, disabled = false, label, testId }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked ? 'true' : 'false'}
      aria-label={label}
      disabled={disabled}
      data-testid={testId}
      className="q-switch"
      onClick={(e) => {
        e.stopPropagation();
        if (onChange) onChange(!checked);
      }}
    >
      <span className="q-switch__thumb" />
    </button>
  );
}

export function FileDropzone({ label = '点击或拖拽文件至此处上传', hint, accept, multiple = false, onFiles, disabled = false, testId }) {
  const [drag, setDrag] = useState(false);
  const inputRef = useRef(null);

  const handle = (fileList) => {
    const arr = Array.from(fileList || []);
    if (arr.length && onFiles) onFiles(arr);
  };

  return (
    <div
      className="q-dropzone"
      data-drag={drag ? 'true' : undefined}
      data-testid={testId}
      onClick={() => !disabled && inputRef.current?.click()}
      onDragOver={(e) => {
        e.preventDefault();
        if (!disabled) setDrag(true);
      }}
      onDragLeave={() => setDrag(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDrag(false);
        if (!disabled) handle(e.dataTransfer?.files);
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0 }}>
        <Icon name="upload" size={18} />
        <div>
          <div style={{ fontWeight: 500, fontSize: 'var(--q-fs-body-sm)' }}>{label}</div>
          {hint ? <div className="q-subtle">{hint}</div> : null}
        </div>
      </div>
      <Button size="sm" variant="secondary" disabled={disabled} onClick={(e) => { e.stopPropagation(); inputRef.current?.click(); }}>
        选择文件
      </Button>
      <input
        ref={inputRef}
        type="file"
        accept={accept}
        multiple={multiple}
        style={{ display: 'none' }}
        onChange={(e) => {
          handle(e.target.files);
          e.target.value = '';
        }}
      />
    </div>
  );
}

export function PolishDiffView({ originalText = '', suggestedText = '', title = '智能润色对比预览', onAdopt, onDiscard }) {
  return (
    <div>
      <div className="q-section-head">
        <span className="q-section-title">{title}</span>
        <div style={{ display: 'flex', gap: 8 }}>
          <Button size="sm" variant="ghost" onClick={onDiscard}>放弃</Button>
          <Button size="sm" variant="primary" icon="check" onClick={() => onAdopt(suggestedText)}>采纳替换</Button>
        </div>
      </div>
      <div className="q-diff">
        <div className="q-diff__col">
          <div className="q-diff__head">修改前原文</div>
          <div className="q-diff__box">{originalText || '（空）'}</div>
        </div>
        <div className="q-diff__col">
          <div className="q-diff__head">智能生成建议</div>
          <div className="q-diff__box q-diff__box--new">{suggestedText}</div>
        </div>
      </div>
    </div>
  );
}
