#!/bin/bash
# 离线部署镜像导出：把整套栈需要的镜像打成一个 tar 包 + 清单。
# 目标机没公网、连不上镜像仓库时，把 tar 拷过去 docker load 即可。
#
# 用法：./offline-export.sh [输出目录]
# 产物：<输出目录>/dsh-web-images-<时间戳>.tar + images.txt
set -euo pipefail
cd "$(dirname "$0")"

OUT_DIR="${1:-./offline-dist}"
TS="$(date +%Y%m%d-%H%M)"
mkdir -p "$OUT_DIR"

# 实例镜像标签与 .env / .env.example 保持单一事实源（spawner 与 market-sync 按它拉容器）；
# .env 含 JSON / 空格值不能直接 source，使用 grep/cut 安全提取
ENV_SOURCE_FILE=".env"
if [ ! -f "${ENV_SOURCE_FILE}" ]; then
    ENV_SOURCE_FILE="${ENV_EXAMPLE_FILE:-.env.example}"
fi
if [ -z "${INSTANCE_IMAGE:-}" ]; then
    INSTANCE_IMAGE="$(grep -E '^DSH_INSTANCE_IMAGE=' "${ENV_SOURCE_FILE}" 2>/dev/null | tail -n 1 | cut -d= -f2- | tr -d '\r' | sed 's/^[[:space:]]*//;s/[[:space:]]*$//' || true)"
    if [ -z "${INSTANCE_IMAGE}" ] && [ "${ENV_SOURCE_FILE}" != ".env.example" ] && [ -f ".env.example" ]; then
        INSTANCE_IMAGE="$(grep -E '^DSH_INSTANCE_IMAGE=' ".env.example" 2>/dev/null | tail -n 1 | cut -d= -f2- | tr -d '\r' | sed 's/^[[:space:]]*//;s/[[:space:]]*$//' || true)"
    fi
    INSTANCE_IMAGE="${INSTANCE_IMAGE:-dsh-web-instance:0.3.0-rc.4}"
fi

# compose 声明的镜像 + 实例镜像（instance-image 服务一般已覆盖，
# 仍显式带上防漏；整体去重）
IMAGES="$(printf '%s\n%s\n' "$(docker compose config --images)" \
    "$INSTANCE_IMAGE" | sort -u)"

MISSING=""
while IFS= read -r img; do
    docker image inspect "$img" >/dev/null 2>&1 || MISSING="$MISSING $img"
done <<EOF
$IMAGES
EOF
if [ -n "$MISSING" ]; then
    echo "缺镜像，先构建/拉取:$MISSING" >&2
    exit 1
fi

TARBALL="$OUT_DIR/dsh-web-images-$TS.tar"
COUNT=$(printf '%s\n' "$IMAGES" | grep -c .)
echo "==> 导出 $COUNT 个镜像到 $TARBALL"
printf '%s\n' "$IMAGES" | tee "$OUT_DIR/images.txt"
# docker save 要参数列表，这里刻意分词
docker save -o "$TARBALL" $IMAGES
ls -lh "$TARBALL"
echo "==> 完成。目标机：docker load -i $TARBALL 后按 .env 起栈"
echo "    注意：逻辑数据与持久卷迁移请配合 ./dshctl.sh export / import 执行"
