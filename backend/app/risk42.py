"""Single fixed V42 risk overlay, fitted only to the trailing 60 daily returns."""
from math import sqrt,isfinite
from statistics import fmean
from app import allocation41 as a
from app.sw_guard import Stop

CAPS=(.08,.02,.03)
LIMIT=.10


def covariance(history,leaders,size=5):
    if len(history)!=61 or size not in (3,5,8) or len(leaders)!=size or len(set(leaders))!=size:
        raise Stop('需要连续 61 个收盘日及指定数量的不重复行业')
    series=[]
    for prev,now in zip(history,history[1:]):
        if not all(a.valid(row.get(k)) for row in (prev,now) for k in [*leaders,a.BOND,a.GOLD]):
            raise Stop('资产风险窗口存在缺失')
        series.append([fmean(now[k]/prev[k]-1 for k in leaders),
                       now[a.BOND]/prev[a.BOND]-1,now[a.GOLD]/prev[a.GOLD]-1])
    columns=list(zip(*series))
    centered=[[x-fmean(col) for x in col] for col in columns]
    return [[252*sum(x*y for x,y in zip(left,right))/59 for right in centered] for left in centered]


def risk(w,cov):
    marginal=[sum(x*y for x,y in zip(w,row)) for row in cov]
    variance=sum(x*y for x,y in zip(w,marginal))
    if not isfinite(variance) or variance < -1e-12:
        raise Stop('协方差异常')
    sigma=sqrt(max(variance,0))
    return sigma,[x*y/sigma if sigma>1e-12 else 0. for x,y in zip(w,marginal)]


def overlay(start,cov,caps=CAPS,limit=LIMIT):
    w=list(start)
    for _ in range(32):
        sigma,rc=risk(w,cov)
        if all(v<=cap+1e-12 for v,cap in zip(rc,caps)):
            break
        w=[x*cap/v if v>cap else x for x,cap,v in zip(w,caps,rc)]
    sigma,rc=risk(w,cov)
    # Uniform final scaling preserves contribution ratios, including negative hedges.
    ratio=max(1.,sigma/limit,*(v/cap for v,cap in zip(rc,caps)))
    return [x/ratio for x in w]


def schedule(dates,px,plans,year,delay):
    _,orders=a.schedule(dates,px,plans,year,delay)
    positions={d:i for i,d in enumerate(dates)}
    out={}
    for d,p in orders.items():
        j=positions[p['signal']]
        if j<60 or dates[j-60]<'2018-01-01':
            continue
        cov=covariance([px[t] for t in dates[j-60:j+1]],p['leaders'])
        raw=a.targets(p,3)
        w=[sum(raw[n] for n in p['leaders']),raw.get(a.BOND,0.),raw.get(a.GOLD,0.)]
        corrs=[]
        for u,v in ((0,1),(0,2),(1,2)):
            scale=sqrt(cov[u][u]*cov[v][v])
            corrs.append(cov[u][v]/scale if scale>1e-12 else None)
        out[d]=dict(p,cov=cov,control=w,joint=overlay(w,cov),corr=corrs)
    if not out:
        raise Stop('没有足够的风险预热数据')
    return dates[positions[min(out)]:],out


def compare(months,year='2018',delay=0):
    if year not in ('2018','2020','2023') or delay not in (0,1):
        raise Stop('不支持该实验区间')
    dates,px,plans=a.load(months)
    days,orders=schedule(dates,px,plans,year,delay)
    data=a.compare_orders(days,px,orders,delay,[(3,'V41 动态风险预算'),(4,'V42 组合风险预算')])
    for model,key in zip(data['models'],('control','joint')):
        for row in model['orders']:
            p=orders[row['day']]
            sigma,rc=risk(p[key],p['cov'])
            row.update(sigma=sigma,rc=rc,corr=p['corr'])
    for i,bp in enumerate((5,20)):
        control=data['models'][0]['runs'][i]['worst']
        nav=a.path(days,px,orders,4,bp)['nav']
        opening=nav[days.index(control['start'])] if control['start'] else 1.
        data['models'][1]['runs'][i]['matched']=nav[days.index(control['end'])]/opening-1
    return data
