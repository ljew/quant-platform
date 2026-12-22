"""公众号（微信订阅号）阅读 API —— 只读 knowledge.db。

数据链路：
    wewe-rss（宿主机 :4000，微信读书接口拉列表）
        → crawl_content.py 逐篇抓正文
        → data/wechat/knowledge.db（SQLite + FTS5 trigram）
        → 本 API → /wechat 页面

为什么全只读：抓取要连微信读书、有风控节奏（每篇间隔 2-3.5s），放在宿主机定时跑；
API 侧只负责查，所以这里没有任何写操作，也不需要锁。
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.services import wechat_svc

router = APIRouter(prefix="/wechat", tags=["wechat"])


@router.get("/cookie")
def get_cookie_status(check: bool = Query(False, description="是否联网实测一次")):
    """微信读书 Cookie 状态。过期后采集会静默失败，这里随时可查。

    `check=true` 会真的调一次 cover 接口（约 1 秒），返回是否有效。
    """
    from app.services import wechat_auth
    return wechat_auth.status(check=check)


class CookieIn(BaseModel):
    text: str = Field(min_length=4, description="粘贴的 Cookie 内容")


@router.post("/cookie")
def save_cookie(body: CookieIn):
    """保存新 Cookie 并立即验证。

    接受三种粘贴格式：
      1. F12 Console 里 `document.cookie` 的输出：`a=1; b=2`
      2. 请求头里复制的 `Cookie: ...`
      3. 已经是 JSON 数组
    """
    from app.services import wechat_auth
    try:
        return wechat_auth.save(body.text)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"保存失败：{type(e).__name__}: {str(e)[:160]}")


@router.post("/cookie/test")
def test_cookie():
    """用现有 Cookie 立刻探一次（不发新 Cookie 也能验）。"""
    from app.services import wechat_auth
    return wechat_auth.probe()


# ─────────────────────────── 扫码登录（2026-12-07 加） ───────────────────────────
# 背景：-2012 只能靠重新扫码恢复，而老流程要 F12 抓 Cookie 再粘贴，wr_vid/wr_skey
# 是 HttpOnly、照着旧提示复制还容易漏。现在做成「页面点一下 → 出二维码 → 手机扫」。
#
# 容器里没有浏览器，浏览器在宿主机（scripts/wechat/weread_qr_login.js），所以这里
# 只做文件桥：写请求 → 宿主机 launchd 每 10s 拾起 → 二维码/结果落 state 目录 →
# 前端轮询下面两个接口。全程后端不碰浏览器，也不执行宿主命令。


def _login_state_dir() -> Path:
    import os

    return Path(os.getenv("QUANT_WECHAT_DATA_DIR", "/data/wechat")) / "state"


@router.post("/login/start")
def login_start():
    """请求一次扫码登录。宿主机守护进程 10 秒内会起浏览器并出二维码。"""
    import json
    import time

    d = _login_state_dir()
    d.mkdir(parents=True, exist_ok=True)
    state_file = d / "login_state.json"
    # 上一轮还在 waiting 就别重开，两个浏览器抢着写 cookie 没好处
    if state_file.exists() and time.time() - state_file.stat().st_mtime < 240:
        try:
            cur = json.loads(state_file.read_text(encoding="utf-8"))
            if cur.get("status") in ("starting", "waiting", "verifying"):
                return {"ok": True, "already": True, "status": cur.get("status")}
        except Exception:  # noqa: BLE001
            pass
    (d / "login_request.json").write_text(json.dumps({"at": time.time()}), encoding="utf-8")
    # 清掉上一轮的二维码和结果，避免前端拿到旧图以为已经开始了
    for f in (d / "login_qr.png", state_file):
        try:
            f.unlink()
        except FileNotFoundError:
            pass
    return {"ok": True, "already": False, "status": "starting",
            "hint": "宿主机守护进程每 10 秒扫一次请求，请稍等几秒后刷新二维码"}


@router.get("/login/status")
def login_status():
    """扫码进度 + 二维码是否就绪。前端每 3 秒轮询。"""
    import json

    d = _login_state_dir()
    state_file = d / "login_state.json"
    qr = d / "login_qr.png"
    out: dict = {"status": "none", "qr_ready": qr.exists(), "reason": ""}
    if state_file.exists():
        try:
            rec = json.loads(state_file.read_text(encoding="utf-8"))
            out.update({"status": rec.get("status", "none"),
                        "reason": rec.get("reason", ""),
                        "title": rec.get("title", ""),
                        "updated_at": rec.get("updated_at", "")})
        except Exception as e:  # noqa: BLE001
            out["reason"] = f"状态文件读不了：{type(e).__name__}"
    if qr.exists():
        out["qr_mtime"] = int(qr.stat().st_mtime)
    return out


@router.get("/login/qr")
def login_qr():
    """返回二维码 PNG。"""
    from fastapi.responses import FileResponse

    qr = _login_state_dir() / "login_qr.png"
    if not qr.exists():
        raise HTTPException(404, "二维码还没生成")
    return FileResponse(str(qr), media_type="image/png",
                        headers={"Cache-Control": "no-store"})


@router.get("/stats")
def stats():
    """总览：总篇数 / 覆盖号数 / 时间跨度 / 今日与近 7 天新发 / 数据新鲜度。"""
    return wechat_svc.stats()


@router.get("/mps")
def mps(limit: int = Query(300, ge=1, le=1000)):
    """公众号列表，按最新发文时间倒序。"""
    items = wechat_svc.list_mps(limit=limit)
    return {"items": items, "n": len(items)}


@router.get("/articles")
def articles(
    mp_id: str = Query("", description="按公众号过滤（mp_id，留空=全部）"),
    q: str = Query("", description="关键词；≥3 字走 FTS5 全文索引，<3 字走 LIKE"),
    since_days: int = Query(0, ge=0, le=3650, description="只取最近 N 天，0=不限"),
    limit: int = Query(30, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """文章流（不含全文，带 160 字摘要）。"""
    return wechat_svc.list_articles(
        mp_id=mp_id, q=q, since_days=since_days, limit=limit, offset=offset)


@router.get("/article/{art_id}")
def article(art_id: str):
    """单篇全文。"""
    d = wechat_svc.get_article(art_id)
    if d is None:
        raise HTTPException(status_code=404, detail=f"未找到文章：{art_id}")
    return d


@router.get("/daily")
def daily(date: str = Query("", description="YYYY-MM-DD，留空=今天")):
    """某一天的新发文（「每天看公众号」的主视图）。"""
    return wechat_svc.daily(date)


@router.get("/trend")
def trend(days: int = Query(14, ge=1, le=90)):
    """最近 N 天每日发文量。"""
    items = wechat_svc.recent_days(days)
    return {"items": items, "days": days}


@router.get("/schedule")
def schedule():
    """每日抓取调度状态（上次何时跑、成功没、抓了多少）。"""
    from app.core.wechat_scheduler import get_status
    return get_status()


@router.get("/upstream")
def upstream():
    """采集链路体检：微信读书凭证 + 最近一次采集结果 + 订阅号数量。

    为什么需要：这条路有三个失败面（Cookie 过期、微信改版、订阅清单丢了），
    页面上只看到「很久没更新」时无从判断。这里一次性探明并给出结论。

    2026-11-02 起改为**直连微信读书官方接口**（wewe-rss 的中转站已停摆）：
      /api/mp/cover?bookId=MP_WXS_xxx  → 该号最新一篇
      /web/mp/content?reviewId=xxx     → 正文
    """
    import json as _json
    import urllib.error
    import urllib.request

    from app.config import settings

    data_dir = Path(settings.wechat_data_dir)
    cookie_file = data_dir / "weread_cookie.json"
    feeds_file = data_dir / "feeds.json"
    state_file = data_dir / "state" / "weread_state.json"

    # ① 最近一次采集结果
    last: dict = {}
    if state_file.exists():
        try:
            last = _json.loads(state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            last = {}

    # ② 订阅号数量
    feeds = 0
    if feeds_file.exists():
        try:
            feeds = len(_json.loads(feeds_file.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            feeds = 0

    # ③ 凭证是否还有效：拿第一个号实测一次 cover（不写库、代价极小）
    cookie_ok, cookie_err, cookie_vid = False, "", ""
    if not cookie_file.exists():
        cookie_err = "未配置 Cookie（data/wechat/weread_cookie.json）"
    else:
        try:
            jar = _json.loads(cookie_file.read_text(encoding="utf-8"))
            if isinstance(jar, str):
                ck = jar
            else:
                ck = "; ".join(f"{c['name']}={c['value']}" for c in jar)
                cookie_vid = next((c["value"] for c in jar if c["name"] == "wr_vid"), "")
            probe = ""
            if feeds_file.exists():
                try:
                    probe = _json.loads(feeds_file.read_text(encoding="utf-8"))[0]["mp_id"]
                except (OSError, ValueError, IndexError, KeyError):
                    probe = ""
            if not probe:
                cookie_err = "订阅清单为空"
            else:
                req = urllib.request.Request(
                    f"https://weread.qq.com/api/mp/cover?bookId={probe}",
                    headers={"Cookie": ck, "User-Agent": "Mozilla/5.0 quant-platform/probe",
                             "Referer": "https://weread.qq.com/"},
                )
                with urllib.request.urlopen(req, timeout=8) as r:
                    payload = _json.loads(r.read().decode("utf-8", "ignore"))
                if payload.get("statusCode") == 401 or payload.get("errcode") in (-2010, -2012, -2041):
                    cookie_err = f"{payload.get('errcode')} {payload.get('errmsg', '')}".strip()
                else:
                    cookie_ok = True
        except urllib.error.HTTPError as e:
            cookie_err = f"HTTP {e.code}"
        except Exception as e:  # noqa: BLE001
            cookie_err = f"{type(e).__name__}: {str(e)[:80]}"

    # ④ 结论
    if not cookie_ok:
        level = "fail"
        verdict = f"微信读书凭证不可用（{cookie_err}）—— 公众号采集会全线失败，需重新扫码"
    elif not feeds:
        level = "warn"
        verdict = "订阅清单为空（data/wechat/feeds.json），采集不会跑任何号"
    elif not last:
        level = "warn"
        verdict = "尚未跑过采集（等 08:20 / 20:40 定时，或手动触发一次）"
    elif last.get("error"):
        level = "warn"
        verdict = f"上次采集凭证失效：{last['error']}"
    elif last.get("ok"):
        level = "ok"
        verdict = (f"正常 · 上次 {last.get('at', '')} 新增 {last.get('new', 0)} 篇"
                   f"（已最新 {last.get('skip', 0)}，失败 {last.get('fail', 0)}）")
    else:
        level = "warn"
        verdict = "上次采集未成功，详见 last_run"

    return {
        "level": level, "verdict": verdict, "source": "weread",
        "cookie": {"ok": cookie_ok, "vid": cookie_vid, "error": cookie_err},
        "feeds": feeds, "last_run": last,
    }


@router.post("/collect")
def collect(limit: int = 0):
    """手动触发一次采集（后台线程，接口立即返回）。

    走 wechat_scheduler.run_now → _run_crawl：失败明细落盘、状态回报、
    原始输出留档。⚠️ 不要在这里裸 Popen —— 旧实现把 stdout/stderr 全丢
    DEVNULL，跑没跑、为什么失败一概看不见（2026-11-16 因此查了半小时）。
    limit>0 时只跑前 N 个号，调试用。
    """
    from app.core.wechat_scheduler import run_now

    return run_now(limit=limit)


# ───────────────────────── 订阅号管理 ─────────────────────────

class FeedCreate(BaseModel):
    # 接受「整条分享链接 / 完整 reviewId / MP_WXS 编号」三种写法，服务端统一解析
    mp_id: str
    mp_name: str = ""   # 可留空：服务端会调 cover 接口自动取公众号真名


@router.post("/feeds")
def add_feed(req: FeedCreate):
    """新增订阅号：写入 feeds.json，下一轮采集（08:20 / 20:40）生效。

    只需从微信读书复制一篇文章的分享链接整条粘进来，不用手工截取编号。
    """
    try:
        return wechat_svc.add_feed(req.mp_id, req.mp_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
