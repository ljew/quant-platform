"""基金数据管道调度器：把「基金」当成一条独立、可监控、可应急重跑的数据管道。

为什么单独一条管道
------------------
基金链路和主行情链路的数据节奏完全不同，混在 data_scheduler 里会互相拖累：

  * 行情每交易日一次（19:00 ETL），基金净值也是每日，但基金**持仓/监管仓位/
    FOF 报告**由监管披露日历决定 —— 季报 4 月下旬、中报 8 月下旬、三季报 10 月
    下旬、年报次年 3 月下旬。平时一个月不动一次，披露期一周内要补几千只。
  * 基金链路的落点是独立库 data/fund_research.db（5.7GB 主库曾因容器与本机
    双写损坏过，2026-09-10「file is not a database」、2026-11-08 malformed），
    把它和主库耦合会让一次基金重算的风险扩散到全平台。
  * 派生计算有严格依赖（穿透依赖持仓+监管仓位，回归依赖净值+穿透），
    必须按 DAG 串，不能像 ETL 那样平铺。

调度模型：数据驱动，不是时间驱动
--------------------------------
采集环节（kind=collect）到点就跑；派生环节（kind=derived）只在**上游有新成功**
时重算 —— 否则每天白跑几十分钟回归，既耗 CPU 又让日志失去信息量。

幂等键 = (stage, run_date)
--------------------------
同一环节同一天成功过就跳过。容器重启 / 崩溃恢复后自动补跑当天未完成的环节，
不会因为重启就把当天的活重做一遍，也不会因为重启就漏掉。

应急能力
--------
每个环节都能单独触发（页面「立即运行」/ POST /fund/pipeline/run），
失败可原地重试，运行输出（脚本最后若干行）落库可查 —— 出问题时不用再
docker exec 进容器翻日志。

四个应急出口，对应四类真实故障：

  * 运行   单个环节立刻重跑（force 忽略「今天已成功」）
  * 补跑   把今天还没成功的环节按依赖顺序补齐
  * 重置   清掉卡住的 running 记录。容器重启/进程被杀后，库里那条 running
           还在，_claim 会拒绝启动，最长要等 3 小时才自动接管 —— 应急不能等
  * 暂停   停自动巡检、只保留手动。手工补历史数据时，派生环节会在旁边
           自动触发抢同一个库的写锁

监控为什么要主动推送
--------------------
只落日志的监控等于没监控。2026-11-04「策略验证连续两晚没跑」，日志里连
「跳过」两个字都没有，人只有打开页面才会发现。所以：

  * 失败 → 立刻邮件（_alert_fail），dedup 按 (环节, 日期)，重试失败不刷屏
  * 该跑却没跑（连启动都没有，prev is None）→ 过点 90 分钟邮件（_alert_missed）

窗口外自愈
----------
披露环节原先只在窗口内触发。容器若在窗口期停机，或窗口过了才发现没抓，
欠账要等下一个窗口，最长 5 个月（2026-11-08 正是如此：Q3 窗口 10/31 已过
8 天，持仓还停在 2025-12-31）。现在 _behind_schedule 允许「本期文件没落地」
时窗口外也补抓，已抓过的期次照旧跳过。
"""
from __future__ import annotations

import atexit
import json
import logging
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

logger = logging.getLogger("fund_scheduler")

DB_PATH = Path(os.getenv("QUANT_FUND_DB", "/data/fund_research.db"))
SCRIPTS = Path(os.getenv("QUANT_SCRIPTS_DIR", "/app/scripts"))

# 二期第七批：巡检线程从旧 FastAPI 进程剥离，改由新中心守护的容器内常驻 daemon 执行
# （legacy_fund_daemon.py 复用本模块 tick）。daemon 与旧 FastAPI 手动应急入口同容器，
# 通过 /tmp 下两个文件共享运行态：runtime（daemon 存活/最近巡检）与 paused（暂停巡检）。
RUNTIME_FILE = Path(os.getenv("QUANT_FUND_RUNTIME_FILE", "/tmp/quant_fund_runtime.json"))
PAUSE_FLAG = Path(os.getenv("QUANT_FUND_PAUSE_FLAG", "/tmp/quant_fund_pipeline.paused"))

_CHECK_INTERVAL = 120          # 2 分钟扫一次
_STARTUP_GRACE = 180           # 启动宽限：避免容器重启瞬间把所有环节一起拉起来
_DETAIL_LINES = 40             # 落库保留的脚本输出行数

# 心跳与自愈（2026-11-09 加）：容器重启会让子进程无声无息消失，而库里那条
# running 记录还留着。原来的做法是「running 一律跳过 + 3 小时后才允许接管」，
# 结果是一次重启 = 该环节当天永久停摆（净值环节 20:08 被杀，22:00 的巡检仍
# 跳过它，直到人工发现）。现在改成：子进程每 60s 写心跳，心跳断了就判定
# 进程已死 → 作废该记录 → 自动重跑，最多 3 次、间隔 10 分钟。
_HEARTBEAT_SEC = 60            # 子进程写心跳的间隔
_HEARTBEAT_STALE_SEC = 240     # 心跳超过这个时长没更新 → 判定进程已死
_MAX_ATTEMPTS = 3              # 同一环节每天最多尝试次数（含首次）
_RETRY_DELAY_SEC = 600         # 两次自动重试的最小间隔

# 告警：失败 / 该跑没跑，都主动推邮件。只落日志的监控等于没监控 ——
# 2026-11-04 策略验证连续两晚没跑，日志里连「跳过」都没有，人只有打开页面
# 才会发现。dedup_key 按 (环节, 日期) 去重，重试失败不会刷屏。
_ALERT_ON = os.getenv("QUANT_FUND_ALERT", "1") == "1"
_OVERDUE_GRACE_MIN = 90        # 过点后多久还没开始，判定「该跑没跑」
_paused = False                # 暂停巡检：手工补数时避免和调度器抢库

# 披露窗口：季报/中报/年报的法定披露截止日附近
# 只在窗口内才去抓持仓/监管仓位/FOF 报告，平时不做无谓的网络请求。
#   Q1：4/15–4/30   H1：8/15–8/31   Q3：10/15–10/31   FY：次年 3/15–3/31
_DISCLOSURE_WINDOWS = (
    ((4, 15), (4, 30)),
    ((8, 15), (8, 31)),
    ((10, 15), (10, 31)),
    ((3, 15), (3, 31)),
)

STAGES: list[dict] = [
    # ---------------- 采集层 ----------------
    {
        "key": "nav", "label": "基金净值", "kind": "collect",
        "script": "fetch_fund_nav_daily.py",
        # 日更模式：起点自动取「库内最新净值次日」，不用人工维护窗口参数。
        # 按日拉全市场（1.6s/天），4 天窗口约 10 秒；--by-code 是回填历史的逐只路径。
        "args": ["--incremental"],
        # ⚠️ 时点定在 21:00，不是 19:40（2026-11-16 改）。
        # 原来排在 19:40 —— 那时 tushare / 天天基金的当日净值**还没公布**
        # （基金净值当晚 20:00~23:00 陆续出，QDII 更要 T+2），于是每天抓回来
        # 的最新净值永远是「昨天」，日复一日差一天，而且不报任何错。
        # 排期早于数据发布，重试多少次都没用，只能把时点挪到发布之后。
        # 迟到的部分由脚本自带的 LOOKBACK=3 天回看补（existing_pairs 会跳过已有行，
        # 回看不会重复写），所以 21:00 只拿到 80% 也不会造成永久缺口。
        # 配合下面的 _postcheck_nav：没追平就判失败并 10 分钟后重试（最多 3 次）。
        # 如果实测发现净值普遍 21:30 之后才齐，把这个时点再往后挪即可 —— 别反过来
        # 放宽断言，那就又回到「绿着错了」。
        "hour": 21, "minute": 0, "timeout": 900,
        "desc": "日净值增量 → nav_raw.csv（按日拉全市场，起点=库内最新净值次日起）",
        "on": "daily",
    },
    {
        "key": "nav_import", "label": "净值入库", "kind": "derived",
        "script": "import_fund_nav.py", "args": [],
        # 跟着 nav 一起后移：nav 21:00 起、单次超时 900 秒，给 10 分钟余量到 21:25。
        # 卡在 20:15 的话会在 nav 还没跑的时候空转一轮（depends 之外还有槽位判定）。
        "hour": 21, "minute": 25, "timeout": 900,
        "depends": ["nav"],
        "desc": "nav_raw.csv → fund_nav_daily（按字节偏移增量 upsert，幂等可重跑）",
    },
    {
        "key": "holdings", "label": "基金持仓", "kind": "collect",
        "script": "fetch_fund_holdings.py", "args": [],   # 参数由 _holdings_args 动态生成
        # 18:30 起跑：披露期一次全量 ~12200 只，慢时 1 只/秒需 3.4h，20:10 起跑
        # 会顶到 23:30 才完、下游全链跨日；提前 + 放宽超时到 5h（中断后续传）。
        "hour": 18, "minute": 30, "timeout": 18000,
        "desc": "Tushare 逐基金持仓明细 → holdings_{报告期}.csv（按披露期分文件，新期次才全量）",
        "on": "disclosure",
    },
    {
        "key": "csrc", "label": "监管行业配置", "kind": "collect",
        "script": "fetch_csrc_industry.py", "args": [],   # 参数由 _csrc_args 动态生成
        "hour": 20, "minute": 45, "timeout": 5400,
        "desc": "天天基金 HYPZ 证监会行业配置 → fund_csrc_industry（仓位约束的权威锚）",
        "on": "disclosure",
    },
    {
        "key": "fof", "label": "FOF 定期报告", "kind": "collect",
        "script": "fetch_fof_reports.py", "args": [],    # 参数由 _fof_args 动态生成
        "hour": 21, "minute": 15, "timeout": 7200,
        "desc": "FOF 中报/年报 PDF → 基金投资明细（FOF 层的唯一合法来源）",
        "on": "disclosure",
    },
    # ---------------- 计算层 ----------------
    {
        "key": "penetration", "label": "持仓穿透", "kind": "derived",
        "script": "build_fund_penetration.py", "args": [],
        "hour": 22, "minute": 0, "timeout": 5400,
        # 只在新披露落地后重算历史期次。原来这里挂了 every_day，是因为
        # 误以为「隔天重算结果会不同」—— 实际 gap 是「锚点→本期」，是个常数，
        # 每天重算 141 秒得到的数一模一样。真正的每日更新在下面的 nowcast。
        "depends": ["holdings", "csrc"],
        "desc": "双轨补齐 + 行业穿透 + 监管仓位约束 → fund_hold_coverage / fund_industry_exposure",
    },
    {
        "key": "nowcast", "label": "当日持仓截面", "kind": "derived",
        "script": "build_fund_penetration.py", "args": ["--nowcast"],
        "hour": 22, "minute": 10, "timeout": 1800,
        "depends": ["holdings", "csrc"],
        # 每天都要出：as_of = 当天，gap = 锚点→今天，锚点越旧推算越不可信。
        # 只算每只基金最新一期，实测 17 秒（全量历史期次要 141 秒）。
        "every_day": True,
        "desc": "以最新披露为锚点按衰减推算「截至今天」的行业结构 → fund_industry_nowcast",
    },
    {
        "key": "style", "label": "风格穿透", "kind": "derived",
        "script": "build_fund_style.py", "args": ["--periods", "6"],
        "hour": 22, "minute": 25, "timeout": 2400,
        "depends": ["penetration"],
        "desc": "持仓 → 个股 → 五因子风格坐标（size/value/momentum/volatility/quality）",
    },
    {
        "key": "style_nowcast", "label": "当日风格截面", "kind": "derived",
        "script": "build_fund_style.py", "args": ["--nowcast"],
        "hour": 22, "minute": 35, "timeout": 2400,
        "depends": ["holdings"],
        # 标准化基准固定在最新标准报告期，否则每天各标准一次、z 的日间差全是基准位移。
        "every_day": True,
        "desc": "最新持仓的五因子加权，截面日=今天 → fund_style_nowcast",
    },
    {
        "key": "regression", "label": "净值回归校验", "kind": "derived",
        "script": "build_fund_regression.py", "args": [],
        "hour": 22, "minute": 40, "timeout": 7200,
        "depends": ["nav_import", "penetration"],
        "desc": "约束 WLS 净值回归，独立校验穿透结果（R²/相关/一致率）",
    },
    {
        "key": "fof_penetration", "label": "FOF 行业穿透", "kind": "derived",
        "script": "build_fof_penetration.py", "args": [],
        "hour": 23, "minute": 10, "timeout": 1800,
        "depends": ["fof", "penetration"],
        "desc": "FOF → 底层基金 → 行业，只用披露值，未穿透部分单列不估算",
    },
    {
        "key": "fof_check", "label": "FOF 两层校验", "kind": "derived",
        "script": "audit_fof_holdings.py", "args": ["--write"],
        "hour": 23, "minute": 20, "timeout": 900,
        "depends": ["fof_penetration"],
        "desc": "两路口径交叉校验 → fund_fof_layer_check（硬约束：穿透+直接权益 ≤ 100%）",
    },
    {
        "key": "fof_diagnosis", "label": "FOF 可穿透诊断", "kind": "derived",
        "script": "build_fof_diagnosis.py", "args": [],
        "hour": 23, "minute": 30, "timeout": 1200,
        "depends": ["penetration"],
        "desc": "未穿透上界与处置建议 → fund_fof_diagnosis",
    },
]

STAGE_MAP = {s["key"]: s for s in STAGES}

_status = {"enabled": False, "started_at": None, "current": None, "last_tick": None}
_lock = threading.Lock()
_running: set[str] = set()
_thread: threading.Thread | None = None
_boot_at: float = 0.0


# ------------------------------------------------------------------ 存储
def _conn(timeout: float = 60) -> sqlite3.Connection:
    con = sqlite3.connect(str(DB_PATH), timeout=timeout)
    con.execute("PRAGMA busy_timeout=60000")
    return con


def init_db() -> None:
    con = _conn()
    try:
        con.executescript(
            """
CREATE TABLE IF NOT EXISTS fund_pipeline_runs (
  stage        TEXT NOT NULL,
  run_date     TEXT NOT NULL,     -- YYYY-MM-DD（幂等键）
  status       TEXT NOT NULL,     -- running / ok / fail / skip
  trigger      TEXT,              -- schedule / manual / retry
  started_at   TEXT,
  finished_at  TEXT,
  duration_sec REAL,
  rows         INTEGER,           -- 脚本自报的影响行数（能解析到时）
  detail       TEXT,              -- 脚本最后若干行输出（排障用，不用进容器）
  error        TEXT,
  PRIMARY KEY (stage, run_date));

CREATE INDEX IF NOT EXISTS ix_fpr_stage ON fund_pipeline_runs(stage, started_at);

CREATE TABLE IF NOT EXISTS fund_pipeline_state (
  stage       TEXT PRIMARY KEY,
  last_ok_at  TEXT,
  last_fail_at TEXT,
  last_error  TEXT,
  runs_total  INTEGER DEFAULT 0,
  fails_total INTEGER DEFAULT 0);
"""
        )
        # 老库补列：pid / heartbeat_at 用于判断「running 是不是僵尸」，
        # attempts 用于卡住自动重试次数。SQLite 没有 ADD COLUMN IF NOT EXISTS，
        # 用 PRAGMA 判断后再加，重复启动无副作用。
        cols = {r[1] for r in con.execute("PRAGMA table_info(fund_pipeline_runs)")}
        for name, ddl in (("pid", "INTEGER"),
                          ("heartbeat_at", "TEXT"),
                          ("attempts", "INTEGER DEFAULT 0")):
            if name not in cols:
                con.execute(f"ALTER TABLE fund_pipeline_runs ADD COLUMN {name} {ddl}")
        con.commit()
    finally:
        con.close()


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _today() -> str:
    return date.today().isoformat()


def _load_states() -> dict[str, dict]:
    con = _conn()
    try:
        rows = con.execute(
            "SELECT s.stage, s.last_ok_at, s.last_fail_at, s.last_error,"
            "       s.runs_total, s.fails_total,"
            # last_run_at 含失败/中断的运行：派生环节靠它判断「上游动过没有」。
            # 只看 last_ok_at 的话，上游被打断（没有 ok 记录）会让下游永远等不到，
            # 2026-11-09 净值入库被卡一整天就是这么来的。
            "       (SELECT MAX(r.started_at) FROM fund_pipeline_runs r"
            "         WHERE r.stage = s.stage) AS last_run_at "
            "FROM fund_pipeline_state s"
        ).fetchall()
    except Exception:  # noqa: BLE001
        return {}
    finally:
        con.close()
    return {r[0]: {"last_ok_at": r[1], "last_fail_at": r[2], "last_error": r[3],
                   "runs_total": r[4] or 0, "fails_total": r[5] or 0,
                   "last_run_at": r[6]} for r in rows}


def _today_run(stage: str) -> dict | None:
    return _day_run(stage, _today())


def _day_run(stage: str, day: str) -> dict | None:
    con = _conn()
    try:
        row = con.execute(
            "SELECT stage,run_date,status,trigger,started_at,finished_at,duration_sec,"
            "rows,detail,error,attempts,pid,heartbeat_at FROM fund_pipeline_runs "
            "WHERE stage=? AND run_date=?",
            (stage, day),
        ).fetchone()
    except Exception:  # noqa: BLE001
        return None
    finally:
        con.close()
    if not row:
        return None
    keys = ("stage", "run_date", "status", "trigger", "started_at", "finished_at",
            "duration_sec", "rows", "detail", "error", "attempts", "pid",
            "heartbeat_at")
    return dict(zip(keys, row))


def _done_after_slot(prev: dict | None, hour: int, minute: int,
                     day: str | None = None) -> bool:
    """今天这个环节是否已经在**槽位时间之后**成功跑过。

    不能只看「今天有没有一条 ok 记录」：白天手动跑一次会写
    run_date=今天 + status=ok，晚上到点就被跳过 —— 而基金净值要到晚间才更新，
    白天那次拿到的是昨天的数据，于是当天净值永远不进来。
    2026-11-12 编排侧出过一模一样的问题（白天的信号回填把 17:30 挡掉了，
    结果当天行情一条都没入库）。

    finished_at 是 isoformat(timespec="seconds")，如 2026-11-12T22:43:27，
    与 f"{date}T{HH:MM}" 同格式前缀，字符串比较即时间比较。
    """
    if not prev or prev.get("status") != "ok":
        return False
    fin = str(prev.get("finished_at") or "")
    if len(fin) < 16:
        return False
    return fin >= f"{day or _today()}T{hour:02d}:{minute:02d}"


def _pid_alive(pid: int | None) -> bool:
    """容器内判断子进程是否还在（容器重启后 PID 空间重置，配合心跳使用）。"""
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except Exception:  # noqa: BLE001
        return True          # 权限等异常时保守认为活着，交给心跳判定


def _age_sec(ts: str | None) -> float:
    if not ts:
        return float("inf")
    try:
        return (datetime.now() - datetime.fromisoformat(ts)).total_seconds()
    except Exception:  # noqa: BLE001
        return float("inf")


def _run_is_dead(run: dict) -> bool:
    """running 记录是否已成僵尸：心跳超时，或记录的进程已经不在了。"""
    hb = run.get("heartbeat_at") or run.get("started_at")
    if _age_sec(hb) > _HEARTBEAT_STALE_SEC:
        return True
    return not _pid_alive(run.get("pid"))


def _claim(stage: str, trigger: str) -> str | None:
    """抢占式写入 running：成功返回本次记录归属的 run_date，失败返回 None。

    为什么返回日期（2027-01-02）：任务可能跨零点才跑完（夜间休眠/长任务），
    _heartbeat/_finish 若用「此刻的 _today()」去写，会更新错行、原 run_date 的
    running 记录永远收不了尾。日期在抢占这一刻定死，整条生命周期都用它。

    僵尸判定交给调用方（tick / run_stage 都先过 _run_is_dead），这里只做
    「内存锁 + 落库」。原来的 3 小时 stale 兜底写在 SQL 里的
    julianday('now') - julianday(started_at)，而 started_at 存的是本地时间、
    julianday('now') 是 UTC，差 8 小时 = 实际要 11 小时才会接管，等于没有。
    """
    with _lock:
        if stage in _running:
            return None
        _running.add(stage)
    d = _today()
    con = _conn()
    try:
        # 跨进程保护（二期第七批）：daemon 在跑、旧 FastAPI 手动「运行」也可能触发同一
        # 环节。进程内 _running 拦不住 → 抢锁前先看库里今日 running 是否还活着（心跳/
        # 进程都在），活着就拒绝，避免两份脚本同时写同一个 fund_research.db。
        prev = con.execute(
            "SELECT status,pid,heartbeat_at,started_at FROM fund_pipeline_runs "
            "WHERE stage=? AND run_date=?", (stage, d)).fetchone()
        if prev and prev[0] == "running" and not _run_is_dead(
                {"status": prev[0], "pid": prev[1], "heartbeat_at": prev[2],
                 "started_at": prev[3]}):
            _release(stage)
            return None
        cur = con.execute(
            "INSERT INTO fund_pipeline_runs(stage,run_date,status,trigger,started_at,"
            "attempts,pid,heartbeat_at) VALUES (?,?,'running',?,?,1,NULL,?) "
            "ON CONFLICT(stage,run_date) DO UPDATE SET status='running',trigger=?,"
            "started_at=?,finished_at=NULL,error=NULL,duration_sec=NULL,pid=NULL,"
            # ⚠️ 手动跑不消耗自动重试额度（2026-11-16 踩的）：白天手动跑一次
            # 会写 attempts=1，晚上 21:00 首跑就是第 2 次、21:12 重试就是第 3 次，
            # 21:22 该重试时 attempts 已到 _MAX_ATTEMPTS，直接不跑了。
            # 手动是人在看，重置计数；自动重试才累加。
            "heartbeat_at=?,attempts=CASE WHEN ?='manual' THEN 1"
            " ELSE COALESCE(fund_pipeline_runs.attempts,0)+1 END",
            (stage, d, trigger, _now(), _now(), trigger, _now(), _now(), trigger),
        )
        con.commit()
        return d if cur.rowcount > 0 else None
    except Exception as e:  # noqa: BLE001
        logger.warning("抢占 %s 失败：%s", stage, e)
        _release(stage)
        return None
    finally:
        con.close()


def _heartbeat(stage: str, pid: int | None, day: str | None = None) -> None:
    con = _conn(timeout=15)
    try:
        con.execute(
            "UPDATE fund_pipeline_runs SET heartbeat_at=?,pid=? "
            "WHERE stage=? AND run_date=? AND status='running'",
            (_now(), pid, stage, day or _today()),
        )
        con.commit()
    except Exception as e:  # noqa: BLE001
        logger.warning("写心跳失败 %s：%s", stage, e)
    finally:
        con.close()


def _mark_interrupted(stage: str, reason: str) -> bool:
    """把卡住的 running 记录作废成 fail（不计为业务失败原因，但仍要重跑）。

    与 reset_stage 的区别：这个是调度器自己发现僵尸后自动做的，且会照常
    累加 fails_total、写 last_error，方便页面上看出「被打断过」。
    """
    con = _conn(timeout=15)
    try:
        cur = con.execute(
            "UPDATE fund_pipeline_runs SET status='fail',finished_at=?,error=?,"
            "detail=COALESCE(detail,'')||char(10)||? "
            "WHERE stage=? AND run_date=? AND status='running'",
            (_now(), reason[:2000], f"[自动接管] {reason}", stage, _today()),
        )
        con.commit()
        n = cur.rowcount
        if n:
            con.execute(
                "INSERT INTO fund_pipeline_state(stage,last_ok_at,last_fail_at,"
                "last_error,runs_total,fails_total) VALUES (?,NULL,?,?,0,1) "
                "ON CONFLICT(stage) DO UPDATE SET last_fail_at=excluded.last_fail_at,"
                "last_error=excluded.last_error,"
                "fails_total=fund_pipeline_state.fails_total+1",
                (stage, _now(), reason[:2000]),
            )
            con.commit()
    except Exception as e:  # noqa: BLE001
        logger.warning("作废僵尸任务失败 %s：%s", stage, e)
        return False
    finally:
        con.close()
    if n:
        logger.warning("基金管道 %s 心跳中断，已作废并准备重跑：%s", stage, reason)
    return bool(n)


def _sweep_orphan_runs() -> int:
    """启动时作废上一个容器生命周期留下的跨天 running 记录。

    病根：_finish 要等子进程退出后才写库，容器恰好在这两步之间重启，
    这条记录就永远停在 running。而 _derived_due 原先只比 last_ok_at，
    下游于是认定「上游从未更新」，nav_import 一天都不跑 ——
    2026-11-09 的净值入库就是这样被卡住的（脚本 00:03 已跑完 6668 行，
    容器 00:25 重启，记录永远 running）。

    今天的记录不在这里动：可能真有本进程的线程在跑，交给 tick 按心跳判定。
    """
    con = _conn(timeout=15)
    try:
        rows = con.execute(
            "SELECT stage, run_date, COALESCE(heartbeat_at, started_at) "
            "FROM fund_pipeline_runs WHERE status='running' AND run_date < ?",
            (_today(),),
        ).fetchall()
        if not rows:
            return 0
        for stage, rd, beat in rows:
            con.execute(
                "UPDATE fund_pipeline_runs SET status='fail',finished_at=?,error=?,"
                "detail=COALESCE(detail,'')||char(10)||? "
                "WHERE stage=? AND run_date=? AND status='running'",
                (_now(), "进程中断：容器重启/被杀，记录跨天残留，已作废",
                 f"[启动清理] {rd} 的 {stage} 最后一次心跳 {beat}，未见正常收尾",
                 stage, rd),
            )
        con.commit()
    except Exception as e:  # noqa: BLE001
        logger.warning("启动清理跨天残留失败：%s", e)
        return 0
    finally:
        con.close()
    logger.warning("基金管道启动清理：作废 %d 条跨天残留 running（%s）",
                   len(rows), ", ".join(f"{s}@{r}" for s, r, _ in rows))
    return len(rows)


def _release(stage: str) -> None:
    with _lock:
        _running.discard(stage)


def _finish(stage: str, ok: bool, detail: str, rows: int | None,
            error: str, t0: float, day: str | None = None) -> None:
    dur = round(time.time() - t0, 1)
    d = day or _today()
    con = _conn()
    try:
        con.execute(
            "UPDATE fund_pipeline_runs SET status=?,finished_at=?,duration_sec=?,"
            "rows=?,detail=?,error=? WHERE stage=? AND run_date=?",
            ("ok" if ok else "fail", _now(), dur, rows,
             (detail or "")[-8000:], (error or "")[:2000], stage, d),
        )
        con.execute(
            "INSERT INTO fund_pipeline_state(stage,last_ok_at,last_fail_at,last_error,"
            "runs_total,fails_total) VALUES (?,?,?,?,1,?) "
            "ON CONFLICT(stage) DO UPDATE SET "
            "  last_ok_at = COALESCE(excluded.last_ok_at, fund_pipeline_state.last_ok_at),"
            "  last_fail_at = COALESCE(excluded.last_fail_at, fund_pipeline_state.last_fail_at),"
            "  last_error = excluded.last_error,"
            "  runs_total = fund_pipeline_state.runs_total + 1,"
            "  fails_total = fund_pipeline_state.fails_total + excluded.fails_total",
            (stage, _now() if ok else None, None if ok else _now(),
             None if ok else (error or "")[:2000], 0 if ok else 1),
        )
        con.commit()
    except Exception as e:  # noqa: BLE001
        logger.warning("写运行结果失败 %s：%s", stage, e)
    finally:
        con.close()
    _release(stage)
    if not ok:
        _alert_fail(stage, (STAGE_MAP.get(stage) or {}).get("label", stage),
                    error, detail)


# ------------------------------------------------------------------ 告警
def _send_alert(subject: str, body_lines: list[str], dedup_key: str) -> dict:
    """走平台已有的邮件通道（data/notify_channels.json）；未配置就静默返回。"""
    if not _ALERT_ON:
        return {"ok": False, "skipped": True, "reason": "告警开关关闭"}
    try:
        from app.database import SessionLocal
        from app.services.mailer import send_email_html

        rows = "".join(
            f"<tr><td style='padding:4px 10px 4px 0;color:#666;white-space:nowrap;"
            f"vertical-align:top'>{k}</td>"
            f"<td style='padding:4px 0;font-family:ui-monospace,Menlo,monospace'>{v}</td></tr>"
            for k, v in (ln.split("｜", 1) if "｜" in ln else ("", ln) for ln in body_lines)
        )
        html = (
            "<div style='font:13px/1.7 -apple-system,BlinkMacSystemFont,\"PingFang SC\","
            "sans-serif;color:#222'>"
            f"<div style='font-size:15px;font-weight:600;margin-bottom:10px'>{subject}</div>"
            f"<table style='border-collapse:collapse'>{rows}</table>"
            "<div style='margin-top:14px;color:#888;font-size:12px'>"
            "基金数据管道 · 独立库 fund_research.db</div></div>"
        )
        db = SessionLocal()
        try:
            return send_email_html(db, subject, html, dedup_key=dedup_key)
        finally:
            db.close()
    except Exception as e:  # noqa: BLE001
        logger.warning("告警发送失败（%s）：%r", dedup_key, e)
        return {"ok": False, "error": repr(e)[:200]}


def _alert_fail(stage: str, label: str, error: str, detail: str) -> None:
    """环节失败 → 立刻告警。同一环节同一天只发一次。"""
    d = _today()
    tail = "\n".join((detail or "").strip().splitlines()[-12:]) or "（无输出）"
    _send_alert(
        f"[基金管道] {label} 执行失败 · {d}",
        [
            f"环节｜{label}（{stage}）",
            f"日期｜{d}",
            f"错误｜{error or '未返回错误信息'}",
            f"输出｜\n<pre style='margin:4px 0;padding:8px;background:#f6f6f6;"
            f"border-radius:4px;font-size:12px;white-space:pre-wrap'>{tail}</pre>",
            "处置｜数据中心 → 数据管道 → 基金数据管道，点该环节「运行」重试；"
            "若显示运行中卡住，点「重置」再重试",
        ],
        f"fund_pipeline_fail:{stage}:{d}",
    )
    logger.warning(
        "基金管道 %s 失败告警已发出｜错误：%s｜输出尾部：%s",
        stage, (error or "未返回错误信息")[:200],
        (tail.replace("\n", " ⏎ ")[-400:] or "（无输出）"),
    )


def _alert_missed(stage: str, label: str, run_at: str) -> None:
    """该跑却没跑（连启动都没有）→ 告警。这是调度器最危险的失效模式：
    不报错、不写失败记录，页面上只是「未跑」，只有人工看才发现。"""
    d = _today()
    _send_alert(
        f"[基金管道] {label} 到点未触发 · {d}",
        [
            f"环节｜{label}（{stage}）",
            f"应跑时点｜{run_at}",
            f"当前状态｜过点 {_OVERDUE_GRACE_MIN} 分钟仍未启动，且无失败记录",
            "可能原因｜后端容器未运行 / 调度线程已停 / 依赖上游一直没成功",
            "处置｜数据中心 → 数据管道，确认「调度已启用」与「巡检」时间在走；"
            "再点该环节「运行」手动补跑",
        ],
        f"fund_pipeline_missed:{stage}:{d}",
    )
    logger.warning("基金管道 %s 未触发告警已发出", stage)



# ------------------------------------------------------------------ 执行
def _parse_rows(out: str) -> int | None:
    """从脚本输出里捞「本次 N 行 / 明细 N 行 / 落库 N 行」这类自报数。"""
    import re
    pats = (
        # 顺序即优先级：先认「落库/新增」这类产出数，再退到「明细」这种输入数。
        # 否则穿透会报出 641 万（那是读进来的明细行），而真正落库的是 4.4 万。
        r"落库\s*(\d[\d,]*)\s*行",
        r"新增\s*(\d[\d,]*)\s*行",
        r"明细\s*(\d[\d,]*)\s*行",
        r"本次\s*\d+\s*只\s*/\s*(\d[\d,]*)\s*行",
        (r"(\d[\d,]*)\s*行行业明细"),
    )
    for p in pats:
        m = re.findall(p, out or "")
        if m:
            try:
                return int(m[-1].replace(",", ""))
            except Exception:  # noqa: BLE001
                continue
    return None


def _latest_period(d: date | None = None) -> str:
    """按今天推算「理应已披露完的最新报告期」。

    监管截止日：一季报 4/30、中报 8/31、三季报 10/31、年报次年 4/30。
    这里取已过截止日的最近一期，用于给增量抓取命名（holdings_20260930.csv）。
    """
    d = d or date.today()
    cands = [
        (date(d.year, 4, 30), f"{d.year}0331"),
        (date(d.year, 8, 31), f"{d.year}0630"),
        (date(d.year, 10, 31), f"{d.year}0930"),
        # 年报（次年 4/30 前披露完）对应的是「上一年的 1231」期。
        # 原来写成 date(d.year - 1, 4, 30) → 每年 1 月 1 日就误判 20261231 已披露完，
        # 2027-01-01 正是因此触发了对未披露年报期的全量抓取（12204 只跑 3.4h 超时）。
        (date(d.year, 4, 30), f"{d.year - 1}1231"),
    ]
    ok = [p for dl, p in cands if dl <= d]
    # 1 月~4 月下旬空窗期：年报还没披露完，最新已披露完的是上一年三季报。
    return max(ok) if ok else f"{d.year - 1}0930"


def _holdings_args() -> list[str] | None:
    """持仓增量抓取参数：每个报告期一个独立 CSV + 独立进度文件。

    为什么不复用 holdings_raw.csv：progress.json 记录的是「这只基金抓过」，
    不清空就永远抓不到新一期。按报告期分文件后，新一期天然是空进度 → 全量跑
    一遍；老期次的文件已经存在就直接跳过，不会每天重跑 1.2 万只。
    """
    period = _latest_period()
    out = f"holdings_{period}.csv"
    path = Path(os.getenv("QUANT_HOLDINGS_DIR", "/data/holdings")) / out
    # 完成判定用脚本写出的 .done 标记：只看「文件 >1MB」会把超时中断的残缺文件
    # （2027-01-01 只抓了 6800/12204 只、38MB）误判成已完成，之后永远不再补。
    if path.with_suffix(".done").exists():
        return None      # 该期已抓完
    # 只抓当期（since=until=period），避免把全年各期重复写进同一份期次文件；
    # 进度文件按 --out 隔离，脚本自动断点续传，因此不再传 --reset-done
    # （旧逻辑每次清空 done → 每次重跑从头开始并重复 append）。
    return ["--since", period, "--until", period, "--out", out]


def _csrc_args() -> list[str]:
    return ["--workers", "5", "--years", f"2015-{date.today().year}"]


def _fof_args() -> list[str]:
    return ["--kinds", "H1,FY", "--workers", "3", "--retry-fail",
            "--years", f"2019-{date.today().year}"]


_ARGS_FN = {
    "holdings": _holdings_args,
    "csrc": _csrc_args,
    "fof": _fof_args,
}


def _build_args(st: dict) -> list[str] | None:
    """返回脚本参数；返回 None 表示本环节今天无需运行。"""
    fn = _ARGS_FN.get(st["key"])
    if fn:
        return fn()
    return [a for a in (st.get("args") or []) if a != ""]


def run_stage(key: str, force: bool = False, trigger: str = "manual",
              wait: bool = False) -> dict:
    """执行单个环节。wait=True 同步返回结果（应急接口用），否则丢线程。"""
    st = STAGE_MAP.get(key)
    if not st:
        return {"ok": False, "error": f"未知环节 {key}"}

    if not force:
        prev = _today_run(key)
        if _done_after_slot(prev, st["hour"], st["minute"]):
            return {"ok": True, "skipped": True,
                    "reason": f"今天 {st['hour']:02d}:{st['minute']:02d} 之后已成功，跳过"}

    run_day = _claim(key, trigger)
    if not run_day:
        return {"ok": False, "error": "该环节正在运行（或抢占失败）"}

    def _job():
        t0 = time.time()
        script = SCRIPTS / st["script"]
        if not script.exists():
            _finish(key, False, "", None, f"脚本不存在：{script}", t0, run_day)
            return
        try:
            extra = _build_args(st)
        except Exception as e:  # noqa: BLE001
            _finish(key, False, "", None, f"构建参数失败：{e!r}", t0, run_day)
            return
        if extra is None:
            _finish(key, True, "本报告期已抓取，跳过", 0, "", t0, run_day)
            logger.info("基金管道 %s 跳过：本报告期数据已存在", key)
            return
        args = [sys.executable, str(script)] + list(extra)
        env = dict(os.environ)
        env.setdefault("PYTHONUNBUFFERED", "1")
        env.setdefault("PYTHONPATH", "/app")
        logger.info("基金管道启动 %s（%s）：%s", key, st["label"], " ".join(args[1:]))
        # 输出重定向到临时文件而不是 PIPE：脚本动辄打几千行，PIPE 不读会写满
        # 缓冲区把子进程堵死；临时文件还能让心跳线程独立于子进程存活。
        tmp = tempfile.TemporaryFile(mode="w+b")
        timeout = st["timeout"]
        try:
            p = subprocess.Popen(args, cwd=str(SCRIPTS.parent), env=env,
                                 stdout=tmp, stderr=subprocess.STDOUT)
            deadline = time.time() + timeout
            last_hb = 0.0
            timed_out = False
            while True:
                if p.poll() is not None:
                    break
                now = time.time()
                if now > deadline:
                    timed_out = True
                    p.kill()
                    p.wait(timeout=30)
                    break
                if now - last_hb >= _HEARTBEAT_SEC:
                    _heartbeat(key, p.pid, run_day)
                    last_hb = now
                time.sleep(2)
            tmp.seek(0, os.SEEK_END)
            size = tmp.tell()
            tmp.seek(max(0, size - 256 * 1024))
            out = tmp.read().decode("utf-8", "replace")
            tail = "\n".join(out.strip().splitlines()[-_DETAIL_LINES:])
            if timed_out:
                _finish(key, False, tail, _parse_rows(out), f"超时 {timeout}s", t0, run_day)
                logger.warning("基金管道 %s 超时 %ss，已终止", key, timeout)
            else:
                ok = p.returncode == 0
                err = "" if ok else f"exit={p.returncode}"
                chk = _POSTCHECK.get(key)
                if ok and chk is not None:
                    try:
                        passed, why = chk()
                    except Exception as e:  # noqa: BLE001
                        passed, why = False, f"断言本身出错 {type(e).__name__}: {e}"
                    if not passed:
                        ok = False
                        err = f"数据未就绪：{why}"
                _finish(key, ok, tail, _parse_rows(out), err, t0, run_day)
                logger.info("基金管道 %s %s，%.1fs%s", key, "完成" if ok else "失败",
                            time.time() - t0, f"（{err}）" if err else "")
        except Exception as e:  # noqa: BLE001
            _finish(key, False, "", None, repr(e)[:800], t0, run_day)
            logger.warning("基金管道 %s 异常：%r", key, e)
        finally:
            tmp.close()

    if wait:
        _job()
        return {"ok": True, "stage": key, "done": True, "result": _day_run(key, run_day)}
    threading.Thread(target=_job, name=f"fund-{key}", daemon=True).start()
    return {"ok": True, "stage": key, "started": True}


def reset_stage(key: str, reason: str = "人工重置") -> dict:
    """把今天卡在 running 的记录作废，让「运行」能立刻重新触发。

    为什么还需要它：心跳自愈（_mark_interrupted）大约 4 分钟一轮，遇到
    「心跳还在更新但脚本其实已经死循环」这类情况仍需人工一键作废。

    安全边界：本进程内真有活线程时**拒绝重置**，避免同一环节跑两份、
    双双写同一个库。
    """
    st = STAGE_MAP.get(key)
    if not st:
        return {"ok": False, "error": f"未知环节 {key}"}
    with _lock:
        if key in _running:
            return {"ok": False,
                    "error": "该环节本进程内仍在运行，不能重置（等它结束或等超时）"}
    # 跨进程（二期第七批）：daemon 里真在跑的环节同样拒绝重置 —— 只改 DB 状态的话
    # daemon 的子进程跑完还会把 ok 写回来，期间别的入口还能再跑一份。
    prev = _today_run(key)
    if prev and prev.get("status") == "running" and not _run_is_dead(prev):
        return {"ok": False,
                "error": f"该环节仍在运行（pid={prev.get('pid')} 心跳 {prev.get('heartbeat_at')}），不能重置"}
    d = _today()
    con = _conn()
    try:
        cur = con.execute(
            "UPDATE fund_pipeline_runs SET status='fail',finished_at=?,error=?,detail=?,"
            "pid=NULL WHERE stage=? AND run_date=? AND status='running'",
            (_now(), reason, "人工重置：原 running 记录作废（未产生有效输出）", key, d),
        )
        con.commit()
        n = cur.rowcount
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"重置失败：{e!r}"[:300]}
    finally:
        con.close()
    if n:
        logger.warning("基金管道 %s 已人工重置", key)
    return {"ok": True, "stage": key, "reset": bool(n),
            "message": "已重置，可重新运行" if n else "今日没有卡住的运行记录"}


# ------------------------------------------------------------------ 触发判定
def _in_disclosure_window(d: date | None = None) -> bool:
    d = d or date.today()
    for (m1, d1), (m2, d2) in _DISCLOSURE_WINDOWS:
        if (d.month, d.day) >= (m1, d1) and (d.month, d.day) <= (m2, d2):
            return True
    return False


def _is_trading_day(d: date | None = None) -> bool:
    try:
        from app.core.trading_calendar import is_trading_day
        return is_trading_day(d or date.today())
    except Exception:  # noqa: BLE001
        d = d or date.today()
        return d.weekday() < 5


def _passed_today(hour: int, minute: int) -> bool:
    now = datetime.now()
    return (now.hour, now.minute) >= (hour, minute)


def _expected_nav_date(now: datetime | None = None) -> date:
    """此刻「应该已经有的」最新净值日。

    净值当晚 20:00~23:00 陆续公布，20:00 前要求当天就是不合理的。
    """
    now = now or datetime.now()
    d = now.date()
    if _is_trading_day(d) and now.hour >= 20:
        return d
    for _ in range(12):
        d -= timedelta(days=1)
        if _is_trading_day(d):
            return d
    return d


_NAV_CSV = Path(os.getenv("QUANT_NAV_CSV", "/data/research/nav_raw.csv"))


def _csv_last_nav_date(path: Path, tail_bytes: int = 3_000_000) -> str | None:
    """从 nav_raw.csv 尾部扫出最大 nav_date（YYYYMMDD）。

    文件 1160 万行、按基金分组（不是按日期排序），全量读太贵；
    尾部 3MB 覆盖最后一批基金的完整历史，取最大值仍是全局最新的那天。
    """
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - tail_bytes))
            chunk = f.read().decode("utf-8", "replace")
    except OSError:
        return None
    best = ""
    for line in chunk.splitlines():
        parts = line.split(",")
        if len(parts) >= 2:
            d = parts[1].strip()
            if len(d) == 8 and d.isdigit() and d > best:
                best = d
    return best or None


def _postcheck_nav() -> tuple[bool, str]:
    """nav 环节的断言：**CSV** 里有没有追平「应该有」的那天。

    ⚠️ nav 只负责「源端 → CSV」，CSV → 库是 nav_import 那一步（20 分钟后）。
    第一版这里查的是 fund_nav_daily，于是永远显示「净值只到上周五」——
    2026-11-16 21:00 首跑明明已采到 6658 行，照样被判失败。
    断言必须站在**该环节自己的产出**上，不能跨阶段看下游。
    """
    target = _expected_nav_date()
    got = _csv_last_nav_date(_NAV_CSV)
    if not got:
        return False, f"{_NAV_CSV.name} 读不到或为空"
    want = target.strftime("%Y%m%d")
    if got >= want:
        return True, ""
    return False, f"净值只到 {got}，应为 {want}（源端可能还没全公布/网络失败）"


def _postcheck_nav_import() -> tuple[bool, str]:
    """nav_import 环节的断言：**库**里有没有追平 —— 数据真正可用的时刻。

    为什么这条必须存在（2026-11-16）：nav 原来排 19:40，那时净值还没公布，
    脚本抓回前一天的数，**exit code 全是 0**，调度器记 ok，页面绿了两个月。
    「进程成功」不等于「数据到齐」，和 runner 里 sync_duckdb / compute_factors
    那两条后置断言同一个道理。

    不追平就判失败 → 10 分钟后重试（_MAX_ATTEMPTS=3），三次都不到等次日
    LOOKBACK=3 天回看补。宁可红一次，也不要绿着骗自己。
    """
    target = _expected_nav_date()
    con = _conn(timeout=15)
    try:
        v = con.execute("SELECT MAX(nav_date) FROM fund_nav_daily").fetchone()[0]
    except Exception as e:  # noqa: BLE001
        return False, f"查净值失败 {type(e).__name__}: {e}"
    finally:
        con.close()
    if not v:
        return False, "fund_nav_daily 空表"
    got = str(v)[:10].replace("-", "")
    want = target.strftime("%Y%m%d")
    if got >= want:
        return True, ""
    return False, f"净值只到 {got}，应为 {want}（源端还没出齐）"


# 环节跑完的后置断言表（进程 exit=0 之外还要看数据事实）
_POSTCHECK = {"nav": _postcheck_nav, "nav_import": _postcheck_nav_import}


def _derived_due(st: dict, states: dict[str, dict]) -> bool:
    """派生环节：上游有新动静就重算。

    判定用「上游最近一次运行时间」（含失败/中断），而不是 last_ok_at：
    上游被打断时根本没写 ok 记录，用 last_ok_at 会让下游永远等不到。
    而派生环节本身幂等（CSV→库是 INSERT OR REPLACE、穿透是全量重写），
    多跑一次几秒，漏跑却是一整天的数据滞后 —— 这笔账很划算。
    """
    me = states.get(st["key"], {}).get("last_ok_at")
    for up in st.get("depends") or []:
        u = states.get(up, {})
        up_at = u.get("last_run_at") or u.get("last_ok_at")
        if not up_at:
            continue
        if not me or up_at > me:
            return True
    return False


def _behind_schedule(st: dict) -> bool:
    """窗口外判断「是否欠账」：本期该拿的数据还没落地。

    为什么需要：披露环节原先只在窗口内触发（4/15–4/30、8/15–8/31、
    10/15–10/31、3/15–3/31）。一旦容器在窗口期停机，或窗口过了才发现没抓，
    这次欠账就要等到下一个窗口才可能被补 —— 最长 5 个月。2026-11-08 就是
    这个情况：Q3 窗口 10/31 已过 8 天，持仓停在 2025-12-31，只能人工补。

    现在改成「窗口外也自愈」：只要本期该有的文件还没落地（_holdings_args
    返回参数而非 None），就允许触发。已经抓过的期次文件存在 → 返回 None →
    照旧不跑，不会因为这条放宽而每天重抓一万两千只。
    """
    if st["key"] == "holdings":
        try:
            return _holdings_args() is not None
        except Exception:  # noqa: BLE001
            return False
    return False


def _should_run_today(st: dict, states: dict[str, dict],
                      day: date | None = None) -> bool:
    """这一天是否该跑这个环节（只看日历/上游，不看是否已跑）。

    day 默认今天；跨日补跑（_catch_up_prev_day）会传昨天做同一套判定。
    """
    d = day or date.today()
    # every_day：与行情无关的估值类环节（持仓补齐 / 行业穿透），周末节假日照跑。
    if st.get("every_day"):
        return True
    if st["kind"] == "collect":
        on = st.get("on", "daily")
        if on == "disclosure" and not _in_disclosure_window(d):
            return _behind_schedule(st)
        if on == "daily" and not _is_trading_day(d):
            return False
        return True
    # 派生环节默认「上游变了才跑」；但显式声明 on=daily 的（如持仓穿透，
    # 其结构可信度按天衰减）必须每天重算，否则估计值会僵在披露日。
    if st.get("on") == "daily":
        return _is_trading_day(d)
    return _derived_due(st, states)


def _overdue(st: dict) -> bool:
    """过点超过宽限期 —— 用来区分「还没到点」和「到点了没动」。"""
    now = datetime.now()
    due = now.replace(hour=st["hour"], minute=st["minute"],
                      second=0, microsecond=0)
    return (now - due).total_seconds() > _OVERDUE_GRACE_MIN * 60


def _retry_due(run: dict) -> bool:
    """距上次失败/中断是否已过重试冷却期。"""
    return _age_sec(run.get("finished_at") or run.get("started_at")) >= _RETRY_DELAY_SEC


def _upstream_busy(st: dict) -> bool:
    """上游正在本进程里跑 → 本轮先别动。

    典型场景：holdings 正在重写 holdings_*.csv，穿透此刻去读会读到写了一半的
    文件，算出一份错的行业暴露。等两分钟下一轮再跑，代价远小于脏数据。
    """
    for up in st.get("depends") or []:
        if up in _running:
            return True
    return False


def tick() -> list[str]:
    """扫一遍，返回本轮触发的环节。"""
    started: list[str] = []
    if time.time() - _boot_at < _STARTUP_GRACE:
        return started
    states = _load_states()
    for st in STAGES:
        key = st["key"]
        if not _passed_today(st["hour"], st["minute"]):
            continue
        prev = _today_run(key)
        if _done_after_slot(prev, st["hour"], st["minute"]):
            continue
        # 到这里说明「今天没有在槽位后成功过」。注意 prev 可能是白天手动跑的
        # ok 记录 —— 那是旧数据，不能挡住晚间这次，继续往下触发。
        # —— 僵尸 running 自愈（2026-11-09）——
        # 容器重启/进程被杀后，库里留着 running 而内存里 _running 早空了。
        # 这里靠心跳判断死活：真死了就作废并当失败处理，继续往下走重试逻辑；
        # 本进程还在跑的（key in _running）一律不动。
        took_over = False
        if prev and prev["status"] == "running":
            if key in _running:
                continue
            if not _run_is_dead(prev):
                continue
            _mark_interrupted(
                key,
                f"心跳止于 {prev.get('heartbeat_at') or prev.get('started_at')}，"
                f"进程已不存在（容器重启/被杀），自动作废并重跑")
            prev = _today_run(key)
            took_over = True
        if not _should_run_today(st, states):
            continue
        if _upstream_busy(st):
            continue
        trigger = "schedule"
        if prev and prev["status"] == "fail":
            attempts = prev.get("attempts") or 1
            if attempts >= _MAX_ATTEMPTS:
                continue          # 今天的次数用完了，交给人工
            if not took_over and not _retry_due(prev):
                continue          # 冷却中，下一轮再看
            trigger = "retry"
        elif prev is None and _overdue(st):
            # 到点了、该跑、却连一条运行记录都没有 → 主动告警（每天每环节一次）。
            # prev.status == fail 的情况上面已经走过重试，不再重复轰炸。
            _alert_missed(key, st["label"], f"{st['hour']:02d}:{st['minute']:02d}")
        try:
            r = run_stage(key, force=False, trigger=trigger)
            if r.get("started"):
                started.append(key)
        except Exception as e:  # noqa: BLE001
            logger.warning("触发 %s 失败：%r", key, e)
    # 跨日补齐：上一自然日到点该跑却没成功的环节（夜间休眠/停机跨过槽位）
    try:
        started += _catch_up_prev_day(states, skip=set(started))
    except Exception as e:  # noqa: BLE001
        logger.warning("昨日补跑扫描异常：%r", e)
    return started


def _catch_up_prev_day(states: dict[str, dict] | None = None,
                       skip: set[str] | None = None) -> list[str]:
    """上一自然日到点应跑却未成功的环节，醒来后立刻补跑（记录落在今天）。

    为什么需要（2027-01-01 实测）：Mac 23:17 Idle Sleep 冻结容器，23:20 的
    fof_check、23:30 的 fof_diagnosis 还没到点就跨日了；醒来后 tick 只看今天
    （槽位未到），昨天欠的环节永远不会再跑，23:50 日终核对只能判失败。
    按同一套 due 判定对昨天重算：昨天该跑、却没有「槽位后 ok」的，今天立刻以
    trigger='catchup' 补跑；attempts 照常计数（最多 _MAX_ATTEMPTS）。
    人工今天已补过的（今天有 ok / running 记录）不再重复。
    """
    yday = date.today() - timedelta(days=1)
    ystr = yday.isoformat()
    states = states if states is not None else _load_states()
    started: list[str] = []
    skip = skip or set()
    for st in STAGES:
        key = st["key"]
        if key in skip:
            continue
        prev_y = _day_run(key, ystr)
        if _done_after_slot(prev_y, st["hour"], st["minute"], day=ystr):
            continue
        try:
            if not _should_run_today(st, states, yday):
                continue
        except Exception:  # noqa: BLE001
            continue
        prev_t = _today_run(key)
        if prev_t:
            if prev_t["status"] in ("ok", "running"):
                continue
            if prev_t["status"] == "fail":
                if (prev_t.get("attempts") or 1) >= _MAX_ATTEMPTS:
                    continue
                if not _retry_due(prev_t):
                    continue
        if _upstream_busy(st):
            continue
        try:
            r = run_stage(key, force=True, trigger="catchup")
            if r.get("started"):
                started.append(key)
        except Exception as e:  # noqa: BLE001
            logger.warning("补跑昨日 %s 失败：%r", key, e)
    return started


def _loop() -> None:
    while True:
        try:
            with _lock:
                _status["last_tick"] = _now()
            if _is_paused():
                with _lock:
                    _status["current"] = None
            else:
                got = tick()
                if got:
                    logger.info("本轮触发：%s", "、".join(got))
                with _lock:
                    _status["current"] = None
        except Exception as e:  # noqa: BLE001
            logger.warning("基金管道巡检异常：%r", e)
        time.sleep(_CHECK_INTERVAL)


def _is_paused() -> bool:
    """暂停标志：内存 + 文件（daemon 与旧 FastAPI 应急接口跨进程共享）。"""
    return _paused or PAUSE_FLAG.exists()


def set_paused(paused: bool) -> dict:
    """暂停/恢复自动巡检。

    用途：手工补历史数据、或排查某个环节时，不希望调度器在旁边自动触发
    派生环节抢同一个库的写锁。暂停只停「自动触发」，手动「运行」照常可用 ——
    应急时人永远优先于钟。
    """
    global _paused
    _paused = bool(paused)
    try:
        if _paused:
            PAUSE_FLAG.write_text(_now())
        elif PAUSE_FLAG.exists():
            PAUSE_FLAG.unlink()
    except Exception as e:  # noqa: BLE001
        logger.warning("写暂停标志失败：%r", e)
    logger.warning("基金管道巡检已%s", "暂停" if _paused else "恢复")
    return {"ok": True, "paused": _paused}


# ------------------------------------------------------------------ 对外
def _read_runtime() -> dict:
    """容器内 daemon 写的运行态（/tmp/quant_fund_runtime.json）。"""
    try:
        return json.loads(RUNTIME_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _daemon_alive(rt: dict | None = None) -> bool:
    """daemon 存活判定：pid 在 + /proc cmdline 确实是 legacy_fund_daemon.py
    （容器重启后 /tmp runtime 文件还在，旧 pid 可能被 uvicorn 等复用，光 kill(pid,0) 会误判）。"""
    rt = rt if rt is not None else _read_runtime()
    pid = rt.get("pid")
    if not pid:
        return False
    try:
        cmd = Path(f"/proc/{int(pid)}/cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return False
    return "legacy_fund_daemon.py" in cmd


def _stage_running(key: str, run: dict | None) -> bool:
    """本进程线程在跑，或（跨进程）库里今日 running 记录仍活着（心跳/进程在）。"""
    if key in _running:
        return True
    if run and run.get("status") == "running":
        return not _run_is_dead(run)
    return False


def get_status() -> dict:
    """给监控页用：每个环节的定义 + 今天状态 + 历史累计 + 库内数据新鲜度。"""
    states = _load_states()
    out = []
    for st in STAGES:
        run = _today_run(st["key"])
        s = states.get(st["key"], {})
        out.append({
            "key": st["key"], "label": st["label"], "kind": st["kind"],
            "desc": st.get("desc", ""), "on": st.get("on", ""),
            "depends": st.get("depends") or [],
            "run_at": f"{st['hour']:02d}:{st['minute']:02d}",
            "timeout": st["timeout"],
            "today_status": (run or {}).get("status"),
            "today_started": (run or {}).get("started_at"),
            "today_finished": (run or {}).get("finished_at"),
            "today_duration": (run or {}).get("duration_sec"),
            "today_rows": (run or {}).get("rows"),
            "today_error": (run or {}).get("error"),
            "today_detail": (run or {}).get("detail"),
            "today_attempts": (run or {}).get("attempts"),
            "today_heartbeat": (run or {}).get("heartbeat_at"),
            "last_ok_at": s.get("last_ok_at"),
            "last_fail_at": s.get("last_fail_at"),
            "last_error": s.get("last_error"),
            "runs_total": s.get("runs_total", 0),
            "fails_total": s.get("fails_total", 0),
            "running": _stage_running(st["key"], run),
        })
    with _lock:
        base = dict(_status)
    if os.getenv("QUANT_DUCKDB_COMPAT") == "1":
        # 二期第七批：巡检线程已迁出（容器内常驻 daemon 复用本模块 tick），从 runtime
        # 文件还原「是否在跑 / 何时启动 / 最近一轮巡检」给监控页与任务中心。
        rt = _read_runtime()
        alive = _daemon_alive(rt)
        base.update({
            "enabled": alive,
            "started_at": rt.get("started_at") if alive else None,
            "last_tick": rt.get("last_tick") if alive else None,
            "current": None,
        })
    base.update({
        "stages": out,
        "paused": _is_paused(),
        "in_disclosure_window": _in_disclosure_window(),
        "is_trading_day": _is_trading_day(),
        "data": _data_freshness(),
    })
    return base


def _data_freshness() -> dict:
    """独立库各产出的最新日期与行数 —— 页面判断「数据到底新不新」的依据。"""
    probes = {
        "fund_nav_daily": ("fund_nav_daily", "nav_date"),
        "fund_hold_coverage": ("fund_hold_coverage", "end_date"),
        "fund_industry_exposure": ("fund_industry_exposure", "end_date"),
        "fund_csrc_industry": ("fund_csrc_industry", "end_date"),
        "fund_fof_holdings": ("fund_fof_holdings", "end_date"),
        "fund_fof_penetration": ("fund_fof_penetration", "end_date"),
        "fund_industry_regression": ("fund_industry_regression", "end_date"),
    }
    con = _conn(timeout=15)
    out: dict[str, dict] = {}
    try:
        for name, (table, col) in probes.items():
            try:
                r = con.execute(
                    f"SELECT count(*), MAX({col}) FROM {table}").fetchone()
                out[name] = {"rows": int(r[0] or 0), "latest": r[1]}
            except Exception:  # noqa: BLE001
                out[name] = {"rows": 0, "latest": None}
    finally:
        con.close()
    return out


def run_all_missing(trigger: str = "manual") -> dict:
    """应急：把今天还没成功的环节按依赖顺序跑一遍（同步，供接口用）。"""
    res = []
    for st in STAGES:
        prev = _today_run(st["key"])
        if prev and prev["status"] == "ok":
            res.append({"stage": st["key"], "skipped": True})
            continue
        # 上游未成功就跳过，避免用旧数据算出错结果
        bad = [u for u in (st.get("depends") or [])
               if not (_today_run(u) or {}).get("status") == "ok"]
        if bad:
            res.append({"stage": st["key"], "skipped": True,
                        "reason": f"上游未完成：{','.join(bad)}"})
            continue
        run_stage(st["key"], force=True, trigger=trigger)
        res.append({"stage": st["key"], "started": True})
    return {"ok": True, "results": res}


def _mark_running_interrupted_on_exit() -> None:
    """进程正常退出（docker stop / compose up -d 重建）时，把在跑的环节标掉。

    容器收到 SIGTERM 后 uvicorn 会优雅退出，atexit 随之执行；这样下次启动
    的巡检不必等心跳超时（4 分钟）就能直接重跑。
    """
    try:
        for key in list(_running):
            _mark_interrupted(key, "调度器进程退出（容器停止/重启），本次运行作废")
    except Exception as e:  # noqa: BLE001
        logger.warning("退出清理失败：%r", e)


def start_fund_scheduler(enabled: bool = True) -> None:
    global _thread, _boot_at
    init_db()
    _boot_at = time.time()
    if os.getenv("QUANT_DUCKDB_COMPAT") == "1":
        # 二期第七批：基金管道巡检迁出旧 FastAPI 进程 —— 新中心 daily_fund_daemon
        # （19:50/22:00）用 --step ensure 拉起并保活容器内常驻 legacy_fund_daemon.py
        # （复用本模块 tick/STAGES/告警）；daily_fund_verify（23:50）核对当日环节。
        # 旧页面手动「运行/重置/暂停」仍通过本模块操作同一状态库（跨进程锁见 _claim）。
        logger.info("旧基金调度器线程已停用（QUANT_DUCKDB_COMPAT=1）：由新中心 daily_fund_daemon 守护容器内 daemon")
        _status["enabled"] = False
        return
    atexit.register(_mark_running_interrupted_on_exit)
    # 先把上一辈子遗留的跨天 running 清掉，再开始巡检：
    # 否则下游环节会因为「上游没有 ok 记录」而一整天不跑。
    _sweep_orphan_runs()
    with _lock:
        _status["enabled"] = enabled
        _status["started_at"] = _now()
    if not enabled:
        logger.info("基金管道调度器未启用（QUANT_FUND_SCHEDULE!=1）")
        return
    if _thread and _thread.is_alive():
        return
    _thread = threading.Thread(target=_loop, name="fund-scheduler", daemon=True)
    _thread.start()
    logger.info("基金管道调度器已启动：%d 个环节，每 %ds 巡检，披露窗口=%s",
                len(STAGES), _CHECK_INTERVAL, _in_disclosure_window())
