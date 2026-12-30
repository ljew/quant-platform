import sqlite3
import pytest
from datetime import date,timedelta
from app import etf35 as e


def test_index_only():
    assert e.classify('银行ETF','中证银行指数收益率')=='银行'
    assert e.classify('化工ETF','中证细分化工产业主题指数')=='基础化工'
    assert not e.classify('银行ETF联接','中证银行指数')
    assert not e.classify('银行ETF','中证银行间债券指数')
    assert not e.classify('银行ETF','中证银行指数收益率×90%+利息×10%')
    assert not e.classify('恒生ETF','恒生银行指数')


def test_choose():
    past=list(range(20))
    pool={'银行':[dict(code='B'),dict(code='A')],'传媒':[]}
    bars={code:{i:[5,.1] for i in past} for code in 'BA'}
    bars['B'][21]=[10,10000]
    a,b=e.select(pool,past,bars)
    assert a['code']=='A' and a['weight']==.2 and b['weight']==0
    del bars['B'][2]
    assert e.select(pool,past,bars)[0]['blocked']
    bars['A'][3]=[1,.05]
    assert e.select({'银行':[dict(code='A')]},past,bars)[0]['weight']==0


def test_window():
    days=list(range(22))
    bars={'a':{d:[1 if d<10 else .5,1] for d in days}}
    nav={'a':{d:[1 if d<10 else .5,1] for d in days}}
    def run(window):
        return e.simulate([dict(code='a',weight=.2,industry='银行')],window,bars,nav,
                          {'银行':{d:2 for d in days}})
    out=run(days)
    assert out['cash']==.8 and out['gross']==0 and out['rows'][0]['te']==0
    assert out['net5']==pytest.approx(.2*(.9995/1.0005-1))
    assert out['net20']<out['net5']
    assert 'net5' not in run(days[:-1])
    del nav['a'][4]
    assert 'net5' not in run(days)


def test_local_and_optional(tmp_path):
    main=tmp_path/'main'
    db=tmp_path/'sw'
    signal=date(2026,11,30)
    dates=[signal+timedelta(days=i) for i in range(-60,41)]
    with sqlite3.connect(db) as c:
        c.execute('create table sw_calendar20(day,opened)')
        c.execute('create table sw_industry_daily(industry,trade_date,close)')
        c.executemany('insert into sw_calendar20 values(?,?)',[(e.g.key(d),int(d.weekday()<5)) for d in dates])
    with sqlite3.connect(main) as c:
        c.execute('create table fund_basic(ts_code,name,benchmark,list_date,delist_date,m_fee,c_fee,market)')
        c.execute("insert into fund_basic values('599999.SH','银行ETF','中证银行指数','20200101',null,.5,.1,'E')")
    month=dict(date=str(signal),rows=[dict(name=n,score=-i) for i,n in enumerate(['银行']+sorted(e.POOL-{'银行'}))],check={})
    def fetch(api,fields,**kw):
        assert kw['ts_code']=='599999.SH'
        return [dict(ts_code='599999.SH',trade_date=d,nav_date=d,close=1,amount=50000,unit_nav=1,adj_nav=1)
                for d in map(e.g.key,dates) if kw['start_date']<=d<=kw['end_date']]
    def run(provider=None):
        return e.load(tmp_path,db,main,month,dates[-1],provider)
    assert 'net5' not in run()
    assert run(fetch)['rows'][0]['amount']==.5
    assert run()['net5']<0
    assert run()['rows'][0]['management']==.5


def test_calendar_cache():
    db=sqlite3.connect(':memory:')
    db.execute('create table sw_calendar20(day,opened)')
    signal=date(2026,11,30)
    dates=[signal+timedelta(days=i) for i in range(-60,41)]
    extra={}
    def provider(*a,**k):
        return [dict(cal_date=e.g.key(d),is_open=int(d.weekday()<5)) for d in dates]
    days=e.calendar(db,signal,dates[-1],extra,provider)
    assert days==e.calendar(db,signal,dates[-1],extra)
    assert len(days[1])==22
    db.execute("insert into sw_calendar20 values('20261130',0)")
    with pytest.raises(e.g.Stop):
        e.calendar(db,signal,dates[-1],extra)
