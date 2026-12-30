from datetime import datetime, timedelta
import sqlite3
import pytest
from app import account37 as p

t=datetime(2026,12,31,22)
q={'A':(10,20,1,1)}
def signal(a,stamp=t,code='A'):
    names=['银行','钢铁','通信','汽车','煤炭']
    m=dict(date=str(stamp.date()),issued=str(stamp-timedelta(minutes=10)),forward=True,
           rows=[dict(name=n,miss='00000') for n in names])
    rows=[dict(industry=n,weight=0.) for n in names]
    rows[0].update(weight=.2,code=code,name='ETF')
    return m,rows


def test_freeze():
    a=p.create(t,100000,5)
    m,rows=signal(a)
    for stamp in (t-timedelta(minutes=20),t+timedelta(days=1)):
        with pytest.raises(p.g.Stop):
            p.freeze(a,m,rows,stamp)
    with pytest.raises(p.g.Stop):
        p.freeze(a,dict(m,forward=False),rows,t)
    p.freeze(a,m,rows,t)
    with pytest.raises(p.g.Stop):
        p.freeze(a,m,rows,t)
    assert len(a['plans'])==1


def test_book():
    a=p.create(t,100000,5)
    p.freeze(a,*signal(a),t)
    p.book(a,'2026-12-31',{},t)
    assert not a['positions']
    stamp=t+timedelta(days=5)
    with pytest.raises(p.g.Stop):
        p.book(a,'2027-01-04',{},stamp)
    assert len(a['days'])==1 and p.pending(a)
    p.book(a,'2027-01-04',q,stamp)
    assert not p.pending(a)
    assert a['days'][-1]['value']==pytest.approx(100000/1.0001)
    assert a['trades'][0]['fee']==pytest.approx(-a['days'][-1]['pnl'])
    with pytest.raises(p.g.Stop):
        p.book(a,'2027-01-04',q,stamp)
    p.book(a,'2027-01-05',{'A':(5,20,.5,1)},stamp)
    assert a['days'][-1]['pnl']==pytest.approx(0)
    assert len(a['trades'])==1


def test_change_and_cash():
    a=p.create(t,500000,20)
    p.freeze(a,*signal(a),t)
    p.book(a,'2027-01-04',q,t+timedelta(days=4))
    nxt=datetime(2027,1,29,22)
    p.freeze(a,*signal(a,nxt,'B'),nxt)
    p.book(a,'2027-02-01',dict(q,B=(2,30,1,1)),nxt+timedelta(days=3))
    assert set(a['positions'])=={'B'}
    assert a['trades'][1]['amount']<0
    assert a['cash']+a['positions']['B']['value']+sum(x['fee'] for x in a['trades'])==pytest.approx(500000)


def test_delayed_mark(tmp_path):
    db=tmp_path/'research'
    with sqlite3.connect(db) as c:
        c.execute('create table sw_calendar20(day,opened)')
        c.executemany('insert into sw_calendar20 values(?,?)',[('20261231',1),('20270101',0),('20270102',0),('20270103',0),('20270104',1)])
    a=p.create(t,100000,5)
    p.freeze(a,*signal(a),t)
    end=t+timedelta(days=4)
    def provider(api,fields,**params):
        assert params['start_date']=='20270104'
        return [dict(ts_code='A',trade_date='20270104',nav_date='20270104',close=10,amount=20,unit_nav=1,adj_nav=1)]
    for i in range(2):
        p.advance(a,tmp_path,db,tmp_path/'missing',end,None,provider,lambda:end)
    assert [d['day'] for d in a['days']]==['2026-12-31','2027-01-04']
    assert len(a['trades'])==1


def test_persist(tmp_path,monkeypatch):
    from app.routers import rotation
    monkeypatch.setattr(rotation,'score_folder',lambda:tmp_path)
    monkeypatch.setattr(rotation,'research_db',lambda:tmp_path/'missing')
    monkeypatch.setattr(p.g,'today',lambda:t)
    assert p.update('create',100000,5,True)['account']['auto']
    with pytest.raises(p.g.Stop):
        p.update('create',500000,20,False)
    a=p.update('pause')['account']
    assert not a['auto'] and a['capital']==100000 and '待处理' in a['status']
    assert p.view(tmp_path)['account']==a


def test_integration_plan_to_fill(tmp_path):
    (tmp_path/'factors32').mkdir()
    (tmp_path/'factors32'/'2026-12-31.json').touch()
    db=tmp_path/'sw'
    with sqlite3.connect(db) as c:
        c.execute('create table sw_calendar20(day,opened)')
        c.execute('create table sw_industry_daily(industry,trade_date,close)')
        for i in range(-60,5):
            d=t.date()+timedelta(days=i)
            c.execute('insert into sw_calendar20 values(?,?)',(p.g.key(d),int(d.weekday()<5 and i!=1)))
    def provider(api,fields,**params):
        if api=='fund_basic':
            return [dict(ts_code='599999.SH',name='测试银行ETF',benchmark='中证银行指数',list_date='20200101',
                         delist_date=None,m_fee=.5,c_fee=.1)]
        ds=[p.g.key(t.date()+timedelta(days=i)) for i in range(-60,5)]
        return [dict(ts_code='599999.SH',trade_date=d,nav_date=d,close=1,amount=20000,unit_nav=1,adj_nav=1)
                for d in ds if params['start_date']<=d<=params['end_date']]
    a=p.create(t,100000,5)
    m,_=signal(a)
    m['rows'] += [dict(name=n) for n in sorted(p.e.POOL-{r['name'] for r in m['rows']})]
    m['check']={}
    for i,row in enumerate(m['rows']):
        row['score']=30-i
    def run(fn,now):
        return fn(a,tmp_path,db,tmp_path/'main',now,lambda:dict(months=[m]),provider,lambda:now)
    run(p.advance,t)
    run(p.plan_today,t)
    assert p.pending(a) and not a['trades']
    run(p.advance,t+timedelta(days=4))
    assert a['plans'][0]['filled']=='2027-01-04'
    assert len(a['trades'])==1
    assert a['cash']/a['days'][-1]['value']==pytest.approx(.8)
