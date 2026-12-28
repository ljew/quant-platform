"""Tushare -> TSP 自定义数据源 HTTP 桥接。

TSP 的 GenericHTTPProvider 会 POST {"symbols": [...], "start_time": ..., "end_time": ...}
到本服务；这里转成 Tushare Pro API 调用并按 TSP 内部契约返回。

契约（docs/plugin-development.md §内部数据契约）：
- symbol: 带后缀 600519.SH / 000001.SZ
- volume: 手（Tushare daily.vol 就是手，直接透传）
- amount: 元
- 日K OHLC: 不复权原始价
- adj_factor: ex_factor 为单事件比值（非累积），由累积因子相邻相除得到

端点：
  POST /daily       -> {"data": [{symbol,date,open,high,low,close,volume,amount}, ...]}
  POST /adj_factor  -> {"data": [{symbol,trade_date,ex_factor}, ...]}
  POST /minute /full_minute -> {"data": [{symbol,datetime,open,high,low,close,volume,amount}, ...]}
  GET  /health
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.request
from collections import deque
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TUSHARE_API = "https://api.tushare.pro"

# 清代理：WorkBuddy 会话注入的 HTTP(S)_PROXY 会话结束即失效，常驻进程若继承它
# 会全部 Connection refused（2026-12-25 TSP 分钟同步连续失败的根因）。
for _k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
    os.environ.pop(_k, None)
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

# 从老刘已存凭据读取（不硬编码）
def _load_token() -> str:
    p = "/Users/happyljew/quant-platform/.env"
    for line in open(p, encoding="utf-8"):
        m = re.match(r"^QUANT_TUSHARE_TOKEN=(.+)$", line.strip())
        if m:
            return m.group(1).strip().strip('"\'')
    raise RuntimeError("Tushare token not found")

TOKEN = _load_token()
_lock = threading.Lock()
_last_call = 0.0
MIN_INTERVAL = 0.15  # Tushare 限流保护


def tushare(api_name: str, params: dict, fields: str, *, retry_limit: bool = True) -> list[dict]:
    global _last_call
    import time
    with _lock:
        gap = MIN_INTERVAL - (time.time() - _last_call)
        if gap > 0:
            time.sleep(gap)
        body = json.dumps({
            "api_name": api_name, "token": TOKEN,
            "params": params, "fields": fields,
        }).encode()
        req = urllib.request.Request(
            TUSHARE_API, data=body, headers={"Content-Type": "application/json"}
        )
        for attempt in range(5):
            _last_call = time.time()
            try:
                with _OPENER.open(req, timeout=60) as r:
                    payload = json.load(r)
            except Exception as exc:  # noqa: BLE001
                if attempt < 4:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise RuntimeError(f"tushare {api_name} http error: {exc}") from exc
            if payload.get("code") == 0:
                break
            msg = str(payload.get("msg") or "")
            if retry_limit and attempt < 4 and ("频率" in msg or "超限" in msg or payload.get("code") in (40203,)):
                time.sleep(3.0 * (attempt + 1))
                continue
            raise RuntimeError(f"tushare {api_name} error: {msg}")
        else:
            raise RuntimeError(f"tushare {api_name} exhausted retries")
    data = payload.get("data") or {}
    cols = data.get("fields") or []
    return [dict(zip(cols, row)) for row in (data.get("items") or [])]


def fmt_date(v) -> str:
    """TSP 请求里的日期是 YYYY-MM-DD；Tushare 返回的是 YYYYMMDD。

    两个方向都要用：请求参数需要紧凑格式，返回的 date/trade_date 需要带横线格式。
    """
    s = str(v)
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s[:10]
    if len(s) >= 8 and s[:8].isdigit():
        d = s[:8]
        return f"{d[:4]}-{d[4:6]}-{d[6:8]}"
    return s


def compact(v) -> str:
    """Tushare 请求参数用紧凑格式 YYYYMMDD。"""
    return fmt_date(v).replace("-", "")


def handle_daily(req: dict) -> dict:
    symbols = req.get("symbols") or []
    if isinstance(symbols, str):
        symbols = [s for s in symbols.split(",") if s]
    start = fmt_date(req.get("start_time") or "")
    end = fmt_date(req.get("end_time") or "")
    if not symbols or not start or not end:
        return {"data": []}
    # 逐只传 ts_code：不带过滤时 Tushare 单次上限 6000 行，多标的/长区间会截断。
    rows = []
    for sym in dict.fromkeys(symbols):
        rows.extend(tushare(
            "daily",
            {"ts_code": sym, "start_date": compact(start), "end_date": compact(end)},
            "ts_code,trade_date,open,high,low,close,vol,amount",
        ))
    out = []
    for r in rows:
        out.append({
            "symbol": r["ts_code"],
            "date": fmt_date(r["trade_date"]),
            "open": r.get("open"), "high": r.get("high"),
            "low": r.get("low"), "close": r.get("close"),
            "volume": r.get("vol"),      # Tushare vol 单位已是手，直接透传
            "amount": (float(r["amount"]) * 1000) if r.get("amount") is not None else None,  # 千元 -> 元
        })
    return {"data": out}


def handle_adj(req: dict) -> dict:
    symbols = req.get("symbols") or []
    if isinstance(symbols, str):
        symbols = [s for s in symbols.split(",") if s]
    start = fmt_date(req.get("start_time") or "")
    end = fmt_date(req.get("end_time") or "")
    if not symbols or not start or not end:
        return {"data": []}
    wanted = set(symbols)
    # 多拿一年历史，保证区间首个交易日的单事件因子可算
    y = int(start[:4]) - 1
    wider_start = f"{y:04d}{start[4:]}"
    # 必须逐只传 ts_code：不带过滤时 Tushare 最多返回 6000 行（全市场当日），
    # 目标标的会被截断，导致因子序列缺失。
    rows = []
    for sym in sorted(wanted):
        rows.extend(tushare("adj_factor",
                            {"ts_code": sym, "start_date": compact(wider_start), "end_date": compact(end)},
                            "ts_code,trade_date,adj_factor"))
    by_sym: dict[str, list] = {}
    for r in rows:
        by_sym.setdefault(r["ts_code"], []).append(r)
    out = []
    for sym, series in by_sym.items():
        if sym not in wanted:
            continue
        series.sort(key=lambda x: x["trade_date"])
        prev = None
        for r in series:
            cur = float(r["adj_factor"])
            d = fmt_date(r["trade_date"])
            if prev is not None:
                ratio = cur / prev if prev else 1.0
                if abs(ratio - 1.0) > 1e-9 and start <= d <= end:
                    out.append({"symbol": sym, "trade_date": d, "ex_factor": ratio})
            prev = cur
    return {"data": out}


def _parse_dt(v) -> datetime | None:
    if v is None:
        return None
    s = str(v).strip().replace("T", " ")
    if not s:
        return None
    for fmt, n in (("%Y-%m-%d %H:%M:%S", 19), ("%Y-%m-%d %H:%M", 16), ("%Y-%m-%d", 10)):
        try:
            return datetime.strptime(s[:n], fmt)
        except ValueError:
            continue
    return None


def _norm_code(s: str) -> str:
    s = str(s).strip().upper()
    if "." in s:
        code, _, mkt = s.partition(".")
        if mkt not in ("SH", "SZ", "BJ") and code in ("SH", "SZ", "BJ"):
            return mkt + "." + code
        return s
    if len(s) == 8 and s[:2] in ("SH", "SZ", "BJ") and s[2:].isdigit():
        return s[2:] + "." + s[:2]
    if len(s) == 6 and s.isdigit():
        return s + (".SH" if s[0] in "569" else ".SZ" if s[0] in "023" else ".BJ")
    return s


_cal_cache: dict[int, set[str]] = {}
_cal_lock = threading.Lock()


def _open_days_in_year(year: int) -> set[str] | None:
    with _cal_lock:
        if year in _cal_cache:
            return _cal_cache[year]
    try:
        rows = tushare("trade_cal", {"exchange": "SSE", "start_date": f"{year}0101",
                                     "end_date": f"{year}1231", "is_open": "1"}, "cal_date")
        days = {str(r["cal_date"]) for r in rows}
    except Exception:
        days = None
    with _cal_lock:
        if days is not None:
            _cal_cache[year] = days
    return days


def _is_trading_day(d) -> bool:
    if d.weekday() >= 5:
        return False
    days = _open_days_in_year(d.year)
    if days is None:
        return True  # 日历接口失败时退化为「工作日即交易日」
    return d.strftime("%Y%m%d") in days


def _chunks(seq: list, n: int):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


# ---------------------------------------------------------------------------
# Tushare rt_min 实时分钟 (盘中最新一根闭合 1min bar)
# 实测账号限额：5次/分钟 且 10次/小时（错误信息 "频率超限(10次/小时)"）。
# 策略：单进程节流 + 每小时硬上限 + 失败冷却 + 当日按标的内存累积 + 磁盘落盘，
# 配额不允许时直接返回已累积的 buffer（不空转打 Tushare）。
# ---------------------------------------------------------------------------
_RT_ENABLED = os.environ.get("RT_MIN_ENABLED", "1") != "0"
_RT_MIN_INTERVAL = float(os.environ.get("RT_MIN_MIN_INTERVAL", "12.5"))   # <5次/分钟 留余量
_RT_CACHE_TTL = float(os.environ.get("RT_MIN_CACHE_TTL", "55"))           # 同一标的刷新间隔(≈1根/分钟)
_RT_HOURLY_LIMIT = int(os.environ.get("RT_MIN_HOURLY_LIMIT", "8"))        # 账户上限 10次/小时
_RT_MAX_BATCH = int(os.environ.get("RT_MIN_MAX_BATCH", "300"))            # 单次最多 300 只
_RT_COOLDOWN_MIN = float(os.environ.get("RT_MIN_COOLDOWN_MIN", "65"))
_RT_COOLDOWN_HOUR = float(os.environ.get("RT_MIN_COOLDOWN_HOUR", "900"))
_RT_BUFFER_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rt_min_buffer.json")

_rt_lock = threading.Lock()
_rt_state = {
    "last_call": 0.0,
    "call_times": deque(),
    "cooldown_until": 0.0,
    "last_error": None,
    "last_ok_at": None,
    "calls_ok": 0,
}
# {date: {symbol: {datetime: TSP contract row}}}
_rt_buffer: dict = {}
_rt_fetched: dict = {}


def _rt_today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _rt_load_buffer() -> None:
    try:
        with open(_RT_BUFFER_PATH, encoding="utf-8") as f:
            data = json.load(f)
        day = _rt_today_str()
        if isinstance(data, dict) and isinstance(data.get(day), dict):
            _rt_buffer[day] = data[day]
    except Exception:
        pass


def _rt_save_buffer_locked() -> None:
    try:
        day = _rt_today_str()
        tmp = _RT_BUFFER_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({day: _rt_buffer.get(day, {})}, f, ensure_ascii=False)
        os.replace(tmp, _RT_BUFFER_PATH)
    except Exception:
        pass


def _rt_slot_available(now: float) -> tuple:
    if not _RT_ENABLED:
        return False, "disabled"
    if now < _rt_state["cooldown_until"]:
        return False, "cooldown(%ds)" % int(_rt_state["cooldown_until"] - now)
    times = _rt_state["call_times"]
    while times and now - times[0] >= 3600:
        times.popleft()
    if len(times) >= _RT_HOURLY_LIMIT:
        return False, "hourly_quota"
    if now - _rt_state["last_call"] < _RT_MIN_INTERVAL:
        return False, "pace"
    return True, ""


def _rt_min_call(symbols: list, freq: str = "1MIN") -> tuple:
    """调用一次 Tushare rt_min，返回 (parsed_rows, error)。"""
    with _rt_lock:
        now = time.time()
        ok, why = _rt_slot_available(now)
        if not ok:
            return [], why
        _rt_state["last_call"] = now
    try:
        rows = tushare(
            "rt_min",
            {"ts_code": ",".join(symbols), "freq": freq},
            "ts_code,freq,time,open,close,high,low,vol,amount",
            retry_limit=False,
        )
    except Exception as e:
        msg = str(e)
        with _rt_lock:
            _rt_state["last_error"] = msg
            if "频率超限" in msg or "40203" in msg:
                if "小时" in msg:
                    _rt_state["cooldown_until"] = time.time() + _RT_COOLDOWN_HOUR
                elif "分钟" in msg:
                    _rt_state["cooldown_until"] = time.time() + _RT_COOLDOWN_MIN
                else:
                    _rt_state["cooldown_until"] = time.time() + _RT_COOLDOWN_MIN
        return [], msg
    now = time.time()
    parsed = []
    for r in rows:
        t = _parse_dt(r.get("time"))
        if t is None:
            continue
        vol = r.get("vol")
        parsed.append({
            "symbol": r.get("ts_code"),
            "datetime": t.strftime("%Y-%m-%d %H:%M:%S"),
            "open": r.get("open"),
            "high": r.get("high"),
            "low": r.get("low"),
            "close": r.get("close"),
            "volume": (float(vol) / 100.0) if vol is not None else None,  # 股 -> 手
            "amount": r.get("amount"),
        })
    with _rt_lock:
        _rt_state["last_error"] = None
        _rt_state["last_ok_at"] = now
        _rt_state["calls_ok"] += 1
        _rt_state["call_times"].append(now)
        day = _rt_today_str()
        buf = _rt_buffer.setdefault(day, {})
        for row in parsed:
            buf.setdefault(row["symbol"], {})[row["datetime"]] = row
        for s in symbols:
            _rt_fetched[s] = now  # 停牌等无行也记，避免刷调用
        for d in [d for d in list(_rt_buffer) if d != day]:
            _rt_buffer.pop(d, None)
        _rt_save_buffer_locked()
    return parsed, None


def _rt_ensure(symbols: list, force: bool = False) -> None:
    """为过期/缺失的标的拉一次 rt_min；配额/节奏不允许时静默返回缓存。"""
    now = time.time()
    with _rt_lock:
        stale = [s for s in symbols if force or (now - _rt_fetched.get(s, 0.0)) >= _RT_CACHE_TTL]
    if not stale:
        return
    with _rt_lock:
        ok, _why = _rt_slot_available(time.time())
    if not ok:
        return
    for chunk in _chunks(stale, _RT_MAX_BATCH):
        _rows, err = _rt_min_call(chunk)
        if err:
            break


def handle_rt_min(req: dict) -> dict:
    """返回当日累积的实时分钟 buffer（可按 start/end 过滤），按需触发 rt_min 调用。"""
    symbols = req.get("symbols") or []
    if isinstance(symbols, str):
        symbols = [s for s in symbols.split(",") if s.strip()]
    symbols = list(dict.fromkeys(_norm_code(s) for s in symbols if str(s).strip()))
    if not symbols:
        return {"data": []}
    if req.get("force"):
        _rt_ensure(symbols, force=True)
    else:
        _rt_ensure(symbols)
    day = _rt_today_str()
    start = _parse_dt(req.get("start_time"))
    end = _parse_dt(req.get("end_time"))
    with _rt_lock:
        buf = {s: dict(_rt_buffer.get(day, {}).get(s, {})) for s in symbols}
    out = []
    for s in symbols:
        for dt, row in buf[s].items():
            t = _parse_dt(dt)
            if t is None:
                continue
            if start is not None and t < start:
                continue
            if end is not None and t > end:
                continue
            out.append(row)
    out.sort(key=lambda x: (x["symbol"], x["datetime"]))
    return {"data": out}


def rt_status() -> dict:
    now = time.time()
    with _rt_lock:
        times = [t for t in _rt_state["call_times"] if now - t < 3600]
        day = _rt_today_str()
        buf = _rt_buffer.get(day, {})
        return {
            "enabled": _RT_ENABLED,
            "hourly_limit": _RT_HOURLY_LIMIT,
            "calls_last_hour": len(times),
            "calls_ok_total": _rt_state["calls_ok"],
            "last_call_ago_s": round(now - _rt_state["last_call"], 1) if _rt_state["last_call"] else None,
            "last_ok_at": _rt_state["last_ok_at"],
            "cooldown_remaining_s": max(0.0, round(_rt_state["cooldown_until"] - now, 1)),
            "last_error": _rt_state["last_error"],
            "min_interval_s": _RT_MIN_INTERVAL,
            "cache_ttl_s": _RT_CACHE_TTL,
            "buffer_date": day,
            "buffer_symbols": len(buf),
            "buffer_bars": sum(len(v) for v in buf.values()),
            "fetched_symbols": len(_rt_fetched),
        }


def handle_minute(req: dict, allow_rt: bool = True) -> dict:
    """TSP minute / full_minute 数据集 -> Tushare stk_mins(1min, 盘后发布)。

    TSP 契约: symbol, datetime(北京墙钟), open, high, low, close, volume(手), amount(元)
    Tushare stk_mins: vol 单位股、amount 单位元，trade_time 为北京墙钟。
    单次调用最多返回 8000 行 -> 每批 <= 30 只 / 单日（30*241=7230），按交易日循环。
    """
    symbols = req.get("symbols") or []
    if isinstance(symbols, str):
        symbols = [s for s in symbols.split(",") if s.strip()]
    symbols = list(dict.fromkeys(_norm_code(s) for s in symbols if str(s).strip()))
    start = _parse_dt(req.get("start_time"))
    end = _parse_dt(req.get("end_time"))
    if not symbols or start is None or end is None or start > end:
        return {"data": []}
    # 只给日期（00:00:00）时展开成全天窗口
    if (start.hour, start.minute, start.second) == (0, 0, 0):
        start = start.replace(hour=9, minute=20)
    if (end.hour, end.minute, end.second) == (0, 0, 0):
        end = end.replace(hour=15, minute=30)

    days = []
    d = start.date()
    last = end.date()
    while d <= last:
        if _is_trading_day(d):
            days.append(d)
        d += timedelta(days=1)
    if not days:
        return {"data": []}

    out: list[dict] = []
    use_rt = False
    today = datetime.now().date()
    now_dt = datetime.now()
    if (
        _RT_ENABLED
        and allow_rt
        and today in days
        and len(symbols) <= _RT_MAX_BATCH
        and _is_trading_day(now_dt.date())
        and now_dt >= now_dt.replace(hour=9, minute=15, second=0, microsecond=0)
        and now_dt <= now_dt.replace(hour=17, minute=30, second=0, microsecond=0)
    ):
        # 盘中至盘后 stk_mins 落地前：当日走 rt_min（最新闭合 bar + 内存累积）；历史日仍走 stk_mins
        use_rt = True
        days = [d for d in days if d != today]
    for chunk in _chunks(symbols, 30):
        codes = ",".join(chunk)
        for day in days:
            rows = tushare(
                "stk_mins",
                {"ts_code": codes, "freq": "1min",
                 "start_date": f"{day.isoformat()} 09:00:00",
                 "end_date": f"{day.isoformat()} 15:30:00"},
                "ts_code,trade_time,open,high,low,close,vol,amount",
            )
            for r in rows:
                t = _parse_dt(r.get("trade_time"))
                if t is None or t < start or t > end:
                    continue
                vol = r.get("vol")
                out.append({
                    "symbol": r.get("ts_code"),
                    "datetime": t.strftime("%Y-%m-%d %H:%M:%S"),
                    "open": r.get("open"), "high": r.get("high"),
                    "low": r.get("low"), "close": r.get("close"),
                    "volume": (float(vol) / 100.0) if vol is not None else None,  # 股 -> 手
                    "amount": r.get("amount"),
                })
    if use_rt:
        rt_end = min(end, now_dt.replace(hour=15, minute=5, second=0, microsecond=0))
        rt_req = {
            "symbols": symbols,
            "start_time": start.strftime("%Y-%m-%d %H:%M:%S"),
            "end_time": rt_end.strftime("%Y-%m-%d %H:%M:%S"),
        }
        out.extend(handle_rt_min(rt_req).get("data") or [])
    out.sort(key=lambda x: (x["symbol"], x["datetime"]))
    return {"data": out}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/health"):
            self._json({"ok": True, "source": "tushare"})
        elif self.path.startswith("/rt_status"):
            self._json(rt_status())
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            req = json.loads(self.rfile.read(n) or b"{}")
            if self.path.startswith("/daily"):
                self._json(handle_daily(req))
            elif self.path.startswith("/adj_factor"):
                self._json(handle_adj(req))
            elif self.path.startswith("/full_minute"):
                # 全市场分钟同步/刷新保持盘后 stk_mins 口径，不消耗 rt_min 配额
                self._json(handle_minute(req, allow_rt=False))
            elif self.path.startswith("/minute"):
                self._json(handle_minute(req))
            elif self.path.startswith("/rt_min") or self.path.startswith("/realtime_minute"):
                self._json(handle_rt_min(req))
            else:
                self._json({"error": "not found"}, 404)
        except Exception as e:
            self._json({"error": str(e)}, 500)


_rt_load_buffer()

if __name__ == "__main__":
    port = int(os.environ.get("BRIDGE_PORT", "3099"))
    print(f"tushare bridge on 0.0.0.0:{port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
