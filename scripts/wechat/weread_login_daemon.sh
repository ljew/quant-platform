#!/bin/sh
# 微信读书扫码登录「请求桥」—— launchd 每 10 秒调用一次。
#
# 为什么需要它：扫码要一个真实浏览器（Chrome for Testing 在宿主机，容器里没有，
# 镜像已 1.06G 不想再加 ~400MB）。而后端跑在容器里，容器没法直接执行宿主命令，
# 所以用文件做桥：平台页面点「扫码登录」→ 后端写 request 文件 → 本脚本拾起 →
# 跑 weread_qr_login.js → 二维码和结果都落在 data/wechat/state/ → 前端轮询。
#
# 无请求时立刻退出（成本接近 0），不常驻。
set -eu

ROOT="/Users/happyljew/quant-platform"
REQ="$ROOT/data/wechat/state/login_request.json"
LOCK="$ROOT/data/wechat/state/login.lock"
LOG="$ROOT/data/logs/weread-login.log"
STATE="$ROOT/data/wechat/state/login_state.json"

mkdir -p "$ROOT/data/wechat/state" "$ROOT/data/logs"

[ -f "$REQ" ] || exit 0

# 🔴 launchd 拉起的进程 PATH 只有 /usr/bin:/bin:/usr/sbin:/sbin，里面没有 node ——
# 2026-12-07 首次上线就是这个错（`node: command not found`），页面一直卡在
# 「正在唤起浏览器」，二维码永远不出来。这里显式定位，不依赖继承来的 PATH。
NODE_BIN="${WEREAD_NODE:-}"
if [ -z "$NODE_BIN" ]; then
  for cand in "$HOME/.local/bin/node" "$HOME/.workbuddy/binaries/node/versions/22.23.4-6/bin/node" \
              /opt/homebrew/bin/node /usr/local/bin/node; do
    if [ -x "$cand" ]; then NODE_BIN="$cand"; break; fi
  done
fi
if [ -z "$NODE_BIN" ]; then
  echo "$(date '+%F %T') 找不到 node，无法出二维码" >>"$LOG"
  printf '{"status":"failed","reason":"宿主机找不到 node 可执行文件，二维码无法生成","updated_at":"%s"}\n' \
    "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" >"$STATE"
  rm -f "$REQ"
  exit 1
fi

# 上一轮还在跑（最长 240s）就别叠一个，两个浏览器抢着写 cookie 文件没好处
if [ -f "$LOCK" ]; then
  if kill -0 "$(cat "$LOCK" 2>/dev/null || echo 0)" 2>/dev/null; then
    echo "$(date '+%F %T') 上一轮扫码仍在跑，跳过" >>"$LOG"
    exit 0
  fi
fi

echo $$ >"$LOCK"
trap 'rm -f "$LOCK" "$REQ"' EXIT

echo "$(date '+%F %T') 收到扫码请求，启动浏览器（node=$NODE_BIN）" >>"$LOG"
cd "$ROOT/scripts/wechat"
"$NODE_BIN" weread_qr_login.js >>"$LOG" 2>&1
rc=$?
case "$rc" in
  0) echo "$(date '+%F %T') 扫码登录成功" >>"$LOG" ;;
  2) echo "$(date '+%F %T') 二维码超时未扫码（退出码 2）" >>"$LOG" ;;
  *) echo "$(date '+%F %T') 扫码登录失败（退出码 $rc），详见 state/login_state.json" >>"$LOG" ;;
esac
