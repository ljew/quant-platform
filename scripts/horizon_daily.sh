#!/bin/zsh
# Horizon 新闻雷达 · 每日跑批（launchd 20:55 调；也可手动运行调试）
set -uo pipefail
ROOT="/Users/happyljew/quant-platform"
cd "$ROOT/vendor/horizon" || exit 1
# 清代理：WorkBuddy 沙箱注入的 HTTP(S)_PROXY 会让 RSS 抓取全部 502（2026-12-15 踩过）
unset HTTP_PROXY HTTPS_PROXY ALL_PROXY http_proxy https_proxy all_proxy NO_PROXY no_proxy
export HORIZON_PATH="$ROOT/data/horizon"
export TZ=Asia/Shanghai
echo "[$(date '+%F %T')] horizon daily start"
"$ROOT/vendor/horizon/.venv/bin/python" "$ROOT/scripts/horizon_daily.py"
rc=$?
echo "[$(date '+%F %T')] horizon daily exit=$rc"
exit $rc
