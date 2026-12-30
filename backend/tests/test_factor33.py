from datetime import date,datetime,timedelta
import sqlite3
import pytest
from app import month33 as m,factor33 as f,score32
from app.sw_guard import Stop,key


def test_cutoffs():
    day=date(2026,12,31)
    def row(d,p,x):
        return dict(ts_code='s',ann_date=d,end_date=p,q_roe=x,q_profit_yoy=2,or_yoy=x)
    rows=[row('20251010','20250930',2),row('20261010','20260930',4),
          row('20261011','20260930',8),row('20261231','20261231',10)]
    assert dict(f.financial(rows,day))['s']==(2,4,2)
    assert dict(f.financial(rows+[row('20261010','20260930',7)],day))['s']==(None,None,2)
    def report(age,v):
        return dict(org_name='a b' if age>5 else 'ab',ts_code='x',quarter='2026Q4',
                    report_date=key(day-timedelta(days=age)),np=v)
    reports=[report(92,100),report(2,120),report(1,200)]
    assert f.revisions(reports,day)['x']==[.2]
    assert not f.revisions(reports+[report(2,90)],day)
    assert not f.revisions([report(92,0),report(2,90)],day)


def test_members_and_pages():
    row=dict(ts_code='a',l1_code='1',in_date='20260101',out_date='20261231')
    assert not f.members([row],'20261231')
    assert f.members([row],'20260101')=={'a':'1'}
    assert not f.members([row,dict(row,l1_code='2')],'20260101')
    with pytest.raises(Stop):
        list(m.pages(lambda *a,**k:[row]*1000,'dummy','a'))


def test_no_collection_before_month_end(tmp_path):
    assert '等待' in m.execute(tmp_path,None,datetime(2026,12,16),lambda *a,**k:pytest.fail())


def test_local_replay(tmp_path,monkeypatch):
    dbpath=tmp_path/'test.db'
    folder=tmp_path/'factors32'
    stamp=datetime(2027,1,5,21)
    monkeypatch.setattr(m.g,"today",lambda:stamp)
    days=[date(2026,12,31)+timedelta(days=i) for i in range(-450,6)]
    cal={key(d):int(d.weekday()<5) for d in days}
    names=sorted(m.g.NAMES)
    with sqlite3.connect(dbpath) as db:
        db.execute('create table sw_calendar20(day text,opened integer)')
        db.executemany('insert into sw_calendar20 values(?,?)',cal.items())
    stocks=[(i,str(i)+'-'+str(j)) for i in range(31) for j in range(6)]
    def mock(api,fields,**q):
        if api=='trade_cal':
            return [dict(cal_date=d,is_open=v) for d,v in cal.items()]
        if api=='index_classify':
            return [dict(index_code=str(i),industry_name=n) for i,n in enumerate(names)]
        if api=='index_member_all':
            c=q['l1_code']
            return [dict(ts_code=s,l1_code=c,in_date='20200101',out_date=None)
                    for i,s in stocks if str(i)==c and q['is_new']=='Y']
        if api=='sw_daily':
            i=int(q['ts_code'])
            return [dict(ts_code=str(i),trade_date=d,close=1000+i*j,vol=1,pe=10,pb=10+i*j)
                    for j,(d,v) in enumerate(cal.items()) if v and q['start_date']<=d<=q['end_date']]
        if api=='stk_factor':
            return [dict(ts_code=s,trade_date=q['trade_date'],close_hfq=10+int(i>12 and q['trade_date']=='20261231'))
                    for i,s in stocks]
        if api=='report_rc':
            return [dict(ts_code=s,quarter='2026Q4',report_date=d,org_name=org,np=v)
                    for i,s in stocks if i for org in ('X','Y') for d,v in [('20260801',100),('20261201',100+i)]
                    if q['start_date']<=d<=q['end_date']]
        assert api=='fina_indicator_vip'
        p=q['period']
        return [dict(ts_code=s,end_date=p,ann_date=key(date.fromisoformat(p)+timedelta(days=20)),
                     q_roe=i*int(p[:4]),or_yoy=i,q_profit_yoy=i) for i,s in stocks]
    assert '已重建' in m.execute(folder,dbpath,stamp,mock),m.status(folder)
    assert '不覆盖' in m.execute(folder,dbpath,stamp,mock)
    with sqlite3.connect(dbpath) as db:
        added,issues=score32.monthly(folder,db,stamp.date(),'2026-11-30',sorted(set(names)-{'综合'}))
    assert not issues and len(added)==1
    assert any(r['miss']=='00010' for r in added[0]['rows'])
