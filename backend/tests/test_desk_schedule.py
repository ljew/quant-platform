from datetime import date,datetime,timedelta
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine,select
from sqlalchemy.orm import Session
import pytest
from app.routers import desk_schedule as s
from test_equity import attach

@pytest.fixture
def env(tmp_path,monkeypatch):
    app=FastAPI()
    path=tmp_path/"test.db"
    monkeypatch.setenv("QUANT_RESEARCH_DB",str(path))
    monkeypatch.setattr(s.trading_calendar,"_CACHE_PATH",str(tmp_path/"cal.json"))
    attach(app,path)
    app.include_router(s.router)
    get=app.dependency_overrides[s.get_db]
    generator=get()
    db=next(generator)
    for m in (s.Run,s.Scope,s.Policy,s.NewsFeedItem,s.QuoteSnapshot,s.EtfQuoteIntraday):
        m.__table__.create(db.get_bind())
    stamp=datetime(2025,6,19,8,0)
    monkeypatch.setattr(s,"now",lambda:stamp)
    yield db,TestClient(app,base_url="http://testserver/desk-schedule/"),stamp
    generator.close()


def test_calendar():
    c=(set(),None,None)
    assert s.due("week",date(2025,6,20),c)
    assert not s.due("week",date(2025,6,19),c)
    assert not s.due("open",date(2025,10,1),c)
    assert s.due("month",date(2025,8,29),c)
    assert not s.due("month",date(2025,8,28),c)
    assert s.due("open",date(2027,1,5),c) is None
    a,b=date(2027,1,4),date(2027,1,6)
    assert not s.due("open",date(2027,1,5),({a,b},a,b))


def test_tick_and_skip(env,monkeypatch):
    db,client,stamp=env
    assert not any(p['enabled'] for p in client.get("").json()["plans"])
    assert client.post("setup",json=dict(kind="open",at="24:00",enabled=True)).status_code==422
    for kind,at in (("open","08:30"),("noon","11:35")):
        assert client.post("setup",json=dict(kind=kind,at=at,enabled=True)).is_success
    s.tick(db,stamp)
    assert not db.scalar(select(s.Run))
    t=stamp+timedelta(minutes=30)
    s.tick(db,t)
    s.tick(db,t+timedelta(seconds=30))
    assert s.save_run(db,"open",t,t) is None
    assert len(client.get("").json()["runs"])==1
    s.tick(db,stamp.replace(hour=12))
    logs=client.get("").json()["runs"]
    assert len(logs)==2 and logs[0]["status"]=="已跳过"
    assert client.post("run/open").is_success
    assert len(client.get("").json()["runs"])==3
    monkeypatch.setenv("QUANT_SCHEDULERS","0")
    s.start()
    assert not s._thread


def test_reports(env):
    db,client,stamp=env
    assert client.post("scope",json={"codes":["688166"],"amount":123}).status_code==422
    assert client.post("scope",json={"codes":["688166","688166"]}).is_success
    assert client.get("").json()["scope"]["n"]==1
    db.add(s.NewsFeedItem(uid="x",title="测试公告",source="demo",symbols="688166.SH",published_at=stamp,fetched_at=stamp))
    db.add(s.NewsFeedItem(uid="y",title="未来公告",source="demo",symbols="688166.SH",published_at=stamp+timedelta(days=1),fetched_at=stamp))
    db.add(s.EtfQuoteIntraday(symbol="000001.SH",sample_time=stamp.replace(hour=11,minute=30),price=3000,pre_close=2900))
    db.commit()
    for kind in s.JOB:
        uid=client.post("run/"+kind).json()["uid"]
        row=client.get("report/"+uid).json()
        assert row["body"] and row["status"]!="失败" and "未来公告" not in row["body"]
        if kind=="risk":
            assert "测试公告" in row["body"] and "可比 1 只" in row["body"]
        if kind=="noon":
            assert "3000.00" not in row["body"]
    assert "3000.00" in s.report(db,"noon",stamp.replace(hour=11,minute=35))[1]
    assert len(client.get("").json()["runs"])==6
    assert not client.get("?month=2025-05").json()["runs"]
    db.expire_all()
    s.tick(db,stamp+timedelta(days=7))
    assert db.get(s.Scope,1) is None
    assert client.get("report/notfound").status_code==404


def test_worker(tmp_path,monkeypatch):
    import time
    from sqlalchemy.orm import sessionmaker
    engine=create_engine("sqlite:///"+str(tmp_path/"schedule.db"))
    for m in (s.Run,s.Scope,s.Policy):
        m.__table__.create(engine)
    stamp=datetime(2025,6,19,8,30)
    with Session(engine) as db:
        db.add(s.Policy(kind="open",at="08:30",enabled=True,changed=stamp))
        db.commit()
    monkeypatch.setattr(s,"now",lambda:stamp)
    monkeypatch.setattr(s,"SessionLocal",sessionmaker(bind=engine))
    monkeypatch.setattr(s,"report",lambda *a:("已生成","测试"))
    monkeypatch.setenv("QUANT_SCHEDULERS","1")
    # compat 模式下旧 API 进程不起线程、由 legacy_biz_daemon 代起：本用例直接测 worker
    # 线程本身，需模拟 daemon 进程身份（否则 compat_skip_daemon 提前 return）。
    monkeypatch.setenv("QUANT_BIZ_DAEMON","1")
    monkeypatch.setattr(s,"_thread",None)
    monkeypatch.setattr(s,"_pulse",None)
    try:
        s.start()
        for _ in range(100):
            if s._pulse:break
            time.sleep(.02)
        with Session(engine) as db:
            assert db.get(s.Run,"open-2025-06-19").body=="测试"
    finally:
        s.shutdown()
