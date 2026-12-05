---
name: skill-audio-minutes
description: "将会议录音说话人分离（diarized_json）对话稿自动清洗口头禅、合并连续发言、映射真实参会人姓名，并生成符合 GB/T 9704—2012 规范的会议纪要 JSON 结构或联动 build_docx.py 直出标准 .docx 纪要。"
---

# 语音对话稿清洗与国标会议纪要成稿技能（确定性脚本）

当用户上传会议录音（`.wav` / `.mp3` / `.m4a`）或提供说话人分离 JSON 对话稿要求整理逐字稿与正式会议纪要时，按以下两步确定性闭环执行：

## 1. 录音转说话人分离 JSON（若输入为音频）

优先调用平台开放网关双层语音分离端点：

```bash
dsh-open diarize "<会议录音路径>" --out /tmp/diarized.json
```

## 2. 清洗合并发言并联动生成 GB/T 9704 `.docx` 会议纪要

运行本技能内置 `format_minutes.py`，自动剔除冗余语气词、合并同一发言人连续片段、输出时间戳发言实录 Markdown，并生成 `skill-sgcc-word` 标准输入 JSON 或一步直出 `.docx`：

```bash
python3 ~/.dsh/skills/skill-audio-minutes/scripts/format_minutes.py \
  --input /tmp/diarized.json \
  --title "迎峰度冬通信保障专题协调会纪要" \
  --host "张主任" \
  --date "2026年12月4日" \
  --speaker-map '{"SPEAKER_00":"张主任","SPEAKER_01":"李工"}' \
  --decisions "建立重点变电站光缆双路由日检机制;12月15日前完成备品备件盘点" \
  --out-transcript "<资料库目录/会议发言实录.md>" \
  --out-docx "<资料库目录/专题协调会纪要.docx>"
```

## 3. 审慎核实原则

- 未确认真实姓名的 `SPEAKER_00` 等编号保留为「发言人 1 / 发言人 2」，严禁凭空猜测参会领导姓名或职务；
- 纪要中的议定事项与完成时限必须严格忠实于发言实录，零编造。
