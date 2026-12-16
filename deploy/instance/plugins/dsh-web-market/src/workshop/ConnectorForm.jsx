import React, { useState } from 'react';
import {
  Button,
  Field,
  HelpTip,
  IconButton,
  Input,
  Segmented,
  Tag,
  Textarea,
  useToast,
} from '@dsh-web/ui';

export function ConnectorForm({
  mode = 'remote_mcp',
  onModeChange,
  transport = 'streamable-http',
  onTransportChange,
  url,
  onUrlChange,
  command = '',
  onCommandChange,
  args = [],
  onArgsChange,
  env = [],
  onEnvChange,
  cwd = '',
  onCwdChange,
  baseUrl = '',
  onBaseUrlChange,
  endpoints = [],
  onEndpointsChange,
  onImportSpec,
  importingSpec = false,
  importedServers = [],
  onSelectImportedServer,
  onBatchImportServers,
  headers = [],
  onHeadersChange,
  connectorTitle = 'mcp-server',
}) {
  const toast = useToast();
  const [importOpen, setImportOpen] = useState(false);
  const [rawImportText, setRawImportText] = useState('');
  const [expandedEpIdx, setExpandedEpIdx] = useState(-1);

  const addHeaderRow = (presetKey = '') => {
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

  const updateHeaderRow = (id, patch) => {
    onHeadersChange(headers.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  };

  const removeHeaderRow = (id) => {
    onHeadersChange(headers.filter((r) => r.id !== id));
  };

  const addEnvRow = () => {
    onEnvChange?.([
      ...(env || []),
      {
        id: `env-${Date.now()}-${(env || []).length}`,
        key: '',
        value: '',
        hasStoredSecret: false,
      },
    ]);
  };

  const updateEnvRow = (id, patch) => {
    onEnvChange?.((env || []).map((r) => (r.id === id ? { ...r, ...patch } : r)));
  };

  const removeEnvRow = (id) => {
    onEnvChange?.((env || []).filter((r) => r.id !== id));
  };

  const hasAuthHeader = headers.some((r) => String(r.key || '').toLowerCase() === 'authorization');
  const isStdio = mode !== 'http_compile' && transport === 'stdio';

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      {onModeChange ? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
            <span className="q-field__label">
              <span>接入模式</span>
              <HelpTip text="标准 MCP 服务遵循 MCP 2025-03-26 协议（支持 Streamable HTTP / SSE / stdio）；若需接入未实现 MCP 的旧业务 REST 接口，请切至「HTTP 接口转 MCP」。" />
            </span>
            <div style={{ display: 'flex', gap: 4 }}>
              <Button
                size="sm"
                variant="ghost"
                data-testid="ws-connector-import-toggle"
                onClick={() => setImportOpen((v) => !v)}
              >
                {importOpen
                  ? '收起导入'
                  : mode === 'http_compile'
                    ? '导入 cURL / OpenAPI'
                    : '导入 mcp.json'}
              </Button>
            </div>
          </div>
          <Segmented
            value={mode}
            onChange={(next) => {
              setImportOpen(false);
              onModeChange(next);
            }}
            items={[
              { value: 'remote_mcp', label: '标准 MCP 服务', testId: 'ws-mcp-mode-std' },
              { value: 'http_compile', label: 'HTTP 接口转 MCP', testId: 'ws-mcp-mode-http' },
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
            placeholder={
              mode === 'http_compile'
                ? '支持粘贴：\n1. curl -X POST "http://api.intranet/v1/query" -H "Authorization: Bearer xxx" -d \'{"keyword":"..."}\'\n2. OpenAPI 3.x / Swagger 2.0 JSON 或 YAML\n3. Postman Collection JSON'
                : '粘贴标准 mcpServers JSON（支持一次包含多个服务，兼容 streamable-http / sse / stdio）：\n{\n  "mcpServers": {\n    "my-mcp": { "type": "streamable-http", "url": "http://..." }\n  }\n}'
            }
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

      {Array.isArray(importedServers) && importedServers.length > 1 ? (
        <div
          data-testid="ws-mcp-multi-server-picker"
          style={{
            padding: '10px 12px',
            borderRadius: 'var(--q-r-md)',
            border: '1px solid var(--q-line)',
            background: 'var(--q-surface-1)',
            display: 'flex',
            flexDirection: 'column',
            gap: 8,
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
            <span style={{ fontSize: 12.5, fontWeight: 600 }}>
              {`已解析到 ${importedServers.length} 个 MCP 服务，可点选载入或批量保存`}
            </span>
            {onBatchImportServers ? (
              <Button size="sm" variant="primary" onClick={() => onBatchImportServers(importedServers)}>
                {`全部保存 (${importedServers.length})`}
              </Button>
            ) : null}
          </div>
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
            {importedServers.map((srv) => (
              <Button
                key={srv.key}
                size="sm"
                variant="secondary"
                onClick={() => onSelectImportedServer?.(srv)}
              >
                {`${srv.key} (${srv.transport})`}
              </Button>
            ))}
          </div>
        </div>
      ) : null}

      {mode === 'http_compile' ? (
        <>
          <Field
            label="业务系统基础地址 (Base URL)"
            required
            helpTip="填写内网业务系统 HTTP/HTTPS 根地址；可在右侧 MCP Inspector 直接预览编译后的工具并在线试调。"
          >
            <Input
              value={baseUrl}
              onChange={(e) => onBaseUrlChange?.(e.target.value)}
              data-testid="ws-connector-base-url"
              placeholder="例如：http://<内网业务服务地址>"
            />
          </Field>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <span className="q-field__label">
                <span>HTTP 端点列表</span>
                <HelpTip text="每行对应 1 个自动暴露给智能体的 MCP 工具；支持 GET / POST / PUT / PATCH / DELETE，点击「参数」可配置 Query/Path 参数与请求体样例。" />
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
                暂未添加接口端点，请点击「导入 cURL / OpenAPI」或「添加端点」。
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                {(endpoints || []).map((ep, idx) => {
                  const paramsList = Array.isArray(ep.parameters) ? ep.parameters : [];
                  const isExp = expandedEpIdx === idx;
                  const patchEp = (patch) =>
                    onEndpointsChange?.(endpoints.map((x, i) => (i === idx ? { ...x, ...patch } : x)));
                  return (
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
                      <div style={{ display: 'grid', gridTemplateColumns: '84px minmax(0, 1fr) auto 28px', gap: 6, alignItems: 'center' }}>
                        <select
                          className="q-input q-input--sm"
                          value={ep.method || 'GET'}
                          onChange={(e) => patchEp({ method: e.target.value })}
                        >
                          <option value="GET">GET</option>
                          <option value="POST">POST</option>
                          <option value="PUT">PUT</option>
                          <option value="PATCH">PATCH</option>
                          <option value="DELETE">DELETE</option>
                        </select>
                        <Input
                          size="sm"
                          value={ep.path || ''}
                          onChange={(e) => patchEp({ path: e.target.value })}
                          placeholder="/v1/items/{id}"
                        />
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => setExpandedEpIdx(isExp ? -1 : idx)}
                        >
                          {isExp ? '收起' : `参数(${paramsList.length})`}
                        </Button>
                        <IconButton
                          icon="trash"
                          size="sm"
                          label="移除端点"
                          onClick={() => onEndpointsChange?.(endpoints.filter((_, i) => i !== idx))}
                        />
                      </div>
                      <div style={{ display: 'grid', gridTemplateColumns: '110px minmax(0, 1fr)', gap: 6, alignItems: 'center' }}>
                        <Input
                          size="sm"
                          value={ep.operation_id || ''}
                          onChange={(e) => patchEp({ operation_id: e.target.value })}
                          placeholder="工具标识"
                        />
                        <Input
                          size="sm"
                          value={ep.summary || ''}
                          onChange={(e) => patchEp({ summary: e.target.value })}
                          placeholder="工具用途描述（供模型理解调用时机）"
                        />
                      </div>
                      {isExp ? (
                        <div
                          style={{
                            borderTop: '1px solid var(--q-line)',
                            paddingTop: 8,
                            display: 'flex',
                            flexDirection: 'column',
                            gap: 6,
                          }}
                        >
                          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                            <span className="q-subtle" style={{ fontSize: 12 }}>输入参数（Query / Path / Header）</span>
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() =>
                                patchEp({
                                  parameters: [
                                    ...paramsList,
                                    { name: '', in: 'query', type: 'string', required: false, description: '' },
                                  ],
                                })
                              }
                            >
                              + 参数
                            </Button>
                          </div>
                          {paramsList.map((prm, pIdx) => (
                            <div
                              key={pIdx}
                              style={{ display: 'grid', gridTemplateColumns: '90px 76px minmax(0, 1fr) 28px', gap: 6, alignItems: 'center' }}
                            >
                              <Input
                                size="sm"
                                value={prm.name || ''}
                                placeholder="参数名"
                                onChange={(e) =>
                                  patchEp({
                                    parameters: paramsList.map((p, pi) =>
                                      pi === pIdx ? { ...p, name: e.target.value } : p,
                                    ),
                                  })
                                }
                              />
                              <select
                                className="q-input q-input--sm"
                                value={prm.in || 'query'}
                                onChange={(e) =>
                                  patchEp({
                                    parameters: paramsList.map((p, pi) =>
                                      pi === pIdx ? { ...p, in: e.target.value } : p,
                                    ),
                                  })
                                }
                              >
                                <option value="query">query</option>
                                <option value="path">path</option>
                                <option value="header">header</option>
                              </select>
                              <Input
                                size="sm"
                                value={prm.description || ''}
                                placeholder="说明"
                                onChange={(e) =>
                                  patchEp({
                                    parameters: paramsList.map((p, pi) =>
                                      pi === pIdx ? { ...p, description: e.target.value } : p,
                                    ),
                                  })
                                }
                              />
                              <IconButton
                                icon="trash"
                                size="sm"
                                label="删除参数"
                                onClick={() =>
                                  patchEp({
                                    parameters: paramsList.filter((_, pi) => pi !== pIdx),
                                  })
                                }
                              />
                            </div>
                          ))}
                          {['POST', 'PUT', 'PATCH'].includes(String(ep.method || '').toUpperCase()) ? (
                            <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                              <span className="q-subtle" style={{ fontSize: 12 }}>请求体 JSON 示例（可选）</span>
                              <Textarea
                                rows={2}
                                value={
                                  typeof ep.sample_body === 'string'
                                    ? ep.sample_body
                                    : ep.sample_body
                                      ? JSON.stringify(ep.sample_body, null, 2)
                                      : ''
                                }
                                placeholder='例如：{"keyword": "变电站", "limit": 10}'
                                style={{ fontFamily: 'var(--q-font-mono)', fontSize: 11.5 }}
                                onChange={(e) => {
                                  const raw = e.target.value;
                                  try {
                                    patchEp({ sample_body: raw.trim() ? JSON.parse(raw) : undefined });
                                  } catch {
                                    patchEp({ sample_body: raw });
                                  }
                                }}
                              />
                            </div>
                          ) : null}
                        </div>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </>
      ) : (
        <>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            <span className="q-field__label">
              <span>传输协议 (Transport)</span>
              <HelpTip text="Streamable HTTP 为 MCP 2025-03-26 推荐远程单端点协议；SSE 为传统事件流双端点协议；stdio 在您本人的独立隔离容器内按需拉起本地进程并自动剥离平台控制密钥。" />
            </span>
            <Segmented
              value={transport}
              onChange={(nextT) => onTransportChange?.(nextT)}
              testId="ws-mcp-transport-seg"
              items={[
                { value: 'streamable-http', label: 'Streamable HTTP', testId: 'ws-mcp-tr-http' },
                { value: 'sse', label: 'SSE', testId: 'ws-mcp-tr-sse' },
                { value: 'stdio', label: 'stdio', testId: 'ws-mcp-tr-stdio' },
              ]}
            />
          </div>

          {isStdio ? (
            <>
              <Field
                label="启动命令 (command)"
                required
                helpTip="在您本人隔离容器内执行的命令（如 python3、node、npx、uvx 或绝对路径），禁止包含 Shell 元字符。"
              >
                <Input
                  value={command}
                  onChange={(e) => onCommandChange?.(e.target.value)}
                  data-testid="ws-connector-command"
                  placeholder="例如：python3 或 npx"
                  style={{ fontFamily: 'var(--q-font-mono)' }}
                />
              </Field>

              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                  <span className="q-field__label">
                    <span>命令参数 (args)</span>
                    <HelpTip text="逐行添加传给启动命令的参数数组，与 mcp.json 中的 args 一一对应。" />
                  </span>
                  <Button
                    size="sm"
                    variant="secondary"
                    icon="plus"
                    data-testid="ws-connector-add-arg"
                    onClick={() => onArgsChange?.([...(args || []), ''])}
                  >
                    添加参数
                  </Button>
                </div>
                {(args || []).length === 0 ? (
                  <div className="q-subtle" style={{ fontSize: 12.5 }}>暂无启动参数</div>
                ) : (
                  (args || []).map((argVal, idx) => (
                    <div
                      key={idx}
                      style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) 28px', gap: 6, alignItems: 'center' }}
                    >
                      <Input
                        size="sm"
                        value={argVal}
                        onChange={(e) =>
                          onArgsChange?.(args.map((v, i) => (i === idx ? e.target.value : v)))
                        }
                        placeholder={`参数 #${idx + 1}（如 -m 或 /path/to/server.py）`}
                        style={{ fontFamily: 'var(--q-font-mono)' }}
                      />
                      <IconButton
                        icon="trash"
                        size="sm"
                        label="移除参数"
                        onClick={() => onArgsChange?.(args.filter((_, i) => i !== idx))}
                      />
                    </div>
                  ))
                )}
              </div>

              <Field
                label="工作目录 (cwd)"
                helpTip="可选，默认为您的个人工作空间目录。"
              >
                <Input
                  size="sm"
                  value={cwd}
                  onChange={(e) => onCwdChange?.(e.target.value)}
                  placeholder="/home/dsh/工作空间"
                  style={{ fontFamily: 'var(--q-font-mono)' }}
                />
              </Field>

              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                  <span className="q-field__label">
                    <span>环境变量 (env)</span>
                    <HelpTip text="注入给 stdio 子进程的环境变量；含 TOKEN/KEY/SECRET/PASSWORD 的变量保存后服务端单向掩码保护。" />
                  </span>
                  <Button size="sm" variant="secondary" icon="plus" onClick={addEnvRow}>
                    添加变量
                  </Button>
                </div>
                {(env || []).length === 0 ? (
                  <div className="q-subtle" style={{ fontSize: 12.5 }}>暂未配置环境变量</div>
                ) : (
                  (env || []).map((row) => {
                    const isSecret = /(token|secret|key|password|pwd|auth)/i.test(String(row.key || ''));
                    return (
                      <div
                        key={row.id}
                        style={{
                          display: 'grid',
                          gridTemplateColumns: '124px minmax(0, 1fr) 28px',
                          gap: 6,
                          alignItems: 'center',
                        }}
                      >
                        <Input
                          size="sm"
                          value={row.key}
                          onChange={(e) => updateEnvRow(row.id, { key: e.target.value })}
                          placeholder="变量名"
                          style={{ fontFamily: 'var(--q-font-mono)' }}
                        />
                        <Input
                          size="sm"
                          type={isSecret ? 'password' : 'text'}
                          autoComplete="new-password"
                          value={row.value}
                          onChange={(e) => updateEnvRow(row.id, { value: e.target.value })}
                          placeholder={row.hasStoredSecret ? '已设置，留空保持不变' : '变量值'}
                        />
                        <IconButton icon="trash" size="sm" label="移除变量" onClick={() => removeEnvRow(row.id)} />
                      </div>
                    );
                  })
                )}
              </div>
            </>
          ) : (
            <Field
              label={transport === 'sse' ? 'SSE 事件流地址 (URL)' : 'MCP 服务端点地址 (URL)'}
              required
              helpTip="填写符合平台联网访问策略的内网 MCP 服务地址。"
            >
              <Input
                value={url}
                onChange={(e) => onUrlChange(e.target.value)}
                data-testid="ws-connector-url"
                placeholder={
                  transport === 'sse'
                    ? '例如：http://<内网服务地址>/sse'
                    : '例如：http://<内网服务地址>/mcp'
                }
              />
            </Field>
          )}
        </>
      )}

      {!isStdio ? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
            <span className="q-field__label">
              <span>{mode === 'http_compile' ? '上游认证请求头' : '认证请求头'}</span>
              <HelpTip text="无需额外鉴权头时可留空；密钥保存后仅在服务端单向掩码保护存储，浏览器端不会回显明文。" />
            </span>
            <div style={{ display: 'flex', gap: 6 }}>
              {!hasAuthHeader ? (
                <Button size="sm" variant="ghost" onClick={() => addHeaderRow('Authorization')}>
                  + Authorization
                </Button>
              ) : null}
              <Button size="sm" variant="secondary" icon="plus" onClick={() => addHeaderRow('')}>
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
                  gridTemplateColumns: '128px minmax(0, 1fr) 28px',
                  gap: 6,
                  alignItems: 'center',
                }}
              >
                <Input
                  size="sm"
                  value={hdr.key}
                  onChange={(e) => updateHeaderRow(hdr.id, { key: e.target.value })}
                  placeholder="请求头名称"
                />
                <Input
                  size="sm"
                  type="password"
                  autoComplete="new-password"
                  value={hdr.value}
                  onChange={(e) => updateHeaderRow(hdr.id, { value: e.target.value })}
                  placeholder={hdr.hasStoredSecret ? '已设置，留空则不修改' : '输入令牌或密钥值'}
                />
                <IconButton icon="trash" size="sm" label="移除该请求头" onClick={() => removeHeaderRow(hdr.id)} />
              </div>
            ))
          )}
        </div>
      ) : null}
    </div>
  );
}
