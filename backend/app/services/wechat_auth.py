"""微信读书 Cookie 管理：状态检查 / 保存 / 立即验证。

## 为什么需要

公众号采集依赖 `data/wechat/weread_cookie.json` 里的一份登录态。它会过期
（返回 -2010/-2011/-2012/-2041），过期后采集脚本静默失败 —— 2026-11-10
早上就是这样：08:20 那轮「已最新 7 篇 / 失败 0」，实际第 8 个号就凭证失效了，
后面 103 个号一个没采。

以前续期要在终端里跑 Playwright 脚本，还得记得放哪（`/tmp` 会被清）。现在
放进管理界面：随时看状态、随时换 Cookie。

## 为什么不直接做扫码

容器里没有 Playwright/Chromium（镜像已 1.06G，再加 ~400MB）。而扫码要维持
一个有状态的浏览器会话，成本不小。这里先做**粘贴** —— 零依赖、100% 可靠，
扫码失败时它也是兜底。要扫码版可以后续加。
"""
from __future__ import annotations

import http.cookiejar
import json
import logging
import os
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

logger = logging.getLogger("wechat_auth")

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

# Cookie 失效的错误码（-2041 是「接口只给最新一篇」的老问题，不算失效，但一并提示）
EXPIRED_CODES = {-2010, -2011, -2012}

# 🔴 2026-12-11 根因修正：之前「凭证 -2012 只能重新扫码」的结论是**错的**。
#
# 真相：`/api/user/config` 的响应会 `Set-Cookie: wr_skey=<新值>`（Max-Age 30 天），
# 服务端只认**最新那个 skey**，旧 skey 立即作废。浏览器会自动应用这个 Set-Cookie，
# 而我们用 `Cookie:` 请求头手工拼 cookie —— **响应里的 Set-Cookie 被直接丢掉**，
# 于是永远拿着已轮换作废的旧 skey 去请求正文接口 → 恒定 -2012。
#
# 实测（同一份 cookie 文件，同一分钟内）：
#   裸 header  直取正文        → -2012
#   裸 header  先 config 再取  → 仍是 -2012（Set-Cookie 被丢）
#   cookie jar 先 config 再取  → 正文 OK（jar 自动应用了新 skey）
#   真实浏览器                  → 正文 OK
# 所以 12-07 15:13 扫码后能用、20:40 就"失效"，不是会话死了，是 skey 轮换了而我们没跟上。
#
# 修法：统一走 cookie jar，并且**每次取正文前先打一次 /api/user/config 拿新 skey**。
SESSION_WARMUP = "https://weread.qq.com/api/user/config"


def _opener_with_jar(raw) -> tuple[urllib.request.OpenerDirector, http.cookiejar.CookieJar]:
    """把 cookie 数组灌进 jar，返回 (opener, jar)。

    必须用 jar 而不是拼 header：只有 jar 会应用响应里的 Set-Cookie，
    而 weread 正是靠 Set-Cookie 轮换 skey 的（见上方注释）。
    """
    jar = http.cookiejar.CookieJar()
    # 显式绕过代理：本机/容器走 HTTP_PROXY 会拿到 502，历史上已踩过多次。
    op = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(jar), urllib.request.ProxyHandler({}))
    if isinstance(raw, str):
        # 纯 `k=v; k=v` 字符串：没有 domain 信息，一律按 .weread.qq.com 灌
        for part in raw.split(";"):
            if "=" not in part:
                continue
            k, v = part.split("=", 1)
            k, v = k.strip(), v.strip()
            if k:
                jar.set_cookie(http.cookiejar.Cookie(
                    0, k, v, None, False, ".weread.qq.com", True, True, "/",
                    True, False, None, False, None, None, {}))
    else:
        for c in raw or []:
            if not c.get("name"):
                continue
            jar.set_cookie(http.cookiejar.Cookie(
                0, c["name"], str(c.get("value", "")), None, False,
                c.get("domain") or ".weread.qq.com", True, True,
                c.get("path") or "/", True, False, None, False, None, None, {}))
    return op, jar


def _warm(op: urllib.request.OpenerDirector) -> bool:
    """打一次 /api/user/config，让 jar 吃下服务端轮换的新 skey。

    返回是否成功。失败不抛 —— 预热失败时后续请求自然会报错，交给上层判定。
    """
    try:
        with op.open(urllib.request.Request(
                SESSION_WARMUP,
                headers={"User-Agent": UA, "Referer": "https://weread.qq.com/",
                         "Accept": "application/json, text/plain, */*"}), timeout=15) as r:
            r.read()
        return True
    except Exception as e:  # noqa: BLE001
        logger.warning("weread 会话预热失败：%s: %s", type(e).__name__, str(e)[:80])
        return False


def _dir() -> Path:
    return Path(os.getenv("QUANT_WECHAT_DATA_DIR", "/data/wechat"))


def cookie_path() -> Path:
    return _dir() / "weread_cookie.json"


def feeds_path() -> Path:
    return _dir() / "feeds.json"


def load_raw():
    """返回原始 Cookie（list 或 str），不存在返回 None。"""
    p = cookie_path()
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def cookie_header(raw) -> str:
    """转成请求头里的 `k=v; k=v` 形式。"""
    if isinstance(raw, str):
        return raw.strip()
    return "; ".join(f"{c['name']}={c['value']}" for c in raw if c.get("name"))


def parse_cookie(text: str) -> list[dict]:
    """把用户粘贴的内容解析成 Playwright 格式的 cookie 数组。

    支持三种粘贴来源：
      1. F12 → Console → `document.cookie` 的结果：`a=1; b=2`
      2. 请求头里复制的 `Cookie:` 后面那串：同上
      3. 已经是 JSON 数组（比如从旧的 weread_cookie.json 抄的）
    """
    s = (text or "").strip()
    if not s:
        raise ValueError("内容为空")
    if s.startswith("["):
        data = json.loads(s)
        if not isinstance(data, list) or not data:
            raise ValueError("JSON 不是非空数组")
        for c in data:
            if not isinstance(c, dict) or not c.get("name"):
                raise ValueError("JSON 里每项都要有 name/value")
        return data
    # `k=v; k=v` —— 去掉可能带的 "Cookie:" 前缀
    if s.lower().startswith("cookie:"):
        s = s[7:].strip()
    out: list[dict] = []
    for part in s.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        k, v = part.split("=", 1)
        k, v = k.strip(), v.strip()
        if not k:
            continue
        out.append({
            "name": k, "value": v,
            "domain": ".weread.qq.com", "path": "/",
            "expires": -1, "httpOnly": False, "secure": True, "sameSite": "Lax",
        })
    if not out:
        raise ValueError("没能解析出任何 cookie（格式应为 `name=value; name2=value2`）")
    return out


def _first_mp_id() -> str:
    p = feeds_path()
    if not p.exists():
        return ""
    try:
        feeds = json.loads(p.read_text(encoding="utf-8"))
        return (feeds[0] or {}).get("mp_id", "") if feeds else ""
    except Exception:  # noqa: BLE001
        return ""


def probe(raw=None) -> dict:
    """用 Cookie 调一次 cover 接口，判断是否还有效。

    返回 {"ok": bool, "code": int|None, "reason": str, "mp": str}
    """
    raw = raw if raw is not None else load_raw()
    if raw is None:
        return {"ok": False, "code": None, "reason": "没有 Cookie 文件", "mp": ""}
    mp_id = _first_mp_id()
    if not mp_id:
        return {"ok": False, "code": None, "reason": "feeds.json 里没有公众号", "mp": ""}

    op, jar = _opener_with_jar(raw)
    warmed = _warm(op)

    req = urllib.request.Request(
        f"https://weread.qq.com/api/mp/cover?bookId={mp_id}",
        headers={"Referer": "https://weread.qq.com/",
                 "User-Agent": UA, "Accept": "application/json"},
    )
    try:
        with op.open(req, timeout=15) as r:
            d = json.loads(r.read().decode("utf-8", "ignore"))
    except urllib.error.HTTPError as e:
        if e.code == 499:
            return {"ok": True, "code": 499, "mp": mp_id,
                    "reason": "微信读书正在限流（HTTP 499），Cookie 本身可能是好的"}
        return {"ok": False, "code": e.code, "reason": f"HTTP {e.code}", "mp": mp_id}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "code": None, "reason": f"{type(e).__name__}: {str(e)[:80]}",
                "mp": mp_id}

    ec = d.get("errCode", d.get("errcode"))
    if ec in EXPIRED_CODES:
        return {"ok": False, "code": ec, "mp": mp_id,
                "reason": f"Cookie 已失效（errCode {ec}），需要重新登录"}
    review_id = d.get("reviewId") or ""
    title = str(d.get("title") or "")[:40]
    if not review_id:
        return {"ok": True, "code": ec, "mp": mp_id,
                "reason": "列表接口通了，但这个号暂无新文章（可能只是没更新）"}

    # ⚠️ 必须再测一次「正文接口」。Cookie 会**半失效**：列表接口还能拿到
    # reviewId，正文接口已经 -2012 登录超时 —— 2026-11-10 早上就是这样，
    # 采集日志显示「已最新 7 / 失败 0」，实际第 8 个号之后一个都没采到。
    # 只测列表会把这种状态误判成「有效」。
    try:
        req2 = urllib.request.Request(
            f"https://weread.qq.com/web/mp/content?reviewId={review_id}",
            headers={"Referer": "https://weread.qq.com/", "User-Agent": UA},
        )
        with op.open(req2, timeout=20) as r2:
            body = r2.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        if e.code == 499:
            return {"ok": True, "code": 499, "mp": mp_id,
                    "reason": "微信读书正在限流（HTTP 499），Cookie 本身可能是好的"}
        return {"ok": False, "code": e.code, "mp": mp_id,
                "reason": f"正文接口 HTTP {e.code}", }
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "code": None, "mp": mp_id,
                "reason": f"正文接口异常：{type(e).__name__}"}

    if body.lstrip().startswith("{"):
        try:
            ej = json.loads(body)
        except Exception:  # noqa: BLE001
            ej = {}
        ec2 = ej.get("errCode")
        if ec2 in EXPIRED_CODES:
            return {"ok": False, "code": ec2, "mp": mp_id,
                    "reason": f"列表可用但正文接口失效（{ec2} {ej.get('errMsg') or ''}）"
                              f"，采集会静默失败，需要重新登录"}
        return {"ok": False, "code": ec2, "mp": mp_id,
                "reason": f"正文接口返回异常：{str(body)[:80]}"}

    if "js_content" not in body:
        return {"ok": False, "code": None, "mp": mp_id,
                "reason": f"正文接口通了但拿不到正文结构（{len(body)} 字节），需要重新登录"}

    # skey 被服务端轮换过，把 jar 里的新值写回文件：这样即使不预热，
    # 下一轮直接用文件里的 cookie 也是有效的（避免"必须先预热"的隐性依赖）。
    rotated = False
    try:
        new_skey = next((c.value for c in jar if c.name == "wr_skey"), None)
        old_skey = None
        if isinstance(raw, list):
            old_skey = next((str(c.get("value")) for c in raw if c.get("name") == "wr_skey"), None)
        if new_skey and new_skey != old_skey and isinstance(raw, list):
            for c in raw:
                if c.get("name") == "wr_skey":
                    c["value"] = new_skey
            _atomic_write_cookie(raw)
            rotated = True
    except Exception as e:  # noqa: BLE001 — 落盘失败不影响本次探测结论
        logger.warning("写回轮换后的 skey 失败：%s", str(e)[:80])

    return {"ok": True, "code": ec, "mp": mp_id, "warmed": warmed, "skey_rotated": rotated,
            "reason": f"有效（列表 + 正文都通），最新一篇：{title}"}


def _atomic_write_cookie(cookies: list) -> None:
    """原子写回 cookie 文件（先写 .tmp 再 os.replace），避免采集中途读到半截 JSON。"""
    p = cookie_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cookies, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def status(check: bool = False) -> dict:
    """Cookie 当前状态。`check=True` 会真的联网探一次（约 1 秒）。"""
    raw = load_raw()
    p = cookie_path()
    info = {
        "exists": raw is not None,
        "path": str(p),
        "n_cookies": len(raw) if isinstance(raw, list) else (1 if raw else 0),
        "updated_at": (datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds")
                       if p.exists() else None),
        "valid": None,
        "reason": "",
    }
    if raw is None:
        info["reason"] = "未配置 Cookie"
        info["valid"] = False
        return info
    if check:
        pr = probe(raw)
        info["valid"] = pr["ok"]
        info["reason"] = pr["reason"]
        info["code"] = pr.get("code")
    return info


# 关键字段：wr_vid（用户 ID）+ wr_skey（会话密钥）。这两个是 **HttpOnly**，
# `document.cookie` 读不到 —— 2026-11-10 实测用户按旧提示复制，拿到的 8 条里
# 正好缺这两个，服务端直接 HTTP 401。必须在保存前挡住，并给出正确的复制路径。
REQUIRED = ("wr_vid", "wr_skey")


def save(text: str) -> dict:
    """保存新 Cookie 并立即验证。"""
    cookies = parse_cookie(text)
    names = {c["name"] for c in cookies}
    missing = [k for k in REQUIRED if k not in names]
    if missing:
        raise ValueError(
            f"Cookie 不完整，缺 {'、'.join(missing)}。这两个是 HttpOnly，"
            f"`document.cookie` 读不到它们。请改用："
            f"F12 → Network（网络）→ 刷新页面 → 点任意 weread.qq.com 请求 → "
            f"Headers → Request Headers 里的 Cookie，整串复制。"
        )
    p = cookie_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    # 原子写：先写临时文件再替换，避免采集中途读到半截 JSON
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cookies, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)
    logger.info("Cookie 已更新：%d 条", len(cookies))

    pr = probe(cookies)
    return {
        "ok": True,
        "saved": len(cookies),
        "valid": pr["ok"],
        "reason": pr["reason"],
        "code": pr.get("code"),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
