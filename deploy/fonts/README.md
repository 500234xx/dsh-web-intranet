# 渝电小信 · 国网公文与标准办公字库目录（`/opt/dsh-fonts`）

本目录随 `doc-service` 与用户工作台实例只读挂载至 `/opt/dsh-fonts:ro`，配合 `65-sgcc-doc-aliases.conf` 实现 **49 款真实办公字库置顶 + 开源等宽回退** 的公文与报表零失真渲染（涵盖 `.docx` / `.pptx` / `.xlsx` / `.ofd` / `.pdf` 及 `matplotlib` 统计图）：

1. **红头与公文核心四体（GB/T 9704）**：
   - 红头大字：`FZCCHK.ttf`（`方正超粗黑_GBK` / `FZChaoCuHei-M10`）
   - 标题二号小标宋：`FZXBSJW.ttf`（`FZXiaoBiaoSong-B05S` / `方正小标宋简体`）、`FZXBSK.ttf`（`方正小标宋_GBK`）
   - 一级标题三号黑体：`FZHTK.ttf`（`方正黑体_GBK`）、`simhei.ttf`（`SimHei` / `黑体`）
   - 二级标题三号楷体：`FZKTK.ttf`（`方正楷体_GBK`）、`simkai.ttf`（`KaiTi` / `楷体`）、`STKAITI.ttf`
   - 正文三号仿宋：`仿宋_GB2312.ttf`（`FangSong_GB2312`）、`FZFSK.ttf`（`方正仿宋_GBK`）、`simfang.ttf`、`STFANGSO.ttf`
2. **常用中文与西文办公字族**：
   - 宋体/书宋/中宋：`FZSSK.ttf`、`simsun.ttc`、`simsunb.ttf`、`SimsunExtG.ttf`、`STSONG.ttf`、`STZHONGS.ttf`
   - 现代无衬线与展示字体：`msyh*.ttc`（微软雅黑）、`Deng*.ttf`（等线）、`FZLSK.ttf`、`FZSTK.ttf`、`FZWBK.ttf`、`FZYTK.ttf`、`SIMLI.ttf`、`SIMYOU.ttf`、`STXIHEI.ttf`、`STXINGKA.ttf`、`STXINWEI.ttf`
   - 西文与数字等宽兼容：`times*.ttf`（Times New Roman）、`arial*.ttf`、`calibri*.ttf`、`cambria*.ttc/ttf`、`consola.ttf`、`cour.ttf`

如需在宿主机指定外部字库目录覆盖挂载，可在 `deploy/.env` 中配置 `DSH_EXTRA_FONTS_DIR=/path/to/fonts`，无需重新构建容器镜像。
