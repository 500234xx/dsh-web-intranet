#!/bin/bash
# 平台备份：两个 PG 库做逻辑导出，所有 docker 卷打 tar（含每用户数据卷）。
#
# 用法：./backup.sh [输出目录]   默认 ./backups/<时间戳>
# 恢复：sql 用 psql 灌回；卷 tar 用 docker run --rm -v <vol>:/data 解压回去。
set -euo pipefail
cd "$(dirname "$0")"

TS="$(date +%Y%m%d-%H%M)"
OUT="${1:-./backups}/$TS"
mkdir -p "$OUT"

# compose 卷名 = <project>_<卷名>（dsh-web_hub-data）；用户卷 = dsh-web-<用户名>
PROJECT="dsh-web"

echo "==> 逻辑导出 platform-db / litellm-db"
docker compose exec -T platform-db \
    pg_dump -U platform platform > "$OUT/platform-db.sql"
docker compose exec -T litellm-db \
    pg_dump -U litellm litellm > "$OUT/litellm-db.sql"

echo "==> 打包 docker 卷（含用户数据卷）"
docker volume ls -q | grep "^${PROJECT}_\|^dsh-web-" | sort | while read -r vol; do
    docker run --rm -v "$vol:/data:ro" -v "$OUT:/backup" alpine \
        tar -C /data -czf "/backup/vol-$vol.tar.gz" .
    echo "    $vol -> vol-$vol.tar.gz"
done

ls -lh "$OUT" | tail -n +2 | awk '{print $5, $9}'
echo "==> 备份完成：$OUT"
