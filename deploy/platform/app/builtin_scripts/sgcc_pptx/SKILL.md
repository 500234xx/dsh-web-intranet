---
name: skill-sgcc-pptx
description: "基于 python-pptx 的 16:9 国网青衡风格工作汇报 PPT (.pptx) 确定性生成器，支持封面、目录、指标卡、双栏要点、标准表格、插图分栏与总结页，并支持调 soffice 或公共 doc-service 导出缩略图执行版面溢出自检。"
---

# 国网青衡风格 16:9 汇报 PPT 生成器（确定性脚本）

当用户要求制作工作汇报、专题方案演示、周/月度经营复盘或项目评审 `.pptx` 时，使用本技能内置确定性脚本直接生成**原生可编辑的 16:9 宽屏 `.pptx`**（严禁将整页文字画成死图片塞入幻灯片）。

## 1. 标准执行流程

1. 先按 JSON 结构组织汇报大纲并写入 `/tmp/slides_spec.json`；
2. 执行 `build_pptx.py` 生成 `.pptx` 至个人资料库目标目录，并开启 `--check-render` 自动导出缩略图排查排版溢出或空页：

```bash
python3 ~/.dsh/skills/skill-sgcc-pptx/scripts/build_pptx.py \
  --input /tmp/slides_spec.json \
  --output "<资料库目标路径.pptx>" \
  --check-render /tmp/pptx_thumbs \
  --overwrite
```

## 2. 输入 JSON 结构契约

```json
{
  "title": "迎峰度冬保供与数字化支撑专题汇报",
  "subtitle": "信息通信分公司 · 2026年12月",
  "presenter": "数字化工作部",
  "slides": [
    {
      "layout": "agenda",
      "title": "汇报提纲",
      "items": ["总体运行态势与阶段进展", "重点隐患治理与保障举措", "下一步工作安排"]
    },
    {
      "layout": "kpi",
      "title": "核心运行与支撑指标",
      "metrics": [
        {"label": "核心系统可用率", "value": "99.98%", "note": "同比提升 0.03 个百分点"},
        {"label": "隐患闭环整改率", "value": "100%", "note": "累计完成 42 项专项排查"},
        {"label": "平均工单响应时长", "value": "14 分钟", "note": "较上月缩短 28%"}
      ],
      "summary": "各项核心运行指标保持平稳，关键通信通道零中断。"
    },
    {
      "layout": "two_column",
      "title": "问题导向与针对性举措",
      "left_title": "排查发现的具体短板",
      "left_bullets": ["部分变电站边缘接入点备电巡检台账更新滞后", "跨专业应急联动演练脚本覆盖场景不全"],
      "right_title": "已落地的整改措施",
      "right_bullets": ["建立双人复核台账机制并每日自动核验告警", "完成 3 类极端天气断链切换实操演练"]
    },
    {
      "layout": "table",
      "title": "重点任务推进台账",
      "headers": ["任务事项", "责任部门", "计划节点", "当前进度"],
      "rows": [
        ["主干光缆隐患复测", "运检中心", "12月15日", "已完成 92%"],
        ["灾备切换实战演练", "平台运行室", "12月20日", "按计划推进"]
      ]
    },
    {
      "layout": "bullets",
      "title": "下一步工作安排",
      "bullets": [
        "持续紧盯寒潮负荷高峰期主干网与桌面云运行负荷，实行每日零报告。",
        "12 月底前完成全部基层单位专项问题回头看复核与经验归档。"
      ]
    }
  ]
}
```

支持的 `layout` 类型：`agenda`（提纲目录）、`kpi`（3~4 项指标卡片）、`bullets`（结构化要点页）、`two_column`（左右对照双栏）、`table`（青衡表头数据表）、`image_split`（左文右图，`image_path` 嵌入统计图 PNG）、`summary`（总结致谢页）。

## 3. 质量门禁

- 每页正文要点控制在 3~5 条、单条不超过 65 字，避免文字堆砌溢出；
- 若需嵌入统计图表，先调用 `skill-chart-report` 生成 300 DPI 中文 PNG 图表，再通过 `image_split` 版式嵌入；
- 回复用户时统一说明文件已保存至对应资料库目录，严禁暴露容器底层路径。
