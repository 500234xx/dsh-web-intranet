---
name: skill-multimodal-studio
description: "指导智能体通过平台统一开放能力网关（dsh-open CLI 或 /api/open/v1/*）协同编排版面 OCR、语音转写 ASR、说话人分离 Diarize、语音合成 TTS、图像生成 Image 与 System-One 快速决策 Decide。"
---

# 多模态与快速决策协同编排指南（`dsh-open` 底座网关）

「渝电小信」将扫描件 OCR、会议录音转写、说话人分离、播报语音合成、配图生成与毫秒级结构化判断统一收敛在平台开放能力网关（容器内免密本机入口 `${DSH_OPEN_API_URL:-http://127.0.0.1:18935/api/open/v1}`，内置命令行 `dsh-open`）。

## 1. 标准 `dsh-open` 子命令速查

```bash
# 1) 扫描件 / 票据 / 印章图片版面高精度 OCR
dsh-open ocr "<图片或扫描PDF页.png>" --out /tmp/ocr_result.json

# 2) 语音转文字（标准 ASR）
dsh-open asr "<音频文件.wav>" --out /tmp/asr_text.json

# 3) 多人会议录音说话人分离转写（输出带时间戳与说话人编号的 diarized_json）
dsh-open diarize "<会议录音.mp3>" --out /tmp/diarized.json

# 4) 简报与培训旁白语音合成（流式输出音频文件）
dsh-open tts --text "各位同事，现播报今日迎峰度冬保供运行简报。" --out "<资料库目录/运行简报播报.mp3>"

# 5) 宣传海报与汇报插图生成（文生图 / 传入 --input 启用图生图编辑）
dsh-open image --prompt "清爽扁平工程风信息安全宣传插画，国网青绿主色调，无文字水印" --width 1024 --height 1024 --out "<资料库目录/宣传配图.png>"
dsh-open image --input "<原图.jpg>" --prompt "把图里的背景替换为现代电网调度大厅，保持主体不变" --width 1024 --height 1024 --out "<资料库目录/改图成品.png>"

# 6) System-One 毫秒级分类、打分与路由判断（Jev 同构契约）
dsh-open decide --state '{"ticket":"主变冷却器风扇异响告警"}' \
  --questions '{"urgency":{"type":"choice","instructions":"判断缺陷紧急等级","choices":["危急","严重","一般"]}}'
```

## 2. 跨模态组合编排范式

1. **国标 `.ofd` / 扫描件公文研读**：先调公共文档服务命令行 `dsh-open convert "<文件.ofd>" --to pdf` 或 `--to png_pages` 将 `.ofd` 转为带透明文本层的 PDF 或高清含章 PNG；若原件为纯图像扫描件无文字层，再对 PNG 页调用 `dsh-open ocr` 提取全文。
2. **录音纪要成稿**：常规会议录音转写与纪要导出可直接引导用户从左侧「工具箱 › → 会议纪要」进入独立工作台（支持星标钉选至左侧栏）；在对话内处理音频文件时，先调 `dsh-open diarize` 获得分段说话人 JSON，再结合 `skill-sgcc-word` 输出标准 `.docx` 纪要。
3. **Fail-Loud 诚实降级原则**：当某项外部多模态算力节点池尚未由管理员在 `/ops` 配置上游地址（网关返回 `503 service_unconfigured`）时，如实告知用户「当前平台管理员尚未在运营管理台接入该项算力节点」，严禁伪造识别文本、假音频或假图片。
