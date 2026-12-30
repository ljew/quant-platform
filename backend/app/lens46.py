"""Local equity comparisons on CSI 300 sessions. No imputation."""
from datetime import date
from statistics import fmean,stdev
from math import sqrt,isfinite
from sqlalchemy import select
from app.models import KlineDaily as K


def path(values,n):
    if len(values)<n or any(v is None or not isfinite(v) or v<=-1 for v in values[-n:]):
        return None
    curve=[0.]
    for v in values[-n:]:
        curve.append((1+curve[-1])*(1+v)-1)
    return curve


def stats(stock,sector,market,n):
    curves=[path(x,n) for x in (stock,sector,market)]
    row=dict(days=n,curves=curves,drawdown=None,vol=None,wins=None,beta=None)
    if curves[0]:
        peak=1.
        dd=0.
        for r in curves[0]:
            peak=max(peak,1+r)
            dd=min(dd,(1+r)/peak-1)
        x=stock[-n:]
        row.update(drawdown=dd,vol=stdev(x)*sqrt(252))
        if curves[1]:
            row['wins']=sum(u>v+1e-12 for u,v in zip(x,sector[-n:]))
        if curves[2] and n>=20:
            y=market[-n:]
            mu,mv=fmean(x),fmean(y)
            var=sum((v-mv)**2 for v in y)
            if var>1e-14:
                row['beta']=sum((u-mu)*(v-mv) for u,v in zip(x,y))/var
    return row


def turnover(values):
    def avg(x,n):
        return fmean(x) if len(x)==n and all(v is not None and isfinite(v) and v>0 for v in x) else None
    recent=avg(values[-5:],5)
    earlier=avg(values[-25:-5],20)
    return dict(amount=recent/100000 if recent else None,ratio=recent/earlier if recent and earlier else None)


def build(db,sym,series,asset,industry):
    days=series['days']
    amounts={}
    if days:
        amounts={t.strftime('%Y%m%d'):v for t,v in db.execute(select(K.trade_date,K.amount).where(
            K.symbol==sym,K.adj=='none',K.trade_date.between(date.fromisoformat(days[-25:][0]),date.fromisoformat(days[-1]))))}
    return dict(dates=days,**turnover([amounts.get(d) for d in days[-25:]]),
                windows=[stats(asset['returns'],industry,series['market'],n) for n in (5,20,60,120)])
