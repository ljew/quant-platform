"""Retrospective one-window paper portfolio. Never submits orders."""
import json
import os
import re
import sqlite3
import math
import time
from statistics import fmean,stdev
from datetime import date,timedelta
from pathlib import Path
from contextlib import closing
from app import sw_guard as g
from app.month33 import write

ALIASES = {
    '农林牧渔':['农业'], '基础化工':['化工'], '有色金属':['有色'],
    '家用电器':['家电'], '食品饮料':['食品'], '医药生物':['医药'],
    '交通运输':['交通运输'], '房地产':['地产'], '非银金融':['非银'],
    '建筑材料':['建材'], '国防军工':['军工'], '机械设备':['机械'],
    '石油石化':['油气'], '汽车':['汽车整车'], '电力设备':['电力设备'],
}
POOL = g.NAMES-{'综合'}
EXCLUDE = re.compile(r'联接|增强|港股|恒生|全球|海外|沪港|深港|中港|美股|纳斯达克|QDII|债券|杠杆|反向|红利|等权|策略|ESG|优选|现金流|香港|中韩|日经|标普|跨境')


def classify(name, benchmark):
    title = name.upper()
    b = ''.join(benchmark.upper().split())
    if not ('ETF' in title or '交易型开放式' in title) or EXCLUDE.search(title+b):
        return None
    # Only permit a full index name, never a substring such as 银行 in 银行间.
    b = re.sub(r'(?:的)?(?:收益率|涨跌幅)$','',b)
    b = re.sub(r'^(?:中证(?:全指|细分|申万)?|国证|申万(?:一级)?|上证|沪深300|深证|中证800|中证500)','',b)
    b = re.sub(r'(?:行业)?(?:全收益)?指数$','',b)
    if b=='化工产业主题':
        return '基础化工'
    return next((n for n in sorted(POOL) if b in [n]+ALIASES.get(n,[])),None)


def candidates(basics, names, first, signal):
    pool = {n:[] for n in names}
    for x in basics:
        n = classify(x['name'] or '',x['benchmark'] or '')
        if n not in pool or not re.fullmatch(r'(?:5\d{5}\.SH|1\d{5}\.SZ)',x['ts_code']):
            continue
        listed = x['list_date']
        if not listed or listed>first or (x['delist_date'] and x['delist_date']<=signal):
            continue
        pool[n].append(dict(code=x['ts_code'],name=x['name'],benchmark=x['benchmark'],
                            management=x['m_fee'],custody=x['c_fee']))
    return pool


def valid(x):
    return type(x) in (int,float) and math.isfinite(x) and x>0


def select(pool, days, bars):
    holdings=[]
    for n,items in pool.items():
        row=dict(industry=n,candidates=len(items),weight=0.,state='无匹配代理，留现金')
        ranked=[]
        for item in items:
            series=bars.get(item['code'],{})
            amounts=[series.get(d,[None,None])[1] for d in days]
            if not all(valid(v) for v in amounts):
                continue
            ranked.append(dict(item,amount=fmean(amounts)))
        if ranked:
            winner=min(ranked,key=lambda x:(-x['amount'],x['code']))
            row.update(winner)
            if winner['amount']>=.1:
                row.update(weight=.2,state='入选')
            else:
                row.update(state='日均不足千万，留现金')
        if len(ranked)<len(items):
            row.update(weight=0.,state='候选成交额不全，待核验',blocked=True)
        holdings.append(row)
    return holdings


def simulate(rows, window, bars, nav, indices):
    result=dict(rows=rows,observed=max(0,len(window)-1))
    if any(r.get('blocked') for r in rows):
        return dict(result,status='补齐信号日前 20 日成交额后再选基金')
    active=[r for r in rows if r['weight']]
    result['cash']=round(1-len(active)/5,2)
    if not active:
        return dict(result,status='无可用代理，不计算收益')
    if len(window)!=22:
        return dict(result,status='等待完整的 21 日观察期')
    result.update(start=window[0],end=window[-1])
    for r in active:
        code=r['code']
        values=[]
        for d in window:
            close,amount=bars.get(code,{}).get(d,(None,None))
            unit,adj=nav.get(code,{}).get(d,(None,None))
            if not all(valid(x) for x in (close,amount,unit,adj)):
                r.update(state='行情或复权净值不足')
                break
            values.append(close*(adj/unit))
        if len(values)!=22:
            continue
        r['gross']=values[-1]/values[0]-1
        ref=[indices.get(r['industry'],{}).get(d) for d in window]
        if all(valid(v) for v in ref):
            r['gap']=r['gross']-(ref[-1]/ref[0]-1)
            r['te']=stdev(values[i]/values[i-1]-ref[i]/ref[i-1] for i in range(1,22))*math.sqrt(252)
    if any('gross' not in r for r in active):
        return dict(result,status='持有期数据不全，不换标的、不结算')
    def net(bp):
        cost=bp/10000
        return sum(r['weight']*((1+r['gross'])*(1-cost)/(1+cost)-1) for r in active)
    return dict(result,status='已模拟 · 仅事后复核',gross=net(0),net5=net(5),net20=net(20))


def calendar(db,signal,cutoff,extra=None,fetch=None,period=None):
    start=signal-timedelta(days=60)
    end=min(cutoff,signal+timedelta(days=65))
    if period:
        from app.forward34 import month_end
        last=month_end(month_end(signal)+timedelta(days=1))
        end=min(cutoff,last+timedelta(days=18 if period=='bridge' else 0))
    flags=dict(db.execute('select day,opened from sw_calendar20 where day between ? and ?',
                          (g.key(start),g.key(end))))
    if extra is not None:
        expected=[g.key(start+timedelta(days=i)) for i in range((end-start).days+1)]
        if fetch and any(d not in flags and d not in extra for d in expected):
            rows=fetch('trade_cal','cal_date,is_open',exchange='SSE',start_date=expected[0],end_date=expected[-1])
            if sorted(r['cal_date'] for r in rows)!=expected or any(str(r['is_open']) not in ('0','1') for r in rows):
                raise g.Stop('补充交易日历缺失或重复')
            extra.update({r['cal_date']:int(r['is_open']) for r in rows})
        for d in expected:
            if d in extra:
                if extra[d] not in (0,1) or flags.get(d,extra[d])!=extra[d] or (extra[d] and date.fromisoformat(d).weekday()>4):
                    raise g.Stop('交易日历冲突，请先核对本机日历')
                flags[d]=extra[d]
    def walk(step,count):
        out=[]
        d=signal if step<0 else signal+timedelta(days=1)
        while start<=d<=end and len(out)<count:
            flag=flags.get(g.key(d))
            if flag not in (0,1):
                break
            if flag:
                out.append(g.key(d))
            d+=timedelta(days=step)
        return out
    past=walk(-1,20)[::-1]
    if len(past)!=20 or past[-1]!=g.key(signal):
        raise g.Stop('缺信号日或此前交易日历，请先核验申万日线')
    if period:
        window=[]
        for j in range(1,(end-signal).days+1):
            current=signal+timedelta(days=j)
            key=g.key(current)
            if flags.get(key) not in (0,1) or (flags[key] and current.weekday()>=5):
                raise g.Stop('交易日历不完整或冲突，请补数')
            if flags[key]:
                window.append(key)
                if current>last:
                    break
        if not window or (period=='bridge' and window[-1]<=g.key(last)):
            raise g.Stop('尚未到达下一调仓日，请改选较早的截止信号')
        return past,window
    window=walk(1,22)
    if len(window)<22 and any(g.key(signal+timedelta(days=j)) not in flags for j in range(1,(end-signal).days+1)):
        raise g.Stop('后续交易日历不足，请补数')
    return past,window


def lookup(db,sql,args=()):
    try:
        return [dict(r) for r in db.execute(sql,args)]
    except sqlite3.OperationalError:
        return []


def load(folder,dbpath,main,month,cutoff,fetch=None,period=None):
    signal=date.fromisoformat(month['date'])
    top=month['rows'][:5]
    names=[r['name'] for r in top]
    if signal>cutoff or len(month['rows'])!=30 or top[-1]['score']==month['rows'][5]['score']:
        raise g.Stop('信号日期、行业范围或第五名并列待核实')
    target=folder/'etf35'/(month['date']+'.json')
    cache=json.loads(target.read_text()) if target.exists() else {}
    extra=cache.get('calendar',{})
    with closing(g.connect(dbpath)) as db:
        past,future=calendar(db,signal,cutoff,extra,fetch,period)
        if future and (future[0][:6]==past[-1][:6] or
                       (month.get('trade') and future[0]!=month['trade'].replace('-',''))):
            raise g.Stop('起算日与评分日期不匹配')
        if not period and len(future)==22 and month['check'].get('end') and month['check']['end'].replace('-','')!=future[-1]:
            raise g.Stop('结算日与原评分核验记录不一致')
        indices={}
        if future:
            for n,d,v in db.execute('select industry,trade_date,close from sw_industry_daily where trade_date between ? and ?',(future[0],future[-1])):
                s=indices.setdefault(n,{})
                s[d]=v if d not in s else None
    basics=[]
    bars,nav={},{}
    if main.is_file():
        with closing(g.connect(main)) as db:
            db.row_factory=sqlite3.Row
            basics=lookup(db,"select ts_code,name,benchmark,list_date,delist_date,m_fee,c_fee from fund_basic where market='E'")
            for r in lookup(db,"select symbol,trade_date,close,amount from etf_daily_bar where trade_date between ? and ?",
                            (date.fromisoformat(past[0]).isoformat(),date.fromisoformat((past+future)[-1]).isoformat())):
                bars.setdefault(r['symbol'],{})[r['trade_date'].replace('-','')]=[r['close'],r['amount']]
    basics=cache.get('basic') or basics
    fields='ts_code,name,benchmark,list_date,delist_date,m_fee,c_fee'
    if fetch and not basics:
        basics=fetch('fund_basic',fields,market='E')
        if len(basics)>=15000:
            raise g.Stop('基金清单可能截断')
    if not basics:
        raise g.Stop('缺场内基金清单，请运行 ETF-Update.command')
    pool=candidates(basics,names,past[0],past[-1])
    codes={item['code'] for items in pool.values() for item in items}
    if len(codes)>100:
        raise g.Stop('匹配数量异常，请检查基金分类')
    for code in codes:
        bars.setdefault(code,{}).update(cache.get('bars',{}).get(code,{}))
    def supplement(code,days,kind):
        if not fetch or not days:
            return
        daily=kind=='fund_daily'
        dest=(bars if daily else nav).setdefault(code,{})
        if all(d in dest and all(valid(v) for v in dest[d]) for d in days):
            return
        cols='ts_code,trade_date,close,amount' if daily else 'ts_code,nav_date,unit_nav,adj_nav'
        response=fetch(kind,cols,ts_code=code,start_date=days[0],end_date=days[-1])
        seen=set()
        for r in response:
            d=r['trade_date' if daily else 'nav_date']
            if r['ts_code']!=code or d in seen or not days[0]<=d<=days[-1]:
                raise g.Stop(kind+' 返回错期或重复')
            seen.add(d)
            if d in days:
                dest[d]=[r['close'],r['amount']/1e5 if valid(r['amount']) else None] if daily else [r['unit_nav'],r['adj_nav']]
    for code in sorted(codes):
        supplement(code,past,'fund_daily')
    rows=select(pool,past,bars)
    for row in rows:
        if not row['weight'] or not future:
            continue
        code=row['code']
        nav[code]={}
        if main.is_file():
            with closing(g.connect(main)) as db:
                db.row_factory=sqlite3.Row
                for r in lookup(db,'select nav_date,unit_nav,adj_nav from fund_nav where ts_code=? and nav_date between ? and ?',(code,future[0],future[-1])):
                    nav[code][r['nav_date']]=[r['unit_nav'],r['adj_nav']]
        nav[code].update(cache.get('nav',{}).get(code,{}))
        supplement(code,future,'fund_daily')
        supplement(code,future,'fund_nav')
    if fetch:
        target.parent.mkdir(parents=True,exist_ok=True)
        write(target,dict(calendar=extra,basic=basics,bars={c:bars[c] for c in codes},nav=nav,stamp=g.today().isoformat()))
    if period:
        return rows,future,bars,nav,indices
    result=simulate(rows,future,bars,nav,indices)
    if 'net5' in result and month['check'].get('status')=='已结算' and month['check']['end'].replace('-','')==future[-1]:
        result.update(base=month['check']['base'],top=month['check']['top'])
    return result


def run(signal,fetch=None):
    from app.routers.rotation import review32,score_folder,research_db,ROOT
    report=review32()
    m=next((x for x in reversed(report['months']) if not signal or x['date']==signal),None)
    if not m or m['check']['status']=='非原始归档':
        raise g.Stop('没有匹配的有效信号')
    main=Path(os.getenv('QUANT_DB_PATH') or os.getenv('QUANT_DB') or ROOT/'data/quant_dev.db')
    return load(score_folder(),research_db(),main,m,g.cutoff(g.today()),fetch)


if __name__=='__main__':
    import sys,fcntl
    from app.routers.rotation import score_folder
    def online(*args,**kwargs):
        time.sleep(.45)
        return g.provider(*args,**kwargs)
    try:
        with (score_folder()/'.lock35').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            result=run(sys.argv[1] if len(sys.argv)>1 else '',online)
            print(result['status'])
            for row in result['rows']:
                print(row['industry'],row.get('code','—'),row['state'])
    except g.Stop as exc:
        raise SystemExit(str(exc))
    except Exception as exc:
        raise SystemExit('请检查研究库、数据字段或并发任务 '+type(exc).__name__)
