# 输入 JSON

顶层必须有 `title`（非空字符串）和 `blocks`（非空数组）。仅使用下面的字段；未知字段报错，避免内容被悄悄忽略。

```json
{
  "title": "关于材料规范输出的工作说明",
  "blocks": [
    {"type": "paragraph", "text": "正文保持原文。"},
    {"type": "heading", "level": 1, "text": "一、工作安排"},
    {"type": "heading", "level": 2, "text": "（一）核对内容"},
    {"type": "paragraph", "runs": [{"text": "重点：", "bold": true}, {"text": "核对数值与单位。"}]},
    {"type": "table", "headers": ["事项", "要求"], "rows": [["数据", "保持原值"]], "widths": [1, 2]},
    {"type": "page_break"},
    {"type": "heading", "level": 1, "text": "附件 排版检查表"}
  ]
}
```

`paragraph` 可用 `text` 或 `runs`，二者只选其一；每个 run 支持 `text` 和布尔 `bold`。`align` 可为 `left`、`center`、`right`、`justify`，`indent` 为首行缩进字数（默认 2）。落款可用右对齐、`indent: 0`，具体位置依单位模板处理；脚本不自动补日期或单位。

`heading` 的 `level` 为 1–4，正文里保留原序号。`table` 每行列数与 `headers` 一致；单元格为字符串，换行用 `\n`。`widths` 是可选的各列正数比例，列宽总和自动适配版心；表格过宽时先重排列，不把所有字缩到难以辨认。

特殊日期、百分数、千分位、编号、计量单位均按字符串原样传递。`page_break` 仅用于确有必要的另页内容。

## 调整参数

`--layout layout.json` 接收 `templates/layout.json` 的任意字段子集，仅覆盖所列项；所有尺寸明确使用 mm 或 pt。示例：单位要求标题用已安装的另一小标宋，只设置 `{"title_font": "单位指定字体名"}`。不要用参数覆盖伪装已保留复杂模板。
