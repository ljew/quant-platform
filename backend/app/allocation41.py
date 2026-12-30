"""V41 historical-only, fixed rules for SW indices plus archived defensive ETF closes."""
import csv
import hashlib
from pathlib import Path
from statistics import fmean,stdev
from math import sqrt
from app.lab40 import archive
from app.etf35 import POOL,valid
from app.continuous36 import balance
from app.sw_guard import Stop

SHA='e67a5f8c341177bbaf0ddb878a038172fc26c45b6dfd5c98cad689ac78a793fd'
NAMES=('行业＋现金','行业＋国债','股债金','动态风险预算')
BOND,GOLD='511010','518880'


def load(months):
    dates,px,plans=archive(months)
    raw=Path(__file__).with_name('defense41.csv').read_bytes().replace(b'\r\n',b'\n')
    if hashlib.sha256(raw).hexdigest()!=SHA:
        raise Stop('债金归档校验异常')
    rows=list(csv.DictReader(raw.decode().splitlines()))
    if [r['date'] for r in rows]!=[d for d in dates if d>='2018']:
        raise Stop('债金与行业交易日期不一致')
    for r in rows:
        for k in (BOND,GOLD):
            v=float(r[k])
            if not valid(v):
                raise Stop(r['date']+' 债金收盘价异常')
            px[r['date']][k]=v
    return dates,px,plans


def rule(history,leaders):
    if len(history)!=120 or len(set(leaders))!=5:
        raise Stop('历史不足或行业名单不完整')
    breadth=sum(history[-1][k]>fmean(row[k] for row in history) for k in sorted(POOL))
    exposure=.8 if breadth>=20 else .2 if breadth<=10 else .5
    daily=[fmean(history[i][k]/history[i-1][k]-1 for k in leaders) for i in range(60,120)]
    vol=stdev(daily)*sqrt(252)
    return dict(breadth=breadth,vol=vol,exposure=exposure,leaders=leaders)


def targets(plan,model,benchmark=False,no_gold=False):
    equity=plan['exposure']
    if model==3 and plan['vol']>0:
        equity=min(equity,.10/plan['vol'])
    gold=min(.25,(1-equity)/3) if model>=2 and not no_gold else 0.
    bond=1-equity-gold if model else 0.
    if model==4:
        equity,bond,gold=plan['joint']
        if no_gold:
            bond,gold=bond+gold,0.
    names=sorted(POOL) if benchmark else plan['leaders']
    out={k:equity/len(names) for k in names}
    if bond:
        out[BOND]=bond
    if gold:
        out[GOLD]=gold
    return out


def schedule(dates,px,plans,year,delay):
    orders={}
    for i,d in enumerate(dates):
        if d<year or d not in plans:
            continue
        record=plans[d]
        if dates[i-1]!=record['signal'] or i<120:
            raise Stop('信号日与调仓日不匹配')
        if i+delay<len(dates):
            orders[dates[i+delay]]=dict(rule([px[t] for t in dates[i-120:i]],record['targets'][0]),signal=record['signal'])
    if not orders:
        raise Stop('无可用调仓窗口')
    return dates[dates.index(min(orders)):],orders


def path(days,px,orders,model,bp,benchmark=False,no_gold=False):
    held={}
    cash=peak=1.
    dd=fees=gold_gain=turn=0.
    running=dict(stock=0.,bond=0.,gold=0.,cost=0.)
    peak_day=None
    snapshot=running.copy()
    worst=None
    curve=[]
    prev=None
    for d in days:
        if prev:
            for k in held:
                delta=held[k]*(px[d][k]/px[prev][k]-1)
                running['gold' if k==GOLD else 'bond' if k==BOND else 'stock']+=delta
                if k==GOLD:
                    gold_gain+=delta
                held[k]+=delta
        if d in orders:
            weights=targets(orders[d],model,benchmark,no_gold)
            held,cash,event=balance(held,cash,weights,bp/10000)
            fees+=event['fee']
            running['cost']-=event['fee']
            turn+=event['turnover']
        value=cash+sum(held.values())
        if value>=peak:
            peak=value
            peak_day=d
            snapshot=running.copy()
        if value/peak-1<dd:
            dd=value/peak-1
            parts={k:(v-snapshot[k])/peak for k,v in running.items()}
            if abs(sum(parts.values())-dd)>1e-9:
                raise Stop('回撤归因无法对平')
            worst=dict(start=peak_day,end=d,parts=parts)
        curve.append(value)
        prev=d
    return dict(nav=curve,worst=worst,annual=curve[-1]**(252/(len(days)-1))-1,dd=dd,
                goldGain=gold_gain,fees=fees,turn=turn/len(orders))


def compare(months,year='2018',delay=0):
    if year not in ('2018','2020','2023') or delay not in (0,1):
        raise Stop('不支持该实验区间')
    dates,px,plans=load(months)
    days,orders=schedule(dates,px,plans,year,delay)
    return compare_orders(days,px,orders,delay,enumerate(NAMES))


def compare_orders(days,px,orders,delay,variants):
    ends=[i for i,d in enumerate(days) if i+1==len(days) or days[i+1][:7]!=d[:7]]
    models=[]
    for model,name in variants:
        benchmark=path(days,px,orders,model,0,True)
        base=benchmark['nav']
        runs=[]
        for bp in (5,20):
            row=path(days,px,orders,model,bp)
            nav=row.pop('nav')
            diffs=[nav[i]/nav[i-252]-base[i]/base[i-252] for i in range(252,len(days),21)]
            row.update(bp=bp,excess=row['annual']-benchmark['annual'],n=len(diffs),
                       wins=sum(x>1e-12 for x in diffs),curve=[nav[i] for i in ends])
            if model>=2:
                alt=path(days,px,orders,model,bp,no_gold=True)
                row.update(noGold=alt['annual'],goldEdge=row['annual']-alt['annual'],
                           ddEdge=row['dd']-alt['dd'])
            runs.append(row)
        exposures=[]
        for d,p in orders.items():
            w=targets(p,model)
            exposures.append(dict(day=d,signal=p['signal'],breadth=p['breadth'],vol=p['vol'],
                                  equity=sum(w[n] for n in p['leaders']),gold=w.get(GOLD,0),
                                  bond=w.get(BOND,0),cash=max(0,1-sum(w.values()))))
        models.append(dict(name=name,runs=runs,orders=exposures,base=benchmark['annual'],
                           benchmark=[base[i] for i in ends]))
    return dict(start=days[0],end=days[-1],sessions=len(days),delay=delay,
                dates=[days[i] for i in ends],models=models)
