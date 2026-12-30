"""Retrospective monthly portfolio, book at the close, no order routing."""
import os
import math
from datetime import date
from pathlib import Path
from app import etf35 as e
from app import sw_guard as g


def balance(old, cash, weights, rate):
    """Solve V_after + rate * sum(abs(target value - old value)) = V_before."""
    before=cash+sum(old.values())
    keys=sorted(set(old)|set(weights))
    after=before
    for _ in range(12):
        delta={k:after*weights.get(k,0)-old.get(k,0) for k in keys}
        buy=sum(max(0,x) for x in delta.values())
        sell=sum(max(0,-x) for x in delta.values())
        fee=rate*(buy+sell)
        after=before-fee
    held={k:w*after for k,w in weights.items()}
    cash_after=after*(1-sum(weights.values()))
    if cash_after < -1e-10 or abs(cash+sell-buy-fee-cash_after)>1e-9*before:
        raise g.Stop('现金核对失败')
    return held,max(0,cash_after),dict(buy=buy/before,sell=sell/before,fee=fee,
        turnover=(buy+sell)/before,cash=cash_after/after,retained=len(set(old)&set(weights)))


def prepare(month,data):
    rows,days,bars,nav,indices=data
    if any(r.get('blocked') for r in rows):
        raise g.Stop('候选成交额不足，请补数')
    weights={r['code']:r['weight'] for r in rows if r['weight']}
    if len(weights)!=sum(bool(r['weight']) for r in rows):
        raise g.Stop('重复 ETF，需核对映射')
    prices={}
    for code in weights:
        seq=[]
        for d in days:
            close,amount=bars[code].get(d,(None,None))
            unit,adj=nav[code].get(d,(None,None))
            if not all(e.valid(x) for x in (close,amount,unit,adj)):
                raise g.Stop(f'{code} 在 {d} 缺行情、成交或净值')
            seq.append(close*(adj/unit))
        prices[code]=seq
    exposure=sum(weights.values())
    bench=None
    if exposure==0:
        bench=[1.]*len(days)
    elif all(e.valid(indices.get(n,{}).get(d)) for n in e.POOL for d in days):
        bench=[1-exposure+exposure*sum(indices[n][d]/indices[n][days[0]] for n in sorted(e.POOL))/30 for d in days]
    return dict(signal=month['date'],days=days,prices=prices,weights=weights,bench=bench,
                holdings=[dict(industry=r['industry'],code=r.get('code') if r['weight'] else None,state=r['state']) for r in rows])


def simulate(blocks,bp):
    held={}
    cash=peak=base=1.
    drawdown=total=turnover=0.
    curve=[]
    events=[]
    complete=all(b['bench'] is not None for b in blocks)
    for block in blocks:
        days=block['days']
        if curve and curve[-1]['day']!=days[0]:
            raise g.Stop('调仓日不连续，停止模拟')
        # The prior portfolio earns the boundary day's return before the new trade.
        if curve:
            curve.pop()
        held,cash,event=balance(held,cash,block['weights'],bp/10000)
        total+=event['fee']
        turnover+=event['turnover']
        events.append(dict(event,day=days[0],signal=block['signal'],holdings=block['holdings']))
        for i,d in enumerate(days):
            if i:
                for code in held:
                    p=block['prices'][code]
                    held[code]*=p[i]/p[i-1]
            value=cash+sum(held.values())
            if not e.valid(value):
                raise g.Stop('净值异常')
            curve.append(dict(day=d,nav=value,base=base*block['bench'][i] if complete else None,
                              cash=cash/value))
        base=curve[-1]['base']
    for point in curve:
        peak=max(peak,point['nav'])
        drawdown=min(drawdown,point['nav']/peak-1)
    elapsed=len(curve)-1
    return dict(curve=curve,events=events,net=value-1,drawdown=drawdown,fee=total,
                turnover=turnover,base=base-1 if complete else None,
                annual=value**(252/elapsed)-1 if elapsed>=252 else None,
                positions={k:v/value for k,v in held.items()})


def span(months,signal,count):
    i=next((i for i,m in enumerate(months) if m['date']==signal),-1)
    if i<count-1 or count not in (3,6,12,24):
        raise g.Stop('所选截止信号之前没有足够月份')
    items=months[i-count+1:i+1]
    prev=None
    for m in items:
        d=date.fromisoformat(m['date'])
        n=d.year*12+d.month
        if prev is not None and n!=prev+1:
            raise g.Stop(m['date']+' 前缺月，不跨缺口计算')
        if m['check']['status']=='非原始归档':
            raise g.Stop(m['date']+' 归档异常')
        prev=n
    return items


def run(signal,count,fetch=None):
    from app.routers.rotation import review32,score_folder,research_db,ROOT
    months=span(review32()['months'],signal,count)
    main=Path(os.getenv('QUANT_DB_PATH') or os.getenv('QUANT_DB') or ROOT/'data/quant_dev.db')
    cutoff=g.cutoff(g.today())
    blocks=[]
    for i,month in enumerate(months):
        if fetch:
            print(month['date'],'检查行情与净值',flush=True)
        try:
            data=e.load(score_folder(),research_db(),main,month,cutoff,fetch,
                        'bridge' if i<count-1 else 'last')
            blocks.append(prepare(month,data))
        except g.Stop as exc:
            raise g.Stop(month['date']+' · '+str(exc)) from None
    if not any(b['weights'] for b in blocks):
        raise g.Stop('全部月份均无合格代理，不展示零收益')
    return dict(status='事后模拟',start=months[0]['date'],end=signal,
                runs={str(bp):simulate(blocks,bp) for bp in (0,5,20)})


if __name__=='__main__':
    import sys,fcntl,time
    from app.routers.rotation import score_folder
    def online(*args,**kwargs):
        time.sleep(.45)
        return g.provider(*args,**kwargs)
    try:
        with (score_folder()/'.lock35').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            result=run(sys.argv[1],int(sys.argv[2]),online)
            print('复核完成，截至',result['runs']['5']['curve'][-1]['day'])
    except g.Stop as exc:
        raise SystemExit(str(exc))
    except Exception as exc:
        raise SystemExit('请检查数据文件、输入或并发任务 '+type(exc).__name__)
