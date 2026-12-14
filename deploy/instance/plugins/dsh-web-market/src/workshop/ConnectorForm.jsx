import React, { useMemo, useState } from 'react';
import {
  Button,
  Field,
  HelpTip,
  IconButton,
  InlineNotice,
  Input,
  Segmented,
  Tag,
  Textarea,
  copyToClipboard,
  useToast,
} from '@dsh-web/ui';

export function ConnectorForm({
  mode = 'remote_mcp',
  onModeChange,
  url,
  onUrlChange,
  baseUrl = '',
  onBaseUrlChange,
  endpoints = [],
  onEndpointsChange,
  onImportSpec,
  importingSpec = false,
  headers = [],
  onHeadersChange,
  onTestConnection,
  onCallTool,
  testing = false,
  callingTool = false,
  testResult = null,
  connectorTitle = 'custom-connector',
}) {
  const toast = useToast();
  const [importOpen, setImportOpen] = useState(false);
  const [rawImportText, setRawImportText] = useState('');
  const [selectedToolName, setSelectedToolName] = useState('');
  const [toolArgsText, setToolArgsText] = useState('{}');

  const toolSchemas = useMemo(
    () => (Array.isArray(testResult?.toolSchemas) ? testResult.toolSchemas : []),
    [testResult],
  );
  const activeSchema = useMemo(
    () => toolSchemas.find((t) => t.name === selectedToolName) || toolSchemas[0] || null,
    [toolSchemas, selectedToolName],
  );

  const buildSampleArgsJson = (sch) => {
    const props = sch?.inputSchema?.properties;
    if (!props || typeof props !== 'object') return '{}';
    const sample = {};
    for (const [k, v] of Object.entries(props)) {
      if (v && v.default !== undefined) sample[k] = v.default;
      else if (v?.type === 'number' || v?.type === 'integer') sample[k] = 1;
      else if (v?.type === 'boolean') sample[k] = true;
      else if (v?.type === 'object') sample[k] = {};
      else sample[k] = '';
    }
    return JSON.stringify(sample, null, 2);
  };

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

  const handleCopyMcpServersJson = async () => {
    const targetUrl = mode === 'http_compile' ? url || `${baseUrl}/mcp` : url;
    const hdrObj = {};
    for (const h of headers) {
      if (String(h.key || '').trim()) {
        hdrObj[String(h.key).trim()] = h.value || '<YOUR_SECRET>';
      }
    }
    const slugKey =
      String(connectorTitle || 'custom-connector')
        .trim()
        .replace(/\s+/g, '-')
        .slice(0, 32) || 'custom-connector';
    const jsonStr = JSON.stringify(
      {
        mcpServers: {
          [slugKey]: {
            type: 'streamable-http',
            url: targetUrl || 'http://internal-service.sgcc.com.cn/mcp',
            ...(Object.keys(hdrObj).length ? { headers: hdrObj } : {}),
          },
        },
      },
      null,
      2,
    );
    const ok = await copyToClipboard(jsonStr);
    toast?.(ok ? '已复制标准 mcpServers JSON 配置' : '复制失败，请检查浏览器剪贴板权限');
  };

  const hasAuthHeader = headers.some((r) => String(r.key || '').toLowerCase() === 'authorization');
  const canTest =
    mode === 'http_compile'
      ? Boolean(String(url || '').trim() && url.includes('/mcp-bridge/'))
      : Boolean(String(url || '').trim());

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      {onModeChange ? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
            <span className="q-field__label">
              <span>接入方式</span>
              <HelpTip text="可直接连接现有远程连接器服务地址，也可粘贴业务系统 cURL 命令或 OpenAPI 文档一键生成托管工具。" />
            </span>
            <div style={{ display: 'flex', gap: 4 }}>
              <Button
                size="sm"
                variant="ghost"
                data-testid="ws-connector-import-toggle"
                onClick={() => setImportOpen((v) => !v)}
              >
                {importOpen ? '收起导入' : '导入 cURL / OpenAPI / JSON'}
              </Button>
              <Button size="sm" variant="ghost" onClick={() => void handleCopyMcpServersJson()}>
                导出 JSON
              </Button>
            </div>
          </div>
          <Segmented
            value={mode}
            onChange={onModeChange}
            options={[
              { value: 'remote_mcp', label: '标准远程 MCP' },
              { value: 'http_compile', label: 'HTTP 接口转 MCP' },
            ]}
            testId="ws-connector-mode-seg"
          />
        </div>
      ) : null}

      {importOpen && onImportSpec ? (
        <div
          style={{
            padding: '10px 12px',
            borderRadius: 'var(--q-r-md)',
            border: '1px solid var(--q-line)',
            background: 'var(--q-surface-1)',
            display: 'flex',
            flexDirection: 'column',
            gap: 8,
          }}
          data-testid="ws-connector-import-box"
        >
          <Textarea
            rows={4}
            value={rawImportText}
            onChange={(e) => setRawImportText(e.target.value)}
            placeholder={'支持粘贴：\n1. curl -X POST "http://api.intranet/v1/query" -H "Authorization: Bearer xxx" -d \'{"keyword":"..."}\'\n2. OpenAPI 3.x / Swagger 2.0 JSON 或 YAML\n3. {"mcpServers": {"my-api": {"url": "http://..."}}}'}
            style={{ fontFamily: 'var(--q-font-mono)', fontSize: 12 }}
            data-testid="ws-connector-import-textarea"
          />
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 6 }}>
            <Button
              size="sm"
              variant="primary"
              busy={importingSpec}
              disabled={!rawImportText.trim()}
              data-testid="ws-connector-import-apply"
              onClick={async () => {
                const ok = await onImportSpec(rawImportText);
                if (ok) {
                  setRawImportText('');
                  setImportOpen(false);
                }
              }}
            >
              一键解析并填入
            </Button>
          </div>
        </div>
      ) : null}

      {mode === 'http_compile' ? (
        <>
          <Field
            label="业务系统基础地址 (Base URL)"
            required
            helpTip="填写内网业务系统 HTTP/HTTPS 根地址；保存后平台将自动生成受控的个人 MCP 托管桥接端点。"
          >
            <Input
              value={baseUrl}
              onChange={(e) => onBaseUrlChange?.(e.target.value)}
              data-testid="ws-connector-base-url"
              placeholder="例如：http://oa-api.cq.sgcc.com.cn"
            />
          </Field>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <span className="q-field__label">
                <span>HTTP 端点列表</span>
                <HelpTip text="每行对应 1 个自动暴露给智能体的 MCP 工具；可通过上方「导入 cURL / OpenAPI」自动批量提取，也可手工增删。" />
              </span>
              <Button
                size="sm"
                variant="secondary"
                icon="plus"
                data-testid="ws-connector-add-ep"
                onClick={() =>
                  onEndpointsChange?.([
                    ...(endpoints || []),
                    {
                      operation_id: `op_${(endpoints || []).length + 1}`,
                      method: 'GET',
                      path: '/v1/query',
                      summary: '查询业务数据',
                      parameters: [],
                    },
                  ])
                }
              >
                添加端点
              </Button>
            </div>
            {(endpoints || []).length === 0 ? (
              <div className="q-subtle" style={{ fontSize: 12.5 }}>
                暂未添加接口端点，请点击「导入 cURL / OpenAPI / JSON」或「添加端点」。
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                {(endpoints || []).map((ep, idx) => (
                  <div
                    key={idx}
                    style={{
                      padding: '8px',
                      borderRadius: 'var(--q-r-sm)',
                      border: '1px solid var(--q-line)',
                      background: 'var(--q-surface-1)',
                      display: 'flex',
                      flexDirection: 'column',
                      gap: 6,
                    }}
                  >
                    <div style={{ display: 'grid', gridTemplateColumns: '78px 1fr 28px', gap: 6, alignItems: 'center' }}>
                      <select
                        className="q-input"
                        value={ep.method || 'GET'}
                        onChange={(e) =>
                          onEndpointsChange?.(
                            endpoints.map((x, i) => (i === idx ? { ...x, method: e.target.value } : x)),
                          )
                        }
                      >
                        <option value="GET">GET</option>
                        <option value="POST">POST</option>
                        <option value="PUT">PUT</option>
                        <option value="DELETE">DELETE</option>
                      </select>
                      <Input
                        size="sm"
                        value={ep.path || ''}
                        onChange={(e) =>
                          onEndpointsChange?.(
                            endpoints.map((x, i) => (i === idx ? { ...x, path: e.target.value } : x)),
                          )
                        }
                        placeholder="/v1/items"
                      />
                      <IconButton
                        icon="trash"
                        size="sm"
                        label="移除端点"
                        onClick={() => onEndpointsChange?.(endpoints.filter((_, i) => i !== idx))}
                      />
                    </div>
                    <div style={{ display: 'grid', gridTemplateColumns: '110px 1fr', gap: 6 }}>
                      <Input
                        size="sm"
                        value={ep.operation_id || ''}
                        onChange={(e) =>
                          onEndpointsChange?.(
                            endpoints.map((x, i) =>
                              i === idx ? { ...x, operation_id: e.target.value } : x,
                            ),
                          )
                        }
                        placeholder="工具标识"
                      />
                      <Input
                        size="sm"
                        value={ep.summary || ''}
                        onChange={(e) =>
                          onEndpointsChange?.(
                            endpoints.map((x, i) => (i === idx ? { ...x, summary: e.target.value } : x)),
                          )
                        }
                        placeholder="工具用途描述（供模型理解调用时机）"
                      />
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </>
      ) : (
        <Field
          label="服务接口地址"
          required
          helpTip="请填写符合平台联网访问策略的内部业务服务连接器接口地址。"
        >
          <Input
            value={url}
            onChange={(e) => onUrlChange(e.target.value)}
            data-testid="ws-connector-url"
            placeholder="例如：http://oa-api.cq.sgcc.com.cn/mcp"
          />
        </Field>
      )}

      <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
          <span className="q-field__label">
            <span>认证请求头</span>
            <HelpTip text="无需额外鉴权头时可留空；密钥保存后仅在服务端单向掩码保护存储，浏览器端不会回显明文。" />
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
            <span className="q-subtle">
              {mode === 'http_compile' && !canTest
                ? '点击右上角「保存」生成托管端点后即可在线测试与试调工具'
                : '验证服务连通性、发现工具Schema并支持带参在线试调'}
            </span>
            <Button
              size="sm"
              variant="secondary"
              icon="plug"
              busy={testing}
              disabled={!canTest}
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

          {testResult?.ok && toolSchemas.length > 0 && onCallTool ? (
            <div
              style={{
                padding: '10px 12px',
                borderRadius: 'var(--q-r-md)',
                border: '1px solid var(--q-line)',
                background: 'var(--q-surface-1)',
                display: 'flex',
                flexDirection: 'column',
                gap: 8,
              }}
              data-testid="ws-connector-live-caller"
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
                <span style={{ fontSize: 12.5, fontWeight: 600 }}>在线带参试调工具 (tools/call)</span>
                <Tag>{`${toolSchemas.length} 个工具可调`}</Tag>
              </div>
              <select
                className="q-input"
                value={activeSchema?.name || ''}
                onChange={(e) => {
                  const nm = e.target.value;
                  setSelectedToolName(nm);
                  const found = toolSchemas.find((t) => t.name === nm);
                  if (found) setToolArgsText(buildSampleArgsJson(found));
                }}
              >
                {toolSchemas.map((t) => (
                  <option key={t.name} value={t.name}>
                    {t.name}
                  </option>
                ))}
              </select>
              {activeSchema?.description ? (
                <div className="q-subtle" style={{ fontSize: 12 }}>
                  {activeSchema.description}
                </div>
              ) : null}
              <Textarea
                rows={3}
                value={toolArgsText}
                onChange={(e) => setToolArgsText(e.target.value)}
                placeholder='JSON 调用参数，如 {"keyword": "巡检"}'
                style={{ fontFamily: 'var(--q-font-mono)', fontSize: 12 }}
              />
              <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
                <Button
                  size="sm"
                  variant="primary"
                  busy={callingTool}
                  data-testid="ws-connector-call-tool-btn"
                  onClick={() => {
                    if (!activeSchema) return;
                    let parsedArgs = {};
                    try {
                      parsedArgs = JSON.parse(toolArgsText || '{}');
                    } catch (err) {
                      toast?.(`参数 JSON 格式有误：${err.message}`, 'danger');
                      return;
                    }
                    onCallTool(activeSchema.name, parsedArgs);
                  }}
                >
                  发送试调请求
                </Button>
              </div>
              {testResult?.callOutput ? (
                <pre
                  style={{
                    margin: 0,
                    padding: 8,
                    borderRadius: 'var(--q-r-sm)',
                    border: '1px solid var(--q-line)',
                    background: 'var(--q-bg)',
                    color: testResult.callOutput.ok ? 'var(--q-text-1)' : 'var(--q-danger)',
                    fontFamily: 'var(--q-font-mono)',
                    fontSize: 11.5,
                    maxHeight: 160,
                    overflowY: 'auto',
                    whiteSpace: 'pre-wrap',
                    wordBreak: 'break-word',
                  }}
                  data-testid="ws-connector-call-output"
                >
                  {testResult.callOutput.text}
                </pre>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
