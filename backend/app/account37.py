"""One local, prospective, paper-only ETF ledger. No brokerage adapter."""
import json
import os
import time
import logging
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from app import sw_guard as g, etf35 as e
from app.continuous36 import balance
from app.month33 import write


def create(now,capital,bp):
    return dict(created=now.isoformat(timespec='seconds'),capital=capital,bp=bp,
                cash=capital,positions={},days=[],plans=[],trades=[],auto=False,
                through=(now.date()-timedelta(days=1)).isoformat(),status='等待首次核验')


def pending(a):
    return next((p for p in a['plans'] if not p.get('filled')),None)


def freeze(a,m,rows,now):
    day=now.date().isoformat()
    if not m.get('forward') or m['date']!=day or (now.hour,now.minute)<(18,30) or m['issued']>now.isoformat(' '):
        raise g.Stop('只接受当晚已核验的月末信号')
    if pending(a) or any(p['signal']==day for p in a['plans']):
        raise g.Stop('已有调仓计划，不重复生成')
    if len(rows)!=5 or any(r.get('blocked') for r in rows):
        raise g.Stop('候选成交额不全，未冻结计划')
    if [r['industry'] for r in rows]!=[r['name'] for r in m['rows'][:5]]:
        raise g.Stop('行业排序与原始记录不符')
    codes=[r['code'] for r in rows if r['weight']]
    if len(set(codes))!=len(codes):
        raise g.Stop('持仓代码重复')
    a['plans'].append(dict(signal=day,issued=m['issued'],created=now.isoformat(timespec='seconds'),
                           targets=rows,missing=[r['name'] for r in m['rows'][:5] if '1' in r['miss']]))


def book(a,day,quotes,stamp):
    if day<=a['through'] or day>g.cutoff(stamp).isoformat():
        raise g.Stop('日期已记账或未到核验时间')
    old=a['positions']
    plan=pending(a)
    if plan and plan['signal']>=day:
        plan=None
    if plan and day[:7]==plan['signal'][:7]:
        raise g.Stop('月末日历冲突，暂停记账')
    targets={r['code']:r for r in plan['targets'] if r['weight']} if plan else {}
    prices={}
    for code in sorted(set(old)|set(targets)):
        close,amount,unit,adj=quotes.get(code,(None,)*4)
        if not all(e.valid(v) for v in (close,amount,unit,adj)):
            raise g.Stop(f'{day} · {code} 缺行情、成交额或复权净值，暂停记账')
        prices[code]=close*(adj/unit)
    marked={k:p['value']*prices[k]/p['price'] for k,p in old.items()}
    cash=a['cash']
    rate=a['bp']/10000
    holdings=marked
    fee=0.
    trades=[]
    if plan:
        holdings,cash,event=balance(marked,cash,{k:v['weight'] for k,v in targets.items()},rate)
        fee=event['fee']
        for k in sorted(set(marked)|set(holdings)):
            change=holdings.get(k,0)-marked.get(k,0)
            if abs(change)>1e-8:
                trades.append(dict(day=day,code=k,industry=(targets.get(k) or old[k])['industry'],
                                   amount=change,fee=abs(change)*rate,close=quotes[k][0],signal=plan['signal']))
    value=cash+sum(holdings.values())
    prev=a['days'][-1]['value'] if a['days'] else a['capital']
    peak=max(value,a['days'][-1]['peak'] if a['days'] else a['capital'])
    pos={}
    for k,v in holdings.items():
        info=targets.get(k) or old[k]
        pos[k]=dict(industry=info['industry'],name=info['name'],value=v,price=prices[k],
                    close=quotes[k][0],pnl=marked.get(k,0)-old.get(k,{}).get('value',0))
    if plan:
        plan['filled']=day
    a['days'].append(dict(day=day,value=value,pnl=value-prev,ret=value/prev-1,peak=peak,
                          drawdown=value/peak-1,cash=cash,fee=fee,recorded=stamp.isoformat(timespec='seconds'),
                          marks=prices))
    a['trades'].extend(trades)
    a.update(cash=cash,positions=pos,through=day)


def prices(main,codes,days,fetch):
    result={d:{} for d in days}
    if not days or not codes:
        return result
    first,last=days[0],days[-1]
    for code in sorted(codes):
        bars,nav={},{}
        if main.is_file():
            with closing(g.connect(main)) as db:
                db.row_factory=sqlite3.Row
                for r in e.lookup(db,'select trade_date,close,amount from etf_daily_bar where symbol=? and trade_date between ? and ?',(code,first,last)):
                    bars[r['trade_date']]=(r['close'],r['amount'])
                for r in e.lookup(db,'select nav_date,unit_nav,adj_nav from fund_nav where ts_code=? and nav_date between ? and ?',(code,first.replace('-',''),last.replace('-',''))):
                    nav[date.fromisoformat(r['nav_date']).isoformat()]=(r['unit_nav'],r['adj_nav'])
        for dest,api,field,x,y in [(bars,'fund_daily','trade_date','close','amount'),(nav,'fund_nav','nav_date','unit_nav','adj_nav')]:
            if all(d in dest and all(e.valid(v) for v in dest[d]) for d in days):
                continue
            rows=fetch(api,','.join(['ts_code',field,x,y]),ts_code=code,
                       start_date=first.replace('-',''),end_date=last.replace('-',''))
            seen=set()
            for r in rows:
                d=date.fromisoformat(r[field]).isoformat()
                if r['ts_code']!=code or not first<=d<=last or d in seen:
                    raise g.Stop(api+' 日期或代码异常')
                seen.add(d)
                if d in result:
                    dest[d]=(r[x],r[y])
        for d in days:
            result[d][code]=bars.get(d,(None,None))+nav.get(d,(None,None))
    return result


def advance(a,root,research,main,now,review,fetch,clock):
    end=g.cutoff(now)
    start=date.fromisoformat(a['through'])+timedelta(days=1)
    days=[]
    if start<=end:
        with closing(g.connect(research)) as db:
            flags=dict(db.execute('select day,opened from sw_calendar20 where day between ? and ?',(g.key(start),g.key(end))))
        for i in range((end-start).days+1):
            d=start+timedelta(days=i)
            flag=flags.get(g.key(d))
            if flag not in (0,1) or (flag and d.weekday()>4):
                raise g.Stop('请先在日线轮动核验交易日历 · '+str(d))
            if flag:
                days.append(d.isoformat())
    while days:
        plan=pending(a)
        codes=set(a['positions'])
        if plan and days[0]>plan['signal']:
            codes.update(r['code'] for r in plan['targets'] if r['weight'])
            batch=days[:1]
        else:
            batch=[d for d in days if not plan or d<=plan['signal']]
        series=prices(main,codes,batch,fetch)
        for day in batch:
            book(a,day,series[day],clock())
        days=days[len(batch):]
    a['through']=max(a['through'],end.isoformat())
    return '已核对账本'


def plan_today(a,root,research,main,now,review,fetch,clock):
    end=g.cutoff(now)
    if pending(a):
        return '计划已冻结，等待下一交易日收盘'
    if end==now.date() and (root/'factors32'/(str(end)+'.json')).exists():
        m=next((x for x in review()['months'] if x['date']==str(end)),None)
        if not m or not m.get('forward'):
            raise g.Stop('当期信号未通过前推核验，维持原配置')
        # Use a separate cache; never use historical replay mappings.
        rows=e.load(root/'paper37',research,main,m,end,fetch)['rows']
        freeze(a,m,rows,clock())
        return '计划已冻结，等待下一交易日收盘'
    return "等待下一次月末信号"


def view(root):
    file=root/'paper37'/'ledger.json'
    a=json.loads(file.read_text()) if file.is_file() else None
    return dict(account=a,monthly=(root/'factors32'/'.auto33').exists(),
                scheduler=os.getenv('QUANT_SCHEDULERS','1')!='0')


def update(mode,capital=100000,bp=5,auto=False):
    import fcntl
    from app.routers.rotation import review32,score_folder,research_db,ROOT
    root=score_folder()
    folder=root/'paper37'
    folder.mkdir(parents=True,exist_ok=True)
    path=folder/'ledger.json'
    with (folder/'.lock').open('a') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise g.Stop('正在更新，请稍后刷新')
        a=view(root)['account']
        now=g.today()
        if mode=='create':
            if a is not None:
                raise g.Stop('已有模拟账户，不能覆盖')
            a=create(now,capital,bp)
            a['auto']=auto
            write(path,a,new=True)
        elif not a:
            raise g.Stop('请先创建模拟账户')
        elif mode in ('pause','enable'):
            a['auto']=mode=='enable'
            write(path,a)
            return view(root)
        elif mode=='nightly' and (not a['auto'] or a.get('attempt','')[:13]==now.isoformat()[:13]):
            return
        main=Path(os.getenv('QUANT_DB_PATH') or os.getenv('QUANT_DB') or ROOT/'data/quant_dev.db')
        def online(*args,**kw):
            time.sleep(.45)
            return g.provider(*args,**kw)
        a['attempt']=now.isoformat(timespec='seconds')
        messages=[]
        for task in (advance,plan_today):
            try:
                messages.append(task(a,root,research_db(),main,now,review32,online,g.today))
            except g.Stop as exc:
                messages.append('待处理 · '+str(exc))
            except Exception as exc:
                messages.append('待处理 · 核对日历、行情和研究库权限 '+type(exc).__name__)
        a['status']=' / '.join(messages)
        write(path,a)
        return view(root)


def nightly():
    from app.routers.rotation import score_folder
    root=score_folder()
    while True:
        try:
            if g.today().hour in (22,23) and (view(root)['account'] or {}).get('auto'):
                update('nightly')
        except Exception as exc:
            logging.getLogger(__name__).warning('paper37 %s',type(exc).__name__)
        time.sleep(600)
