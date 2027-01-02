#!/bin/sh
# 夜间任务 / 容器长跑批期间阻止 macOS 空闲睡眠（只挡「空闲睡眠」，不挡合盖）。
#
# 为什么需要
# ----------
# 2026-12-11：compute_factors 纯 CPU 3.7s，生产却记 2571s。`pmset -g log` 显示
# 那段时间机器每 45 秒睡/醒一次（Maintenance Sleep 循环），进程被反复冻结。
#
# 2027-01-01：23:17:03 机器进入 Idle Sleep，Docker VM 一起冻结 →
#   23:20 的 fof_check、23:30 的 fof_diagnosis 全部错过（还没到点机器就睡了）；
#   23:50 的 daily_fund_verify 在 00:01 被 Wi-Fi 唤醒补跑时，
#   看到 daemon 心跳停在 23:17:15，误报「基金 daemon 心跳停滞 1641s」。
# 根因有两层：
#   ① LaunchAgent 当时只提醒过要 bootstrap，实际从未加载（launchctl print 查不到）；
#   ② 老脚本只查 quant_dev.db 的 RUNNING ETL —— 基金管道在 fund_research.db、
#      且各环节之间有空档（23:11 结束 → 23:20 下一槽），空档期机器照样会睡。
#
# 做法
# ----
# 挂在 `docker-guard.sh` 里一起跑（com.quant.docker-guard 每 300 秒一次，已验证长期
# 在跑；独立的 com.quant.etl-keepawake plist 在本机 launchctl bootstrap 一直报
# Input/output error 5，所以不再单独加载）。每次条件满足就续一杯 `caffeinate -i -t 420`：
#   1. 容器内 ETL pipeline_runs 有 RUNNING
#   2. 容器内基金管道 fund_pipeline_runs 有 running
#   3. 新数据中心 control.db 的 job_run 有 running
#   4. 处于夜间任务窗口（18:20 ~ 00:10；基金首槽 holdings 18:30，日终核对 23:50）
# 每次只续 420 秒小杯（略大于 300s 间隔），条件消失后最多 420 秒自动释放。
# 为什么不用 `caffeinate -w <pid>`：长跑批在容器里，宿主看不到 PID，只能查库状态。
#
# ⚠️ 只阻止「空闲睡眠」（-i），不阻止合盖睡眠（-s）——合盖是用户的明确意图。
# ⚠️ 夜间窗口会在电池供电时也保持不睡（约 18:20–00:10）；介意耗电就插电，
#    或把 KEEPAWAKE_WINDOW=0 关掉窗口只保留「有任务在跑才保活」。

set -eu

ROOT="/Users/happyljew/quant-platform"
LOG="$ROOT/data/logs/etl-keepawake.log"
STATE="$ROOT/data/logs/etl-keepawake.state"
mkdir -p "$ROOT/data/logs"

etl_running=$(docker exec quant-backend python3 -c "
import sqlite3
try:
    con = sqlite3.connect('file:/dbdata/quant_dev.db?mode=ro', uri=True, timeout=5)
    n = con.execute(\"select count(*) from pipeline_runs where status='RUNNING'\").fetchone()[0]
    print(n)
except Exception:
    print(0)
" 2>/dev/null || echo 0)

fund_running=$(docker exec quant-backend python3 -c "
import sqlite3
try:
    con = sqlite3.connect('file:/dbdata/fund_research.db?mode=ro', uri=True, timeout=5)
    n = con.execute(\"select count(*) from fund_pipeline_runs where status='running'\").fetchone()[0]
    print(n)
except Exception:
    print(0)
" 2>/dev/null || echo 0)

dc_running=$(python3 - <<'PY' 2>/dev/null || echo 0
import sqlite3
try:
    con = sqlite3.connect('file:/Users/happyljew/quant-data/control.db?mode=ro', uri=True, timeout=3)
    n = con.execute("select count(*) from job_run where status='running'").fetchone()[0]
    print(n)
except Exception:
    print(0)
PY
)

# 夜间窗口：18:20 ~ 00:10（含跨零点补跑）
hw=$(date +%H%M)
in_window=0
if [ "${KEEPAWAKE_WINDOW:-1}" = "1" ]; then
  if [ "$hw" -ge 1820 ] || [ "$hw" -le 10 ]; then in_window=1; fi
fi

active=0
why=""
if [ "${etl_running:-0}" -gt 0 ]; then active=1; why="ETL running=$etl_running"; fi
if [ "${fund_running:-0}" -gt 0 ]; then active=1; why="$why 基金管道 running=$fund_running"; fi
if [ "${dc_running:-0}" -gt 0 ]; then active=1; why="$why 数据中心 running=$dc_running"; fi
if [ "$in_window" = "1" ]; then active=1; why="$why 夜间窗口($hw)"; fi

prev=$(cat "$STATE" 2>/dev/null || echo 0)
if [ "$active" = "1" ]; then
  # 续杯：-t 420 秒，docker-guard 每 300s 调一次 → 至多 2 个并存
  /usr/bin/caffeinate -i -t 420 >/dev/null 2>&1 &
  if [ "$prev" != "1" ]; then
    echo "$(date '+%F %T') 开始保活：${why# }" >>"$LOG"
    echo 1 >"$STATE"
  fi
else
  if [ "$prev" = "1" ]; then
    echo "$(date '+%F %T') 释放保活（无任务且不在夜间窗口）" >>"$LOG"
    echo 0 >"$STATE"
  fi
fi
