from datetime import date
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import IndexKlineDaily
from app.routers import equity as e
from app.services import llm_config
from test_personal import seed


def attach(app,path):
    engine=seed(path)
    for m in [e.FinancialsRaw,e.FundamentalsHistory,e.StockValuationDaily]:
        m.__table__.create(engine)
    sym="sh688166"
    with Session(engine) as db:
        db.add(e.Stock(symbol=sym,market="sh",raw_code="688166",name="博瑞医药",industry="医药生物"))
        for i,day in enumerate(db.scalars(select(IndexKlineDaily.trade_date).order_by(IndexKlineDaily.trade_date))):
            db.add(e.StockValuationDaily(symbol=sym,trade_date=day,pe_ttm=18+i%13,pb=2+i%9/10))
        for i in range(4):
            end=date(2024-i,12,31)
            db.add(e.FinancialsRaw(symbol=sym,end_date=end,ann_date=date(2025-i,3,25),
                                   n_cashflow_act=1e8*(4-i),capex=1.5e8))
            db.add(e.FundamentalsHistory(symbol=sym,report_date=end,roe=7+i,revenue_yoy=14-i,profit_yoy=7-i*3))
        db.add(e.FinancialsRaw(symbol=sym,end_date=date(2025,3,31),ann_date=date(2099,1,1)))
        db.commit()
    def session():
        with Session(engine) as db:
            yield db
    app.include_router(e.router,prefix="/api/v1")
    app.dependency_overrides[e.get_db]=session


def disclosures(folder):
    folder.mkdir()
    header="source,symbol,weight,end_date\n"
    old="disclosed,600036.SH,1,20241231\n"
    now="disclosed,688166.SH,2,20250331\n"
    (folder/"a.csv").write_text(header+old+now+now)
    (folder/"b.csv").write_text(header+old+now.replace("688166","600036")+now.replace("disclosed","carried"))
    (folder/"c.csv").write_text(header+now)


def test_equity(tmp_path,monkeypatch):
    path=tmp_path/"demo.db"
    monkeypatch.setenv("QUANT_RESEARCH_DB",str(path))
    monkeypatch.setenv("QUANT_HOLDINGS_DIR",str(tmp_path))
    app=FastAPI()
    attach(app,path)
    client=TestClient(app)
    url="/api/v1/equity/688166"
    data=client.get(url).json()
    assert data["pe"]["n"]==121 and len(data["facts"])==4
    assert data["perf"][3]["sector"] is not None
    assert client.get("/api/v1/equity/600001").status_code==404
    disclosures(tmp_path/"by_fund")
    row=client.get(url+"/funds").json()["rows"][0]
    assert (row["count"],row["total"],row["delta"],row["common"])==(2,3,1,2)
    assert e.change([.01,None],2) is None
    assert e.valuation([e.StockValuationDaily(pe_ttm=-2)]*70,"pe_ttm")["rank"] is None
    monkeypatch.setattr(llm_config,"resolve_active",lambda:{"configured":False})
    assert client.post(url+"/report").status_code==503
    monkeypatch.setattr(llm_config,"resolve_active",lambda:{"configured":True})
    monkeypatch.setattr(llm_config,"chat",lambda *a,**k:"模拟生成")
    assert client.post(url+"/report").json()["text"]=="模拟生成"
