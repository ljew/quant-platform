"""框架体检：五层健康状态的统一数据源。

被两处消费：
  - scripts/daily_health.py   命令行体检（退出码可接 cron）
  - routers/monitor.py        /monitor/framework-health 供驾驶舱消费

设计原则：
  - 只读，不改任何数据
  - 不自己发 HTTP 请求（避免自调用超时），直接读 DB / 内存 STATE
  - 每项检查独立 try/except，单项失败不影响其余
  - 耗时一律用 agent_events 首末时间算（ResearchRun.started_at 曾有 UTC 时区 bug）
"""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

logger = logging.getLogger(__name__)

OK, WARN, FAIL = "OK", "WARN", "FAIL"
_RANK = {OK: 0, WARN: 1, FAIL: 2}

# 微信读书凭证探测缓存：probe() 要打两次外网，体检频率远高于凭证变化频率。
_WECHAT_PROBE_TTL = 1800  # 30 分钟
_WECHAT_PROBE_CACHE: dict = {"at": 0.0, "result": None}


def _worst(statuses: list[str]) -> str:
    if not statuses:
        return OK
    return max(statuses, key=lambda s: _RANK.get(s, 0))


def _trading_gap(last: date, today: date) -> int:
    """last 到 today 之间的工作日数（粗算，不含节假日表）。"""
    n, d = 0, last
    while d < today:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return n


def _item(label: str, status: str, detail: str) -> dict[str, str]:
    return {"label": label, "status": status, "detail": detail}


def _etl_deadline(now: datetime, hour: int = 19, minute: int = 0) -> datetime | None:
    """最近一个「数据本该已经更新完」的交易日 hour:minute。

    默认 19:00 —— ETL 只在交易日 19:00 跑，所以不能用「距今多少小时」这种绝对阈值：
    周日上午看到「46 小时前」是**完全正常**的 —— 下一次本来就该是周一 19:00。
    旧逻辑写死 36 小时，导致每个周末「调度层」都挂 WARN。

    2026-11-08 老刘就是盯着这个 WARN 问「什么意思」才发现的。

    编排器（17:30）跑的是同一套 12 步管道，且当日 19:00 的 ETL 会因它成功而跳过，
    所以用编排器作基准时必须传 17:30，否则永远比不过 19:00 那条线。
    """
    from datetime import time as _time

    from app.core.trading_calendar import is_trading_day

    d = now.date()
    for _ in range(10):
        try:
            ok = is_trading_day(d)
        except Exception:  # noqa: BLE001
            ok = d.weekday() < 5
        if ok:
            # 该交易日 hour:minute 起跑，次日再给 12 小时宽限（含降级重试）
            base = datetime.combine(d, _time(hour, minute))
            if base + timedelta(hours=12) <= now:
                return base
        d = d - timedelta(days=1)
    return None


def _etl_lag_status(fin: datetime | None, now: datetime,
                    hour: int = 19, minute: int = 0) -> tuple[str, str]:
    """ETL 是否落后：跟「最近该跑的那个交易日 hour:minute」比，而不是跟小时数比。

    提前一天之后仍无记录才算落后 —— 中间有 12 小时宽限给降级重试。
    """
    if fin is None:
        return OK, ""
    exp = _etl_deadline(now, hour, minute)
    if exp is None:
        return OK, ""
    # ⚠️ 时区：fin（PipelineRun.finished_at）是 **UTC naive**（模型默认 utcnow），
    # 这里的 exp 是**本地 naive**。不换算直接比会凭空差 8 小时，明明跑过还报 WARN。
    exp_utc = exp.astimezone().astimezone(timezone.utc).replace(tzinfo=None)
    if fin >= exp_utc:
        return OK, ""
    return WARN, f"（应于 {exp:%m-%d %H:%M} 后完成，仍停在更早）"


def _tsp_expected_date(now: datetime) -> date | None:
    """TSP 全市场分钟「此刻本应已同步」的最新交易日。

    分钟同步工作日 20:15 才启动（实测 20:37~20:47 完成），21:30 前仍按上一交易日要求；
    与 selfcheck._expected_data_date（19:00 ETL 口径）分开算，否则每天 19:00~20:45 误报 WARN。
    """
    from app.core.trading_calendar import is_trading_day

    check_today = (now.hour, now.minute) >= (21, 30)
    d = now.date() if check_today else now.date() - timedelta(days=1)
    for _ in range(12):
        try:
            if is_trading_day(d):
                return d
        except Exception:  # noqa: BLE001
            if d.weekday() < 5:
                return d
        d -= timedelta(days=1)
    return None


# ── 1. 调度层 ──────────────────────────────────────────────
def _check_scheduler(db) -> dict[str, Any]:
    """调度是否在跑，看两样东西：开关配置 + 数据库里的实际运行记录。

    注意：不能读 data_scheduler.get_status() —— 那是进程内内存状态，
    从 CLI 或另一个进程调用时恒为「未启用」，会误报。必须查 DB。
    """
    import os

    items = []
    env = os.getenv("QUANT_DATA_SCHEDULE", "")
    # 仅作展示：CLI 进程没有 launchd 注入的环境变量，不能据此判 FAIL。
    # 真正判断"调度是否在跑"看下面的最近 ETL 记录。
    items.append(_item("调度开关", OK,
                       f"QUANT_DATA_SCHEDULE={env}" if env else "服务进程内注入（CLI 不可见）"))

    try:
        from app.models import PipelineRun, ResearchRun

        run = db.execute(select(PipelineRun).order_by(PipelineRun.id.desc()).limit(1)).scalar_one_or_none()
        # 19:00 的 data_scheduler 在「今日编排已 SUCCESS」时会**按设计跳过**数据日更
        # （避免同一套 12 步管道一天跑两遍），此时 pipeline_runs 当天不再新增记录。
        # 只看 pipeline_runs 就会天天误报「ETL 停在更早」—— 2026-11-12 早上就是这条
        # 把整个调度层判成 WARN。编排器跑的是同一套管道，所以取两者较新的那个。
        orch = db.execute(
            select(ResearchRun).where(ResearchRun.status == "SUCCESS")
            .order_by(ResearchRun.id.desc()).limit(1)
        ).scalar_one_or_none()
        orch_newer = bool(
            orch and orch.finished_at and
            (run is None or run.finished_at is None or orch.finished_at > run.finished_at)
        )
        if run:
            now = datetime.now()
            started = run.started_at
            age_min = (now - started).total_seconds() / 60 if started else None

            if run.status == "RUNNING":
                # 正常 ETL 约 8-14 分钟。超过 60 分钟说明子进程已退出但记录没收尾
                # （_mark_zombie_runs_failed 只在下次 ETL 超时时才触发，中间会一直挂着）
                if age_min is not None and age_min > 60:
                    items.append(_item("最近 ETL", FAIL,
                                       f"#{run.id} 僵尸 · RUNNING 已 {age_min / 60:.1f} 小时，进程可能已退出"))
                else:
                    items.append(_item("最近 ETL", OK,
                                       f"#{run.id} 运行中 {age_min:.0f} 分钟" if age_min is not None
                                       else f"#{run.id} 运行中"))
            elif run.status == "SUCCESS":
                fin = run.finished_at or started
                lag_h = (now - fin).total_seconds() / 3600 if fin else None
                st, extra = _etl_lag_status(fin, now)
                items.append(_item("最近 ETL", st,
                                   (f"#{run.id} SUCCESS · {lag_h:.1f} 小时前{extra}"
                                    if lag_h is not None else f"#{run.id} SUCCESS")))
            else:
                items.append(_item("最近 ETL", WARN, f"#{run.id} {run.status} · 需排查"))
        else:
            items.append(_item("最近 ETL", FAIL, "无运行记录"))

        if orch_newer:
            now = datetime.now()
            # ⚠️ 时区地雷：ResearchRun.finished_at 是 `datetime.now()`（**本地 naive**），
            # 而 PipelineRun.started_at/finished_at 是 utcnow（**UTC naive**），
            # _etl_lag_status 内部按 UTC 比。直接把本地时间喂进去会凭空多 8 小时、
            # 让滞后判定永远 OK —— 等于把这个检查废掉。这里显式换算。
            fin_local = orch.finished_at
            fin_utc = fin_local.astimezone().astimezone(timezone.utc).replace(tzinfo=None)
            lag_h = (now - fin_local).total_seconds() / 3600
            # 编排器的截止线是它自己的开跑时刻（默认 17:30，与 orchestrator 的
            # QUANT_ORCHESTRATOR_HOUR/MINUTE 同一来源），不是 19:00
            oh = int(os.getenv("QUANT_ORCHESTRATOR_HOUR", "17"))
            om = int(os.getenv("QUANT_ORCHESTRATOR_MINUTE", "30"))
            st, extra = _etl_lag_status(fin_utc, now, oh, om)
            # 编排器比 ETL 更新 → 用它覆盖上面那条判定（同一套 12 步管道）
            items = [it for it in items if it.get("label") != "最近 ETL"]
            items.append(_item("最近 ETL", st,
                               f"#{orch.id} 编排器完成 · {lag_h:.1f} 小时前{extra}"
                               f"（当日 19:00 数据日更按设计跳过）"))
    except Exception as e:
        items.append(_item("最近 ETL", FAIL, f"读取失败 {type(e).__name__}"))

    # 策略验证报告新鲜度：每晚 20:05（含周末）跑一次，漏跑或连续失败会静默停更。
    # 2026-11-03 实测：20:05 那轮没产出报告，文件停在 11-02，而 verify.last_error
    # 只是进程内存值、重启即清零 —— 等于没人看得见。这里用报告文件 mtime 兜底。
    try:
        from app.config import DATA_DIR

        reps = list((Path(DATA_DIR) / "reports").glob("strategy_verify_*.json"))
        if not reps:
            items.append(_item("策略验证", WARN, "尚无验证报告（每晚 20:05 应产出）"))
        else:
            newest = max(reps, key=lambda p: p.stat().st_mtime)
            age_h = (datetime.now().timestamp() - newest.stat().st_mtime) / 3600
            # 2026-12-07：原先固定 40h/72h，周五跑完后整个周末都 WARN（12-05~12-06），
            # 周一白天还要再 WARN 半天 —— 策略验证每晚 20:05 跑（含周末），但报告只在
            # 有新数据时才更新。改成「报告日期不落后于上一个交易日」+ 交易日兜底：
            # 交易日当天 20:05 后应更新；跨周末不再误报。
            try:
                from app.services.selfcheck import _expected_data_date

                rep_day = datetime.fromtimestamp(newest.stat().st_mtime).date()
                exp = _expected_data_date()
                fresh = exp is not None and rep_day >= exp
            except Exception:  # noqa: BLE001
                fresh = age_h <= 40
            if fresh:
                st = OK
            else:
                st = WARN if age_h <= 72 else FAIL
            # 报告里的「一致 / 偏离 / 失败」判定原先只写在 JSON 里没人看 —— 基线漂移或
            # 验证失败会静默存在。这里接进体检：失败 → FAIL，指标偏离 → WARN（并列出超差项）。
            # 只看 72 小时内更新过的报告，避免几个月前不再跑的归档文件（如 jk002）永久报错。
            verdict_note = ""
            v_fail: list[str] = []
            v_drift: list[str] = []
            v_ok: list[str] = []
            now_ts = datetime.now().timestamp()
            for p in sorted(reps, key=lambda x: x.stat().st_mtime):
                if (now_ts - p.stat().st_mtime) / 3600 > 72:
                    continue
                try:
                    doc = json.loads(p.read_text(encoding="utf-8"))
                except Exception:  # noqa: BLE001
                    continue
                key = p.stem.replace("strategy_verify_", "")
                for row in (doc.get("rows") or []):
                    v = row.get("verdict")
                    if v == "失败":
                        v_fail.append(f"{key} {str(row.get('detail') or '')[:60]}".strip())
                    elif v == "偏离":
                        v_drift.append(f"{key} {str(row.get('detail') or '')[:80]}".strip())
                    elif v == "一致":
                        v_ok.append(key)
            if v_fail:
                if st != FAIL:
                    st = FAIL
                verdict_note = " · 验证失败：" + "；".join(v_fail[:3])
            elif v_drift:
                if st == OK:
                    st = WARN
                verdict_note = " · 指标偏离：" + "；".join(v_drift[:3])
            elif v_ok:
                verdict_note = " · " + "/".join(sorted(set(v_ok))) + " 一致"
            items.append(_item("策略验证", st,
                               f"{newest.name} · {age_h:.1f} 小时前更新"
                               + ("" if fresh else " · 落后于上一个交易日")
                               + verdict_note))
    except Exception as e:  # noqa: BLE001
        items.append(_item("策略验证", WARN, f"读取失败 {type(e).__name__}"))

    return {"key": "scheduler", "name": "调度层", "status": _worst([i["status"] for i in items]), "items": items}


# ── 2. 编排层 ──────────────────────────────────────────────
def _check_orchestrator(db) -> dict[str, Any]:
    items = []
    try:
        from app.models import AgentEvent, ResearchRun
        from app.services import orchestrator as orch

        running = bool((orch.STATE or {}).get("running"))
        items.append(_item("流水线状态", OK if not running else WARN,
                           "空闲" if not running else f"运行中 · {orch.STATE.get('step')}"))

        # 排除 CANCELLED：容器重复启动会导致同一时点被触发多次，多余的那些已人工取消。
        # 若不排除，体检会长期显示「最近 run #309 CANCELLED/FAILED」，看着像出事（2026-11-07）。
        run = db.execute(
            select(ResearchRun)
            .where(ResearchRun.status != "CANCELLED")
            .order_by(ResearchRun.id.desc())
            .limit(1)
        ).scalar_one_or_none()
        if run:
            # 2026-12-01 事故：编排 #336 FAILED（数据管道撞 SQLite 写锁），
            # 但这里把 FAILED 当正常状态 → watchdog 无告警、健康分 100，
            # 信号断供一天没人知道。失败必须报，但只报「近 18 小时内」的：
            # 编排 17:30 跑，隔夜到次日上午仍该关注；更早的历史失败不反复告警。
            if run.status == "FAILED":
                fin = run.finished_at or run.started_at
                hours = (datetime.now() - fin).total_seconds() / 3600 if fin else 999
                st = FAIL if hours <= 18 else OK
                items.append(_item("最近 run", st,
                                   f"#{run.id} FAILED · {hours:.1f} 小时前 · 数据日 {run.data_date or '—'}"
                                   + ("（需排查）" if st == FAIL else "（历史失败，已忽略）")))
            else:
                bad = run.status not in ("SUCCESS", "RUNNING")
                items.append(_item("最近 run", WARN if bad else OK,
                                   f"#{run.id} {run.status} · 数据日 {run.data_date or '—'}"))
            # 耗时用事件时间（不受历史 started_at 时区 bug 影响）
            span = db.execute(
                select(func.min(AgentEvent.created_at), func.max(AgentEvent.created_at))
                .where(AgentEvent.run_id == run.id)
            ).one_or_none()
            mins = None
            if span and span[0] and span[1]:
                mins = (span[1] - span[0]).total_seconds() / 60
            if mins is None and run.started_at and run.finished_at:
                mins = (run.finished_at - run.started_at).total_seconds() / 60
            if mins is not None:
                items.append(_item("最近 run 耗时", OK if mins < 90 else WARN, f"{mins:.1f} 分钟"))
        else:
            items.append(_item("最近 run", WARN, "无运行记录"))
    except Exception as e:
        items.append(_item("编排器", FAIL, f"读取失败 {type(e).__name__}"))
    return {"key": "orchestrator", "name": "编排层", "status": _worst([i["status"] for i in items]), "items": items}


# ── 3. 数据层 ──────────────────────────────────────────────
def _check_data() -> dict[str, Any]:
    items = []
    try:
        import duckdb

        from app.config import DUCKDB_PATH

        duck = Path(DUCKDB_PATH)
        con = duckdb.connect(str(duck), read_only=True)
        last = con.execute("SELECT max(trade_date) FROM kline_daily").fetchone()[0]
        n = con.execute("SELECT count(*) FROM kline_daily").fetchone()[0]
        con.close()
        gap = _trading_gap(last, date.today())
        st = OK if gap <= 1 else (WARN if gap <= 3 else FAIL)
        items.append(_item("日线最新日期", st, f"{last} · 落后 {gap} 个工作日"))
        items.append(_item("日线总量", OK, f"{n:,} 行"))
    except Exception as e:
        items.append(_item("日线数据", FAIL, f"{type(e).__name__}: {str(e)[:40]}"))

    try:
        from app.config import DUCKDB_PATH

        # 库已搬到 /dbdata（named volume），按 /data 统计会永远显示 0。
        total = sum(f.stat().st_size for f in Path(DUCKDB_PATH).parent.glob("*.db*"))
        gb = total / 1024 ** 3
        items.append(_item("库体积", OK if gb < 20 else WARN, f"{gb:.1f} GB"))
    except Exception:
        pass
    return {"key": "data", "name": "数据层", "status": _worst([i["status"] for i in items]), "items": items}


# ── 4. 研究层 ──────────────────────────────────────────────
def _check_research(db) -> dict[str, Any]:
    items = []
    try:
        from app.models import ResearchCard

        rows = db.execute(
            select(ResearchCard.state, func.count()).group_by(ResearchCard.state)
        ).all()
        dist = ", ".join(f"{s}={c}" for s, c in rows) or "无卡片"
        items.append(_item("卡片分布", OK, dist))

        since = datetime.now() - timedelta(days=7)
        recent = db.execute(
            select(func.count()).select_from(ResearchCard).where(ResearchCard.updated_at >= since)
        ).scalar() or 0
        items.append(_item("近 7 天变动", OK if recent > 0 else WARN,
                           f"{recent} 张" if recent else "0 张 · 研究可能停滞"))
    except Exception as e:
        items.append(_item("研究卡", FAIL, f"读取失败 {type(e).__name__}"))
    return {"key": "research", "name": "研究层", "status": _worst([i["status"] for i in items]), "items": items}


# ── 5. 运行时（磁盘 / 库可用性 / 采集新鲜度）──────────────
def _check_runtime(db, fresh: bool = False) -> dict[str, Any]:
    """补上最容易「悄悄坏掉」的三项：磁盘满、SQLite 打不开、采集静默停摆。

    为什么不查 quick_check：主库 5GB，全表校验要几十秒且每次体检都跑，
    会把看门狗拖成负担。这里只做「能打开 + 能读 schema」，真正坏掉的库
    连 sqlite_master 都读不了，够用。
    """
    items = []
    # 1) 磁盘水位
    try:
        from app.config import DUCKDB_PATH

        # 看库所在的盘（/dbdata），bind 的 /data 和它在同一个物理盘上，
        # 但 volume 满和 bind 满是两回事，以库存放位置为准。
        st = os.statvfs(str(Path(DUCKDB_PATH).parent))
        free_pct = st.f_bavail / max(st.f_blocks, 1) * 100
        free_gb = st.f_bavail * st.f_frsize / 1024 ** 3
        s = OK if free_pct >= 15 else (WARN if free_pct >= 8 else FAIL)
        items.append(_item("磁盘剩余", s, f"{free_gb:.0f} GB · {free_pct:.0f}%"))
    except Exception as e:  # noqa: BLE001
        items.append(_item("磁盘剩余", WARN, f"读取失败 {type(e).__name__}"))

    # 2) 两个库能不能打开
    from app.config import DATA_DIR, DUCKDB_PATH

    # 主库跟 duckdb 同目录（都已搬到 /dbdata）；公众号库仍在 /data/wechat（bind）。
    for label, p in (("SQLite 主库", Path(DUCKDB_PATH).parent / "quant_dev.db"),
                     ("公众号库", Path(DATA_DIR) / "wechat" / "knowledge.db")):
        try:
            if not p.exists():
                items.append(_item(label, WARN, "文件不存在"))
                continue
            con = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=5)
            con.execute("SELECT count(*) FROM sqlite_master").fetchone()
            con.close()
            items.append(_item(label, OK, f"{p.stat().st_size / 1024 ** 3:.1f} GB"))
        except Exception as e:  # noqa: BLE001
            items.append(_item(label, FAIL, f"{type(e).__name__}: {str(e)[:40]}"))

    # 3) 采集新鲜度：公众号连续两天无新增 → 大概率凭据失效或调度挂了
    try:
        from app.config import DATA_DIR

        p = Path(DATA_DIR) / "wechat" / "knowledge.db"
        con = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=5)
        last = con.execute("SELECT max(fetched_at) FROM articles").fetchone()[0]
        con.close()
        if last:
            hours = (datetime.now().timestamp() - last) / 3600
            s = OK if hours <= 30 else (WARN if hours <= 54 else FAIL)
            items.append(_item("采集新鲜度", s, f"{hours:.0f} 小时前写入"))
    except Exception:  # noqa: BLE001
        pass

    # 4) 微信读书凭证真实性（2026-11-27 补）。
    #    ⚠️ 不能只看「采集新鲜度」：cookie 会**半失效** —— cover 列表接口 200 通，
    #    content 正文接口 -2012，采集脚本报「已最新 7 / 失败 0」后在第 8 个号静默挂掉。
    #    更坑的是 06:00 那个「续期」脚本只刷首页 skey 的 expires、状态天天报 OK，
    #    正文接口照样失效 —— 假绿。这里直接调 probe() 实测正文接口，失效即 FAIL，
    #    自动进 watchdog 指纹 → 邮件告警 + 恢复通知。
    #    缓存 30 分钟：probe 要打两次外网，看门狗每 10 分钟体检一次，不能每次都打。
    #
    #    🔴 2026-12-11 更正：-2012 的根因**不是**「会话过期只能重新扫码」，而是
    #    `/api/user/config` 会 Set-Cookie 轮换 skey，裸 HTTP 拼 Cookie 头把这个
    #    Set-Cookie 丢了 → 永远拿作废的旧 skey。probe() 和采集脚本都已改成 cookie jar
    #    + 预热，现在这一项 FAIL 才真的意味着要重新扫码（此前 11-28 起误报了 3 周）。
    try:
        from app.services.wechat_auth import probe as _wechat_probe

        now_ts = datetime.now().timestamp()
        cached = _WECHAT_PROBE_CACHE
        # fresh=True：调用方明确要「现在到底行不行」，绕过 30 分钟缓存重新打一次外网。
        # 2026-12-07 加：智能体和页面拿到的都是缓存结论，扫码修好后仍被告知 FAIL，
        # 而它不知道自己看的是 27 分钟前的快照 —— 与其解释缓存，不如给一条要真值的路。
        if (not fresh and cached["at"] and now_ts - cached["at"] < _WECHAT_PROBE_TTL
                and cached["result"] is not None):
            pr = cached["result"]
            stale = now_ts - cached["at"]
        else:
            pr = _wechat_probe()
            _WECHAT_PROBE_CACHE.update(at=now_ts, result=pr)
            stale = 0
        if pr.get("ok"):
            items.append(_item("微信读书凭证", OK, pr.get("reason", "有效")))
        else:
            code = pr.get("code")
            reason = pr.get("reason", "未知")
            # -2010/-2011/-2012 = 登录态失效；其余（网络/限流）降级 WARN，别把
            # 一次网络抖动报成「要重新扫码」——那会制造狼来了。
            s = FAIL if code in (-2010, -2011, -2012) else WARN
            detail = f"{reason}（code={code}）" if code else reason
            if stale:
                detail += f" · 缓存 {stale / 60:.0f} 分钟前"
            items.append(_item("微信读书凭证", s, detail))
    except Exception as e:  # noqa: BLE001
        items.append(_item("微信读书凭证", WARN, f"探测失败 {type(e).__name__}"))

    # 5) TSP 全市场分钟同步（2026-12-22 纳入看门狗）
    #    链路：launchd 工作日 20:15 → sync_tsp_minute.sh → TSP /api/kline/sync_minute
    #    → tushare_bridge(3099) → tsp-data/kline_minute/date=YYYY-MM-DD。
    #    该任务在宿主机跑、容器看不到 tsp-data，由脚本写状态文件 data/state/tsp_minute_sync.json；
    #    失败/漏跑若不报，会重演「12-15~12-16 两天分钟没落盘而无人知晓」。
    try:
        from app.config import DATA_DIR

        p = Path(DATA_DIR) / "state" / "tsp_minute_sync.json"
        if not p.exists():
            items.append(_item("TSP 分钟同步", WARN, "无状态文件（工作日 20:15 应自动同步）"))
        else:
            st_obj = json.loads(p.read_text(encoding="utf-8"))
            status = str(st_obj.get("status") or "")
            run_date_s = str(st_obj.get("run_date") or "")
            err = str(st_obj.get("error") or "")[:60]
            run_date = date.fromisoformat(run_date_s) if run_date_s else None
            exp = _tsp_expected_date(datetime.now())
            lag = (exp - run_date).days if (exp and run_date and run_date < exp) else 0
            if status != "succeeded":
                s = FAIL if lag > 2 else WARN
                items.append(_item("TSP 分钟同步", s,
                                   f"最近一次 {run_date_s or '?'} {status or '未知'}"
                                   + (f" · {err}" if err else "")))
            elif exp is None:
                items.append(_item("TSP 分钟同步", WARN, f"{run_date_s} 成功 · 算不出应到日期"))
            else:
                s = OK if lag <= 0 else (WARN if lag <= 3 else FAIL)
                items.append(_item("TSP 分钟同步", s,
                                   f"{run_date_s} 已同步（job {str(st_obj.get('job_id') or '')[:8]}）"
                                   + ("" if lag <= 0 else f" · 落后 {lag} 天（应到 {exp}）")))
    except Exception as e:  # noqa: BLE001
        items.append(_item("TSP 分钟同步", WARN, f"读取失败 {type(e).__name__}"))

    # 6) Horizon 新闻雷达（2026-12-22 纳入看门狗）
    #    每日 20:55 launchd（scripts/horizon_daily.sh）跑 run_pipeline，
    #    产物写 vendor/horizon/data/mcp-runs/run-<UTC>Z-xxxx，容器只读挂载 /data/horizon-runs。
    #    这里只读目录：最近一次 run 是否产出日报、距今多久。失败/停更要能自动告警。
    try:
        runs_dir = Path("/data/horizon-runs")
        if not runs_dir.is_dir():
            runs_dir = Path(__file__).resolve().parents[3] / "vendor" / "horizon" / "data" / "mcp-runs"
        runs = sorted(d for d in runs_dir.iterdir() if d.is_dir() and d.name.startswith("run-"))
        if not runs:
            items.append(_item("Horizon 雷达", WARN, "尚无 run（每日 20:55 应自动跑）"))
        else:
            latest = runs[-1]
            m = re.match(r"run-(\d{8})T(\d{6})Z", latest.name)
            if m:
                created = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
            else:
                created = datetime.fromtimestamp(latest.stat().st_mtime, tz=timezone.utc)
            age_h = (datetime.now(timezone.utc) - created).total_seconds() / 3600
            meta: dict = {}
            try:
                meta = json.loads((latest / "meta.json").read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                pass
            fs = meta.get("fetch_status")
            has_summary = (latest / "summary-zh.md").is_file()
            if (not has_summary) or fs in ("failure", "not_attempted"):
                s = WARN
                detail = f"{latest.name} 未产出日报（fetch_status={fs}）"
            else:
                s = OK if age_h <= 26 else (WARN if age_h <= 50 else FAIL)
                detail = (f"{latest.name} · {age_h:.1f} 小时前 · 抓 {meta.get('raw_count')} / "
                          f"过阈 {meta.get('filtered_count')}")
                if s != OK:
                    detail += "（应每日 20:55 跑）"
            items.append(_item("Horizon 雷达", s, detail))
    except Exception as e:  # noqa: BLE001
        items.append(_item("Horizon 雷达", WARN, f"读取失败 {type(e).__name__}"))

    return {"key": "runtime", "name": "运行时", "status": _worst([i["status"] for i in items]), "items": items}


def framework_health(db, fresh: bool = False) -> dict[str, Any]:
    """五层体检总入口。返回 {checked_at, worst, layers:[...]}

    fresh=True 会绕过「微信读书凭证」项的 30 分钟缓存重新实测（要打两次外网，
    约 1 秒）。默认仍走缓存 —— 看门狗每 10 分钟体检一次，不能每次都打外网。
    """
    layers = [
        _check_scheduler(db),
        _check_orchestrator(db),
        _check_data(),
        _check_research(db),
        _check_runtime(db, fresh=fresh),
    ]
    return {
        "checked_at": datetime.now().isoformat(timespec="seconds"),
        "worst": _worst([l["status"] for l in layers]),
        "layers": layers,
    }
