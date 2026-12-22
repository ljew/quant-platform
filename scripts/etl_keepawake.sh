#!/bin/sh
# ETL 运行期间阻止 macOS 睡眠。
#
# 为什么需要
# ----------
# 2026-12-11 实测：compute_factors 纯 CPU 只需 3.7s（容器内直接跑，1805 只全量），
# 但 12-08 08:00 那轮记了 **2571s**、12-07 记了 1308s。
# `pmset -g log` 显示那段时间机器每 45 秒睡/醒一次（Maintenance Sleep 循环）：
#   08:00:30 DarkWake → 08:01:15 Sleep → 08:02:07 DarkWake → 08:02:52 Sleep ...
# 进程被反复冻结，墙钟时间被拉长 700 倍。
#
# 链条：机器夜间睡眠 → 19:00 调度错过 → 08:00 唤醒后 catch-up 补跑
#       → 补跑期间机器又在睡 → 因子计算被反复冻结。
# 这也解释了为什么 09:30 那轮（机器已唤醒）只要 5~10s。
#
# 做法
# ----
# 每 30 秒查一次容器里有没有 RUNNING 的 pipeline_run；有就拉起 `caffeinate -i`
# （阻止空闲睡眠）并等它结束，没有就退出。launchd 每 2 分钟调一次。
#
# 为什么不用 `caffeinate -w <pid>`：ETL 在容器里跑，宿主看不到它的 PID，
# 只能靠库里的 run 状态判断。
#
# ⚠️ 只阻止「空闲睡眠」（-i），不阻止合盖睡眠（-s）—— 合盖是用户的明确意图，
#    不该被后台任务拦住。

set -eu

ROOT="/Users/happyljew/quant-platform"
LOG="$ROOT/data/logs/etl-keepawake.log"
LOCK="$ROOT/data/logs/etl-keepawake.lock"

mkdir -p "$ROOT/data/logs"

# 防重入：上一轮还在跑就退出（launchd 每 2 分钟调一次，正常不会重叠）
if [ -f "$LOCK" ]; then
  pid=$(cat "$LOCK" 2>/dev/null || echo 0)
  if [ "${pid:-0}" -gt 0 ] && kill -0 "$pid" 2>/dev/null; then
    exit 0
  fi
  rm -f "$LOCK"
fi

# 查容器里是否有 RUNNING 的 run。容器没起/查询失败都当作「没有」，不报错。
running=$(docker exec quant-backend python3 -c "
import sqlite3
try:
    con = sqlite3.connect('file:/dbdata/quant_dev.db?mode=ro', uri=True, timeout=5)
    n = con.execute(\"select count(*) from pipeline_runs where status='RUNNING'\").fetchone()[0]
    print(n)
except Exception:
    print(0)
" 2>/dev/null || echo 0)

[ "${running:-0}" -gt 0 ] || exit 0

echo "$$" >"$LOCK"
echo "$(date '+%F %T') 检测到 $running 个 RUNNING run，保持唤醒" >>"$LOG"

# -i 阻止空闲睡眠；-t 设上限兜底，避免 ETL 卡死导致永远不睡
/usr/bin/caffeinate -i -t 3600 &
caf=$!
wait "$caf" 2>/dev/null || true

rm -f "$LOCK"
echo "$(date '+%F %T') ETL 结束，释放唤醒" >>"$LOG"
