"""Research comparisons only. No account, order or messaging interfaces."""
from collections import defaultdict
from datetime import date
from statistics import median

from fastapi import APIRouter, Depends
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import FundamentalsHistory as G, Stock, StockValuationDaily as V
from app.core.datahub.industry_map import SW_L1, to_sw_l1
from app.routers.equity import number

router = APIRouter(prefix="/assistant", tags=["research assistant"])


def universe(db):
    return db.execute(select(Stock.symbol, Stock.name, Stock.industry).where(
        Stock.market.in_(["sh","sz","bj"]),
        (Stock.delist_date.is_(None)) | (Stock.delist_date > date.today())
    )).all()


def pairs(db):
    # Compare the newest period with the same period one year earlier.
    by_stock = defaultdict(dict)
    for sym, end, rev, profit, roe in db.execute(select(
        G.symbol,G.report_date,G.revenue_yoy,G.profit_yoy,G.roe
    ).where(G.report_date<=date.today())):
        by_stock[sym][end] = (number(rev),number(profit),number(roe))
    result = {}
    for sym, history in by_stock.items():
        end = max(history)
        prev = date(end.year-1,end.month,end.day) if (end.month,end.day)!=(2,29) else date(end.year-1,2,28)
        new = history[end]
        old = history.get(prev,(None,)*3)
        diff = [a-b if a is not None and b is not None else None for a,b in zip(new,old)]
        result[sym] = dict(end=end, previous=prev if prev in history else None, diff=diff,
                           values=new)
    return result


@router.get("/coverage")
def coverage(db: Session=Depends(get_db)):
    data=pairs(db)
    return [dict(code=s[2:],name=n,industry=i if i in SW_L1 else to_sw_l1(i),
                 pair=data.get(s)) for s,n,i in universe(db)]


def screen(records):
    buckets=defaultdict(list)
    for r in records:
        p=r["pair"]
        if r["industry"] in SW_L1 and p and p["diff"][1] is not None and r["pe"] and r["pe"]>0:
            buckets[p["end"]].append(r)
    if not buckets:
        return dict(rows=[],period=None,benchmark=None,coverage=0)
    period=max(buckets,key=lambda d:(len(buckets[d]),d))
    groups=defaultdict(list)
    for r in buckets[period]:
        groups[r["industry"]].append(r)
    rows=[dict(name=n,n=len(g),pe=median(x["pe"] for x in g),
               change=median(x["pair"]["diff"][1] for x in g))
          for n,g in groups.items() if len(g)>=5]
    benchmark=median(r["pe"] for r in rows) if len(rows)>=10 else None
    return dict(period=period,benchmark=benchmark,coverage=len(rows),
                rows=sorted([r for r in rows if benchmark and r["pe"]<benchmark and r["change"]>0],
                            key=lambda r:r["pe"]))


@router.get("/industries")
def industries(db:Session=Depends(get_db)):
    day=db.scalar(select(func.max(V.trade_date)).where(V.trade_date<=date.today()))
    pe={s[2:]:number(v) for s,v in db.execute(select(V.symbol,V.pe_ttm).where(V.trade_date==day))
        if s[:2] in ("sh","sz","bj")}
    out=screen([dict(r,pe=pe.get(r["code"])) for r in coverage(db)])
    return dict(out,day=day)


from pydantic import BaseModel, Field, ConfigDict
from app.routers.equity import valuation


class Watch(BaseModel):
    model_config=ConfigDict(extra="forbid")
    codes:list[str]=Field(max_length=30)


@router.post("/watch")
def watch(req:Watch, db:Session=Depends(get_db)):
    """One indexed date-range read per watched security, no external quote requests."""
    out=[]
    for code in dict.fromkeys(req.codes):
        if len(code)!=6 or not code.isascii() or not code.isdigit():
            continue
        sym=("sh" if code.startswith("6") else "bj" if code.startswith(("4","8","92")) else "sz")+code
        rows=db.execute(select(V.trade_date,V.pe_ttm).where(
            V.symbol==sym,V.trade_date<=date.today()).order_by(V.trade_date.desc()).limit(1261)).all()
        out.append(dict(code=code,day=rows[0].trade_date if rows else None,
                        pe=valuation(rows[:1260],"pe_ttm"),previous=valuation(rows[1:],"pe_ttm")["rank"]))
    return out


from typing import Literal
import json
from fastapi import HTTPException


class Specialist(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["rotation", "industry", "stock", "valuation"]
    code: str | None = Field(default=None, pattern=r"^[0-9]{6}$")


@router.post("/specialist")
def specialist(req: Specialist, db: Session = Depends(get_db)):
    """Separate read-only analyst contexts. Never accept prompts or portfolio payloads."""
    from app.routers.equity import overview
    from app.routers.rotation import rotation
    from app.services import llm_config

    tasks = {
        "rotation": "你是行业轮动研究员。比较20日涨幅、5日名次变化与120日均线，区分趋势延续和分化。",
        "industry": "你是行业估值研究员。复核相对低PE与净利增速同比改善的交集，指出正PE筛选偏差，样本不足时不要排名。",
        "stock": "你是公司基本面研究员。对比同报告期的盈利与经营现金流，指出风险、需验证的问题。不可把累计数当单季。",
        "valuation": "你是估值研究员。结合历史PE、PB分位和相对行业表现，解释口径限制与反证条件。"
    }
    if req.role in ("stock","valuation") and not req.code:
        raise HTTPException(422,"请先确定股票代码")
    cfg=llm_config.resolve_active()
    if not cfg.get("configured"):
        raise HTTPException(503,"未配置模型通道，保留本地计算结果。")
    if req.role=="rotation":
        data=rotation(period=20)
        if not data["quality"]["ok"]:
            raise HTTPException(422,"申万日线核验未通过，暂不提交模型。")
        data={"asOf":data["asOf"],"rows":[{k:r[k] for k in ("name","rank","delta","above","returns")} for r in data["rows"] if r["rank"]]}
    elif req.role=="industry":
        data=industries(db)
        if data["benchmark"] is None:
            raise HTTPException(422,"行业可比样本不足，跳过模型。")
    else:
        src=overview(req.code,db)
        fields=["facts","growth"] if req.role=="stock" else ["pe","pb","perf","asOf","start","end"]
        data={k:src[k] for k in ["code","name","industry",*fields]}
    prompt=tasks[req.role]+"仅用所给数据，中文回答，180字以内。标明数据日期与缺口，给出一项后续复核任务。returns、rank分位及perf收益为小数比例，行业rank为名次。财务同比和ROE为百分数，现金流单位元。禁止补造信息、交易建议和价格预测。"
    try:
        text=llm_config.chat(cfg,[{"role":"system","content":prompt},
            {"role":"user","content":json.dumps(data,ensure_ascii=False,default=str)}],temperature=0.1,timeout=60)
        if not text.strip():
            raise ValueError
    except Exception as exc:
        raise HTTPException(502,"模型服务未能完成解读，本地结果仍可用。") from exc
    return {"role":req.role,"text":text}
