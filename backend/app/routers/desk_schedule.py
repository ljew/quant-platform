"""Private research schedules. Data access is local, and contains no model or order calls."""
import calendar
import json
import logging
import math
import os
import re
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from time import perf_counter
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Boolean, DateTime, Integer, String, Text, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core import trading_calendar
from app.database import Base, SessionLocal, get_db
from app.models import QuoteSnapshot, EtfQuoteIntraday, NewsFeedItem, FundamentalsHistory
from app.routers import rotation

router = APIRouter(prefix="/desk-schedule", tags=["desk research"])
JOB = {
    "open": ("盘前简报", "08:30", "交易日"),
    "noon": ("午间观察", "11:35", "交易日"),
    "close": ("收盘复盘", "15:30", "交易日"),
    "risk": ("持仓公告与风险", "18:00", "交易日"),
    "week": ("周度策略回顾", "18:45", "交易周五"),
    "month": ("月末轮动复核", "19:00", "月末交易日"),
}
Kind = Literal["open","noon","close","risk","week","month"]
log = logging.getLogger("desk_schedule")


def now():
    return datetime.now(timezone(timedelta(hours=8))).replace(tzinfo=None)


class Policy(Base):
    __tablename__ = "desk_schedule_v18"
    kind: Mapped[str] = mapped_column(String(12), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean)
    at: Mapped[str] = mapped_column(String(5))
    changed: Mapped[datetime] = mapped_column(DateTime)


class Scope(Base):
    __tablename__ = "desk_watch_v18"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    codes: Mapped[str] = mapped_column(Text)
    stamp: Mapped[datetime] = mapped_column(DateTime)


class Run(Base):
    __tablename__ = "desk_reports_v18"
    uid: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(12))
    planned: Mapped[datetime] = mapped_column(DateTime, index=True)
    created: Mapped[datetime] = mapped_column(DateTime)
    manual: Mapped[bool] = mapped_column(Boolean)
    status: Mapped[str] = mapped_column(String(16))
    ms: Mapped[int] = mapped_column(Integer, default=0)
    body: Mapped[str] = mapped_column(Text, default="")


class Setup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Kind
    enabled: bool
    at: str = Field(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")


class Symbols(BaseModel):
    model_config = ConfigDict(extra="forbid")
    codes: list[str] = Field(max_length=150)


def local_days():
    try:
        data=json.loads(Path(trading_calendar._CACHE_PATH).read_text(encoding="utf8"))
        days={date.fromisoformat(x) for x in data["trade_dates"]}
        return days, min(days), max(days)
    except (OSError, ValueError, TypeError, KeyError):
        return set(),None,None


def session_day(day, cal):
    dates,first,last=cal
    if day.weekday()>4:
        return False
    if first and first<=day<=last:
        return day in dates
    if 2020<=day.year<=2026:
        return day.isoformat() not in trading_calendar._HOLIDAYS
    return None


def due(kind, day, cal):
    if kind=="week" and day.weekday()!=4:
        return False
    tradable=session_day(day,cal)
    if kind!="month" or not tradable:
        return tradable
    future=[session_day(date(day.year,day.month,i),cal)
            for i in range(day.day+1,calendar.monthrange(day.year,day.month)[1]+1)]
    if True in future:
        return False
    return None if None in future else True


def config(db):
    plans={p.kind:p for p in db.scalars(select(Policy))}
    return [dict(kind=k,name=name,at=plans[k].at if k in plans else at,
                 enabled=bool(k in plans and plans[k].enabled),freq=freq)
            for k,(name,at,freq) in JOB.items()]


def report(db,kind,stamp):
    day=stamp.date()
    body=[JOB[kind][0]+"　"+stamp.isoformat(" ",timespec="seconds")+" 北京时间"]
    gaps=[]
    def section(title,fn):
        body.append("\n【"+title+"】")
        try:
            fn()
        except Exception as exc:
            db.rollback()
            gaps.append(title+" 读取异常 · "+type(exc).__name__)
    def quotes():
        syms=["sh000001","sz399001","sz399006","sh000300"]
        rows=db.scalars(select(QuoteSnapshot).where(QuoteSnapshot.symbol.in_(syms),
                     QuoteSnapshot.trade_date<=day,QuoteSnapshot.updated_at<=stamp)).all()
        if len(rows)!=4:
            gaps.append("指数快照不足四项")
        for q in rows:
            change="涨跌缺失" if q.change_pct is None else f"{q.change_pct:+.2f}%"
            body.append(f"{q.trade_date}　{q.name}　{q.price:.2f}　{change}　{q.source}")
            if q.trade_date!=day and kind!="open" or (day-q.trade_date).days>7:
                gaps.append(q.symbol+" 仅有历史收盘")
    def noon():
        bar=EtfQuoteIntraday
        cutoff=min(stamp,stamp.replace(hour=11,minute=30,second=59))
        r=db.scalar(select(bar).where(bar.symbol=="000001.SH",bar.sample_time>=stamp.replace(
            hour=9,minute=30,second=0),bar.sample_time<=cutoff).order_by(bar.sample_time.desc()).limit(1))
        if not r or not r.price:
            gaps.append("缺少当日上午上证指数盘中采样")
            return
        body.append(f"{r.sample_time}　上证指数 {r.price:.2f}　盘中采样，非正式午收")
        if r.pre_close and r.pre_close>0:
            body.append(f"相对前收 {r.price/r.pre_close-1:+.2%}")
        if r.sample_time.time()<datetime.strptime("11:25","%H:%M").time():
            gaps.append("采样早于 11:25")
    def ranks():
        n=5 if kind=="week" else 20
        b=rotation.snapshot(rotation.research_db(),day,n)
        from app import sw_guard
        if not sw_guard.status(rotation.research_db(),stamp)["ok"]:
            gaps.append("申万日线核验未通过，暂停输出排名")
            return []
        valid=[x for x in b["rows"] if x["rank"]]
        body.append(f"申万日线 {b['asOf']}　{n} 日涨幅 · {len(valid)}/31")
        if len(valid)<31 or (kind not in ("open","noon") and b["asOf"]!=str(day)) or (day-date.fromisoformat(b["asOf"])).days>7:
            gaps.append("行业覆盖或日期不足")
        for label,rows in [("领先",valid[:5]),("落后",valid[-5:][::-1])]:
            body.append(label+"　"+"　".join(f"{x['name']} {x['returns'][n]:+.2%}" for x in rows))
        movers=sorted([x for x in valid if x["delta"] is not None],key=lambda x:abs(x["delta"]),reverse=True)
        body.append("近五日排名变化　"+"　".join(f"{x['name']} {x['delta']:+d}" for x in movers[:5]))
        return valid
    def monthly():
        active=ranks()
        periods=sorted([x for x in rotation.archive() if x["date"]<=str(day)],key=lambda x:x["date"])
        if not periods:
            gaps.append("缺少可用评分归档")
            return
        latest=periods[-1]
        top=[x["name"] for x in latest["rows"][:5]]
        body.append("评分归档 "+latest["date"]+"　前五　"+"、".join(top))
        if latest["date"]!=str(day):
            gaps.append("未提供本交易日评分，历史归档仅供参考")
        elif len(active)==31:
            body.append("同日涨幅前五与评分前五交集　"+"、".join(x["name"] for x in active[:5] if x["name"] in top))
        if len(periods)>1:
            prior=periods[-2]
            body.append("较 "+prior["date"]+" 新进前五　"+("、".join(x for x in top if x not in {v["name"] for v in prior["rows"][:5]}) or "无"))
        body.append("仅复核已存评分与排名，不重算冻结信号，不作业绩判定。")
    def news(codes=None):
        m=NewsFeedItem
        start=stamp-timedelta(days=7 if kind=="week" else 1)
        stmt=select(m).where(m.published_at.between(start,stamp),m.fetched_at<=stamp)
        rows=db.scalars(stmt.order_by(m.published_at.desc()).limit(1500 if codes else 8)).all()
        if not rows:
            gaps.append("窗口内资讯不足")
        if codes:
            body.append(f"近 24 小时检查最新 {len(rows)} 条，匹配代码标签与公告字样。")
            rows=[r for r in rows if "公告" in (r.title+r.source_label)
                  and codes.intersection(re.findall(r"(?<![0-9])[0-9]{6}(?![0-9])",r.symbols or ""))]
            body.append(f"匹配 {len(rows)} 条，仅展示前 20 条。未匹配不代表无公告。")
        for r in rows[:20]:
            body.append(f"{r.published_at}　{r.source_label}　{r.title}")
    def holdings():
        scope=db.get(Scope,1)
        if not scope or not timedelta(0)<=stamp-scope.stamp<timedelta(days=7):
            gaps.append("未提供有效的直接持股代码，请重新同步")
            return
        codes=set(json.loads(scope.codes))
        body.append(f"范围同步于 {scope.stamp:%Y-%m-%d %H:%M}，共 {len(codes)} 只，未包含基金穿透、金额或权重。")
        section("公告线索",lambda:news(codes))
        body.append("\n【基本面变化 · 报告期非公告日】")
        m=FundamentalsHistory
        symbols=[("sh" if c.startswith("6") else "bj" if c.startswith(("4","8","92")) else "sz")+c for c in codes]
        hist={}
        for row in db.scalars(select(m).where(m.symbol.in_(symbols),m.report_date<=day)):
            hist.setdefault(row.symbol,{})[row.report_date]=(row.revenue_yoy,row.profit_yoy,row.roe)
        missing=0
        for sym in sorted(symbols):
            records=hist.get(sym,{})
            if not records:
                missing+=1
                continue
            end=max(records)
            old=records.get(end.replace(year=end.year-1,day=28 if end.month==2 and end.day==29 else end.day),(None,)*3)
            changes=[float(x)-float(y) for x,y in zip(records[end],old) if x is not None and y is not None and math.isfinite(x) and math.isfinite(y)]
            if len(changes)<2 or (day-end).days>200:
                missing+=1
            elif sum(x<0 for x in changes)>=2:
                body.append(f"{sym}　{end}　营收增速、净利增速、ROE 至少两项低于上年同期")
        body.append(f"可比 {len(codes)-missing} 只，缺数或过旧 {missing} 只。")
        if missing:
            gaps.append("部分持股财报不可比")
    if kind=="risk":
        section("持股扫描",holdings)
    elif kind=="month":
        section("月末评分与动量",monthly)
    else:
        section("上午采样" if kind=="noon" else "指数收盘快照",noon if kind=="noon" else quotes)
        section("行业强弱",ranks)
        section("资讯线索",news)
    if gaps:
        body.extend(["\n【待核对】",*dict.fromkeys(gaps)])
    return ("待核对" if gaps else "已生成"),"\n".join(body)


def save_run(db,kind,planned,stamp,manual=False,skip=""):
    uid=uuid4().hex if manual else kind+"-"+planned.date().isoformat()
    row=Run(uid=uid,kind=kind,planned=planned,created=stamp,manual=manual,
            status="已跳过" if skip else "执行中",body=skip)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if not manual and db.get(Run,uid):
            return None
        raise
    if not skip:
        start=perf_counter()
        try:
            status,text=report(db,kind,stamp)
        except Exception as exc:
            db.rollback()
            status,text="失败","报告生成异常 · "+type(exc).__name__
        row.status,row.body=status,text
        row.ms=round((perf_counter()-start)*1000)
        db.commit()
    return uid


def tick(db,stamp):
    cal=local_days()
    stale=db.scalars(select(Run).where(Run.status=="执行中",Run.created<stamp-timedelta(hours=1))).all()
    for row in stale:
        row.status,row.body="中断","超过一小时未完成，请检查服务后手动重新生成。"
    scope=db.get(Scope,1)
    if scope and scope.stamp<=stamp-timedelta(days=7):
        db.delete(scope)
    if stale or db.deleted:
        db.commit()
    for k in JOB:
        p=db.get(Policy,k)
        if not p or not p.enabled:
            continue
        planned=datetime.fromisoformat(str(stamp.date())+"T"+p.at)
        if not p.changed<=planned<=stamp or db.get(Run,k+"-"+str(stamp.date())):
            continue
        hit=due(k,stamp.date(),cal)
        if hit is False:
            continue
        skip=""
        if hit is None:
            skip="交易日历覆盖不足，未判定为交易日。"
        elif stamp-planned>=timedelta(minutes=10):
            skip="已超过当日十分钟启动窗口，未补写历史报告。"
        save_run(db,k,planned,stamp,skip=skip)


_stop=threading.Event()
_thread=None
_pulse=None
_fault=False


def loop():
    global _pulse,_fault
    while not _stop.is_set():
        try:
            with SessionLocal() as db:
                tick(db,now())
            _pulse=now()
            _fault=False
        except Exception as exc:
            _fault=True
            log.error("desk scheduler failure %s",type(exc).__name__)
        _stop.wait(30)


def start():
    from app.core import biz_runtime
    global _thread
    if biz_runtime.compat_skip_daemon():
        return
    if os.getenv("QUANT_SCHEDULERS","1")=="0" or (_thread and _thread.is_alive()):
        return
    _stop.clear()
    _thread=threading.Thread(target=loop,name="desk-18",daemon=True)
    _thread.start()


def shutdown():
    _stop.set()
    if _thread:
        _thread.join(2)


@router.post("/setup")
def setup(req:Setup,db:Session=Depends(get_db)):
    db.merge(Policy(kind=req.kind,enabled=req.enabled,at=req.at,changed=now()))
    db.commit()
    return {"ok":True}


@router.post("/scope")
def scope(req:Symbols,db:Session=Depends(get_db)):
    if not all(re.fullmatch("[0-9]{6}",c) for c in req.codes):
        raise HTTPException(422,"仅接受六位直接持股代码")
    if req.codes:
        db.merge(Scope(id=1,codes=json.dumps(sorted(set(req.codes))),stamp=now()))
    else:
        row=db.get(Scope,1)
        if row:
            db.delete(row)
    db.commit()
    return {"ok":True}


@router.post("/run/{kind}")
def manual_run(kind:Kind,db:Session=Depends(get_db)):
    stamp=now()
    return {"uid":save_run(db,kind,stamp,stamp,True)}


@router.get("/report/{uid}")
def detail(uid:str,db:Session=Depends(get_db)):
    row=db.get(Run,uid)
    if not row:
        raise HTTPException(404,"未找到该次报告")
    return dict(title=JOB[row.kind][0],body=row.body,created=row.created,status=row.status)


@router.get("")
def state(month:str|None=Query(None,pattern=r"^20[0-9]{2}-(0[1-9]|1[0-2])$"),db:Session=Depends(get_db)):
    stamp=now()
    first=date.fromisoformat((month or stamp.strftime("%Y-%m"))+"-01")
    count=calendar.monthrange(first.year,first.month)[1]
    cal=local_days()
    plans=config(db)
    days=[]
    for i in range(count):
        day=first+timedelta(days=i)
        days.append(dict(day=day,open=session_day(day,cal),cache=bool(cal[1] and cal[1]<=day<=cal[2]),
                         jobs=[p["kind"] for p in plans if p["enabled"] and due(p["kind"],day,cal)]))
    start=datetime.combine(first,datetime.min.time())
    runs=db.scalars(select(Run).where(Run.created>=start,Run.created<start+timedelta(days=count))
                    .order_by(Run.created.desc())).all()
    scope=db.get(Scope,1)
    return dict(clock=stamp,plans=plans,days=days,worker=bool(_thread and _thread.is_alive()),
                pulse=_pulse,fault=_fault,cacheEnd=cal[2],scope=None if not scope else
                dict(n=len(json.loads(scope.codes)),until=scope.stamp+timedelta(days=7)),
                runs=[dict(uid=r.uid,kind=r.kind,planned=r.planned,created=r.created,manual=r.manual,
                           status=r.status,ms=r.ms) for r in runs])


@router.get("/index-trend")
def index_trend(db:Session=Depends(get_db)):
    from app.models import IndexKlineDaily as M
    stamp=now()
    cap=stamp.date()-timedelta(days=stamp.hour<16)
    result={}
    for symbol in ("sh000001","sz399001","sz399006","sh000300"):
        rows=db.execute(select(M.trade_date,M.close).where(M.symbol==symbol,M.trade_date<=cap)
                        .order_by(M.trade_date.desc()).limit(21)).all()
        if len(rows)>=2 and all(v and math.isfinite(v) and v>0 for _,v in rows):
            result[symbol]=[dict(day=d,value=v) for d,v in reversed(rows)]
    return result
