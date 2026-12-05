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
    roleTitle: '日常办公问答与综合协作',
    description: '协助处理日常问答、通知起草、材料整理、表格汇总、平台使用答疑与网页资料查询。',
    starterPrompts: [
      '起草一份关于做好冬季办公场所用电安全检查的日常通知',
      '把下面这段会议讨论记录提炼成待办行动项清单和责任分工表',
      '查询近期数字化办公领域的最新政策动态并整理成要点简报',
    ],
    skills: ['skill-platform-help'],
    mcps: ['platform'],
    playwright: false,
    source: 'system',
    order: 1,
  },
  {
    presetId: 'table-reconciler',
    title: '表格对账与数据专员',
    avatar: '表',
    avatarChar: '表',
    roleTitle: '数据核验 · 双表对账与统计分析',
    description: '预绑 Excel 双表确定性对账脚本、SQLite 分析与时间工具，精准核对台账差异、清洗异常并绘制中文统计图表。',
    starterPrompts: [
      '对比我上传的新旧两份月度预算执行表，导出高亮标注差异的 .xlsx 对账结果',
      '汇总这份各部门任务台账的完成率，排查空值异常并生成对比柱状图',
      '把多份 CSV 明细导入本地分析库，按单位和月份统计趋势汇总表',
    ],
    skills: ['skill-excel-reconcile'],
    mcps: ['platform', 'mcp-sqlite', 'mcp-time'],
    playwright: false,
    source: 'catalog',
    order: 10,
  },
  {
    presetId: 'contract-auditor',
    title: '合同与制度审校专员',
    avatar: '合',
    avatarChar: '合',
    roleTitle: '法务内控 · 金额验算与新旧稿比对',
    description: '预绑 Word 大小写金额验算脚本、PDF 表格提取工具与 PDF 分页精读连接器，精准排查合同风险与制度修订差异。',
    starterPrompts: [
      '审校这份采购合同 .docx，精确验算全文人民币大小写金额是否一致并排查缺失条款',
      '逐段对比我上传的新旧两版管理制度 .docx，输出修订前后对照表',
      '把这份长篇 PDF 技术规范书里的参数评分表无损提取为 Excel 表格',
    ],
    skills: ['skill-docx-audit', 'skill-pdf-toolkit'],
    mcps: ['platform', 'mcp-pdf'],
    playwright: false,
    source: 'catalog',
    order: 20,
  },
  {
    presetId: 'web-researcher',
    title: '门户采编与调研专员',
    avatar: '研',
    avatarChar: '研',
    roleTitle: '信息采编 · 网页速抓与门户巡检',
    description: '融合网页正文速抓连接器与受控交互浏览器（遇登录页暂停手登），高效完成门户公告摘编、政策检索与值班巡检。',
    starterPrompts: [
      '查询近期电力与数字化办公领域的最新政策动态，整理成带来源链接的要点简报',
      '抓取指定门户网站最新通知公告列表，汇总发布日期与核心事项',
      '打开内网业务系统页面完成巡检（如需登录请在右侧面板暂停等待我手动登录）',
    ],
    skills: [],
    mcps: ['platform', 'mcp-fetch', 'mcp-time'],
    playwright: true,
    source: 'catalog',
    order: 30,
  },
  {
    presetId: 'doc-publisher',
    title: '公文与汇报成稿专员',
    avatar: '文',
    avatarChar: '文',
    roleTitle: '国网综合文秘 · 信息汇报、公文与 PPT 出稿',
    description: '预绑国网材料写作规范与国网 Word 确定性排版脚本，覆盖重电/数智信通信息、工作汇报、通知请示纪要、方案计划、去 AI 味按领导意见改稿及 16:9 汇报 PPT 文案与标准 .docx 成稿。',
    starterPrompts: [
      '帮我写一篇 500 字左右的工作信息简讯（突出具体问题、针对性举措与实效），先出正文审定，不要 AI 套话',
      '起草一份关于做好迎峰度冬办公与机房用电安全检查的通知，按国网标准主体版式直接生成 .docx 文档',
      '把下面这段专题工作进展整理成面向领导的汇报提纲和 8 页 16:9 汇报 PPT 逐页文案',
    ],
    skills: ['skill-sgcc-writing', 'skill-sgcc-word'],
    mcps: ['platform', 'mcp-time'],
    playwright: false,
    source: 'catalog',
    order: 40,
  },
  {
    presetId: 'intranet-mail',
    title: '内网邮件专员',
    avatar: '邮',
    avatarChar: '邮',
    roleTitle: '内网邮箱 · 查收汇总、附件归档与拟稿',
    description: '预绑国网内网邮箱纯 API 技能，免浏览器高速完成收件箱重点梳理、历史邮件检索、附件下载归档与规范拟稿发信。',
    starterPrompts: [
      '查看我内网邮箱收件箱最新 10 封邮件，按紧急程度提炼重点待办和截止时间',
      '搜索内网邮箱中关于「通知」的最新邮件，把附件下载保存到我的资料库',
      '帮我起草一封内网工作邮件，先列出收件人、主题和正文摘要等我确认后再发送',
    ],
    skills: ['sgcc-intranet-mail'],
    mcps: ['platform', 'mcp-time'],
    playwright: false,
    source: 'catalog',
    order: 45,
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

export function resolveEmployeeChar(meta) {
  if (!meta) return '通';
  const presetMap = {
    standard: '通',
    'table-reconciler': '表',
    'contract-auditor': '合',
    'web-researcher': '研',
    'doc-publisher': '文',
    'intranet-mail': '邮',
  };
  const pid = meta.presetId ? stripPtcSuffix(meta.presetId) : '';
  if (pid && presetMap[pid]) return presetMap[pid];
  const title = String(meta.title || '').trim();
  if (title.includes('项目审计')) return '审';
  if (title.includes('合同') && title.includes('审校')) return '合';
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
