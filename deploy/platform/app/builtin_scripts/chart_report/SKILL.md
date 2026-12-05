---
name: skill-chart-report
description: "基于 matplotlib（自动探测 /opt/dsh-fonts 国网公文与微软雅黑/黑体中文字库，零方块乱码）生成 300 DPI 高清中文统计图 PNG（柱状图、分组对比图、折线趋势图、占比饼图），供直接嵌入 Word 报告或 16:9 汇报 PPT。"
---

# 高清中文统计图表生成技能（确定性脚本）

在编制经营分析报告、台账汇总或汇报 PPT 需要配套可视化图表时，调用本技能内置脚本直接输出 **300 DPI 无乱码国网青衡配色统计图 `.png`**：

## 1. 命令行调用

```bash
python3 ~/.dsh/skills/skill-chart-report/scripts/build_chart.py \
  --input /tmp/chart_spec.json \
  --output "<输出图片路径.png>" \
  --dpi 300
```

## 2. 图表配置 JSON 示例

```json
{
  "type": "bar",
  "title": "各单位月度重点任务按期完成率（%）",
  "x_label": "所属单位",
  "y_label": "完成率 (%)",
  "categories": ["检修分公司", "信通分公司", "市区供电", "江北供电", "万州供电"],
  "series": [
    {"name": "11月", "values": [95.2, 98.4, 94.0, 96.5, 93.8]},
    {"name": "12月", "values": [98.1, 99.6, 97.2, 98.0, 96.9]}
  ]
}
```

支持的 `type`：`bar`（单序列/多序列分组柱状图）、`hbar`（横向排名条形图）、`line`（趋势折线图）、`pie`（构成饼图）。
