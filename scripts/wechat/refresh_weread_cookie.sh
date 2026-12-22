#!/bin/sh
# 微信读书凭证「真实探测」—— launchd 每日 06:00 调用。
#
# 🔴 2026-11-27 重写：原脚本调 refresh_weread_cookie.js，注入旧 cookie 打开首页，
#    让前端把 wr_skey 的 expires 刷到 30 天后就报 OK。但正文接口 /web/mp/content
#    走另一套会话校验，刷首页 skey 满足不了它 —— 结果状态天天「OK」、skey 显示
#    有效到一个月后，采集却在第 8 个号的正文接口 -2012 静默挂掉（假绿）。
#    实测：06:11 刚「续期成功」、skey 到 12-27 的 cookie，正文接口 3 个号全 -2012。
#
# 现在改为直接调 wechat_auth.probe()：cover + content 两个接口都实测，
# 只有正文接口也通才算有效。退出码 0=有效 / 2=需重新扫码 / 1=探测异常。
# 真正的「现在是否有效」由 framework_health 的「微信读书凭证」项每 10 分钟探测并
# 走 watchdog 邮件告警；这个每日脚本负责把探测结果落盘留痕（state/cookie_refresh.json）。
set -eu

ROOT="/Users/happyljew/quant-platform"
PY="${WEREAD_PY:-python3}"

PYTHONPATH="$ROOT/backend${PYTHONPATH:+:$PYTHONPATH}" \
QUANT_WECHAT_DATA_DIR="$ROOT/data/wechat" \
  "$PY" - <<'PYEOF'
import json, sys
from datetime import datetime
from pathlib import Path

from app.services.wechat_auth import probe

root = Path("/Users/happyljew/quant-platform")
state = root / "data/wechat/state/cookie_refresh.json"

pr = probe()
ok = bool(pr.get("ok"))
rec = {
    "ok": ok,
    "at": datetime.now().astimezone().isoformat(timespec="seconds"),
    "code": pr.get("code"),
    "reason": pr.get("reason", ""),
    "mp": pr.get("mp", ""),
    "mode": "probe",   # 与旧版「续期」区分：这是实测探测，不刷新 skey
}
state.parent.mkdir(parents=True, exist_ok=True)
state.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")

print(("OK " if ok else "INVALID ") + rec["reason"])
# 499=限流，Cookie 本身可能没坏，不当成失效
sys.exit(0 if ok or pr.get("code") == 499 else 2)
PYEOF
