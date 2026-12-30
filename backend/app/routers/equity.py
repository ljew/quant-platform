"""Read-only stock research. No credentials, holdings or private notes in model inputs."""
import csv
import json
import math
import os
import threading
import time
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Stock, FinancialsRaw, FundamentalsHistory, StockValuationDaily
from app.routers.personal import reference, RequestData, Asset

router = APIRouter(prefix="/equity", tags=["equity"])


def number(x):
    return x if x is not None and math.isfinite(x) else None


def valuation(rows, field):
    latest = number(getattr(rows[0], field)) if rows else None
    valid = [v for row in rows if (v := number(getattr(row, field))) is not None and v > 0]
    rank = None
    if latest and latest > 0 and len(valid) >= 60:
        rank = sum(v <= latest for v in valid) / len(valid)
    return dict(value=latest, rank=rank, n=len(valid))


def change(values, n):
    if len(values)<n or any(v is None for v in values[-n:]):
        return None
    return math.prod(1+v for v in values[-n:])-1


@router.get("/{code}")
def overview(code: str, db: Session = Depends(get_db), lens: bool=False):
    from app.lens46 import build
    if len(code)!=6 or not code.isascii() or not code.isdigit():
        raise HTTPException(422, "请输入六位证券代码")
    sym = ("sh" if code.startswith("6") else "bj" if code.startswith(("4","8","92")) else "sz")+code
    stock = db.scalar(select(Stock).where(Stock.symbol==sym))
    if not stock:
        raise HTTPException(404, "本地股票库未找到该代码")
    today = date.today()
    f, g, v = FinancialsRaw, FundamentalsHistory, StockValuationDaily
    raw = db.scalars(select(f).where(f.symbol==sym, f.ann_date<=today, f.end_date<=today)
                     .order_by(f.end_date.desc()).limit(8))
    facts = [dict(end=r.end_date, published=r.ann_date, roe=number(r.roe),
                  cash=number(r.n_cashflow_act), capex=number(r.capex)) for r in raw]
    ratios = db.scalars(select(g).where(g.symbol==sym, g.report_date<=today)
                        .order_by(g.report_date.desc()).limit(8))
    growth = [dict(end=r.report_date, revenue=number(r.revenue_yoy),
                   profit=number(r.profit_yoy), roe=number(r.roe)) for r in ratios]
    prices = db.scalars(select(v).where(v.symbol==sym, v.trade_date<=today)
                        .order_by(v.trade_date.desc()).limit(1260)).all()
    series = reference(RequestData(day=today, assets=[Asset(kind="股票",code=code)]),db)
    asset = series["assets"]["股票"+code]
    sector = next(iter(asset["weights"]),None)
    industry = series["industries"].get(sector,[])
    perf = [dict(days=n,stock=change(asset["returns"],n),sector=change(industry,n),
                 market=change(series["market"],n)) for n in (5,20,60,120)]
    return dict(code=code,name=stock.name,industry=sector,facts=facts,growth=growth,
                pe=valuation(prices,"pe_ttm"),pb=valuation(prices,"pb"),
                start=prices[-1].trade_date if prices else None,
                end=prices[0].trade_date if prices else None,
                asOf=series["days"][-1] if series["days"] else None,perf=perf,
                warnings=series["warnings"],**({"lens":build(db,sym,series,asset,industry)} if lens else {}))


_lock = threading.Lock()
_cache = {}


def disclosed(folder):
    # Only explicitly disclosed positions. Cache one reverse index per worker.
    with _lock:
        if _cache.get("folder")==folder and time.monotonic()<_cache["expires"]:
            return _cache["data"]
        coverage, hits, errors = {}, {}, 0
        for path in folder.glob("*.csv"):
            try:
                with path.open(encoding="utf-8-sig",newline="") as fh:
                    reader=csv.DictReader(fh)
                    if not {"source","symbol","weight","end_date"} <= set(reader.fieldnames or []):
                        errors+=1
                        continue
                    for row in reader:
                        if row["source"]!="disclosed":
                            continue
                        try:
                            d=date.fromisoformat(row["end_date"])
                            w=float(row["weight"])
                        except (ValueError,TypeError):
                            errors+=1
                            continue
                        if d>date.today() or not math.isfinite(w) or w<=0:
                            continue
                        ticker=(row["symbol"] or "").upper()
                        coverage.setdefault(d,set()).add(path.stem)
                        if ticker.startswith(("SH","SZ","BJ")):
                            ticker=ticker[2:]+"."+ticker[:2]
                        if len(ticker)==6 and ticker.isdigit():
                            ticker+=".SH" if ticker.startswith("6") else ".BJ" if ticker.startswith(("92","4","8")) else ".SZ"
                        hits.setdefault((d,ticker),set()).add(path.stem)
            except (OSError,UnicodeError,csv.Error):
                errors+=1
        data=(coverage,hits,errors)
        _cache.update(folder=folder,expires=time.monotonic()+900,data=data)
        return data


@router.get("/{code}/funds")
def funds(code:str):
    if len(code)!=6 or not code.isdigit():
        raise HTTPException(422,"无效代码")
    folder=Path(os.getenv("QUANT_HOLDINGS_DIR","/data/holdings"))/"by_fund"
    coverage,hits,errors=disclosed(folder)
    ticker=code+(".SH" if code.startswith("6") else ".BJ" if code.startswith(("92","4","8")) else ".SZ")
    rows=[]
    dates=sorted(coverage,reverse=True)[:5]
    for i,d in enumerate(dates[:4]):
        active=hits.get((d,ticker),set())
        common=coverage[d]&coverage[dates[i+1]] if i+1<len(dates) else set()
        prev=hits.get((dates[i+1],ticker),set()) if common else set()
        rows.append(dict(end=d,count=len(active),total=len(coverage[d]),common=len(common),
                         delta=len(active&common)-len(prev&common) if common else None))
    return dict(rows=rows,errors=errors)


@router.post("/{code}/report")
def report(code:str,db:Session=Depends(get_db),topic:Literal["综合","盈利","估值","趋势"]="综合"):
    from app.services import llm_config
    data=overview(code,db)
    cfg=llm_config.resolve_active()
    if not cfg.get("configured"):
        raise HTTPException(503,"平台尚未配置模型，可直接导出本地研究底稿。")
    prompt=("仅据以下 JSON 写简明中文研究备忘，逐项引用报告期和数值，分析盈利、现金流、估值及行业相对表现。"
            "facts 的 cash、capex 单位元，roe 和 growth 增速为百分数，perf 和 rank 为小数比例。"
            "区分同一报告期与不同期，不将累计值当单季。列明数据缺口和可证伪条件。不得编造事件、补数、给买卖指令或目标价。")
    prompt+="重点讨论"+topic+"。与去年同报告期对照。缺少可比期时明确指出，不能推断最新季度变化。"
    try:
        result=llm_config.chat(cfg,[dict(role="system",content=prompt),
            dict(role="user",content=json.dumps(data,ensure_ascii=False,default=str))],temperature=0.1)
        if not result.strip():
            raise ValueError
    except Exception as exc:
        raise HTTPException(502,"模型未返回有效报告，请检查平台通道。") from exc
    return {"text":result}
