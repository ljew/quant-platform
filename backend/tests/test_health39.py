from datetime import date,timedelta,datetime
import sqlite3
import pytest
from app import health39 as h, account37 as p
from test_account37 import t,signal


def test_rank_ties():
    assert h.rank_ic([1,1,2],[2,2,1])==-1
    assert h.rank_ic([1,1],[1,2]) is None


def test_cohorts():
    names=sorted(h.POOL)
    rows=[dict(name=n,factors=[i]*5,miss='10000' if i<16 else '00000',score=i) for i,n in enumerate(names)]
    r=dict(status='已结算',diff=.1,returns=dict(zip(names,range(30))))
    m=dict(date='2026-03-31',rows=rows,check=r)
    samples=[m,dict(m,external=True,check=dict(r,local=True)),dict(m,check=dict(r,local=True))]
    samples.extend([dict(m,forward=True,external=True,check=dict(r,local=True))]*12)
    assert h.signals(samples,False)['all']['n']==1
    f=h.signals(samples,True)
    assert f['all']['n']==12
    assert f['recent']['ic'][0]['n']==0
    assert f['previous']['ic'][1]['mean']==1


def test_windows():
    for n,k in [(251,0),(252,1),(272,1),(273,2),(294,3)]:
        days=[dict(day=str(i)) for i in range(n+1)]
        base=[1.]*(n+1)
        out=h.diagnostics(days,base,base,base)
        assert len(out['windows'])==k
        if k:
            assert out['rate']==0
            assert out['stressExcess']==0
        else:
            assert out['annual'] is None
    up=[1.001**i for i in range(n+1)]
    x=h.diagnostics(days,up,up,base)
    assert x['annual']==pytest.approx(1.001**252-1)
    assert x['rate']==1 and not x['alerts']
    assert 'rate' not in h.diagnostics(days,up,up,None)


def test_relative_drawdown():
    days=[dict(day=str(i)) for i in range(127)]
    base=[1.]*127
    nav=[1-i*.002 for i in range(127)]
    out=h.diagnostics(days,nav,nav,base)
    assert out['dd']==pytest.approx(-.252)
    assert len(out['alerts'])==2


def test_actual_ledger_and_gap(tmp_path):
    path=tmp_path/'sw'
    a=p.create(t,100000,20)
    p.freeze(a,*signal(a),t)
    start=date(2027,1,4)
    end=start+timedelta(days=390)
    with sqlite3.connect(path) as db:
        db.execute('create table sw_calendar20(day,opened)')
        db.execute('create table sw_industry_daily(industry,trade_date,close)')
        for i in range(391):
            d=start+timedelta(days=i)
            db.execute('insert into sw_calendar20 values(?,?)',(h.g.key(d),int(d.weekday()<5)))
            if d.weekday()<5:
                db.executemany('insert into sw_industry_daily values(?,?,100)',[(n,h.g.key(d)) for n in h.POOL])
                p.book(a,str(d),{'A':(10+i/100,1,1,1)},datetime.combine(d,t.time()))
    result=h.audit(a,path,end)
    assert result['stress']==pytest.approx(a['days'][-1]['value']/100000-1)
    assert result['net']>result['stress']>0 and result['rate']==1
    with sqlite3.connect(path) as db:
        db.execute('delete from sw_industry_daily where industry="银行"')
    assert 'rate' not in h.audit(a,path,end)
    with sqlite3.connect(path) as db:
        db.execute('delete from sw_calendar20 where day="20270104"')
    with pytest.raises(h.g.Stop):
        h.audit(a,path,end)
