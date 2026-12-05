"""E2E 共享会话级栈夹具。

将 `stack` 放在 conftest.py 中确保同一 pytest 会话无论跑单个测试文件、
e2e-smoke（3 文件）还是 e2e-full（全目录）都**仅执行一次** `compose up`
（避免在各测试模块重复 `from test_a1_stack import stack` 导致 pytest 按模块
重复执行建栈与重建）。

当外部（如 CI 的 `docker/bake-action` 带 GHA 缓存构建步骤）已预先完成镜像构建时，
设置 `DSH_E2E_SKIP_BUILD=1` 即可跳过夹具内重复的 `compose build`。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

_E2E_DIR = str(Path(__file__).resolve().parent)
if _E2E_DIR not in sys.path:
    sys.path.insert(0, _E2E_DIR)

from test_a1_stack import (  # noqa: E402
    ADMIN,
    ADMIN_PW,
    DEPLOY,
    ORIGIN,
    compose,
    docker,
    wait_http,
)


@pytest.fixture(scope="session", autouse=True)
def stack():
    env = DEPLOY / ".env"
    # 测试编排要往 .env 写测试配置；先存住开发用的，收尾还原，
    # 不然跑完 e2e 开发栈会被测试配置顶掉
    saved_env = env.read_bytes() if env.exists() else None
    # setup 段任何一步失败都要还原 .env——之前 yield 前崩溃把开发 .env
    # 留在了测试配置上，污染了整栈
    vols_before: set[str] = set()
    try:
        env.write_text(
            "DSH_PUBLIC_ORIGIN=http://127.0.0.1:8000\n"
            "DSH_PUBLIC_PORT=8000\n"
            f"DSH_ADMIN_USER={ADMIN}\nDSH_ADMIN_PASSWORD={ADMIN_PW}\n"
            "DSH_INSTANCE_IMAGE=dsh-web-instance:0.2.2-rc.2\n"
            # 故意用非默认值：测试断言绑这些值，证明上限真从部署配置传入
            "DSH_INSTANCE_CPU_LIMIT=1.5\nDSH_INSTANCE_MEM_LIMIT=3g\n"
            # CI 冷机上实例应用就绪远慢于真机（A9 实测 20 并发 180s 够用），
            # 给测试栈放大等待预算；hub 与测试两侧同源
            "DSH_SPAWN_HTTP_TIMEOUT=600\n"
            # 运行配置随部署定死（配置中心机制退役）：公开配置断言绑定它
            "DSH_PRODUCT_NAME=测试品牌\n"
            "DSH_LLM_GATEWAY_URL=http://model-gateway:4000/v1\n"
            "DSH_PLATFORM_API_TOKEN=e2e-platform-token\n"
            "DSH_PLATFORM_SECRET=e2e-platform-secret\n"
            "DSH_PLATFORM_DB_PASSWORD=e2e-platform-db\n"
            "MARKET_BOT_PASSWORD=e2e-market-bot-pw\n"
            "LITELLM_MASTER_KEY=sk-e2e-master\n"
            # 含 @ : / % 的密码：转义若坏，网关连不上 DB、整条栈起不来——顺带覆盖
            "LITELLM_DB_PASSWORD=e2e-p@ss:w/rd%\n"
            "LLM_UPSTREAM_BASE_URL=http://mock-llm:8080/v1\n"
            "LLM_UPSTREAM_API_KEY=fake-upstream-key-for-tests\n"
            'LLM_MODELS=[{"id":"intranet-chat","name":"内网对话模型",'
            '"upstream":"fake-chat","contextWindow":200000}]\n'
            'DSH_MODEL_TIERS=[{"id":"dsh-default","name":"渝电光明",'
            '"default":"intranet-chat","contextWindow":200000}]\n'
            "DSH_DEFAULT_MODEL=dsh-default\n"
        )
        # CI 已通过 Buildx + GHA 缓存预构建全部镜像时（DSH_E2E_SKIP_BUILD=1）跳过重复 build；
        # 本机直接跑 pytest tests/e2e 时照常执行 compose --profile dev-mock build。
        if os.environ.get("DSH_E2E_SKIP_BUILD", "").strip() != "1":
            compose("--profile", "dev-mock", "build")
        # verdaccio/mock-isc 必须在册：实例放行名单解析它们，缺了
        # 实例启动就死在 getent（本地开发栈曾长期续命掩盖此断点）
        compose(
            "up",
            "-d",
            "hub",
            "model-gateway",
            "litellm-db",
            "mock-llm",
            "platform",
            "platform-db",
            "verdaccio",
            "mock-isc",
        )
        wait_http(f"{ORIGIN}/hub/login", timeout=180)
        # 平台也要就绪：迁移+uvicorn 起慢，未就绪时代理回 502/503 而非 401
        wait_http(f"{ORIGIN}/services/platform/healthz", timeout=180)
        # 同步镜像内置离线插件与 @dsh-web/ui 到 verdaccio（与生产 install.sh / dshctl.sh up all 保持一致），
        # 避免实例启动时 fulfill-plugins.sh 连打空 verdaccio 404 且让 /api/admin/catalog 发布闭环可测
        compose("run", "--rm", "--no-deps", "market-sync")
        # 测试会拉起大量临时用户实例，每个实例一个卷；记下基线，收尾只删
        # 本轮新增的，避免 e2e 跑完留一堆孤儿卷（基础设施卷 dsh-web_* 不在
        # 这个前缀下，不会误删）
        vols_before = set(
            docker("volume", "ls", "-q", "--filter", "name=dsh-web-").split()
        )
        yield
    finally:
        if saved_env is None:
            env.unlink(missing_ok=True)
        else:
            env.write_bytes(saved_env)
        if vols_before:
            new_vols = (
                set(docker("volume", "ls", "-q", "--filter", "name=dsh-web-").split())
                - vols_before
            )
            if new_vols:
                # 还挂在使用中的卷（实例在跑）删不动是正常收尾态，跳过即可；
                # 之前 check=True 会把整场会话标成 error——测试全过也炸红
                subprocess.run(
                    ["docker", "volume", "rm", "-f", *sorted(new_vols)],
                    capture_output=True,
                    text=True,
                )
    # 留下现场供人工查；人工清理用 docker compose down -v && docker volume rm ...
