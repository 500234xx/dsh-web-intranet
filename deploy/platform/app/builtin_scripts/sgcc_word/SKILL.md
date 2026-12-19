---
name: skill-sgcc-word
description: 平台唯一国网材料写作、去 AI 味审校（含四层十二格质检与原文引文核查）及公文 Word 排版合稿全链路技能：覆盖重电/数智信通信息、工作汇报、方案计划、会议纪要、整改说明、请示通知、调研报告与发言逐字稿的反套话起草审校，支持多格式成品材料三维体检与确定性引文复核，并内置确定性脚本按单位公文模板（方正小标宋/仿宋/黑体/楷体_GBK、29磅固定行距、表头灰底四号单倍、附件规范与奇偶页码）执行新建 build、套模板清洗 clean 与多材料自然序合稿 merge。
metadata:
  version: "3.1.0"
---

# 国网公文写作、去 AI 味审校与排版合稿（唯一全链路引擎）

集「国网文风起草审读」「成品材料去 AI 味深度体检与引文核查」与「单位标准公文 Word 确定性排版/清洗/合稿」于一体。向领导汇报一项工作时，先把事情讲明白：为什么做、做了什么、怎样做、结果如何；审校成品材料时先查事实与工作推进再查表达；需要落盘 Word 时直接调用确定性脚本交付真实 `.docx`（严禁把 Markdown 改后缀充数）。

## 一、先判断任务模式与按需加载参考

技能目录位于 `~/.dsh/skills/skill-sgcc-word/`，按任务需要渐进读取对应参考文件（无需一次全读）：

| 任务场景 | 加载参考文件 |
| --- | --- |
| 重电信息、数智信通信息、简讯、经验交流、典型案例 | `references/writing-information.md` |
| 工作汇报、总结、方案、计划、纪要、整改、调研报告、请示通知、问题清单 | `references/writing-reports-plans.md` |
| 技术措施说明、产品比较、PPT/HTML 文案、一页汇报、逐字稿与发言稿 | `references/writing-technical-presentation.md` |
| 去 AI 味润色、压缩扩写、按领导意见修改、仅加批注、数据口径核对 | `references/writing-editing-evidence.md` |
| 成品材料深度去 AI 味打分（四层十二格）、任务承接核对与逐条引文核查 | `references/writing-audit-rubric.md` + `scripts/audit_quotes.py` |
| 查看正反对照成品范例 | `references/writing-examples.md` |
| 单位公文版式规范、JSON 输入契约与运行排障 | `references/format.md`、`references/input.md`、`references/runtime.md` |

## 二、写作与审读铁律（反套话、守事实、保用户选择）

1. **优先事实与主线**：每段尽量连通「具体问题 → 针对性动作 → 作用过程 → 已有结果或当前进度」。用真实对象、动作和数据撑起段落，不用「打造底座、形成闭环、全面赋能」替代工作。
2. **严守修改边界**：「在现有基础上加」只补指定内容；「只写问题」不加解决方案；「只加批注」不改正文；「保留原批注」不得删除或标已解决；用户否定或删掉的表述不自动补回。
3. **先内容后落盘**：编写较长报告或方案时，若用户未要求一步直出文件，可先交可审阅正文；用户明确要求生成 Word 或套模板排版时，直接执行下方确定性脚本交付真实 `.docx`。对已成稿 `.docx/.pptx/.xlsx/.pdf/.md` 做深度质检或去 AI 味时，按 `references/writing-audit-rubric.md` 执行四层十二格体检，并用 `scripts/audit_quotes.py verify` 核实全部原文引文后再交付报告。

## 三、确定性 Word 排版、清洗与合稿（三大命令入口）

1. **`build`（从 0 生成标准公文 `.docx`）**：将定稿写为 UTF-8 JSON 至 `/tmp/doc_content.json`（不落入用户资料库目录；结构见 `references/input.md` 与 `templates/example.json`，支持 1–4 级标题、段落、带表题表格、`attachments` 附件说明与 `attachment_doc` 另页附件正文）：
   ```bash
   python3 ~/.dsh/skills/skill-sgcc-word/scripts/build_docx.py build \
     --input "/tmp/doc_content.json" \
     --output "/home/dsh/工作空间/<材料名>.docx"
   ```
2. **`clean`（已有 `.docx` / `.md` / `.txt` 一键套单位公文模板清洗，仅排版不改原文数字、单位、日期与结论）**：
   ```bash
   python3 ~/.dsh/skills/skill-sgcc-word/scripts/build_docx.py clean \
     --input "/home/dsh/工作空间/待排版稿.docx" \
     --output "/home/dsh/工作空间/待排版稿-国网公文版.docx"
   ```
3. **`merge`（多份材料或目录自然数序合并为带目录标准汇编 `.docx`）**：
   ```bash
   python3 ~/.dsh/skills/skill-sgcc-word/scripts/build_docx.py merge \
     "/home/dsh/工作空间/各部门报送材料" \
     --title "重点工作推进材料汇编" --toc --page-break \
     -o "/home/dsh/工作空间/重点工作推进材料汇编.docx"
   ```

## 四、单位公文版式要点与交付核查

- **页面**：A4；上 3.7 cm、下 3.5 cm、左 2.8 cm、右 2.6 cm；页眉 1.5 cm、页脚 2.5 cm；22 行 × 28 字网格。
- **字族与行距**：标题二号 `方正小标宋_GBK`（居中不加粗、28 磅行距、后空 1 行）；正文与三/四级标题三号 `方正仿宋_GBK`（不加粗、固定行距 29 磅、首行缩进 2 字符）；一级标题三号 `方正黑体_GBK`、二级标题三号 `方正楷体_GBK`。
- **表格、附件与页码**：表题 `表X XXX` 三号居中；表内四号 `方正仿宋_GBK` 单倍行距、`#D7D7D7` 灰底加粗跨页重复表头、黑色单细线边框；正文末尾 `附件：1.XXX` 悬挂对齐、另页顶格三号黑体 `附件：` + 二号小标宋标题；页码四号 `宋体` `— 1 —` 奇右偶左。
- **边界与交付**：已有复杂批注/修订/红头套打模板直接在原文件副本修改；交付前可执行 `build_docx.py doctor` 自检，回复时仅告知资料库相对路径，不暴露容器内部路径或脚本日志。
