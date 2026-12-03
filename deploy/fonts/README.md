# 生产公文字库免重构建挂载目录（`/opt/dsh-fonts`）

本目录默认以只读方式挂载至 `doc-service`、员工工作台实例（`dsh-web-instance`）与全栈托管应用容器的 `/opt/dsh-fonts:ro`（亦可通过 `deploy/.env` 的 `DSH_EXTRA_FONTS_DIR=/data/fonts` 指向宿主机共享字库目录）。

- **开箱即用底座（无需放入商业字体即可正常排版）**：镜像内置开源中日韩四体（宋 / 仿宋 / 楷 / 黑）与等宽兼容西文字体（`Liberation` / `Carlito` / `Caladea`），并配置 `/etc/fonts/conf.d/65-sgcc-doc-aliases.conf` 自动承接 `方正小标宋简体`、`仿宋_GB2312`、`方正黑体_GBK`、`楷体_GB2312`、`Times New Roman` 等公文标准字体名，杜绝缺字方块与折行漂移。
- **零重构建增强（可选）**：若单位具备正版商业公文字体授权，将 `.ttf / .ttc / .otf / .woff2` 字库文件放入宿主机 `DSH_EXTRA_FONTS_DIR`（或本目录），容器启动自动执行 `fc-cache -f` 并向浏览器端 Univer 画布暴露同源 `@font-face`，无需重新构建任何 Docker 镜像（`*.ttf/*.ttc/*.otf/*.woff*` 已列入 `.gitignore`，不会误提交入仓）。
