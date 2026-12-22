"""数据血缘聚合：源 → 处理步骤 → 层 → 运行记录 的四维视图。"""
from __future__ import annotations

import os

from sqlalchemy import select, func

from app.datahub.registry import RAW_DIR, SILVER_DIR
from app.datahub.source_config import load_sources, project_root
from app.models import (
    FactorDaily,
    FactorMinedDaily,
    FactorRegistry,
    IndexKlineDaily,
    KlineDaily,
    NewsMarketDaily,
    NewsStockDaily,
    PipelineRun,
    PipelineStepLog,
)

REPORT_PATH = os.path.join(SILVER_DIR, "_reports", "latest.json")


def _fmt_ts(ts: float | None):
    from datetime import datetime

    return datetime.fromtimestamp(ts).isoformat(timespec="seconds") if ts else None


def _dir_stat(path: str) -> dict:
    files, size, latest = 0, 0, 0.0
    for root, _d, fs in os.walk(path):
        for f in fs:
            fp = os.path.join(root, f)
            if f.endswith(".parquet"):
                files += 1
                size += os.path.getsize(fp)
                latest = max(latest, os.path.getmtime(fp))
    return {"files": files, "size_mb": round(size / 1048576, 1), "latest": _fmt_ts(latest or None)}


def _dir_files(path: str, limit: int = 60) -> list[dict]:
    """列出目录内 parquet 文件（最新的在前，默认最多 60 个）。"""
    out = []
    if not os.path.isdir(path):
        return out
    for f in os.listdir(path):
        if not f.endswith(".parquet"):
            continue
        fp = os.path.join(path, f)
        try:
            st = os.stat(fp)
            out.append({
                "name": f,
                "size_kb": round(st.st_size / 1024, 1),
                "mtime": _fmt_ts(st.st_mtime),
            })
        except OSError:
            pass
    out.sort(key=lambda x: x["mtime"] or "", reverse=True)
    return out[:limit]


# 逐节点血缘映射：真实读写关系来自 runner.py / sources.yaml / etl.py
# in/out 用节点 id；节点 id 规则 src:<源名> / file:<bronze目录> / silver:<文件名> / table:<表名> / step:<步骤>
_FLOW_NODES: list[dict] = [
    # —— 数据源 ——
    {"id": "src:core_index_kline", "kind": "source", "name": "core_index_kline", "layer": "源",
     "desc": "8 核心指数日K（Tushare）", "out": ["step:extract_index_kline"]},
    {"id": "src:stock_kline_core", "kind": "source", "name": "stock_kline_core", "layer": "源",
     "desc": "全A 在市个股日K（Tushare）", "out": ["step:extract_stock_kline"]},
    {"id": "src:stock_attributes", "kind": "source", "name": "stock_attributes", "layer": "源",
     "desc": "全市场截面属性 daily_basic", "out": ["step:extract_attributes"]},
    {"id": "src:eastmoney_news", "kind": "source", "name": "eastmoney_news", "layer": "源",
     "desc": "东财全市场新闻流", "out": ["step:extract_eastmoney_news"]},
    {"id": "src:eastmoney_announcements", "kind": "source", "name": "eastmoney_announcements", "layer": "源",
     "desc": "上市公司公告", "out": ["step:extract_announcements"]},
    {"id": "src:wechat_articles", "kind": "source", "name": "wechat_articles", "layer": "源",
     "desc": "公众号财经语料（微信读书库）", "out": ["step:extract_wechat_articles"]},
    {"id": "src:cls_telegraph", "kind": "source", "name": "cls_telegraph", "layer": "源",
     "desc": "财联社电报", "out": ["step:extract_cls_telegraph"]},
    {"id": "src:tushare_news", "kind": "source", "name": "tushare_news", "layer": "源",
     "desc": "tushare 深度新闻 + 新闻联播", "out": ["step:extract_tushare_news"]},
    {"id": "src:social_heat", "kind": "source", "name": "social_heat", "layer": "源",
     "desc": "雪球热股 + 微博热搜", "out": ["step:extract_social_heat"]},
    {"id": "src:guba_hot", "kind": "source", "name": "guba_hot", "layer": "源",
     "desc": "东财股吧热门讨论", "out": ["step:extract_guba_heat"]},

    # —— Bronze 文件集 ——
    {"id": "file:market/bars_daily", "kind": "file", "name": "market/bars_daily", "layer": "Bronze",
     "desc": "个股日K收盘快照（每日一个 parquet）", "in": ["step:extract_stock_kline"],
     "out": ["step:clean_bars"]},
    {"id": "file:text/eastmoney_news", "kind": "file", "name": "text/eastmoney_news", "layer": "Bronze",
     "desc": "东财新闻原文批次", "in": ["step:extract_eastmoney_news"], "out": ["step:clean_text"]},
    {"id": "file:text/announcements", "kind": "file", "name": "text/announcements", "layer": "Bronze",
     "desc": "公告原文批次", "in": ["step:extract_announcements"], "out": ["step:clean_text"]},
    {"id": "file:text/wechat_articles", "kind": "file", "name": "text/wechat_articles", "layer": "Bronze",
     "desc": "公众号文章正文批次", "in": ["step:extract_wechat_articles"],
     "out": ["step:clean_text", "step:score_sentiment"]},
    {"id": "file:text/cls_telegraph", "kind": "file", "name": "text/cls_telegraph", "layer": "Bronze",
     "desc": "财联社电报批次", "in": ["step:extract_cls_telegraph"], "out": ["step:clean_text"]},
    {"id": "file:text/tushare_news", "kind": "file", "name": "text/tushare_news", "layer": "Bronze",
     "desc": "tushare 新闻批次", "in": ["step:extract_tushare_news"], "out": ["step:clean_text"]},
    {"id": "file:text/social_heat", "kind": "file", "name": "text/social_heat", "layer": "Bronze",
     "desc": "社交热度批次", "in": ["step:extract_social_heat"], "out": []},
    {"id": "file:text/guba_hot", "kind": "file", "name": "text/guba_hot", "layer": "Bronze",
     "desc": "股吧热度批次", "in": ["step:extract_guba_heat"], "out": []},

    # —— Silver 文件 ——
    {"id": "silver:market/bars_clean", "kind": "file", "name": "market/bars_clean.parquet", "layer": "Silver",
     "desc": "K线清洗快照（质量报告同源）", "in": ["step:clean_bars"], "out": []},
    {"id": "silver:text/articles_cleaned", "kind": "file", "name": "text/articles_cleaned.parquet", "layer": "Silver",
     "desc": "文章去重清洗结果", "in": ["step:clean_text"], "out": []},

    # —— 处理步骤 ——
    {"id": "step:extract_index_kline", "kind": "step", "name": "extract_index_kline", "layer": "ETL",
     "desc": "指数日K增量拉取 → 写库", "in": ["src:core_index_kline"], "out": ["table:index_kline_daily"]},
    {"id": "step:extract_stock_kline", "kind": "step", "name": "extract_stock_kline", "layer": "ETL",
     "desc": "个股日K增量拉取 → 写库 + Bronze 快照", "in": ["src:stock_kline_core"],
     "out": ["table:kline_daily", "file:market/bars_daily"]},
    {"id": "step:extract_attributes", "kind": "step", "name": "extract_attributes", "layer": "ETL",
     "desc": "截面属性 → 写库", "in": ["src:stock_attributes"], "out": ["table:stocks"]},
    {"id": "step:clean_bars", "kind": "step", "name": "clean_bars", "layer": "ETL",
     "desc": "K线清洗 + 质检 → Silver", "in": ["table:kline_daily", "file:market/bars_daily"],
     "out": ["silver:market/bars_clean"]},
    {"id": "step:clean_text", "kind": "step", "name": "clean_text", "layer": "ETL",
     "desc": "文章去重清洗 → Silver", "in": ["file:text/wechat_articles", "file:text/eastmoney_news",
                                          "file:text/cls_telegraph", "file:text/tushare_news",
                                          "file:text/announcements"],
     "out": ["silver:text/articles_cleaned"]},
    {"id": "step:score_sentiment", "kind": "step", "name": "score_sentiment", "layer": "ETL",
     "desc": "公众号文章词典打分 → 情绪表", "in": ["file:text/wechat_articles"],
     "out": ["table:mp_sentiment_daily"]},
    {"id": "step:extract_eastmoney_news", "kind": "step", "name": "extract_eastmoney_news", "layer": "ETL",
     "desc": "东财新闻打分 → 市场/个股情绪", "in": ["src:eastmoney_news"],
     "out": ["file:text/eastmoney_news", "table:news_market_daily", "table:news_stock_daily"]},
    {"id": "step:extract_announcements", "kind": "step", "name": "extract_announcements", "layer": "ETL",
     "desc": "公告打分 → 个股情绪", "in": ["src:eastmoney_announcements"],
     "out": ["file:text/announcements", "table:news_stock_daily"]},
    {"id": "step:extract_wechat_articles", "kind": "step", "name": "extract_wechat_articles", "layer": "ETL",
     "desc": "公众号正文入库 → Bronze", "in": ["src:wechat_articles"], "out": ["file:text/wechat_articles"]},
    {"id": "step:extract_cls_telegraph", "kind": "step", "name": "extract_cls_telegraph", "layer": "ETL",
     "desc": "电报打分 → 市场/个股情绪", "in": ["src:cls_telegraph"],
     "out": ["file:text/cls_telegraph", "table:news_market_daily", "table:news_stock_daily"]},
    {"id": "step:extract_tushare_news", "kind": "step", "name": "extract_tushare_news", "layer": "ETL",
     "desc": "新闻打分 → 市场/个股情绪", "in": ["src:tushare_news"],
     "out": ["file:text/tushare_news", "table:news_market_daily", "table:news_stock_daily"]},
    {"id": "step:extract_social_heat", "kind": "step", "name": "extract_social_heat", "layer": "ETL",
     "desc": "社交热度 → Bronze + 热度表", "in": ["src:social_heat"],
     "out": ["file:text/social_heat", "table:social_heat_daily"]},
    {"id": "step:extract_guba_heat", "kind": "step", "name": "extract_guba_heat", "layer": "ETL",
     "desc": "股吧热度 → Bronze + 热度表", "in": ["src:guba_hot"],
     "out": ["file:text/guba_hot", "table:social_heat_daily"]},
    {"id": "step:compute_factors", "kind": "step", "name": "compute_factors", "layer": "ETL",
     "desc": "14 因子截面 → 因子表", "in": ["table:kline_daily", "table:index_kline_daily", "table:stocks"],
     "out": ["table:factor_daily"]},
    {"id": "step:compute_mined_factors", "kind": "step", "name": "compute_mined_factors", "layer": "ETL",
     "desc": "启用因子表达式 → 挖掘因子表", "in": ["table:kline_daily", "table:index_kline_daily",
                                          "table:factor_registry"],
     "out": ["table:factor_mined_daily"]},
    {"id": "step:sync_duckdb", "kind": "step", "name": "sync_duckdb", "layer": "ETL",
     "desc": "SQLite 全表 → 分析库 DuckDB", "in": ["table:kline_daily", "table:factor_daily", "table:stocks"],
     "out": ["table:duckdb"]},

    # —— Gold 表 ——
    {"id": "table:kline_daily", "kind": "table", "name": "kline_daily", "layer": "Gold",
     "desc": "个股日K（未复权）", "in": ["step:extract_stock_kline"],
     "out": ["step:clean_bars", "step:compute_factors", "step:compute_mined_factors", "step:sync_duckdb"]},
    {"id": "table:index_kline_daily", "kind": "table", "name": "index_kline_daily", "layer": "Gold",
     "desc": "指数日K", "in": ["step:extract_index_kline"],
     "out": ["step:compute_factors", "step:compute_mined_factors"]},
    {"id": "table:stocks", "kind": "table", "name": "stocks", "layer": "Gold",
     "desc": "股票列表与截面属性", "in": ["step:extract_attributes"],
     "out": ["step:compute_factors", "step:sync_duckdb"]},
    {"id": "table:factor_daily", "kind": "table", "name": "factor_daily", "layer": "Gold",
     "desc": "14 因子截面", "in": ["step:compute_factors"],
     "out": ["app:选股/归因", "step:sync_duckdb"]},
    {"id": "table:factor_mined_daily", "kind": "table", "name": "factor_mined_daily", "layer": "Gold",
     "desc": "挖掘因子长表", "in": ["step:compute_mined_factors"], "out": ["app:选股/归因"]},
    {"id": "table:factor_registry", "kind": "table", "name": "factor_registry", "layer": "Gold",
     "desc": "因子定义注册表", "in": [], "out": ["step:compute_mined_factors"]},
    {"id": "table:news_market_daily", "kind": "table", "name": "news_market_daily", "layer": "Gold",
     "desc": "全市场每日情绪", "in": ["step:extract_eastmoney_news", "step:extract_cls_telegraph",
                              "step:extract_tushare_news"],
     "out": ["app:简报/日报"]},
    {"id": "table:news_stock_daily", "kind": "table", "name": "news_stock_daily", "layer": "Gold",
     "desc": "个股每日情绪", "in": ["step:extract_eastmoney_news", "step:extract_announcements",
                             "step:extract_cls_telegraph", "step:extract_tushare_news"],
     "out": ["app:简报/日报", "step:compute_mined_factors"]},
    {"id": "table:mp_sentiment_daily", "kind": "table", "name": "mp_sentiment_daily", "layer": "Gold",
     "desc": "公众号专属情绪", "in": ["step:score_sentiment"], "out": ["app:简报/日报"]},
    {"id": "table:social_heat_daily", "kind": "table", "name": "social_heat_daily", "layer": "Gold",
     "desc": "社交热度聚合", "in": ["step:extract_social_heat", "step:extract_guba_heat"], "out": []},
    {"id": "table:duckdb", "kind": "table", "name": "quant.duckdb", "layer": "Gold",
     "desc": "分析库（只读副本）", "in": ["step:sync_duckdb"], "out": ["app:回测/研究"]},
    # 独立链路（不在 16 步 ETL）
    {"id": "table:fundamentals_history", "kind": "table", "name": "fundamentals_history", "layer": "Gold",
     "desc": "财报历史（独立调度，非 ETL）", "in": [], "out": ["app:选股/归因"]},
    {"id": "table:index_membership", "kind": "table", "name": "index_membership", "layer": "Gold",
     "desc": "指数成分 PIT（独立调度，非 ETL）", "in": [], "out": ["app:策略域"]},
    {"id": "table:fund_nav_daily", "kind": "table", "name": "fund_nav_daily", "layer": "Gold",
     "desc": "基金净值（独立库+调度）", "in": [], "out": ["app:基金研究"]},
]

def lineage_report(db) -> dict:
    sources_cfg = load_sources()

    # 最近一次运行中每个步骤的表现（源 ⇄ 步骤 关联依据）
    last_run = db.execute(select(PipelineRun).order_by(PipelineRun.id.desc()).limit(1)).scalar()
    step_stats: dict[str, dict] = {}
    if last_run:
        rows = db.execute(
            select(PipelineStepLog).where(PipelineStepLog.run_id == last_run.id)
        ).scalars().all()
        for st in rows:
            step_stats[st.name] = {
                "status": st.status,
                "rows": st.rows,
                "duration_sec": st.duration_sec,
                "message": (st.message or "")[:160],
            }

    # —— 数据源层（含对应步骤最近表现）——
    sources = []
    for name, cfg in sources_cfg.items():
        step = cfg.get("step") or ""
        st = step_stats.get(step)
        sources.append({
            "name": name,
            "type": cfg.get("type"),
            "description": cfg.get("description", ""),
            "enabled": bool(cfg.get("enabled", True)),
            "params": cfg.get("params") or {},
            "step": step,
            "layer": cfg.get("layer", "bronze"),
            "produces": cfg.get("produces", ""),
            "last_run": ({
                "status": st["status"], "rows": st["rows"],
                "duration_sec": st["duration_sec"], "message": st["message"],
            } if st else None),
        })

    # —— 处理步骤（管道定义顺序即处理流程）——
    from app.datahub.runner import STEPS

    steps = []
    for i, (name, _fn) in enumerate(STEPS):
        st = step_stats.get(name)
        steps.append({
            "order": i + 1,
            "name": name,
            "status": st["status"] if st else "未执行",
            "rows": st["rows"] if st else 0,
            "duration_sec": st["duration_sec"] if st else 0,
        })

    # —— 层（Bronze/Silver/Gold）——
    bronze = {
        "market_bars": _dir_stat(os.path.join(RAW_DIR, "market", "bars_daily")),
        "text_articles": _dir_stat(os.path.join(RAW_DIR, "text", "wechat_articles")),
    }
    silver_files = {}
    for root, _d, fs in os.walk(SILVER_DIR):
        if "_reports" in root:
            continue
        for f in fs:
            if f.endswith(".parquet"):
                fp = os.path.join(root, f)
                silver_files[os.path.relpath(fp, SILVER_DIR)] = {
                    "size_kb": round(os.path.getsize(fp) / 1024, 1),
                    "mtime": _fmt_ts(os.path.getmtime(fp)),
                }
    quality = None
    if os.path.exists(REPORT_PATH):
        try:
            import json

            with open(REPORT_PATH, encoding="utf-8") as fh:
                quality = json.load(fh).get("sections")
        except Exception:  # noqa: BLE001
            pass

    def cnt(model):
        try:
            return int(db.execute(select(func.count()).select_from(model)).scalar() or 0)
        except Exception:  # noqa: BLE001
            return -1

    def latest_of(col):
        d = db.execute(select(col).order_by(col.desc()).limit(1)).scalar()
        return str(d) if d else None

    gold = {
        "tables": {
            "kline_daily": cnt(KlineDaily),
            "index_kline_daily": cnt(IndexKlineDaily),
            "factor_daily": cnt(FactorDaily),
            "news_market_daily": cnt(NewsMarketDaily),
            "news_stock_daily": cnt(NewsStockDaily),
            "factor_mined_daily": cnt(FactorMinedDaily),
        },
        "latest": {
            "kline": latest_of(KlineDaily.trade_date),
            "factor": latest_of(FactorDaily.trade_date),
            "news": latest_of(NewsMarketDaily.date),
        },
        "registry_enabled": int(db.execute(select(func.count())
                                          .select_from(FactorRegistry)
                                          .where(FactorRegistry.status == "enabled")).scalar() or 0),
    }

    # —— 逐节点血缘（动态填充文件清单 / 统计 / 状态）——
    # SQLite 全部表纳入血缘：已手工映射的保留其 in/out，未映射的作为孤立表节点列出。
    # 复用 table_labels 的中文名，行数走同步缓存后的轻量查询（90+ 表 count 有缓存）。
    from app.table_labels import label_of
    from app.services import schema_cache

    db_tables = schema_cache.all_tables()
    duck_names = db_tables.get("duckdb", set())
    mapped = {nd["name"] for nd in _FLOW_NODES if nd["id"].startswith("table:")}
    detail_nodes = []
    for tname, rows in db_tables.get("sqlite", {}).items():
        if tname in mapped:
            continue  # 手工映射的表在下面按 _FLOW_NODES 顺序处理，保留真实血缘边
        label, note = label_of(tname)
        detail_nodes.append({
            "id": f"table:{tname}", "kind": "table", "name": tname, "layer": "库表",
            "desc": f"{label} · {note}", "label": label, "note": note,
            "in": [], "out": [], "rows": rows,
            "orphan": True, "synced": tname in duck_names,
        })
    for nd in _FLOW_NODES:
        item = dict(nd)
        item.setdefault("in", [])
        step_name = nd["name"] if nd["kind"] == "step" else None
        if step_name and step_name in step_stats:
            item["last_run"] = step_stats[step_name]
        else:
            item["last_run"] = None
        if nd["id"].startswith("file:"):
            rel = nd["name"]
            files = _dir_files(os.path.join(RAW_DIR, rel))
            item["files"] = files
            item["file_count"] = len(files)
            item["stat"] = _dir_stat(os.path.join(RAW_DIR, rel))
        elif nd["id"].startswith("silver:"):
            fp = os.path.join(SILVER_DIR, nd["name"])
            if os.path.exists(fp):
                item["stat"] = {
                    "size_kb": round(os.path.getsize(fp) / 1024, 1),
                    "mtime": _fmt_ts(os.path.getmtime(fp)),
                }
            else:
                item["stat"] = None
        elif nd["id"].startswith("table:"):
            tname = nd["name"]
            item["rows"] = gold["tables"].get(tname)
            if tname == "quant.duckdb":
                item["label"], item["note"] = "DuckDB 分析库", "SQLite 只读列存副本"
            else:
                item["label"], item["note"] = label_of(tname)
            item["synced"] = tname in duck_names
            item["orphan"] = not item.get("in") and not item.get("out")
        detail_nodes.append(item)

    detail = {
        "nodes": detail_nodes,
        "note": ("血缘映射来自 runner.py/sources.yaml 的真实读写关系；in/out 为节点 id，可沿链追溯。"
                 "「库表」层=SQLite 全量表，未接入 ETL 的标为孤立表；高亮表为 DuckDB 只读副本。"),
    }

    # —— 运行时间线（最近 6 次，含步骤耗时）——
    runs = db.execute(select(PipelineRun).order_by(PipelineRun.id.desc()).limit(6)).scalars().all()
    timeline = []
    for r in runs:
        sts = db.execute(select(PipelineStepLog).where(PipelineStepLog.run_id == r.id)
                         .order_by(PipelineStepLog.id)).scalars().all()
        timeline.append({
            "run_id": r.id,
            "trigger": r.trigger,
            "status": r.status,
            "started_at": r.started_at.isoformat(timespec="seconds") if r.started_at else None,
            "finished_at": r.finished_at.isoformat(timespec="seconds") if r.finished_at else None,
            "total_sec": round(sum(s.duration_sec for s in sts), 1),
            "error": (r.error or "")[:200] or None,
            "steps": [{"name": s.name, "status": s.status,
                       "duration_sec": s.duration_sec, "rows": s.rows,
                       "message": (s.message or "")[:120]} for s in sts],
        })

    return {
        "sources": sources,
        "steps": steps,
        "layers": {
            "bronze": bronze,
            "silver": {"files": silver_files, "quality": quality},
            "gold": gold,
        },
        "detail": detail,
        "timeline": timeline,
        "last_run": ({
            "run_id": last_run.id, "status": last_run.status,
            "started_at": last_run.started_at.isoformat(timespec="seconds") if last_run.started_at else None,
        } if last_run else None),
        "raw_dir": RAW_DIR,
        "config_path": os.getenv("QUANT_SOURCES_YAML") or os.path.join(project_root(), "config", "sources.yaml"),
    }
