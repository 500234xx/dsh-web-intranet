---
name: skill-excel-processor
description: "通用 Excel/CSV 表格批处理与数据分析确定性脚本：支持多表合并汇总（merge）、大表按列拆分（split）、数据清洗与分组统计汇总（analyze）以及新旧双表主键差异核对（diff），输出带样式与列宽的标准工作簿。"
---

# Excel 表格批处理与数据分析（确定性脚本）

## 与 Univer 的分工边界
- **日常单表读写、改单元格、公式编辑与可视化预览**：优先使用内置 `dsh-univer-office`（`office-xlsx` / `univer-sheet`）；
- **多文件批量合并、大表按列拆分、批量清洗去重/分组汇总统计、或新旧双表主键差异核对**：**禁止心算估算**，直接调用本技能确定性 Python 脚本：

```bash
EXCEL_CLI="$HOME/.dsh/skills/skill-excel-processor/scripts/excel_processor.py"

# 1. 多表合并汇总（支持传入多个文件或整个目录，--add-source 自动追加「来源文件」列）
python3 "$EXCEL_CLI" merge --inputs "<表1.xlsx>" "<表2.xlsx>" --out "<汇总总表.xlsx>" --add-source

# 2. 大表按指定列拆分为多个独立工作簿（如按「所属部门」拆成各部门明细表）
python3 "$EXCEL_CLI" split --input "<总表.xlsx>" --by "所属部门" --out-dir "<输出目录>"

# 3. 数据清洗、去重、异常公式体检与分组统计汇总
python3 "$EXCEL_CLI" analyze --input "<台账.xlsx>" --group-by "所属部门" --sum-cols "金额,数量" --dedup-keys "单据编号" --out "<统计分析结果.xlsx>"

# 4. 新旧两份台账按主键核对新增、减少、字段变动与数值差额（输出 5 张高亮差异工作表）
python3 "$EXCEL_CLI" diff --old "<旧表.xlsx>" --new "<新表.xlsx>" --key "项目编号" --out "<差异核对结果.xlsx>"
```

## 输出交付要求
1. 严格引用脚本输出的 JSON 统计指标（文件数、总行数、拆分份数、汇总合计、新增/删除/变动条数与公式异常数）；
2. 将生成的 `.xlsx` 成品保存在当前会话对应的个人资料库目录（如 `资料库 → 办公助手`），并提示用户点击文件卡片即可在右侧 Univer 直接可视化审阅编辑（严禁在回复中暴露容器底层绝对路径）。
