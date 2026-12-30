"""31 SW2021 industries. Read-only inspection, explicit incremental maintenance."""
import hashlib
import json
import math
import os
import sqlite3
import threading
import time
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from app.core.datahub.industry_map import SW_L1
from app.core.trading_calendar import _HOLIDAYS

CN = timezone(timedelta(hours=8))
N = 126
NAMES = set(SW_L1)


class Stop(Exception):
    pass


def today():
    return datetime.now(CN).replace(tzinfo=None)


def cutoff(stamp):
    # Before 18:30 do not demand today's final SW close.
    return stamp.date() - timedelta(days=(stamp.hour,stamp.minute)<(18,30))


def key(d):
    return d.strftime("%Y%m%d")


def connect(path, write=False):
    if not path.is_file():
        raise Stop("研究库不存在，核对 QUANT_RESEARCH_DB 和 Docker 数据卷")
    return sqlite3.connect(path.resolve().as_uri()+("?mode=rw" if write else "?mode=ro"),uri=True,timeout=6)


def inspect(db,stamp,calendar=None):
    tables={r[0] for r in db.execute("select name from sqlite_master where type='table'")}
    if "sw_industry_daily" not in tables:
        raise Stop("缺少 sw_industry_daily 表，请核对研究库")
    end=cutoff(stamp)
    last=None
    if "sw_ingest20" in tables:
        last=db.execute("select stamp,status,added from sw_ingest20 order by rowid desc limit 1").fetchone()
    if calendar is None and "sw_calendar20" in tables:
        calendar=dict(db.execute("select day,opened from sw_calendar20 where day<=?",(key(end),)))
    calendar=calendar or {}
    days=[]
    verified=True
    for i in range(300):
        d=end-timedelta(days=i)
        if d.weekday()>4:
            continue
        if key(d) not in calendar:
            verified=False
            if d.year>2026:
                break
        if calendar.get(key(d),d.isoformat() not in _HOLIDAYS):
            days.append(key(d))
        if len(days)==N:
            break
    latest=db.execute("select max(trade_date) from sw_industry_daily").fetchone()[0]
    expected=set(days)
    seen={d:set() for d in days}
    bad=0
    if days:
        for name,d,v in db.execute("select industry,trade_date,close from sw_industry_daily where trade_date>=?",(days[-1],)):
            if d not in expected or name not in NAMES or name in seen[d] or not isinstance(v,(int,float)) or not math.isfinite(v) or v<=0:
                bad+=1
            else:
                seen[d].add(name)
    missing={d:sorted(NAMES-seen[d]) for d in days if len(seen[d])!=31}
    ready=verified and len(days)==N and not bad and not missing and latest==days[0]
    return dict(ok=ready,expected=days[0] if days else None,latest=latest,verified=verified and len(days)==N,
                coverage=len(seen[days[0]]) if days else 0,missingDays=len(missing),
                missingRows=sum(map(len,missing.values())),invalid=bad,last=last,
                sample=list(missing.items())[:3],window=len(days),auto=flag().exists() and os.getenv("QUANT_SCHEDULERS","1")!="0"),missing


def status(path,stamp=None):
    try:
        with closing(connect(path)) as db:
            db.execute("begin")
            return inspect(db,stamp or today())[0]
    except (Stop,sqlite3.Error) as exc:
        return dict(ok=False,error=str(exc) if isinstance(exc,Stop) else "研究库锁定或表结构异常")


def provider(api,fields,**params):
    import requests
    token=os.getenv("QUANT_TUSHARE_TOKEN") or os.getenv("TUSHARE_TOKEN")
    if not token:
        raise Stop("未配置容器 Tushare 凭据")
    try:
        r=requests.post("https://api.tushare.pro",json=dict(api_name=api,token=token,params=params,fields=fields),
                        timeout=(6,25),allow_redirects=False)
        if r.status_code!=200:
            raise Stop(f"{api} HTTPS 状态 {r.status_code}")
        x=r.json()
        if x["code"]!=0:
            raise Stop(f"{api} 接口返回码 {int(x['code'])}，请核对权限与额度")
        return [dict(zip(x["data"]["fields"],row,strict=True)) for row in x["data"]["items"]]
    except Stop:
        raise
    except Exception:
        raise Stop(api+" 连接失败或响应异常") from None


def obtain(end,fetch):
    start=end-timedelta(days=299)
    rows=fetch("trade_cal","cal_date,is_open",exchange="SSE",start_date=key(start),end_date=key(end))
    cal={r["cal_date"]:int(r["is_open"]) for r in rows}
    if len(rows)!=300 or len(cal)!=300 or any(cal.get(key(end-timedelta(days=i))) not in (0,1) for i in range(300)):
        raise Stop("上交所交易日历缺失或重复")
    if any(cal[key(end-timedelta(days=i))] and (end-timedelta(days=i)).weekday()>4 for i in range(300)):
        raise Stop("交易日历周末异常")
    return cal


_busy = threading.Lock()


def sync(path,stamp,fetch=None,apply=False,expected=None):
    if not _busy.acquire(blocking=False):
        raise Stop("已有行业核验或补缺任务，请稍后刷新总览")
    try:
        return _sync(path,stamp,fetch or provider,apply,expected)
    finally:
        _busy.release()


def _sync(path,stamp,fetch,apply,expected):
    with closing(connect(path,apply)) as db:
        schema={r[1] for r in db.execute("pragma table_info(sw_industry_daily)")}
        if not {"trade_date","industry","ret","close"}<=schema:
            raise Stop("研究库缺少标准行业日线字段，请核对挂载与数据库版本")
        if apply:
            db.execute("create table if not exists sw_ingest20(stamp text,status text,added integer)")
        try:
            calendar=obtain(cutoff(stamp),fetch)
            check,gaps=inspect(db,stamp,calendar)
            if not check["verified"] or check["invalid"]:
                raise Stop("日历不足、无效价格、重复或非交易日记录，请人工复核")
            if not check["latest"] or check["latest"]>key(cutoff(stamp)):
                raise Stop("空库或存在尚未到核验时间的记录")
            rows=[]
            if gaps:
                codes=fetch("index_classify","index_code,industry_name",level="L1",src="SW2021")
                mapping={r["index_code"]:r["industry_name"] for r in codes}
                if len(codes)!=31 or len(mapping)!=31 or set(mapping.values())!=NAMES:
                    raise Stop("申万一级分类与本地31行业不一致")
                for code,name in mapping.items():
                    need={d for d in gaps if name in gaps[d]}
                    if not need:
                        continue
                    if fetch is provider:
                        time.sleep(.25)
                    data=fetch("sw_daily","ts_code,trade_date,close,pct_change",ts_code=code,
                               start_date=min(need),end_date=max(need))
                    got=set()
                    for r in data:
                        d=r["trade_date"]
                        if r["ts_code"]!=code or not calendar.get(d) or not min(need)<=d<=max(need) or d in got:
                            raise Stop(name+" 日期、代码或重复记录异常")
                        got.add(d)
                        price,ret=float(r["close"]),float(r["pct_change"])
                        if price<=0 or not math.isfinite(price) or not math.isfinite(ret) or ret<=-100:
                            raise Stop(name+" 价格或涨跌幅异常")
                        if d in need:
                            rows.append((name,d,ret,price))
                        else:
                            old=db.execute("select close,ret from sw_industry_daily where industry=? and trade_date=?",(name,d)).fetchone()
                            if not old or old!=(price,ret):
                                raise Stop(name+" 已有值与来源冲突")
                    if not need<=got:
                        raise Stop(name+" 返回不完整，最早缺失 "+min(need-got))
            payload=json.dumps([str(path.resolve()),calendar,sorted(rows)],sort_keys=True)
            digest=hashlib.sha256(payload.encode()).hexdigest()
            if not apply:
                return dict(mode="预检，未写库",count=len(rows),before=check,digest=digest)
            if expected is not None and digest!=expected:
                raise Stop("交易日历或待写数据已变化，请重新在线核验")
            db.execute("begin immediate")
            current,remaining=inspect(db,stamp,calendar)
            if remaining!=gaps or current["invalid"] or current["latest"]!=check["latest"]:
                raise Stop("研究库在核验期间发生变化，请重新检查")
            db.execute("create table if not exists sw_calendar20(day text primary key,opened integer)")
            db.executemany("insert or replace into sw_calendar20 values(?,?)",calendar.items())
            db.execute("create table if not exists sw_source20(stamp text,industry text,trade_date text,ret real,close real,code text,source text)")
            if rows:
                lookup={v:k for k,v in mapping.items()}
                db.executemany("insert into sw_source20 values(?,?,?,?,?,?,?)",
                               [(str(stamp),*row,lookup[row[0]],"Tushare sw_daily") for row in rows])
            db.executemany("insert into sw_industry_daily(industry,trade_date,ret,close) values(?,?,?,?)",rows)
            if not inspect(db,stamp,calendar)[0]["ok"]:
                raise Stop("写后核验失败")
            db.execute("insert into sw_ingest20 values(?,?,?)",(str(stamp),"核验通过",len(rows)))
            db.commit()
            return dict(mode="完成",added=len(rows),after=status(path,stamp))
        except Exception as exc:
            db.rollback()
            reason=str(exc) if isinstance(exc,Stop) else "同步失败 "+type(exc).__name__
            if apply:
                db.execute("insert into sw_ingest20 values(?,?,0)",(str(stamp),reason))
                db.commit()
            raise Stop(reason) from None


def flag():
    from app.routers.rotation import research_db
    return research_db().with_name("sw20.enabled")


def due(state,t):
    # A midday sync only covers the prior close. Re-check actual coverage.
    if state.get("ok") or state.get("error") or not state.get("latest"):
        return False
    if (18,30)<=(t.hour,t.minute)<(20,0):
        return False
    last=state.get("last")
    if last and last[1]!="核验通过":
        try:
            if t-datetime.fromisoformat(last[0])<timedelta(hours=1):
                return False
        except (TypeError,ValueError):
            pass
    return True


def nightly():
    from app.routers.rotation import research_db
    import logging
    while True:
        try:
            t=today()
            if flag().exists() and due(status(research_db(),t),t):
                sync(research_db(),t,apply=True)
        except Exception as exc:
            logging.getLogger(__name__).warning("SW28 %s",type(exc).__name__)
        time.sleep(600)


def start():
    from app.core import biz_runtime
    if biz_runtime.compat_skip_daemon():
        return
    if os.getenv("QUANT_SCHEDULERS","1")!="0":
        threading.Thread(target=nightly,name="sw20",daemon=True).start()
        from app.month33 import nightly as monthly_job
        threading.Thread(target=monthly_job,name="monthly33",daemon=True).start()
        from app.account37 import nightly as paper_job
        threading.Thread(target=paper_job,name="paper37",daemon=True).start()


if __name__=="__main__":
    import argparse
    from app.routers.rotation import research_db
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=["status","check","apply","enable","disable"],default="status",nargs="?")
    mode=parser.parse_args().mode
    path=research_db()
    try:
        if mode in ("check","apply"):
            result=sync(path,today(),apply=mode=="apply")
        else:
            if mode=="enable":
                flag().touch()
            elif mode=="disable":
                flag().unlink(missing_ok=True)
            result=status(path)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        if result.get("error"):
            raise SystemExit(1)
    except (Stop,sqlite3.Error,OSError) as exc:
        raise SystemExit(str(exc) if isinstance(exc,Stop) else "请检查研究库权限和结构 "+type(exc).__name__)
