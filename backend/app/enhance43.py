"""Historical single-change comparisons only. Never updates the live ranking."""
import csv,hashlib
from pathlib import Path
from statistics import fmean,pstdev
from app import allocation41 as a,risk42 as r
from app.sw_guard import Stop

NAMES=['V42 前五','固定前三','固定前八','广度调集中度','强趋势加仓','净上调变化','新高占比变化']
SHA='6c81fa92d4e79a39b60382e86ebd756b760b05d8cb1d94a0ea985de98f01ab08'


def inputs():
    path=Path(__file__).with_name('inputs43.csv')
    buf=path.read_bytes().replace(b'\r\n',b'\n')
    if hashlib.sha256(buf).hexdigest()!=SHA:
        raise Stop('变化因子归档校验失败')
    data={}
    for t,n,x,y in list(csv.reader(buf.decode().splitlines()))[1:]:
        data.setdefault(t,{})[n]=[float(v) if v else None for v in (x,y)]
    return data


def changes(data,t,prev,col):
    if col==0 and t[:4]!=prev[:4]:
        return {}
    diff={}
    for n,v in data.get(t,{}).items():
        old=data.get(prev,{}).get(n,[None,None])[col]
        if v[col] is not None and old is not None:
            diff[n]=v[col]-old
    if len(diff)<15 or pstdev(diff.values())<1e-12:
        return {}
    mu,sd=fmean(diff.values()),pstdev(diff.values())
    return {n:(x-mu)/sd for n,x in diff.items()}


def size(k,b):
    return {1:3,2:8,3:3 if b>=20 else 8 if b<=10 else 5}.get(k,5)


def compare(months,year='2018',delay=0):
    if year not in ('2018','2020','2023') or delay not in (0,1):
        raise Stop('不支持该实验区间')
    dates,px,plans=a.load(months)
    days,base=r.schedule(dates,px,plans,year,delay)
    data=inputs()
    by={m['date']:(m['rows'],prev['date']) for prev,m in zip(months,months[1:])}
    models=[]
    for k,name in enumerate(NAMES):
        orders={}
        for d,p in base.items():
            t,b=p['signal'],p['breadth']
            rows,prev=by[t]
            z=changes(data,t,prev,k-5) if k>=5 else {}
            names=[x['name'] for x in sorted(rows,key=lambda x:-x['score']-.25*z.get(x['name'],0))][:size(k,b)]
            q=dict(p,used=len(z))
            if k and set(names)!=set(p['leaders']):
                j=dates.index(t)
                cov=r.covariance([px[s] for s in dates[j-60:j+1]],names,len(names))
                q.update(leaders=names,cov=cov,vol=cov[0][0]**.5)
            if k==4 and b>=20:
                q['exposure']=1.
            if k:
                raw=a.targets(q,3)
                q['joint']=r.overlay([sum(raw[n] for n in q['leaders']),raw.get(a.BOND,0.),raw.get(a.GOLD,0.)],q['cov'])
            orders[d]=q
        h=a.compare_orders(days,px,orders,delay,[(4,name)])
        m=h['models'][0]
        for o in m['orders']:
            q=orders[o['day']]
            ref=base[o['day']]
            o.update(leaders=q['leaders'],used=q['used'],changed=set(q['leaders'])!=set(ref['leaders']) or
                     any(abs(x-y)>1e-10 for x,y in zip(q['joint'],ref['joint'])))
        m.update(changed=sum(o['changed'] for o in m['orders']),active=sum(o['used']>0 for o in m['orders']))
        models.append(m)
    return dict(h,models=models)
