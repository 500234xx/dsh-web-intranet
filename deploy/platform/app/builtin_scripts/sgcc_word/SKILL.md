---
name: skill-sgcc-word
description: 平台唯一国网公文排版、清洗与合稿引擎（严格执行单位公文模板规范：方正小标宋/仿宋/黑体/楷体_GBK、上3.7/下3.5/左2.8/右2.6cm、页眉1.5cm、页脚2.5cm、29磅固定行距、表头灰底四号单倍行距与附件规范）；凡新建标准公文 Word、已有 Word 套模板清洗或多部门材料合稿成册时统一使用本技能。
metadata:
  version: "2.0.0"
---

# 国网公文排版、清洗与合稿引擎

平台唯一公文与规范 Word 输出工具，直接交付可编辑 `.docx`（禁止只回复排版要求或把 Markdown 改后缀充数）。

## 三大能力入口（全部纯离线运行于 `~/.dsh/skills/skill-sgcc-word/`）

1. **`build`（从 0 生成标准公文 Word）**：
   - 将定稿写为 UTF-8 JSON 至 `/tmp/doc_content.json`（不落入用户资料库目录；结构见 `references/input.md` 与 `templates/example.json`，支持 `heading` 1–4 级、`paragraph`、`table` 含 `caption` 表题、`attachments` 附件说明、`attachment_doc` 另页附件正文）：
   ```bash
   python3 ~/.dsh/skills/skill-sgcc-word/scripts/build_docx.py build \
     --input "/tmp/doc_content.json" \
     --output "/home/dsh/工作空间/<材料名>.docx"
   ```
2. **`clean`（已有 `.docx` / `.md` / `.txt` 一键套本单位公文模板清洗）**：
   - 完整保留原文字与表格，按单位公文模板重设页边距、页眉页脚、方正 `_GBK` 字族、四级层次标题、表题与灰底四号单倍表头、附件悬挂对齐与奇偶页码：
   ```bash
   python3 ~/.dsh/skills/skill-sgcc-word/scripts/build_docx.py clean \
     --input "/home/dsh/工作空间/待排版稿.docx" \
     --output "/home/dsh/工作空间/待排版稿-国网公文版.docx"
   ```
3. **`merge`（多份材料或整个目录自然序合并为带目录的标准公文汇编 `.docx`）**：
   - 支持 `.docx` / `.md` / `.txt` 与目录自然数序排序（`2` 在 `10` 前）、自动目录页（`--toc`）、每份另起一页（`--page-break`）、标题自动降级与单份异常跳过不中断：
   ```bash
   python3 ~/.dsh/skills/skill-sgcc-word/scripts/build_docx.py merge \
     "/home/dsh/工作空间/各部门报送材料" \
     --title "重点工作推进材料汇编" --toc --page-break \
     -o "/home/dsh/工作空间/重点工作推进材料汇编.docx"
   ```

## 核心规范摘要（详见 `references/format.md`）

- **页面**：A4；上 3.7 cm、下 3.5 cm、左 2.8 cm、右 2.6 cm；页眉 1.5 cm、页脚 2.5 cm；22 行 × 28 字网格。
- **字体与行距**：标题二号 `方正小标宋_GBK`（居中不加粗、28 磅行距、后空 1 行）；正文与三/四级标题三号 `方正仿宋_GBK`（**不加粗**、固定行距 **29 磅**、首行缩进 2 字符）；一级标题三号 `方正黑体_GBK`、二级标题三号 `方正楷体_GBK`。
- **表题与表格**：表题 `表X XXX` 三号居中；表内四号 `方正仿宋_GBK`、**单倍行距**、黑色单细线边框、表头 `#D7D7D7` 灰底加粗居中且跨页重复。
- **附件与页码**：正文末尾 `附件：1.XXX` / `2.XXX` 悬挂对齐；另页附件顶格三号 `方正黑体_GBK` `附件：` + 二号小标宋标题；页码四号 `宋体` `— 1 —` 奇右偶左。

## 边界与交付检查

- 仅做排版时不擅自缩写或改动数字、单位、日期与结论；需写作或润色时先遵循 `skill-sgcc-writing`，成稿后可配合 `dsh-kill-ai-slop` 做去 AI 味与三维逻辑质检。
- 用户已有包含复杂批注/修订/图文混排的现成单位红头模板时，在原文件副本上直接修改，不经 JSON 重建；普通定稿落盘后用户可在资料库点开由 Univer 预览微调。
- 交付前执行 `python3 ~/.dsh/skills/skill-sgcc-word/scripts/build_docx.py doctor` 复核环境，回复时仅告知资料库相对路径，不暴露容器内部路径或脚本日志。
