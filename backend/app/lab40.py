"""Fixed comparison, no fitting. Archived index replay and prospective picks are separate."""
import csv
import json
import hashlib
from datetime import datetime
from pathlib import Path
from statistics import fmean
from app import sw_guard as g,score32
from app.continuous36 import balance
from app.etf35 import POOL,valid

RULES=('原五维','五维等权','动量＋财报＋预期')
DIGEST='01cf85546c34fa2e934c0462e79634e0c11955e5412d784a1f20369ccee13eab'


def picks(rows):
    if len(rows)!=30 or {r['name'] for r in rows}!=POOL:
        raise g.Stop('行业集合错误')
    result=[]
    for indices in (None,(0,1,2,3,4),(0,2,3)):
        def value(r):
            return r['score'] if indices is None else fmean(r['factors'][i] for i in indices)
        ordered=sorted(rows,key=lambda r:(-value(r),r['name']))
        if value(ordered[4])==value(ordered[5]):
            raise g.Stop('第五名并列，暂停本期比较')
        result.append([r['name'] for r in ordered[:5]])
    return result


def freeze(folder,x,proof):
    from app.month33 import write
    rows=[dict(name=n,score=s,factors=x['values'][n]) for n,s in x['ranking']]
    targets=picks(rows)
    stamp=g.today()
    if stamp.date().isoformat()!=x['date']:
        raise g.Stop('实验计划未能在当晚生成')
    folder.mkdir(exist_ok=True)
    write(folder/(x['date']+'.json'),dict(rules=RULES,version=1,targets=targets,
          stamp=stamp.replace(tzinfo=g.CN).isoformat(),source=json.loads(proof.read_text())['digest']),new=True)


def forward(folder,months):
    logs=[]
    issues=[]
    for m in months:
        if not m.get('forward'):
            continue
        d=m['date']
        file=folder/'lab40'/(d+'.json')
        if not file.exists():
            continue
        try:
            x=json.loads(file.read_text())
            stamp=datetime.fromisoformat(x['stamp'])
            proof=json.loads((folder/'factors32'/(d+'.receipt34')).read_text())
            if (stamp.tzinfo!=g.CN or stamp.date().isoformat()!=d or stamp<datetime.fromisoformat(proof['issued'])
                or x['source']!=proof['digest'] or x['version']!=1 or x['rules']!=list(RULES)
                or x['targets']!=picks(m['rows'])):
                raise ValueError
            check=m['check']
            item=dict(date=d,status=check['status'],targets=x['targets'],stamp=x['stamp'])
            if check['status']=='已结算':
                item['diff']=[fmean(check['returns'][k] for k in group)-check['base'] for group in x['targets']]
            logs.append(item)
        except (ValueError,KeyError,OSError,TypeError,g.Stop):
            issues.append(d+' 实验记录不符，已排除')
    return dict(logs=logs,issues=issues)


def archive(months):
    ref=json.loads(Path(__file__).with_name('score32_ref.json').read_text())
    raw=Path(__file__).with_name('lab40.csv').read_bytes().replace(b'\r\n',b'\n')
    if hashlib.sha256(raw).hexdigest()!=DIGEST:
        raise g.Stop('原归档行业行情校验失败')
    reader=csv.reader(raw.decode().splitlines())
    names=next(reader)[1:]
    dates=[]
    px={}
    for d,*row in reader:
        dates.append(d)
        px[d]=dict(zip(names,map(float,row),strict=True))
    if (set(names)!=POOL or sorted(set(dates))!=dates or dates[-1]!=ref['through']
        or any(not valid(v) for r in px.values() for v in r.values())):
        raise g.Stop('原行情覆盖异常')
    if [m['date'] for m in months]!=sorted(ref['months']):
        raise g.Stop('评分月份与原归档不一致')
    plans={}
    for m in months:
        d=m['date']
        saved=ref['months'][d]
        i=dates.index(d)
        if (saved['signature']!=score32.signature(m) or dates[i+1]!=m['trade'] or d[:7]==dates[i+1][:7]):
            raise g.Stop(d+' 评分或成交日不一致')
        if saved['status']=='已结算':
            if dates[i+22]!=saved['end'] or any(abs(px[dates[i+22]][n]/px[dates[i+1]][n]-1-saved['returns'][n])>1e-9 for n in names):
                raise g.Stop(d+' 与原始收益不符')
        plans[m['trade']]=dict(signal=d,targets=picks(m['rows']),missing=sum('1' in r['miss'] for r in m['rows']))
    if set(plans)!={b for a,b in zip(dates,dates[1:]) if a[:7]!=b[:7]}:
        raise g.Stop('调仓月份不连续')
    return dates,px,plans


def simulate(days,px,plans,model,bp):
    held={}
    cash=peak=1.
    last=None
    nav=[]
    turnover=dd=0.
    for d in days:
        if last:
            for n in held:
                held[n]*=px[d][n]/px[last][n]
        if d in plans:
            names=plans[d]['targets'][model] if model>=0 else sorted(POOL)
            held,cash,event=balance(held,cash,{n:1/len(names) for n in names},bp/10000)
            turnover+=event['turnover']
        value=cash+sum(held.values())
        peak=max(peak,value)
        dd=min(dd,value/peak-1)
        nav.append(value)
        last=d
    return nav,dd,turnover


def compare(months,start):
    dates,px,plans=archive(months)
    days=[d for d in dates[1:] if d>=start]
    if not days or days[0] not in plans:
        raise g.Stop('起点无调仓记录')
    base,base_dd,_=simulate(days,px,plans,-1,0)
    ends=[i for i,d in enumerate(days) if i==len(days)-1 or days[i+1][:7]!=d[:7]]
    def annual(v):
        return v**(252/(len(days)-1))-1
    results=[]
    for j,name in enumerate(RULES):
        runs=[]
        for bp in (5,20):
            nav,dd,turn=simulate(days,px,plans,j,bp)
            diffs=[nav[i]/nav[i-252]-base[i]/base[i-252] for i in range(252,len(days),21)]
            runs.append(dict(bp=bp,annual=annual(nav[-1]),excess=annual(nav[-1])-annual(base[-1]),
                             dd=dd,turn=turn/len(ends),wins=sum(x>1e-12 for x in diffs),n=len(diffs),
                             curve=[nav[i] for i in ends]))
        results.append(dict(name=name,runs=runs))
    return dict(start=days[0],end=days[-1],dates=[days[i] for i in ends],models=results,
                base=dict(annual=annual(base[-1]),dd=base_dd,curve=[base[i] for i in ends]),
                plans=[dict(day=d,**plans[d]) for d in days if d in plans])
