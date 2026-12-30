"""Read-only diagnostics for the frozen ETF paper ledger and separate signal cohorts."""
import math
import sqlite3
from datetime import date,timedelta
from contextlib import closing
from statistics import fmean
from app import sw_guard as g
from app.account37 import view
from app.continuous36 import balance
from app.attribution38 import replay,closes,check
from app.etf35 import POOL,valid


def ranks(xs):
    return [sum((x>y)-(x<y) for y in xs) for x in xs]


def rank_ic(xs,ys):
    a,b=ranks(xs),ranks(ys)
    scale=math.sqrt(sum(x*x for x in a)*sum(y*y for y in b))
    return sum(x*y for x,y in zip(a,b))/scale if scale else None


def signals(months,forward):
    samples=[]
    for m in months:
        r=m['check']
        if r['status']!='已结算' or bool(m.get('forward'))!=forward:
            continue
        if not forward and (m.get('external') or r.get('local')):
            continue
        returns=r.get('returns',{})
        if set(returns)!=POOL or len(m['rows'])!=30:
            continue
        ics=[]
        for j in range(6):
            rows=[x for x in m['rows'] if j==5 or x['miss'][j]=='0']
            xs=[x['score'] if j==5 else x['factors'][j] for x in rows]
            ys=[returns[x['name']] for x in rows]
            ics.append(rank_ic(xs,ys) if len(rows)>=15 else None)
        samples.append(dict(day=m['date'],diff=r['diff'],ic=ics))
    def summary(items):
        out=[]
        for j in range(6):
            vs=[x['ic'][j] for x in items if x['ic'][j] is not None]
            out.append(dict(n=len(vs),mean=fmean(vs) if vs else None))
        return dict(n=len(items),wins=sum(x['diff']>1e-12 for x in items),
                    excess=fmean(x['diff'] for x in items) if items else None,ic=out)
    return dict(all=summary(samples),recent=summary(samples[-6:]),
                previous=summary(samples[-12:-6]),last=samples[-1]['day'] if samples else None)


def series(a,days,plans,bp):
    held={}
    cash=1.
    curve=[]
    last={}
    for row in days:
        d=row['day']
        marks=row['marks']
        for k in held:
            if not valid(marks.get(k)):
                raise g.Stop(d+' 缺少持仓估值')
            held[k]*=marks[k]/last[k]
        if d in plans:
            if any(not valid(marks.get(k)) for k in plans[d]):
                raise g.Stop(d+' 缺少建仓价格')
            held,cash,_=balance(held,cash,plans[d],bp/10000)
        nav=cash+sum(held.values())
        if bp==a['bp']:
            check(nav*a['capital'],row['value'],d)
            check(cash*a['capital'],row['cash'],d)
        curve.append(nav)
        last=marks
    return curve


def benchmark(days,plans,prices):
    curve=[]
    shares={}
    cash=1.
    for row in days:
        day=row['day']
        px=prices.get(day,{})
        invest=sum(plans.get(day,{}).values())
        if (shares or invest) and any(not valid(px.get(n)) for n in POOL):
            raise g.Stop(day+' 行业基准行情不完整，暂停超额与胜率计算')
        value=cash+sum(q*px[n] for n,q in shares.items())
        if day in plans:
            cash=value*(1-invest)
            shares={n:value*invest/30/px[n] for n in sorted(POOL)} if invest else {}
        curve.append(value)
    return curve


def diagnostics(days,low,high,base):
    peak=1.
    dd=0.
    for x in low:
        peak=max(peak,x)
        dd=min(dd,x/peak-1)
    n=len(days)-1
    result=dict(start=days[0]['day'],end=days[-1]['day'],n=n,net=low[-1]-1,
                stress=high[-1]-1,dd=dd,current=low[-1]/peak-1,
                annual=low[-1]**(252/n)-1 if n>=252 else None,windows=[],alerts=[])
    if dd<-.15-1e-12:
        result['alerts'].append('5 bp 最大回撤已超过 15%')
    if n>=252 and result['annual']<.15-1e-12:
        result['alerts'].append('5 bp 年化未达到 15%')
    if base is None:
        return result
    result.update(base=base[-1]-1,excess=low[-1]-base[-1])
    if n>=252:
        result['stressExcess']=high[-1]**(252/n)-base[-1]**(252/n)
        if result['stressExcess']<=1e-12:
            result['alerts'].append('20 bp 年化超额未保持为正')
    if n>=63:
        result['recent']=low[-1]/low[-64]-base[-1]/base[-64]
    if n>=126:
        result['previous']=low[-64]/low[-127]-base[-64]/base[-127]
        if result['recent']<0 and result['previous']<0:
            result['alerts'].append('连续两个 63 日区间落后基准，请核对持仓与费用')
    for j in range(252,n+1,21):
        diff=low[j]/low[j-252]-base[j]/base[j-252]
        result['windows'].append(dict(start=days[j-252]['day'],end=days[j]['day'],diff=diff))
    windows=result['windows']
    if windows:
        result['wins']=sum(w['diff']>1e-12 for w in windows)
        result['rate']=result['wins']/len(windows)
        if result['rate']<.65:
            result['alerts'].append('已观察窗口跑赢比例低于 65%，重叠窗口不能视为独立样本')
    return result


def audit(a,path,cutoff):
    if not a or not a['days']:
        raise g.Stop('等待模拟账户首次建仓')
    plans={}
    for p in a['plans']:
        if not p.get('filled'):
            continue
        d=p['filled']
        items=[x for x in p['targets'] if x['weight']]
        weights={x['code']:x['weight'] for x in items}
        if (len(items)!=len(weights) or any(v!=.2 for v in weights.values()) or len(items)>5
                or d in plans or d<=p['signal']):
            raise g.Stop('调仓目标或日期异常')
        plans[d]=weights
    if not any(plans.values()):
        raise g.Stop('等待首次 ETF 建仓，现金等待期不计入样本')
    start=min(d for d in plans if plans[d])
    days=[x for x in a['days'] if x['day']>=start]
    dates=[x['day'] for x in days]
    if not dates or dates[-1]>cutoff.isoformat() or not set(plans).issubset({x['day'] for x in a['days']}):
        raise g.Stop('调仓与交易日记录不一致')
    for _ in replay(a,dates[-1]):
        pass
    with closing(g.connect(path)) as db:
        flags=dict(db.execute('select day,opened from sw_calendar20 where day between ? and ?',
                              (start.replace('-',''),g.key(cutoff))))
    d=date.fromisoformat(start)
    expected=[]
    stale=False
    while d<=cutoff:
        flag=flags.get(g.key(d))
        if flag not in (0,1) or (flag and d.weekday()>=5):
            if d.isoformat()<=dates[-1]:
                raise g.Stop('缺交易日历或日历冲突 · '+str(d))
            stale=True
        if flag:
            if d.isoformat()<=dates[-1]:
                expected.append(str(d))
            else:
                stale=True
        d+=timedelta(days=1)
    if dates!=expected:
        raise g.Stop('账本存在漏日或重复日期，不跨缺口统计')
    low=series(a,days,plans,5)
    high=series(a,days,plans,20)
    warnings=[]
    if stale:
        warnings.append('最新日历或账本待更新，结果仅截至 '+dates[-1])
    try:
        base=benchmark(days,plans,closes(path,dates))
    except g.Stop as exc:
        warnings.append(str(exc))
        base=None
    result=diagnostics(days,low,high,base)
    result['alerts']=warnings+result['alerts']
    return result


def report(root,path,months,cutoff):
    result=dict(history=signals(months,False),forward=signals(months,True))
    try:
        result['account']=audit(view(root)['account'],path,cutoff)
    except g.Stop as exc:
        result['issue']=str(exc)
    except (ArithmeticError,KeyError,ValueError,TypeError,OSError,sqlite3.Error):
        result['issue']='请核对模拟账本与交易日历'
    return result
