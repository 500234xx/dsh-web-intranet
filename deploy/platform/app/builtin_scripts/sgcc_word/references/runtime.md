# 运行环境与字体说明

1. 容器已离线预装 `python3` 与 `python-docx`，并在 `/opt/dsh-fonts` 完整预装单位授权方正 `_GBK` 全套真字库（`FZXBSK.ttf` 方正小标宋_GBK、`FZFSK.ttf` 方正仿宋_GBK、`FZHTK.ttf` 方正黑体_GBK、`FZKTK.ttf` 方正楷体_GBK、`simsun.ttc` 宋体）及 Fontconfig 别名映射，可零联网离线生成并高保真渲染。
2. 如需排查字体环境，可运行：
   ```bash
   python3 ~/.dsh/skills/skill-sgcc-word/scripts/build_docx.py doctor
   ```
3. 如特定业务单位要求微调字体或边距，可通过 `--layout /tmp/custom_layout.json` 覆盖对应字段，严禁静默降级为非公文字体。
