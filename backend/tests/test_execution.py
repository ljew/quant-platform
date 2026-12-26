import io
import json
from threading import Barrier

from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.routers import director as d
from test_equity import attach


def test_usage_contract(monkeypatch):
    cfg = dict(configured=True, base_url="https://example.invalid", model="test")
    body = {"choices":[{"message":{"content":"result"}}]}
    monkeypatch.setattr(d.llm_config.urllib.request,"urlopen",lambda *a,**k:io.BytesIO(json.dumps(body).encode()))
    for usage, expected in [
        (None,{}),
        ({"prompt_tokens":False,"completion_tokens":-1},{}),
        ({"prompt_tokens":123,"completion_tokens":0,"provider_info":"private"},{"prompt_tokens":123,"completion_tokens":0})
    ]:
        body["usage"]=usage
        sink={}
        assert d.llm_config.chat(cfg,[],usage=sink)=="result" and sink==expected
        assert d.llm_config.chat(cfg,[])=="result"


def test_meter_and_bounded_retry(tmp_path,monkeypatch):
    path=tmp_path/"demo.db"
    monkeypatch.setenv("QUANT_RESEARCH_DB",str(path))
    app=FastAPI()
    attach(app,path)
    app.include_router(d.router)
    client=TestClient(app)
    monkeypatch.setattr(d.llm_config,"resolve_active",lambda:dict(configured=True,model="test",api_key="never-expose"))
    sync=Barrier(2)
    failures=[]
    def chat(cfg,messages,**kwargs):
        data=json.loads(messages[1]["content"])
        kwargs["usage"].update(prompt_tokens=80,completion_tokens=12,extra="never-expose")
        if "roles" in data:
            return json.dumps(data["roles"])
        refs=list(data["evidence"])
        if "opinions" not in data:
            if "V1" in refs:
                failures.append(1)
            if "V1" not in refs or len(failures)==1:
                sync.wait(timeout=3)
            if "V1" in refs and len(failures)==1:
                refs=["unknown"]
        return json.dumps(dict(text="分析",counter="核对",next="任务",refs=refs))
    monkeypatch.setattr(d.llm_config,"chat",chat)
    req=dict(roles=["stock","valuation"],code="688166",model=True,retry=True)
    response=client.post("/director/review",json=req)
    assert "never-expose" not in response.text
    x=response.json()
    assert x["calls"]==len(x["trace"])==5 and x["summary"] and not x["partial"]
    assert sum(r["prompt_tokens"] for r in x["trace"])==400
    assert [r["attempt"] for r in x["trace"] if r["name"]=="估值分析"]==[1,2]
    assert all(r["start"]>=0 and r["ms"]>=0 and r["sources"] for r in x["trace"])
    assert sum(r["status"]!="通过" for r in x["trace"])==1
    def offline(*args,**kwargs):
        raise RuntimeError("never-expose")
    monkeypatch.setattr(d.llm_config,"chat",offline)
    for flag,count in [(False,2),(True,4)]:
        y=client.post("/director/review",json={**req,"retry":flag,"focus":"多空辩论"}).json()
        assert y["calls"]==count and y["partial"] and y["summary"] is None
        assert all("prompt_tokens" not in r for r in y["trace"])
        assert "never-expose" not in json.dumps(y)


def test_workflow_ceiling_preflight(tmp_path,monkeypatch):
    path=tmp_path/"demo.db"
    monkeypatch.setenv("QUANT_RESEARCH_DB",str(path))
    app=FastAPI()
    attach(app,path)
    app.include_router(d.router)
    client=TestClient(app)
    probes=[]
    def cfg():
        probes.append(True)
        return {"configured":False}
    monkeypatch.setattr(d.llm_config,"resolve_active",cfg)
    req=dict(roles=["stock","valuation"],code="688166",model=True)
    for delta in [dict(call_limit=0),dict(call_limit=3),dict(call_limit=7,retry=True),
                  dict(call_limit=5,retry=True,focus="多空辩论"),dict(call_limit=-1),dict(call_limit=13)]:
        assert client.post("/director/review",json={**req,**delta}).status_code==422
    assert client.post("/director/review",json={**req,"model":False,"call_limit":0}).status_code==200
    assert not probes
    for delta in [dict(call_limit=4),dict(call_limit=8,retry=True),dict(call_limit=3,focus="多空辩论")]:
        assert client.post("/director/review",json={**req,**delta}).status_code==200
    assert len(probes)==3
