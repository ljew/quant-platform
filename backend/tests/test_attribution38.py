from datetime import datetime
import sqlite3
import pytest
from app import attribution38 as a,account37 as p
from test_account37 import t,signal,q


def sample():
    b=p.create(t,100000,5)
    p.freeze(b,*signal(b),t)
    p.book(b,'2027-01-04',q,datetime(2027,1,4,22))
    stamp=datetime(2027,1,29,22)
    m,targets=signal(b,stamp,'B')
    p.freeze(b,m,targets,stamp)
    p.book(b,'2027-02-01',dict(A=(11,1,1,1),B=(2,1,1,1)),datetime(2027,2,1,22))
    prices={'2027-01-04':{n:100 for n in a.POOL},
            '2027-02-01':{n:105 if n=='银行' else 102 for n in a.POOL}}
    return b,prices


def test_exit_day():
    b,px=sample()
    result=a.analyze(b,px)
    x=result['parts']
    opening=b['days'][0]
    exposure=opening['value']-opening['cash']
    assert x['market']==pytest.approx(opening['value']*.021)
    assert x['allocation']==pytest.approx(-opening['cash']*.021)
    assert x['selection']==pytest.approx(exposure*.029)
    assert x['tracking']==pytest.approx(exposure*.05)
    assert x['unknown']==0
    assert x['cost']==pytest.approx(-b['days'][1]['fee'])
    assert [r['code'] for r in result['rows']]==['A']
    assert sum(x.values())==pytest.approx(result['pnl'])
    assert result['pnl']==pytest.approx(b['days'][-1]['pnl'])


def test_fee_and_total():
    b,px=sample()
    first=a.analyze(b,px,'2027-01-04')
    assert first['pnl']==pytest.approx(-b['trades'][0]['fee'])
    assert first['rows']==[]
    full=a.analyze(b,px,count=0)
    assert full['pnl']==pytest.approx(b['days'][-1]['value']-b['capital'])
    with pytest.raises(a.Stop):
        a.analyze(b,px,count=5)
    with pytest.raises(a.Stop):
        a.analyze(b,px,'2027-01-05')


def test_missing_and_mismatch():
    b,px=sample()
    del px['2027-01-04']['钢铁']
    x=a.analyze(b,px)
    assert x['missing']==['2027-02-01']
    assert x['parts']['unknown']==pytest.approx(x['pnl']-x['parts']['cost'])
    b['days'][-1]['pnl']+=1
    with pytest.raises(a.Stop):
        a.analyze(b,px)


def test_duplicate_price(tmp_path):
    path=tmp_path/'quotes.db'
    with sqlite3.connect(path) as db:
        db.execute('create table sw_industry_daily(industry,trade_date,close)')
        db.executemany('insert into sw_industry_daily values(?,?,?)',[('银行','20270104',100)]*2)
    assert a.closes(path,['2027-01-04'])['2027-01-04']['银行'] is None


def test_flat_cash():
    b=p.create(t,100000,5)
    for i in range(4,9):
        p.book(b,'2027-01-0'+str(i),{},datetime(2027,1,i,22))
    px={r['day']:{n:100-i for n in a.POOL} for i,r in enumerate(b['days'])}
    result=a.analyze(b,px,count=5)
    x=result['parts']
    assert x['allocation']>0 and x['allocation']==-x['market'] and result['pnl']==0
