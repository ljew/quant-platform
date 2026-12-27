import json
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.routers import director as d
from app.database import get_db


def test_stream(monkeypatch):
    app=FastAPI()
    app.dependency_overrides[get_db]=lambda:None
    app.include_router(d.router)
    client=TestClient(app)
    monkeypatch.setattr(d,"collect",lambda *args:({"R1":dict(name="数据",date="2025-06-19",role="rotation",value={})},[]))
    monkeypatch.setattr(d.llm_config,"resolve_active",lambda:dict(configured=True,model="test",api_key="must-not-leak"))
    broken=[True]
    def mock(cfg,prompt,data):
        if "roles" in data:return data["roles"]
        if broken and broken.pop():
            return dict(text="invalid opinion",counter="x",next="y",refs=["fake"])
        return dict(text="完成",counter="反证",next="复核",refs=["R1"])
    monkeypatch.setattr(d,"invoke",mock)
    def call(**kw):
        r=client.post("/director/review?live=true",json=dict(roles=["rotation"],**kw))
        assert "must-not-leak" not in r.text and "invalid opinion" not in r.text
        return r
    assert call(model=True,call_limit=1).status_code==422
    r=call(model=True,retry=True)
    assert r.headers["content-type"].startswith("application/x-ndjson")
    rows=[json.loads(x) for x in r.text.splitlines() if x]
    assert [x["kind"] for x in rows]==["facts"]+["start","finish"]*4+["result"]
    assert rows[0]["review"]["calls"]==0
    assert rows[4]["step"]["status"]=="格式或引用异常" and rows[4]["answer"] is None
    assert rows[5]["step"]["attempt"]==2
    assert rows[-1]["review"]["summary"]["text"]=="完成"
    assert len(call(model=False).text.splitlines())==2
    debate=[json.loads(x) for x in call(model=True,focus="多空辩论").text.splitlines()]
    assert {x["step"]["name"] for x in debate if x["kind"]=="finish"}=={"多头","空头","风险复核"}
    monkeypatch.setattr(d.llm_config,"resolve_active",lambda:dict(configured=False))
    assert json.loads(call(model=True).text.splitlines()[-1])["review"]["partial"]
