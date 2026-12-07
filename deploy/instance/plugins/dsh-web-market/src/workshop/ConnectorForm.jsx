import React from 'react';
import { Button, Field, HelpTip, IconButton, InlineNotice, Input } from '@dsh-web/ui';

export function ConnectorForm({
  url,
  onUrlChange,
  headers = [],
  onHeadersChange,
  onTestConnection,
  testing = false,
  testResult = null,
}) {
  const addRow = (presetKey = '') => {
    onHeadersChange([
      ...headers,
      {
        id: `hdr-${Date.now()}-${headers.length}`,
        key: presetKey,
        value: '',
        hasStoredSecret: false,
      },
    ]);
  };

  const updateRow = (id, patch) => {
    onHeadersChange(headers.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  };

  const removeRow = (id) => {
    onHeadersChange(headers.filter((r) => r.id !== id));
  };

  const hasAuthHeader = headers.some((r) => String(r.key || '').toLowerCase() === 'authorization');

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <Field
        label="服务接口地址"
        required
        helpTip="请填写符合平台联网访问策略的内部业务服务 HTTP/HTTPS 接口地址。"
      >
        <Input
          value={url}
          onChange={(e) => onUrlChange(e.target.value)}
          data-testid="ws-connector-url"
          placeholder="例如：http://oa-api.cq.sgcc.com.cn/mcp"
        />
      </Field>

      <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
          <span className="q-field__label">
            <span>认证请求头</span>
            <HelpTip text="无需额外鉴权头时可留空；密钥保存后仅在服务端单向加密存储，浏览器端不会回显明文。" />
          </span>
          <div style={{ display: 'flex', gap: 6 }}>
            {!hasAuthHeader ? (
              <Button size="sm" variant="ghost" onClick={() => addRow('Authorization')}>
                + Authorization
              </Button>
            ) : null}
            <Button size="sm" variant="secondary" icon="plus" onClick={() => addRow('')}>
              添加请求头
            </Button>
          </div>
        </div>

        {headers.length === 0 ? (
          <div className="q-subtle">暂未配置认证请求头</div>
        ) : (
          headers.map((hdr) => (
            <div
              key={hdr.id}
              style={{
                display: 'grid',
                gridTemplateColumns: '132px minmax(0, 1fr) 32px',
                gap: 6,
                alignItems: 'center',
              }}
            >
              <Input
                size="sm"
                value={hdr.key}
                onChange={(e) => updateRow(hdr.id, { key: e.target.value })}
                placeholder="请求头名称"
              />
              <Input
                size="sm"
                type="password"
                autoComplete="new-password"
                value={hdr.value}
                onChange={(e) => updateRow(hdr.id, { value: e.target.value })}
                placeholder={hdr.hasStoredSecret ? '已设置，留空则不修改' : '输入令牌或密钥值'}
              />
              <IconButton icon="trash" size="sm" label="移除该请求头" onClick={() => removeRow(hdr.id)} />
            </div>
          ))
        )}
      </div>

      {onTestConnection ? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
            <span className="q-subtle">保存前可先验证服务连通性与工具列表</span>
            <Button
              size="sm"
              variant="secondary"
              icon="plug"
              busy={testing}
              disabled={!String(url || '').trim()}
              onClick={onTestConnection}
              data-testid="ws-connector-test-btn"
            >
              测试连接
            </Button>
          </div>
          {testResult ? (
            <InlineNotice
              tone={testResult.ok ? 'brand' : 'danger'}
              testId="ws-connector-test-result"
            >
              <div style={{ fontSize: 13, lineHeight: '20px' }}>
                <div>{testResult.message}</div>
                {testResult.ok && Array.isArray(testResult.tools) && testResult.tools.length > 0 ? (
                  <div className="q-subtle" style={{ marginTop: 4 }}>
                    {`已识别工具：${testResult.tools.join('、')}`}
                  </div>
                ) : null}
              </div>
            </InlineNotice>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
