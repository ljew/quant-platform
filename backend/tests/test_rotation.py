from datetime import date, timedelta
import sqlite3

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers import rotation as rot


@pytest.fixture
def api(tmp_path, monkeypatch):
    db = tmp_path / "sample.db"
    monkeypatch.setenv("QUANT_RESEARCH_DB", str(db))
    monkeypatch.setattr(rot, "ROOT", tmp_path)
    app = FastAPI()
    app.include_router(rot.router, prefix="/api/v1")
    return TestClient(app), db


def seed(db):
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE sw_industry_daily(industry TEXT,trade_date TEXT,ret REAL,close REAL,PRIMARY KEY(industry,trade_date))")
        for i in range(130):
            day = (date(2020, 1, 1) + timedelta(days=i)).strftime("%Y%m%d")
            for j, name in enumerate(rot.SW_L1):
                if j == 30 and i == 125:
                    continue
                con.execute("INSERT INTO sw_industry_daily VALUES (?,?,?,?)",
                            (name, day, None, 100 + i * (31-j)))


def test_empty(api):
    c, db = api
    assert c.get("/api/v1/rotation").status_code == 503
    assert not db.exists()
    assert c.get("/api/v1/rotation/archive").status_code == 404


def test_data(api):
    c, db = api
    seed(db)
    url = "/api/v1/rotation"
    body = c.get(url).json()
    assert len(body["rows"]) == 31 and len(body["dates"]) == 61
    long = c.get(url+"?period=120").json()
    assert len(long["dates"])==len(long["rows"][0]["series"])==121
    first = body["rows"][0]
    assert first["rank"] == 1 and first["above"] and first["delta"] == 0
    assert first["returns"]["20"] == pytest.approx((100+129*31)/(100+109*31)-1)
    assert body["rows"][-1]["rank"] is None
    past = c.get(url+"?as_of=2020-01-21").json()
    assert past["asOf"] == "2020-01-21"
    assert past["rows"][0]["close"] == 720 and past["rows"][0]["delta"] is None
    assert c.get(url+"?period=7").status_code == 422
    assert c.get(url+"?as_of=2019-01-01").status_code == 404
    assert c.get(url+"?period=120").json()["rows"][0]["rank"] == 1
