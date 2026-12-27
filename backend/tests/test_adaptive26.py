import json
from app.routers import director as d, research26 as a

def case():
    req=d.Request(roles=["rotation"],adaptive=True,sector="银行")
    data={"R2":dict(role="rotation",date="2025-06-19",name="行业",value=dict(name="银行",rank=2,delta=4,return20=.03))}
    data["R1"]=dict(data["R2"])
    return req,data

def test_boundaries(monkeypatch):
    req,data=case()
    calls=[]
    def read(period):
        calls.append(period)
        return dict(asOf="2025-06-19",quality={"ok":True},rows=[dict(name="银行",rank=10,returns={period:-.01})])
    monkeypatch.setattr(a.rotation,"rotation",read)
    events=[]
    a.explore(req,data,[],None,events.append)
    assert calls==[60,120] and len(events)==4 and "方向相反" in data["X1"]["name"]
    req,data=case()
    calls.clear()
    a.explore(req,data,[],None,selected="not_allowed")
    assert not calls
    monkeypatch.setattr(a.rotation,"rotation",lambda period:{**read(period),"asOf":"2025-06-18"})
    notes=[]
    a.explore(req,data,notes,None)
    assert calls==[60] and "X1" not in data and notes
    req.adaptive=False
    assert not a.options(req,data)

def test_model_tool(monkeypatch):
    req,data=case()
    req.model=True
    calls=[]
    def read(period):
        calls.append(period)
        return dict(asOf="2025-06-19",quality={"ok":True},rows=[dict(name="银行",rank=3,returns={period:.02})])
    monkeypatch.setattr(a.rotation,"rotation",read)
    monkeypatch.setattr(d.llm_config,"resolve_active",lambda:dict(configured=True))
    def chat(cfg,messages,**kwargs):
        x=json.loads(messages[-1]["content"])
        if "roles" in x:
            assert "rank5" in x["tools"] and "rank20" not in x["tools"]
            return json.dumps(dict(rotation="短期确认",tool="rank5"))
        assert "X1" in x["evidence"]
        return json.dumps(dict(text="结论",counter="反证",next="复查",refs=["X1"]))
    monkeypatch.setattr(d.llm_config,"chat",chat)
    events=[]
    out=d.run_review(req,d.prepare(req,data,[]),events.append)
    assert out["calls"]==3 and out["summary"] and calls==[5]
    assert [e["kind"] for e in events][:4]==["start","finish","tool","tool"]

def test_screen_guard(monkeypatch):
    x=dict(benchmark=15,day="2025-06-19",period="20250331",rows=[])
    monkeypatch.setattr(a.assistant,"industries",lambda db:x)
    req,data=case()
    a.explore(req,data,[],None,selected="screen")
    assert "不能据此" in data["X1"]["name"]
    for change in [dict(day="2025-06-18"),dict(day="2025-06-19",benchmark=None)]:
        x.update(change)
        req,data=case()
        notes=[]
        a.explore(req,data,notes,None,selected="screen")
        assert "X1" not in data and notes
