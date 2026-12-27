import json
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.routers import director
from test_equity import attach
from test_sw_guard import accept_fixture


def test_steps(tmp_path,monkeypatch):
    app=FastAPI()
    db=tmp_path/"test.db"
    monkeypatch.setenv("QUANT_RESEARCH_DB",str(db))
    attach(app,db)
    accept_fixture(monkeypatch,db)
    app.include_router(director.router)
    client=TestClient(app)
    url="/director/review?live=true&steps=true"
    req=dict(roles=["stock","valuation","rotation"],code="688166",model=False)
    events=[json.loads(s) for s in client.post(url,json=req).text.splitlines() if s]
    assert events[0]["kind"]=="tool"
    assert events[-2]["kind"]=="facts" and events[-1]["kind"]=="result"
    assert events[-1]["review"]["calls"]==0
    steps=events[:-2]
    assert len(steps)==10
    for a,b in zip(steps[::2],steps[1::2]):
        assert a["name"]==b["name"] and "params" in a and b["ms"]>=0
    assert "F1" in steps[3]["refs"] and "V1" in steps[5]["refs"] and "R1" in steps[7]["refs"]
    assert client.post(url,json={"roles":["stock"]}).status_code==422
    assert client.post(url,json=dict(**{**req,"model":True,"call_limit":1})).status_code==422
