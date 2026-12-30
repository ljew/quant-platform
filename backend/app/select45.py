"""Hold V42 asset weights fixed. Change only the five selected industries."""
import csv,hashlib
from pathlib import Path
from app import allocation41 as a,risk42 as r
from app.score32 import z
from app.sw_guard import Stop

SHA='70179dfa9a6b0f44a7d9b140c626206cddfdcfa749ffc6ceb698cbf3962558c8'
NAMES=['V42 前五','修正幅度','资金流','盈利与资金确认']


def inputs():
    buf=Path(__file__).with_name('inputs45.csv').read_bytes().replace(b'\r\n',b'\n')
    if hashlib.sha256(buf).hexdigest()!=SHA:
        raise Stop('选行业输入校验失败')
    data={}
    for t,n,stamp,start,end,*x in list(csv.reader(buf.decode().splitlines()))[1:]:
        data.setdefault(t,{})[n]=[float(v) if v else None for v in x]
    if len(data)!=104 or any(set(x)!=set(a.POOL) for x in data.values()):
        raise Stop('资金面板不完整')
    return data


def ranks(col):
    valid={n:v for n,v in col.items() if v is not None}
    if len(valid)<15:
        return {}
    values=list(valid.values())
    return dict(zip(valid,z([sum((v>x)-(v<x) for x in values) for v in values])))


def factors(panel):
    rev,*flows=[ranks({n:v[i] for n,v in panel.items()}) for i in range(4)]
    names=sorted(set.intersection(*(set(x) for x in flows)))
    flow=dict(zip(names,z([sum(x[n] for x in flows) for n in names]))) if len(names)>=15 else {}
    both={n:min(rev[n],flow[n]) for n in rev.keys()&flow.keys()}
    return [{},rev,flow,both if len(both)>=15 else {}]


def select(rows,signal):
    return [x['name'] for x in sorted(rows,key=lambda x:-x['score']-.25*signal.get(x['name'],0.))[:5]]


def compare(months,year='2018',delay=0):
    if year not in ('2018','2020','2023') or delay not in (0,1):
        raise Stop('不支持该实验区间')
    dates,px,plans=a.load(months)
    days,base=r.schedule(dates,px,plans,year,delay)
    by={m['date']:m['rows'] for m in months}
    signals={t:factors(x) for t,x in inputs().items()}
    models=[]
    for k,name in enumerate(NAMES):
        orders={}
        for d,p in base.items():
            t=p['signal']
            sig=signals[t][k]
            leaders=select(by[t],sig) if k else p['leaders']
            j=dates.index(t)
            cov=r.covariance([px[s] for s in dates[j-60:j+1]],leaders)
            orders[d]=dict(p,leaders=leaders,vol=cov[0][0]**.5,
                           entered=sorted(set(leaders)-set(p['leaders'])),
                           exited=sorted(set(p['leaders'])-set(leaders)),
                           sigma=r.risk(p['joint'],cov)[0],coverage=len(sig))
        h=a.compare_orders(days,px,orders,delay,[(4,name)])
        m=h['models'][0]
        for o in m['orders']:
            q=orders[o['day']]
            o.update({field:q[field] for field in ('leaders','entered','exited','sigma','coverage')})
        m.update(changed=sum(bool(p['entered']) for p in orders.values()),
                 active=sum(p['sigma']>.10+1e-10 for p in orders.values()))
        models.append(m)
    return dict(h,models=models)
