"""平台监控 API（数据情况 + 系统服务状态）。

- GET /monitor/status   聚合监控数据（前端监控页轮询）
  - data: SQLite/DuckDB 各表行数 + 数据新鲜度（最新日期/距今天数）
  - services: 后端/数据源/调度器/任务队列/模拟盘
  - disk: data 目录占用
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import threading
import time
from datetime import date, datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select, func

from app.database import SessionLocal
from app.services.assets_svc import assets_report
from app.services.data_health import health_report
from app.services.health_engine import run_rules, METRIC_DOCS, ensure_default_rules
from app.models import (
    FactorDaily,
    KlineDaily,
    IndexKlineDaily,
    IndexMembership,
    PipelineRun,
    PipelineStepLog,
)
from app.config import settings

router = APIRouter(prefix="/monitor", tags=["monitor"])

logger = logging.getLogger(__name__)

_START_TIME = time.time()
_DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), "data")


def _dir_size_mb(path: str) -> float:
    total = 0.0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return round(total / 1024 / 1024, 1)


def _db_paths() -> tuple[str, str]:
    """两库真实路径。SQLite 由 DUCKDB_PATH 同目录推导（迁移铁律：两库须同目录）。"""
    from app.config import DUCKDB_PATH

    ddb = Path(DUCKDB_PATH)
    return str(ddb.parent / "quant_dev.db"), str(ddb)


def _table_counts_sqlite() -> dict:
    import sqlite3

    db_path, _ = _db_paths()
    out: dict[str, int] = {}
    if not os.path.exists(db_path):
        return out
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
    try:
        for (t,) in con.execute(
            "select name from sqlite_master where type='table' and name not like 'sqlite_%' order by name"
        ).fetchall():
            try:
                out[t] = con.execute(f'select count(*) from "{t}"').fetchone()[0]
            except Exception:  # noqa: BLE001
                out[t] = -1
    finally:
        con.close()
    return out


def _table_counts_duckdb() -> dict:
    import duckdb

    _, ddb_path = _db_paths()
    if not os.path.exists(ddb_path):
        return {}
    out: dict[str, int] = {}
    con = duckdb.connect(ddb_path, read_only=True)
    try:
        for (t,) in con.execute(
            "select table_name from information_schema.tables order by table_name"
        ).fetchall():
            try:
                out[t] = con.execute(f'select count(*) from "{t}"').fetchone()[0]
            except Exception:  # noqa: BLE001
                out[t] = -1
    finally:
        con.close()
    return out


def _latest(db, model, col) -> str | None:
    try:
        r = db.execute(select(func.max(col))).scalar()
        return r.isoformat() if hasattr(r, "isoformat") else str(r)
    except Exception:  # noqa: BLE001
        return None


def _freshness(db) -> dict:
    today = date.today().isoformat()

    def fresh(label: str, latest: str | None, max_days: int = 5) -> dict:
        days = None
        if latest:
            try:
                days = (date.today() - date.fromisoformat(latest[:10])).days
            except Exception:  # noqa: BLE001
                days = None
        return {"label": label, "latest": latest, "days_ago": days,
                "stale": (days is not None and days > max_days)}

    return {
        "kline": fresh("个股K线", _latest(db, KlineDaily, KlineDaily.trade_date)),
        "index": fresh("指数K线", _latest(db, IndexKlineDaily, IndexKlineDaily.trade_date)),
        "factor": fresh("因子截面", _latest(db, FactorDaily, FactorDaily.trade_date)),
        # 成分快照为月度刷新（调度器月中自动跑），阈值放宽到 45 天，避免误报 stale
        "membership": fresh("成分快照(月更)", _latest(db, IndexMembership, IndexMembership.trade_date), max_days=45),
        "today": today,
    }


def _paper_stats(db) -> dict:
    from app.models import PaperTask

    total = db.execute(select(func.count()).select_from(PaperTask)).scalar() or 0
    enabled = db.execute(
        select(func.count()).select_from(PaperTask).where(PaperTask.enabled == True)  # noqa: E712
    ).scalar() or 0
    return {"tasks": total, "enabled": enabled}


@router.get("/health-report")
def data_health_endpoint():
    """数据健康度报告（规则引擎驱动）。"""
    return run_rules(SessionLocal())


@router.get("/selfcheck")
def selfcheck_endpoint(fresh: bool = False):
    """启动自检：六项「能不能真的干活」（详见 services/selfcheck.py）。

    和 /monitor/framework-health 的分工：
    · framework-health 看**数据管道链路**（调度/编排/数据/研究/运行时五层）
    · selfcheck 看**这个进程自己**（schema 能不能生成、能不能拿写锁、
      分析库能不能读、调度线程还在不在）

    两者都 200 不代表健康，但 selfcheck 有 FAIL 时**一定是本进程有问题**，
    不需要再猜。
    """
    from app.services.selfcheck import run_selfcheck

    return run_selfcheck(fresh=fresh)


@router.get("/alert-log")
def alert_log_endpoint(limit: int = 50, level: str | None = None):
    """告警/通知历史。

    **不新建 alert_log 表**：现有 `notify_log` 已经记了每一条（渠道 / 标题 /
    成功失败 / 时间），标题里也带（FAIL）（WARN）。再建一张表只会让「昨天半夜
    出过什么事」有两个地方要查。
    level 过滤 WARN / FAIL / OK（从标题括号里解析）。
    """
    from app.models import NotifyLog

    db = SessionLocal()
    try:
        rows = (db.query(NotifyLog).order_by(NotifyLog.id.desc())
                .limit(max(1, min(limit, 200))).all())
    finally:
        db.close()

    def _level(subject: str) -> str:
        m = re.search(r"[（(](FAIL|WARN|OK)[)）]", subject or "")
        return m.group(1) if m else "INFO"

    out = []
    for r in rows:
        lv = _level(r.subject or "")
        if level and lv != level.upper():
            continue
        out.append({"id": r.id, "level": lv, "channel": r.channel,
                    "status": r.status, "title": r.subject,
                    "error": r.error,
                    "at": r.created_at.isoformat(timespec="seconds") if r.created_at else None})
    counts: dict[str, int] = {}
    for r in out:
        counts[r["level"]] = counts.get(r["level"], 0) + 1
    return {"total": len(out), "counts": counts, "items": out}


@router.get("/table-freshness")
def table_freshness_endpoint(fresh: bool = False):
    """逐张表的新鲜度：表名 / 日期列 / 行数 / 最新日期 / 滞后天数 / 状态。

    与 /health-report 的区别：那个是「规则引擎给结论」，这个是「原始事实」——
    87 张表逐张看，按 FAIL → WARN → EMPTY → OK 排序，出问题先看这个。
    fresh=true 跳过 60 秒缓存。
    """
    from app.services.table_freshness import table_freshness

    return table_freshness(SessionLocal(), use_cache=not fresh)


@router.get("/timeline")
def timeline_endpoint(days: int = 1, fresh: bool = False):
    """数据到达 / 处理时点：每个数据域「源端几点可得、平台计划几点处理、
    实际几点处理完」，以及今日事件流。

    与 /table-freshness 的区别：那个回答「这张表现在新鲜吗」，这个回答
    「每天几点该到、实际几点到的、卡在哪一段」——
    排期早于数据发布（如基金 nav 曾排 19:40 而净值当晚才公布）只有这一页看得出来。
    """
    from app.services.timeline_svc import compute_timeline

    db = SessionLocal()
    try:
        return compute_timeline(db, days=days, use_cache=not fresh)
    finally:
        db.close()


@router.get("/framework-health")
def framework_health_endpoint(fresh: bool = Query(False, description="绕过凭证项 30 分钟缓存重新实测")):
    """框架五层体检（调度 / 编排 / 数据 / 研究 / 运行时）—— 驾驶舱状态带的数据源。

    与 scripts/daily_health.py 同源（app.services.framework_health），
    命令行和页面看到的结论一致。

    `fresh=true` 只影响「微信读书凭证」一项：它默认缓存 30 分钟（看门狗每 10 分钟
    体检一次，不能每次都打外网），刚扫码修好时缓存里还是旧的 FAIL。
    """
    from app.services.framework_health import framework_health

    db = SessionLocal()
    try:
        return framework_health(db, fresh=fresh)
    finally:
        db.close()


@router.get("/holiday-mode")
def holiday_mode_get():
    """节假日静默状态：auto=非交易日自动静默，on/off=手动覆盖。"""
    from app.services import holiday_mode
    return holiday_mode.state()


@router.put("/holiday-mode")
def holiday_mode_put(payload: dict):
    from app.services import holiday_mode
    try:
        return holiday_mode.set_mode(str(payload.get("mode", "auto")))
    except ValueError as e:
        from fastapi import HTTPException
        raise HTTPException(status_code=422, detail=str(e))


@router.get("/health/rules")
def health_rules():
    ensure_default_rules()
    db = SessionLocal()
    try:
        from app.models import HealthRule

        rows = db.execute(select(HealthRule).order_by(HealthRule.layer, HealthRule.id)).scalars().all()
        return [{"id": r.id, "name": r.name, "layer": r.layer, "metric": r.metric,
                 "params": r.params, "comparator": r.comparator, "threshold": r.threshold,
                 "level": r.level, "weight": r.weight, "enabled": bool(r.enabled),
                 "last_value": r.last_value, "last_status": r.last_status,
                 "metric_doc": METRIC_DOCS.get(r.metric, "")} for r in rows]
    finally:
        db.close()


class RulePayload(BaseModel):
    name: str
    layer: str = "process"
    metric: str
    params: str = "{}"
    comparator: str = ">="
    threshold: float | None = None
    level: str = "warn"
    weight: float = 1.0
    enabled: bool = True


@router.post("/health/rules")
def health_rule_add(payload: RulePayload):
    from app.models import HealthRule

    db = SessionLocal()
    try:
        row = HealthRule(name=payload.name, layer=payload.layer, metric=payload.metric,
                         params=payload.params, comparator=payload.comparator,
                         threshold=payload.threshold, level=payload.level,
                         weight=payload.weight, enabled=int(payload.enabled))
        db.add(row)
        db.commit()
        return {"ok": True, "id": row.id}
    finally:
        db.close()


@router.put("/health/rules/{rid}")
def health_rule_update(rid: int, payload: dict):
    from app.models import HealthRule

    db = SessionLocal()
    try:
        row = db.get(HealthRule, rid)
        if not row:
            raise HTTPException(status_code=404, detail="规则不存在")
        for k in ("name", "layer", "metric", "params", "comparator", "threshold",
                  "level", "weight"):
            if k in payload:
                setattr(row, k, payload[k])
        if "enabled" in payload:
            row.enabled = int(bool(payload["enabled"]))
        db.commit()
        return {"ok": True}
    finally:
        db.close()


@router.delete("/health/rules/{rid}")
def health_rule_delete(rid: int):
    from app.models import HealthRule

    db = SessionLocal()
    try:
        row = db.get(HealthRule, rid)
        if row:
            db.delete(row)
            db.commit()
        return {"ok": True}
    finally:
        db.close()


@router.post("/health/run")
def health_run_now():
    return run_rules(SessionLocal())


_running_pipeline = {"locked": False}


@router.post("/pipeline/run")
def pipeline_run_now():
    """手动立即运行数据管道（**子进程**执行，带硬超时）。

    🔴 原来是在 uvicorn 里起个线程直接跑 run_pipeline，踩了两个坑：
    ① 违反「长任务必须子进程隔离」这条铁律 —— 卡住就杀不掉，只能重启容器；
    ② 最后一步 sync_duckdb 会开 DuckDB 的**写连接**。2026-11-10 实测它卡在
       Docker 卷 I/O 上不返回，写锁留在主进程里，之后所有读 DuckDB 的接口都
       降级到 SQLite，而且再也 sync 不进去。
    改成子进程后：超时能 kill，锁随进程一起释放。
    """
    if _running_pipeline["locked"]:
        return {"ok": False, "error": "已有管道在运行中"}
    # 🔴 跨入口互斥：只查自己的锁防不住任务中心同时触发 ETL（2026-11-16 19:17 事故）。
    try:
        from app.services import job_center

        busy = job_center.pipeline_busy()
        if busy:
            return {"ok": False, "error": f"管道已被占用：{busy}"}
    except Exception:  # noqa: BLE001
        pass
    _running_pipeline["locked"] = True  # 🔴 必须在起线程前占位，否则任务中心看不到

    code = (
        "from app.datahub.runner import run_pipeline;"
        "rid = run_pipeline('manual');"
        "print('PIPELINE_RID', rid, flush=True)"
    )
    backend = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    env = dict(os.environ)
    env["PYTHONPATH"] = backend

    def _bg():
        from app.core.subproc import run_with_timeout

        try:
            proc = run_with_timeout(
                [sys.executable, "-c", code], timeout=3600, cwd=backend, env=env,
            )
            rid = (re.search(r"PIPELINE_RID\s+(\d+)", proc.stdout or "") or [None, None])[1]
            logger.info("手动管道完成 run_id=%s rc=%s", rid, proc.returncode)
        except subprocess.TimeoutExpired:
            logger.error("手动管道超过 3600s，已终止子进程")
            from app.core.data_scheduler import _mark_zombie_runs_failed
            _mark_zombie_runs_failed()
        except Exception as e:  # noqa: BLE001
            logger.warning("手动管道失败：%s", str(e)[:160])
        finally:
            _running_pipeline["locked"] = False

    threading.Thread(target=_bg, daemon=True).start()
    return {"ok": True, "mode": "subprocess"}


@router.get("/pipeline/runs")
def pipeline_runs(limit: int = 12):
    """最近 N 次管道运行 + 每步明细（含失败原因）。步骤图直接用这个接口。"""
    n = max(1, min(int(limit), 50))
    with SessionLocal() as db:
        runs = db.execute(
            select(PipelineRun).order_by(PipelineRun.id.desc()).limit(n)
        ).scalars().all()
        rids = [r.id for r in runs]
        logs = (db.execute(select(PipelineStepLog).where(PipelineStepLog.run_id.in_(rids))
                           .order_by(PipelineStepLog.id)).scalars().all() if rids else [])
    by_run: dict[int, list[dict]] = {}
    for s in logs:
        by_run.setdefault(s.run_id, []).append({
            "name": s.name, "status": s.status, "rows": s.rows or 0,
            "duration_sec": s.duration_sec or 0, "message": s.message or "",
            "started_at": str(s.started_at) if s.started_at else None,
            "finished_at": str(s.finished_at) if s.finished_at else None,
        })
    from app.datahub.runner import STEPS
    order = [name for name, _ in STEPS]
    return {
        "order": order,
        "runs": [{
            "run_id": r.id, "trigger": r.trigger, "status": r.status,
            "started_at": str(r.started_at) if r.started_at else None,
            "finished_at": str(r.finished_at) if r.finished_at else None,
            "error": r.error or "",
            "steps": by_run.get(r.id, []),
        } for r in runs],
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }


@router.post("/pipeline/steps/{step}/run")
def pipeline_step_run(step: str):
    """只重跑一个管道步骤（子进程 + 硬超时，run_pipeline 的 only 参数）。

    每步都是幂等的增量补数；单步重跑会生成一条只含该步的 run 记录，
    不覆盖历史，方便回溯「什么时候重跑过哪一步」。
    """
    from app.datahub.runner import STEPS

    names = [name for name, _ in STEPS]
    if step not in names:
        raise HTTPException(status_code=404, detail=f"未知步骤：{step}")
    if _running_pipeline["locked"]:
        return {"ok": False, "error": "已有管道在运行中，请等本轮结束"}
    # 🔴 同上：单步重跑也会写 SQLite，必须与任务中心 ETL 互斥
    try:
        from app.services import job_center

        busy = job_center.pipeline_busy()
        if busy:
            return {"ok": False, "error": f"管道已被占用：{busy}"}
    except Exception:  # noqa: BLE001
        pass
    _running_pipeline["locked"] = True  # 起线程前占位

    code = (
        "from app.datahub.runner import run_pipeline;"
        f"rid = run_pipeline('manual:step:{step}', only={[step]!r}, stop_on_fail=False);"
        "print('PIPELINE_RID', rid, flush=True)"
    )
    backend = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    env = dict(os.environ)
    env["PYTHONPATH"] = backend

    def _bg() -> None:
        from app.core.subproc import run_with_timeout

        try:
            proc = run_with_timeout(
                [sys.executable, "-c", code], timeout=1800, cwd=backend, env=env,
            )
            rid = (re.search(r"PIPELINE_RID\s+(\d+)", proc.stdout or "") or [None, None])[1]
            logger.info("单步重跑完成 step=%s run_id=%s rc=%s", step, rid, proc.returncode)
        except subprocess.TimeoutExpired:
            logger.error("单步重跑超时 step=%s，已终止子进程", step)
            from app.core.data_scheduler import _mark_zombie_runs_failed
            _mark_zombie_runs_failed()
        except Exception as e:  # noqa: BLE001
            logger.warning("单步重跑失败 step=%s：%s", step, str(e)[:160])
        finally:
            _running_pipeline["locked"] = False

    threading.Thread(target=_bg, daemon=True).start()
    return {"ok": True, "step": step, "mode": "subprocess"}


# ——— 一键修复：把「资产清单里的异常项」翻译成可执行的修复动作 ———

# 数据集 → 需要重跑的管道步骤（执行时按 STEPS 原始顺序排序，保证依赖）
# 说明：文本类数据集已从资产清单摘除（非结构化因子暂时下线），对应映射一并移除。
_DATASET_STEPS: dict[str, list[str]] = {
    # 日K 补齐后因子与 DuckDB 也要跟着补，否则页面仍显示因子滞后
    "kline_daily": ["extract_stock_kline", "clean_bars", "compute_factors", "sync_duckdb"],
    "index_kline_daily": ["extract_index_kline", "sync_duckdb"],
    "factor_daily": ["compute_factors", "sync_duckdb"],
    "factor_mined_daily": ["compute_mined_factors", "sync_duckdb"],
    "stocks": ["extract_attributes"],
}

# 没有对应管道步骤的数据集 → 走独立脚本（均为幂等补缺脚本）
_CORE_INDEXES = "000906,000300,000905,000852,000016,399006"
_BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_REPAIR_TIMEOUT = 1800

_repair_state: dict = {
    "running": False, "job_id": None, "actions": [], "done": 0, "total": 0,
    "current": None, "started_at": None, "finished_at": None, "ok": None, "targets": [],
}


class ReprocessRequest(BaseModel):
    items: list[str] = Field(default_factory=list,
                             description="要修复的数据集 key；留空=自动修复全部异常项")
    include_warn: bool = True


def _bad_datasets(include_warn: bool = True) -> tuple[dict, dict]:
    """返回 (全部数据集, 异常数据集)。

    异常 = status ∈ {stale, empty}（+ warn 可选）。另外「日K 某天只抓到一部分」
    的残缺日不一定表现为滞后，这里单独纳入 kline_daily。
    """
    rep = assets_report(SessionLocal(), force=True)
    flat = {i["key"]: i for g in rep["groups"] for i in g["items"]}
    bad = {}
    for k, v in flat.items():
        if v["status"] in ("stale", "empty") or (include_warn and v["status"] == "warn"):
            bad[k] = v
    if rep.get("coverage", {}).get("partial_count") and "kline_daily" in flat:
        bad["kline_daily"] = flat["kline_daily"]
    return flat, bad


def _plan_repair(items: list[str], include_warn: bool) -> list[dict]:
    """把异常数据集翻译为修复动作列表（管道步骤 / 独立脚本）。"""
    _flat, bad = _bad_datasets(include_warn)
    if items:
        wanted = set(items)
        bad = {k: v for k, v in bad.items() if k in wanted}

    steps: list[str] = []
    for k in bad:
        for s in _DATASET_STEPS.get(k, []):
            if s not in steps:
                steps.append(s)
    # 按管道原始顺序排序，避免依赖倒置（如先算因子再补 K 线）
    try:
        from app.datahub.runner import STEPS

        order = [n for n, _ in STEPS]
        steps.sort(key=lambda s: order.index(s) if s in order else 999)
    except Exception:  # noqa: BLE001
        pass

    actions: list[dict] = []
    if steps:
        actions.append({
            "kind": "pipeline",
            "label": "重跑管道步骤 " + " → ".join(steps),
            "steps": steps,
            "datasets": [k for k in bad if _DATASET_STEPS.get(k)],
        })
    if "index_membership" in bad:
        actions.append({
            "kind": "script",
            "label": "补指数成分快照（PIT）",
            "cmd": [sys.executable, "scripts/seed_membership.py",
                    "--index", _CORE_INDEXES,
                    "--start", f"{date.today().year - 6}-01-01",
                    "--end", date.today().isoformat()],
        })
    if "fundamentals_history" in bad:
        actions.append({
            "kind": "script",
            "label": "补财报历史（仅已披露报告期）",
            "cmd": [sys.executable, "scripts/seed_fundamentals.py", "--history"],
        })
    return actions


def _exec_repair(actions: list[dict]) -> None:
    """串行执行修复动作（每个动作独立子进程 + 超时，卡死不影响 API）。"""
    env = dict(os.environ)
    env["PYTHONPATH"] = _BACKEND_DIR
    for act in actions:
        act["status"] = "RUNNING"
        act["started_at"] = datetime.now().isoformat(timespec="seconds")
        _repair_state["current"] = act["label"]
        try:
            if act["kind"] == "pipeline":
                code = (
                    "from app.datahub.runner import run_pipeline;"
                    "import sys;"
                    "rid = run_pipeline('repair', only=%r, stop_on_fail=False);"
                    "print('PIPELINE_RID', rid, flush=True)"
                ) % (act["steps"],)
                cmd = [sys.executable, "-c", code]
            else:
                cmd = act["cmd"]
            proc = subprocess.run(cmd, env=env, cwd=_BACKEND_DIR, capture_output=True,
                                  text=True, timeout=_REPAIR_TIMEOUT)
            out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
            m = re.search(r"PIPELINE_RID\s+(\d+)", out)
            if m:
                act["run_id"] = int(m.group(1))
            if proc.returncode == 0:
                act["status"] = "OK"
                act["message"] = (f"管道 run_id={act['run_id']}" if act.get("run_id")
                                  else out[-200:] or "完成")
            else:
                act["status"] = "FAIL"
                act["message"] = f"rc={proc.returncode}: {out[-300:]}"
        except subprocess.TimeoutExpired:
            act["status"] = "FAIL"
            act["message"] = f"超过 {_REPAIR_TIMEOUT}s 未完成，子进程已终止"
        except Exception as e:  # noqa: BLE001
            act["status"] = "FAIL"
            act["message"] = f"{type(e).__name__}: {str(e)[:200]}"
        finally:
            act["finished_at"] = datetime.now().isoformat(timespec="seconds")
            _repair_state["done"] += 1
    _repair_state["running"] = False
    _repair_state["current"] = None
    _repair_state["finished_at"] = datetime.now().isoformat(timespec="seconds")
    _repair_state["ok"] = all(a.get("status") == "OK" for a in actions)
    logger.info("一键修复完成 ok=%s，共 %s 个动作", _repair_state["ok"], len(actions))


@router.post("/reprocess")
def reprocess(req: ReprocessRequest):
    """一键修复资产清单中的异常数据集（warn/stale/empty）。

    后台线程 + 子进程隔离：单个步骤卡死有超时兜底，不会拖垮 API 进程。
    修复动作 = 重跑对应管道步骤（幂等，ETL 自己识别缺口/残缺日重补），
    指数成分与财报走独立补数脚本。
    """
    if _repair_state["running"]:
        return {"ok": False, "error": "已有修复任务在运行中"}
    if _running_pipeline["locked"]:
        return {"ok": False, "error": "数据管道正在运行，请稍后再试"}
    actions = _plan_repair(req.items, req.include_warn)
    if not actions:
        return {"ok": False, "error": "没有需要修复的数据集（全部正常，或该数据集无对应修复动作）"}
    now = datetime.now().isoformat(timespec="seconds")
    _repair_state.update(running=True, job_id=now, actions=actions, done=0,
                         total=len(actions), current=None, started_at=now,
                         finished_at=None, ok=None,
                         targets=sorted({k for a in actions for k in a.get("datasets", [])}
                                        | {k for a in actions
                                           for k in (["index_membership"] if "membership" in a["label"]
                                                     else ["fundamentals_history"] if "财报" in a["label"]
                                                     else [])}))
    threading.Thread(target=_exec_repair, args=(actions,), daemon=True).start()
    return {"ok": True, "job_id": now, "total": len(actions),
            "actions": [{"label": a["label"], "kind": a["kind"]} for a in actions]}


@router.get("/reprocess/status")
def reprocess_status():
    """查询一键修复任务进度（前端轮询）。"""
    return {
        "running": _repair_state["running"],
        "job_id": _repair_state["job_id"],
        "done": _repair_state["done"],
        "total": _repair_state["total"],
        "current": _repair_state["current"],
        "ok": _repair_state["ok"],
        "started_at": _repair_state["started_at"],
        "finished_at": _repair_state["finished_at"],
        "actions": [
            {"label": a["label"], "kind": a["kind"], "status": a.get("status"),
             "message": a.get("message"), "run_id": a.get("run_id")}
            for a in _repair_state["actions"]
        ],
    }


@router.get("/lineage")
def lineage():
    """数据血缘全景：源 → 步骤 → 层 → 运行时间线。"""
    from app.services.lineage_svc import lineage_report

    return lineage_report(SessionLocal())


@router.get("/dataflow")
def data_flow():
    """数据流全景（源头/Bronze/Silver/Gold）。"""
    from app.services.dataflow_svc import dataflow_report

    return dataflow_report(SessionLocal())


@router.get("/data-health")
def data_health():
    """数据健康度：采集/处理/应用三层评分 + 告警列表。"""
    return health_report()


@router.get("/assets")
def assets(force: bool = False):
    """数据资产清单：每张表的行数 / 覆盖标的 / 起止日期 / 滞后交易日 / 新鲜度状态。"""
    from app.services.assets_svc import assets_report

    return assets_report(SessionLocal(), force=force)


@router.get("/status")
def monitor_status():
    db = SessionLocal()
    try:
        # —— 数据 ——
        sqlite_counts = _table_counts_sqlite()
        duckdb_counts = _table_counts_duckdb()
        freshness = _freshness(db)

        # —— 服务 ——
        from app.services import data_source
        from app.core import task_queue

        # 调度器状态
        from app.core.data_scheduler import get_status as ds_status

        etl = ds_status()
        paper_alive = False
        try:
            from app.core import biz_runtime

            # 二期第十一批：兼容模式下 paper 线程在 legacy_biz_daemon 里（不在本进程）
            paper_alive = biz_runtime.thread_alive("paper-scheduler")
        except Exception:  # noqa: BLE001
            paper_alive = False
        if not paper_alive:
            try:
                from app.core.engine import paper_scheduler

                paper_alive = bool(paper_scheduler._thread and paper_scheduler._thread.is_alive())
            except Exception:  # noqa: BLE001
                paper_alive = False

        tasks = task_queue.list_tasks(limit=10)
        running = sum(1 for t in tasks if t["status"] == "running")

        return {
            "server": {
                "name": settings.app_name,
                "version": "0.2.0",
                "time": datetime.now().isoformat(timespec="seconds"),
                "uptime_sec": round(time.time() - _START_TIME),
                "db": "sqlite" if settings.is_sqlite else "postgres",
            },
            "data": {
                "sqlite": sqlite_counts,
                "sqlite_total": sum(v for v in sqlite_counts.values() if v > 0),
                "duckdb": duckdb_counts,
                "duckdb_total": sum(v for v in duckdb_counts.values() if v > 0),
                "freshness": freshness,
            },
            "services": {
                "data_source": {
                    "tushare": data_source.check_tushare(),
                    "akshare": data_source.check_akshare(),
                },
                "schedulers": {
                    "etl": etl,
                    "paper": {"alive": paper_alive, "interval_sec": 30},
                },
                "tasks": {"running": running, "recent": tasks},
                "paper": _paper_stats(db),
                "pipeline": _pipeline_stats(db),
                "repair": {
                    "running": _repair_state["running"], "done": _repair_state["done"],
                    "total": _repair_state["total"], "current": _repair_state["current"],
                    "ok": _repair_state["ok"], "finished_at": _repair_state["finished_at"],
                },
            },
            "disk": {
                "data_dir_mb": _dir_size_mb(_DATA_DIR),
                "data_dir": _DATA_DIR,
            },
        }
    finally:
        db.close()


def _pipeline_stats(db) -> dict:
    """数据管道最近运行记录（监控页任务执行情况）。"""
    from app.datahub.runner import init_models

    init_models()
    runs = db.execute(
        select(PipelineRun).order_by(PipelineRun.id.desc()).limit(8)
    ).scalars().all()
    out = []
    for r in runs:
        steps = db.execute(
            select(PipelineStepLog).where(PipelineStepLog.run_id == r.id)
            .order_by(PipelineStepLog.id)
        ).scalars().all()
        out.append({
            "run_id": r.id, "trigger": r.trigger, "status": r.status,
            "started_at": r.started_at.isoformat(timespec="seconds") if r.started_at else None,
            "finished_at": r.finished_at.isoformat(timespec="seconds") if r.finished_at else None,
            "error": (r.error or "")[:200] or None,
            "steps": [
                {"name": st.name, "status": st.status, "duration_sec": st.duration_sec,
                 "rows": st.rows}
                for st in steps
            ],
        })
    return {"runs": out}


# ───────────────────────── 凭证集中 ─────────────────────────
# 设计文档 11 节：数据健康页「凭证集中」未做，并入系统服务页。
# 五把钥匙散在五个地方，出事时排查要翻五遍，这里收一屏。

def _age_days(path) -> float | None:
    try:
        return (time.time() - path.stat().st_mtime) / 86400.0
    except OSError:
        return None


def _fmt_age(days: float | None) -> str:
    if days is None:
        return "—"
    if days < 1:
        return f"{days * 24:.0f} 小时前"
    return f"{days:.1f} 天前"


@router.get("/credentials")
def credentials_endpoint():
    """凭证一张表：还在不在、多久没动、坏了会伤到哪。

    为什么集中：简报没发出去时，要分清是 SMTP 掉线、公众号 Cookie 过期，
    还是大模型配额用完 —— 这三样原来分散在三个地方（公众号在「资讯库」、
    大模型在配置弹窗、邮件根本没有界面），排查一次要翻三遍。

    只读 + 脱敏：任何一把钥匙都不回明文，最多给尾号。
    """
    import json

    from app.config import BASE_DIR
    from app.models import LlmProvider, NotifyLog

    data_dir = BASE_DIR / "data"
    db = SessionLocal()
    try:
        llm_rows = db.query(LlmProvider).order_by(LlmProvider.id).all()
        last_mail = (db.query(NotifyLog)
                     .filter(NotifyLog.channel == "email")
                     .order_by(NotifyLog.id.desc()).first())
        mail_ok_cnt = (db.query(func.count(NotifyLog.id))
                       .filter(NotifyLog.channel == "email", NotifyLog.status == "ok")
                       .scalar() or 0)
    finally:
        db.close()

    items: list[dict] = []

    # ① Tushare —— K 线与复权的唯一上游
    tok = (settings.tushare_token or "").strip()
    items.append({
        "key": "tushare", "label": "Tushare", "kind": "数据源",
        "status": "ok" if tok else "missing",
        "detail": f"已配置 · 尾号 {tok[-4:]}" if tok else "未配置",
        "where": "backend/.env · TUSHARE_TOKEN",
        "updated_at": None,
        "hint": "" if tok else "K 线、复权因子、指数日线会全线拿不到",
        "action": None,
    })

    # ② 大模型 —— 日报/简报/AI 因子全走它
    dk = next((r for r in llm_rows if r.is_default), llm_rows[0] if llm_rows else None)
    if not dk:
        st, dt, hd = "missing", "没有配置任何通道", "日报与简报会退化成模板文本"
    elif not (dk.api_key or "").strip():
        st, dt, hd = "warn", f"{dk.name} · 未填 Key", "调用会 401"
    elif dk.last_test_ok is False:
        st, dt, hd = "warn", f"{dk.name} · 上次测试失败：{(dk.last_test_msg or '')[:40]}", "通道配置可能过期"
    else:
        st = "ok"
        dt = f"{dk.name} · {dk.model} · 共 {len(llm_rows)} 个通道"
        hd = ""
    items.append({
        "key": "llm", "label": "大模型", "kind": "能力",
        "status": st, "detail": dt, "where": "配置弹窗 · llm_providers 表",
        "updated_at": dk.updated_at.isoformat(timespec="seconds") if dk and dk.updated_at else None,
        "hint": hd, "action": {"label": "去配置", "href": "#factorlab"},
    })

    # ③ 邮件 —— 简报、日报、看门狗告警的唯一出口
    em: dict = {}
    ch_file = data_dir / "notify_channels.json"
    try:
        em = (json.loads(ch_file.read_text(encoding="utf-8")).get("email") or {})
    except (OSError, ValueError):
        em = {}
    if not em:
        st, dt, hd = "missing", "未配置邮件通道", "所有主动推送都发不出去"
    elif not em.get("enabled", True):
        st, dt, hd = "warn", "已配置但被停用", "简报与告警不会推送"
    elif last_mail and last_mail.status != "ok":
        st = "warn"
        dt = f"{em.get('user', '')} · 上次失败：{(last_mail.error or '')[:40]}"
        hd = "SMTP 授权码可能过期"
    else:
        st = "ok"
        dt = (f"{em.get('user', '')} → {len(em.get('to') or [])} 个收件人"
              f" · 累计成功 {mail_ok_cnt} 次")
        hd = ""
    items.append({
        "key": "email", "label": "邮件通知", "kind": "出口",
        "status": st, "detail": dt, "where": "data/notify_channels.json",
        "updated_at": last_mail.created_at.isoformat(timespec="seconds") if last_mail and last_mail.created_at else None,
        "hint": hd, "action": None,
    })

    # ④ 公众号 Cookie —— 只在「资讯库 → 公众号」里换
    ck = data_dir / "wechat" / "weread_cookie.json"
    age = _age_days(ck)
    if age is None:
        st, dt, hd = "missing", "未配置 Cookie", "公众号采集不会跑"
    elif age > 14:
        st = "warn"
        dt = f"已 {_fmt_age(age)}没有更换，大概率过期"
        hd = "去「资讯库 → 公众号」重新扫码"
    else:
        st = "ok"
        dt = f"{_fmt_age(age)}更新"
        hd = ""
    items.append({
        "key": "weread", "label": "公众号 Cookie", "kind": "凭证",
        "status": st, "detail": dt, "where": "data/wechat/weread_cookie.json",
        "updated_at": None, "hint": hd,
        "action": {"label": "去换", "href": "#news"},
    })

    # ⑤ 数据库备份 —— 出事时的唯一退路
    bk_dir = data_dir / "backups"
    latest_bk, bk_age = None, None
    try:
        files = [p for p in bk_dir.glob("quant_dev_*.db") if p.stat().st_size > 1_000_000]
        if files:
            latest_bk = max(files, key=lambda p: p.stat().st_mtime)
            bk_age = _age_days(latest_bk)
    except OSError:
        pass
    if latest_bk is None:
        st, dt, hd = "warn", "还没有可用备份", "ETL 成功后会自动做一份，先手动跑一次 ETL"
    elif bk_age is not None and bk_age > 3:
        st, dt, hd = "warn", f"最近一份是 {_fmt_age(bk_age)}", "备份没在跑，查 ETL 是否连续失败"
    else:
        st = "ok"
        dt = f"{latest_bk.name} · {latest_bk.stat().st_size / 1e6:.0f} MB · {_fmt_age(bk_age)}"
        hd = ""
    items.append({
        "key": "backup", "label": "数据库备份", "kind": "退路",
        "status": st, "detail": dt, "where": "data/backups/",
        "updated_at": latest_bk.stat().st_mtime if latest_bk else None,
        "hint": hd, "action": None,
    })

    order = {"FAIL": 0, "warn": 1, "ok": 2, "missing": 3}
    items.sort(key=lambda x: order.get(x["status"], 9))
    return {
        "checked_at": datetime.now().isoformat(timespec="seconds"),
        "counts": {
            "ok": sum(1 for i in items if i["status"] == "ok"),
            "warn": sum(1 for i in items if i["status"] in ("warn", "FAIL")),
            "missing": sum(1 for i in items if i["status"] == "missing"),
        },
        "items": items,
    }


# ==================== 库表结构浏览（数据管道页「数据模型」） ====================
_SCHEMA_CACHE: dict = {"at": 0.0, "data": None}


def _safe_table(db: str, table: str) -> bool:
    """表名必须出现在真实清单里，防止 SQL 注入。"""
    if db not in ("sqlite", "duckdb"):
        return False
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", table or ""):
        return False
    info = _SCHEMA_CACHE.get("data") or {}
    return table in {t["name"] for t in info.get(db, {}).get("tables", [])}


def _build_schema() -> dict:
    import sqlite3
    import duckdb
    from app.table_labels import label_of

    sqlite_path, ddb_path = _db_paths()
    result: dict = {}

    # —— SQLite ——
    info: dict = {"path": sqlite_path, "size_mb": 0, "tables": []}
    if os.path.exists(sqlite_path):
        info["size_mb"] = round(os.path.getsize(sqlite_path) / 1024 / 1024, 1)
        con = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True, timeout=5)
        try:
            names = [r[0] for r in con.execute(
                "select name from sqlite_master where type='table' "
                "and name not like 'sqlite_%' order by name").fetchall()]
            for t in names:
                cols = [{"name": r[1], "type": r[2] or "", "pk": bool(r[5])}
                        for r in con.execute(f'PRAGMA table_info("{t}")').fetchall()]
                idx = sorted({r[1] for r in con.execute(f'PRAGMA index_list("{t}")').fetchall()
                              if r[1] and not r[1].startswith("sqlite_autoindex")})
                try:
                    rows = con.execute(f'select count(*) from "{t}"').fetchone()[0]
                except Exception:  # noqa: BLE001
                    rows = -1
                # 最新日期（探测常见列，取到就带上，供页面显示新鲜度）
                latest = None
                for col in ("trade_date", "date", "report_date", "ann_date", "updated_at", "created_at"):
                    if any(c["name"] == col for c in cols):
                        try:
                            latest = con.execute(
                                f'select max("{col}") from "{t}"').fetchone()[0]
                            if latest is not None:
                                latest = str(latest)[:19]
                                break
                        except Exception:  # noqa: BLE001
                            pass
                label, note = label_of(t)
                info["tables"].append({"name": t, "label": label, "note": note,
                                       "rows": rows, "columns": cols,
                                       "indexes": idx, "latest": latest})
        finally:
            con.close()
    result["sqlite"] = info

    # —— DuckDB ——
    info = {"path": ddb_path, "size_mb": 0, "tables": []}
    if os.path.exists(ddb_path):
        info["size_mb"] = round(os.path.getsize(ddb_path) / 1024 / 1024, 1)
        con = duckdb.connect(ddb_path, read_only=True)
        try:
            names = [r[0] for r in con.execute(
                "select table_name from information_schema.tables order by table_name").fetchall()]
            idx_map: dict[str, list[str]] = {}
            for tbl, idx_name in con.execute(
                "select table_name, index_name from duckdb_indexes()").fetchall():
                idx_map.setdefault(tbl, []).append(idx_name)
            for t in names:
                cols = [{"name": r[0], "type": r[1] or "", "pk": False}
                        for r in con.execute(
                    "select column_name, data_type from information_schema.columns "
                    "where table_name = ? order by ordinal_position", (t,)).fetchall()]
                try:
                    rows = con.execute(f'select count(*) from "{t}"').fetchone()[0]
                except Exception:  # noqa: BLE001
                    rows = -1
                latest = None
                for col in ("trade_date", "date", "report_date", "ann_date"):
                    if any(c["name"] == col for c in cols):
                        try:
                            latest = con.execute(
                                f'select max("{col}") from "{t}"').fetchone()[0]
                            if latest is not None:
                                latest = str(latest)[:19]
                                break
                        except Exception:  # noqa: BLE001
                            pass
                label, note = label_of(t)
                info["tables"].append({"name": t, "label": label, "note": note,
                                       "rows": rows, "columns": cols,
                                       "indexes": idx_map.get(t, []), "latest": latest})
        finally:
            con.close()
    result["duckdb"] = info
    result["note"] = ("SQLite = 唯一写库；DuckDB = ETL 末尾同步的只读分析副本。"
                      "两库都在容器 /dbdata（named volume），宿主 Finder 看不到。")
    return result


@router.get("/schema")
def monitor_schema(force: bool = False):
    """列出两库全部表的结构（行数/列/索引/最新日期）。30 秒缓存。"""
    now = time.time()
    if force or not _SCHEMA_CACHE["data"] or now - _SCHEMA_CACHE["at"] > 30:
        try:
            _SCHEMA_CACHE["data"] = _build_schema()
            _SCHEMA_CACHE["at"] = now
        except Exception as exc:  # noqa: BLE001
            logger.exception("monitor schema build failed")
            raise HTTPException(status_code=500, detail=str(exc))
    return _SCHEMA_CACHE["data"]


@router.get("/schema/preview")
def monitor_schema_preview(db: str, table: str, limit: int = 20):
    """预览一张表的前 N 行（只读，limit≤100，表名白名单）。"""
    if not _SCHEMA_CACHE["data"]:
        monitor_schema()
    if not _safe_table(db, table):
        raise HTTPException(status_code=400, detail="非法表名或数据库")
    limit = max(1, min(int(limit), 100))
    sqlite_path, ddb_path = _db_paths()
    try:
        if db == "sqlite":
            import sqlite3

            con = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True, timeout=5)
            con.row_factory = sqlite3.Row
            try:
                rows = [dict(r) for r in con.execute(
                    f'select * from "{table}" limit {limit}').fetchall()]
            finally:
                con.close()
        else:
            import duckdb

            con = duckdb.connect(ddb_path, read_only=True)
            try:
                cur = con.execute(f'select * from "{table}" limit {limit}')
                cols = [d[0] for d in cur.description]
                rows = [dict(zip(cols, r)) for r in cur.fetchall()]
            finally:
                con.close()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc))
    # 大字段截断，防止预览把前端撑爆
    for r in rows:
        for k, v in list(r.items()):
            if isinstance(v, (bytes, bytearray)):
                r[k] = f"<binary {len(v)} bytes>"
            elif isinstance(v, str) and len(v) > 300:
                r[k] = v[:300] + "…"
    return {"db": db, "table": table, "limit": limit, "rows": rows}


# ==================== 统一任务中心（Airflow 式任务监控） ====================
@router.get("/jobs")
def monitor_jobs(force: bool = False):
    """全部定时任务的统一状态快照（分组 / 上次运行 / 下次 / 状态 / 运行中）。"""
    from app.services import job_center

    try:
        return job_center.list_jobs(force=force)
    except Exception as exc:  # noqa: BLE001
        logger.exception("job center list failed")
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/jobs/history")
def monitor_jobs_history(job_id: str | None = None, limit: int = 50):
    """手动触发的运行历史（落盘，容器重启不丢）。"""
    from app.services import job_center

    return job_center.history(limit=limit, job_id=job_id)


@router.post("/jobs/{job_id}/run")
def monitor_job_run(job_id: str, force: bool = False, cascade: bool = False):
    """手动触发任务。默认校验依赖；force 忽略依赖；cascade 带上游按拓扑序重跑。"""
    from app.services import job_center

    try:
        return job_center.trigger(job_id, force=force, cascade=cascade)
    except KeyError:
        raise HTTPException(status_code=404, detail="任务不存在")
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.get("/jobs/graph")
def monitor_job_graph():
    """任务依赖图（节点 / 边 / 拓扑序）。"""
    from app.services import job_center

    return job_center.dependency_graph()


@router.get("/jobs/grid")
def monitor_job_grid(days: int = 7):
    """任务 × 最近 N 天运行矩阵（落盘历史，容器重启不丢）。"""
    from app.services import job_center

    return job_center.grid(days=days)
