import React, { useEffect, useMemo, useState } from 'react';
import {
  Button,
  HelpTip,
  InlineNotice,
  Input,
  Segmented,
  StatusDot,
  Tag,
  Textarea,
  copyToClipboard,
  useToast,
} from '@dsh-web/ui';

function buildDefaultArgsFromSchema(schema) {
  const props = schema && schema.properties && typeof schema.properties === 'object' ? schema.properties : {};
  const obj = {};
  for (const [k, def] of Object.entries(props)) {
    if (!def || typeof def !== 'object') {
      obj[k] = '';
    } else if (def.default !== undefined) {
      obj[k] = def.default;
    } else if (def.type === 'boolean') {
      obj[k] = false;
    } else if (def.type === 'number' || def.type === 'integer') {
      obj[k] = 0;
    } else if (def.type === 'array') {
      obj[k] = [];
    } else if (def.type === 'object') {
      obj[k] = {};
    } else {
      obj[k] = '';
    }
  }
  return obj;
}

export function buildMcpServersConfigJson({
  title,
  mode,
  transport,
  url,
  baseUrl,
  headers,
  command,
  args,
  env,
  cwd,
}) {
  const slugKey =
    String(title || 'mcp-server')
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9_-]+/g, '-')
      .replace(/^-+|-+$/g, '')
      .slice(0, 32) || 'mcp-server';

  let entry = {};
  if (mode !== 'http_compile' && transport === 'stdio') {
    const cleanEnv = {};
    for (const row of env || []) {
      const k = String((row && row.key) || '').trim();
      if (!k) continue;
      cleanEnv[k] = row.value !== '' ? String(row.value) : '<SECRET>';
    }
    entry = {
      command: String(command || 'python3').trim(),
      args: (args || []).map((a) => String(a || '')).filter(Boolean),
      ...(Object.keys(cleanEnv).length ? { env: cleanEnv } : {}),
      ...(cwd && String(cwd).trim() ? { cwd: String(cwd).trim() } : {}),
    };
  } else {
    const targetUrl =
      mode === 'http_compile'
        ? url || (baseUrl ? `${baseUrl.replace(/\/$/, '')}/mcp` : 'http://<internal-host>/mcp')
        : url || 'http://<internal-host>/mcp';
    const hdrObj = {};
    for (const h of headers || []) {
      const k = String((h && h.key) || '').trim();
      if (!k) continue;
      hdrObj[k] = h.value || '<YOUR_SECRET>';
    }
    entry = {
      type: mode === 'http_compile' ? 'streamable-http' : transport === 'sse' ? 'sse' : 'streamable-http',
      url: targetUrl,
      ...(Object.keys(hdrObj).length ? { headers: hdrObj } : {}),
    };
  }
  return JSON.stringify({ mcpServers: { [slugKey]: entry } }, null, 2);
}

export function McpInspectorPane({
  title = 'mcp-server',
  mode = 'remote_mcp',
  transport = 'streamable-http',
  url = '',
  baseUrl = '',
  endpoints = [],
  headers = [],
  command = '',
  args = [],
  env = [],
  cwd = '',
  testing = false,
  calling = false,
  testResult = null,
  onProbe,
  onCallTool,
  onReadResource,
  onGetPrompt,
}) {
  const toast = useToast();
  const [activeTab, setActiveTab] = useState('tools'); // 'tools' | 'resources' | 'prompts' | 'json'
  const [selectedToolName, setSelectedToolName] = useState('');
  const [argInputMode, setArgInputMode] = useState('form'); // 'form' | 'json'
  const [formValues, setFormValues] = useState({});
  const [rawJsonArgs, setRawJsonArgs] = useState('{}');
  const [selectedPromptName, setSelectedPromptName] = useState('');
  const [promptArgs, setPromptArgs] = useState({});

  const toolSchemas = useMemo(
    () => (Array.isArray(testResult?.toolSchemas) ? testResult.toolSchemas : []),
    [testResult],
  );
  const resources = useMemo(
    () => (Array.isArray(testResult?.resources) ? testResult.resources : []),
    [testResult],
  );
  const prompts = useMemo(
    () => (Array.isArray(testResult?.prompts) ? testResult.prompts : []),
    [testResult],
  );

  const activeTool = useMemo(
    () => toolSchemas.find((t) => t.name === selectedToolName) || toolSchemas[0] || null,
    [toolSchemas, selectedToolName],
  );
  const activePrompt = useMemo(
    () => prompts.find((p) => p.name === selectedPromptName) || prompts[0] || null,
    [prompts, selectedPromptName],
  );

  useEffect(() => {
    if (!activeTool) return;
    const defaults = buildDefaultArgsFromSchema(activeTool.inputSchema);
    setFormValues(defaults);
    setRawJsonArgs(JSON.stringify(defaults, null, 2));
  }, [activeTool?.name]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!activePrompt) return;
    const next = {};
    for (const a of activePrompt.arguments || []) {
      if (a && a.name) next[a.name] = '';
    }
    setPromptArgs(next);
  }, [activePrompt?.name]); // eslint-disable-line react-hooks/exhaustive-deps

  const mcpJsonText = useMemo(
    () =>
      buildMcpServersConfigJson({
        title,
        mode,
        transport,
        url,
        baseUrl,
        headers,
        command,
        args,
        env,
        cwd,
      }),
    [title, mode, transport, url, baseUrl, headers, command, args, env, cwd],
  );

  const canProbe =
    mode === 'http_compile'
      ? Boolean(String(baseUrl || '').trim() && Array.isArray(endpoints) && endpoints.length > 0)
      : transport === 'stdio'
        ? Boolean(String(command || '').trim())
        : Boolean(String(url || '').trim());

  const schemaProps = useMemo(() => {
    const props = activeTool?.inputSchema?.properties;
    return props && typeof props === 'object' ? Object.entries(props) : [];
  }, [activeTool]);
  const requiredSet = useMemo(
    () => new Set(Array.isArray(activeTool?.inputSchema?.required) ? activeTool.inputSchema.required : []),
    [activeTool],
  );

  const handleInvokeTool = () => {
    if (!activeTool || !onCallTool) return;
    let parsedArgs = {};
    if (argInputMode === 'json' || schemaProps.length === 0) {
      try {
        parsedArgs = JSON.parse(rawJsonArgs || '{}');
      } catch (err) {
        toast?.(`参数 JSON 语法错误：${err.message}`, 'danger');
        return;
      }
    } else {
      for (const [k, def] of schemaProps) {
        const val = formValues[k];
        if (val === '' && !requiredSet.has(k) && def?.type !== 'string') continue;
        if (def?.type === 'integer' || def?.type === 'number') {
          if (val !== '' && val !== undefined) parsedArgs[k] = Number(val);
        } else if (def?.type === 'boolean') {
          parsedArgs[k] = Boolean(val);
        } else if (def?.type === 'array' || def?.type === 'object') {
          if (typeof val === 'string') {
            try {
              parsedArgs[k] = JSON.parse(val || (def.type === 'array' ? '[]' : '{}'));
            } catch (err) {
              toast?.(`字段 ${k} JSON 格式有误：${err.message}`, 'danger');
              return;
            }
          } else {
            parsedArgs[k] = val;
          }
        } else if (val !== undefined && val !== '') {
          parsedArgs[k] = String(val);
        }
      }
    }
    onCallTool(activeTool.name, parsedArgs);
  };

  return (
    <div
      data-testid="ws-mcp-inspector"
      style={{ display: 'flex', flexDirection: 'column', gap: 14 }}
    >
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 10,
          flexWrap: 'wrap',
          padding: '10px 14px',
          borderRadius: 'var(--q-r-md)',
          border: '1px solid var(--q-line)',
          background: 'var(--q-surface-1)',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <span style={{ fontWeight: 600, fontSize: 14, color: 'var(--q-text-1)' }}>
            MCP Inspector
          </span>
          <HelpTip text="遵循 MCP 2025-03-26 开放标准：支持对 Streamable HTTP、SSE、stdio 与 HTTP 转 MCP 连接器执行握手探测，发现并实时调试 Tools / Resources / Prompts。" />
          {testResult ? (
            <StatusDot
              tone={testResult.ok ? 'ok' : 'danger'}
              label={
                testResult.ok
                  ? `已连通 · ${testResult.latencyMs ?? 0}ms${testResult.protocolVersion ? ` · ${testResult.protocolVersion}` : ''}`
                  : '探测未通过'
              }
            />
          ) : (
            <Tag>待探测</Tag>
          )}
          {testResult?.serverInfo?.name ? (
            <Tag>
              {`${testResult.serverInfo.name}${testResult.serverInfo.version ? ` v${testResult.serverInfo.version}` : ''}`}
            </Tag>
          ) : null}
        </div>
        <Button
          size="sm"
          variant="primary"
          icon="plug"
          busy={testing}
          disabled={!canProbe}
          data-testid="ws-connector-test-btn"
          onClick={onProbe}
        >
          {testing ? '正在探测…' : '连接探测'}
        </Button>
      </div>

      {testResult ? (
        <InlineNotice tone={testResult.ok ? 'brand' : 'danger'} testId="ws-connector-test-result">
          <span style={{ fontSize: 13 }}>{testResult.message}</span>
        </InlineNotice>
      ) : null}

      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
        <Segmented
          value={activeTab}
          onChange={setActiveTab}
          testId="ws-mcp-inspector-tabs"
          items={[
            { value: 'tools', label: `Tools (${toolSchemas.length})`, testId: 'mcp-insp-tab-tools' },
            { value: 'resources', label: `Resources (${resources.length})`, testId: 'mcp-insp-tab-resources' },
            { value: 'prompts', label: `Prompts (${prompts.length})`, testId: 'mcp-insp-tab-prompts' },
            { value: 'json', label: 'mcp.json', testId: 'mcp-insp-tab-json' },
          ]}
        />
        {activeTab === 'json' ? (
          <Button
            size="sm"
            variant="secondary"
            data-testid="ws-mcp-copy-json-btn"
            onClick={async () => {
              const ok = await copyToClipboard(mcpJsonText);
              toast?.(ok ? '已复制标准 mcp.json 配置' : '复制失败，请检查剪贴板权限');
            }}
          >
            复制 mcp.json
          </Button>
        ) : null}
      </div>

      {activeTab === 'tools' ? (
        toolSchemas.length === 0 ? (
          <div
            style={{
              padding: '28px 16px',
              borderRadius: 'var(--q-r-md)',
              border: '1px solid var(--q-line)',
              background: 'var(--q-surface-0)',
              textAlign: 'center',
            }}
          >
            <div style={{ fontSize: 13.5, fontWeight: 500, color: 'var(--q-text-1)', marginBottom: 4 }}>
              尚未发现可调试工具
            </div>
            <div className="q-subtle" style={{ fontSize: 12.5 }}>
              在左侧完成连接参数配置后，点击右上角「连接探测」自动拉取工具列表与参数 Schema。
            </div>
          </div>
        ) : (
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'minmax(180px, 230px) minmax(0, 1fr)',
              gap: 12,
              alignItems: 'start',
            }}
            data-testid="ws-connector-live-caller"
          >
            <div
              style={{
                border: '1px solid var(--q-line)',
                borderRadius: 'var(--q-r-md)',
                background: 'var(--q-surface-0)',
                overflow: 'hidden',
                maxHeight: 420,
                overflowY: 'auto',
              }}
            >
              {toolSchemas.map((t) => {
                const isSel = activeTool && activeTool.name === t.name;
                return (
                  <button
                    key={t.name}
                    type="button"
                    onClick={() => setSelectedToolName(t.name)}
                    data-testid={`mcp-tool-item-${t.name}`}
                    style={{
                      width: '100%',
                      textAlign: 'left',
                      padding: '9px 11px',
                      border: 'none',
                      borderBottom: '1px solid var(--q-line)',
                      background: isSel ? 'var(--q-brand-subtle)' : 'transparent',
                      color: isSel ? 'var(--q-brand)' : 'var(--q-text-1)',
                      cursor: 'pointer',
                      display: 'flex',
                      flexDirection: 'column',
                      gap: 2,
                    }}
                  >
                    <span
                      style={{
                        fontFamily: 'var(--q-font-mono)',
                        fontSize: 12.5,
                        fontWeight: isSel ? 600 : 500,
                        wordBreak: 'break-all',
                      }}
                    >
                      {t.name}
                    </span>
                    {t.description ? (
                      <span
                        className="q-subtle"
                        style={{
                          fontSize: 11.5,
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          whiteSpace: 'nowrap',
                        }}
                      >
                        {t.description}
                      </span>
                    ) : null}
                  </button>
                );
              })}
            </div>

            {activeTool ? (
              <div
                style={{
                  border: '1px solid var(--q-line)',
                  borderRadius: 'var(--q-r-md)',
                  background: 'var(--q-surface-0)',
                  padding: '12px 14px',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 10,
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                  <span style={{ fontFamily: 'var(--q-font-mono)', fontWeight: 600, fontSize: 13.5 }}>
                    {activeTool.name}
                  </span>
                  {schemaProps.length > 0 ? (
                    <Segmented
                      value={argInputMode}
                      onChange={(nextMode) => {
                        if (nextMode === 'json') {
                          setRawJsonArgs(JSON.stringify(formValues, null, 2));
                        } else {
                          try {
                            const p = JSON.parse(rawJsonArgs || '{}');
                            if (p && typeof p === 'object') setFormValues(p);
                          } catch {
                            // keep previous formValues
                          }
                        }
                        setArgInputMode(nextMode);
                      }}
                      items={[
                        { value: 'form', label: '表单填写' },
                        { value: 'json', label: 'JSON' },
                      ]}
                    />
                  ) : null}
                </div>
                {activeTool.description ? (
                  <div className="q-muted" style={{ fontSize: 12.5, lineHeight: 1.5 }}>
                    {activeTool.description}
                  </div>
                ) : null}

                {argInputMode === 'form' && schemaProps.length > 0 ? (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                    {schemaProps.map(([key, def]) => {
                      const isReq = requiredSet.has(key);
                      const typeLabel = def?.type || 'string';
                      const curVal = formValues[key];
                      return (
                        <div key={key} style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                            <span style={{ fontFamily: 'var(--q-font-mono)', fontSize: 12, fontWeight: 500 }}>
                              {key}
                              {isReq ? <span style={{ color: 'var(--q-danger)' }}> *</span> : null}
                            </span>
                            <Tag>{typeLabel}</Tag>
                            {def?.description ? <HelpTip text={def.description} /> : null}
                          </div>
                          {typeLabel === 'boolean' ? (
                            <select
                              className="q-input"
                              value={curVal ? 'true' : 'false'}
                              onChange={(e) =>
                                setFormValues((prev) => ({ ...prev, [key]: e.target.value === 'true' }))
                              }
                            >
                              <option value="false">false</option>
                              <option value="true">true</option>
                            </select>
                          ) : typeLabel === 'array' || typeLabel === 'object' ? (
                            <Textarea
                              rows={2}
                              value={typeof curVal === 'string' ? curVal : JSON.stringify(curVal ?? (typeLabel === 'array' ? [] : {}))}
                              onChange={(e) => setFormValues((prev) => ({ ...prev, [key]: e.target.value }))}
                              style={{ fontFamily: 'var(--q-font-mono)', fontSize: 12 }}
                            />
                          ) : (
                            <Input
                              size="sm"
                              type={typeLabel === 'number' || typeLabel === 'integer' ? 'number' : 'text'}
                              value={curVal ?? ''}
                              placeholder={def?.description || `输入 ${key}`}
                              onChange={(e) => setFormValues((prev) => ({ ...prev, [key]: e.target.value }))}
                            />
                          )}
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <Textarea
                    rows={4}
                    value={rawJsonArgs}
                    onChange={(e) => setRawJsonArgs(e.target.value)}
                    placeholder='JSON 参数对象，如 {"keyword": "示例"}'
                    style={{ fontFamily: 'var(--q-font-mono)', fontSize: 12 }}
                  />
                )}

                <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
                  <Button
                    size="sm"
                    variant="primary"
                    busy={calling}
                    data-testid="ws-connector-call-tool-btn"
                    onClick={handleInvokeTool}
                  >
                    执行 tools/call
                  </Button>
                </div>

                {testResult?.callOutput ? (
                  <pre
                    data-testid="ws-connector-call-output"
                    style={{
                      margin: 0,
                      padding: 10,
                      borderRadius: 'var(--q-r-sm)',
                      border: '1px solid var(--q-line)',
                      background: 'var(--q-surface-1)',
                      color: testResult.callOutput.ok ? 'var(--q-text-1)' : 'var(--q-danger)',
                      fontFamily: 'var(--q-font-mono)',
                      fontSize: 12,
                      maxHeight: 240,
                      overflowY: 'auto',
                      whiteSpace: 'pre-wrap',
                      wordBreak: 'break-word',
                    }}
                  >
                    {testResult.callOutput.text}
                  </pre>
                ) : null}
              </div>
            ) : null}
          </div>
        )
      ) : activeTab === 'resources' ? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          {resources.length === 0 ? (
            <div className="q-subtle" style={{ padding: '20px 12px', textAlign: 'center', fontSize: 13 }}>
              当前 MCP 服务未暴露 Resources，或尚未执行「连接探测」。
            </div>
          ) : (
            resources.map((r) => (
              <div
                key={r.uri}
                style={{
                  padding: '10px 12px',
                  borderRadius: 'var(--q-r-md)',
                  border: '1px solid var(--q-line)',
                  background: 'var(--q-surface-0)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: 10,
                }}
              >
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontWeight: 500, fontSize: 13 }}>{r.name || r.uri}</div>
                  <div className="q-subtle" style={{ fontFamily: 'var(--q-font-mono)', fontSize: 11.5, wordBreak: 'break-all' }}>
                    {r.uri}
                    {r.mimeType ? ` · ${r.mimeType}` : ''}
                  </div>
                </div>
                {onReadResource ? (
                  <Button size="sm" variant="secondary" busy={calling} onClick={() => onReadResource(r.uri)}>
                    读取
                  </Button>
                ) : null}
              </div>
            ))
          )}
          {testResult?.resourceOutput ? (
            <pre
              data-testid="ws-connector-resource-output"
              style={{
                margin: 0,
                padding: 10,
                borderRadius: 'var(--q-r-sm)',
                border: '1px solid var(--q-line)',
                background: 'var(--q-surface-1)',
                color: testResult.resourceOutput.ok ? 'var(--q-text-1)' : 'var(--q-danger)',
                fontFamily: 'var(--q-font-mono)',
                fontSize: 12,
                maxHeight: 240,
                overflowY: 'auto',
                whiteSpace: 'pre-wrap',
                wordBreak: 'break-word',
              }}
            >
              {testResult.resourceOutput.text}
            </pre>
          ) : null}
        </div>
      ) : activeTab === 'prompts' ? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          {prompts.length === 0 ? (
            <div className="q-subtle" style={{ padding: '20px 12px', textAlign: 'center', fontSize: 13 }}>
              当前 MCP 服务未暴露 Prompts，或尚未执行「连接探测」。
            </div>
          ) : (
            <>
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                {prompts.map((p) => (
                  <Button
                    key={p.name}
                    size="sm"
                    variant={activePrompt?.name === p.name ? 'primary' : 'secondary'}
                    onClick={() => setSelectedPromptName(p.name)}
                  >
                    {p.name}
                  </Button>
                ))}
              </div>
              {activePrompt ? (
                <div
                  style={{
                    padding: '12px 14px',
                    borderRadius: 'var(--q-r-md)',
                    border: '1px solid var(--q-line)',
                    background: 'var(--q-surface-0)',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 8,
                  }}
                >
                  {activePrompt.description ? (
                    <div className="q-muted" style={{ fontSize: 12.5 }}>{activePrompt.description}</div>
                  ) : null}
                  {(activePrompt.arguments || []).map((a) => (
                    <div key={a.name} style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                      <span style={{ fontFamily: 'var(--q-font-mono)', fontSize: 12 }}>
                        {a.name}
                        {a.required ? <span style={{ color: 'var(--q-danger)' }}> *</span> : null}
                      </span>
                      <Input
                        size="sm"
                        value={promptArgs[a.name] || ''}
                        placeholder={a.description || `输入 ${a.name}`}
                        onChange={(e) => setPromptArgs((prev) => ({ ...prev, [a.name]: e.target.value }))}
                      />
                    </div>
                  ))}
                  {onGetPrompt ? (
                    <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
                      <Button
                        size="sm"
                        variant="primary"
                        busy={calling}
                        onClick={() => onGetPrompt(activePrompt.name, promptArgs)}
                      >
                        获取 prompts/get
                      </Button>
                    </div>
                  ) : null}
                </div>
              ) : null}
            </>
          )}
          {testResult?.promptOutput ? (
            <pre
              data-testid="ws-connector-prompt-output"
              style={{
                margin: 0,
                padding: 10,
                borderRadius: 'var(--q-r-sm)',
                border: '1px solid var(--q-line)',
                background: 'var(--q-surface-1)',
                color: testResult.promptOutput.ok ? 'var(--q-text-1)' : 'var(--q-danger)',
                fontFamily: 'var(--q-font-mono)',
                fontSize: 12,
                maxHeight: 240,
                overflowY: 'auto',
                whiteSpace: 'pre-wrap',
                wordBreak: 'break-word',
              }}
            >
              {testResult.promptOutput.text}
            </pre>
          ) : null}
        </div>
      ) : (
        <pre
          data-testid="ws-mcp-json-preview"
          style={{
            margin: 0,
            padding: 14,
            borderRadius: 'var(--q-r-md)',
            border: '1px solid var(--q-line)',
            background: 'var(--q-surface-0)',
            color: 'var(--q-text-1)',
            fontFamily: 'var(--q-font-mono)',
            fontSize: 12.5,
            lineHeight: 1.6,
            overflowX: 'auto',
          }}
        >
          {mcpJsonText}
        </pre>
      )}
    </div>
  );
}
