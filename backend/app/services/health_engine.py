"""规则化数据健康度引擎。

检查项 = health_rules 表中的规则（可配置/启停/改阈值），每个规则指定
metric 检查器 + 比较符 + 阈值。系统级检查（连通性/调度器等不可参数化的）
保留为内置检查，与规则结果合并输出。

层分 = Σ(weight×通过) / Σ(weight) × 100。
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta

from sqlalchemy import select, func

from app.database import SessionLocal, init_db
from app.datahub.registry import RAW_DIR
from app.models import (
    FactorDaily,
    HealthRule,
    IndexKlineDaily,
    IndexMembership,
    KlineDaily,
    PipelineRun,
    ResearchRun,
)

# ============ 指标检查器：metric -> fn(db, params) -> (num_value, display) ============

def _latest_date_days(db, table: str, column: str = "trade_date") -> tuple[float, str]:
    model = {"kline_daily": KlineDaily, "index_kline_daily": IndexKlineDaily,
             "factor_daily": FactorDaily,
             "index_membership": IndexMembership}[table]
    d = db.execute(select(getattr(model, column)).order_by(getattr(model, column).desc()).limit(1)).scalar()
    if not d:
        return -1, "无数据"
    days = (date.today() - d).days
    return float(days), f"{d} ({days} 天前)"


def _table_rows(db, table: str) -> tuple[float, str]:
    model = {"kline_daily": KlineDaily, "factor_daily": FactorDaily}[table]
    n = db.execute(select(func.count()).select_from(model)).scalar() or 0
    return float(n), f"{n:,} 行"


def _pipeline_fail_count(db, params) -> tuple[float, str]:
    n_runs = int(params.get("recent_runs", 10))
    runs = db.execute(select(PipelineRun).order_by(PipelineRun.id.desc()).limit(n_runs)).scalars().all()
    fails = sum(1 for r in runs if r.status == "FAILED")
    return float(fails), f"最近 {len(runs)} 次 {fails} 次失败"


def _pipeline_last_status(db, params) -> tuple[float, str]:
    r = db.execute(select(PipelineRun).order_by(PipelineRun.id.desc()).limit(1)).scalar()
    if not r:
        return 0.0, "从未运行"
    if not r.started_at:
        return 0.0, f"#{r.id} {r.status}（无时间戳）"
    # 🔴 原判据是固定 2880 分钟（48h）：周五 17:30 跑完，周一早上看必然超期，
    # 把正常的跨周末状态误判成 error。改为按交易日比对 —— 复用 selfcheck 的口径
    # （19:00 前算上一个交易日），与「行情新鲜度」保持一致。
    mins = int((datetime.utcnow() - r.started_at).total_seconds() / 60)  # started_at 是 UTC
    local_date = (r.started_at + timedelta(hours=8)).date()
    try:
        from app.services.selfcheck import _expected_data_date

        exp = _expected_data_date()
    except Exception:  # noqa: BLE001
        exp = None
    fresh = exp is None or local_date >= exp
    ok = 1.0 if (r.status in ("SUCCESS", "RUNNING") and fresh) else 0.0
    tail = "" if fresh else f"，应已到 {exp}"
    return ok, f"#{r.id} {r.status} ({mins} 分钟前{tail})"


def _orchestrator_last_status(db, params) -> tuple[float, str]:
    """最近一次研究编排是否成功。

    2026-12-01：编排 #336 FAILED（撞 SQLite 写锁）导致信号断供一天，但健康分
    仍是 100 —— 规则引擎只查 PipelineRun，不查 ResearchRun。编排是信号/研报的
    上游，失败必须拉低健康分。18 小时内失败判 0（与 framework_health 同口径），
    更早的历史失败放行，避免老库长期挂着一条失败 Rule 永远扣分。
    """
    r = db.execute(select(ResearchRun)
                   .where(ResearchRun.status != "CANCELLED")
                   .order_by(ResearchRun.id.desc()).limit(1)).scalar()
    if not r:
        return 0.0, "从未运行"
    hours = (datetime.now() - (r.finished_at or r.started_at)).total_seconds() / 3600 if (
        r.finished_at or r.started_at) else 9999
    ok = 1.0 if (r.status == "SUCCESS" or (r.status == "RUNNING" and hours <= 2)
                 or (r.status == "FAILED" and hours > 18)) else 0.0
    return ok, f"#{r.id} {r.status} ({hours:.1f} 小时前)"


def _bronze_files(db, params) -> tuple[float, str]:
    dataset = params.get("dataset", "")
    path = os.path.join(RAW_DIR, dataset) if dataset else RAW_DIR
    n = 0
    for root, _d, fs in os.walk(path):
        n += len([f for f in fs if f.endswith(".parquet")])
    return float(n), f"{n} 个 parquet"


def _quality_report_age(db, params) -> tuple[float, str]:
    import os

    from app.datahub.cleaners.core import read_latest_report
    rep = read_latest_report()
    gen = (rep or {}).get("generated_at", "")
    if not gen:
        return -1.0, "无质检报告"
    days = (datetime.now() - datetime.fromisoformat(gen)).days
    return float(days), f"{gen} ({days} 天前)"


def _component_snapshot(db, params) -> tuple[float, str]:
    d = db.execute(select(IndexMembership.trade_date)
                   .order_by(IndexMembership.trade_date.desc()).limit(1)).scalar()
    if not d:
        return -1.0, "无数据"
    today = date.today()
    first = today.replace(day=1)
    # 当月还没有交易日（月初/长假，如 1-1~1-3 元旦）时，最新快照仍是上月属正常，
    # 用上月作为基准；否则每月头几天必误报 warn（2027-01-02 踩到）。
    base = first.isoformat()
    try:
        from app.core.trading_calendar import is_trading_day
        if not any(is_trading_day(first + timedelta(days=i)) for i in range(0, today.day)):
            base = (first - timedelta(days=1)).replace(day=1).isoformat()
    except Exception:  # noqa: BLE001
        if all((first + timedelta(days=i)).weekday() >= 5 for i in range(0, today.day)):
            base = (first - timedelta(days=1)).replace(day=1).isoformat()
    ok = 1.0 if d.isoformat() >= base else 0.0
    return ok, f"{d}（当月 {'已更新' if ok else '未更新'}）"


METRICS = {
    "freshness": lambda db, p: _latest_date_days(db, p.get("table"), p.get("column", "trade_date")),
    "table_rows": lambda db, p: _table_rows(db, p.get("table")),
    "pipeline_fail_count": _pipeline_fail_count,
    "pipeline_last_status": _pipeline_last_status,
    "orchestrator_last_status": _orchestrator_last_status,
    "bronze_files": _bronze_files,
    "quality_report_age": _quality_report_age,
    "component_snapshot": _component_snapshot,
}

METRIC_DOCS = {
    "freshness": "数据新鲜度：某表最新日期距今天数（params: table, max_days）",
    "table_rows": "表行数下限（params: table）",
    "pipeline_fail_count": "管道失败次数上限（params: recent_runs）",
    "pipeline_last_status": "管道最近一次运行须成功",
    "orchestrator_last_status": "研究编排最近一次须成功（18 小时内失败判异常）",
    "bronze_files": "Bronze 分区 Parquet 文件数（params: dataset）",
    "quality_report_age": "质检报告距今天数",
    "component_snapshot": "成分快照当月更新",
}


def _compare(value: float, comp: str, threshold: float | None) -> bool:
    if threshold is None:
        return bool(value)
    return {">=": value >= threshold, "<=": value <= threshold,
            "==": value == threshold, "!=": value != threshold,
            ">": value > threshold, "<": value < threshold}.get(comp, bool(value))


DEFAULT_RULES = [
    # layer, name, metric, params, comp, threshold, level
    ("collect", "个股K线新鲜度", "freshness", {"table": "kline_daily"}, "<=", 5, "error"),
    ("collect", "指数K线新鲜度", "freshness", {"table": "index_kline_daily"}, "<=", 5, "error"),
    ("collect", "因子截面新鲜度", "freshness", {"table": "factor_daily"}, "<=", 6, "error"),
    ("collect", "K线数据量", "table_rows", {"table": "kline_daily"}, ">=", 1000000, "warn"),
    ("collect", "Bronze 分区文件", "bronze_files", {}, ">=", 1, "warn"),
    ("collect", "数据管道最近运行", "pipeline_last_status", {}, "==", 1, "error"),
    ("collect", "研究编排最近运行", "orchestrator_last_status", {}, "==", 1, "error"),
    ("process", "因子覆盖率", "table_rows", {"table": "factor_daily"}, ">=", 1000, "error"),
    ("process", "成分快照月更", "component_snapshot", {}, "==", 1, "warn"),
    ("process", "管道近期失败数", "pipeline_fail_count", {"recent_runs": 10}, "==", 0, "warn"),
    ("process", "Silver 质检报告", "quality_report_age", {}, "<=", 7, "warn"),
]


def ensure_default_rules() -> None:
    init_db()
    db = SessionLocal()
    try:
        # 幂等补插：老库已有规则时不能直接 return，否则新增规则（如 2026-12-01
        # 的「研究编排最近运行」）永远进不了库、健康分照旧 100 漏报编排失败。
        existing = {r[0] for r in db.execute(select(HealthRule.name)).all()}
        added = 0
        for layer, name, metric, params, comp, th, level in DEFAULT_RULES:
            if name in existing:
                continue
            db.add(HealthRule(name=name, layer=layer, metric=metric,
                              params=json.dumps(params, ensure_ascii=False),
                              comparator=comp, threshold=th, level=level,
                              weight=1.0, enabled=1))
            added += 1
        if added:
            db.commit()
    finally:
        db.close()


def run_rules(db=None) -> dict:
    """执行全部启用规则，返回与旧 health_report 兼容的结构。"""
    ensure_default_rules()
    own = db is None
    db = db or SessionLocal()
    try:
        rules = db.execute(select(HealthRule).where(HealthRule.enabled == 1)
                           .order_by(HealthRule.layer, HealthRule.id)).scalars().all()
        layers: dict[str, dict] = {
            "collect": {"label": "数据采集", "checks": [], "_w": 0.0, "_s": 0.0},
            "process": {"label": "数据处理", "checks": [], "_w": 0.0, "_s": 0.0},
            "apply": {"label": "数据应用", "checks": [], "_w": 0.0, "_s": 0.0},
        }
        alerts = []
        now = datetime.utcnow()
        from app.services import holiday_mode
        holiday = holiday_mode.state()
        muted = holiday["active"]
        for r in rules:
            fn = METRICS.get(r.metric)
            check = {"name": r.name, "metric": r.metric, "rule_id": r.id,
                     "params": r.params, "comparator": r.comparator,
                     "threshold": r.threshold, "level": r.level,
                     "status": "ok", "value": "-", "expect": f"{r.comparator} {r.threshold}"}
            if not fn:
                check.update(status="warn", value="未知检查器")
            else:
                try:
                    p = json.loads(r.params or "{}")
                    value, display = fn(db, p)
                    check["value"] = display
                    passed = _compare(value, r.comparator, r.threshold)
                    if not passed and muted and r.metric in holiday_mode.MUTE_METRICS:
                        # 节假日静默：停更类指标失败属预期，记 ok + muted，不进告警
                        check["status"] = "ok"
                        check["muted"] = True
                        check["value"] = f"{display}（节假日静默）"
                    else:
                        check["status"] = "ok" if passed else r.level
                except Exception as e:  # noqa: BLE001
                    check.update(status="warn", value=f"执行异常: {str(e)[:80]}")
            r.last_value = check["value"]
            r.last_status = check["status"]
            r.last_checked = now
            layers[r.layer]["checks"].append(check)
            w = max(r.weight, 0.1)
            layers[r.layer]["_w"] += w
            if check["status"] == "ok":
                layers[r.layer]["_s"] += w
            else:
                alerts.append({"level": check["status"], "layer": layers[r.layer]["label"],
                               "check": r.name, "detail": check["value"],
                               "expect": check["expect"], "rule_id": r.id})
        db.commit()

        # —— apply 层内置系统检查（不可参数化）——
        sys_checks = []
        compat = os.getenv("QUANT_DUCKDB_COMPAT") == "1"
        # P3（2026-12-25）读路径切到新数据中心兼容视图库后，DuckDB 不再是 SQLite 镜像，
        # 行数一致性不再是不变量（与 data_health.py 同口径）；模拟盘线程也已迁出到
        # legacy_biz_daemon（daily_biz_daemon 保活），本进程 paper_scheduler 不起是有意为之。
        if compat:
            sys_checks.append({"name": "DuckDB 同步一致性", "status": "ok",
                               "value": "新数据中心托管（兼容视图库）", "expect": "托管",
                               "metric": "builtin", "level": "error"})
        else:
            try:
                from app.services import duckdb_store
                a = db.execute(select(func.count()).select_from(KlineDaily)).scalar() or 0
                b = duckdb_store.count("kline_daily")
                sys_checks.append({"name": "DuckDB 同步一致性",
                                   "status": "ok" if a == b else "error",
                                   "value": "一致" if a == b else f"差异 sqlite={a} duckdb={b}",
                                   "expect": "一致", "metric": "builtin", "level": "error"})
            except Exception as e:  # noqa: BLE001
                sys_checks.append({"name": "DuckDB 同步一致性", "status": "warn",
                                   "value": f"检查异常: {str(e)[:60]}", "expect": "一致",
                                   "metric": "builtin", "level": "warn"})
        alive = False
        if compat:
            try:
                from app.core import biz_runtime
                alive = biz_runtime.thread_alive("paper-scheduler")
            except Exception:  # noqa: BLE001
                alive = False
            sys_checks.append({"name": "模拟盘调度器", "status": "ok" if alive else "warn",
                               "value": "存活（legacy_biz_daemon）" if alive else "未运行（daemon 无 paper-scheduler 心跳）",
                               "expect": "存活", "metric": "builtin", "level": "warn"})
        else:
            try:
                from app.core.engine import paper_scheduler
                alive = bool(paper_scheduler._thread and paper_scheduler._thread.is_alive())
            except Exception:  # noqa: BLE001
                alive = False
            sys_checks.append({"name": "模拟盘调度器", "status": "ok" if alive else "warn",
                               "value": "存活" if alive else "未运行", "expect": "存活",
                               "metric": "builtin", "level": "warn"})
        layers["apply"]["checks"].extend(sys_checks)
        layers["apply"]["_w"] += len(sys_checks)
        layers["apply"]["_s"] += sum(1 for c in sys_checks if c["status"] == "ok")

        result_layers = {}
        for k, ly in layers.items():
            score = round(ly["_s"] / ly["_w"] * 100) if ly["_w"] else 50
            result_layers[k] = {"label": ly["label"], "checks": ly["checks"],
                                "score": score,
                                "status": "healthy" if score >= 85 else "warn" if score >= 60 else "error"}
        weights = {"collect": 0.35, "process": 0.35, "apply": 0.30}
        overall = round(sum(result_layers[k]["score"] * w for k, w in weights.items()))
        return {
            "overall_score": overall,
            "overall_status": "healthy" if overall >= 85 else "warn" if overall >= 60 else "error",
            "layers": result_layers,
            "alerts": alerts,
            "holiday": {k: holiday[k] for k in ("mode", "active", "trading_day", "next_trading_day")},
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "rule_based": True,
        }
    finally:
        if own:
            db.close()
