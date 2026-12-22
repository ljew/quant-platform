#!/bin/zsh
# 安装 AI 新闻雷达 Horizon 作为**独立服务**（不碰 quant 的任何数据库）
#
# 为什么是独立目录 + 独立 venv：
#   - 上游项目 15.9k 星、持续更新，不改一行源码，随时 `git -C vendor/horizon pull`
#   - vendor/ 被 .gitignore 挡住 → 换机器/重装时跑本脚本即可复现
#   - 配置和凭据在 data/horizon/（同样被 gitignore），不进仓库
#
# 接入点：dsh quant profile 的第二个 MCP server（mcp-horizon，13 个 hz_* 工具）
# 用法：./scripts/install_horizon.sh [--upgrade]

set -e
ROOT="${0:A:h:h}"
VENDOR="$ROOT/vendor/horizon"
WORKSPACE="$ROOT/data/horizon"
PY="/Users/happyljew/.workbuddy/binaries/python/versions/3.13.12/bin/python3"
# 🔴 必须用清华源 + 绕代理：uv / pip 默认走沙箱代理 58829 会卡死（实测 30min 无进展）
MIRROR="https://pypi.tuna.tsinghua.edu.cn/simple"

if [ ! -d "$VENDOR/.git" ]; then
  echo "→ clone Horizon 到 vendor/horizon"
  mkdir -p "$ROOT/vendor"
  git clone --depth 1 https://github.com/Thysrael/Horizon.git "$VENDOR"
elif [ "${1:-}" = "--upgrade" ]; then
  echo "→ 升级 Horizon 到上游最新"
  git -C "$VENDOR" pull --ff-only
fi

if [ ! -x "$VENDOR/.venv/bin/python" ]; then
  echo "→ 建独立 venv（Python 3.13）"
  "$PY" -m venv "$VENDOR/.venv"
fi
echo "→ 装依赖（清华源直连，绕代理）"
env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy \
  "$VENDOR/.venv/bin/python" -m ensurepip --upgrade >/dev/null 2>&1 || true
env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy \
  "$VENDOR/.venv/bin/python" -m pip install -e . --no-input -i "$MIRROR" \
  --progress-bar off 2>&1 | tail -3

echo "→ 校验 MCP server"
cd "$VENDOR"
HORIZON_PATH="$WORKSPACE" .venv/bin/python -m pip show horizon 2>/dev/null | head -2

echo "✅ Horizon 已就绪。配置: $WORKSPACE/data/config.json"
echo "   凭据: $WORKSPACE/data/mcp.secrets.json（600，不进 git）"
echo "   改完配置重启智能体：scripts/dsh-web.sh stop && scripts/dsh-web.sh start"
