"""SW2021 dashboard and explicit local repair of missing industry closes."""
from __future__ import annotations

import json
import math
import os
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

from fastapi import APIRouter, HTTPException

from app.core.datahub.industry_map import SW_L1

router = APIRouter(prefix="/rotation", tags=["industry rotation"])
ROOT = Path(__file__).resolve().parents[3]
WINDOWS = (5, 20, 60, 120)


def research_db() -> Path:
    configured = os.getenv("QUANT_RESEARCH_DB") or os.getenv("QUANT_FUND_DB")
    if configured:
        return Path(configured).expanduser()
    default = Path("/data/fund_research.db")
    return default if default.is_file() else ROOT / "data/fund_research.db"


def snapshot(db: Path, as_of: date | None, period: int) -> dict:
    if period not in WINDOWS:
        raise HTTPException(422, "仅支持 5、20、60、120 个交易日")
    if not db.is_file():
        raise HTTPException(503, "未找到研究库，请检查 QUANT_RESEARCH_DB 或 data/fund_research.db。")
    cap = (as_of or date.today()).strftime("%Y%m%d")
    try:
        with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as conn:
            conn.execute("BEGIN")
            latest = conn.execute("SELECT max(trade_date) FROM sw_industry_daily").fetchone()[0]
            raw = conn.execute(
                "SELECT industry, trade_date, close FROM sw_industry_daily "
                "WHERE trade_date IN (SELECT DISTINCT trade_date FROM sw_industry_daily "
                "WHERE trade_date <= ? ORDER BY trade_date DESC LIMIT 181) ORDER BY trade_date",
                (cap,),
            ).fetchall()
    except sqlite3.Error as exc:
        raise HTTPException(503, "无法读取 sw_industry_daily，请核对研究库、表结构和读权限。") from exc
    if not raw:
        raise HTTPException(404, "所选日期之前没有申万行业日线，请核对日期或研究库。")
    days = sorted({str(r[1]) for r in raw})
    prices = {name: {} for name in SW_L1}
    for name, day, close in raw:
        if name in prices and isinstance(close, (int, float)) and math.isfinite(close) and close > 0:
            prices[name][str(day)] = close
    def iso(day):
        return f"{day[:4]}-{day[4:6]}-{day[6:]}"

    rows = []
    for name, series in prices.items():
        p = [series.get(day) for day in days]

        def change(length, offset=0):
            vals = p[len(p)-offset-length-1:len(p)-offset]
            return vals[-1] / vals[0] - 1 if len(vals) == length+1 and None not in vals else None

        ma = sum(p[-120:])/120 if len(p) >= 120 and None not in p[-120:] else None
        rows.append(dict(name=name, close=p[-1], returns={w: change(w) for w in WINDOWS},
                         prior=change(period, 5), above=p[-1] > ma if ma else None,
                         series=p[-max(61,period+1):]))
    def ranks(key):
        valid = [key(r) for r in rows if key(r) is not None]
        return {r["name"]: 1+sum(v > key(r) for v in valid) for r in rows if key(r) is not None}

    current = ranks(lambda r: r["returns"][period])
    old = ranks(lambda r: r["prior"])
    for r in rows:
        name = r["name"]
        r["rank"] = current.get(name)
        r["delta"] = old[name]-current[name] if name in current and name in old else None
    rows.sort(key=lambda r: r["rank"] or 99)
    return dict(asOf=iso(days[-1]), latest=iso(str(latest)), period=period, rows=rows,
                dates=[iso(day) for day in days[-max(61,period+1):]], previous=iso(days[-6]) if len(days)>5 else None,
                source="sw_industry_daily")


@router.get("")
def rotation(as_of: date | None = None, period: int = 20):
    from app import sw_guard
    path=research_db()
    result=snapshot(path, as_of, period)
    if as_of is None:
        result["quality"]=sw_guard.status(path)
        if result["asOf"].replace("-","")!=result["quality"].get("expected"):
            result["quality"]["ok"]=False
    return result


@router.get("/archive")
def archive():
    # Optional local research export. Never merge a past model score into a live quote.
    path = score_folder() / "rotation_scores.json"
    if not path.is_file():
        raise HTTPException(404, "尚未安装观澜月末评分快照。日线轮动功能不依赖该文件。")
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        names = obj["names"]
        assert_names = set(names) <= set(SW_L1) and len(set(names)) == len(names)
        if not assert_names or not obj["months"]:
            raise ValueError
        result = []
        for m in obj["months"]:
            if date.fromisoformat(m["date"]).isoformat()!=m["date"] or (result and m["date"]<=result[-1]["date"]):
                raise ValueError
            if m.get("trade") and date.fromisoformat(m["trade"])<=date.fromisoformat(m["date"]):
                raise ValueError
            rows = []
            ids=set()
            for r in m["rows"]:
                if type(r["id"]) is not int or not 0<=r["id"]<len(names) or r["id"] in ids or names[r["id"]]=="综合":
                    raise ValueError
                ids.add(r["id"])
                if not isinstance(r["miss"],str) or len(r["miss"])!=5 or set(r["miss"])-set("01"):
                    raise ValueError
                if len(r["f"]) != 5 or not all(math.isfinite(x) for x in [r["s"], *r["f"]]):
                    raise ValueError
                rows.append(dict(name=names[r["id"]], score=r["s"], factors=r["f"], miss=r["miss"]))
            result.append(dict(date=m["date"],trade=m.get("trade"), rows=sorted(rows, key=lambda x: -x["score"])))
        return result
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        raise HTTPException(422, "评分快照格式异常，请核对数据。") from exc


@router.get("/health20")
def health20():
    from app import sw_guard
    return sw_guard.status(research_db())


from fastapi import Request
from pydantic import BaseModel, ConfigDict
from typing import Literal
from time import monotonic
import secrets
from threading import Lock


class Repair28(BaseModel):
    model_config=ConfigDict(extra="forbid")
    action: Literal["preview","apply"]
    ticket: str = ""


_pending = {}
_ticket_lock = Lock()


@router.post("/repair28")
def repair28(body: Repair28, request: Request):
    from app import sw_guard as g
    host=request.headers.get("host","")
    if (request.url.hostname not in ("localhost","127.0.0.1","::1")
            or request.headers.get("origin")!=f"{request.url.scheme}://{host}"
            or request.headers.get("content-type","").split(";")[0]!="application/json"):
        raise HTTPException(403,"请在 Quant 所在电脑用 http://127.0.0.1:8000 打开今日总览")
    path=research_db()
    try:
        if body.action=="preview":
            report=g.sync(path,g.today())
            with _ticket_lock:
                _pending.clear()
                ticket=secrets.token_urlsafe(24)
                _pending[ticket]=(monotonic()+600,report.pop("digest"))
            return dict(report,ticket=ticket)
        with _ticket_lock:
            preview=_pending.pop(body.ticket,None)
        if not preview or preview[0]<monotonic():
            raise HTTPException(409,"预检已过期或已使用，请重新在线核验")
        return g.sync(path,g.today(),apply=True,expected=preview[1])
    except g.Stop as exc:
        raise HTTPException(409,str(exc)) from None
    except (sqlite3.Error,OSError):
        raise HTTPException(503,"请检查研究库挂载、可用空间与读写权限") from None

def score_folder():
    return ROOT / "data/research"


@router.get("/review32")
def review32():
    from app import sw_guard,score32
    months=archive()
    from app.month33 import status
    result=score32.report(months,score_folder()/"factors32",research_db(),
                          sw_guard.cutoff(sw_guard.today()),sorted(set(SW_L1)-{"综合"}))
    result["collection"]=status(score_folder()/"factors32")
    return result


@router.get("/etf35")
def etf35(signal: date):
    from app import etf35 as paper,sw_guard
    try:
        return paper.run(signal.isoformat())
    except sw_guard.Stop as exc:
        return dict(status=str(exc),rows=[])
    except (sqlite3.Error,OSError,ValueError,KeyError,TypeError,AttributeError):
        return dict(status="请检查 ETF 研究文件、交易日历与本机数据表",rows=[])


@router.get("/continuous36")
def continuous36(signal: date, count: int=3):
    from app import continuous36 as paper,sw_guard
    try:
        return paper.run(signal.isoformat(),count)
    except sw_guard.Stop as exc:
        return dict(status=str(exc))
    except (sqlite3.Error,OSError,ValueError,KeyError,TypeError,AttributeError,ArithmeticError):
        return dict(status="请检查月度 ETF 文件、交易日历及价格字段")


class Account37(BaseModel):
    model_config=ConfigDict(extra="forbid")
    mode: Literal['create','run','enable','pause']
    capital: Literal[100000,500000,1000000]=100000
    bp: Literal[5,20]=5
    auto: bool=False


@router.get("/account37")
def read_account37():
    from app.account37 import view
    try:
        return view(score_folder())
    except (OSError,ValueError):
        raise HTTPException(503,'无法读取账本，请检查数据卷与备份')


@router.post("/account37")
def update_account37(body: Account37,request: Request):
    from app import account37,sw_guard
    host=request.headers.get('host','')
    if (request.url.hostname not in ('localhost','127.0.0.1','::1')
            or request.headers.get('origin')!=f'{request.url.scheme}://{host}'
            or request.headers.get('content-type','').split(';')[0]!='application/json'):
        raise HTTPException(403,'请在 Quant 所在电脑通过 http://127.0.0.1:8000 打开模拟账户')
    try:
        return account37.update(body.mode,body.capital,body.bp,body.auto)
    except sw_guard.Stop as exc:
        raise HTTPException(409,str(exc)) from None
    except (OSError,ValueError):
        raise HTTPException(503,'请检查模拟账本与数据卷权限') from None


@router.get("/attribution38")
def attribution38(end: date | None=None, count: int=1):
    from app import attribution38 as attribution,sw_guard
    try:
        return attribution.report(score_folder(),research_db(),end.isoformat() if end else None,count)
    except sw_guard.Stop as exc:
        return dict(issue=str(exc))
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError):
        return dict(issue='归因核验失败，请检查本机模拟账本和行情数据')


@router.get("/health39")
def health39():
    from app import health39 as health,sw_guard
    data=review32()
    return dict(health.report(score_folder(),research_db(),data['months'],
                              sw_guard.cutoff(sw_guard.today())),issues=data['issues'])


@router.get('/lab40')
def lab40(start: Literal['2015','2020','2023']='2015'):
    from app import lab40 as lab,sw_guard
    result={}
    try:
        result['history']=lab.compare(archive(),start)
    except sw_guard.Stop as exc:
        result['issue']=str(exc)
    except (KeyError,OSError,TypeError,IndexError,ValueError,HTTPException):
        result['issue']='请核对原归档、行业行情和版本'
    try:
        current=review32()
        result['forward']=lab.forward(score_folder(),current['months'])
        result['forward']['issues'].extend(current['issues'])
    except (HTTPException,ValueError,TypeError,OSError):
        result['forward']=dict(logs=[],issues=['本机前推记录不可用'])
    return result


@router.get('/allocation41')
def allocation41(start: Literal['2018','2020','2023']='2018', delay: int=0):
    from app import allocation41 as study,sw_guard
    try:
        return study.compare(archive(),start,delay)
    except sw_guard.Stop as exc:
        return dict(issue=str(exc))
    except (HTTPException,ValueError,TypeError,KeyError,IndexError,OSError,ArithmeticError):
        return dict(issue='归档或行情覆盖异常，暂停资产配置比较')


@router.get('/risk42')
def risk42(start: Literal['2018','2020','2023']='2018', delay: int=0):
    from app import risk42 as study,sw_guard
    try:
        return study.compare(archive(),start,delay)
    except sw_guard.Stop as exc:
        return dict(issue=str(exc))
    except (HTTPException,ValueError,TypeError,KeyError,IndexError,OSError,ArithmeticError):
        return dict(issue='风险窗口或历史归档异常，暂停对照')


@router.get('/enhance43')
def enhance43(start: Literal['2018','2020','2023']='2018', delay: int=0):
    from app import enhance43 as study,sw_guard
    try:
        return study.compare(archive(),start,delay)
    except sw_guard.Stop as exc:
        return dict(issue=str(exc))
    except (HTTPException,ValueError,TypeError,KeyError,IndexError,OSError,ArithmeticError):
        return dict(issue='风险窗口或历史归档异常，暂停对照')


@router.get('/budget44')
def budget44(start: Literal['2018','2020','2023']='2018', delay: int=0):
    from app import budget44 as study,sw_guard
    try:
        return study.compare(archive(),start,delay)
    except sw_guard.Stop as exc:
        return dict(issue=str(exc))
    except (HTTPException,ValueError,TypeError,KeyError,IndexError,OSError,ArithmeticError):
        return dict(issue='风险窗口或历史归档异常，暂停对照')


@router.get('/select45')
def select45(start: Literal['2018','2020','2023']='2018', delay: int=0):
    from app import select45 as study,sw_guard
    try:
        return study.compare(archive(),start,delay)
    except sw_guard.Stop as exc:
        return dict(issue=str(exc))
    except (HTTPException,ValueError,TypeError,KeyError,IndexError,OSError,ArithmeticError):
        return dict(issue='风险窗口或历史归档异常，暂停对照')
