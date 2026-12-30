import sqlite3
from datetime import date,timedelta
import pytest
from app import continuous36 as c,etf35 as e


def block(days,prices,code='A',weight=.2):
    return dict(days=days,prices={code:prices},signal='2026-01-30',holdings=[],
                weights={code:weight} if weight else {},bench=[1]*len(days))


def test_flat_hold_and_boundary():
    flat=[block(['a','b'],[1,1]),block(['b','c'],[10,10])]
    out=c.simulate(flat,5)
    assert [x['day'] for x in out['curve']]==['a','b','c']
    assert out['events'][1]['turnover']==pytest.approx(0)
    assert out['net']==pytest.approx(1/1.0001-1)
    assert out['fee']==pytest.approx(-out['net'])
    assert out['drawdown']==pytest.approx(out['net'])
    assert out['annual'] is None
    flat[1]['days'][0]='d'
    with pytest.raises(e.g.Stop):
        c.simulate(flat,5)


def test_drift_and_new_fund():
    parts=[block(['a','b'],[10,15]),block(['b','c'],[20,10])]
    out=c.simulate(parts,0)
    assert out['events'][1]['sell']==pytest.approx(.08/1.1)
    assert out['net']==pytest.approx(-.01)
    assert out['drawdown']==pytest.approx(-.10)
    parts[1]['weights']={'B':.2}
    parts[1]['prices']={'B':[20,10]}
    out=c.simulate(parts,20)
    assert out['events'][1]['retained']==0
    assert out['events'][1]['sell']==pytest.approx(.3/1.1)
    assert out['net']<-.01


def test_cash_month_and_missing_benchmark():
    parts=[block(['a','b'],[1,1]),block(['b','c'],[],weight=0)]
    parts[1]['bench']=None
    out=c.simulate(parts,5)
    assert out['curve'][-1]['cash']==1
    assert out['base'] is None
    assert out['net']==pytest.approx(-out['fee'])
    assert all(x['base'] is None for x in out['curve'])


def test_gap():
    items=[dict(date=d,check=dict(status='已结算')) for d in ['2025-12-31','2026-01-30','2026-03-31']]
    with pytest.raises(e.g.Stop):
        c.span(items,'2026-03-31',3)


def test_three_months(tmp_path):
    dates=[date(2025,11,1)+timedelta(days=i) for i in range(200)]
    trade=[e.g.key(d) for d in dates if d.weekday()<5]
    sw=tmp_path/'sw'
    with sqlite3.connect(sw) as db:
        db.execute('create table sw_calendar20(day,opened)')
        db.execute('create table sw_industry_daily(industry,trade_date,close)')
        db.executemany('insert into sw_calendar20 values(?,?)',[(e.g.key(d),int(d.weekday()<5)) for d in dates])
        db.executemany('insert into sw_industry_daily values(?,?,?)',[(n,d,10+i) for n in e.POOL for i,d in enumerate(trade)])
    def fetch(api,fields,**params):
        if api=='fund_basic':
            return [dict(ts_code='599999.SH',name='测试银行ETF',benchmark='中证银行指数',list_date='20191101',
                         delist_date=None,m_fee=.5,c_fee=.1)]
        return [dict(ts_code='599999.SH',nav_date=d,trade_date=d,unit_nav=1,adj_nav=1,amount=50000,close=10+i)
                for i,d in enumerate(trade) if params['start_date']<=d<=params['end_date']]
    def build(provider):
        result=[]
        for i,day in enumerate(['2025-12-31','2026-01-30','2026-02-27']):
            m=dict(date=day,rows=[dict(name=n,score=-j) for j,n in enumerate(['银行']+sorted(e.POOL-{'银行'}))],
                   check={})
            data=e.load(tmp_path,sw,tmp_path/'main',m,dates[-1],provider,'bridge' if i<2 else 'last')
            result.append(c.prepare(m,data))
        return result
    parts=build(fetch)
    assert build(None)==parts
    out=c.simulate(parts,0)
    assert out['net']==pytest.approx(out['base'])
    assert [x['day'] for x in out['curve']]==[d for d in trade if '20260101'<=d<='20260331']
    assert c.simulate(parts,20)['net']<c.simulate(parts,5)['net']<out['net']
