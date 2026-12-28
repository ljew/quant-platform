"""组合回测引擎（多标的、横截面因子、定期调仓）。

与单标的 BacktestEngine 并存：本引擎面向指数增强、多因子选股等组合策略，
输入为『股票池各标的日K + 基准指数日K』，按交易日驱动，在每个调仓日把
当期横截面行情注入策略，由策略完成选股与调仓。

设计要点：
- 多头组合、按目标仓位（百分比）调仓；
- 信号日收盘后形成目标仓位，下一交易日开盘成交，计入佣金、滑点与税费；
- 停牌/未上市标的采用前向填充（ffill）定价，但因子历史只取真实交易日；
- 基准为传入的指数日K，输出策略净值、基准净值、超额收益与信息比率(IR)。
"""
from __future__ import annotations
from bisect import bisect_right

import logging
import math
import statistics
from dataclasses import dataclass, field
from typing import Any, List, Optional

from app.core.engine.base_strategy import Mode, PortfolioStrategy
from app.core.rules.limit import limit_trigger
from app.core.cost_defaults import (
    COMMISSION, SLIPPAGE, STAMP_TAX, MIN_COMMISSION, RISK_FREE_RATE,
)

logger = logging.getLogger("quant.portfolio")


@dataclass
class PTrade:
    date: str
    symbol: str
    side: str          # BUY / SELL
    price: float
    shares: float
    cash_after: float
    commission: float
    pnl: float = 0.0   # SELL 的已实现盈亏
    signal_type: str = ""     # 触发该笔成交的信号类型（如"选股买入"/"调出清仓"）
    signal_reason: str = ""   # 触发该笔成交的数据支撑说明（为何买/卖）


@dataclass
class PEquityPoint:
    date: str
    equity: float
    benchmark: float
    hedged: float = 0.0   # 市场中性（对冲 beta 后）净值


@dataclass
class PortfolioResult:
    universe_size: int
    symbols_used: int
    start: str
    end: str
    strategy_key: str
    params: dict
    initial_cash: float
    final_equity: float
    total_return: float
    annual_return: float
    max_drawdown: float
    sharpe: float
    benchmark_total_return: float
    excess_return: float
    info_ratio: float
    trade_count: int
    win_rate: float = 0.0   # 调仓区间超额收益为正的占比（组合胜率）
    equity_curve: List[PEquityPoint] = field(default_factory=list)
    trades: List[PTrade] = field(default_factory=list)
    holdings: List[dict] = field(default_factory=list)          # 每次调仓后的持仓权重快照
    industry_distribution: dict = field(default_factory=dict)    # 期末行业分布 {行业: 权重}
    factor_analysis: Optional[dict] = None                        # 因子 IC/IR 研究（None=未计算/单标的）
    # 风险约束（借鉴 ai-hedge-fund 的 risk/limits 思想）：每次调仓执行前的硬上限与触发记录
    risk_limits: Optional[dict] = None                           # {max_position_pct, max_gross_exposure}
    risk_clamps: list = field(default_factory=list)              # 每次调仓被截断的记录（审计用）
    # 市场中性（对冲 beta）视角下的净值与绩效
    hedged_beta: float = 0.0
    hedged_total_return: float = 0.0
    hedged_annual_return: float = 0.0
    hedged_sharpe: float = 0.0
    hedged_max_drawdown: float = 0.0


class PortfolioContext:
    """注入给组合策略的运行时上下文（回测版）。"""

    def __init__(self, engine: "PortfolioBacktestEngine", params: dict):
        self.engine = engine
        self.params = params
        self.mode = Mode.BACKTEST
        self.date: Optional[str] = None

    # —— 行情查询 ——
    def universe(self) -> List[str]:
        """当前调仓日的合法股票池。

        若引擎注入了时点成分股成员资格(membership)，则只返回『截至今日的
        最新成分股快照』内的标的，从而消除前视/幸存者偏差；否则返回全部已载入标的。
        """
        if self.date is None or not self.engine.membership:
            return self.engine.universe
        mem = self.engine._members_on(self.date)
        if not mem:
            return self.engine.universe
        return [s for s in self.engine.universe if s in mem]

    def price(self, symbol: str) -> Optional[float]:
        return self.engine._price_today(symbol)

    def history(self, symbol: str, n: int) -> Optional[List[float]]:
        """截至今日的真实交易日收盘价序列（最近 n 个）。不足返回 None。"""
        h = self.engine.hist[symbol]
        if len(h) < n:
            return None
        return h[-n:]

    def history_dates(self, symbol: str, n: int) -> Optional[List[str]]:
        """与 history() 对齐的交易日序列（最近 n 个）。"""
        h = self.engine.hist_dates.get(symbol, [])
        if len(h) < n:
            return None
        return h[-n:]

    def benchmark_aligned(self, symbol: str) -> List[Optional[float]]:
        """返回与『该标的自身交易日』对齐的基准收盘价序列（无基准日为 None）。

        用于计算 BETA / 特异度(残差波动) 等需要市场收益的因子：直接按标的
        自身的 hist_dates 取基准收盘价，完美规避个股停牌/数据缺口导致的错位。
        """
        dates = self.engine.hist_dates.get(symbol, [])
        return [self.engine.bench_map.get(d) for d in dates]

    def position(self, symbol: str) -> float:
        return self.engine.positions.get(symbol, 0.0)

    def positions(self) -> dict:
        return {k: v for k, v in self.engine.positions.items() if v > 0}

    def attribute(self, symbol: str, key: str):
        """查询标的截面属性。

        估值类（pe_ttm / pb / market_cap）**按当前回测日期取值**（PIT）；
        行业、名称等静态属性直接读快照。
        """
        if key in _PIT_KEYS and self.date:
            v = self.engine.valuation_at(symbol, key, self.date)
            if v is not None:
                return v
        return (self.engine.attributes.get(symbol, {}) or {}).get(key)

    def report_factor(self, symbol: str, name: str, value: float) -> None:
        """策略在 rebalance 中上报各因子暴露，供引擎做 IC/IR 因子研究。"""
        self.engine._pending_factors.append(
            {"symbol": symbol, "name": name, "value": float(value)}
        )

    def cost(self, symbol: str) -> float:
        """当前持仓的成本价（无持仓返回 0）。止损判断用。"""
        return float(self.engine.avg_cost.get(symbol, 0.0) or 0.0)

    def history_high(self, symbol: str, n: int):
        """截至今日的最高价序列（最近 n 个，与 history() 逐日对齐）。"""
        h = self.engine.hist_high.get(symbol, [])
        if len(h) < n:
            return None
        return h[-n:]

    def first_date(self, symbol: str):
        """该标的在本轮回测中的首个交易日（近似上市天数过滤用）。"""
        d = self.engine.hist_dates.get(symbol, [])
        return d[0] if d else None

    def benchmark_history(self, n: int):
        """基准收盘价序列（最近 n 个交易日），趋势/择时判断用。"""
        h = self.engine.bench_hist
        return h[-n:] if len(h) >= n else None

    def financial(self, symbol: str) -> list:
        """PIT 财务明细 [{ann_date, end_date, roe, ocf, capex, total_assets}, ...]。

        仅当装配层注入 financials_raw 时非空；调用方须自行按 ann_date <= 今日 过滤。
        """
        return self.engine.financials_raw.get(symbol, [])

    def attributes_snapshot(self) -> dict:
        """当前持仓权重快照 {symbol: weight}。"""
        eq = self.engine._equity_today()
        snap: dict = {}
        if eq <= 0:
            return snap
        for sym, sh in self.engine.positions.items():
            if sh > 0:
                p = self.engine._price_today(sym)
                if p:
                    snap[sym] = round(sh * p / eq, 4)
        return snap

    # —— 下单 ——
    # 注意：以下两个方法不再直接撮合，而是把目标仓位『缓冲』起来；待策略 rebalance
    # 全部完成后，由引擎 _flush_pending_orders 统一做风险约束(apply_limits)再撮合。
    # 这样实现了 ai-hedge-fund 的「views(策略视图) 与 positions(组合构建/风控) 分离」。
    def order_target(self, symbol: str, shares: float, signal_type: str = "", signal_reason: str = "") -> None:
        self.engine._pending_orders.append(
            {"kind": "shares", "symbol": symbol, "value": float(shares),
             "signal_type": signal_type, "signal_reason": signal_reason}
        )

    def order_target_percent(self, symbol: str, pct: float, signal_type: str = "", signal_reason: str = "") -> None:
        pct = max(0.0, min(1.0, float(pct)))
        self.engine._pending_orders.append(
            {"kind": "pct", "symbol": symbol, "value": pct,
             "signal_type": signal_type, "signal_reason": signal_reason}
        )


# 需要按时点取值的估值字段。其余属性（industry / name / list_date）是
# 相对静态的，用最新快照不会造成前视。
_PIT_KEYS = frozenset({"pe_ttm", "pb", "market_cap"})


class PortfolioBacktestEngine:
    def __init__(
        self,
        data: dict[str, List[dict]],
        benchmark: List[dict],
        initial_cash: float = 1_000_000.0,
        commission: float = COMMISSION,
        slippage: float = SLIPPAGE,
        rebalance_period: int = 21,
        warmup: int = 60,
        min_commission: float = MIN_COMMISSION,
        lot_size: int = 100,
        limit_enabled: bool = True,
        cash_buffer: float = 0.005,
        attributes: dict | None = None,
        valuation: dict | None = None,
        membership: list | None = None,
        risk_limits: dict | None = None,
        fundamentals: dict | None = None,
        financials_raw: dict | None = None,
        start_date=None,
        stamp_tax: float = STAMP_TAX,
        risk_free_rate: float = RISK_FREE_RATE,
    ):
        self.data = data
        self.benchmark = benchmark
        self.initial_cash = float(initial_cash)
        self.commission = float(commission)
        # 成本口径对齐 backtest_engine / xq（M1-3，2026-10-08）：加印花税（仅卖出）
        self.stamp_tax = float(stamp_tax)
        self.risk_free_rate = float(risk_free_rate)
        self.slippage = float(slippage)
        self.rebalance_period = int(rebalance_period)
        # ⚠️ 预热边界必须锚到「用户请求的起始日」，而不是一个固定天数。
        #    取数窗口为了给长回看因子备足历史会往前提（可能提前一年以上），
        #    若 warmup 用固定天数，策略会在 req.start 之前就跑起来 / 或白白跳过一段。
        #    这里把 warmup 定成「dates 中第一个 >= start_date 的位置」，两者兼顾。
        self.warmup = int(warmup)  # 占位，稍后按 start_date 校正
        # 交易日历：所有股票 + 基准的交易日并集，升序
        dset = set()
        for sym, bars in data.items():
            for b in bars:
                dset.add(b["date"])
        for b in benchmark:
            dset.add(b["date"])
        self.dates = sorted(dset)

        self.warmup = int(warmup)
        if start_date is not None and self.dates and warmup is not None:
            sd0 = str(start_date)[:10]
            lo, hi = 0, len(self.dates)
            while lo < hi:                       # 二分找第一个 >= sd0 的位置
                mid = (lo + hi) // 2
                if str(self.dates[mid])[:10] < sd0:
                    lo = mid + 1
                else:
                    hi = mid
            self.warmup = max(self.warmup, min(lo, len(self.dates) - 1))
        # 实盘化参数
        self.min_commission = float(min_commission)
        self.lot_size = int(lot_size)
        self.limit_enabled = bool(limit_enabled)
        self.cash_buffer = float(cash_buffer)
        # 标的截面属性（行业/名称/上市日），由调用方注入。
        # ⚠️ 这里的 market_cap / pe_ttm / pb 是**最新快照**，只能用于
        # 「不需要时点」的场景（行业分类、ST 名称）。估值类取值一律走
        # valuation_at()，否则等于用今天的估值去选三年前的股（前视）。
        self.attributes: dict = attributes or {}
        # 日频估值序列 {symbol: {"dates": [...], "pe_ttm": [...], "pb": [...],
        #                        "total_mv": [...]}}，dates 升序。
        # 由装配层从 stock_valuation_daily 载入；为空时 attribute() 退回快照
        # （并会被 eval_profile 标成 fallback）。
        self.valuation: dict = valuation or {}
        # 时点(point-in-time)成分股成员资格：[(trade_date_str, {symbol}), ...] 升序。
        # 为空表示关闭 PIT 过滤（沿用全部已载入标的，兼容旧行为）。
        self.membership: list = list(membership) if membership else []
        # 风险约束（借鉴 ai-hedge-fund risk/limits）：每调仓日的硬上限。
        # {max_position_pct: 单只最大权重(>0开启), max_gross_exposure: 组合总敞口上限(>0开启)}。
        # <=0 视为关闭（不约束，行为同旧版）。
        self.risk_limits: dict = {
            "max_position_pct": float(risk_limits.get("max_position_pct", 0) or 0) if risk_limits else 0.0,
            "max_gross_exposure": float(risk_limits.get("max_gross_exposure", 0) or 0) if risk_limits else 0.0,
        }
        # 基本面历史快照 {symbol: [{report_date, roe, revenue_yoy, profit_yoy}, ...]}（PIT 时序因子用）。
        self.fundamentals: dict = fundamentals or {}
        # PIT 财务明细 {symbol: [{ann_date, end_date, roe, ocf, capex, total_assets}, ...]}
        # 供需要现金流/总资产的策略（如 FCF/OE）做点-in-time 查询，只在装配层显式注入时生效。
        self.financials_raw: dict = financials_raw or {}
        self.holdings_snapshots: list[dict] = []
        # 因子研究（IC/IR）：上期因子记录 / 每期 IC 序列 / 当期待收集因子
        self.factor_records: list[dict] = []
        self.factor_ic_series: list[dict] = []
        self._pending_factors: list[dict] = []
        self._factor_history: list[dict] = []   # {date, records} 每调仓日的因子记录快照（用于IC衰减）
        # 信号日先汇总目标仓位并做风险约束，下一交易日开盘再撮合。
        self._pending_orders: list[dict] = []
        self._pending_execution: list[dict] = []
        self._execution_prices: dict[str, float] = {}
        self._clamp_events: list[dict] = []      # 风险约束触发的截断记录（审计用）
        self.universe = list(data.keys())
        # 当日有真实行情的标的集合。停牌 / 未上市标的只有 ffill 定价、没有真实成交：
        # 估值可以继续用 ffill 价（见 _price_today），但撮合必须在 _order_target 前拦截。
        # 依据：实盘侧 app/live/target.py 同样处理「停牌卖不出，持仓保留」。
        self._tradable_today: set[str] = set()

        # 每只股票：date->close 映射 & 真实交易日收盘价历史（ffill 定价用 last_close）
        self.close_map = {
            sym: {b["date"]: float(b["close"]) for b in bars}
            for sym, bars in data.items()
        }
        self.open_map = {
            sym: {b["date"]: float(b.get("open") or b["close"]) for b in bars}
            for sym, bars in data.items()
        }
        self.hist = {sym: [] for sym in data}
        self.hist_dates = {sym: [] for sym in data}  # 与 hist 对齐的交易日
        self.high_map = {
            sym: {b["date"]: float(b.get("high") or b["close"]) for b in bars}
            for sym, bars in data.items()
        }
        self.hist_high = {sym: [] for sym in data}   # 与 hist 对齐的最高价（移动止损峰值用）
        self.positions: dict[str, float] = {sym: 0.0 for sym in data}
        self.avg_cost: dict[str, float] = {sym: 0.0 for sym in data}
        self.cash = self.initial_cash

        self.trades: List[PTrade] = []
        self.equity_curve: List[PEquityPoint] = []
        self._last_close = {sym: None for sym in data}

        # 基准对齐
        self.bench_map = {b["date"]: float(b["close"]) for b in benchmark}
        # ⚠️ 基准起算日必须与策略一致 —— 锚到 warmup 之后的首个交易日，不能用取数窗口首日。
        #    取数窗口为了给长回看因子预热会往前提很多（可能提前一年以上），
        #    若拿 window 首日做基准，基准会白吃预热期的涨幅，而策略那段时间是空仓的，
        #    表现为「基准虚高、超额巨负」。（jk001 曾因此基准算出 +32.5%，实际 -5.2%）
        _s = self.dates[min(self.warmup, max(len(self.dates) - 1, 0))] if self.dates else None
        self.bench_first = (self.bench_map.get(_s) if _s else None) or (
            benchmark[0]["close"] if benchmark else None
        )
        self.bench_hist: list[float] = []  # 与 dates 对齐的基准价格（每日更新）
        self.rebalance_errors = 0            # 调仓失败次数（>0 说明回测结果不可信）
        self.rebalance_first_error: str | None = None

    # ——— 行情访问 ———
    def _symbol_name(self, symbol: str) -> str:
        """标的证券名称（ST 识别用）。attributes 未注入 name 时返回空串，
        此时 ST 退化为主板 10% 的涨跌停幅度（已知偏差，见 core/rules/limit.py）。"""
        return str((self.attributes.get(symbol, {}) or {}).get("name") or "")

    def valuation_at(self, symbol: str, key: str, date: str):
        """按交易日期取估值（PIT）。无数据返回 None，由调用方决定退回快照还是置空。

        用 bisect 找「<= date 的最后一个点」：当日停牌/未更新时自然回落到
        上一个有效值，比分区间更安全（不会突然变 None 把股票踢出池子）。
        """
        seq = self.valuation.get(symbol)
        if not seq:
            return None
        arr = seq.get(key)
        dates = seq.get("dates")
        if not arr or not dates:
            return None
        d = str(date)[:10]
        i = bisect_right(dates, d) - 1
        if i < 0:
            return None
        return arr[i]

    def _price_today(self, symbol: str):
        return self._last_close.get(symbol)

    def _members_on(self, date_str: str) -> set:
        """返回截至 date_str 最新的成分股快照集合（时点成员资格）。"""
        if not self.membership:
            return set()
        res: set = set()
        for ds, s in self.membership:
            if ds <= date_str:
                res = s
            else:
                break
        return res

    def _equity_today(self) -> float:
        eq = self.cash
        for sym, sh in self.positions.items():
            p = self._last_close.get(sym)
            if p and sh > 0:
                eq += sh * p
        return eq

    # ——— 撮合 ———
    def _order_target(self, ctx: PortfolioContext, symbol: str, target_shares: float,
                      signal_type: str = "", signal_reason: str = "") -> None:
        # 停牌 / 当日无行情：只有 ffill 定价，没有真实成交。卖出停牌股在实盘卖不掉，
        # 买入停牌股也买不进；不拦截的话回测会凭空获得流动性，净值系统性偏乐观。
        if symbol not in self._tradable_today:
            return
        price = self._execution_prices.get(symbol) or self._last_close.get(symbol)
        if price is None or price <= 0:
            return
        cur = self.positions.get(symbol, 0.0)
        delta = target_shares - cur
        if abs(delta) < 1e-6:
            return
        is_buy = delta > 0
        # 涨跌停限制：涨停买不进、跌停卖不出。幅度按板块取（主板 10% / 创业板科创板
        # 20% / 北交所 30% / ST 5%），阈值含 0.5pp 缓冲。与实盘 live/guard.py 共用
        # core/rules.limit —— 两侧口径不一致会让回测净值与实盘表现系统性背离。
        if self.limit_enabled:
            h = self.hist.get(symbol, [])
            prev = h[-1] if h else None
            if prev and prev > 0:
                chg = price / prev - 1.0
                band = limit_trigger(symbol, self._symbol_name(symbol))
                if is_buy and chg >= band:
                    return
                if (not is_buy) and chg <= -band:
                    return
        # 最小交易单位（手）：向下取整到 lot_size 的整数倍
        if self.lot_size and self.lot_size > 1:
            signed = 1 if is_buy else -1
            delta = math.floor(abs(delta) / self.lot_size) * self.lot_size * signed
            if abs(delta) < 1e-6:
                return
        exec_price = price * (1 + self.slippage * (1 if is_buy else -1))
        notional = abs(delta) * exec_price
        commission = max(notional * self.commission, self.min_commission)
        # 印花税：仅卖出收取，万5（M1-3）
        stamp = notional * self.stamp_tax if not is_buy else 0.0
        pnl_val = 0.0
        if is_buy:
            new_shares = cur + delta
            if cur > 0:
                self.avg_cost[symbol] = (
                    self.avg_cost[symbol] * cur + exec_price * delta + commission
                ) / new_shares
            else:
                self.avg_cost[symbol] = exec_price + (commission / delta if delta else 0.0)
            self.positions[symbol] = new_shares
            self.cash -= notional + commission
            side = "BUY"
        else:
            pnl_val = (exec_price - self.avg_cost.get(symbol, exec_price)) * (-delta) - commission - stamp
            self.cash += notional - commission - stamp
            self.positions[symbol] = cur - (-delta)
            if self.positions[symbol] <= 1e-9:
                self.positions[symbol] = 0.0
                self.avg_cost[symbol] = 0.0
            side = "SELL"
        self.trades.append(
            PTrade(
                date=ctx.date or "",
                symbol=symbol,
                side=side,
                price=round(exec_price, 4),
                shares=round(abs(delta), 2),
                cash_after=round(self.cash, 2),
                commission=round(commission, 2),
                pnl=round(pnl_val, 2),
                signal_type=signal_type,
                signal_reason=signal_reason,
            )
        )

    # ——— 风险约束（借鉴 ai-hedge-fund risk/limits：views 与 positions 分离）———
    @staticmethod
    def _apply_risk_limits(weights: dict, limits: dict) -> tuple[dict, list]:
        """对目标权重施加硬上限，返回 (截断后权重, 触发记录)。

        顺序与幂等性同 ai-hedge-fund：
        1) 单只上限 max_position_pct：|w| 超限则截断到上限（保留方向）；
        2) 总敞口上限 max_gross_exposure：若 Σ|w| 仍超限，整体按比例缩小。
        被截断的敞口留在现金，不重分配（避免风控放大持仓）。
        <=0 的限额视为关闭。
        """
        clamped = dict(weights)
        clamps: list = []
        mpp = float(limits.get("max_position_pct", 0) or 0)
        if mpp > 0:
            for sym in sorted(clamped):
                w = clamped[sym]
                if abs(w) > mpp:
                    new_w = mpp if w > 0 else -mpp
                    clamps.append({"limit": "max_position_pct", "ticker": sym,
                                   "before": round(w, 4), "after": round(new_w, 4)})
                    clamped[sym] = new_w
        mge = float(limits.get("max_gross_exposure", 0) or 0)
        if mge > 0:
            gross = sum(abs(w) for w in clamped.values())
            if gross > mge:
                scale = mge / gross
                clamped = {s: w * scale for s, w in clamped.items()}
                clamps.append({"limit": "max_gross_exposure", "ticker": None,
                               "before": round(gross, 4), "after": round(mge, 4)})
        return clamped, clamps

    def _flush_pending_orders(self, ctx: "PortfolioContext") -> None:
        """把 rebalance 期间缓冲的目标仓位统一做风险约束后进入挂单队列。

        先汇总每只标的的目标权重（pct 直接取；shares 折算为 equity 占比），
        再 apply_limits 截断，最后按截断后权重生成订单，在下一交易日开盘撮合。
        成交记录使用实际成交日，而不是本次信号日。
        """
        if not self._pending_orders:
            return
        targets: dict[str, float] = {}
        meta: dict[str, dict] = {}
        for o in self._pending_orders:
            sym = o["symbol"]
            if o["kind"] == "pct":
                targets[sym] = o["value"]
            else:
                price = self._price_today(sym)
                eq = self._equity_today()
                targets[sym] = (o["value"] * price / eq) if (price and eq > 0) else 0.0
            meta[sym] = {"signal_type": o["signal_type"], "signal_reason": o["signal_reason"]}
        self._pending_orders = []

        # ⚠️ 必须是「没有任何标的」才返回，不能判断权重是否全为 0：
        #    止损/止盈/风控清仓这类「当日只有卖出」的场景，targets 值全是 0.0，
        #    用 any(targets.values()) 会把整批卖单判成空单直接丢弃 →
        #    日频风控全线失效（jk 系列六年 131 次止损触发、0 笔成交）。
        if not targets:
            return

        clamped, clamps = self._apply_risk_limits(targets, self.risk_limits)
        self._clamp_events.extend(clamps)

        for sym, w in clamped.items():
            price = self._price_today(sym)
            if price is None or price <= 0:
                continue
            eq = self._equity_today()
            avail = eq * (1.0 - self.cash_buffer)
            target_shares = (avail * w) / price
            m = meta.get(sym, {})
            self._pending_execution.append({
                "symbol": sym, "target_shares": target_shares,
                "signal_type": m.get("signal_type", ""),
                "signal_reason": m.get("signal_reason", ""),
            })

    # ——— 主循环 ———
    def run(self, strategy_class: type, params: dict) -> PortfolioResult:
        if not self.dates:
            raise ValueError("回测数据为空")
        strat: PortfolioStrategy = strategy_class()
        ctx = PortfolioContext(self, params)
        strat.init(ctx)

        n = len(self.dates)
        bench_last = self.bench_first

        for i, d in enumerate(self.dates):
            self._tradable_today = {
                sym for sym in self.universe if self.close_map.get(sym, {}).get(d) is not None
            }
            ctx.date = d
            # 先执行上一信号日的目标仓位；卖单优先释放现金。实际成交日的
            # 停牌与涨跌停状态在这里判断，不在信号日提前假设可成交。
            if self._pending_execution:
                self._execution_prices = {
                    sym: self.open_map.get(sym, {}).get(d)
                    for sym in self.universe
                    if self.open_map.get(sym, {}).get(d) is not None
                }
                pending = sorted(
                    self._pending_execution,
                    key=lambda o: o["target_shares"] >= self.positions.get(o["symbol"], 0.0),
                )
                self._pending_execution = []
                for order in pending:
                    self._order_target(
                        ctx, order["symbol"], order["target_shares"],
                        order["signal_type"], order["signal_reason"],
                    )
                self._execution_prices = {}

            for sym in self.universe:
                c = self.close_map.get(sym, {}).get(d)
                if c is not None:
                    self._last_close[sym] = c
                    self.hist[sym].append(c)
                    self.hist_dates[sym].append(d)
                    hh = self.high_map.get(sym, {}).get(d)
                    self.hist_high[sym].append(float(hh) if hh else c)

            if d in self.bench_map:
                bench_last = self.bench_map[d]
            self.bench_hist.append(bench_last)
            bench_equity = (
                self.initial_cash * (bench_last / self.bench_first)
                if self.bench_first else self.initial_cash
            )

            if i >= self.warmup:
                ctx.date = d
            if i >= self.warmup and (i - self.warmup) % self.rebalance_period == 0:
                # 1) 用本期价格对上期因子记录算区间收益，得到本期截面 IC
                ic = self._compute_period_ic(d)
                if ic is not None:
                    self.factor_ic_series.append(ic)
                # 2) 执行策略调仓，期间策略通过 ctx.report_factor 填充 _pending_factors
                self._pending_factors = []
                self._pending_orders = []
                try:
                    strat.rebalance(ctx, d)
                except MemoryError:
                    # 内存耗尽必须冒泡：被 except Exception 吞掉会变成「少调仓一次」，
                    # 回测照常出数但收益漂移（2026-12-27 实测 ulimit -v 下 jk001r
                    # 同一份数据跑出 +117.88% / +121.90% / +123.05%）。
                    raise
                except Exception as e:  # noqa: BLE001
                    # ⚠️ 不能只记日志：调仓持续抛异常会让策略「永远空仓」，
                    #    表现为收益恒 0、0 成交，却看不出是 bug 还是真的没信号。
                    #    这里累计次数并保留首条错误，调用方可据此判定回测无效。
                    self.rebalance_errors += 1
                    if self.rebalance_first_error is None:
                        self.rebalance_first_error = f"{d}: {type(e).__name__}: {e}"
                    logger.warning(f"rebalance {d} failed: {e}")
                # 2b) 统一做风险约束(apply_limits)后再撮合成交（views 与 positions 分离）
                self._flush_pending_orders(ctx)
                # 3) 保存本期因子记录（含本期价格），供下期计算 IC
                self.factor_records = self._collect_factor_records()
                # 3a) 存档本期的因子记录 + 全量价格快照，用于事后IC衰减/Brinson
                price_snap = {s: self._price_today(s) for s in self.universe}
                self._factor_history.append({
                    "date": d, "records": self.factor_records, "price_snap": price_snap,
                })
                # 4) 记录调仓后的持仓权重快照
                self.holdings_snapshots.append({"date": d, "positions": ctx.attributes_snapshot()})
            elif i >= self.warmup and hasattr(strat, "on_bar"):
                # 非调仓日的日频回调：给策略跑止损/风控等必须每日执行的逻辑。
                # 老策略没有 on_bar 方法 → 行为完全不变。
                self._pending_orders = []
                try:
                    strat.on_bar(ctx, d)
                except MemoryError:
                    raise
                except Exception as e:  # noqa: BLE001
                    logger.warning(f"on_bar {d} failed: {e}")
                self._flush_pending_orders(ctx)

            if i >= self.warmup:
                # ⚠️ 净值曲线只记录策略真正开始运行之后的日子。
                #    把预热期（策略必为空仓、而基准在涨）算进来的话：
                #      ① 基准收益虚高（白吃预热期涨幅）→ 超额被系统性低估
                #      ② 前面一段"收益恒为 0"拉低年化与夏普
                eq = self._equity_today()
                self.equity_curve.append(
                    PEquityPoint(date=d, equity=round(eq, 2), benchmark=round(bench_equity, 2))
                )

        return self._build_result(strategy_class, params)

    # ——— 因子研究（IC/IR）———
    @staticmethod
    def _rank(vals):
        """平均秩（处理并列）。"""
        order = sorted(range(len(vals)), key=lambda i: vals[i])
        ranks = [0.0] * len(vals)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and vals[order[j + 1]] == vals[order[i]]:
                j += 1
            avg = (i + j) / 2.0 + 1.0
            for k in range(i, j + 1):
                ranks[order[k]] = avg
            i = j + 1
        return ranks

    @staticmethod
    def _spearman(xs, ys):
        n = len(xs)
        if n < 3:
            return None
        rx = PortfolioBacktestEngine._rank(xs)
        ry = PortfolioBacktestEngine._rank(ys)
        mx = sum(rx) / n
        my = sum(ry) / n
        vx = sum((x - mx) ** 2 for x in rx)
        vy = sum((y - my) ** 2 for y in ry)
        if vx <= 0 or vy <= 0:
            return 0.0
        cov = sum((rx[k] - mx) * (ry[k] - my) for k in range(n))
        return cov / math.sqrt(vx * vy)

    def _collect_factor_records(self) -> list[dict]:
        """把策略本次调仓上报的因子暴露按股票聚合，并记录本期价格。"""
        grouped: dict[str, dict] = {}
        for rec in self._pending_factors:
            grouped.setdefault(rec["symbol"], {})[rec["name"]] = rec["value"]
        return [
            {"sym": sym, "factors": facs, "price": self._price_today(sym)}
            for sym, facs in grouped.items()
        ]

    def _compute_period_ic(self, date: str):
        """用本期价格对上期因子记录算区间收益，计算本期各因子截面 Spearman IC。"""
        if not self.factor_records:
            return None
        rows = []
        for rec in self.factor_records:
            p = self._price_today(rec["sym"])
            if p and rec["price"]:
                rows.append((rec["factors"], p / rec["price"] - 1.0))
        if len(rows) < 10:
            return None
        names = list(rows[0][0].keys())
        ic = {"date": date}
        ok = False
        for nm in names:
            xs = [r[0][nm] for r in rows]
            ys = [r[1] for r in rows]
            s = self._spearman(xs, ys)
            if s is not None:
                ic[nm] = round(s, 4)
                ok = True
        return ic if ok else None

    def _summarize_factor_analysis(self):
        """汇总因子研究全貌：IC统计 / 相关性矩阵 / IC衰减 / 因子分布 / Brinson归因。"""
        series = self.factor_ic_series
        if not series:
            return None
        names = sorted(set().union(*(set(s.keys()) - {"date"} for s in series)))
        out = {
            "periods": len(series), "ic_series": series, "factors": {},
            "universe_industry": {}, "correlation_matrix": {}, "ic_decay": [],
            "factor_distributions": {}, "brinson": {},
        }

        # ——— 基准行业分布 ———
        uni_ind: dict[str, float] = {}
        for sym in self.universe:
            ind = (self.attributes.get(sym, {}) or {}).get("industry") or "未知"
            uni_ind[ind] = uni_ind.get(ind, 0.0) + 1.0
        total_u = sum(uni_ind.values()) or 1.0
        out["universe_industry"] = {k: round(v / total_u, 4) for k, v in sorted(uni_ind.items(), key=lambda x: -x[1])}

        # ——— IC 统计 ———
        for nm in names:
            ics = [s[nm] for s in series if nm in s]
            if len(ics) < 2:
                out["factors"][nm] = {"ic_mean": round(sum(ics)/len(ics),4) if ics else 0,"ic_std":0,"ir":0,"positive_ratio":0}
                continue
            m = sum(ics) / len(ics)
            sd = statistics.pstdev(ics)
            ir = m / sd if sd > 0 else 0.0
            pos = sum(1 for x in ics if x > 0) / len(ics)
            out["factors"][nm] = {"ic_mean": round(m,4),"ic_std": round(sd,4),"ir": round(ir,4),"positive_ratio": round(pos,4)}

        # ——— 相关性矩阵（IC 序列的 Pearson 相关）———
        if len(names) >= 2:
            mat = {}
            all_ics = {nm: [s.get(nm, 0) for s in series] for nm in names}
            for a in names:
                mat[a] = {}
                for b in names:
                    xs, ys = all_ics[a], all_ics[b]
                    n_ = len(xs)
                    if n_ < 3 or a == b:
                        mat[a][b] = 1.0 if a == b else 0.0
                        continue
                    mx, my = sum(xs)/n_, sum(ys)/n_
                    vx = sum((x-mx)**2 for x in xs)
                    vy = sum((y-my)**2 for y in ys)
                    cov = sum((xs[i]-mx)*(ys[i]-my) for i in range(n_))
                    den = math.sqrt(vx * vy)
                    mat[a][b] = round(cov / den, 4) if den > 0 else 0.0
            out["correlation_matrix"] = mat

        # ——— IC 衰减（多期间前向收益的截面 IC）———
        history = self._factor_history
        horizons = [1, 2, 3, 5, 10]
        if len(history) >= 3:
            decay_series = []
            for h in horizons:
                if len(history) <= h:
                    break
                ic_row = {"horizon": h, "label": f"T→T+{h}"}
                ok = False
                for nm in names[:1]:  # 只用第一个因子名找实际因子列表
                    pass
                for nm in names:
                    xs, ys = [], []
                    for t in range(len(history) - h):
                        rec_t = history[t]["records"]
                        rec_f = history[t + h]
                        price_t = history[t].get("price_snap", {})
                        price_f = rec_f.get("price_snap", {})
                        for r_t in rec_t:
                            sym = r_t["sym"]
                            p_t = price_t.get(sym)
                            p_f = price_f.get(sym)
                            fv = r_t.get("factors", {}).get(nm)
                            if p_t and p_f and p_t > 0 and fv is not None:
                                xs.append(fv)
                                ys.append(p_f / p_t - 1.0)
                    if len(xs) >= 10:
                        ic_val = self._spearman(xs, ys)
                        if ic_val is not None:
                            ic_row[nm] = round(ic_val, 4)
                            ok = True
                if ok:
                    decay_series.append(ic_row)
            out["ic_decay"] = decay_series

        # ——— 最后一期的因子值分布 ———
        if history:
            last = history[-1]["records"]
            dist = {}
            for nm in names:
                vals = [r["factors"].get(nm) for r in last if nm in r.get("factors", {})]
                if vals:
                    dist[nm] = vals
            out["factor_distributions"] = dist

        # ——— 简化版 Brinson 归因 ———
        # 行业映射
        ind_map: dict[str, str] = {}
        for sym in self.universe:
            ind_map[sym] = (self.attributes.get(sym, {}) or {}).get("industry") or "未知"
        all_inds = sorted(set(ind_map.values()))

        # 汇总每期持仓的行业权重、组合行业收益、基准行业收益
        alloc_eff, sel_eff, icon_eff = 0.0, 0.0, 0.0
        total_excess = self.equity_curve[-1].equity / self.initial_cash - 1.0 - (
            self.bench_map.get(self.dates[-1], self.bench_first) / self.bench_first - 1.0
        )
        period_count = 0

        for h_idx in range(len(self.holdings_snapshots) - 1):
            h = self.holdings_snapshots[h_idx]
            h_next = self.holdings_snapshots[h_idx + 1]
            date_t = h["date"]
            date_f = h_next["date"]
            pos = h["positions"]
            pos_next = h_next["positions"]

            # 每只标的的期间收益
            ret_map: dict[str, float] = {}
            for sym in self.universe:
                p_t = self.close_map.get(sym, {}).get(date_t)
                p_f = self.close_map.get(sym, {}).get(date_f)
                if p_t and p_f and p_t > 0:
                    ret_map[sym] = p_f / p_t - 1.0
                else:
                    ret_map[sym] = 0.0

            # 行业级组合权重和收益
            port_w: dict[str, float] = {}
            port_r: dict[str, float] = {}
            bench_w: dict[str, float] = {}
            bench_r: dict[str, float] = {}
            for ind in all_inds:
                syms_in = [s for s in self.universe if ind_map.get(s) == ind]
                total_weight = sum(pos.get(s, 0) for s in syms_in)
                if total_weight > 0:
                    port_w[ind] = total_weight
                    port_r[ind] = sum(pos.get(s, 0) * ret_map.get(s, 0) for s in syms_in) / total_weight
                else:
                    port_w[ind] = 0.0
                    port_r[ind] = 0.0
                if syms_in:
                    bench_w[ind] = len(syms_in) / len(self.universe)
                    bench_r[ind] = sum(ret_map.get(s, 0) for s in syms_in) / len(syms_in) if syms_in else 0.0
                else:
                    bench_w[ind] = 0.0
                    bench_r[ind] = 0.0

            # 组合和基准的总期间收益
            r_p = sum(port_w.get(i, 0) * port_r[i] for i in all_inds)
            r_b = sum(bench_w.get(i, 0) * bench_r[i] for i in all_inds)
            excess_p = r_p - r_b

            alloc_e = sum((port_w.get(i, 0) - bench_w.get(i, 0)) * (bench_r[i] - r_b) for i in all_inds)
            sel_e = sum(port_w.get(i, 0) * (port_r[i] - bench_r[i]) for i in all_inds)
            inter_e = excess_p - alloc_e - sel_e

            alloc_eff += alloc_e
            sel_eff += sel_e
            icon_eff += inter_e
            period_count += 1

        out["brinson"] = {
            "allocation_effect": round(alloc_eff, 6),
            "selection_effect": round(sel_eff, 6),
            "interaction_effect": round(icon_eff, 6),
            "total_excess": round(total_excess, 6),
            "periods": period_count,
        }

        # —— alphalens 式增强：IC 月度热力图 / 分层组合 / 因子自相关（均复用 _factor_history，无需新数据）——
        out["ic_monthly"] = self._monthly_ic()
        out["quantile"] = self._quantile_analysis()
        out["factor_autocorr"] = self._factor_autocorr()

        return out

    # —— alphalens 式因子分析增强 ——
    def _monthly_ic(self) -> dict:
        """IC 月度热力图数据：{factor: {yyyymm: avg_ic}}。"""
        series = self.factor_ic_series
        if not series:
            return {}
        buckets: dict = {}
        for s in series:
            ym = s.get("date", "")[:7]
            if not ym:
                continue
            for nm, v in s.items():
                if nm == "date":
                    continue
                buckets.setdefault(nm, {}).setdefault(ym, []).append(v)
        return {
            nm: {ym: round(sum(v) / len(v), 4) for ym, v in d.items()}
            for nm, d in buckets.items()
        }

    def _factor_autocorr(self) -> dict:
        """因子秩自相关（稳定性）：相邻调仓期因子排序的 Spearman 相关均值，越接近 1 越稳定。"""
        hist = self._factor_history
        if len(hist) < 2:
            return {}
        per = [{r["sym"]: r["factors"] for r in h["records"]} for h in hist]
        names = set()
        for h in hist:
            for r in h["records"]:
                names.update(r["factors"].keys())
        out = {}
        for nm in names:
            cors = []
            for t in range(len(per) - 1):
                vt = {s: f[nm] for s, f in per[t].items() if nm in f and f[nm] is not None}
                vn = {s: f[nm] for s, f in per[t + 1].items() if nm in f and f[nm] is not None}
                common = list(set(vt) & set(vn))
                if len(common) >= 10:
                    c = self._spearman([vt[s] for s in common], [vn[s] for s in common])
                    if c is not None:
                        cors.append(c)
            if cors:
                out[nm] = round(sum(cors) / len(cors), 4)
        return out

    def _quantile_analysis(self, quantiles: int = 5) -> dict:
        """alphalens 式分层组合：每期按因子值分位，计算各组下期平均收益并累乘成净值。

        因子值已按「越大越优」取向（report_factor 约定），故第 5 组=最高因子值=最优选股。
        采用与 IC 一致的口径：下期收益 = 下期调仓日价格 / 本期调仓日价格 - 1。
        """
        hist = self._factor_history
        if len(hist) < 2:
            return {}
        names = sorted(
            set().union(*(set(r["factors"].keys()) for h in hist for r in h["records"]))
        )
        per = [
            (h["date"], {r["sym"]: (r["factors"], r["price"]) for r in h["records"]}, h.get("price_snap", {}))
            for h in hist
        ]
        ppy = 252.0 / max(1, self.rebalance_period)  # 每年调仓次数

        def cumulate(rets):
            c = 1.0
            return [round((c := c * (1 + r)) - 1, 4) for r in rets]

        def ann(pct_rets):
            if not pct_rets:
                return 0.0
            m = sum(pct_rets) / len(pct_rets)
            return round(((1 + m) ** ppy - 1) * 100, 2)

        result = {}
        for nm in names:
            group_rets = {q: [] for q in range(1, quantiles + 1)}
            spread_rets = []
            valid = 0
            for t in range(len(per) - 1):
                price_t = per[t][2]
                snap_n = per[t + 1][2]
                vals = []
                for sym, (fac, p_t) in per[t][1].items():
                    if nm not in fac:
                        continue
                    p_n = snap_n.get(sym)
                    if not p_t or not p_n or p_t <= 0:
                        continue
                    vals.append((fac[nm], p_n / p_t - 1.0))
                if len(vals) < quantiles * 3:
                    continue
                svals = sorted(vals, key=lambda x: x[0])
                n = len(svals)
                gmean = {}
                for q in range(1, quantiles + 1):
                    lo, hi = (q - 1) * n // quantiles, q * n // quantiles
                    seg = svals[lo:hi]
                    if seg:
                        gmean[q] = sum(x[1] for x in seg) / len(seg)
                if len(gmean) == quantiles:
                    valid += 1
                    for q, m in gmean.items():
                        group_rets[q].append(m)
                    spread_rets.append(gmean[quantiles] - gmean[1])
            if valid == 0:
                continue
            result[nm] = {
                "quantiles": quantiles,
                "valid_dates": valid,
                "cum_returns": {str(q): cumulate(group_rets[q]) for q in group_rets},
                "spread_cum": cumulate(spread_rets),
                "group_annual_pct": {str(q): ann(group_rets[q]) for q in group_rets},
                "spread_annual_pct": ann(spread_rets),
            }
        return result

    def _build_result(self, strategy_class, params: dict) -> PortfolioResult:
        eq = [e.equity for e in self.equity_curve]
        n = len(eq)
        start = self.dates[0]
        end = self.dates[-1]
        if n == 0:
            return PortfolioResult(
                universe_size=len(self.universe), symbols_used=0, start=start, end=end,
                strategy_key=strategy_class.__name__, params=params,
                initial_cash=self.initial_cash, final_equity=self.initial_cash,
                total_return=0.0, annual_return=0.0, max_drawdown=0.0, sharpe=0.0,
                benchmark_total_return=0.0, excess_return=0.0, info_ratio=0.0,
                trade_count=0,
            )

        total_return = eq[-1] / eq[0] - 1
        annual = ((eq[-1] / eq[0]) ** (252.0 / n) - 1) if n > 1 else 0.0

        rets = [eq[i] / eq[i - 1] - 1 for i in range(1, n)]
        if len(rets) >= 2:
            m = sum(rets) / len(rets)
            var = sum((r - m) ** 2 for r in rets) / (len(rets) - 1)
            std = math.sqrt(var)
            # Sharpe 减无风险利率（M1-5，2026-10-08）
            rf_daily = self.risk_free_rate / 252.0
            sharpe = ((m - rf_daily) / std) * math.sqrt(252.0) if std > 0 else 0.0
        else:
            sharpe = 0.0

        peak = eq[0]
        mdd = 0.0
        for e in eq:
            if e > peak:
                peak = e
            dd = (e - peak) / peak if peak > 0 else 0.0
            if dd < mdd:
                mdd = dd

        # —— 组合胜率：调仓区间组合超额收益为正的占比 ——
        win_rate = 0.0
        if self.holdings_snapshots:
            eq_map = {e.date: e.equity for e in self.equity_curve}
            bk_map = {e.date: e.benchmark for e in self.equity_curve}
            hd = [h["date"] for h in self.holdings_snapshots
                  if h["date"] in eq_map and h["date"] in bk_map]
            pos = 0
            total = 0
            for a, b in zip(hd, hd[1:]):
                rp = eq_map[b] / eq_map[a] - 1.0 if eq_map[a] > 0 else 0.0
                rb = bk_map[b] / bk_map[a] - 1.0 if bk_map[a] > 0 else 0.0
                total += 1
                if rp - rb > 0:
                    pos += 1
            win_rate = pos / total if total > 0 else 0.0

        bench = [e.benchmark for e in self.equity_curve]
        bench_ret = (bench[-1] / bench[0] - 1) if bench and bench[0] > 0 else 0.0
        bench_rets = [bench[i] / bench[i - 1] - 1 for i in range(1, n)] if len(bench) > 1 else []
        ex = [rets[i] - bench_rets[i] for i in range(min(len(rets), len(bench_rets)))]
        if ex:
            exm = sum(ex) / len(ex)
            exv = sum((x - exm) ** 2 for x in ex) / (len(ex) - 1) if len(ex) > 1 else 0.0
            exstd = math.sqrt(exv)
            ir = (exm / exstd) * math.sqrt(252.0) if exstd > 0 else 0.0
            excess = eq[-1] / eq[0] - bench[-1] / bench[0]
        else:
            ir = 0.0
            excess = 0.0

        # 期末行业分布（按当前持仓权重聚合）
        industry_dist: dict = {}
        last_eq = eq[-1] if eq else self.initial_cash
        for sym, sh in self.positions.items():
            if sh > 0:
                p = self._last_close.get(sym)
                if p and last_eq > 0:
                    w = sh * p / last_eq
                    ind = (self.attributes.get(sym, {}) or {}).get("industry") or "未知"
                    industry_dist[ind] = industry_dist.get(ind, 0.0) + w
        industry_dist = {k: round(v, 4) for k, v in sorted(industry_dist.items(), key=lambda x: -x[1])}

        # —— 市场中性（对冲 beta）净值与指标 ——
        # 组合日收益对基准日收益 OLS 估计 beta，再扣除 beta*基准 得纯 alpha 净值。
        # 说明：这是「理论对冲」视图（用基准反推），未计入股指期货基差/展期/保证金成本，
        # 真实可交易对冲需用对应股指期货合约建模，收益会略低于此处。
        hedged = [eq[0]] * n if n else []
        hedged_beta = hedged_total = hedged_annual = hedged_sharpe = hedged_mdd = 0.0
        if n > 2:
            rp = [eq[i] / eq[i - 1] - 1 for i in range(1, n)]
            rb = [bench[i] / bench[i - 1] - 1 for i in range(1, n)]
            mrp = sum(rp) / len(rp)
            mrb = sum(rb) / len(rb)
            cov = sum((rp[i] - mrp) * (rb[i] - mrb) for i in range(len(rp)))
            var_rb = sum((x - mrb) ** 2 for x in rb)
            hedged_beta = cov / var_rb if var_rb > 0 else 0.0
            rh = [rp[i] - hedged_beta * rb[i] for i in range(len(rp))]
            hedged = [self.initial_cash]
            for r in rh:
                hedged.append(hedged[-1] * (1 + r))
            hedged_total = hedged[-1] / hedged[0] - 1
            hedged_annual = (hedged[-1] / hedged[0]) ** (252.0 / n) - 1
            if rh:
                mh = sum(rh) / len(rh)
                vh = sum((x - mh) ** 2 for x in rh) / (len(rh) - 1)
                hstd = math.sqrt(vh)
                hedged_sharpe = (mh / hstd) * math.sqrt(252.0) if hstd > 0 else 0.0
            hp = hedged[0]
            for e in hedged:
                if e > hp:
                    hp = e
                dd = (e - hp) / hp if hp > 0 else 0.0
                if dd < hedged_mdd:
                    hedged_mdd = dd
        # 把对冲净值回填进 equity_curve（与 dates 对齐）
        self.equity_curve = [
            PEquityPoint(date=self.equity_curve[i].date, equity=eq[i], benchmark=bench[i], hedged=hedged[i])
            for i in range(n)
        ]

        return PortfolioResult(
            universe_size=len(self.universe),
            symbols_used=sum(1 for s in self.universe if self.hist[s]),
            start=start,
            end=end,
            strategy_key=strategy_class.__name__,
            params=params,
            initial_cash=self.initial_cash,
            final_equity=round(eq[-1], 2),
            total_return=round(total_return, 6),
            annual_return=round(annual, 6),
            max_drawdown=round(mdd, 6),
            sharpe=round(sharpe, 4),
            benchmark_total_return=round(bench_ret, 6),
            excess_return=round(excess, 6),
            info_ratio=round(ir, 4),
            trade_count=len(self.trades),
            win_rate=round(win_rate, 4),
            equity_curve=self.equity_curve,
            trades=self.trades,
            holdings=self.holdings_snapshots,
            industry_distribution=industry_dist,
            factor_analysis=self._summarize_factor_analysis(),
            risk_limits=self.risk_limits if (self.risk_limits.get("max_position_pct", 0) or 0) > 0
                       or (self.risk_limits.get("max_gross_exposure", 0) or 0) > 0 else None,
            risk_clamps=[{**c} for c in self._clamp_events],
            hedged_beta=round(hedged_beta, 4),
            hedged_total_return=round(hedged_total, 6),
            hedged_annual_return=round(hedged_annual, 6),
            hedged_sharpe=round(hedged_sharpe, 4),
            hedged_max_drawdown=round(hedged_mdd, 6),
        )
