"""Fixed five-factor score and 21-session, next-close evaluation. No orders."""
from datetime import date
from app import forward34
from statistics import fmean
import json, math, hashlib
from pathlib import Path


def z(v):
    m=fmean(v)
    sd=math.sqrt(fmean((a-m)**2 for a in v))
    return [(a-m)/sd if sd>1e-10 else 0.0 for a in v]


def combine(a,b):
    return z([x+y for x,y in zip(a,b)])


def score(matrix):
    l,p,n,a,h=zip(*matrix)
    v=combine(combine(p,l),combine(n,l))
    u=combine(a,v)
    return combine([3*x for x in u],h)


def signature(month):
    items=sorted((r["name"],r["score"],r["miss"],r["factors"]) for r in month["rows"])
    return hashlib.sha256(json.dumps([month["date"],month.get("trade"),items],sort_keys=True).encode()).hexdigest()


def evaluate(month,days,prices):
    rows=month["rows"]
    names=[r["name"] for r in rows]
    if len(set(names))!=30 or len(names)!=30:
        return dict(status="行业范围不完整")
    if month["date"] not in days:
        return dict(status="缺交易日历")
    start=days.index(month["date"])+1
    window=days[start:start+22]
    if not window:
        return dict(status="等待下一交易日")
    if month.get("trade") and window[0]!=month["trade"]:
        return dict(status="起算日与存档不符")
    if window[0][:7]==month["date"][:7]:
        return dict(status="非月末信号")
    if len(window)<22:
        return dict(status="未到期",count=len(window)-1,start=window[0])
    if any(not (isinstance(v,(int,float)) and math.isfinite(v) and v>0)
           for day in window for name in names for v in [prices.get(day,{}).get(name)]):
        return dict(status="行情不全")
    if rows[4]["score"]==rows[5]["score"]:
        return dict(status="第五名并列")
    values={k:prices[window[-1]][k]/prices[window[0]][k]-1 for k in names}
    top=fmean(values[k] for k in names[:5])
    ref=fmean(values.values())
    return dict(status="已结算",start=window[0],end=window[-1],top=top,base=ref,
                diff=top-ref,returns=values)


def summarize(records):
    done=[x for x in records if x["status"]=="已结算"]
    n=len(done)
    return dict(n=n,wins=sum(x["diff"]>1e-12 for x in done),
                positive=sum(x["top"]>1e-12 for x in done),
                mean=fmean(x["diff"] for x in done) if n else None)


def local_days(db,signal,cutoff):
    from datetime import timedelta
    start=date.fromisoformat(signal)
    flags=dict(db.execute("select day,opened from sw_calendar20 where day between ? and ?",
                          (signal.replace("-",""),cutoff.strftime("%Y%m%d"))))
    days=[]
    for i in range(65):
        d=start+timedelta(days=i)
        if d>cutoff or len(days)==23:
            break
        flag=flags.get(d.strftime("%Y%m%d"))
        if flag not in (0,1):
            return []
        if flag:
            days.append(d.isoformat())
    return days if days and days[0]==signal else []


def local_eval(db,m,cutoff):
    days=local_days(db,m["date"],cutoff)
    if days and len(days)<23 and (cutoff-date.fromisoformat(m["date"])).days>=64:
        return dict(status="日历覆盖不足")
    prices={}
    if days:
        for name,d,v in db.execute("select industry,trade_date,close from sw_industry_daily where trade_date between ? and ?",(days[0].replace("-",""),days[-1].replace("-",""))):
            day=date.fromisoformat(d).isoformat()
            row=prices.setdefault(day,{})
            row[name]=v if name not in row else None
    return evaluate(m,days,prices)


def monthly(directory,db,cutoff,after,names):
    """Load standardized snapshots only. Missing months are not interpolated."""
    added,issues=[],[]
    for path in sorted(directory.glob("????-??-??.json")):
        try:
            signal=date.fromisoformat(path.stem)
            if path.stem<=after or signal>cutoff:
                raise ValueError
            x=json.loads(path.read_text())
            days=local_days(db,path.stem,cutoff)
            if not days or (len(days)>1 and days[0][:7]==days[1][:7]):
                raise ValueError
            if x["date"]!=path.stem or not x["source"].strip() or x["columns"]!=["L","P","N","A","H"]:
                raise ValueError
            if set(x["values"])!=set(names) or len(names)!=30:
                raise ValueError
            matrix=[x["values"][name] for name in names]
            if any(len(row)!=5 or any(type(v) not in (float,int) or not math.isfinite(v) or abs(v)>6 for v in row) for row in matrix):
                raise ValueError
            for col in zip(*matrix):
                if max(abs(a-b) for a,b in zip(z(col),col))>.0001:
                    raise ValueError
            scores=score(matrix)
            flags=x.get("miss",dict.fromkeys(names,"00000"))
            if not isinstance(flags,dict) or set(flags)!=set(names) or any(not isinstance(v,str) or len(v)!=5 or set(v)-set("01") for v in flags.values()):
                raise ValueError
            rows=[dict(name=name,score=s,factors=f,miss=flags[name]) for name,s,f in zip(names,scores,matrix)]
            rows.sort(key=lambda r:-r["score"])
            issued,on_time=forward34.inspect(path,x,rows)
            if len(days)<2 and not issued:
                raise ValueError
            added.append(dict(date=path.stem,trade=days[1] if len(days)>1 else None,
                              rows=rows,external=True,issued=issued,forward=on_time))
        except (ValueError,TypeError,KeyError,AttributeError,OSError):
            issues.append(path.name+" 未通过日期、日历、生成记录或五维因子检查")
    return added,issues


def report(months,folder,path,cutoff,names):
    import sqlite3
    from contextlib import closing
    from app.sw_guard import connect,Stop
    ref=json.loads(Path(__file__).with_name("score32_ref.json").read_text())
    frozen=[]
    local=[]
    issues=[]
    for m in months:
        r=ref["months"].get(m["date"])
        if r and signature(m)==r["signature"]:
            m["check"]=r if r["status"]=="已结算" else dict(status="等待本机核对")
            if r["status"]=="已结算":
                frozen.append(r)
                continue
        else:
            m["check"]=dict(status="非原始归档")
        local.append(m)
    try:
        with closing(connect(path)) as db:
            db.execute("begin")
            added,notes=monthly(folder,db,cutoff,months[-1]["date"],names)
            issues.extend(notes)
            months.extend(added)
            local.extend(added)
            for m in local:
                m["check"]=dict(local_eval(db,m,cutoff),local=True)
    except (sqlite3.Error,Stop,OSError,ValueError):
        issues.append("本机研究库或交易日历不可用，无法核对新增窗口。")
    for m in months:
        m.setdefault("check",dict(status="等待日历"))
    return dict(months=months,issues=issues,through=ref["through"],all=summarize(frozen),
                clean=summarize([x for x in frozen if x["complete"]]),
                local=summarize([m["check"] for m in local if not m.get("forward")]),
                forward=summarize([m["check"] for m in local if m.get("forward")]))
