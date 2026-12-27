"""Reference data for the private portfolio page. Amounts stay in the browser."""
from __future__ import annotations

import math
import sqlite3
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.datahub.industry_map import SW_L1, to_sw_l1
from app.database import get_db
from app.models import AdjFactorDaily, EtfDailyBar, IndexKlineDaily, KlineDaily, Stock
from app.routers.rotation import research_db

router = APIRouter(prefix="/personal", tags=["personal"])


class Asset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(pattern=r"^[0-9]{6}$")
    kind: Literal["股票", "ETF", "基金"]


class RequestData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assets: list[Asset] = Field(max_length=150)
    day: date


def valid(value):
    return value is not None and math.isfinite(value) and value > 0


def exposure(conn, ticker, cutoff):
    if not conn:
        return {}, None
    try:
        rows = conn.execute(
            "SELECT industry,total_w,end_date FROM fund_industry_exposure "
            "WHERE ts_code=? AND end_date=(SELECT MAX(end_date) FROM fund_industry_exposure "
            "WHERE ts_code=? AND end_date<=?)", (ticker, ticker, cutoff)
        ).fetchall()
    except sqlite3.Error:
        return {}, None
    weights = {n: v/100 for n,v,_ in rows if n in SW_L1 and valid(v)}
    if sum(weights.values()) > 1.000001:
        return {}, None
    return weights, rows[0][2] if rows else None


@router.post("/reference")
def reference(req: RequestData, db: Session = Depends(get_db)):
    cap = min(req.day, date.today())
    cutoff = cap.strftime("%Y%m%d")
    market = IndexKlineDaily
    dates = list(reversed(db.execute(
        select(market.trade_date, market.close).where(
            market.symbol == "sh000300", market.trade_date <= cap
        ).order_by(market.trade_date.desc()).limit(121)
    ).all()))
    days = [d.strftime("%Y%m%d") for d,_ in dates]
    floor = dates[0][0] if dates else cap
    result = {}
    sw = {}
    warnings = []
    conn = None
    try:
        try:
            conn = sqlite3.connect(research_db().resolve().as_uri()+"?mode=ro", uri=True, timeout=4)
            if days:
                for n,d,v in conn.execute(
                    "SELECT industry,trade_date,close FROM sw_industry_daily WHERE trade_date BETWEEN ? AND ?",
                    (days[0], days[-1])
                ):
                    if n in SW_L1 and valid(v):
                        sw.setdefault(n, {})[str(d)] = v
        except sqlite3.Error:
            warnings.append("研究库或申万日线不可用，相关结果留空。")
        if not days:
            warnings.append("缺少沪深300日线，无法对齐收益。")
        for item in req.assets:
            code = item.code
            key = item.kind + code
            if key in result:
                continue
            prices = {}
            weights, period = {}, None
            if item.kind == "股票":
                sym = ("sh" if code.startswith("6") else "bj" if code.startswith(("4","8","92")) else "sz") + code
                raw = db.scalar(select(Stock.industry).where(Stock.symbol == sym))
                industry = to_sw_l1(raw)
                if industry not in SW_L1 and raw in SW_L1:
                    industry = raw
                if industry in SW_L1:
                    weights = {industry: 1}
                k, a = KlineDaily, AdjFactorDaily
                pairs = db.execute(select(k.trade_date, k.close*a.adj_factor).join(
                    a,(a.symbol==k.symbol)&(a.trade_date==k.trade_date)
                ).where(k.symbol==sym,k.adj=="none",k.trade_date.between(floor,cap)))
                prices = {d.strftime("%Y%m%d"):v for d,v in pairs if valid(v)}
            else:
                fund = code+".OF"
                weights, period = exposure(conn, fund, cutoff)
                if conn and days:
                    try:
                        prices = {str(d):v for d,v in conn.execute(
                            "SELECT nav_date,adj_nav FROM fund_nav_daily WHERE ts_code=? AND nav_date BETWEEN ? AND ?",
                            (fund, days[0], days[-1])
                        ) if valid(v)}
                    except sqlite3.Error:
                        pass
                if item.kind=="ETF" and not prices and days:
                    e = EtfDailyBar
                    ts = code + (".SH" if code.startswith("5") else ".SZ")
                    changes = {d.strftime("%Y%m%d"):v for d,v in db.execute(
                        select(e.trade_date,e.pct_chg).where(e.symbol==ts,e.trade_date.between(floor,cap))
                    ) if v is not None and math.isfinite(v) and v > -100}
                    if changes:
                        result[key] = dict(weights=weights, period=period, source="ETF场内涨跌幅",
                                           returns=[changes[d]/100 if d in changes else None for d in days[1:]])
                        continue
            prices_list = [prices.get(d) for d in days]
            result[key] = dict(weights=weights, period=period,
                               source="股票复权价" if item.kind=="股票" else "基金复权净值",
                               returns=returns(prices_list))
        return dict(days=days[1:], market=returns([v for _,v in dates]), assets=result,
                    industries={n:returns([s.get(d) for d in days]) for n,s in sw.items()},
                    warnings=warnings, universe=SW_L1)
    finally:
        if conn:
            conn.close()


def returns(values):
    return [v/u-1 if valid(u) and valid(v) else None for u,v in zip(values,values[1:])]


@router.get("/observation")
def observation(industry: str, locked: date, db: Session = Depends(get_db), strict: bool = False):
    """Evaluate only the first 21 close-to-close intervals after registration."""
    from datetime import datetime, timezone, timedelta
    from fastapi import HTTPException
    today = datetime.now(timezone(timedelta(hours=8))).date()
    if industry not in SW_L1 or locked > today:
        raise HTTPException(422, "行业或登记日无效")
    if strict:
        return verified_window(db,industry,locked,today)
    m = IndexKlineDaily
    dates = db.scalars(select(m.trade_date).where(
        m.symbol == "sh000300", m.trade_date > locked, m.trade_date < today
    ).order_by(m.trade_date).limit(22)).all()
    if len(dates) < 22:
        return dict(state="观察中", count=max(0,len(dates)-1))
    frame = reference(RequestData(day=dates[-1], assets=[]), db)
    series = frame["industries"].get(industry, [])[-21:]
    market = frame["market"][-21:]
    if (frame["days"][-21:] != [d.strftime("%Y%m%d") for d in dates[1:]]
            or len(series)!=21 or None in series+market):
        return dict(state="缺行情")
    import math
    return dict(state="已到期", start=dates[0], end=dates[-1],
                stock=math.prod(1+x for x in series)-1,
                market=math.prod(1+x for x in market)-1)

def verified_window(db, industry, locked, today):
    """V21 uses the first 22 official sessions, never the first 22 available quotes."""
    from contextlib import closing
    from datetime import timedelta
    from app.sw_guard import connect, key, Stop
    if locked >= today-timedelta(days=1):
        return dict(state="观察中",count=0)
    days=[]
    try:
        with closing(connect(research_db())) as conn:
            conn.execute("begin")
            cal=dict(conn.execute("select day,opened from sw_calendar20 where day>? and day<? order by day limit 100",
                                  (key(locked),key(today))))
            d=locked+timedelta(days=1)
            while d<today and len(days)<22:
                if len(cal)==0 or cal.get(key(d)) not in (0,1):
                    return dict(state="日历待核验",count=max(len(days)-1,0))
                if cal[key(d)]:
                    days.append(d)
                d+=timedelta(days=1)
            if len(days)<22:
                return dict(state="观察中",count=max(len(days)-1,0))
            values=conn.execute("select trade_date,close from sw_industry_daily where industry=? and trade_date between ? and ? order by trade_date",
                                (industry,key(days[0]),key(days[-1]))).fetchall()
    except (sqlite3.Error,Stop):
        return dict(state="研究库或日历待核验")
    m=IndexKlineDaily
    quotes=db.execute(select(m.trade_date,m.close).where(m.symbol=="sh000300",
        m.trade_date.between(days[0],days[-1])).order_by(m.trade_date)).all()
    if ([d for d,_ in values]!=[key(d) for d in days] or [d for d,_ in quotes]!=days
            or any(not isinstance(v,(int,float)) or not valid(v) for _,v in values+quotes)):
        return dict(state="缺行情",start=days[0],end=days[-1])
    return dict(state="已到期",start=days[0],end=days[-1],count=21,
                stock=values[-1][1]/values[0][1]-1,market=quotes[-1][1]/quotes[0][1]-1)
