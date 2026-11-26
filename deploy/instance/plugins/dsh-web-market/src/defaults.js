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
    description: '处理日常问答、材料整理、数据分析与综合办公协作。',
    starterPrompts: [
      '检索资料库里的最新制度文件并整理要点摘要',
      '帮我梳理一份跨部门项目周报框架',
    ],
    skills: [],
    mcps: ['platform'],
    playwright: false,
    source: 'system',
    order: 1,
  },
  {
    presetId: 'doc-writer',
    title: '公文拟稿专员',
    avatar: '文',
    avatarChar: '文',
    roleTitle: '综合行政 · 标准公文拟稿',
    description: '遵循 GB/T 9704 公文格式规范起草通知、请示、报告与纪要，可按需选用母版直出 .docx 成稿。',
    starterPrompts: [
      '起草一份关于开展季度网络安全专项检查的通知，输出 .docx 文档',
      '将我提供的会议要点整理为正式《专题工作会议纪要》.docx 文档',
    ],
    skills: ['office', 'office-docx'],
    mcps: ['platform'],
    playwright: false,
    source: 'catalog',
    order: 10,
  },
  {
    presetId: 'ppt-expert',
    title: '汇报 PPT 专家',
    avatar: '汇',
    avatarChar: '汇',
    roleTitle: '专项汇报 · 演示文稿出稿',
    description: '按结论先行结构拆解专题汇报大纲，可按需结合资料库母版生成 16:9 标准 .pptx 演示课件。',
    starterPrompts: [
      '提炼一份《季度重点工作进展与成效汇报》8 页 PPT 演示文稿',
      '基于资料库中的月度工作总结文档，提炼核心指标制作部门例会汇报 .pptx',
    ],
    skills: ['office', 'office-pptx'],
    mcps: ['platform'],
    playwright: false,
    source: 'catalog',
    order: 20,
  },
  {
    presetId: 'kb-advisor',
    title: '资料库问答顾问',
    avatar: '问',
    avatarChar: '问',
    roleTitle: '知识溯源 · 精准出处问答',
    description: '检索个人与团队资料空间，逐条标注原文段落出处，提供有据可查的制度与文档问答。',
    starterPrompts: [
      '检索资料库中关于公文行文格式与汇报材料编写的核心规范要求，并标注出处',
      '汇总我所在部门共享空间内的最新制度要点与注意事项',
    ],
    skills: [],
    mcps: ['platform'],
    playwright: false,
    source: 'catalog',
    order: 30,
  },
  {
    presetId: 'data-analyst',
    title: '数据分析与图表专家',
    avatar: '数',
    avatarChar: '数',
    roleTitle: '数据洞察 · 台账建模与图表',
    description: '清洗与透视表格台账，核验汇总公式并生成清晰的中文统计图表与分析简报。',
    starterPrompts: [
      '分析我上传的月度运行台账 .xlsx，生成各部门完成率对比图与汇总表',
      '帮我设计一份带自动汇总公式的项目预算执行跟踪表 .xlsx',
    ],
    skills: ['office', 'office-xlsx', 'skill-excel-ledger'],
    mcps: ['platform', 'mcp-office-toolkit'],
    playwright: false,
    source: 'catalog',
    order: 40,
  },
  {
    presetId: 'meeting-sec',
    title: '会议纪要与周报秘书',
    avatar: '会',
    avatarChar: '会',
    roleTitle: '会务综管 · 纪要与行动项提炼',
    description: '将会议记录与工作要点提炼为标准纪要、待办分工表及周期工作周报。',
    starterPrompts: [
      '将以下会议讨论速记整理为标准《专题会议纪要》.docx，并提取行动项清单表',
      '根据本周已完成事项与下周计划草稿，推算关键里程碑日期并生成部门周报',
    ],
    skills: ['office', 'office-docx', 'skill-meeting-minutes', 'skill-sgcc-gongwen'],
    mcps: ['platform', 'mcp-office-toolkit'],
    playwright: false,
    source: 'catalog',
    order: 50,
  },
];

export function resolveEmployeeChar(meta) {
  if (!meta) return '通';
  const presetMap = {
    standard: '通',
    'doc-writer': '文',
    'ppt-expert': '汇',
    'kb-advisor': '问',
    'data-analyst': '数',
    'meeting-sec': '会',
  };
  if (meta.presetId && presetMap[meta.presetId]) return presetMap[meta.presetId];
  const explicit = meta.avatarChar || (meta.preset && meta.preset.avatarChar) || meta.avatar;
  if (explicit && String(explicit).trim()) return String(explicit).trim().slice(0, 1);
  return String(meta.title || '专').trim().slice(0, 1) || '专';
}
