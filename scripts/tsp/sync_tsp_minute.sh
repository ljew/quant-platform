#!/bin/bash
# TSP 全市场分钟K 盘后同步（Tushare 源，经 host:3099 桥接）
# 用法: bash sync_tsp_minute.sh [--days N] [--start YYYY-MM-DD --end YYYY-MM-DD]
#   默认 --days 1（补最近 1 个交易日；Tushare stk_mins 为盘后数据）
# 流程: 管理员登录 TSP -> POST /api/kline/sync_minute -> 轮询 job 直到结束
set -uo pipefail

TSP="http://127.0.0.1:3018"
WORK="/Users/happyljew/quant-platform/data/state"
BRIDGE_PY="/Users/happyljew/quant-platform/scripts/tsp/tushare_bridge.py"
LOG="$WORK/tsp_minute_sync.log"
COOKIE="/tmp/tsp_minute_cookie.txt"
DAYS=1
START=""
END=""

while [ $# -gt 0 ]; do
  case "$1" in
    --days) DAYS="${2:-1}"; shift 2 ;;
    --start) START="${2:-}"; shift 2 ;;
    --end) END="${2:-}"; shift 2 ;;
    *) echo "未知参数 $1"; exit 2 ;;
  esac
done

log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

# 状态文件：给 quant-backend watchdog 读（容器看不到 tsp-data，靠这个判新鲜度/失败）
# 路径必须是 quant-platform/data/state（bind 到容器 /data/state）
STATE_DIR="$HOME/quant-platform/data/state"
STATE_FILE="$STATE_DIR/tsp_minute_sync.json"
write_state() {
  mkdir -p "$STATE_DIR" 2>/dev/null || true
  python3 - "$STATE_FILE" "$1" "$(date +%F)" "${2:-}" "${3:-}" <<'PY'
import datetime, json, os, sys
path, status, run_date, job_id, err = sys.argv[1:6]
tmp = path + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump({"status": status, "run_date": run_date, "job_id": job_id or None,
               "error": err or None,
               "updated_at": datetime.datetime.now().isoformat(timespec="seconds")},
              f, ensure_ascii=False)
os.replace(tmp, path)
PY
}

# 周末直接跳过（节假日由 Tushare 空返回兜底）
if [ "$(date +%u)" -ge 6 ] && [ -z "$START" ]; then
  exit 0
fi

# 运行锁（避免与上一次重叠）
LOCK="/tmp/tsp_minute_sync.pid"
if [ -f "$LOCK" ]; then
  OLDPID=$(cat "$LOCK" 2>/dev/null || echo "")
  if [ -n "$OLDPID" ] && kill -0 "$OLDPID" 2>/dev/null; then
    log "已有分钟同步在跑 (PID $OLDPID)，跳过"; exit 0
  fi
  rm -f "$LOCK"
fi
echo $$ > "$LOCK"
trap 'rm -f "$LOCK" "$COOKIE"' EXIT

# 1. 桥接服务活着吗
if ! curl -s --noproxy '*' --max-time 5 http://127.0.0.1:3099/health | grep -q '"ok": *true'; then
  log "Tushare 桥接(3099) 未运行，尝试拉起"
  (cd "$WORK" && env -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u http_proxy -u https_proxy -u all_proxy BRIDGE_PORT=3099 nohup /usr/bin/python3 "$BRIDGE_PY" >> "$WORK/tsp_bridge.log" 2>&1 &)
  sleep 2
  curl -s --noproxy '*' --max-time 5 http://127.0.0.1:3099/health | grep -q '"ok": *true' || { log "桥接拉起失败"; write_state failed "" "bridge not running"; exit 1; }
fi

# 2. 管理员登录（密码取自容器环境，不写死）
PASS=$(docker inspect tsp-backtest --format '{{range .Config.Env}}{{println .}}{{end}}' 2>/dev/null | sed -n 's/^AUTH_PASSWORD=//p' | head -1)
if [ -z "$PASS" ]; then log "拿不到 TSP AUTH_PASSWORD"; write_state failed "" "missing AUTH_PASSWORD"; exit 1; fi
curl -s --noproxy '*' --max-time 10 -c "$COOKIE" -X POST "$TSP/api/auth/login" \
  -H 'Content-Type: application/json' -d "{\"password\":\"$PASS\"}" -o /dev/null || { log "TSP 登录失败"; write_state failed "" "tsp login failed"; exit 1; }

# 3. 触发同步
if [ -n "$START" ] && [ -n "$END" ]; then
  BODY="{\"start_date\":\"$START\",\"end_date\":\"$END\"}"
  log "=== 触发分钟同步 $START ~ $END ==="
else
  BODY="{\"days\":$DAYS}"
  log "=== 触发分钟同步 days=$DAYS ==="
fi
RESP=$(curl -s --noproxy '*' --max-time 20 -b "$COOKIE" -X POST "$TSP/api/kline/sync_minute" \
  -H 'Content-Type: application/json' -d "$BODY")
JOB=$(echo "$RESP" | python3 -c "import json,sys
try: d=json.load(sys.stdin); print(d.get('job_id') or '')
except Exception: print('')" 2>/dev/null)
if [ -z "$JOB" ]; then
  log "触发失败: $RESP"; write_state failed "" "trigger: ${RESP:0:120}"; exit 1
fi
log "job_id=$JOB"

# 4. 轮询（分钟全市场约 10~20 分钟，上限 90 分钟）
for i in $(seq 1 540); do
  sleep 10
  J=$(curl -s --noproxy '*' --max-time 10 -b "$COOKIE" "$TSP/api/pipeline/jobs/$JOB" | python3 -c "
import json,sys
try:
    d=json.load(sys.stdin)
    print(d.get('status',''), d.get('progress',''), (d.get('message') or d.get('error') or '').replace('\n',' '))
except Exception: print('', '', '')
" 2>/dev/null)
  STATUS=$(echo "$J" | awk '{print $1}')
  if [ "$STATUS" = "succeeded" ]; then
    log "完成: $J"; write_state succeeded "$JOB" ""
    exit 0
  elif [ "$STATUS" = "failed" ] || [ "$STATUS" = "cancelled" ]; then
    log "失败: $J"; write_state failed "$JOB" "job ${STATUS}: ${J:0:80}"; exit 1
  fi
  [ $((i % 6)) -eq 0 ] && log "进行中: $J"
done
log "等待超时，job 仍在运行: $JOB"
write_state failed "$JOB" "timeout waiting job"
exit 1
