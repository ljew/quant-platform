"""统一批处理任务中心。

背景：平台有 9 个 daemon 调度器 + 编排器 + 自动研究 + 看门狗，各自维护一套
`_status` 字典和触发入口，状态分散在内存里、触发方式各不相同 —— 页面上根本
没有一个地方能看到「有哪些定时任务、上次跑得怎么样、现在能不能重跑」。

本模块做三件事：
1. 注册表 JOBS：统一定义每个任务的 id / 中文名 / 分组 / 调度周期 / 状态读取 / 触发函数；
2. list_jobs()：聚合所有调度器的状态，归一成统一字段（含运行中判定）；
3. trigger()：后台线程触发单个任务，单实例互斥，运行记录落盘（重启不丢）。

设计约束：
- 状态读取必须容错：任一调度器 import/读取失败只影响该任务，不能让整页 500。
- 触发不自己实现超时：各调度器内部已有子进程隔离 + 硬超时（ETL/验证/编排），
  这里再包一层线程只是为了让 HTTP 立即返回，不是重复造轮子。
- 运行历史写 JSON 文件而非 SQLite：任务中心只读状态 + 自己写的触发记录，
  不跟主写库抢锁（SQLite 写锁竞态踩过太多次）。
"""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from app.config import DATA_DIR

_LOG_DIR = Path(os.getenv("QUANT_DATA_DIR") or ("/data" if Path("/data").is_dir() else str(DATA_DIR))) / "job_center"
_LOG_FILE = _LOG_DIR / "runs.json"
_LOG_MAX = 300

_LOCK = threading.RLock()
_RUNNING: set[str] = set()
_STATUS_CACHE: dict[str, Any] = {"at": 0.0, "data": None}
_STATUS_TTL = 5.0


# ---------------------------------------------------------------- 运行历史
def _load_runs() -> list[dict]:
    try:
        if _LOG_FILE.exists():
            data = json.loads(_LOG_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
    except Exception:  # noqa: BLE001
        pass
    return []


def _write_runs(runs: list[dict]) -> None:
    """原子写：先写 tmp 再 rename，避免半截 JSON 让整页打不开。"""
    try:
        _LOG_DIR.mkdir(parents=True, exist_ok=True)
        tmp = _LOG_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(runs[:_LOG_MAX], ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, _LOG_FILE)
    except Exception:  # noqa: BLE001
        pass  # 历史写失败不能影响任务触发本身


def _record(rec: dict) -> None:
    """按 run_id 更新或插入一条记录。"""
    with _LOCK:
        runs = _load_runs()
        for i, old in enumerate(runs):
            if old.get("run_id") == rec["run_id"]:
                runs[i] = rec
                break
        else:
            runs.insert(0, rec)
        _write_runs(runs)


# ---------------------------------------------------------------- 状态归一
def _iso(ts: Any) -> str | None:
    if ts is None or ts == "" or ts is False:
        return None
    s = str(ts)
    return s[:19].replace("T", " ")


def _age_hours(ts: Any) -> float | None:
    s = _iso(ts)
    if not s:
        return None
    # 纯日期（trade_date / ann_date 这类业务日期列）按当天 00:00 算。
    # 2026-12-07：落盘兜底取的是 max(trade_date)，不带时分秒，原先直接解析失败
    # → 6 个任务明明有数据却整页 IDLE。
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return (datetime.now() - datetime.strptime(s[:19], fmt)).total_seconds() / 3600
        except ValueError:
            continue
    return None


def _fresh_by_trading_day(ts: Any) -> bool:
    """按交易日判「是否算新鲜」。

    🔴 原判据是固定 26 小时：周五跑完的任务在周一必然超期 → 跨周末全线误报 WARN；
    周更/月更任务（auto_review / membership）更是永远 WARN。改为与「行情新鲜度」
    同口径（复用 selfcheck._expected_data_date，19:00 前算上一个交易日）。
    """
    age = _age_hours(ts)
    if age is None:
        return False
    try:
        from app.services.selfcheck import _expected_data_date

        exp = _expected_data_date()
    except Exception:  # noqa: BLE001
        exp = None
    if exp is None:
        return age <= 26  # 算不出预期交易日时退回旧阈值
    try:
        d = datetime.strptime(str(ts)[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S").date()
    except Exception:  # noqa: BLE001
        # 纯日期（落盘兜底取的 trade_date）没有时分秒，按当天算，别退回去判 26 小时
        try:
            d = datetime.strptime(str(ts)[:10], "%Y-%m-%d").date()
        except Exception:  # noqa: BLE001
            return age <= 26
    return d >= exp


def _judge(last: Any, last_ok: Any, error: Any, enabled: bool | None, running: bool,
           stale_hours: float | None = None, never_stale: bool = False) -> str:
    if running:
        return "RUNNING"
    if enabled is False:
        return "DISABLED"
    if error:
        return "FAIL"
    ts = last_ok or last
    age = _age_hours(ts)
    if age is None:
        return "IDLE"
    # never_stale：只要成功过就算 OK，不看新鲜度。用于「上游没新数据就不跑」的
    # 派生环节 —— 不跑是设计，不是故障（基金穿透/风格/FOF 校验都属于这一类）。
    if never_stale:
        return "OK"
    # stale_hours 显式给定的任务（周更/月更/高频/不规则）按小时判；其余按交易日判。
    if stale_hours is not None:
        return "OK" if age <= stale_hours else "WARN"
    return "OK" if _fresh_by_trading_day(ts) else "WARN"


def _pick(st: dict, *keys: str) -> Any:
    for k in keys:
        if st.get(k) not in (None, ""):
            return st[k]
    return None


# 🔴 成功状态字面量全库不统一：fund_scheduler 写小写 'ok'、pipeline_runs / research_runs
# 写 'SUCCESS'、auto_research 写 'SUCCESS'/'SKIPPED'、部分遗留代码写 'OK'。
# 早期这里硬判 == "OK"，导致基金 13 个任务与自动研究任务 last_ok 恒空 → 永远 WARN。
_OK_STATUS = {"ok", "success"}


def _is_ok(status: Any) -> bool:
    return str(status or "").strip().lower() in _OK_STATUS


@dataclass
class JobDef:
    id: str
    name: str
    group: str
    schedule: str
    desc: str
    status_fn: Callable[[], dict]
    trigger_fn: Callable[[], Any] | None = None
    timeout_hint: str = ""
    tags: list[str] = field(default_factory=list)
    # 依赖声明：depends 全部就绪 + depends_any 至少一个就绪；dep_mode 决定「就绪」口径
    # day   = 上游今天有成功记录（日级任务，默认）
    # fresh = 上游最近成功晚于本任务最近成功（数据驱动，基金派生链路）
    # any   = 上游只要曾成功过（弱依赖，如简报→日报）
    depends: list[str] = field(default_factory=list)
    depends_any: list[str] = field(default_factory=list)
    dep_mode: str = "day"
    # 状态新鲜度阈值（小时）。None = 按交易日判定（交易日任务默认，跨周末不误报）；
    # 周更/月更/高频/不规则周期任务显式给值，否则会被交易日口径误判为 WARN。
    stale_hours: float | None = None
    # 派生环节专用：上游没新成功就不重算（数据驱动调度），不跑是设计不是故障。
    # 2026-12-07 之前基金 13 个环节里有 8 个天天 WARN，全是这个原因 —— 页面一片黄，
    # 真出事时反而没人看。
    never_stale: bool = False


# ---------------------------------------------------------------- 任务注册表
def _data_status() -> dict:
    from app.core.data_scheduler import get_status

    st = get_status()
    # 二期第六批：兼容模式下旧 data_scheduler 循环已停（迁移到新中心），状态由落盘
    # 记录（pipeline_runs / research_runs，见 _disk_last）兜底；enabled 不置 False 免得显示「停用」。
    compat = os.getenv("QUANT_DUCKDB_COMPAT") == "1"
    return {
        "last": st.get("last_run_at"), "last_ok": st.get("last_success"),
        "error": st.get("last_error"), "enabled": True if compat else st.get("enabled"),
        "total": st.get("runs_total"), "schedule": st.get("next_run"),
        "extra": {"catch_up": st.get("catch_up"), "run_at": st.get("run_hour"),
                  "owner": "新数据中心 daily_legacy_fallback 19:00" if compat else "data_scheduler"},
    }


def _verify_status() -> dict:
    from app.core.data_scheduler import get_status

    v = (get_status().get("verify") or {})
    compat = os.getenv("QUANT_DUCKDB_COMPAT") == "1"
    return {
        "last": v.get("last_run_at"), "last_ok": v.get("last_ok_at") or v.get("last_success"),
        "error": v.get("last_error"), "enabled": True if compat else v.get("enabled"),
        "total": v.get("runs_total"), "schedule": f"交易日 {v.get('run_hour', '20:05')}",
        "extra": {"strategies": v.get("strategies"),
                  "owner": "新数据中心 daily_strategy_verify 20:05" if compat else "data_scheduler"},
    }


def _plain_status(module: str, **kw: Any) -> Callable[[], dict]:
    """通用状态读取：从 <module>.get_status() 取标准字段。

    compat_owner：二期第十批 —— 兼容模式下这些旧调度线程已停用（职责归新中心 job），
    状态仍按磁盘兜底展示，但 enabled 不置 False、extra.owner 标明新中心接管方，
    避免任务中心整片显示「停用」。
    """
    compat_owner = kw.get("compat_owner")

    def _get() -> dict:
        import importlib

        st = importlib.import_module(module).get_status()
        extra = {k: st[k] for k in kw.get("extra_keys", ()) if k in st}
        enabled = st.get("enabled")
        if compat_owner and os.getenv("QUANT_DUCKDB_COMPAT") == "1":
            enabled = True
            extra["owner"] = compat_owner
        return {
            "last": _pick(st, "last_run_at", "last_update", "last_sample", "last_check"),
            "last_ok": _pick(st, "last_success"),
            "error": _pick(st, "last_error"),
            "enabled": enabled,
            "total": _pick(st, "runs_total", "samples_total"),
            "schedule": kw.get("schedule") or _pick(st, "next_slot", "next_run", "run_at"),
            "extra": extra,
        }
    return _get


def _fund_status(key: str) -> Callable[[], dict]:
    def _get() -> dict:
        from app.core.fund_scheduler import get_status

        stages = (get_status().get("stages") or [])
        st = next((s for s in stages if s.get("key") == key), {})
        return {
            "last": _pick(st, "today_started", "last_run_at"),
            "last_ok": st.get("last_ok_at") or (st.get("today_started") if _is_ok(st.get("today_status")) else None),
            "error": _pick(st, "today_error", "last_error"),
            "enabled": st.get("enabled", True),
            "total": st.get("total_runs"),
            "schedule": st.get("run_at"),
            "extra": {"today_status": st.get("today_status"), "depends": st.get("depends"),
                      "duration": st.get("today_duration"), "kind": st.get("kind")},
        }
    return _get


def _fund_trigger(key: str) -> Callable[[], Any]:
    def _run() -> Any:
        from app.core.fund_scheduler import run_stage

        return run_stage(key, force=True, trigger="manual")
    return _run


def _orchestrator_status() -> dict:
    from app.services import orchestrator

    st = orchestrator.scheduler_state()
    extra = {k: st[k] for k in ("running", "last_status", "last_run_date") if k in st}
    if st.get("owner"):
        extra["owner"] = st["owner"]
    return {
        "last": _pick(st, "last_run_at", "last_run"),
        "last_ok": st.get("last_success"),
        "error": st.get("last_error"),
        "enabled": True,
        "total": st.get("runs_total"),
        "schedule": "交易日 17:30",
        "extra": extra,
    }


def _orchestrator_trigger() -> int:
    from app.database import SessionLocal
    from app.services import orchestrator

    with SessionLocal() as db:
        return orchestrator.start_run(db, trigger="manual")


def _auto_status(job: str) -> Callable[[], dict]:
    def _get() -> dict:
        from app.services import auto_research

        st = auto_research.scheduler_state()
        cfg = st.get("config") or {}
        from app.database import SessionLocal
        from app.models import AutoResearchRun

        last = None
        try:
            with SessionLocal() as db:
                r = db.query(AutoResearchRun).filter(AutoResearchRun.job == job).order_by(
                    AutoResearchRun.id.desc()).first()
                if r:
                    last = {"last": r.started_at, "last_ok": r.finished_at if _is_ok(r.status) else None,
                            "error": r.error, "total": None}
        except Exception:  # noqa: BLE001
            last = {}
        extra: dict = {}
        if os.getenv("QUANT_DUCKDB_COMPAT") == "1":
            extra["owner"] = "容器 legacy_biz_daemon（新中心 daily_biz_daemon 守护）"
        return {
            "last": last.get("last") if last else None,
            "last_ok": last.get("last_ok") if last else None,
            "error": st.get("last_error") if job == "mining" else None,
            "enabled": _mining_enabled(cfg) if job == "mining" else cfg.get(f"{job}_enabled"),
            "total": None,
            "schedule": st.get(f"{job}_next"),
            "extra": extra,
        }
    return _get


def _mining_enabled(cfg: dict) -> bool | None:
    """GP 挖矿的开关真相在 factor_gp.GP_ENABLED，不在 auto_research 的配置里。

    2026-10-08 起 GP 被熔断（M2-1：无样本外验证 + 输出退化 + 污染因子注册表），
    调度器每天直接跳过、连运行记录都不建。任务中心只看配置会显示 WARN
    「一个多月没跑」，把「故意停的」和「停了没人管」混为一谈。
    """
    try:
        from app.services.factor_gp import GP_ENABLED

        return bool(GP_ENABLED)
    except Exception:  # noqa: BLE001
        return cfg.get("mining_enabled")


def _auto_trigger(job: str) -> Callable[[], int]:
    def _run() -> int:
        from app.services import auto_research

        return (auto_research.run_mining if job == "mining" else auto_research.run_review)(trigger="manual")
    return _run


def _digest_status() -> dict:
    st = _plain_status("app.core.hot_brief_scheduler", schedule="交易日 21:45",
                       extra_keys=("next_slot", "done_today"),
                       compat_owner="容器 legacy_biz_daemon（新中心 daily_biz_daemon 守护）")()
    return st


def _watchdog_status() -> dict:
    from app.services import watchdog

    st = watchdog.status()
    extra = {"last_status": st.get("last_status"), "last_heal": st.get("last_heal")}
    if os.getenv("QUANT_DUCKDB_COMPAT") == "1":
        extra["owner"] = "容器 legacy_biz_daemon（新中心 daily_biz_daemon 守护）"
    return {
        "last": st.get("last_check"), "last_ok": st.get("last_check"),
        "error": st.get("last_error"), "enabled": True,
        "total": st.get("runs"), "schedule": "每 600 秒",
        "extra": extra,
    }


def _fund_stage_defs() -> list[JobDef]:
    from app.core.fund_scheduler import STAGES

    # 判定口径按「谁决定它跑」分四类，不是一刀切：
    #   every_day            → 周末也跑（nowcast/style_nowcast），30 小时不更新就是故障
    #   on=disclosure        → 监管披露日历驱动，季报间隔最长 5 个月，45 天内不更新才异常
    #   交易日日更（含上游）  → 净值这类「交易日才有新数据」的环节，按交易日口径判，
    #                          否则周五跑完、周一白天必然 WARN（跨周末误报）
    #   其余 derived         → 只在上游有新成功时重算（dep_mode=fresh），不跑是设计
    trading_day: set[str] = {s["key"] for s in STAGES
                             if not s.get("every_day") and s["kind"] == "collect"
                             and s.get("on") != "disclosure"}
    changed = True
    while changed:
        changed = False
        for s in STAGES:
            if s.get("every_day") or s["key"] in trading_day:
                continue
            if any(d in trading_day for d in (s.get("depends") or [])):
                trading_day.add(s["key"])
                changed = True

    out = []
    for s in STAGES:
        if s.get("every_day"):
            stale_hours, never_stale = 30.0, False
        elif s["key"] in trading_day:
            stale_hours, never_stale = None, False
        elif s.get("on") == "disclosure":
            stale_hours, never_stale = 1080.0, False
        else:
            stale_hours, never_stale = None, True
        out.append(JobDef(
            id=f"fund_{s['key']}", name=s["label"], group="基金链路",
            schedule=f"{s['hour']:02d}:{s['minute']:02d}",
            desc=f"{s.get('desc') or ('采集' if s['kind'] == 'collect' else '派生')} · 超时 {s['timeout']}s",
            status_fn=_fund_status(s["key"]), trigger_fn=_fund_trigger(s["key"]),
            tags=[s["kind"]] + list(s.get("depends") or []),
            # 基金链路是仓库里唯一已有显式 depends 的调度器，这里直接复用，不另造一份
            depends=[f"fund_{d}" for d in (s.get("depends") or [])],
            dep_mode="fresh",
            stale_hours=stale_hours, never_stale=never_stale,
        ))
    return out


# 跨任务依赖声明，集中定义。口径与调度器内部真实前置一致：
# - 策略验证看当天 pipeline/research 已成功（data_scheduler._pipeline_ok_today）
# - 19:00 ETL 与 17:30 编排互为替代路径，故用 depends_any
# - 估值/财报/资讯采集/行情快照各自独立，不强行连边
_DEPS: dict[str, tuple[list[str], list[str], str]] = {
    "etl_daily": ([], [], "day"),
    "orchestrator": ([], [], "day"),
    "strategy_verify": ([], ["etl_daily", "orchestrator"], "day"),
    "valuation": ([], [], "day"),
    "membership": (["etl_daily"], [], "day"),
    "financials": ([], [], "day"),
    "db_backup": (["etl_daily"], [], "day"),
    "hot_brief": ([], [], "day"),
    "brief_digest": (["hot_brief"], [], "day"),
    "news_feed": ([], [], "day"),
    "foreign_news": ([], [], "day"),
    "quote_snapshot": ([], [], "day"),
    "nsi_signal": ([], [], "day"),
    "etf_sample": ([], [], "day"),
    "etf_daily": (["etf_sample"], [], "any"),
    "etf_share": ([], [], "day"),
    "wechat_collect": ([], [], "day"),
    "auto_mining": ([], ["etl_daily", "orchestrator"], "day"),
    "auto_review": ([], ["etl_daily", "orchestrator"], "day"),
    "watchdog": ([], [], "day"),
}


def _apply_deps(jobs: dict[str, JobDef]) -> None:
    for jid, (deps, any_of, mode) in _DEPS.items():
        job = jobs.get(jid)
        if job is None:
            continue
        job.depends, job.depends_any, job.dep_mode = list(deps), list(any_of), mode


def _build_jobs() -> dict[str, JobDef]:
    jobs: list[JobDef] = [
        JobDef("etl_daily", "行情与因子 ETL", "数据管道", "交易日 19:00",
               "16 步数据管道：采集→清洗→打分→因子→SQLite/DuckDB",
               _data_status, lambda: __import__("app.core.data_scheduler", fromlist=["_run_update"])._run_update(),
               "子进程 + 3600s 硬超时", ["核心"]),
        JobDef("orchestrator", "研究编排（8 步 DAG）", "数据管道", "交易日 17:30",
               "data→quality→research→signal→backtest→attribution→risk→publish",
               _orchestrator_status, _orchestrator_trigger, "后台线程，含 300s 闸门", ["核心"]),
        JobDef("strategy_verify", "策略验证", "数据管道", "交易日 20:05",
               "按 QUANT_VERIFY_STRATEGIES 跑样本外验证并落报告",
               _verify_status,
               lambda: __import__("app.core.data_scheduler", fromlist=["_run_verify", "_VERIFY_STRATEGIES"])._run_verify(
                   __import__("app.core.data_scheduler", fromlist=["_VERIFY_STRATEGIES"])._VERIFY_STRATEGIES),
               "子进程 + 内存上限", []),
        JobDef("valuation", "全市场估值快照", "数据管道", "19:30 后补齐",
               "stock_valuation_daily + market_valuation_daily，幂等",
               _plain_status("app.core.data_scheduler", schedule="19:30 后补齐",
                             compat_owner="新中心 daily_market / daily_sync_legacy（17:15/17:22）"),
               lambda: __import__("app.core.data_scheduler", fromlist=["_refresh_valuation_if_due"])._refresh_valuation_if_due(
                   datetime.now()), "已最新则跳过", []),
        JobDef("membership", "指数成分月度快照", "数据管道", "每月首个交易日",
               "PIT 选股池成分更新，同步 DuckDB",
               _plain_status("app.core.data_scheduler", schedule="每月首个交易日",
                             compat_owner="新中心 daily_index_membership（17:20 月度）"),
               lambda: __import__("app.core.data_scheduler", fromlist=["_refresh_membership_if_due"])._refresh_membership_if_due(
                   datetime.now()), "已最新则跳过", [], stale_hours=840),
        JobDef("financials", "财报三表增量", "数据管道", "按披露截止日",
               "financials_raw 按报告期增量 + 45 天晚披露重拉窗口",
               _plain_status("app.core.data_scheduler", schedule="按披露截止日",
                             compat_owner="新中心 daily_financials（16:50）"),
               lambda: __import__("app.core.data_scheduler", fromlist=["_refresh_financials_if_due"])._refresh_financials_if_due(
                   datetime.now()), "已最新则跳过", [], never_stale=True),
        JobDef("db_backup", "数据库热备份", "数据管道", "ETL 成功后",
               "VACUUM INTO 热备（含 WAL），失败不影响 ETL 成功判定",
               _plain_status("app.core.data_scheduler", schedule="ETL 成功后",
                             compat_owner="新中心 daily_legacy_fallback（19:00 成功后备份）"),
               lambda: __import__("app.core.data_scheduler", fromlist=["_backup_async"])._backup_async(
                   str(Path(__file__).resolve().parents[1])), "异步 ~40s", []),
        JobDef("hot_brief", "热点简报", "资讯采集", "交易日 8 轮",
               "财联社+境外+DeepSeek+媒体腿，编号 F/O/S/M",
               _plain_status("app.core.hot_brief_scheduler", extra_keys=("next_slot", "done_today"),
                             compat_owner="容器 legacy_biz_daemon（新中心 daily_biz_daemon 守护）"),
               lambda: __import__("app.core.hot_brief_scheduler", fromlist=["_run_once"])._run_once(minutes=60), "", []),
        JobDef("brief_digest", "投研日报", "资讯采集", "21:45",
               "v4-pro 推理模型汇总当日要点，约 100 秒",
               _digest_status,
               lambda: __import__("app.core.hot_brief_scheduler", fromlist=["_run_digest"])._run_digest(),
               "重试 2 次后降级 flash", []),
        JobDef("news_feed", "资讯采集", "资讯采集", "每 10 分钟",
               "财联社/东财/新浪快讯 + 每小时慢腿 + 股吧退避",
               _plain_status("app.core.news_feed_scheduler", schedule="每 10 分钟",
                             extra_keys=("guba_next_min", "guba_fail"),
                             compat_owner="容器 legacy_biz_daemon（新中心 daily_biz_daemon 守护）"),
               lambda: __import__("app.core.news_feed_scheduler", fromlist=["_run_once"])._run_once(
                   with_slow=True, with_guba=True), "", [], stale_hours=2),
        JobDef("foreign_news", "境外资讯", "资讯采集", "每日 4 时点",
               "境外源采集 + 摘要入库（简报 O 腿）",
               _plain_status("app.core.foreign_news_scheduler", extra_keys=("next_slot", "done_today"),
                             compat_owner="容器 legacy_biz_daemon（新中心 daily_biz_daemon 守护）"),
               lambda: __import__("app.core.foreign_news_scheduler", fromlist=["_run_once"])._run_once(), "", []),
        JobDef("quote_snapshot", "收盘行情快照", "行情与资金", "18:30 / 19:30",
               "全市场涨跌家数/ETF 申赎/龙虎榜 → 日报素材",
               _plain_status("app.core.quote_scheduler", schedule="18:30 / 19:30",
                             extra_keys=("snapshot",),
                             compat_owner="新中心 daily_quote_snapshot（18:30/19:30）"),
               lambda: __import__("app.core.quote_scheduler", fromlist=["_try_refresh"])._try_refresh(), "", []),
        JobDef("nsi_signal", "国证 A 指信号", "行情与资金", "08:30 每日",
               "nsi_daily.py 子进程，生成信号与仓位",
               _plain_status("app.core.nsi_scheduler", schedule="08:30",
                             extra_keys=("slots", "done_today"),
                             compat_owner="新中心 daily_nsi_signal（08:30）"),
               lambda: __import__("app.core.nsi_scheduler", fromlist=["run_now"]).run_now(), "", []),
        JobDef("etf_sample", "ETF 盘中采样", "行情与资金", "交易日盘中",
               "20 只 ETF 分钟线采样（看板实时）",
               _plain_status("app.core.etf_flow_scheduler", schedule="交易日盘中",
                             extra_keys=("last_sample_points", "done_today"),
                             compat_owner="容器 legacy_etf_daemon（新中心 daily_etf_daemon 守护）"),
               lambda: __import__("app.core.etf_flow_scheduler", fromlist=["_sample"])._sample(), "", []),
        JobDef("etf_daily", "ETF 日级更新", "行情与资金", "19:50 / 20:50",
               "ETF 分钟线补齐 + 资金流重算",
               _plain_status("app.core.etf_flow_scheduler", schedule="19:50 / 20:50",
                             compat_owner="新中心 daily_etf_flow（19:50/20:50）"),
               lambda: __import__("app.core.etf_flow_scheduler", fromlist=["_refresh"])._refresh(), "", []),
        JobDef("etf_share", "全市场 ETF 份额", "行情与资金", "08:40 / 09:40（T+1）",
               "tushare fund_share 全市场份额 + 申赎重算，日报素材",
               _plain_status("app.core.etf_flow_scheduler", schedule="08:40 / 09:40（T+1）",
                             compat_owner="新中心 daily_etf_share（08:40/09:40）"),
               lambda: __import__("app.core.etf_flow_scheduler", fromlist=["_refresh_share"])._refresh_share(), "", []),
        JobDef("wechat_collect", "公众号采集", "资讯采集", "08:20 / 20:40",
               "微信读书官方接口拉正文，reviewId 幂等",
               _plain_status("app.core.wechat_scheduler", extra_keys=("slots", "done_today", "retry_today"),
                             compat_owner="容器 legacy_biz_daemon（新中心 daily_biz_daemon 守护）"),
               lambda: __import__("app.core.wechat_scheduler", fromlist=["run_now"]).run_now(),
               "子进程 5400s 上限", []),
        JobDef("auto_mining", "GP 因子挖矿", "策略研究", "交易日可配置",
               "遗传规划自动挖因子，产出研究卡",
               _auto_status("mining"), _auto_trigger("mining"), "后台线程", []),
        JobDef("auto_review", "策略复盘", "策略研究", "每周可配置",
               "周度策略表现复盘与邮件",
               _auto_status("review"), _auto_trigger("review"), "后台线程", [], stale_hours=192),
        JobDef("watchdog", "看门狗体检", "系统守护", "每 600 秒",
               "六层健康体检 + 邮件告警（6h 冷却）+ 17:35 补跑",
               _watchdog_status,
               lambda: __import__("app.services.watchdog", fromlist=["check_once"]).check_once(send_mail=False),
               "手动触发不发邮件", [], stale_hours=2),
    ]
    jobs.extend(_fund_stage_defs())
    out = {j.id: j for j in jobs}
    _apply_deps(out)
    return out


JOBS: dict[str, JobDef] = {}
try:
    JOBS = _build_jobs()
except Exception:  # noqa: BLE001 — 容器冷启动模块可能还没就绪，接口层再惰性重建
    JOBS = {}


def _ensure_jobs() -> dict[str, JobDef]:
    global JOBS
    if not JOBS:
        JOBS = _build_jobs()
    return JOBS


# ---------------------------------------------------------------- 对外接口
GROUPS = ["数据管道", "资讯采集", "行情与资金", "基金链路", "策略研究", "系统守护"]


def _utc_to_local(ts: Any) -> str | None:
    """pipeline_runs 存的是 naive UTC（历史事实，#2468=09:30Z 对应 17:30 本地）。

    任务中心跟其他调度器（本地时间）混在一起展示/判依赖，必须先统一到同一时区。
    """
    if not ts:
        return None
    try:
        return (datetime.fromisoformat(str(ts)[:19]) + timedelta(hours=8)).isoformat(timespec="seconds")
    except Exception:  # noqa: BLE001
        return _norm_ts(ts) or None


# 2026-12-07：原先只有 etl/orchestrator/hot_brief 三个任务有落盘兜底，其余任务容器
# 一重启就是 IDLE（页面看着像「从没跑过」）。这里按各任务真正写库的表补齐。
# 口径：取业务日期列（trade_date / ann_date / fetched_at），不是插入时间 ——
# updated_at 在 stock_valuation_daily 里是 UTC，直接当本地时间会差 8 小时。
_DISK_QUERIES: dict[str, str] = {
    "valuation": "select max(trade_date) from stock_valuation_daily",
    "membership": "select max(trade_date) from index_membership",
    "financials": "select max(ann_date) from financials_raw",
    "quote_snapshot": "select max(trade_date) from quote_snapshot",
    "foreign_news": "select max(fetched_at) from news_feed where source like 'fn_%'",
    # 容器重启后内存清空，这两个也靠库表说话（部署后曾整页 IDLE）
    "brief_digest": "select max(day) from brief_digest where error is null or error=''",
    "news_feed": "select max(fetched_at) from news_feed",
    # ETF 三兄弟（2026-12-07 补）：容器一重启就 IDLE，页面看着像「从没跑过」，
    # 实际库里天天有数据。etf_sample 是盘中采样，取采样时间；另两个取交易日。
    "etf_sample": "select max(sample_time) from etf_quote_intraday",
    "etf_daily": "select max(trade_date) from etf_flow_daily",
    "etf_share": "select max(trade_date) from etf_share_daily",
}


def _disk_last(job_id: str) -> dict:
    """内存状态被容器重启清空时，从落盘记录兜底「最后一次运行」。

    各调度器 last_run_at 全在内存（历史踩坑：重启后 9 个里 8 个 None），
    任务中心如果只读内存，部署后页面全是 IDLE —— 等于又「看不到」。
    这里按任务已有的持久化来源回填：库表 / state 文件 / 报告文件 mtime。
    """
    out: dict = {}
    try:
        from app.config import DUCKDB_PATH

        db_path = DUCKDB_PATH.parent / "quant_dev.db"  # 迁移铁律：两库同目录
    except Exception:  # noqa: BLE001
        db_path = None
    if db_path and db_path.exists():
        import sqlite3

        try:
            con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
            try:
                if job_id == "etl_daily":
                    r = con.execute("select started_at, finished_at, status, error from pipeline_runs "
                                    "order by id desc limit 1").fetchone()
                    if r:
                        # pipeline_runs 是 UTC，research_runs / hot_brief 是本地时间 —— 只转这一处。
                        out = {"last": _utc_to_local(r[0]),
                               "last_ok": _utc_to_local(r[1]) if r[2] == "SUCCESS" else None,
                               "error": r[3] if r[2] != "SUCCESS" else None, "total": None}
                elif job_id == "orchestrator":
                    r = con.execute("select started_at, finished_at, status, error from research_runs "
                                    "order by id desc limit 1").fetchone()
                    if r:
                        out = {"last": r[0], "last_ok": r[1] if r[2] == "SUCCESS" else None,
                               "error": r[3] if r[2] != "SUCCESS" else None, "total": None}
                elif job_id == "hot_brief":
                    # 简报调度器的 last_run_at 在内存里，重启即丢；但 done_today 从库里恢复，
                    # 所以页面会显示「IDLE 但今天跑了 5 轮」。用库表时间兜底，日报依赖才不会误判。
                    r = con.execute("select max(created_at) from hot_brief").fetchone()
                    if r and r[0]:
                        out = {"last": r[0], "last_ok": r[0], "error": None, "total": None}
                else:
                    # 2026-12-07：以下 6 个任务原先没有落盘兜底，容器一重启就整页 IDLE，
                    # 看着像「从没跑过」。实际它们都有库表/文件痕迹，只是没人在这里读。
                    q = _DISK_QUERIES.get(job_id)
                    if q:
                        r = con.execute(q).fetchone()
                        if r and r[0]:
                            ts = str(r[0])
                            out = {"last": ts, "last_ok": ts, "error": None, "total": None}
            finally:
                con.close()
        except Exception:  # noqa: BLE001
            pass

    # 落盘 state / 报告文件：取 mtime 作为「最后运行」的下界
    candidates: list[str] = []
    if job_id == "watchdog":
        candidates = [str(Path(os.getenv("QUANT_DATA_DIR") or "/data") / "state" / "watchdog.json")]
    elif job_id == "wechat_collect":
        candidates = [str(Path(os.getenv("QUANT_DATA_DIR") or "/data") / "wechat" / "state" / "collect_last.json")]
    elif job_id == "strategy_verify":
        candidates = [str(Path(os.getenv("QUANT_DATA_DIR") or "/data") / "reports" / "strategy_verify_jk001.json")]
    elif job_id == "db_backup":
        # 备份没有库表，靠产物文件说话：取 data/backups 下最新一个的 mtime
        try:
            bdir = Path(os.getenv("QUANT_DATA_DIR") or "/data") / "backups"
            files = sorted(bdir.glob("quant_dev_*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
            if files:
                out.setdefault("last", datetime.fromtimestamp(files[0].stat().st_mtime).isoformat(timespec="seconds"))
                out.setdefault("last_ok", out.get("last"))
        except Exception:  # noqa: BLE001
            pass
    elif job_id == "nsi_signal":
        # 二期第十批：旧 nsi 调度线程停用后内存状态为空，信号文件 mtime 即最后刷新时间
        candidates = [str(Path(os.getenv("QUANT_DATA_DIR") or "/data") / "research" / "nsi_signal.csv")]
    for fp in candidates:
        try:
            p = Path(fp)
            if p.exists():
                out.setdefault("last", datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds"))
        except Exception:  # noqa: BLE001
            pass
    return out


def list_jobs(force: bool = False) -> dict:
    """聚合全部任务状态。单任务读取失败降级为 UNKNOWN，不影响整页。"""
    jobs = _ensure_jobs()
    now = time.time()
    with _LOCK:
        if not force and _STATUS_CACHE["data"] and now - _STATUS_CACHE["at"] < _STATUS_TTL:
            return _STATUS_CACHE["data"]

    items = []
    for jid, job in jobs.items():
        st: dict = {}
        try:
            st = job.status_fn() or {}
        except Exception as exc:  # noqa: BLE001
            st = {"error": f"状态读取失败：{str(exc)[:100]}"}
        # 内存为空（容器刚重启）时用落盘记录兜底，避免整页假 IDLE
        if not st.get("last") and not st.get("last_ok"):
            for k, v in _disk_last(jid).items():
                if v is not None and not st.get(k):
                    st[k] = v  # 注意：不能用 setdefault —— st 里已有 None 键时它不会覆盖
        running_in_center = jid in _RUNNING or bool((st.get("extra") or {}).get("running"))
        last, last_ok = _iso(st.get("last")), _iso(st.get("last_ok"))
        err = st.get("error")
        status = _judge(st.get("last"), st.get("last_ok"), err, st.get("enabled"),
                        running_in_center, job.stale_hours, job.never_stale)
        if "读取失败" in str(err):
            status = "WARN"
        items.append({
            "id": jid, "name": job.name, "group": job.group, "schedule": job.schedule,
            "desc": job.desc, "status": status,
            "enabled": st.get("enabled"), "last_run": last, "last_ok": last_ok,
            "last_error": str(err)[:500] if err else None,
            "next_run": st.get("schedule"), "runs_total": st.get("total"),
            "triggerable": job.trigger_fn is not None, "timeout": job.timeout_hint,
            "tags": job.tags, "extra": st.get("extra") or {},
        })

    order = {g: i for i, g in enumerate(GROUPS)}
    items.sort(key=lambda x: (order.get(x["group"], 99), x["name"]))
    counts: dict[str, int] = {}
    for it in items:
        counts[it["status"]] = counts.get(it["status"], 0) + 1
    data = {
        "jobs": items, "groups": GROUPS, "counts": counts,
        "running_ids": sorted(_RUNNING), "log_path": str(_LOG_FILE),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "note": "状态来自各调度器内存快照（容器重启会清空）；手动运行记录落盘，重启后仍可查。重跑默认校验依赖，可强制忽略或带上游一起重跑。",
    }
    # 依赖状态随快照一并返回，前端不必对每个任务再发一次请求
    center_ok = _center_last_ok()
    graph = dependency_graph()
    graph_nodes = {n["id"]: n for n in graph["nodes"]}
    for it in items:
        chk = check_deps(it["id"], snapshot=data, center_ok=center_ok)
        it["deps"] = chk
        node = graph_nodes.get(it["id"], {})
        it["depends"] = node.get("depends", [])
        it["depends_any"] = node.get("depends_any", [])
        it["dep_mode"] = node.get("mode", "day")
    data["edges"] = graph["edges"]
    data["topological_order"] = graph["topological_order"]
    with _LOCK:
        _STATUS_CACHE["data"] = data
        _STATUS_CACHE["at"] = now
    return data


def _norm_ts(value: Any) -> str:
    return str(value or "")[:19].replace("T", " ")


def _center_last_ok() -> dict[str, str]:
    """任务中心自己触发成功的时间（幂等跳过也算）。

    各调度器的 last_run_at 不会因手动触发而更新，级联时下游若只读调度器快照
    会误判上游从未成功。这里从落盘历史回填，重启后同样有效。
    """
    out: dict[str, str] = {}
    for r in _load_runs():
        if r.get("status") in ("OK", "SKIPPED") and r.get("finished_at"):
            jid, ts = r["job"], _norm_ts(r["finished_at"])
            if jid not in out or ts > out[jid]:
                out[jid] = ts
    return out


def check_deps(job_id: str, snapshot: dict | None = None,
               center_ok: dict[str, str] | None = None) -> dict:
    """检查某任务的依赖是否就绪。不抛异常，返回结构化原因给前端展示。"""
    jobs = _ensure_jobs()
    job = jobs.get(job_id)
    if not job:
        raise KeyError(job_id)
    snap = snapshot if snapshot is not None else list_jobs(force=True)
    by_id = {it["id"]: it for it in snap.get("jobs", [])}
    center_ok = _center_last_ok() if center_ok is None else center_ok
    self_ok = _norm_ts(by_id.get(job_id, {}).get("last_ok") or center_ok.get(job_id))
    today = datetime.now().strftime("%Y-%m-%d")

    def _check(dep_id: str) -> dict:
        item = by_id.get(dep_id)
        name = item.get("name", dep_id) if item else dep_id
        base = {"id": dep_id, "name": name, "mode": job.dep_mode}
        if not item:
            return {**base, "ok": False, "reason": "依赖任务不存在"}
        if item.get("status") == "RUNNING" or dep_id in _RUNNING:
            return {**base, "ok": False, "reason": "上游正在运行"}
        # 多个调度器只写 last_sample/last_run_at，没有 last_success 字段；
        # 状态为 OK 时把 last_run 视作成功时间，避免误判「从未成功」。
        # 两个来源都是「成功时间」，取较新的：center_ok 是任务中心历史（可能停留在
        # 上一次手动触发），item 是调度器/落盘兜底的今日状态。旧值优先会误判「上游今日未成功」。
        _cands = [center_ok.get(dep_id), item.get("last_ok"),
                  (item.get("last_run") if _is_ok(item.get("status")) else None)]
        last_ok = _norm_ts(max((_norm_ts(x) for x in _cands if x), default=""))
        if not last_ok:
            return {**base, "ok": False, "reason": "上游从未成功"}
        if job.dep_mode == "day" and last_ok[:10] != today:
            return {**base, "ok": False, "reason": "上游今日尚未成功"}
        if job.dep_mode == "fresh" and self_ok:
            # 基金链路 depends 的语义是「上游比本任务新 → 下游该重算」，
            # 不是「上游比本任务旧 → 不能跑」。后者恰恰是已同步的正常状态。
            reason = "上游有新数据待同步" if last_ok > self_ok else "数据已同步"
            return {**base, "ok": True, "reason": reason, "last_ok": last_ok}
        return {**base, "ok": True, "reason": "就绪", "last_ok": last_ok}

    all_checks = [_check(d) for d in job.depends]
    any_checks = [_check(d) for d in job.depends_any]
    all_ok = all(c["ok"] for c in all_checks)
    any_ok = not any_checks or any(c["ok"] for c in any_checks)
    blocking = [c for c in all_checks + any_checks if not c["ok"]]
    ready = all_ok and any_ok
    if not ready:
        msg = "；".join(f"{c['name']}：{c['reason']}" for c in blocking)
        if not any_ok and not blocking:
            msg = "任一依赖均未满足"
    else:
        msg = "依赖就绪"
    return {
        "job": job_id, "ready": ready, "mode": job.dep_mode,
        "all": all_checks, "any": any_checks, "message": msg,
    }


def dependency_graph() -> dict:
    """任务依赖图：节点 + 有向边 + 拓扑序，供前端展示与级联重跑复用。"""
    jobs = _ensure_jobs()
    nodes = [{
        "id": jid, "name": j.name, "group": j.group,
        "depends": list(j.depends), "depends_any": list(j.depends_any), "mode": j.dep_mode,
    } for jid, j in jobs.items()]
    edges = []
    for jid, j in jobs.items():
        edges.extend({"from": d, "to": jid, "kind": "all"} for d in j.depends)
        edges.extend({"from": d, "to": jid, "kind": "any"} for d in j.depends_any)
    return {"nodes": nodes, "edges": edges, "topological_order": topological_order()}


def topological_order() -> list[str]:
    """上游优先的拓扑序；环会被打破并在结果里标记（正常注册不会产生环）。"""
    jobs = _ensure_jobs()
    state: dict[str, int] = {}
    out: list[str] = []

    def visit(jid: str) -> None:
        if state.get(jid):
            return
        state[jid] = 1
        job = jobs.get(jid)
        if job:
            for dep in job.depends:
                visit(dep)
            # OR 依赖只追第一条有触发入口的链，避免级联把替代路径全跑一遍
            alt = next((d for d in job.depends_any
                        if d in jobs and jobs[d].trigger_fn is not None), None)
            if alt:
                visit(alt)
        state[jid] = 2
        out.append(jid)

    for jid in jobs:
        visit(jid)
    return out


def upstream_closure(job_id: str) -> list[str]:
    """本任务全部上游（不含自身），拓扑序；级联重跑按此顺序执行。"""
    if job_id not in topological_order():
        raise KeyError(job_id)
    pos = {jid: i for i, jid in enumerate(topological_order())}
    jobs = _ensure_jobs()
    seen: set[str] = set()

    def collect(jid: str) -> None:
        job = jobs.get(jid)
        if not job:
            return
        for dep in job.depends:
            if dep not in seen:
                seen.add(dep)
                collect(dep)
        alt = next((d for d in job.depends_any
                    if d in jobs and jobs[d].trigger_fn is not None), None)
        if alt and alt not in seen:
            seen.add(alt)
            collect(alt)

    collect(job_id)
    seen.discard(job_id)
    return sorted(seen, key=lambda x: pos.get(x, 999))


def _make_runner(job: JobDef, rec: dict) -> Callable[[], None]:
    def _run() -> None:
        started = time.time()
        try:
            result = job.trigger_fn()  # type: ignore[misc]
            try:
                rec["result"] = json.loads(json.dumps(result, default=str, ensure_ascii=False))
            except Exception:  # noqa: BLE001
                rec["result"] = str(result)[:500]
            # 返回 False / None 表示「幂等跳过」，不是失败
            rec["status"] = "SKIPPED" if result is False or result is None else "OK"
        except Exception as exc:  # noqa: BLE001
            rec["status"] = "FAILED"
            rec["error"] = str(exc)[:800]
        finally:
            rec["finished_at"] = datetime.now().isoformat(timespec="seconds")
            rec["duration_sec"] = round(time.time() - started, 2)
            with _LOCK:
                _RUNNING.discard(job.id)
                _STATUS_CACHE["at"] = 0.0
            _record(rec)
    return _run


def _launch(job: JobDef, trigger_by: str, chain: list[str] | None = None) -> tuple[dict, threading.Thread]:
    with _LOCK:
        if job.id in _RUNNING:
            raise RuntimeError("该任务正在运行，请等本轮结束")
    run_id = f"{job.id}-{int(time.time() * 1000)}"
    rec = {
        "run_id": run_id, "job": job.id, "name": job.name, "trigger": trigger_by,
        "status": "RUNNING", "started_at": datetime.now().isoformat(timespec="seconds"),
        "finished_at": None, "duration_sec": None, "result": None, "error": None,
    }
    if chain:
        rec["chain"] = chain
    with _LOCK:
        _RUNNING.add(job.id)
        _STATUS_CACHE["at"] = 0.0
    _record(rec)
    th = threading.Thread(target=_make_runner(job, rec), daemon=True, name=f"job-center-{job.id}")
    th.start()
    return rec, th


def pipeline_busy() -> str | None:
    """管道是否已被占用。返回占用方描述，None = 空闲。

    🔴 「页面手动重跑管道」与「任务中心运行 ETL」原本是两把互不相认的锁，
    2026-11-16 19:17 就是这么撞出双进程抢同一个 SQLite 写锁的（双双卡在
    compute_factors 十几分钟，调度循环看它没返回又起了第三个）。
    这里把三个信号合成一个判断，两个入口都调用。
    """
    if "etl_daily" in _RUNNING:
        return "任务中心正在运行 ETL"
    try:
        from app.routers import monitor as _mon

        if (getattr(_mon, "_running_pipeline", None) or {}).get("locked"):
            return "手动触发正在运行管道"
    except Exception:  # noqa: BLE001
        pass
    try:
        from app.core.data_scheduler import _other_pipeline_running

        rid = _other_pipeline_running()
        if rid:
            return f"库中已有管道 run #{rid} 在跑"
    except Exception:  # noqa: BLE001
        pass
    return None


def trigger(job_id: str, trigger_by: str = "manual", force: bool = False,
            cascade: bool = False) -> dict:
    """触发任务。

    - 默认：前置校验依赖，不满足返回 409（前端可强制忽略）
    - force=True：跳过依赖校验，仅做同任务互斥
    - cascade=True：按拓扑序串行重跑全部上游，再跑本任务（后台线程）
    """
    jobs = _ensure_jobs()
    job = jobs.get(job_id)
    if not job:
        raise KeyError(job_id)
    if not job.trigger_fn:
        raise RuntimeError("该任务没有手动触发入口")

    chain: list[str] = []
    if cascade:
        chain = upstream_closure(job_id)
        missing = [x for x in chain if jobs[x].trigger_fn is None]
        if missing:
            raise RuntimeError("上游任务无触发入口：" + "、".join(jobs[x].name for x in missing))
    elif not force:
        chk = check_deps(job_id)
        if not chk["ready"]:
            raise RuntimeError("依赖未就绪：" + chk["message"])

    # 🔴 管道类任务必须跨入口互斥：_launch 只防「同一任务重复触发」，
    # 防不住「手动重跑管道」与「任务中心 ETL」并发（双进程抢 SQLite 写锁）。
    if job_id == "etl_daily" or "etl_daily" in chain:
        busy = pipeline_busy()
        if busy:
            raise RuntimeError(f"管道已被占用：{busy}")

    if not cascade:
        rec, _ = _launch(job, trigger_by)
        return {"ok": True, "run_id": rec["run_id"], "job": job_id,
                "name": job.name, "deps_checked": not force}

    # 级联：主记录跟踪整条链，子任务各自落一条记录
    main_rec = {
        "run_id": f"{job_id}-cascade-{int(time.time() * 1000)}",
        "job": job_id, "name": job.name, "trigger": f"{trigger_by}:cascade",
        "status": "RUNNING", "started_at": datetime.now().isoformat(timespec="seconds"),
        "finished_at": None, "duration_sec": None, "result": None, "error": None,
        "chain": chain + [job_id],
    }
    with _LOCK:
        if job_id in _RUNNING:
            raise RuntimeError("该任务正在运行，请等本轮结束")
        _RUNNING.add(job_id)
        _STATUS_CACHE["at"] = 0.0
    _record(main_rec)

    def _cascade() -> None:
        started = time.time()
        failed = None
        for jid in chain + [job_id]:
            # 主任务已被级联记录占用，最后一步真正执行前先释放自锁
            if jid == job_id:
                with _LOCK:
                    _RUNNING.discard(job_id)
            sub = jobs[jid]
            chk = check_deps(jid)
            if not chk["ready"]:
                failed = f"{sub.name}：依赖未就绪（{chk['message']}）"
                _record({"run_id": f"{jid}-skip-{int(time.time() * 1000)}", "job": jid,
                         "name": sub.name, "trigger": "cascade", "status": "SKIPPED",
                         "started_at": datetime.now().isoformat(timespec="seconds"),
                         "finished_at": datetime.now().isoformat(timespec="seconds"),
                         "duration_sec": 0, "result": None, "error": failed})
                break
            try:
                _, th = _launch(sub, f"{trigger_by}:cascade")
            except RuntimeError as exc:
                failed = f"{sub.name}：{exc}"
                break
            th.join(timeout=7200)
            if th.is_alive():
                failed = f"{sub.name}：超过 7200s 仍未结束，已放弃后续步骤"
                break
        main_rec["status"] = "SKIPPED" if failed else "OK"
        main_rec["error"] = failed
        main_rec["finished_at"] = datetime.now().isoformat(timespec="seconds")
        main_rec["duration_sec"] = round(time.time() - started, 2)
        with _LOCK:
            _RUNNING.discard(job_id)
            _STATUS_CACHE["at"] = 0.0
        _record(main_rec)

    threading.Thread(target=_cascade, daemon=True, name=f"job-cascade-{job_id}").start()
    return {"ok": True, "run_id": main_rec["run_id"], "job": job_id,
            "name": job.name, "cascade": True, "chain": chain + [job_id]}


def history(limit: int = 50, job_id: str | None = None) -> list[dict]:
    runs = _load_runs()
    if job_id:
        runs = [r for r in runs if r.get("job") == job_id]
    return runs[:max(1, min(int(limit), 200))]


# ---------------------------------------------------------------- 状态矩阵
_STATUS_PRIORITY = {"FAIL": 4, "RUNNING": 3, "OK": 2, "SKIP": 1, "NONE": 0}


def _local_day(ts: Any, utc: bool = False) -> str:
    """把各种时间格式归一到本地日期；pipeline_runs.started_at 是 UTC。"""
    s = _norm_ts(ts)
    try:
        dt = datetime.fromisoformat(s[:19])
        if utc:
            dt += timedelta(hours=8)
        return dt.date().isoformat()
    except ValueError:
        return s[:10]


def _norm_run_status(value: Any) -> str:
    s = str(value or "").lower()
    if s in ("success", "ok", "succeeded"):
        return "OK"
    if s in ("failed", "fail", "error"):
        return "FAIL"
    if s in ("running", "started"):
        return "RUNNING"
    if s in ("skip", "skipped", "rejected"):
        return "SKIP"
    return "NONE"


def grid(days: int = 7) -> dict:
    """任务 × 最近 N 天的状态矩阵。

    数据只取落盘记录（任务中心历史 + 各链路运行表），不依赖调度器内存态 ——
    容器重启后内存清空，矩阵仍能看到过去几天哪天跑成功/失败。
    没有落盘来源的任务整行为 NONE，前端明确标注，不拿当前状态冒充历史。
    """
    days = max(2, min(int(days), 14))
    today = datetime.now().date()
    keys = [(today - timedelta(days=i)).isoformat() for i in range(days - 1, -1, -1)]
    jobs = _ensure_jobs()
    cells: dict[str, dict[str, list[str]]] = {jid: {k: [] for k in keys} for jid in jobs}

    def put(jid: str, day: str, status: str) -> None:
        if jid in cells and day in cells[jid]:
            cells[jid][day].append(status)

    # 1) 任务中心自己的触发历史（手机/页面手动重跑都在这里）
    for r in _load_runs():
        put(str(r.get("job") or ""), str(r.get("started_at") or "")[:10],
            _norm_run_status(r.get("status")))

    # 2) 主库：ETL / 研究编排 / 简报 / 日报
    try:
        from app.config import DUCKDB_PATH

        db_path = DUCKDB_PATH.parent / "quant_dev.db"
        if db_path.exists():
            import sqlite3

            con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
            try:
                for r in con.execute("select started_at,status from pipeline_runs where started_at>=?", (keys[0],)):
                    put("etl_daily", _local_day(r[0], utc=True), _norm_run_status(r[1]))
                for r in con.execute("select started_at,status from research_runs where started_at>=?", (keys[0],)):
                    put("orchestrator", _local_day(r[0]), _norm_run_status(r[1]))
                for r in con.execute("select created_at from hot_brief where created_at>=?", (keys[0],)):
                    put("hot_brief", _local_day(r[0]), "OK")
                for r in con.execute("select day,error from brief_digest where day>=?", (keys[0],)):
                    put("brief_digest", str(r[0]), "FAIL" if r[1] else "OK")
            finally:
                con.close()

        # 3) 基金库：13 个 stage 按 run_date 落盘
        fund_path = Path(os.getenv("QUANT_FUND_DB") or str(db_path.parent / "fund_research.db"))
        if fund_path.exists():
            import sqlite3

            con = sqlite3.connect(f"file:{fund_path}?mode=ro", uri=True, timeout=5)
            try:
                for r in con.execute("select stage,run_date,status from fund_pipeline_runs where run_date>=?", (keys[0],)):
                    put(f"fund_{r[0]}", str(r[1]), _norm_run_status(r[2]))
            finally:
                con.close()
    except Exception:  # noqa: BLE001 — 矩阵是辅助视图，读失败不影响主页面
        pass

    rows = []
    for jid, job in jobs.items():
        rows.append({
            "id": jid, "name": job.name, "group": job.group,
            "cells": [{
                "status": max(cells[jid][k], key=lambda s: _STATUS_PRIORITY.get(s, 0)) if cells[jid][k] else "NONE",
                "runs": len(cells[jid][k]),
            } for k in keys],
        })
    order = {g: i for i, g in enumerate(GROUPS)}
    rows.sort(key=lambda r: (order.get(r["group"], 99), r["name"]))
    return {
        "days": [{"date": k, "label": f"{int(k[5:7])}/{int(k[8:10])}"} for k in keys],
        "rows": rows,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "note": "格子取当天最严重状态（失败优先于成功，便于发现重试掩盖的失败）；NONE=该日无落盘记录，不代表没跑。",
    }
