"""quant-mcp：把 quant-platform 的只读接口包成模型可调用的工具。

设计边界（写死在代码里，不靠自觉）：

  · **不查库**：只走 HTTP /api/v1/*。库是平台的，双写会让 SQLite 真损坏。
  · **不算指标**：超额、t 值、回撤全部来自平台返回值，这里只做字段整理。
    任何「顺手算一下」都会让口径分叉 —— 平台上已经有一套 PIT 和复权逻辑。
  · **不重试**：失败原样返回 ok=false。重试由 workflow 决定，避免雪崩。
  · **每个结果带 source + as_of + missing**：模型能看见「这是哪个接口、什么时候
    取的、缺什么」，才可能在回答里如实说「没查到」。

24 个工具：22 个只读、零副作用（另外 2 个是写操作，走审批）。
写操作（create_paper_task / propose_card_transition）必须带审批令牌。

自检：
    python3 agent/quant_mcp.py --selftest    # 全部工具逐个调通 + 耗时
    python3 agent/quant_mcp.py --check-urls  # 路径与 /openapi.json 逐一核对
    python3 agent/quant_mcp.py               # stdio 启动（给 dsh 用）
"""

from __future__ import annotations

import sys
import time

from mcp.server.mcpserver import MCPServer

import actions
from platform_api import API_BASE, dumps, err, get, ok, openapi_paths, post

mcp = MCPServer(
    "quant-mcp",
    version="0.1.0",
    instructions=(
        "量化投研平台的事实接口。所有工具只读、返回 JSON。"
        "回答里引用的每个数字都必须来自某次工具调用的 data，"
        "并写明 source 与 as_of；missing 非空时必须把它写进「没查到」。"
    ),
)


# ─────────────────────────── 工具实现 ───────────────────────────
# 纯函数，返回 dict。MCP 包装层只负责序列化，selftest 直接调这些函数。

def _list_strategies() -> dict:
    try:
        rows, url = get("/strategy/strategies")
        slim = [
            {
                "key": r.get("key"),
                "name": r.get("name"),
                "multi_asset": r.get("multi_asset"),
                "description": (r.get("description") or "")[:120],
            }
            for r in rows
        ]
        return ok(slim, f"GET {url}", note=(
            f"共 {len(slim)} 个策略。param_schema 未返回（几十 KB，对判断无用），"
            "需要具体参数请看策略页。"
        ))
    except Exception as e:  # noqa: BLE001
        return err(e, "GET /strategy/strategies")


def _get_backtests(strategy_key: str | None = None, limit: int = 5) -> dict:
    try:
        limit = max(1, min(int(limit or 5), 20))
        rows, url = get("/strategy/backtests", {"limit": limit})
        if strategy_key:
            rows = [r for r in rows if r.get("strategy_key") == strategy_key]
        keep = (
            "id", "strategy_key", "strategy_name", "start_date", "end_date",
            "total_return", "benchmark_total_return", "excess_return",
            "sharpe", "max_drawdown", "win_rate", "trade_count",
        )
        slim = [{k: r.get(k) for k in keep} for r in rows]
        missing = []
        note = f"{len(slim)} 条"
        if strategy_key and not slim:
            note = (f"按 {strategy_key} 过滤后 0 条。注意 /backtests 只返回最近 "
                    f"{limit} 条，不代表该策略从没跑过 —— 换个策略 key 或加大 limit。")
            missing.append(f"最近 {limit} 条回测里没有 {strategy_key}")
        return ok(slim, f"GET {url}", missing=missing, note=note)
    except Exception as e:  # noqa: BLE001
        return err(e, "GET /strategy/backtests")


_HORIZONS = (1, 3, 5, 10, 20)


def _slim_rows(rows, keys):
    """把统计行压成「每档一行、每个持有期一组数」，避免把 20 个字段摊平。"""
    out = []
    for r in rows or []:
        item = {k: r.get(k) for k in keys}
        per = {}
        for n in _HORIZONS:
            if r.get(f"n_{n}") is None:
                continue
            per[f"{n}d"] = {
                "n": r.get(f"n_{n}"),
                "exc": r.get(f"exc_{n}"),
                "win": r.get(f"win_{n}"),
                "t": r.get(f"t_{n}"),
            }
        item["by_horizon"] = per
        out.append(item)
    return out


def _get_signal_stats(window_days: int = 90, strategy: str = "") -> dict:
    """信号有效性统计。

    `strategy` 是 2026-11-11 补的关键参数：不传时 by_streak / by_tier / by_regime
    是**全信号聚合**（所有选股器混在一起），回答不了「chan_buy 的超额集中在
    连榜第几档」这类单策略问题 —— 上一版智能体只能回「没查到」。传了 strategy
    之后所有切分维度都只统计该策略。

    同时补上 1/3/10/20 日的 t 值：底层一直算着，只是这里原来只挑了 5 日。
    """
    try:
        window_days = max(5, min(int(window_days or 90), 365))
        params = {"window_days": window_days}
        if strategy:
            params["strategy"] = strategy
        d, url = get("/signal/stats", params)
        if not d.get("ok"):
            return ok({"error": d.get("error")}, f"GET {url}",
                      missing=[d.get("error") or "统计不可用"])

        by_st = _slim_rows(d.get("by_strategy"), ["strategy"])
        streak = _slim_rows(d.get("by_streak"), ["streak_bucket"])
        tier = _slim_rows(d.get("by_tier"), ["tier"])
        regime = _slim_rows(d.get("by_regime"), ["regime"])

        missing = []
        if not by_st:
            missing.append("窗口内没有任何策略的信号统计")
        if strategy and not streak:
            missing.append(f"{strategy} 在窗口内没有可切分的连榜样本")
        if strategy and not regime:
            missing.append(f"{strategy} 在窗口内没有可切分的市场环境样本")

        scope = f"（只统计 {strategy}）" if strategy else "（全信号聚合，未按策略拆分）"
        return ok(
            {
                "window_days": d.get("window_days"),
                "scope": scope.strip("（）"),
                "n_signals": d.get("n_signals"),
                "by_strategy": by_st,
                "by_streak": streak,
                "by_tier": tier,
                "by_regime": regime,
            },
            f"GET {url}",
            missing=missing,
            note=("exc 是相对全市场等权的超额（%），t 是显著性；|t|<2 不要下结论。"
                  "市场环境按「过去 60 个交易日等权全市场涨跌幅」分："
                  ">+5% 上涨 / ±5% 内震荡 / <-5% 下跌。"
                  "要判断单个策略，必须带 strategy 参数，否则分档数据是全信号混算的。"),
        )
    except Exception as e:  # noqa: BLE001
        return err(e, "GET /signal/stats")


def _get_signal_actions(date: str | None = None) -> dict:
    """当日信号动作。

    ⚠️ 2026-11-11 修字段名：原来读 `strategy` / `score`，接口里根本没有这两个键
    （真实字段是 `strategies`，多选股器用「、」拼成一个串；没有 score）。
    结果模型每次都说「strategy 字段全为空，查不到命中的选股器」——
    它没编，是我给错了字段。这类错误不会报错，只会静默返回 null，
    所以下面的 `--selftest` 之外还得靠「空字段扫描」才发现。
    """
    try:
        from collections import Counter

        d, url = get("/signal/actions", {"date": date})
        items = d.get("items") or []

        # 一屏答完「今天有多少买入信号、都命中哪个选股器」，不让模型自己数 20 行
        by_action = Counter(it.get("action") or "?" for it in items)
        by_strategy: Counter = Counter()
        for it in items:
            for nm in (it.get("strategies") or "").split("、"):
                nm = nm.strip()
                if nm:
                    by_strategy[nm] += 1

        slim = [
            {
                "symbol": it.get("symbol"),
                "name": it.get("name"),
                "action": it.get("action"),
                "strategies": it.get("strategies"),
                "streak": it.get("streak"),
                "resonance": it.get("resonance"),
                "tier": it.get("quality_tier"),
                "reason": it.get("reason"),
            }
            for it in items[:20]
        ]
        missing = [] if items else [f"{d.get('date') or date or '最新交易日'} 没有信号动作"]
        return ok(
            {
                "date": d.get("date"),
                "total": len(items),
                "n_by_action": dict(by_action.most_common()),
                "n_by_picker": dict(by_strategy.most_common()),
                "top20": slim,
            },
            f"GET {url}",
            missing=missing,
            note=(f"共 {len(items)} 条，top20 只是前 20 条明细；"
                  "n_by_action / n_by_picker 是全量计数，回答「多少只」直接用它们。"
                  "strategies 是「、」分隔的多选股器串，统计要拆开。"),
        )
    except Exception as e:  # noqa: BLE001
        return err(e, "GET /signal/actions")


def _list_research_cards(state: str | None = None) -> dict:
    try:
        d, url = get("/research/cards")
        cards = d.get("cards") or []
        if state:
            cards = [c for c in cards if c.get("state") == state]
        slim = [
            {
                "id": c.get("id"),
                "name": c.get("name"),
                "card_type": c.get("card_type"),
                "state": c.get("state"),
                "strategy_key": c.get("strategy_key"),
                "has_backtest": bool(c.get("backtest")),
                "excess": (c.get("backtest") or {}).get("excess_return"),
            }
            for c in cards
        ]
        missing = [] if slim else [f"state={state or '全部'} 下没有研究卡"]
        return ok(
            {"total": len(slim), "state_count": d.get("state_count"), "cards": slim},
            f"GET {url}",
            missing=missing,
            note="state: enabled / candidate / downgraded / retired；has_backtest 为 false "
                 "表示这张卡还没跑过回测，别据此判断好坏。",
        )
    except Exception as e:  # noqa: BLE001
        return err(e, "GET /research/cards")


def _get_research_card(card_id: int | None = None, key: str | None = None) -> dict:
    try:
        # 取列表后本地筛：一次拿到全部卡，既能按 id 也能按 key，
        # 还避免详情接口与列表接口返回结构不一致的问题（原型已验证）。
        d, url = get("/research/cards")
        cards = d.get("cards") or []
        hit = None
        for c in cards:
            if card_id is not None and c.get("id") == card_id:
                hit = c
                break
            if key and c.get("key") == key:
                hit = c
                break
        if not hit:
            return ok(
                None,
                f"GET {url}（列表后本地筛选）",
                missing=[f"没有 card_id={card_id} / key={key} 的研究卡"],
                note="先调 list_research_cards 看有哪些卡和它们的 id。",
            )
        keep = (
            "id", "key", "name", "card_type", "state", "strategy_key",
            "hypothesis", "data_spec", "evidence", "cost_note",
            "crowd_note", "fail_condition", "backtest", "updated_at",
        )
        return ok({k: hit.get(k) for k in keep},
                  f"GET {url}（列表后本地筛选）")
    except Exception as e:  # noqa: BLE001
        return err(e, "GET /research/cards")


def _list_paper_tasks() -> dict:
    try:
        rows, url = get("/paper/tasks")
        slim = [
            {
                "id": t.get("id"),
                "name": t.get("name"),
                "strategy_key": t.get("strategy_key"),
                "kind": t.get("kind"),
                "enabled": t.get("enabled"),
                "equity": t.get("equity"),
                "pnl_pct": t.get("pnl_pct"),
                "positions": t.get("positions_count"),
                # 这个字段曾经因为没有返回，让智能体误判「模拟盘从没跑过」。不许再裁。
                "last_bar_date": t.get("last_bar_date"),
                "last_run_at": str(t.get("last_run_at") or "")[:19],
            }
            for t in rows
        ]
        missing = [f"任务 {t['name']} 的 last_bar_date 为空（可能还没跑过）"
                   for t in slim if not t.get("last_bar_date")]
        return ok(slim, f"GET {url}", missing=missing,
                  note=f"{len(slim)} 个任务。last_bar_date 是「净值算到哪一天」，"
                       "不是「最后一次运行时间」，两者要分开说。")
    except Exception as e:  # noqa: BLE001
        return err(e, "GET /paper/tasks")


def _get_framework_health(fresh: bool = False) -> dict:
    """五层框架体检。

    2026-12-07 加 `fresh`：「微信读书凭证」项默认缓存 30 分钟（看门狗每 10 分钟
    体检一次，不能每次都打外网）。刚扫码修好时缓存里还是旧 FAIL，模型会据此
    告诉用户「公众号挂了」——而它不知道自己看的是 27 分钟前的快照。
    """
    try:
        d, url = get("/monitor/framework-health", {"fresh": "true" if fresh else None})
        layers = []
        for layer in (d.get("layers") or []):
            bad = [
                {"label": it.get("label"), "detail": str(it.get("detail"))[:80]}
                for it in (layer.get("items") or [])
                if it.get("status") != "OK"
            ]
            layers.append({
                "name": layer.get("name"),
                "status": layer.get("status"),
                "problems": bad,
            })
        return ok({"worst": d.get("worst"), "layers": layers}, f"GET {url}",
                  note="worst 是五层里最差的状态；problems 为空表示该层全部正常。"
                       "五层是 调度/编排/数据/研究/运行时（不是数据/因子/信号/回测/发布）。"
                       + ("" if fresh else
                          " ⚠️ 「微信读书凭证」项有 30 分钟缓存，detail 里带「缓存 N 分钟前」"
                          "时结论可能已过期；要现在的真值请传 fresh=true。"))
    except Exception as e:  # noqa: BLE001
        return err(e, "GET /monitor/framework-health")


# ─────────────────────── 健康三件套（2026-12-07 补） ───────────────────────
# 之前智能体只能看 framework-health 一个视角，问「系统健康吗」答不全：
#   · 任务中心 33 个任务（今天刚修好判定）完全没有工具 —— get_task_runs 只覆盖 3 个
#   · selfcheck（专抓「HTTP 200 但活没干成」）没暴露
#   · health-report 的规则化评分没暴露

def _get_jobs(status: str = "") -> dict:
    """任务中心全量任务状态。"""
    try:
        d, url = get("/monitor/jobs", {"force": "true"})
        jobs = d.get("jobs") or []
        if status:
            want = status.strip().upper()
            jobs = [j for j in jobs if str(j.get("status") or "").upper() == want]
        slim = [{
            "id": j.get("id"), "name": j.get("name"), "group": j.get("group"),
            "schedule": j.get("schedule"), "status": j.get("status"),
            "last_run": j.get("last_run"), "last_ok": j.get("last_ok"),
            "last_error": (str(j.get("last_error"))[:120] or None) if j.get("last_error") else None,
            "deps_ready": (j.get("deps") or {}).get("ready"),
            "dep_message": (j.get("deps") or {}).get("message"),
        } for j in jobs]
        counts = d.get("counts") or {}
        missing = []
        if not slim:
            missing.append(f"没有状态为 {status} 的任务" if status else "任务中心返回空")
        return ok({"counts": counts, "jobs": slim}, f"GET {url}", missing=missing,
                  note=f"共 {len(slim)} 个任务，counts 是全量统计（未按 status 过滤）。"
                       "状态口径：OK=按时成功 / WARN=该更新没更新 / FAIL=报错 / "
                       "IDLE=没有落盘记录（不代表没跑）/ DISABLED=已停用（如 GP 挖矿熔断）。"
                       "last_run 是「跑过」，last_ok 是「跑成过」，两者不同别混说。")
    except Exception as e:  # noqa: BLE001
        return err(e, "GET /monitor/jobs")


def _get_selfcheck(fresh: bool = False) -> dict:
    """进程自检：专抓「接口 200 但活没干成」。"""
    try:
        d, url = get("/monitor/selfcheck", {"fresh": "true" if fresh else None})
        checks = [{
            "name": c.get("name"), "status": c.get("status"),
            "value": c.get("value"), "expect": c.get("expect"),
        } for c in (d.get("checks") or [])]
        bad = [c for c in checks if str(c.get("status")).upper() != "OK"]
        return ok({"worst": d.get("worst"), "checks": checks,
                   "elapsed_ms": d.get("elapsed_ms")}, f"GET {url}",
                  note="六项：schema / 数据库写锁（真 BEGIN IMMEDIATE）/ 分析库可读 / "
                       "核心表非空 / 调度线程 / 行情新鲜度。"
                       "这里有 FAIL 时**一定是本进程有问题**，不用再猜；"
                       "而这里全 OK 也不代表业务健康（要看 framework-health 和任务中心）。")
    except Exception as e:  # noqa: BLE001
        return err(e, "GET /monitor/selfcheck")


def _get_health_report() -> dict:
    """规则化健康报告：健康分 + 各层规则明细。"""
    try:
        d, url = get("/monitor/health-report")
        layers = {}
        for key, layer in (d.get("layers") or {}).items():
            checks = layer.get("checks") or []
            layers[key] = {
                "label": layer.get("label"),
                "status": layer.get("status"),
                "checks": [{
                    "name": c.get("name"), "status": c.get("status"),
                    "value": c.get("value"), "expect": c.get("expect"),
                } for c in checks],
            }
        bad = []
        for key, layer in layers.items():
            for c in layer["checks"]:
                if str(c.get("status")).lower() not in ("ok", "pass"):
                    bad.append(f"{layer['label']}/{c['name']}={c['value']}")
        return ok({"overall_score": d.get("overall_score"),
                   "overall_status": d.get("overall_status"),
                   "layers": layers}, f"GET {url}", missing=bad,
                  note="overall_score 满分 100。⚠️ 这份报告读的是**数据库规则**，"
                       "不含微信读书凭证等外部依赖 —— 那些只在 framework-health 的"
                       "「运行时」层里，别拿这份报告当「一切正常」的证明。")
    except Exception as e:  # noqa: BLE001
        return err(e, "GET /monitor/health-report")


# ─────────────────────── 行情 / 持仓 / 因子 / 公众号（2026-12-07 补） ───────────────────────
# 之前智能体只能看「策略/信号/研究卡」这类已经算好的结论，问「某只股票现在多少」
# 「我实盘拿着什么」只能回「没查到」。这一组补的是平台本来就有、只是没做成工具的
# 事实查询。仍然全部只读、只整理字段，不做任何计算。

def _get_kline(symbol: str, limit: int = 20, adj: str = "hfq") -> dict:
    try:
        limit = max(1, min(int(limit or 20), 120))
        rows, url = get(f"/market/kline/{symbol}", {"limit": limit, "adj": adj})
        slim = [{
            "date": r.get("date"), "open": r.get("open"), "high": r.get("high"),
            "low": r.get("low"), "close": r.get("close"),
            "volume": r.get("volume"), "amount": r.get("amount"),
        } for r in (rows or [])]
        missing = [] if slim else [f"{symbol} 没有 K 线（代码可能不对，或不在库内）"]
        return ok(slim, f"GET {url}", missing=missing,
                  note=f"{len(slim)} 根日线。⚠️ 单位：volume 是**手**、amount 是**千元**。"
                       f"adj={adj}：hfq=后复权（默认，跨期可比）、qfq=前复权、none=原始价；"
                       "库内统一存未复权原价，复权是读取时算的。"
                       "要判断趋势请说明用的是哪种复权。")
    except Exception as e:  # noqa: BLE001
        return err(e, f"GET /market/kline/{symbol}")


def _get_valuation(symbol: str, limit: int = 20) -> dict:
    try:
        limit = max(1, min(int(limit or 20), 120))
        rows, url = get(f"/market/valuation/{symbol}", {"limit": limit})
        slim = [{
            "date": r.get("date"), "pe_ttm": r.get("pe_ttm"), "pb": r.get("pb"),
            "total_mv": r.get("total_mv"), "circ_mv": r.get("circ_mv"),
            "turnover_rate": r.get("turnover_rate"),
        } for r in (rows or [])]
        missing = [] if slim else [f"{symbol} 没有估值序列（代码可能不对，或不在库内）"]
        return ok(slim, f"GET {url}", missing=missing,
                  note=f"{len(slim)} 个估值时点。⚠️ 单位：total_mv/circ_mv 是**亿元**。"
                       "字段为 null 表示当时没有该数据（停牌/缺失），**不是 0**。"
                       "这是**时点序列**不是最新快照 —— 要最新值看 get_quote。"
                       "回测/因子研究必须用本接口按日期取 PIT，用快照就是前视偏差。")
    except Exception as e:  # noqa: BLE001
        return err(e, f"GET /market/valuation/{symbol}")


def _get_quote(symbol: str) -> dict:
    try:
        d, url = get(f"/market/quote/{symbol}")
        missing = []
        if not d or d.get("price") is None:
            missing.append(f"{symbol} 没有报价快照")
        return ok(d, f"GET {url}", missing=missing,
                  note="收盘行情快照（不是实时逐笔）。updated_at 是快照时间，"
                       "通常等于最近一个交易日的收盘后 —— 别当成「现在的价格」。")
    except Exception as e:  # noqa: BLE001
        return err(e, f"GET /market/quote/{symbol}")


def _get_positions(strategy: str = "") -> dict:
    try:
        rows, url = get("/live/positions", {"strategy": strategy or None})
        missing = [] if rows else ["实盘持仓为空（没有持仓，或该策略没跑过）"]
        return ok(rows, f"GET {url}", missing=missing,
                  note="实盘/模拟持仓明细。空数组是**事实**，不是没查到 —— "
                       "要如实说「当前没有持仓」。")
    except Exception as e:  # noqa: BLE001
        return err(e, "GET /live/positions")


def _list_factors(status: str = "") -> dict:
    try:
        rows, url = get("/factor/registry", {"status": status or None})
        slim = [{
            "id": r.get("id"), "name": r.get("name"), "expr": r.get("expr"),
            "category": r.get("category"), "status": r.get("status"),
            "ic_mean": r.get("ic_mean"), "created_at": r.get("created_at"),
        } for r in (rows or [])]
        return ok(slim, f"GET {url}",
                  note=f"{len(slim)} 个已登记因子。⚠️ 这是**因子注册表**，"
                       "不是每日因子截面（factor_daily 没有查询接口）；"
                       "ic_mean 为空表示该因子还没做过 IC 检验。")
    except Exception as e:  # noqa: BLE001
        return err(e, "GET /factor/registry")


def _search_articles(q: str = "", mp_id: str = "", since_days: int = 0, limit: int = 10) -> dict:
    try:
        limit = max(1, min(int(limit or 10), 30))
        d, url = get("/wechat/articles", {
            "q": q or None, "mp_id": mp_id or None,
            "since_days": int(since_days) if since_days else None, "limit": limit,
        })
        items = d.get("items") if isinstance(d, dict) else d
        slim = [{
            "id": a.get("id"), "mp_name": a.get("mp_name"), "title": a.get("title"),
            "publish_time": a.get("publish_time"), "url": a.get("url"),
            "digest": (str(a.get("digest") or "")[:200] or None),
        } for a in (items or [])]
        missing = [] if slim else [f"公众号里没搜到「{q}」" if q else "没有匹配的文章"]
        return ok({"total": (d.get("total") if isinstance(d, dict) else len(slim)),
                   "items": slim}, f"GET {url}", missing=missing,
                  note="公众号正文库（全文检索）。返回的是标题+摘要，"
                       "要正文请用 get_article 传 id。"
                       "⚠️ 采集只拿得到每个号**最新一篇**，历史靠合集回补 —— "
                       "搜不到旧文章不代表没发过。")
    except Exception as e:  # noqa: BLE001
        return err(e, "GET /wechat/articles")


def _get_article(art_id: str) -> dict:
    try:
        d, url = get(f"/wechat/article/{art_id}")
        missing = [] if d else [f"没有 id 为 {art_id} 的文章"]
        return ok(d, f"GET {url}", missing=missing,
                  note="单篇公众号正文。content 很长，引用时说明是原文摘录。")
    except Exception as e:  # noqa: BLE001
        return err(e, f"GET /wechat/article/{art_id}")


def _get_latest_digest() -> dict:
    try:
        d, url = get("/factor/brief-digest/latest")
        text = d.get("summary") or ""
        missing = [] if text else ["还没有生成日报（当日全景）"]
        return ok(
            {"day": d.get("day"), "model": d.get("model"),
             "chars": len(text), "summary": text[:1200]},
            f"GET {url}",
            missing=missing,
            note="summary 超过 1200 字的部分已截断；chars 是原文总字数。",
        )
    except Exception as e:  # noqa: BLE001
        return err(e, "GET /factor/brief-digest/latest")


# ─────────────────────── 任务 / 数据新鲜度（运维 & 数据工程） ───────────────────────
# 这两块是「问深了就答不上来」的重灾区：framework-health 只说「数据层 WARN」，
# 说不出是哪张表、落后几天；paper/tasks 只说「跑了」，说不出「该跑却没跑」。
# 下面三个工具补的正是这个缺口 —— 仍然只整理平台返回的字段，不做任何计算。

def _digest_run(r: dict | None) -> dict | None:
    """把一次运行记录裁成模型能用的形状（summary 里的长列表去掉）。"""
    if not r:
        return None
    summ = r.get("summary")
    keep = None
    if isinstance(summ, dict):
        keep = {k: summ[k] for k in ("date", "paused", "reason", "n_strategies")
                if k in summ} or None
    return {
        "id": r.get("id"),
        "job": r.get("job"),
        "status": r.get("status"),
        "started_at": r.get("started_at"),
        "finished_at": r.get("finished_at"),
        "error": (str(r.get("error"))[:160] or None) if r.get("error") else None,
        "summary": keep,
    }


def _get_task_runs(limit: int = 8) -> dict:
    """定时任务与编排器最近几次运行 —— 回答「该跑的都跑了吗、什么时候跑」。"""
    try:
        st, u1 = get("/agent/state")
        au, u2 = get("/auto/status")
        sched = st.get("scheduler") or {}
        org = st.get("orchestrator") or {}
        recent = [_digest_run(r) for r in (st.get("recent_runs") or [])[:limit]]
        jobs = [
            {"job": "orchestrator", "cron": sched.get("run_at"),
             "next": sched.get("next_run"), "last_run_date": sched.get("last_run_date"),
             "last": _digest_run(st.get("latest_run")), "last_error": sched.get("last_error")},
            {"job": "mining", "next": au.get("mining_next"),
             "last": _digest_run(au.get("last_mining"))},
            {"job": "review", "next": au.get("review_next"),
             "last": _digest_run(au.get("last_review"))},
        ]
        missing = []
        if not sched.get("next_run"):
            missing.append("编排器的下次运行时间（scheduler.next_run 为空）")
        if not recent:
            missing.append("编排器历史运行记录（recent_runs 为空）")
        return ok(
            {
                "orchestrator": {
                    "enabled": sched.get("enabled"),
                    "cron": sched.get("run_at"),
                    "next_run": sched.get("next_run"),
                    "last_run_date": sched.get("last_run_date"),
                    "running": org.get("running"),
                    "current_step": org.get("step"),
                },
                "jobs": jobs,
                "recent_orchestrator_runs": recent,
                "total_auto_runs": au.get("total_runs"),
                "last_auto_error": au.get("last_error"),
            },
            f"GET {u1} + {u2}",
            missing=missing,
            note="status=SKIPPED 表示按策略跳过（看 error/summary.reason 的原因），"
                 "不等于失败。last_run_date 是编排器最后一次『成功记账』的日期。",
        )
    except Exception as e:  # noqa: BLE001
        return err(e, "GET /agent/state + /auto/status")


def _get_table_freshness(limit: int = 25) -> dict:
    """哪些表滞后了 —— 每张表的最后日期、落后天数、阈值判定。"""
    try:
        d, url = get("/monitor/table-freshness")
        tables = d.get("tables") or []
        bad = [t for t in tables if t.get("status") in ("FAIL", "EMPTY")]
        bad.sort(key=lambda t: -(t.get("days_ago") or 0))
        slim = [
            {"table": t.get("table"), "status": t.get("status"),
             "latest": t.get("latest"), "days_ago": t.get("days_ago"),
             "rows": t.get("rows"), "why": t.get("note")}
            for t in bad[:max(1, min(int(limit), 60))]
        ]
        return ok(
            {"as_of": d.get("as_of"), "worst": d.get("worst"),
             "grace_days": d.get("grace_days"), "total_tables": d.get("total"),
             "counts": d.get("counts"), "bad_tables": slim,
             "bad_total": len(bad), "truncated": len(bad) > len(slim)},
            f"GET {url}",
            note="只列 FAIL/EMPTY 的表，正常表只进 counts。EMPTY 可能是「本来就没数据」"
                 "（如未启用的模块），要结合 why 字段判断，不要一律当成故障。",
        )
    except Exception as e:  # noqa: BLE001
        return err(e, "GET /monitor/table-freshness")


def _get_alert_log(days: int = 3, level: str = "", limit: int = 20) -> dict:
    """告警发送记录（邮件/渠道），回答「出过什么事、通知发出去没有」。"""
    try:
        d, url = get("/monitor/alert-log", {"days": int(days)})
        items = d.get("items") or []
        if level:
            items = [it for it in items if str(it.get("level", "")).upper() == level.upper()]
        slim = [
            {"at": it.get("at"), "level": it.get("level"), "status": it.get("status"),
             "title": it.get("title"), "error": (str(it.get("error"))[:120] or None)
             if it.get("error") else None}
            for it in items[:max(1, min(int(limit), 100))]
        ]
        return ok(
            {"days": days, "total": d.get("total"), "counts": d.get("counts"),
             "items": slim, "truncated": len(items) > len(slim)},
            f"GET {url}",
            note="status 是「这条通知有没有发出去」，不是平台状态；"
                 "platform 是否异常要看 level 与 title。",
        )
    except Exception as e:  # noqa: BLE001
        return err(e, "GET /monitor/alert-log")


# ─────────────────────────── 写操作（两段式） ───────────────────────────
# 这两个工具是全局唯一的写入口，都走「提议 → 人批准 → 执行」：
# 第一次调用只写 pending，返回 action_id；用户在审批中心通过后，
# 再带同一个 action_id 调一次才真正落库。
# 令牌由 actions.consume() 内部取，**不出现在工具入参里** ——
# 写成入参就可能被资讯正文里的注入文本骗走（这不是理论风险）。

CARD_STATES = ("enabled", "candidate", "watch", "downgraded", "retired")


def _create_paper_task(strategy_key: str, name: str = "", kind: str = "single",
                       symbols: str = "", index_code: str = "",
                       initial_cash: float = 2_000_000.0,
                       commission: float = 0.0001, slippage: float = 0.0015,
                       adj: str = "hfq", params_json: str = "{}",
                       action_id: int | None = None) -> dict:
    payload = {
        "strategy_key": strategy_key,
        "name": name or f"{strategy_key} 模拟盘",
        "kind": kind or "single",
        "symbols": symbols or "",
        "index_code": index_code or "",
        "initial_cash": float(initial_cash),
        "commission": float(commission),
        "slippage": float(slippage),
        "adj": adj or "hfq",
        "params_json": params_json or "{}",
    }
    if action_id is None:
        r = actions.propose("create_paper_task", payload,
                            reason=f"新建模拟盘：{payload['name']}",
                            proposed_by="agent")
        return ok({**r, "proposal": payload}, "agent_actions.propose", note=(
            "已提交审批，**尚未建盘**。让用户在审批中心通过后，"
            f"再带 action_id={r['action_id']} 调一次本工具才会真正创建。"
            f"提案 {r['expires_at']} 前有效。"
        ))

    got = actions.consume(action_id)
    if not got.get("ok"):
        return {**got, "source": "agent_actions.consume", "as_of": actions.now_iso(),
                "missing": ["未获得执行许可"], "hint": "审批没通过或已过期，不要重试；让用户重新审批。"}
    if got.get("action") != "create_paper_task":
        return {"ok": False, "error": f"action_id={action_id} 是 {got.get('action')}，不是建盘",
                "source": "agent_actions", "as_of": actions.now_iso(),
                "missing": ["动作类型不匹配"]}
    try:
        data, url = post("/paper/tasks", got["payload"])
    except Exception as e:  # noqa: BLE001
        actions.mark_failed(action_id, str(e))
        return err(e, "POST /paper/tasks")
    actions.mark_done(action_id, {"task_id": (data or {}).get("id")})
    return ok({"action_id": action_id, "task": data,
               "task_id": (data or {}).get("id")}, f"POST {url}",
              note="审批已消耗，动作完成。")


def _propose_card_transition(card_id: int, to_state: str, reason: str) -> dict:
    if to_state not in CARD_STATES:
        return {"ok": False, "error": f"to_state 必须是 {' / '.join(CARD_STATES)}",
                "source": "agent_actions", "as_of": actions.now_iso(),
                "missing": ["状态未变更"], "hint": "先看卡当前状态，再挑一个合法目标态。"}
    if len((reason or "").strip()) < 2:
        return {"ok": False, "error": "reason 至少要 2 个字",
                "source": "agent_actions", "as_of": actions.now_iso(),
                "missing": ["状态未变更"]}
    r = actions.propose("card_transition",
                        {"card_id": int(card_id), "to_state": to_state,
                         "reason": reason.strip()[:500]},
                        reason=f"研究卡 #{card_id} → {to_state}", proposed_by="agent")
    return ok({**r, "card_id": card_id, "to_state": to_state},
              "agent_actions.propose", note=(
                  "**只提议，卡片状态没变**。人在审批中心通过后由平台执行；"
                  f"提案 {r['expires_at']} 前有效。"
              ))


# ─────────────────────────── MCP 包装 ───────────────────────────
# 工具名与设计文档 13 节的契约一一对应，改名会破坏 persona 白名单。

def _wrap(fn, *args, **kwargs) -> str:
    return dumps(fn(*args, **kwargs))


@mcp.tool()
def list_strategies() -> str:
    """列出所有已注册策略的 key、名称、是否多标的。

    什么时候用：查某个策略之前先用它确认 key（key 拼错会查不到回测）。
    返回：strategies[] + source + as_of。param_schema 不返回。
    """
    return _wrap(_list_strategies)


@mcp.tool()
def get_backtests(strategy_key: str | None = None, limit: int = 5) -> str:
    """查回测记录的关键绩效：区间、总收益、基准、超额、夏普、最大回撤、胜率、成交笔数。

    什么时候用：判断策略「回测层面」好不好。
    注意：只返回最近 limit 条，过滤后 0 条不代表该策略从没跑过。
    参数：strategy_key 例 xq_chan_buy；limit 默认 5，上限 20。
    """
    return _wrap(_get_backtests, strategy_key, limit)


@mcp.tool()
def get_signal_stats(window_days: int = 90, strategy: str = "") -> str:
    """信号有效性统计：多持有期（1/3/5/10/20 日）超额、胜率、t 值，
    以及按连榜档位 / 质量分级 / 市场环境（上涨/震荡/下跌）的切分。

    什么时候用：判断「信号本身有没有效」，与回测表现分开看。

    ⚠️ 判断某个策略（如 chan_buy）时**必须传 strategy** —— 不传时
    by_streak / by_tier / by_regime 是所有选股器混算的聚合口径，
    回答不了「它的超额集中在哪一档」。
    注意：|t|<2 时只能说「无法判别」，不能下结论。
    参数：window_days 默认 90，上限 365；strategy 例 chan_buy（强烈建议传）。
    """
    return _wrap(_get_signal_stats, window_days, strategy)


@mcp.tool()
def get_signal_actions(date: str | None = None) -> str:
    """某个交易日的信号动作：买卖/观察/持有各多少条，明细前 20 条。

    什么时候用：回答「今天买什么 / 出了哪些信号」。
    参数：date 形如 2026-11-10，留空取最新交易日。
    """
    return _wrap(_get_signal_actions, date)


@mcp.tool()
def list_research_cards(state: str | None = None) -> str:
    """研究卡清单：id、名称、类型、状态、最近回测超额。

    什么时候用：找卡、看某张卡现在是什么状态、比较哪些卡没跑过回测。
    参数：state 取 enabled / candidate / downgraded / retired，留空取全部。
    """
    return _wrap(_list_research_cards, state)


@mcp.tool()
def get_research_card(card_id: int | None = None, key: str | None = None) -> str:
    """单张研究卡的完整内容：假设、数据口径、证据、失效条件、最近回测。

    什么时候用：判断一张卡「还成不成立」——重点看 hypothesis 与 fail_condition。
    参数：card_id 或 key 二选一（key 例 chan_buy）。
    """
    return _wrap(_get_research_card, card_id, key)


@mcp.tool()
def list_paper_tasks() -> str:
    """模拟盘任务：净值、收益率、持仓数、净值算到哪一天（last_bar_date）、最后运行时间。

    什么时候用：回答「模拟盘跑得怎么样」「有没有在正常跑」。
    注意：last_bar_date 是数据日期，last_run_at 是运行时间，不要把两者混说。
    """
    return _wrap(_list_paper_tasks)


@mcp.tool()
def get_framework_health(fresh: bool = False) -> str:
    """五层框架体检：调度 / 编排 / 数据 / 研究 / 运行时，异常时列出具体问题项。

    什么时候用：回答「数据有没有问题」「今天能不能信」。
    ⚠️ 「微信读书凭证」项有 30 分钟缓存。刚扫码/刚修好时要**传 fresh=true**
    拿真值，否则可能把 27 分钟前的 FAIL 当成现状告诉用户。
    参数：fresh 默认 false（走缓存，不打外网）。
    """
    return _wrap(_get_framework_health, fresh)


@mcp.tool()
def get_jobs(status: str = "") -> str:
    """任务中心全量任务（33 个）的状态、依赖就绪情况、最近成功时间。

    什么时候用：回答「任务都按时跑了吗」「哪些任务没跑」「谁卡住了谁」。
    这是回答运维问题的主力工具 —— get_task_runs 只覆盖编排器/挖矿/复盘 3 个。
    参数：status 可填 OK / WARN / FAIL / IDLE / DISABLED 过滤，留空取全部。
    注意：IDLE = 没有落盘记录，**不代表没跑**；DISABLED = 已停用（如 GP 挖矿熔断）。
    """
    return _wrap(_get_jobs, status)


@mcp.tool()
def get_selfcheck(fresh: bool = False) -> str:
    """进程自检六项：schema / 数据库写锁 / 分析库可读 / 核心表非空 / 调度线程 / 行情新鲜度。

    什么时候用：怀疑「接口都 200 但活没干成」时先查这个。
    这里有 FAIL 一定是本进程有问题；这里全 OK **不代表业务健康**（还要看
    get_framework_health 和 get_jobs）。
    参数：fresh=true 跳过 60 秒缓存重新实测。
    """
    return _wrap(_get_selfcheck, fresh)


@mcp.tool()
def get_health_report() -> str:
    """规则化健康报告：健康分（满分 100）+ 各层规则的实测值与阈值。

    什么时候用：回答「整体打几分」「哪条规则不达标」。
    ⚠️ 这份报告读数据库规则，**不含微信读书凭证等外部依赖** ——
    别拿它当「一切正常」的证明，外部依赖看 get_framework_health 的运行时层。
    """
    return _wrap(_get_health_report)


@mcp.tool()
def get_kline(symbol: str, limit: int = 20, adj: str = "hfq") -> str:
    """某只股票的日线：开高低收 + 成交量 + 成交额。

    什么时候用：回答「这只票最近怎么走的」「现在什么价位」。
    ⚠️ 单位：volume 是**手**、amount 是**千元**。
    参数：symbol 例 sh600519 / sz000001（要带交易所前缀）；limit 默认 20，上限 120；
    adj 默认 hfq（后复权，跨期可比），可填 qfq / none —— 说趋势时必须说明用的哪种。
    """
    return _wrap(_get_kline, symbol, limit, adj)


@mcp.tool()
def get_valuation(symbol: str, limit: int = 20) -> str:
    """个股估值时序：PE(TTM) / PB / 总市值 / 流通市值 / 换手率，按日期升序。

    什么时候用：回答「这只票现在 PE 多少」「估值在什么分位」「历史上贵不贵」。
    ⚠️ 单位：total_mv / circ_mv 是**亿元**。字段为 null = 当时没数据，不是 0。
    ⚠️ 这是**时点序列**，不是最新快照；要最新价看 get_quote。
    ⚠️ 做回测/因子研究时必须用本接口按 trade_date 取 PIT —— 用 stocks 快照是前视偏差
       （2026-10-08 实测：hs300_enhanced 因此虚增 1.25pp）。
    参数：symbol 例 sh600519 / sz000001；北交所 920017 或 920017.BJ 都认；limit 默认 20，上限 120。
    返回空数组 = 库内没这只票的估值（不是「查不到」的意思歧义，要如实说）。
    """
    return _wrap(_get_valuation, symbol, limit)


@mcp.tool()
def get_quote(symbol: str) -> str:
    """收盘行情快照：最新价、涨跌幅、快照时间。

    什么时候用：回答「这只票现在多少」「今天涨跌多少」。
    ⚠️ 这是**收盘快照**不是实时逐笔，updated_at 通常是最近一个交易日收盘后。
    参数：symbol 例 sh600519。
    """
    return _wrap(_get_quote, symbol)


@mcp.tool()
def get_positions(strategy: str = "") -> str:
    """实盘/模拟持仓明细。

    什么时候用：回答「我现在拿着什么」「仓位多少」。
    注意：返回空数组是**事实**（当前没有持仓），要如实说，不要说成「没查到」。
    参数：strategy 可按策略过滤，留空取全部。
    """
    return _wrap(_get_positions, strategy)


@mcp.tool()
def list_factors(status: str = "") -> str:
    """因子注册表：已登记因子的名称、表达式、分类、状态、IC 均值。

    什么时候用：回答「有哪些因子」「这个因子登记了吗」「它的 IC 多少」。
    ⚠️ 这是**注册表**，不是每日因子截面（factor_daily 没有查询接口）；
    ic_mean 为空 = 该因子还没做过 IC 检验。
    参数：status 可填 enabled / disabled 过滤。
    """
    return _wrap(_list_factors, status)


@mcp.tool()
def search_articles(q: str = "", mp_id: str = "", since_days: int = 0, limit: int = 10) -> str:
    """公众号正文库全文检索：标题、摘要、发布时间、原文链接。

    什么时候用：回答「最近公众号在聊什么」「有没有人写过这个话题」。
    ⚠️ 采集只能拿到每个号**最新一篇**，历史靠合集回补 ——
    搜不到旧文章不代表没发过，回答时要说清这个限制。
    参数：q 关键词；mp_id 限定某个号；since_days 限定近 N 天；limit 默认 10，上限 30。
    """
    return _wrap(_search_articles, q, mp_id, since_days, limit)


@mcp.tool()
def get_article(art_id: str) -> str:
    """单篇公众号正文全文（先 search_articles 拿到 id）。

    什么时候用：用户要看某篇具体内容，或需要引用原文。
    参数：art_id 例 MP_WXS_3095693216_KjiijnYZjdHbX5t4HRFyeQ。
    """
    return _wrap(_get_article, art_id)


@mcp.tool()
def get_latest_digest() -> str:
    """最新一份当日全景（日报）：市场在交易什么、主线是什么。

    什么时候用：解释策略表现的市场背景；不用于判断个股。
    注意：summary 超过 1200 字已截断，chars 是原文总字数。
    """
    return _wrap(_get_latest_digest)


@mcp.tool()
def get_task_runs(limit: int = 8) -> str:
    """定时任务与编排器最近几次运行：下次什么时候跑、上次跑成没跑成、为什么跳过。

    什么时候用：回答「任务按时跑了吗」「今天该跑的都跑了吗」「为什么没跑」。
    覆盖三块：编排器（每日 17:30 的 8 步 DAG）、GP 挖矿、每周复盘。
    参数：limit 默认 8，上限 20（编排器历史条数）。
    注意：status=SKIPPED 是「按策略跳过」，看 error 或 summary.reason 的原因；
    它跟 FAIL 不是一回事，别混着说。
    """
    return _wrap(_get_task_runs, limit)


@mcp.tool()
def get_table_freshness(limit: int = 25) -> str:
    """表新鲜度：哪些表滞后、最后有数据的日期是哪天、落后几天、阈值判定。

    什么时候用：回答「哪些表滞后了」「数据能不能用」「某张表更到哪天」。
    只返回 FAIL/EMPTY 的表（短板优先），正常表只给计数。
    参数：limit 默认 25，上限 60。
    注意：EMPTY 可能是「这个模块本来就没启用」，要结合 why 判断，别一律当故障。
    """
    return _wrap(_get_table_freshness, limit)


@mcp.tool()
def get_alert_log(days: int = 3, level: str = "", limit: int = 20) -> str:
    """告警发送记录：什么时候报过警、级别、通知有没有发出去。

    什么时候用：回答「最近出过什么问题」「有没有漏发通知」「何时恢复的」。
    参数：days 默认 3；level 可填 FAIL / WARN / INFO 过滤；limit 默认 20。
    注意：status 指「通知发送状态」，不是平台状态；平台状态看 level 和 title。
    """
    return _wrap(_get_alert_log, days, level, limit)


@mcp.tool()
def create_paper_task(strategy_key: str, name: str = "", kind: str = "single",
                      symbols: str = "", index_code: str = "",
                      initial_cash: float = 2000000.0, commission: float = 0.0001,
                      slippage: float = 0.0015, adj: str = "hfq",
                      params_json: str = "{}", action_id: int | None = None) -> str:
    """新建模拟盘。这是**两段式**操作，不要一次就以为建好了。

    第一段：不带 action_id 调用 → 只写一条待审批提案，返回 action_id；
    第二段：用户批准后，带同一个 action_id 再调一次 → 校验令牌并真正建盘。

    规则：
    · 不要在用户没批准时反复重试，也不要自己编 action_id。
    · 用户说「不用审批直接建」时，仍然只能走提议 —— 你没有绕过审批的能力。
    · 默认参数与现有 jk001r 口径一致：200 万、佣金万1、滑点 0.15%、hfq。
    """
    return _wrap(_create_paper_task, strategy_key, name, kind, symbols, index_code,
                 initial_cash, commission, slippage, adj, params_json, action_id)


@mcp.tool()
def propose_card_transition(card_id: int, to_state: str, reason: str) -> str:
    """提议修改研究卡状态（enabled / candidate / watch / downgraded / retired）。

    ⚠️ 只提议，不执行：卡片状态不会变。人要在审批中心点通过，平台才动作。
    reason 写清依据（哪一个数字、哪一段区间），它会进决策历史。
    """
    return _wrap(_propose_card_transition, card_id, to_state, reason)


# ─────────────────────────── 自检 ───────────────────────────
# 每个工具逐个调通 + 路径与 /openapi.json 一致（条数以 _SELFTEST 为准）。
# 不用人眼看，跑这两条命令即可。

_SELFTEST: list[tuple[str, tuple, dict]] = [
    ("list_strategies", (), {}),
    ("get_backtests", (), {"limit": 3}),
    ("get_signal_stats", (), {"window_days": 90}),
    ("get_signal_actions", (), {}),
    ("list_research_cards", (), {}),
    ("get_research_card", (), {"card_id": 1}),
    ("list_paper_tasks", (), {}),
    ("get_framework_health", (), {}),
    ("get_jobs", (), {}),
    ("get_selfcheck", (), {}),
    ("get_health_report", (), {}),
    ("get_kline", ("sh600519",), {"limit": 3}),
    ("get_valuation", ("sh600519",), {"limit": 3}),
    ("get_quote", ("sh600519",), {}),
    ("get_positions", (), {}),
    ("list_factors", (), {}),
    ("search_articles", (), {"limit": 2}),
    ("get_latest_digest", (), {}),
    ("get_task_runs", (), {"limit": 3}),
    ("get_table_freshness", (), {"limit": 5}),
    ("get_alert_log", (), {"days": 2, "limit": 3}),
]

# 工具 → 平台路径（不含 /api/v1 前缀），用来和 openapi 核对
_TOOL_PATHS: dict[str, str] = {
    "list_strategies": "/strategy/strategies",
    "get_backtests": "/strategy/backtests",
    "get_signal_stats": "/signal/stats",
    "get_signal_actions": "/signal/actions",
    "list_research_cards": "/research/cards",
    "get_research_card": "/research/cards",
    "list_paper_tasks": "/paper/tasks",
    "get_framework_health": "/monitor/framework-health",
    "get_jobs": "/monitor/jobs",
    "get_selfcheck": "/monitor/selfcheck",
    "get_health_report": "/monitor/health-report",
    "get_kline": "/market/kline/{symbol}",
    "get_valuation": "/market/valuation/{symbol}",
    "get_quote": "/market/quote/{symbol}",
    "get_positions": "/live/positions",
    "list_factors": "/factor/registry",
    "search_articles": "/wechat/articles",
    "get_article": "/wechat/article/{art_id}",
    "get_latest_digest": "/factor/brief-digest/latest",
    # 复合来源：agent/state + auto/status 两张表一起读
    "get_task_runs": "/agent/state",
    "get_table_freshness": "/monitor/table-freshness",
    "get_alert_log": "/monitor/alert-log",
}


def _null_fields(data) -> list[str]:
    """找出「每一行都是 null」的字段名。

    这是**字段名写错**的典型症状：接口返回 `strategies`，我读 `strategy`，
    json 不报错、值就是 null，模型于是老实说「这个字段全为空」——
    2026-11-11 真踩过（get_signal_actions 的 strategy / score）。
    selftest 原来只查 ok / missing，查不出这类错误。
    """
    from collections import Counter

    rows = data if isinstance(data, list) else [data]
    rows = [r for r in rows if isinstance(r, dict)]
    if len(rows) < 2:
        return []
    keys = set(rows[0])
    for r in rows[1:]:
        keys &= set(r)
    if not keys:
        return []
    seen = Counter()
    for r in rows:
        for k in keys:
            if r.get(k) is None:
                seen[k] += 1
    return sorted(k for k in keys if seen[k] == len(rows))


def selftest() -> int:
    print(f"API_BASE = {API_BASE}")
    failed = 0
    warns: list[str] = []
    for name, args, kwargs in _SELFTEST:
        fn = globals()[f"_{name}"]
        t0 = time.perf_counter()
        try:
            res = fn(*args, **kwargs)
        except Exception as e:  # noqa: BLE001
            print(f"  ✗ {name:<22} 抛异常 {type(e).__name__}: {e}")
            failed += 1
            continue
        ms = (time.perf_counter() - t0) * 1000
        if not res.get("ok"):
            print(f"  ✗ {name:<22} {ms:6.0f}ms  {res.get('error')}")
            failed += 1
            continue
        data = res.get("data")
        size = len(data) if isinstance(data, (list, dict)) else 1
        miss = res.get("missing") or []
        flag = f"missing={len(miss)}" if miss else "ok"
        nulls = _null_fields(data)
        if nulls:
            # 只预警不算失败：有些字段本来就可能整列为空（如从未跑过的任务）
            warns.append(f"{name}: {', '.join(nulls)}")
            flag += "  ⚠ 整列为 None"
        print(f"  ✓ {name:<22} {ms:6.0f}ms  {size} 项  {flag}")
    if warns:
        print("\n⚠️ 整列为 None 的字段（多半是字段名与接口不符，去核对一下）：")
        for w in warns:
            print(f"   · {w}")
    print(f"\n{len(_SELFTEST) - failed}/{len(_SELFTEST)} 通过")
    return 1 if failed else 0


def check_urls() -> int:
    try:
        paths = openapi_paths()
    except Exception as e:  # noqa: BLE001
        print(f"拉 /openapi.json 失败：{type(e).__name__}: {e}")
        return 1
    print(f"openapi 共 {len(paths)} 个路径\n")
    bad = 0
    for tool, path in _TOOL_PATHS.items():
        full = f"/api/v1{path}"
        hit = full in paths
        print(f"  {'✓' if hit else '✗'} {tool:<22} {full}")
        bad += 0 if hit else 1
    print(f"\n{len(_TOOL_PATHS) - bad}/{len(_TOOL_PATHS)} 与 openapi 一致")
    return 1 if bad else 0


def selftest_actions() -> int:
    """审批状态机自检：不碰平台、不建盘，只验 propose/approve/consume/reject/过期。"""
    import tempfile
    from pathlib import Path

    actions.DB_PATH = Path(tempfile.mkdtemp()) / "actions.db"
    print(f"临时库 {actions.DB_PATH}")
    checks: list[tuple[str, bool]] = []

    r = actions.propose("create_paper_task", {"strategy_key": "t", "name": "测试"},
                        reason="自检", proposed_by="selftest")
    aid = r["action_id"]
    checks.append(("提议落 pending", r["status"] == "pending"))

    r2 = actions.propose("create_paper_task", {"strategy_key": "t", "name": "测试"})
    checks.append(("同提案幂等复用", r2["action_id"] == aid and r2["reused"]))

    got = actions.consume(aid)
    checks.append(("未批准不能执行", got["ok"] is False))

    a = actions.approve(aid)
    checks.append(("通过签令牌", a["ok"] and a["token_issued"]))

    got = actions.consume(aid)
    checks.append(("批准后可执行", got["ok"] and got["payload"]["name"] == "测试"))

    got2 = actions.consume(aid)
    checks.append(("令牌一次性", got2["ok"] is False))

    r3 = actions.propose("card_transition", {"card_id": 1, "to_state": "watch"})
    rj = actions.reject(r3["action_id"], "太短")
    checks.append(("否决要理由", rj["ok"] is False))
    rj = actions.reject(r3["action_id"], "证据不足，等下一轮回测再说")
    checks.append(("否决成功", rj["ok"] and actions.get(r3["action_id"])["status"] == "rejected"))

    r4 = actions.propose("card_transition", {"card_id": 2, "to_state": "retired"}, ttl_min=-1)
    actions.expire_stale()
    checks.append(("超时自动过期", actions.get(r4["action_id"])["status"] == "expired"))

    for name, passed in checks:
        print(f"  {'✓' if passed else '✗'} {name}")
    bad = [n for n, p in checks if not p]
    print(f"\n{len(checks) - len(bad)}/{len(checks)} 通过")
    return 1 if bad else 0


def main(argv: list[str]) -> int:
    if "--selftest" in argv:
        return selftest()
    if "--selftest-actions" in argv:
        return selftest_actions()
    if "--check-urls" in argv:
        return check_urls()
    mcp.run("stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
