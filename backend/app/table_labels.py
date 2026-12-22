"""全部数据表的中文名与用途（数据管道页「数据模型」展示用）。

覆盖 quant_dev.db 的 91 张表；DuckDB 的 8 张表按同名复用。
来源：models.py 的 docstring / assets_svc.py 的 _DATASETS / 各路由与调度代码。
新增表时在这里补一条，页面会自动显示中文名。
"""
from __future__ import annotations

# 表名 -> (中文名, 用途说明)
TABLE_LABELS: dict[str, tuple[str, str]] = {
    # ===== 行情 / 估值 / 复权（L1 原始）=====
    "kline_daily": ("个股日K", "全A 在市股票未复权原始 OHLCV，回测与因子的主粮"),
    "index_kline_daily": ("指数日K", "8 个核心指数日线（沪深300/中证500 等）"),
    "adj_factor_daily": ("复权因子日线", "每只股票每日复权因子，用于 hfq/qfq 现算"),
    "market_valuation_daily": ("全市场估值日线", "指数/全市场 PE、PB 等每日估值"),
    "stock_valuation_daily": ("个股估值日线", "逐日 PE_TTM/PB/市值，估值 PIT 回放的数据源"),
    "quote_snapshot": ("行情快照", "盘中/收盘抓取的行情快照"),
    "live_corporate_action": ("实盘公司行动", "实盘持仓的除权除息等公司行动记录"),

    # ===== 财报 / 元数据（L2 清洗）=====
    "stocks": ("股票列表与属性", "名称、行业、市值、估值、上市/退市状态"),
    "fundamentals_history": ("财报历史", "按报告期 PIT 的 ROE/营收/净利同比等"),
    "financials_raw": ("财务原始数据", "现金流等原始财务字段，因子检验用"),
    "index_membership": ("指数成分（PIT）", "历史成分快照，防前视；两态代码口径"),
    "ent_entity": ("实体表（知识库）", "股票/机构等实体 S1 骨架，从 stocks 播种"),
    "ent_relation": ("实体关系（知识库）", "实体间关联关系"),

    # ===== 因子（L3）=====
    "factor_daily": ("基础因子", "核心池截面 14 因子，每日更新"),
    "factor_mined_daily": ("挖掘因子（GP）", "因子表达式引擎挖掘的长表"),
    "factor_mine_results": ("因子挖掘结果", "遗传规划/寻优的产出记录"),
    "factor_registry": ("因子注册表", "已登记因子定义（FactorDef）"),
    "factor_workset": ("因子工作集", "当前启用的因子集合"),
    "factor_workset_accept_run": ("因子工作集准入记录", "因子准入/采纳的历史运行"),
    "factor_mt_state": ("因子寻优状态", "多目标寻优的中间状态"),
    "feat_registry": ("特征注册表", "机器学习特征定义"),
    "feat_value": ("特征值", "机器学习特征值存储"),
    "label_registry": ("标签注册表", "预测标签定义"),
    "label_value": ("标签值", "预测标签取值"),

    # ===== 资讯 / 情绪 / 研报 =====
    "news_feed": ("资讯流", "国内外快讯聚合（财联社/新浪/东财/tushare/研报/DeepSeek）"),
    "news_market_daily": ("全市场情绪", "每日全市场新闻打分汇总"),
    "news_stock_daily": ("个股情绪", "逐股新闻/公告打分汇总"),
    "mp_sentiment_daily": ("公众号情绪", "公众号文章词典打分日汇总"),
    "social_heat_daily": ("社交热度", "雪球/微博/股吧热度聚合"),
    "hot_brief": ("热点简报", "交易日 8 轮资讯简报原文"),
    "brief_digest": ("投资日报", "每日 21:45 汇总的投研日报"),
    "research_report": ("券商研报", "券商研报采集与摘要"),
    "market_reports": ("市场研究报告", "外部导入的市场分析报告"),

    # ===== 知识库文档（L0 语料）=====
    "doc_document": ("文档库", "外部抓取的公告/新闻语料，带 PIT 与转载归并"),
    "doc_chunk": ("文档分块", "文档切块（向量化/RAG 用）"),
    "doc_entity": ("文档实体关联", "文档与实体的关联及匹配置信度"),
    "doc_fts": ("全文检索索引", "FTS 虚拟表主表"),
    "doc_fts_config": ("全文检索配置", "FTS 分词器配置"),
    "doc_fts_data": ("全文检索数据", "FTS 倒排索引数据"),
    "doc_fts_docsize": ("全文检索文档长度", "FTS 各文档词数"),
    "doc_fts_idx": ("全文检索段索引", "FTS 内部段索引"),
    "ev_event": ("事件表（知识库）", "抽取的事件记录"),
    "ev_taxonomy": ("事件分类", "事件类型体系"),
    "qa_check": ("质检记录", "知识库回填的质量检查"),
    "ds_snapshot": ("数据集快照", "数据集构建快照"),

    # ===== ETF =====
    "etf_universe": ("ETF 池", "纳入跟踪的 ETF 列表"),
    "etf_daily_bar": ("ETF 日K", "ETF 日线行情"),
    "etf_minute_bar": ("ETF 分钟K", "ETF 分钟线"),
    "etf_quote_intraday": ("ETF 盘中行情", "ETF 盘中实时报价"),
    "etf_share_daily": ("ETF 份额明细", "逐 ETF 每日份额与申赎"),
    "etf_share_market": ("ETF 全市场份额", "全市场 ETF 份额汇总（T+1 披露）"),
    "etf_flow_daily": ("ETF 资金流", "ETF 每日资金净流入"),
    "etf_category_daily": ("ETF 分类统计", "按类别汇总的 ETF 日度统计"),

    # ===== 基金（主库中的辅助表，独立库见 fund_research.db）=====
    "fund_basic": ("基金基本信息", "基金代码/名称/类型等基础属性"),
    "fund_manager": ("基金经理", "基金经理信息"),
    "fund_nav": ("基金净值", "基金历史净值"),
    "fund_nav_month_d": ("基金净值月明细", "月度净值明细"),
    "fund_nav_year": ("基金净值年度", "年度净值汇总"),
    "fund_nav_year_d": ("基金净值年明细", "年度净值明细"),
    "fund_share_year": ("基金份额年度", "基金年度份额"),
    "fund_hold_attr": ("基金持仓属性", "持仓标的的属性标签"),
    "fund_hold_coverage": ("基金持仓覆盖", "逐基金披露持仓覆盖度"),
    "fund_industry_exposure": ("基金行业敞口", "持仓穿透后的申万一级行业敞口"),
    "fund_manager_tenure": ("基金经理任期", "基金经理任职区间"),
    "fund_master": ("基金主表", "基金主数据与状态"),
    "fund_stat_cache": ("基金统计缓存", "基金统计结果缓存"),

    # ===== 策略 / 回测 / 寻优 =====
    "strategies": ("策略定义", "已注册策略及参数模式"),
    "backtests": ("回测记录", "历史回测任务与结果摘要"),
    "optimize_runs": ("寻优记录", "参数寻优任务与结果"),
    "broker_orders": ("券商订单", "对接券商下单记录"),

    # ===== 模拟盘 / 实盘 =====
    "paper_tasks": ("模拟盘任务", "模拟盘建盘与状态"),
    "paper_trades": ("模拟盘交易", "模拟盘成交明细"),
    "paper_snapshots": ("模拟盘快照", "模拟盘净值/持仓快照"),
    "portfolio_state": ("组合状态", "组合当前持仓与净值"),
    "portfolio_exp_state": ("组合敞口状态", "组合行业/因子敞口"),
    "live_position": ("实盘持仓", "实盘当前持仓"),
    "live_decision_snapshot": ("实盘决策快照", "实盘每次决策的输入输出快照"),
    "live_order_intent": ("实盘下单意图", "实盘待执行/已执行的下单意图"),
    "live_fill": ("实盘成交", "实盘成交回报"),
    "live_equity": ("实盘净值", "实盘净值与资金曲线"),

    # ===== 信号 / 智能体 / 研究编排 =====
    "signal_daily": ("每日信号", "每日生成的选股/交易信号"),
    "signal_actions": ("信号动作", "信号对应的具体买卖动作"),
    "agent_events": ("智能体事件", "智能体运行事件日志"),
    "research_runs": ("研究运行", "研究任务运行记录"),
    "research_cards": ("研究卡片", "研究成果卡片"),
    "auto_research_runs": ("自动研究运行", "定时自动研究的运行记录"),

    # ===== 管道 / 健康 / 通知 =====
    "pipeline_runs": ("管道运行", "ETL 16 步整轮运行记录"),
    "pipeline_run_steps": ("管道步骤日志", "每步状态/行数/耗时/消息"),
    "health_rules": ("健康规则", "数据健康规则引擎的规则定义"),
    "notify_log": ("通知日志", "邮件等通知发送记录"),
    "llm_providers": ("大模型供应商", "LLM 接口配置"),
}


def label_of(table: str) -> tuple[str, str]:
    """返回 (中文名, 用途)；未登记的表给出占位，避免页面空白。"""
    return TABLE_LABELS.get(table, (table, "未登记中文说明"))
