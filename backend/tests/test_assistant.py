from datetime import date
from app.routers.assistant import screen,coverage
from app.core.datahub.industry_map import SW_L1
from test_personal import seed
from sqlalchemy.orm import Session
from app.models import Stock,FundamentalsHistory as G


def test_screen():
    data=[dict(industry=n,pe=i+1,pair=dict(end=date(2024,12,31),diff=[None,i-1,None]))
          for i,n in enumerate(SW_L1[:10]) for _ in range(5)]
    result=screen(data)
    assert result['benchmark']==5.5
    assert [r['name'] for r in result['rows']]==list(SW_L1[2:5])
    assert screen(data[:-1])['benchmark'] is None


def test_compare(tmp_path):
    engine=seed(tmp_path/'tmp.db')
    G.__table__.create(engine)
    with Session(engine) as db:
        db.add(Stock(symbol="sh688166",market="sh",raw_code="688166",name="示例",industry="医药生物"))
        for y,m,v in [(2024,3,4),(2024,12,90),(2025,3,6),(2099,3,100)]:
            db.add(G(symbol="sh688166",report_date=date(y,m,31),profit_yoy=v))
        db.commit()
        assert coverage(db)[0]['pair']['diff']==[None,2,None]


def test_watch(tmp_path):
    from app.routers.assistant import Watch,watch,V
    from datetime import timedelta
    engine=seed(tmp_path/'db.sqlite')
    V.__table__.create(engine)
    with Session(engine) as db:
        for i in range(62):
            db.add(V(symbol="sh688166",trade_date=date(2025,1,1)+timedelta(days=i),pe_ttm=1 if i==61 else i+10))
        db.commit()
        result=watch(Watch(codes=["688166","688166","600001"]),db)
        assert len(result)==2 and result[0]["previous"]==1 and result[0]["pe"]["rank"]<.2
        assert result[1]["pe"]["rank"] is None


def test_specialists(tmp_path,monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.routers import assistant
    from app.services import llm_config
    from test_equity import attach
    path=tmp_path/'agents.db'
    monkeypatch.setenv("QUANT_RESEARCH_DB",str(path))
    app=FastAPI()
    attach(app,path)
    app.include_router(assistant.router)
    client=TestClient(app)
    calls=[]
    monkeypatch.setattr(llm_config,"resolve_active",lambda:dict(configured=True))
    def model(cfg,messages,**kwargs):
        calls.append(messages)
        return "测试"
    monkeypatch.setattr(llm_config,"chat",model)
    url="/assistant/specialist"
    assert client.post(url,json=dict(role="rotation")).status_code==422 and not calls
    from test_sw_guard import accept_fixture
    accept_fixture(monkeypatch,path)
    for r in ["stock","valuation","rotation"]:
        assert client.post(url,json=dict(role=r,code="688166")).status_code==200
    assert len(set(c[0]["content"] for c in calls))==3
    assert '"facts"' in calls[0][1]["content"] and '"facts"' not in calls[1][1]["content"]
    assert '"pe"' in calls[1][1]["content"] and "688166" not in calls[2][1]["content"]
    for bad in [dict(role="stress"),dict(role="stock"),dict(role="rotation",amount=5),dict(role="industry")]:
        assert client.post(url,json=bad).status_code==422
    assert len(calls)==3
    monkeypatch.setattr(llm_config,"resolve_active",lambda:dict(configured=False))
    assert client.post(url,json=dict(role="rotation")).status_code==503
