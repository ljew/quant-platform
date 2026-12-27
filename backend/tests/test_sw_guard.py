import sqlite3
from datetime import datetime,timedelta
import pytest
from app import sw_guard as g

stamp=datetime(2026,12,25,9,30)
end=g.cutoff(stamp)
days=[end-timedelta(days=i) for i in range(300)]
valid=[g.key(d) for d in days if d.weekday()<5][:126]


def source(api,fields,**args):
    if api=="trade_cal":
        return [dict(cal_date=g.key(d),is_open=int(d.weekday()<5)) for d in days]
    if api=="index_classify":
        return [dict(index_code=n,industry_name=n) for n in g.SW_L1]
    return [dict(ts_code=args["ts_code"],trade_date=d,close=100,pct_change=0)
            for d in valid if args["start_date"]<=d<=args["end_date"]]


@pytest.fixture
def db(tmp_path,monkeypatch):
    file=tmp_path/"sw.db"
    monkeypatch.setenv("QUANT_RESEARCH_DB",str(file))
    with sqlite3.connect(file) as c:
        c.execute("create table sw_industry_daily(industry text,trade_date text,ret real,close real,primary key(industry,trade_date))")
        c.executemany("insert into sw_industry_daily values(?,?,0,100)",[(n,d) for n in g.SW_L1 for d in valid[1:] if d!=valid[8]])
    return file


def test_fill(db):
    assert not g.status(db,stamp)["ok"]
    assert g.sync(db,stamp,source)["count"]==62
    assert g.status(db,stamp)["latest"]==valid[1]
    assert g.sync(db,stamp,source,True)["added"]==62
    assert g.status(db,stamp)["ok"]
    assert g.sync(db,stamp,source,True)["added"]==0
    assert not g.status(db,stamp.replace(hour=20))["ok"]
    with sqlite3.connect(db) as c:
        c.execute("update sw_industry_daily set close=0 where industry='银行'")
    assert not g.status(db,stamp)["ok"]
    with pytest.raises(g.Stop):
        g.sync(db,stamp,source,True)


@pytest.mark.parametrize("error",["duplicate","conflict","calendar","missing","nan","name","code"])
def test_reject(db,error):
    def invalid(api,*args,**kw):
        rows=source(api,*args,**kw)
        if api=="trade_cal" and error=="calendar":return rows[:-1]
        if api=="index_classify" and error=="name":return rows[:-1]
        if api=="sw_daily":
            if error=="duplicate":return rows+rows[:1]
            if error=="conflict":rows[1]["close"]=112
            if error=="missing":return rows[1:]
            if error=="nan":rows[0]["close"]=float("nan")
            if error=="code":rows[0]["ts_code"]="unknown"
        return rows
    with pytest.raises(g.Stop):
        g.sync(db,stamp,invalid,True)
    assert g.status(db,stamp)["latest"]==valid[1]
    assert g.status(db,stamp)["last"][2]==0


def accept_fixture(monkeypatch,path):
    # Simulated historic snapshot for isolated model-format tests only.
    with sqlite3.connect(path) as db:
        latest=db.execute("select max(trade_date) from sw_industry_daily").fetchone()[0]
    monkeypatch.setattr(g,"status",lambda p:dict(ok=True,expected=latest))


def test_atomic_write_and_audit(db):
    with sqlite3.connect(db) as c:
        c.execute("""create trigger reject_insert before insert on sw_industry_daily
                     when new.industry='银行' begin select raise(abort,'reject'); end""")
    with pytest.raises(g.Stop):
        g.sync(db,stamp,source,True)
    with sqlite3.connect(db) as c:
        assert c.execute("select count(*) from sw_industry_daily").fetchone()[0]==124*31
        c.execute("drop trigger reject_insert")
    g.sync(db,stamp,source,True)
    with sqlite3.connect(db) as c:
        assert c.execute("select count(*) from sw_source20").fetchone()[0]==62


def test_stop_missing_token(monkeypatch):
    for key in ("QUANT_TUSHARE_TOKEN","TUSHARE_TOKEN"):
        monkeypatch.delenv(key,raising=False)
    with pytest.raises(g.Stop,match="凭据"):
        g.provider("sw_daily","close")


def test_due28(db):
    g.sync(db,stamp,source,True)
    assert not g.due(g.status(db,stamp),stamp)
    for t,expected in [(stamp.replace(hour=19),False),(stamp.replace(hour=20),True),
                       (stamp+timedelta(days=1),True)]:
        state=g.status(db,t)
        assert state["latest"]=="20261224" and state["expected"]=="20261225"
        assert g.due(state,t)==expected
    state["last"]=(str(t),"网络异常",0)
    assert not g.due(state,t+timedelta(minutes=20))


def test_repair28(db,monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.routers.rotation import router
    app=FastAPI()
    app.include_router(router)
    monkeypatch.setattr(g,"today",lambda:stamp)
    monkeypatch.setattr(g,"provider",source)
    monkeypatch.setattr(g.time,"sleep",lambda _:None)
    client=TestClient(app,base_url="http://127.0.0.1:8000")
    def post(action="preview",ticket="",origin="http://127.0.0.1:8000"):
        return client.post("/rotation/repair28",headers={"Origin":origin},json=dict(action=action,ticket=ticket))
    assert post(origin="http://example.com").status_code==403
    assert post("apply").status_code==409
    preview=post().json()
    assert preview["count"]==62 and not g.status(db,stamp)["ok"]
    def changed(*args,**kw):
        data=source(*args,**kw)
        if args[0]=="sw_daily":
            data[0]["close"]=112
        return data
    monkeypatch.setattr(g,"provider",changed)
    assert post("apply",preview["ticket"]).status_code==409
    assert post().json()["count"]==62
    monkeypatch.setattr(g,"provider",source)
    ticket=post().json()["ticket"]
    result=post("apply",ticket).json()
    assert result["added"]==62 and result["after"]["ok"]
    assert post("apply",ticket).status_code==409
    assert post().json()["count"]==0
