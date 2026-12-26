"""Offline reference checks with simulated observations."""
import sqlite3
from datetime import date, timedelta
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.routers import personal as p


def seed(path):
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    for m in (p.IndexKlineDaily, p.Stock, p.KlineDaily, p.AdjFactorDaily, p.EtfDailyBar):
        m.__table__.create(engine)
    c = sqlite3.connect(path)
    c.executescript("""
    CREATE TABLE fund_industry_exposure(ts_code, industry, total_w, end_date);
    INSERT INTO fund_industry_exposure VALUES ('510300.OF','银行',20,'20250331'),
    ('510300.OF','电子',25,'20250331'), ('510300.OF','电子',100,'20271231'),
    ('000001.OF','医药生物',40,'20250331');
    CREATE TABLE fund_nav_daily(ts_code, nav_date, adj_nav);
    CREATE TABLE sw_industry_daily(industry, trade_date, close);
    """)
    with Session(engine) as db:
        d = date(2025, 1, 1)
        for i in range(121):
            d += timedelta(days=3 if d.weekday()==4 else 1)
            key = d.strftime("%Y%m%d")
            v = 100+i/10+(i%3)
            db.add(p.IndexKlineDaily(symbol="sh000300",trade_date=d,open=v,close=v,high=v,low=v))
            for j,s in enumerate(("sh688166","sh600036")):
                w = v + i%(5+j)
                db.add(p.KlineDaily(symbol=s,trade_date=d,open=w,close=w,low=w,high=w,adj="none"))
                db.add(p.AdjFactorDaily(symbol=s,trade_date=d,adj_factor=2))
            db.add(p.EtfDailyBar(symbol="510300.SH",trade_date=d,pct_chg=i%3-1))
            c.execute("INSERT INTO fund_nav_daily VALUES ('000001.OF',?,?)",(key,v))
            for n in ("银行","医药生物","电子"):
                c.execute("INSERT INTO sw_industry_daily VALUES (?,?,?)",(n,key,v))
        db.commit()
    c.commit()
    c.close()
    return engine


def attach(app, path):
    engine = seed(path)
    def session():
        with Session(engine) as db:
            yield db
    app.include_router(p.router, prefix="/api/v1")
    app.dependency_overrides[p.get_db] = session


def test_reference(tmp_path, monkeypatch):
    path = tmp_path/"research.db"
    monkeypatch.setenv("QUANT_RESEARCH_DB",str(path))
    app = FastAPI()
    attach(app,path)
    client = TestClient(app)
    url = "/api/v1/personal/reference"
    req = dict(day="2025-07-01",assets=[dict(kind=k,code=s) for k,s in
        [("股票","688166"),("ETF","510300"),("基金","000001")]])
    data = client.post(url,json=req).json()
    assert len(data["days"])==120
    assert data["assets"]["ETF510300"]["weights"]=={"银行":.2,"电子":.25}
    assert data["assets"]["ETF510300"]["returns"][1]==.01
    assert data["assets"]["基金000001"]["returns"]==data["market"]
    assert data["assets"]["股票688166"]["returns"][0]>0
    assert data["industries"]["银行"]==data["market"]
    monkeypatch.setenv("QUANT_RESEARCH_DB",str(tmp_path/"missing.db"))
    assert client.post(url,json=req).json()["warnings"]
    assert not (tmp_path/"missing.db").exists()
    req["assets"][0]["value"]=100
    assert client.post(url,json=req).status_code==422
