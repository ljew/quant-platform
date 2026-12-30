"""Fixed monthly risk experiments using the 5 bp V42 shadow account."""
from app import risk42 as r,allocation41 as a
from app.sw_guard import Stop

NAMES=['V42 前五','动态预算','回撤减半','广度恢复','动态预算＋恢复']


def drawdowns(days,nav):
    peak=1.
    out={}
    for d,v in zip(days,nav,strict=True):
        peak=max(peak,v)
        out[d]=v/peak-1
    return out


def adjust(p,dd,k):
    strong=p['breadth']>=20
    boost=k in (1,4) and strong
    cut=k>=2 and dd<=-.10+1e-12 and not (k>=3 and strong)
    w=p['joint']
    if boost:
        equity=min(p['exposure'],.125/p['vol']) if p['vol'] else p['exposure']
        gold=min(.25,(1-equity)/3)
        w=r.overlay([equity,1-equity-gold,gold],p['cov'],(.10,.02,.03),.125)
    if cut:
        w=[x*.5 for x in w]
    state='预算提高' if boost else '持仓减半' if cut else '广度解除减仓' if k>=3 and dd<=-.10+1e-12 else '沿用 V42'
    return dict(p,joint=w,state=state,shadow=dd,cut=cut,
                changed=any(abs(x-y)>1e-10 for x,y in zip(w,p['joint'])))


def compare(months,year='2018',delay=0):
    if year not in ('2018','2020','2023') or delay not in (0,1):
        raise Stop('不支持该实验区间')
    dates,px,plans=a.load(months)
    days,base=r.schedule(dates,px,plans,year,delay)
    dd=drawdowns(days,a.path(days,px,base,4,5)['nav'])
    models=[]
    for k,name in enumerate(NAMES):
        orders={}
        for d,p in base.items():
            t=p['signal']
            if t>=d or (t>=days[0] and t not in dd):
                raise Stop('信号日无法核验')
            orders[d]=adjust(p,dd[t] if t>=days[0] else 0.,k)
        h=a.compare_orders(days,px,orders,delay,[(4,name)])
        m=h['models'][0]
        for row in m['orders']:
            p=orders[row['day']]
            sigma,rc=r.risk(p['joint'],p['cov'])
            row.update(state=p['state'],shadow=p['shadow'],leaders=p['leaders'],sigma=sigma,rc=rc,corr=p['corr'])
        m.update(changed=sum(p['changed'] for p in orders.values()),active=sum(p['cut'] for p in orders.values()))
        models.append(m)
    return dict(h,models=models)
