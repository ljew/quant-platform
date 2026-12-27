import json
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.routers import director
from test_equity import attach


def test_director(tmp_path,monkeypatch):
    path=tmp_path/"demo.db"
    monkeypatch.setenv("QUANT_RESEARCH_DB",str(path))
    app=FastAPI()
    attach(app,path)
    from test_sw_guard import accept_fixture
    accept_fixture(monkeypatch,path)
    app.include_router(director.router)
    client=TestClient(app)
    seen=[]
    broken=set()
    def chat(cfg,messages,**kwargs):
        obj=json.loads(messages[-1]["content"])
        seen.append(obj)
        if "roles" in obj:
            if "plan" in broken:
                return '{"stress":"unapproved"}'
            return json.dumps(obj["roles"])
        if "opinions" in obj:
            refs=["F1"] if "final" in broken else list(obj["evidence"])
        else:
            refs=list(obj["evidence"])
            if "bad" in broken and "V1" in refs:
                refs=["F1"]
        return json.dumps(dict(text="测试结论",counter="反证",next="复核",refs=refs))
    monkeypatch.setattr(director.llm_config,"resolve_active",lambda:dict(configured=True))
    monkeypatch.setattr(director.llm_config,"chat",chat)
    body=dict(code="688166",roles=["stock","valuation","rotation"])
    def post(**changes):
        return client.post("/director/review",json={**body,**changes})
    r=post().json()
    assert r["calls"]==0 and not seen
    assert {"F1","C1","V1","V2","R1"}<=set(r["evidence"])
    assert any("同行业20日收益一致" in s for s in r["checks"])
    for n in (5,60,120):
        result=post(period=n).json()
        assert f"return{n}" in result["evidence"]["R1"]["value"][0]
        assert any(f"同行业{n}日收益一致" in s for s in result["checks"])
    assert post(period=30).status_code==422
    assert post(notes="secret").status_code==422
    assert post(roles=["weak"]).status_code==422
    assert post(roles=["stock"],code=None).status_code==422
    r=post(model=True).json()
    assert r["calls"]==len(seen)==5 and r["summary"] and len(r["opinions"])==3
    broken.add("final")
    r=post(model=True).json()
    assert r["summary"] is None and r["partial"]
    broken.clear()
    broken.update(["bad","plan"])
    r=post(model=True).json()
    assert r["planner"]=="本地分工" and "valuation" not in r["opinions"]
    assert r["summary"] and "V1" not in r["summary"]["refs"]
    monkeypatch.setattr(director.llm_config,"resolve_active",lambda:dict(configured=False))
    assert post(model=True).json()["calls"]==0


def test_two_sides(tmp_path,monkeypatch):
    path=tmp_path/"demo.db"
    monkeypatch.setenv("QUANT_RESEARCH_DB",str(path))
    app=FastAPI()
    attach(app,path)
    from test_sw_guard import accept_fixture
    accept_fixture(monkeypatch,path)
    app.include_router(director.router)
    client=TestClient(app)
    monkeypatch.setattr(director.llm_config,"resolve_active",lambda:dict(configured=True))
    bad=set()
    def answer(cfg,prompt,payload):
        assert "R2" in payload["evidence"]
        return dict(text="测试",counter="缺口",next="核对",refs=["wrong" if any(s in prompt for s in bad) else "R2"])
    monkeypatch.setattr(director,"invoke",answer)
    def run():
        return client.post("/director/review",json=dict(roles=["rotation"],sector="银行",model=True,focus="多空辩论")).json()
    r=run()
    assert r["calls"]==3 and len(r["debate"])==2 and r["summary"]
    bad.add("空头研究员")
    r=run()
    assert r["calls"]==2 and r["partial"] and not r["summary"] and list(r["debate"])==["多头"]


def test_observation(tmp_path,monkeypatch):
    import sqlite3
    from app.routers import personal
    path=tmp_path/"demo.db"
    monkeypatch.setenv("QUANT_RESEARCH_DB",str(path))
    app=FastAPI()
    attach(app,path)
    app.include_router(personal.router)
    client=TestClient(app)
    def check(day):
        return client.get("/personal/observation",params=dict(industry="银行",locked=day)).json()
    x=check("2025-01-02")
    assert x["start"]=="2025-01-03" and x["end"]=="2025-02-03" and x["stock"]==x["market"]
    assert check("2025-06-17")["state"]=="观察中"
    with sqlite3.connect(path) as c:
        c.execute("delete from sw_industry_daily where trade_date='20250106'")
    assert check("2025-01-02")["state"]=="缺行情"
