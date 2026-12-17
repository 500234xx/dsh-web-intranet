# 输入 JSON 与子命令参数说明

## 一、`build` 输入 JSON 结构

顶层必须包含 `title`（非空字符串）和 `blocks`（非空数组）。未知字段会直接报错（Fail-Loud）。

```json
{
  "title": "关于规范公文与工作材料排版输出的通知",
  "blocks": [
    {"type": "paragraph", "text": "正文保持原文，自动首行缩进两字符、固定行距29磅。"},
    {"type": "heading", "level": 1, "text": "一、工作安排"},
    {"type": "heading", "level": 2, "text": "（一）核对内容"},
    {"type": "heading", "level": 3, "text": "1. 三级标题不加粗"},
    {"type": "heading", "level": 4, "text": "（1）四级标题不加粗"},
    {"type": "paragraph", "runs": [{"text": "重点：", "bold": true}, {"text": "核对数值与单位。"}]},
    {"type": "table", "caption": "表1 核对清单", "headers": ["序号", "事项", "要求"], "rows": [["1", "数据", "保持原值"]], "widths": [1, 2, 3]},
    {"type": "attachments", "items": ["核对明细表", "口径说明"]},
    {"type": "attachment_doc", "label": "附件：", "title": "核对明细表", "blocks": [
      {"type": "paragraph", "text": "附件正文内容。"}
    ]}
  ]
}
```

- `paragraph`：使用 `text` 或 `runs`（二选一）；可选 `align`（`left`/`center`/`right`/`justify`）、`indent`（默认 `2`）、`left_chars`（默认 `0`）。落款与日期用 `align: "right", indent: 0`。
- `heading`：`level` 为 `1–4`，文本中保留原序号（`一、` / `（一）` / `1.` / `（1）`），三/四级均不加粗。
- `table`：可选 `caption`（`表X XXX`）、`widths`（列宽比例）、`col_aligns`（各列对齐数组）；表头默认 `#D7D7D7` 灰底四号加粗居中单倍行距且跨页重复，数据行四号方正仿宋_GBK 单倍行距。
- `attachments`：`items` 为附件名称数组（自动在正文后空 1 行并实现 `附件：1.XXX` 与 `2.XXX` 悬挂对齐）；可选 `blank_before: false`。
- `attachment_doc`：另起一页（默认 `page_break: true`），顶格三号 `方正黑体_GBK` `label`（默认 `附件：`）+ 居中二号 `方正小标宋_GBK` `title` + 空 1 行 + 嵌套 `blocks`。
- `page_break`：显式分页符。

## 二、`clean` 与 `merge` 子命令

- `clean --input <file.docx|.md|.txt> --output <out.docx> [--layout ...] [--overwrite]`：保留原段落与表格顺序，自动识别标题、一至四级层次、表题与表格、附件说明与另页附件并按单位公文模板重排。
- `merge <文件或目录...> -o <out.docx> [--title "总标题"] [--toc|--no-toc] [--page-break] [--title-from filename|first-line|front-matter] [--strip-title] [--sort name|mtime] [--dry-run] [--overwrite]`：自然数序合并多份材料并输出完全符合单位公文模板的汇编 `.docx`（标准输出固定返回结构化 JSON 摘要）。

## 三、`--layout` 局部覆盖

`--layout layout.json` 接收 `templates/layout.json` 的任意字段子集（如替换字体或微调 `table_header_bg`），仅覆盖指定字段。
