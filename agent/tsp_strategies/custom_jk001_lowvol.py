"""jk001 移植版 — 低波动 + 动量 + 趋势 大盘选股（TSP 日线近似）

来源：quant-platform backend/app/core/strategies/jk_series.py (JKFactorStrategy / jk001)

TSP 侧无法表达的部分（已如实标注，不做假实现）：
  - 基本面 FCF/OE 因子与 ROE>0 准入：TSP enriched 列不含财务数据，且本地 financials 为空
  - 月频调仓（21 交易日）：本策略用 MAX_HOLD_DAYS = 21 近似
  - 周线趋势三档仓位（bullish/neutral/bearish）：无组合层择时，只能逐票过滤
  - 行业上限 / 银行上限、阶梯移动止损：单策略格式不支持
已尽量对齐的部分：
  - 池子：大盘（市值 >= 200 亿近似沪深300）+ 非ST + 上市 >= 250 天 + 成交额 >= 2 亿
  - 剔除科创板（原版 allow_star_market=0）
  - 动量准入：momentum_60d 代理 12-1 动量（TSP 日线字段最长 60 日动量）
  - 趋势过滤：close > ma20（原版 enable_trend_filter）
  - 不追高：change_pct <= 5%（原版 max_intraday_chg = 0.05）
  - 低波动：annual_vol_20d <= 45% 准入门槛（原版低波动因子做 z 分打分）
  - 评分：12 月动量 0.6 + 60 日动量 0.4（正向）
  - 风控：STOP_LOSS = -15%（原版固定止损），MAX_HOLD_DAYS = 21（近似月频调仓）
"""
import polars as pl

META = {
    "id": "custom_jk001_lowvol",
    "name": "jk001·低波动量（移植版）",
    "description": (
        "移植自 quant jk001：大盘池 + 动量准入 + MA20 趋势 + 不追高 + 低波上限，"
        "按 12 月/60 日动量排序。TSP 近似版，基本面 FCF/OE、月频调仓、周线择时与阶梯止损不可表达。"
    ),
    "tags": ["低波动", "动量", "大盘", "jk移植"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": {
        "price_min": 5,
        "market_cap_min": 20e9,
        "amount_min": 2e8,
        "exclude_st": True,
        "exclude_new_days": 250,
    },
    "params": [
        {
            "id": "min_momentum_60d",
            "label": "60日动量下限",
            "type": "float",
            "default": 0.0,
            "min": -0.3,
            "max": 0.5,
            "step": 0.01,
        },
        {
            "id": "max_vol_20d",
            "label": "20日年化波动上限",
            "type": "float",
            "default": 0.45,
            "min": 0.15,
            "max": 1.0,
            "step": 0.01,
        },
        {
            "id": "enable_trend",
            "label": "要求收盘价站上MA20",
            "type": "bool",
            "default": True,
        },
        {
            "id": "max_chg_pct",
            "label": "当日最大涨幅（不追高）",
            "type": "float",
            "default": 0.05,
            "min": 0.01,
            "max": 0.10,
            "step": 0.01,
        },
        {
            "id": "exclude_star",
            "label": "剔除科创板688",
            "type": "bool",
            "default": True,
        },
    ],
    "scoring": {"momentum_120d": 0.6, "momentum_60d": 0.4},
    "order_by": "score",
    "descending": True,
    "limit": 30,
    "description": "移植自 quant jk001：大盘池 + 动量准入 + MA20 趋势 + 不追高 + 低波上限",
}

EXECUTION_BACKEND = "polars_expr"
ENTRY_SIGNALS = []
EXIT_SIGNALS = []
STOP_LOSS = -0.15
MAX_HOLD_DAYS = 21

RULES = """
1. 基础池：价格 > 5 元、总市值 >= 200 亿（近似沪深300 大盘池）、成交额 >= 2 亿、排除 ST、上市 >= 250 天
2. 剔除科创板（688/689 开头）
3. 动量准入：60 日动量 > 参数下限（默认 0%；原版用 12-1 动量）
4. 趋势过滤：收盘价站上 MA20
5. 不追高：当日涨幅 <= 5%
6. 低波动：20 日年化波动率 <= 45%
7. 评分：12 月动量 0.6 + 60 日动量 0.4，取前 30 只
8. 风控：固定止损 -15%，最长持有 21 个交易日（近似原版月频调仓）
"""


def filter(df: pl.DataFrame, params: dict) -> pl.Expr:
    """单日截面筛选。原版 jk001 的选股条件在 TSP 可表达范围内的最小对齐。"""
    mom_min = float(params.get("min_momentum_60d", 0.0))
    vol_max = float(params.get("max_vol_20d", 0.45))
    max_chg = float(params.get("max_chg_pct", 0.05))

    expr = (
        (pl.col("momentum_60d").fill_null(-1e9) > mom_min)
        & (pl.col("annual_vol_20d").fill_null(9.9) <= vol_max)
        & (pl.col("change_pct").fill_null(9.9) <= max_chg)
    )
    if params.get("enable_trend", True):
        expr = expr & (pl.col("close") > pl.col("ma20"))
    if params.get("exclude_star", True):
        expr = (
            expr
            & (~pl.col("symbol").str.starts_with("688"))
            & (~pl.col("symbol").str.starts_with("689"))
        )
    return expr
