"""Read-only, close-to-close arithmetic attribution in CNY."""
from collections import defaultdict
from contextlib import closing
from statistics import fmean
from datetime import date
import math
import sqlite3
from app.etf35 import POOL,valid
from app.sw_guard import Stop,connect


def check(value,target,day):
    if not math.isclose(value,target,rel_tol=1e-10,abs_tol=.005):
        raise Stop(day+' 账本金额无法对平，请核对备份')


def closes(path,dates):
    out=defaultdict(dict)
    try:
        with closing(connect(path)) as db:
            for name,key,value in db.execute(
                'select industry,trade_date,close from sw_industry_daily where trade_date between ? and ?',
                (dates[0].replace('-',''),dates[-1].replace('-',''))):
                if name in POOL:
                    row=out[date.fromisoformat(key).isoformat()]
                    row[name]=value if name not in row else None
    except (Stop,sqlite3.Error,OSError,ValueError,TypeError):
        return {}
    return out


def replay(a,end):
    trades=defaultdict(list)
    for t in a['trades']:
        trades[t['day']].append(t)
    old={}
    capital=cash=a['capital']
    prior=None
    for entry in a['days']:
        day=entry['day']
        if day>end:
            break
        if prior and day<=prior:
            raise Stop('账本日期重复或逆序')
        marks=entry['marks']
        held={}
        gross=[]
        for k,(industry,value,price) in old.items():
            if not valid(marks.get(k)):
                raise Stop(day+' 缺少原持仓估值')
            now=value*marks[k]/price
            gross.append(dict(code=k,industry=industry,opening=value,pnl=now-value))
            held[k]=(industry,now,marks[k])
        fees=0.
        for t in trades[day]:
            code=t['code']
            n,val,_=held.get(code,(t['industry'],0,None))
            if not valid(marks.get(code)) or n!=t['industry'] or n not in POOL:
                raise Stop(day+' 交易标的或行业异常')
            change=t['amount']
            check(abs(change)*a['bp']/10000,t['fee'],day)
            fees+=t['fee']
            cash-=change+t['fee']
            val+=change
            if val<-.005:
                raise Stop(day+' 出现负持仓')
            if abs(val)<1e-7:
                held.pop(code,None)
            else:
                held[code]=(n,val,marks[code])
        check(fees,entry['fee'],day)
        check(cash,entry['cash'],day)
        check(sum(v[1] for v in held.values())+cash,entry['value'],day)
        check(entry['value']-capital,entry['pnl'],day)
        check(sum(r['pnl'] for r in gross)-fees,entry['pnl'],day)
        yield day,prior,capital,gross,entry
        old,capital,prior=held,entry['value'],day


def analyze(a,prices,end=None,count=1):
    if not a or not a['days']:
        raise Stop('暂无已记账交易日')
    end=end or a['days'][-1]['day']
    dates=[x['day'] for x in a['days'] if x['day']<=end]
    if not dates or dates[-1]!=end:
        raise Stop('所选日期未记账')
    if count not in (0,1,5,20) or count>len(dates):
        raise Stop('所选区间的交易日不足')
    start=dates[-count]
    totals=dict(market=0.,allocation=0.,selection=0.,tracking=0.,cost=0.,unknown=0.)
    rows={}
    missing=[]
    daily=[]
    for day,prior,capital,legs,entry in replay(a,end):
        if day<start:
            continue
        before=prices.get(prior,{})
        after=prices.get(day,{})
        good=not prior or all(valid(before.get(n)) and valid(after.get(n)) for n in POOL)
        returns={n:after[n]/before[n]-1 for n in POOL} if good and prior else {}
        market=fmean(returns.values()) if returns else 0.
        exposure=sum(leg['opening'] for leg in legs)
        parts=dict(market=capital*market,allocation=(exposure-capital)*market,
                   selection=0.,tracking=0.,cost=-entry['fee'],unknown=0.)
        if not good:
            missing.append(day)
        for leg in legs:
            code=leg['code']
            n=leg['industry']
            item=rows.setdefault((code,n),dict(code=code,industry=n,pnl=0.,selection=0.,tracking=0.,unknown=0.,days=0,covered=0))
            item['days']+=1
            item['covered']+=int(good)
            item['pnl']+=leg['pnl']
            values={'unknown':leg['pnl']} if not good else {
                'selection':leg['opening']*(returns[n]-market),
                'tracking':leg['pnl']-leg['opening']*returns[n]}
            for key,v in values.items():
                item[key]+=v
                parts[key]+=v
        check(sum(parts.values()),entry['pnl'],day)
        daily.append(dict(day=day,pnl=entry['pnl'],complete=good,**parts))
        for key in totals:
            totals[key]+=parts[key]
    pnl=sum(x['pnl'] for x in daily)
    check(sum(totals.values()),pnl,end)
    return dict(start=start,end=end,pnl=pnl,parts=totals,missing=missing,
                inception=start==dates[0],daily=daily,
                rows=sorted(rows.values(),key=lambda r:-abs(r['pnl'])))


def report(root,path,end,count):
    from app.account37 import view
    a=view(root)['account']
    if not a or not a['days']:
        raise Stop('暂无已记账交易日，请先在行业轮动创建并更新模拟账户')
    dates=[d['day'] for d in a['days'] if not end or d['day']<=end]
    if not dates:
        raise Stop('未找到所选日期')
    return analyze(a,closes(path,dates[-count-1:] if count else dates),end,count)
