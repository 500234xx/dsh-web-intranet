#!/usr/bin/env python3
"""从单一事实源 docs/deployment.md 同源生成《渝电小信-部署升级与跨节点运维手册.docx》，
并整理输出一站式可打包分发的《dist/渝电小信-部署与全套手册包/》及同名 .zip 归档。
"""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys
import zipfile

REPO = Path(__file__).resolve().parents[1]
TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from build_scenario_onboarding import (  # noqa: E402
    _make_admission_review_workbook_bytes,
    render_markdown_manual_docx,
)
from release import build_deploy_manifests_bundle, read_repo_versions  # noqa: E402

SRC_MD = REPO / "docs" / "deployment.md"
DEPLOY_DOCX = REPO / "docs" / "渝电小信-部署升级与跨节点运维手册.docx"
DEFAULT_BUNDLE_DIR = REPO / "dist" / "渝电小信-部署与全套手册包"


def build_deployment_manual_docx() -> Path:
    """将 docs/deployment.md 同源渲染为《渝电小信-部署升级与跨节点运维手册.docx》。"""
    return render_markdown_manual_docx(
        src_md=SRC_MD,
        out_docx=DEPLOY_DOCX,
        banner_text="STATE GRID QINGHENG  ·  CROSS-NODE CLUSTER DEPLOYMENT & UPGRADE MANUAL",
        title_text="「渝电小信」部署、升级与跨节点运维手册",
        subtitle_text="5 节点五子栈部署 · 28xxx/31xxx 端口矩阵 · v1.1.1→v1.2.9 无损升级 · 弹性冻结池 0-Swap 调参",
        header_text="「渝电小信」人工智能平台底座 · 部署、升级与跨节点集群运维手册",
        footer_text="五子栈跨节点生产拓扑  |  无损升级、弹性冻结池与平滑数据迁移",
        log_tag="deployment",
    )


def _write_readme_index(target_dir: Path, version: str) -> None:
    content = f"""# 「渝电小信」（dsh-web-intranet v{version}）部署与全套交付手册目录说明

本目录已按**部署上线顺序**归拢全部跨节点集群部署手册、运维脚本、员工/管理员操作说明书及业务扩展脚手架，开箱可直接发给现场运维、ISC 对接及业务研发团队使用。

## 目录结构与推荐阅读顺序

### `01-跨节点集群部署与无损升级手册/`（运维 & ISC 对接团队必读）
1. `渝电小信-部署升级与跨节点运维手册.docx` / `deployment.md`
   - `5 × 16C/32G + 2 TB` 纯跨节点五子栈生产拓扑、高端口防火墙矩阵、节点 1~5 分步执行命令；
   - `v1.1.1 → v1.2.9+` 存量集群无损滚动升级、弹性容器冻结池 0-Swap 调参与跨节点附件持久化；
   - 重庆 `ISC_SSO` 两阶段上线步骤与 `A ~ F` 进阶配套服务接入清单。
2. `离线镜像交付包部署说明.md`（来自 `deploy/offline/部署说明.md`）：离线镜像包裹与跨节点导入速查。
3. `内网Windows离线开发包说明.md`（来自 `deploy/devkit/内网开发.md`）：断网 Windows 开发调试包使用指南。

### `02-跨节点编排文件与现场探测运维工具/`（直接带去目标环境使用）
- `dsh-web-deploy-manifests-{version}.tar.gz`：包含全部 5 层子栈 `compose.yml`、`.env.example`、`dshctl.sh`、TLS 签发脚本与迁移工具，**零私密密钥、零本地 `.env`**，解压即可配合离线镜像包部署；
- `dshctl.sh` / `migration-tool.py` / `gen-intranet-cert.sh` / `.env.example`：跨节点控制、逻辑备份导出导入与一键签发内网根证书脚本；
- `isc_probe.py` / `sync_portal_org.py` / `import_org_roster.py` / `pypi-import.py`：ISC 现场探测、门户通讯录只读同步、花名册导入与 PyPI 离线批导工具。

### `03-普通员工与管理员分角色手册/`（培训一线员工与 `/ops` 运营管理员）
- `渝电小信-普通员工办公使用手册.docx` / `user-manual.md`：面向全体员工的日常通用办公指南（对话、资料库、公司知识库与个人多令牌、Univer 协同、PPT/会议纪要/文档批处理、受控手登、个人工坊与 FAQ 10 问）；
- `渝电小信-运营管理员治理手册.docx` / `admin-manual.md`：面向平台管理员的 `/ops` 七大面板治理全流程（冻结池监控、人员与 Excel 授权、模型与知识底座多令牌托管、能力审批与真下架、联网白名单与只读轨迹审计）。

### `04-业务场景开发与迁入手册/`（给独立场景研发与业务迁入团队）
- `渝电小信-业务场景开发与迁入手册.docx` / `scenario-onboarding.md`：按 4 类场景分类选型（附财务 8 Python + 4 RPA、i6000 3 技能 + Grafana MCP + 离线 HTML、审计/督办 `.tgz` 真实迁入范例）、5 类开放标准规范与十条安全合规红线；
- `场景接入安全合规准入评审表.xlsx`：扩展接入前必填自检与审批评审单；
- `渝电小信底座扩展开发手册与脚手架包.zip`：标准 `.zip/.md` 技能、三模式 MCP、原生 `.tgz` 插件与全栈业务应用脚手架成品包（附 `ui-lint.mjs` 与 `tokens.css`）。
"""
    (target_dir / "00-目录说明与上线执行顺序.md").write_text(content, encoding="utf-8")


def assemble_deployment_delivery_folder(target_dir: Path | None = None) -> tuple[Path, Path]:
    """整理生成《渝电小信-部署与全套手册包/》文件夹及同名 .zip 压缩包。"""
    bundle_dir = target_dir or DEFAULT_BUNDLE_DIR
    zip_path = bundle_dir.with_suffix(".zip")
    version = read_repo_versions(REPO).get("pyproject", "1.0.0")

    if bundle_dir.exists():
        shutil.rmtree(bundle_dir)
    bundle_dir.mkdir(parents=True, exist_ok=True)

    d1 = bundle_dir / "01-跨节点集群部署与无损升级手册"
    d2 = bundle_dir / "02-跨节点编排文件与现场探测运维工具"
    d3 = bundle_dir / "03-普通员工与管理员分角色手册"
    d4 = bundle_dir / "04-业务场景开发与迁入手册"
    for sub in (d1, d2, d3, d4):
        sub.mkdir(parents=True, exist_ok=True)

    _write_readme_index(bundle_dir, version)

    # 01: 部署与 ISC 手册
    for src, dst_name in (
        (DEPLOY_DOCX, DEPLOY_DOCX.name),
        (REPO / "docs" / "deployment.md", "deployment.md"),
        (REPO / "deploy" / "offline" / "部署说明.md", "离线镜像交付包部署说明.md"),
        (REPO / "deploy" / "devkit" / "内网开发.md", "内网Windows离线开发包说明.md"),
    ):
        if src.is_file():
            shutil.copy2(src, d1 / dst_name)

    # 02: 跨节点编排模板与运维/探测工具
    build_deploy_manifests_bundle(REPO, version, d2)
    for src in (
        REPO / "deploy" / ".env.example",
        REPO / "deploy" / "dshctl.sh",
        REPO / "deploy" / "migration-tool.py",
        REPO / "deploy" / "snapshot-tool.py",
        REPO / "deploy" / "tls" / "gen-intranet-cert.sh",
        REPO / "tools" / "isc_probe.py",
        REPO / "tools" / "sync_portal_org.py",
        REPO / "tools" / "import_org_roster.py",
        REPO / "tools" / "pypi-import.py",
    ):
        if src.is_file():
            shutil.copy2(src, d2 / src.name)

    # 03: 普通员工与管理员分角色手册
    for src in (
        REPO / "docs" / "渝电小信-普通员工办公使用手册.docx",
        REPO / "docs" / "user-manual.md",
        REPO / "docs" / "渝电小信-运营管理员治理手册.docx",
        REPO / "docs" / "admin-manual.md",
    ):
        if src.is_file():
            shutil.copy2(src, d3 / src.name)

    # 04: 业务场景开发与迁入手册及脚手架包
    for src in (
        REPO / "docs" / "渝电小信-业务场景开发与迁入手册.docx",
        REPO / "docs" / "scenario-onboarding.md",
        REPO / "docs" / "渝电小信底座扩展开发手册与脚手架包.zip",
    ):
        if src.is_file():
            shutil.copy2(src, d4 / src.name)
    (d4 / "场景接入安全合规准入评审表.xlsx").write_bytes(_make_admission_review_workbook_bytes())

    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_p in sorted(bundle_dir.rglob("*")):
            if file_p.is_file():
                arc = f"{bundle_dir.name}/{file_p.relative_to(bundle_dir).as_posix()}"
                zf.write(file_p, arcname=arc)

    print(
        f"[deployment] Assembled {bundle_dir.relative_to(REPO)} and {zip_path.relative_to(REPO)} "
        f"({zip_path.stat().st_size / 1024:.1f} KB)"
    )
    return bundle_dir, zip_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成部署 Word 手册并整理一站式部署手册文件夹")
    parser.add_argument("--docx-only", action="store_true", help="仅重建 docs/渝电小信-部署升级与跨节点运维手册.docx")
    args = parser.parse_args(argv)

    build_deployment_manual_docx()
    if not args.docx_only:
        assemble_deployment_delivery_folder()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
