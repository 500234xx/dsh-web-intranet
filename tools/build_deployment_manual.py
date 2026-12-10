#!/usr/bin/env python3
"""从单一事实源 docs/deployment.md 同源生成《DSH平台部署与跨节点运维手册.docx》，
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
DEPLOY_DOCX = REPO / "docs" / "DSH平台部署与跨节点运维手册.docx"
DEFAULT_BUNDLE_DIR = REPO / "dist" / "渝电小信-部署与全套手册包"


def build_deployment_manual_docx() -> Path:
    """将 docs/deployment.md 同源渲染为《DSH平台部署与跨节点运维手册.docx》。"""
    return render_markdown_manual_docx(
        src_md=SRC_MD,
        out_docx=DEPLOY_DOCX,
        banner_text="STATE GRID QINGHENG  ·  CROSS-NODE CLUSTER DEPLOYMENT & ISC INTEGRATION",
        title_text="「渝电小信」跨节点集群部署与 ISC 接入手册",
        subtitle_text="5×16C/32G + 2TB 跨节点五子栈部署 · 高端口防火墙矩阵 · 重庆 ISC 两阶段上线 · A~F 配套服务接入",
        header_text="「渝电小信」人工智能平台底座 · 跨节点集群部署、ISC 接入与配套服务清单",
        footer_text="五子栈跨节点生产拓扑（31081~32499）  |  重庆 ISC 两阶段上线与平滑数据迁移",
        log_tag="deployment",
    )


def _write_readme_index(target_dir: Path, version: str) -> None:
    content = f"""# 「渝电小信」（dsh-web-intranet v{version}）部署与全套交付手册目录说明

本目录已按**部署上线顺序**归拢全部跨节点集群部署手册、运维脚本、员工/管理员操作说明书及业务扩展脚手架，开箱可直接发给现场运维、ISC 对接及业务研发团队使用。

## 目录结构与推荐阅读顺序

### `01-跨节点集群部署与ISC接入手册/`（运维 & ISC 对接团队必读）
1. `DSH平台部署与跨节点运维手册.docx` / `deployment.md`
   - `5 × 16C/32G + 2 TB` 纯跨节点五子栈生产拓扑、高端口（`31081 ~ 32499`）防火墙矩阵、节点 1~5 分步执行命令；
   - 重庆 `ISC_SSO` 两阶段上线步骤（第 1 天 `cas_direct` 零审批启用 → 正式 `oauth2` 备案参数表与 `isc_probe.py` 探测）；
   - `A ~ F` 进阶配套服务（`voice-desk` 语音、`vision` 模型/OCR、`TypeSafe Jev`、文生图、向量库与自定义 HTTP 接口/转 MCP）部署与接入清单，以及无损升级备份流程。
2. `离线镜像交付包部署说明.md`（来自 `deploy/offline/部署说明.md`）：离线镜像包裹与跨节点导入速查。
3. `内网Windows离线开发包说明.md`（来自 `deploy/devkit/内网开发.md`）：断网 Windows 开发调试包使用指南。

### `02-跨节点编排文件与现场探测运维工具/`（直接带去目标环境使用）
- `dsh-web-deploy-manifests-{version}.tar.gz`：包含全部 5 层子栈 `compose.yml`、`.env.example`、`dshctl.sh`、TLS 签发脚本与 26 表迁移工具，**零私密密钥、零本地 `.env`**，解压即可配合离线镜像包部署；
- `dshctl.sh` / `migration-tool.py` / `gen-intranet-cert.sh` / `.env.example`：跨节点控制、逻辑备份导出导入与一键签发内网根证书脚本；
- `isc_probe.py` / `sync_portal_org.py` / `import_org_roster.py` / `pypi-import.py`：ISC 现场探测、门户通讯录只读同步、花名册导入与 PyPI 离线批导工具。

### `03-平台操作与日常治理手册/`（培训员工与 `/ops` 管理员）
- `DSH平台操作手册.docx` / `manual.md`：平台功能全表与管理后台详细图文说明；
- `DSH平台快速上手与常见问答.docx` / `DSH平台快速上手与常见问答.md`：5 分钟极速上手卡与高频排障 10 问（与平台内置 `平台使用帮助` 技能同源）。

### `04-配套服务与业务场景扩展接入手册/`（给独立场景/外部系统研发团队）
- `DSH平台场景接入手册.docx` / `scenario-onboarding.md`：5 类扩展能力开发规范与十条安全合规红线；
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

    d1 = bundle_dir / "01-跨节点集群部署与ISC接入手册"
    d2 = bundle_dir / "02-跨节点编排文件与现场探测运维工具"
    d3 = bundle_dir / "03-平台操作与日常治理手册"
    d4 = bundle_dir / "04-配套服务与业务场景扩展接入手册"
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

    # 03: 操作与上手手册
    for src in (
        REPO / "docs" / "DSH平台操作手册.docx",
        REPO / "docs" / "manual.md",
        REPO / "docs" / "DSH平台快速上手与常见问答.docx",
        REPO / "docs" / "DSH平台快速上手与常见问答.md",
    ):
        if src.is_file():
            shutil.copy2(src, d3 / src.name)

    # 04: 场景接入与脚手架包
    for src in (
        REPO / "docs" / "DSH平台场景接入手册.docx",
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
    parser.add_argument("--docx-only", action="store_true", help="仅重建 docs/DSH平台部署与跨节点运维手册.docx")
    args = parser.parse_args(argv)

    build_deployment_manual_docx()
    if not args.docx_only:
        assemble_deployment_delivery_folder()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
