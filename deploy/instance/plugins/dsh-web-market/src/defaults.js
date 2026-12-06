import { stripPtcSuffix } from '@dsh-web/ui';

export const PBASE = '/services/platform';
export const PANEL_ID = 'dsh-web-market';
export const NS = 'dsh-web-market';

export const DEFAULT_PRESETS = [
  {
    presetId: 'standard',
    title: '通用助手',
    avatar: '通',
    avatarChar: '通',
    roleTitle: '日常办公问答、材料成稿、表格核验与综合协作',
    description:
      '平台默认全能底座助手：内置材料写作与 Word/PPT/图表确定性生成、Excel 双表对账、PDF 抽表精读、语音纪要整理、内网邮件处理与受控网页查询。',
    starterPrompts: [
      '起草一份关于做好迎峰度冬办公与机房用电安全检查的通知，按标准主体版式直接生成 .docx 文档',
      '对比我上传的新旧两份预算执行表，导出高亮标注差异的 .xlsx 对账结果并生成统计图',
      '查看我内网邮箱最新未读通知，或把专题工作进展整理成 8 页 16:9 汇报 PPT',
    ],
    skills: [
      'skill-platform-help',
      'skill-sgcc-writing',
      'skill-sgcc-word',
      'skill-sgcc-pptx',
      'skill-excel-reconcile',
      'skill-pdf-toolkit',
      'sgcc-intranet-mail',
      'skill-sgcc-isc-jump',
      'skill-audio-minutes',
      'skill-chart-report',
      'skill-multimodal-studio',
    ],
    mcps: ['platform', 'mcp-pdf', 'mcp-sqlite', 'mcp-fetch', 'mcp-time'],
    playwright: false,
    source: 'system',
    order: 1,
  },
];

export function resolveCapabilityChar(rawTitle, fallback = '能') {
  const s = String(rawTitle || '').trim();
  if (!s) return fallback;
  const cjk = s.match(/[\u4e00-\u9fa5]/);
  if (cjk) return cjk[0];
  const alpha = s.match(/[A-Za-z]/);
  if (alpha) return alpha[0].toUpperCase();
  return s.slice(0, 1) || fallback;
}

export function resolveActivePresetMeta(rawPresetId, activePresets = DEFAULT_PRESETS) {
  const cleanId =
    stripPtcSuffix(rawPresetId || 'standard')
      .replace(/^preset-/, '')
      .trim() || 'standard';
  const list = Array.isArray(activePresets) && activePresets.length > 0 ? activePresets : DEFAULT_PRESETS;
  const matched = list.find((p) => p && stripPtcSuffix(p.presetId) === cleanId);
  if (matched) return matched;
  const std = list.find((p) => p && stripPtcSuffix(p.presetId) === 'standard') || DEFAULT_PRESETS[0];
  return (
    std || {
      presetId: 'standard',
      title: '通用助手',
      avatar: '通',
      avatarChar: '通',
      roleTitle: '',
    }
  );
}

export function resolveEmployeeChar(meta) {
  if (!meta) return '通';
  const pid = meta.presetId ? stripPtcSuffix(meta.presetId) : '';
  if (pid === 'standard') return '通';
  if (pid === 'cordis') return '研';
  const title = String(meta.title || '').trim();
  if (title.includes('项目审计') || title.includes('审计')) return '审';
  const explicit = String(
    meta.avatarChar || (meta.preset && meta.preset.avatarChar) || meta.avatar || '',
  ).trim();
  const explicitChar = explicit.slice(0, 1);
  if (explicitChar && explicitChar !== '稽' && !/^[0-9_@.-]$/.test(explicitChar)) {
    return explicitChar;
  }
  return resolveCapabilityChar(title, '专');
}

export function systemAssistantCatalogItem(presets = DEFAULT_PRESETS) {
  const preset = (presets || []).find((p) => p && p.presetId === 'standard' && p.source === 'system');
  if (!preset) return null;
  return {
    item: preset.presetId,
    category: 'preset',
    title: preset.title,
    description: preset.description,
    enabled: true,
    systemAgent: true,
    spec: preset,
  };
}

export function withSystemAssistant(items, presets = DEFAULT_PRESETS) {
  const list = Array.isArray(items) ? items : [];
  const assistant = systemAssistantCatalogItem(presets);
  if (!assistant) return list;
  const present = list.some((it) => {
    if (!it) return false;
    const spec = it.spec || {};
    const pid = spec.presetId || (spec.preset && spec.preset.presetId) || '';
    return it.item === assistant.item || pid === 'standard';
  });
  return present ? list : [assistant, ...list];
}
