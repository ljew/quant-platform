#!/bin/zsh
# TSP（Tick Stock Panel）MCP 启动器 — 给 dsh 的 mcp-tsp 用。
# Token 不进仓库：从 ~/quant-agent/secrets/tsp_token 读（600）。
# 清代理后直接用 vendor/tsp-mcp 的 venv 跑，不依赖 uv 在 PATH。
set -e
TOKEN_FILE="$HOME/quant-agent/secrets/tsp_token"
if [ ! -f "$TOKEN_FILE" ]; then
  echo "tsp_mcp.sh: missing token file $TOKEN_FILE" >&2
  exit 1
fi
export TSP_TOKEN="$(cat "$TOKEN_FILE")"
export TSP_BASE="${TSP_BASE:-http://127.0.0.1:3018}"
export TSP_SCOPES="${TSP_SCOPES:-read:market,read:ext,read:analysis,run:backtest}"
unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy ALL_PROXY all_proxy NO_PROXY no_proxy
# ↑ NO_PROXY 也要清：沙箱注入的 NO_PROXY=127.0.0.1,localhost,::1 会被 httpx 当
#   proxy mount key 解析，其中 "::1" 让 URLPattern 报 Invalid port ':1]' 启动崩溃。
exec /Users/happyljew/quant-platform/vendor/tsp-mcp/.venv/bin/python -m tsp_mcp_server.server
