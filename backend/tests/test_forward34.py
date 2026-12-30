"""Synthetic dates only. These fixtures never access a data provider."""
from datetime import date, datetime, timedelta
import json
import sqlite3
import pytest
from app import forward34 as forward, month33 as m, score32 as s
from app.sw_guard import Stop, key


def test_last_session():
    d=date(2027,1,29)
    rows=[dict(cal_date='20270130',is_open=0),dict(cal_date='20270131',is_open=0)]
    def provider(*a,**k):
        return rows
    assert forward.target(d,provider,key,Stop)==date(2027,1,31)
    rows.pop()
    with pytest.raises(Stop):
        forward.target(d,provider,key,Stop)
    rows[:]=[dict(cal_date='20261231',is_open=1)]
    assert forward.target(date(2026,12,30),provider,key,Stop)==date(2026,11,30)


@pytest.mark.parametrize('late',[False,True])
def test_forward(tmp_path,monkeypatch,late):
    path=tmp_path/'db'
    folder=tmp_path/'factors32'
    day=date(2026,12,31)
    names=sorted(m.g.NAMES-{'综合'})
    start=datetime(2026,12,31,21)
    done=start+timedelta(hours=4 if late else 0,minutes=5)
    monkeypatch.setattr(m.g,'today',lambda:done)
    prices=[day+timedelta(days=i) for i in range(40)]
    with sqlite3.connect(path) as db:
        db.execute('create table sw_calendar20(day text,opened integer)')
        db.execute('create table sw_industry_daily(industry text,trade_date text,close real)')
        for j,d in enumerate(prices):
            db.execute('insert into sw_calendar20 values(?,?)',(key(d),int(d.weekday()<5)))
            if d.weekday()<5:
                db.executemany('insert into sw_industry_daily values(?,?,?)',
                               [(n,key(d),100+i*j/100) for i,n in enumerate(names)])
    def provider(api,fields,**params):
        assert api=='trade_cal'
        return [dict(cal_date=key(d),is_open=int(d.weekday()<5))
                for d in [day-timedelta(days=i) for i in range(451)]]
    def collect(days,fetch,note):
        assert days[-1]==key(day)
        return dict(date=str(day),columns=list('LPNAH'),values={n:[v]*5 for n,v in zip(names,s.z(range(30)))},
                    miss=dict.fromkeys(names,'00000'))
    monkeypatch.setattr(m,'collect',collect)
    result=m.execute(folder,path,start,provider)
    assert ('已重建' if late else '已冻结') in result
    snap=folder/(str(day)+'.json')
    assert forward.receipt_path(snap).is_file()
    def report(t):
        return s.report([dict(date='2026-11-30',rows=[])],folder,path,t,names)
    initial=report(day)
    assert not initial['issues']
    first=initial['months'][-1]
    assert first['forward']==(not late)
    assert first['issued']==str(done)
    assert first['check']['status']=='等待下一交易日'
    assert initial['forward']['n']==0
    final=report(prices[-1])
    assert final['local']['n']==int(late)
    assert final['forward']['n']==int(not late)
    assert final['months'][-1]['rows']==first['rows']
    orig=snap.read_bytes()
    snap.write_bytes(orig+b' ')
    assert report(prices[-1])['issues']
    snap.write_bytes(orig)
    forward.receipt_path(snap).unlink()
    assert report(prices[-1])['issues']
    assert '不覆盖' in m.execute(folder,path,start,provider)
