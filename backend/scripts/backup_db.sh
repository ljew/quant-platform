#!/bin/sh
# 量化平台 · SQLite 热备份（online / VACUUM INTO，不锁库、不中断服务）
#
# 为什么必须有：
#   2026-11-06 检查时 data/backup 里只有 10-26 的一份 5GB 备份，此后 10 天没有新备份。
#   主库 quant_dev.db 已数 GB，一旦文件损坏（历史上 knowledge.db 真损坏过一次），
#   没有近期快照就只能重建全部数据。
#
# 用法：
#   sh backend/scripts/backup_db.sh          # 手动
#   launchd com.quant.backup 每日 03:00      # 自动（plist 见 scripts/com.quant.backup.plist）
#
# 2026-11-20 修复：
#   1) launchd 默认 PATH 只有 /usr/bin:/bin:/usr/sbin:/sbin，找不到 docker，
#      03:00 job 自 11-09 起多次以 exit 127 失败（data/backup 为空）。
#   2) 旧脚本在容器内备份硬编码 /data/quant_dev.db；11-16 主库迁到
#      named volume /dbdata 后，那是 bind mount 上约 2.6MB 的错路径。
#   正确做法：docker exec 跑 backup_db.py（尊重 QUANT_DB_PATH=/dbdata/quant_dev.db，
#   VACUUM INTO /data/backups，保留最近 KEEP 份）。
#
# 保留策略：最近 KEEP 份（默认 5），更早的由 backup_db.py 自动删除。
set -eu

ROOT="/Users/happyljew/quant-platform"
KEEP="${QUANT_BACKUP_KEEP:-5}"

# launchd 的 PATH 不含 Docker Desktop，这里写死常见位置，避免再出现 command not found
export PATH="/Users/happyljew/.docker/bin:/Applications/Docker.app/Contents/Resources/bin:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"

echo "[backup] $(date '+%F %T') start backup_db.py via docker exec, keep=${KEEP}"

if ! command -v docker >/dev/null 2>&1; then
  echo "[backup] docker 不在 PATH=$PATH" >&2
  exit 127
fi

if ! docker inspect -f '{{.State.Running}}' quant-backend 2>/dev/null | grep -q true; then
  echo "[backup] quant-backend 未在运行" >&2
  exit 1
fi

docker exec quant-backend python /app/scripts/backup_db.py --keep "$KEEP"
