import { Fragment, useCallback, useEffect, useState } from "react";
import { api, AssetsReport, AssetItem, CoverageBlock, FundPipelineStatus, HealthRuleRow, HealthReport, LineageReport } from "../api/client";
import { Badge, Card, PageHeader } from "../components/ui";
import { LineageDetail } from "../components/LineageDetail";
import { SchemaBrowser } from "../components/SchemaBrowser";
import { useTheme, ThemeColors } from "../theme";

/** 数据管道页：数据资产 → 源头 → 血缘 → 处理步骤 → 任务执行 → 健康度。 */

type Status = "ok" | "warn" | "stale" | "empty" | "na" | "RUNNING";

const STATUS_META: Record<string, { text: string; short: string }> = {
  ok: { text: "已更新至最新交易日", short: "最新" },
  warn: { text: "滞后", short: "滞后" },
  stale: { text: "已过期", short: "过期" },
  empty: { text: "无数据", short: "空" },
  // na：这类数据集当前「压根没有需要算的东西」（如没有启用中的挖掘因子），
  // 不是故障，也不该进一键修复；显示成中性灰而不是红。
  na: { text: "无需更新（不适用）", short: "不适用" },
};

function statusColor(s: string, c: ThemeColors): string {
  if (s === "ok" || s === "OK" || s === "SUCCESS") return c.down;
  if (s === "empty" || s === "FAIL" || s === "FAILED") return c.up;
  if (s === "warn" || s === "RUNNING") return c.accent;
  return c.muted;
}

const fmtRows = (n: number) =>
  n >= 10000 ? `${(n / 10000).toFixed(1)} 万` : n.toLocaleString();
const fmtDate = (d: string | null | undefined) => (d ? d.slice(0, 10) : "—");

/** 管道步骤的中文说明：做什么 → 产出落到哪 */
const STEP_DESC: Record<string, string> = {
  extract_index_kline: "拉取 8 个核心指数日K（增量）→ index_kline_daily",
  extract_stock_kline: "核心池个股前复权日K（增量）→ kline_daily + Bronze 快照",
  extract_attributes: "全市场截面属性 daily_basic → stocks（估值/市值/行业）",
  clean_bars: "K线清洗：去重、异常值剔除 → 输出质检报告",
  // 文本类步骤仍在采集（数据累积中），说明保持中性描述，不挂情绪/因子口径
  extract_eastmoney_news: "东财全市场新闻流 → Bronze/text 快照",
  extract_announcements: "上市公司公告（按 codes 精确关联，去重）→ Bronze/text",
  extract_wechat_articles: "公众号财经语料 → Bronze/text",
  clean_text: "文本清洗：分段、匹配个股提及 → Silver",
  score_sentiment: "文本打分 → Silver 文本日表（暂未接入因子）",
  compute_mined_factors: "按因子注册表计算 GP 挖掘因子 → factor_mined_daily",
  compute_factors: "截面基础因子计算（14 因子）→ factor_daily",
  sync_duckdb: "同步 SQLite → DuckDB 分析库（回测/研究读取）",
};

interface RepairState {
  running: boolean; done: number; total: number; current: string | null;
  ok: boolean | null; finished_at: string | null;
  actions: { label: string; status?: string; message?: string; run_id?: number }[];
}

export default function DataPipelinePage() {
  const { colors } = useTheme();
  const [lin, setLin] = useState<LineageReport | null>(null);
  const [health, setHealth] = useState<HealthReport | null>(null);
  const [assets, setAssets] = useState<AssetsReport | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [rules, setRules] = useState<HealthRuleRow[]>([]);
  const [rulesOpen, setRulesOpen] = useState(false);
  const [editing, setEditing] = useState<number | null>(null);
  const [editTh, setEditTh] = useState("");
  const [repair, setRepair] = useState<RepairState | null>(null);
  const [repairBusy, setRepairBusy] = useState(false);
  // 下钻状态：全貌常驻顶部，下方按「资产/血缘/执行」分层查看
  const [drill, setDrill] = useState<"assets" | "lineage" | "ops" | "model">("assets");
  const [selectedGroup, setSelectedGroup] = useState("行情");

  const refresh = useCallback(async () => {
    try {
      const [l, h, a] = await Promise.all([
        api.monitorLineage(),
        api.monitorHealth().catch(() => null),
        api.monitorAssets().catch(() => null),
      ]);
      setLin(l);
      if (h) setHealth(h);
      if (a) setAssets(a);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
    api.healthRules().then(setRules).catch(() => {});
  }, []);

  useEffect(() => {
    refresh();
    const t = setInterval(refresh, 30000);
    return () => clearInterval(t);
  }, [refresh]);

  // 一键修复：只重跑「异常数据集」对应的管道步骤（增量补数，幂等）
  const startRepair = useCallback(async (items: string[]) => {
    setRepairBusy(true);
    try {
      const r = await fetch("/api/v1/monitor/reprocess", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ items, include_warn: true }),
      }).then((x) => x.json());
      if (!r.ok) { window.alert(r.error || "无法启动修复"); return; }
      setRepair({ running: true, done: 0, total: r.total || 1, current: null, ok: null, finished_at: null, actions: [] });
    } catch (e) {
      window.alert("修复请求失败: " + (e as Error).message);
    } finally {
      setRepairBusy(false);
    }
  }, []);

  // 修复进行中：每 3s 拉进度；结束后强制刷新资产清单（绕过 120s 缓存）
  useEffect(() => {
    if (!repair?.running) return;
    const t = setInterval(async () => {
      const st = await fetch("/api/v1/monitor/reprocess/status").then((x) => x.json()).catch(() => null);
      if (!st) return;
      setRepair(st as RepairState);
      if (!st.running) {
        setTimeout(() => {
          fetch("/api/v1/monitor/assets?force=1").then((x) => x.json()).then(setAssets).catch(() => {});
        }, 1500);
      }
    }, 3000);
    return () => clearInterval(t);
  }, [repair?.running]);

  if (!lin) {
    return <div style={{ padding: 24, color: colors.muted }}>加载数据管道视图…{error}</div>;
  }

  const sum = assets?.summary;
  // 异常项数：warn/stale/empty 数据集 + 覆盖残缺的交易日
  const nBad = sum ? (sum.n_stale || 0) + (sum.n_warn || 0) + (sum.n_empty || 0) + (sum.n_partial_days || 0) : 0;
  const curGroup = assets?.groups.find((g) => g.key === selectedGroup) || assets?.groups[0];
  // 点击全貌里的层/组 → 下钻到对应视图
  const drillGroup = (key: string) => { setSelectedGroup(key); setDrill("assets"); };
  const drillLayer = (target: "assets" | "lineage" | "ops" | "model", group?: string) => {
    if (group) setSelectedGroup(group);
    setDrill(target);
  };

  const NAV: { key: "assets" | "lineage" | "ops" | "model"; label: string; hint: string }[] = [
    { key: "assets", label: "资产明细", hint: "库里实际存了什么：15 个数据集 / 4 个资产组" },
    { key: "lineage", label: "数据血缘", hint: "逐节点追溯：源 → 文件 → 步骤 → 表，点开看上下游与文件清单" },
    { key: "model", label: "数据模型", hint: "Medallion 分层与目录位置；SQLite/DuckDB 表结构可展开看样本" },
    { key: "ops", label: "执行与运行", hint: "流水线步骤 / 基金 / 运行历史 / 规则" },
  ];

  return (
    <div style={{ maxWidth: 1320, margin: "0 auto" }}>
      <PageHeader
        title="数据管道"
        desc="先看全貌，再逐层下钻：资产明细 · 数据血缘 · 数据模型（表可打开） · 执行与运行（健康度独立成页，见「数据健康」）"
        actions={
          <>
            <button
              onClick={async () => {
                setBusy(true);
                try {
                  const r = await fetch("/api/v1/monitor/pipeline/run", { method: "POST" }).then((x) => x.json());
                  if (!r.ok) window.alert(r.error || "已有任务在运行");
                  else setTimeout(refresh, 2500);
                } finally {
                  setBusy(false);
                }
              }}
              disabled={busy}
              style={{
                padding: "6px 14px", borderRadius: 7, border: `1px solid ${colors.accent}`,
                background: `${colors.accent}14`, color: colors.accent,
                cursor: busy ? "wait" : "pointer", fontSize: 12.5,
              }}
            >
              ▶ 立即运行
            </button>
            <span style={{ fontSize: 11.5, color: colors.muted }}>
              最近运行 #{lin.last_run?.run_id} · {lin.last_run?.status} ·{" "}
              {lin.last_run?.started_at?.slice(0, 16).replace("T", " ")}
            </span>
          </>
        }
      />

      {/* —— ⓿ 结论条：数据到底新不新鲜 —— */}
      {sum && (
        <div
          style={{
            padding: "12px 16px", borderRadius: 10, marginBottom: 14,
            background: sum.verdict_level === "ok" ? `${colors.down}10` : sum.verdict_level === "warn" ? `${colors.accent}10` : `${colors.up}10`,
            border: `1px solid ${sum.verdict_level === "ok" ? colors.down : sum.verdict_level === "warn" ? colors.accent : colors.up}55`,
          }}
        >
          <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 14 }}>
            <span style={{ fontSize: 15 }}>{sum.verdict_level === "ok" ? "✅" : sum.verdict_level === "warn" ? "⚠️" : "🔴"}</span>
            <b style={{ fontSize: 14, color: statusColor(sum.verdict_level, colors) }}>{sum.verdict}</b>
            <span style={{ fontSize: 12.5, color: colors.muted }}>
              行情最新交易日 <b className="num" style={{ color: colors.text }}>{fmtDate(sum.latest_trade_date)}</b>
              {sum.lag_trading_days !== null && (
                <>
                  {" "}（滞后 <b className="num" style={{ color: statusColor(sum.verdict_level, colors) }}>{sum.lag_trading_days}</b> 个交易日
                  / {sum.lag_calendar_days} 个自然日）
                </>
              )}
            </span>
            {sum.pending_today && (
              <span style={{ fontSize: 12, color: colors.muted }}>
                ⏳ 今日（{assets?.today?.slice(5)}）尚未收盘，日线数据 16:00 后发布 —— 不计入滞后
              </span>
            )}
            <span style={{ fontSize: 12.5, color: colors.muted }}>
              覆盖 <b className="num" style={{ color: colors.text }}>{sum.symbols?.toLocaleString() ?? "—"}</b> 只标的 ·
              共 <b className="num" style={{ color: colors.text }}>{fmtRows(sum.total_rows)}</b> 行
            </span>
            {sum.worst && (
              <span style={{ fontSize: 12, color: colors.up }}>
                最滞后：{sum.worst.label}（{fmtDate(sum.worst.latest)}，滞后 {sum.worst.lag} 个交易日）
              </span>
            )}
            <button
              onClick={() => startRepair([])}
              disabled={repair?.running || repairBusy || nBad === 0}
              title={nBad === 0
                ? "当前没有异常数据集，无需修复"
                : `重跑 ${nBad} 项异常数据对应的管道步骤（增量补数，幂等，不会重复写入）`}
              style={{
                padding: "5px 12px", borderRadius: 7, border: `1px solid ${colors.accent}`,
                background: `${colors.accent}18`, color: colors.accent, fontSize: 12.5,
                cursor: repair?.running ? "wait" : nBad === 0 ? "not-allowed" : "pointer",
                opacity: repair?.running || nBad === 0 ? 0.55 : 1,
              }}
            >
              {repair?.running ? `修复中 ${repair.done}/${repair.total}` : nBad > 0 ? `🔧 一键修复（${nBad} 项）` : "🔧 一键修复"}
            </button>
          </div>

          {/* 修复进度：当前动作 + 各步结果 */}
          {repair && (repair.running || repair.finished_at) && (
            <div style={{ marginTop: 9, padding: "8px 10px", borderRadius: 7, background: colors.tableStripe, fontSize: 12 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 9, flexWrap: "wrap" }}>
                <b style={{ color: repair.ok === false ? colors.up : repair.ok ? colors.down : colors.accent }}>
                  {repair.running ? "修复进行中" : repair.ok ? "修复完成" : "修复完成（有失败项）"}
                </b>
                <span style={{ color: colors.muted }}>{repair.done}/{repair.total} · {repair.current || "—"}</span>
                {!repair.running && repair.finished_at && (
                  <span style={{ color: colors.muted }}>{repair.finished_at.slice(11, 19)}</span>
                )}
              </div>
              {repair.actions.length > 0 && (
                <div style={{ marginTop: 6, display: "flex", flexDirection: "column", gap: 3 }}>
                  {repair.actions.map((a, i) => (
                    <div key={i} style={{ fontSize: 11.5, color: a.status === "FAIL" ? colors.up : a.status === "OK" ? colors.down : colors.muted }}>
                      {a.status === "OK" ? "✅" : a.status === "FAIL" ? "❌" : a.status === "RUNNING" ? "⏳" : "·"} {a.label}
                      {a.run_id ? ` （管道 #${a.run_id}）` : ""}
                      {a.message ? ` — ${a.message.slice(0, 110)}` : ""}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* 近 12 日覆盖度：一眼看出哪天只抓到一部分股票 */}
          {assets?.coverage?.days?.length ? (
            <CoverageStrip cov={assets.coverage} colors={colors} />
          ) : null}
        </div>
      )}

      {/* ===== 第 1 层：数据资产全貌（常驻，点击下钻） ===== */}
      <Card
        title="数据资产全貌"
        colors={colors}
        extra={<span style={{ fontSize: 11.5, color: colors.muted }}>
          全链路一览 · 点击任意层或资产组下钻 ↓
        </span>}
      >
        <MedallionTopology lin={lin} assets={assets} colors={colors} onPick={drillLayer} />
        <div style={{ marginTop: 14, borderTop: `1px solid ${colors.border}`, paddingTop: 12 }}>
          <div style={{ fontSize: 12.5, fontWeight: 600, marginBottom: 9 }}>
            按资产组查看（点击卡片 → 下方「资产明细」）
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(220px,1fr))", gap: 10 }}>
            {(assets?.groups || []).map((g) => {
              const active = g.key === selectedGroup && drill === "assets";
              const bad = g.bad || 0;
              const tone = bad > 0 ? colors.up : colors.down;
              return (
                <div
                  key={g.key}
                  onClick={() => drillGroup(g.key)}
                  style={{
                    padding: "11px 13px", borderRadius: 9, cursor: "pointer",
                    background: colors.tableStripe,
                    border: `1.5px solid ${active ? colors.accent : bad > 0 ? `${colors.up}66` : colors.border}`,
                    boxShadow: active ? `0 0 0 2px ${colors.accent}22` : "none",
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 7 }}>
                    <span style={{ width: 8, height: 8, borderRadius: 4, background: tone }} />
                    <b style={{ fontSize: 13 }}>{g.label}</b>
                    <span style={{ flex: 1 }} />
                    <Badge text={bad > 0 ? `${bad} 项异常` : "正常"} color={tone} soft />
                  </div>
                  <div style={{ fontSize: 11, color: colors.muted, marginTop: 5, lineHeight: 1.5 }}>{g.desc}</div>
                  <div style={{ display: "flex", gap: 12, marginTop: 8, fontSize: 11.5, color: colors.muted }}>
                    <span>{g.items.length} 个数据集</span>
                    <span className="num">{fmtRows(g.rows)} 行</span>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </Card>

      {/* ===== 下钻二级导航 ===== */}
      <div style={{
        display: "flex", gap: 4, marginTop: 16, marginBottom: 12,
        borderBottom: `1px solid ${colors.border}`, flexWrap: "wrap",
      }}>
        {NAV.map((n) => (
          <button
            key={n.key}
            onClick={() => setDrill(n.key)}
            title={n.hint}
            style={{
              padding: "8px 15px", fontSize: 13, cursor: "pointer",
              background: "none", border: "none",
              borderBottom: `2px solid ${drill === n.key ? colors.accent : "transparent"}`,
              color: drill === n.key ? colors.accent : colors.muted,
              fontWeight: drill === n.key ? 600 : 400,
              marginBottom: -1,
            }}
          >
            {n.label}
          </button>
        ))}
      </div>

      {/* ===== 第 2 层 A：资产明细（受所选组控制） ===== */}
      {drill === "assets" && curGroup && assets && (
        <Card
          title={`资产明细 · ${curGroup.label}`}
          colors={colors}
          extra={<span style={{ fontSize: 11.5, color: colors.muted }}>
            共 {curGroup.items.length} 个数据集 · 统计于 {assets.generated_at?.slice(11, 19)}
            {["元数据", "基金"].includes(curGroup.key) && " · 独立链路，不在 ETL 血缘图中"}
          </span>}
        >
          {/* 组切换 tab */}
          <div style={{ display: "flex", gap: 6, marginBottom: 12, flexWrap: "wrap" }}>
            {assets.groups.map((g) => (
              <button
                key={g.key}
                onClick={() => setSelectedGroup(g.key)}
                style={{
                  padding: "4px 11px", borderRadius: 6, fontSize: 12, cursor: "pointer",
                  border: `1px solid ${g.key === selectedGroup ? colors.accent : colors.border}`,
                  background: g.key === selectedGroup ? `${colors.accent}14` : "transparent",
                  color: g.key === selectedGroup ? colors.accent : colors.muted,
                }}
              >
                {g.label}{g.bad > 0 ? ` · ${g.bad}` : ""}
              </button>
            ))}
          </div>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12.5 }}>
            <thead>
              <tr style={{ color: colors.muted, fontSize: 11.5, textAlign: "left" }}>
                <th style={{ padding: "6px 12px", fontWeight: 500 }}>数据集</th>
                <th style={{ padding: "6px 8px", fontWeight: 500, textAlign: "right" }}>数据量</th>
                <th style={{ padding: "6px 8px", fontWeight: 500, textAlign: "right" }}>覆盖标的</th>
                <th style={{ padding: "6px 8px", fontWeight: 500 }}>时间范围</th>
                <th style={{ padding: "6px 12px", fontWeight: 500 }}>新鲜度</th>
              </tr>
            </thead>
            <tbody>
              {curGroup.items.map((it) => (
                <AssetRow key={it.key} it={it} colors={colors}
                  onRepair={(k) => startRepair([k])} onLineage={() => setDrill("lineage")} />
              ))}
            </tbody>
          </table>
        </Card>
      )}

      {/* ===== 第 2 层 B：数据血缘 ===== */}
      {drill === "lineage" && (
        <>
          <div style={{
            padding: "10px 14px", borderRadius: 9, marginBottom: 12,
            background: colors.tableStripe, border: `1px solid ${colors.border}`,
            fontSize: 12, color: colors.muted, lineHeight: 1.8,
          }}>
            <b style={{ color: colors.text }}>血缘怎么看：</b>
            默认「关系图」把 {lin.detail?.nodes.length || 0} 个节点按 源 → Bronze → Silver → ETL → Gold 分层连线，
            点节点高亮整条上下游；切「节点列表」看每张表和每个 parquet 文件的明细。
            源节点里带存量与运行状态，点资产名跳「资产明细」。配置 {lin.config_path}。
          </div>
          <LineageDetail lin={lin} assets={assets} colors={colors}
            onPickAsset={(key) => { setSelectedGroup(key); setDrill("assets"); }} />
        </>
      )}

      {/* ===== 第 2 层 D：数据模型 + 库表浏览 ===== */}
      {drill === "model" && <SchemaBrowser colors={colors} />}

      {/* ===== 第 2 层 C：执行与运行 ===== */}
      {drill === "ops" && (
        <>
          <Card title={`今日流水线（${lin.steps.length} 步 · ●成功 ○未跑 ✕失败）`} colors={colors} pad={0}>
            {lin.steps.map((s) => (
              <div
                key={s.name}
                style={{
                  display: "flex", alignItems: "center", gap: 12, padding: "7px 16px",
                  borderBottom: `1px solid ${colors.border}`,
                }}
              >
                <span className="num" style={{ width: 24, color: colors.muted, fontSize: 12 }}>{s.order}</span>
                <span style={{ width: 14, color: statusColor(s.status, colors), fontSize: 12 }}>
                  {s.status === "OK" ? "●" : s.status === "FAIL" ? "✕" : "○"}
                </span>
                <span style={{ width: 190, fontSize: 12.5, fontFamily: "ui-monospace,Menlo,monospace" }}>{s.name}</span>
                <span style={{ flex: 1, fontSize: 11.5, color: colors.muted }}>
                  {STEP_DESC[s.name] || "—"}
                </span>
                <span className="num" style={{ fontSize: 11.5, color: colors.muted, width: 78, textAlign: "right" }}>
                  {s.rows > 0 ? `+${s.rows.toLocaleString()} 行` : "无新增"}
                </span>
                <span className="num" style={{ fontSize: 11.5, color: colors.muted, width: 42, textAlign: "right" }}>
                  {s.duration_sec}s
                </span>
              </div>
            ))}
          </Card>

          <FundPipelineCard colors={colors} />

          <Card title="运行历史（最近 6 次）" colors={colors} style={{ marginTop: 14 }}>
            {lin.timeline.length === 0 && <div style={{ fontSize: 12, color: colors.muted }}>暂无运行记录</div>}
            {lin.timeline.map((r) => {
              const maxSec = Math.max(...r.steps.map((s) => s.duration_sec), 0.1);
              return (
                <div key={r.run_id} style={{ marginBottom: 12 }}>
                  <div style={{ display: "flex", gap: 10, alignItems: "center", marginBottom: 5, flexWrap: "wrap" }}>
                    <Badge text={r.status} color={statusColor(r.status, colors)} soft />
                    <span className="num" style={{ fontSize: 12.5, fontWeight: 600 }}>#{r.run_id}</span>
                    <span style={{ fontSize: 11.5, color: colors.muted }}>
                      {r.trigger} · {r.started_at?.slice(5, 16).replace("T", " ")} · 耗时 {r.total_sec}s
                    </span>
                    {r.error && <span style={{ fontSize: 11, color: colors.up }}>{r.error.slice(0, 90)}</span>}
                  </div>
                  <div style={{ display: "flex", gap: 3, alignItems: "flex-end", height: 26 }}>
                    {r.steps.map((s) => (
                      <div
                        key={s.name}
                        title={`${s.name} · ${s.duration_sec}s · ${s.rows}行`}
                        style={{
                          flex: 1, minWidth: 22, maxWidth: 90,
                          height: Math.max(5, (s.duration_sec / maxSec) * 26),
                          background: statusColor(s.status, colors),
                          opacity: s.status === "OK" ? 0.5 : 0.95, borderRadius: 3,
                        }}
                      />
                    ))}
                  </div>
                </div>
              );
            })}
          </Card>

          <Card
            title="健康检查规则（可配置）"
            colors={colors}
            style={{ marginTop: 14 }}
            extra={
              <button
                onClick={() => setRulesOpen(!rulesOpen)}
                style={{ fontSize: 12, color: colors.accent, background: "none", border: 0, cursor: "pointer" }}
              >
                {rulesOpen ? "收起" : "管理规则"}
              </button>
            }
          >
            {!rulesOpen ? (
              <div style={{ fontSize: 12.5, color: colors.muted }}>
                {rules.filter((r) => r.enabled).length} 条规则生效中 · 点击右上角管理（启停/改阈值/增删）
              </div>
            ) : (
              <div>
                <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
                  <thead>
                    <tr style={{ color: colors.muted, textAlign: "left" }}>
                      <th style={{ padding: "6px 8px", fontWeight: 500 }}>名称</th>
                      <th style={{ fontWeight: 500 }}>层</th>
                      <th style={{ fontWeight: 500 }}>指标</th>
                      <th style={{ fontWeight: 500 }}>条件</th>
                      <th style={{ fontWeight: 500 }}>上次值</th>
                      <th style={{ fontWeight: 500 }}>状态</th>
                      <th style={{ fontWeight: 500 }}>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rules.map((r) => (
                      <tr key={r.id} style={{ borderTop: `1px solid ${colors.border}` }}>
                        <td style={{ padding: "6px 8px" }} title={r.metric_doc}>{r.name}</td>
                        <td style={{ fontSize: 11.5, color: colors.muted }}>{r.layer}</td>
                        <td style={{ fontSize: 11.5 }}><code>{r.metric}</code></td>
                        <td className="num" style={{ fontSize: 12 }}>
                          {editing === r.id ? (
                            <input
                              value={editTh}
                              onChange={(e) => setEditTh(e.target.value)}
                              style={{
                                width: 70, padding: "2px 6px", border: `1px solid ${colors.border}`,
                                background: colors.card, color: colors.text,
                              }}
                            />
                          ) : (
                            <>{r.comparator} {r.threshold ?? "—"}</>
                          )}
                        </td>
                        <td className="num" style={{ fontSize: 11.5, color: colors.muted }}>{r.last_value ?? "—"}</td>
                        <td>
                          <span style={{ color: r.last_status === "ok" ? colors.down : colors.up }}>
                            {r.last_status === "ok" ? "✓" : r.last_status === "error" ? "✕" : "◐"}
                          </span>{" "}
                          {!r.enabled && <span style={{ fontSize: 11, color: colors.muted }}>(停用)</span>}
                        </td>
                        <td style={{ whiteSpace: "nowrap" }}>
                          {editing === r.id ? (
                            <>
                              <button
                                onClick={async () => {
                                  await api.healthRuleSave(r.id, { threshold: parseFloat(editTh) || 0 });
                                  setEditing(null);
                                  refresh();
                                }}
                                style={{ fontSize: 11.5, color: colors.down, background: "none", border: 0, cursor: "pointer" }}
                              >保存</button>
                              <button
                                onClick={() => setEditing(null)}
                                style={{ fontSize: 11.5, color: colors.muted, background: "none", border: 0, cursor: "pointer" }}
                              >取消</button>
                            </>
                          ) : (
                            <>
                              <button
                                onClick={() => { setEditing(r.id); setEditTh(String(r.threshold ?? 0)); }}
                                style={{ fontSize: 11.5, color: colors.accent, background: "none", border: 0, cursor: "pointer" }}
                              >改阈值</button>
                              <button
                                onClick={async () => { await api.healthRuleToggle(r.id, !r.enabled); refresh(); }}
                                style={{ fontSize: 11.5, color: colors.muted, background: "none", border: 0, cursor: "pointer" }}
                              >{r.enabled ? "停用" : "启用"}</button>
                              <button
                                onClick={async () => {
                                  if (window.confirm(`删除规则「${r.name}」？`)) {
                                    await api.healthRuleDelete(r.id);
                                    refresh();
                                  }
                                }}
                                style={{ fontSize: 11.5, color: colors.up, background: "none", border: 0, cursor: "pointer" }}
                              >删除</button>
                            </>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <div style={{ marginTop: 8, fontSize: 11.5, color: colors.muted }}>
                  新增规则示例：POST /api/v1/monitor/health/rules {"{ name, layer, metric: freshness, params: {table: 'kline_daily'}, comparator: '<=', threshold: 5 }"}
                </div>
              </div>
            )}
          </Card>
        </>
      )}
    </div>
  );
}

/* ============ 第 1 层：Medallion 全链路拓扑（点击层下钻） ============ */
function MedallionTopology({
  lin, assets, colors, onPick,
}: {
  lin: LineageReport; assets: AssetsReport | null; colors: ThemeColors;
  onPick: (target: "assets" | "lineage" | "ops", group?: string) => void;
}) {
  const c = colors;
  const bronzeFiles = Object.values(lin.layers.bronze).reduce((n, v) => n + v.files, 0);
  const bronzeMb = Object.values(lin.layers.bronze).reduce((n, v) => n + v.size_mb, 0);
  const silverN = Object.keys(lin.layers.silver.files).length;
  const g = lin.layers.gold;
  const goldTables = Object.values(g.tables).reduce((n, v) => n + (typeof v === "number" ? v : 0), 0);

  const LAYERS: {
    id: string; title: string; sub: string; badge: string;
    tone: string; target: "assets" | "lineage" | "ops"; group?: string;
  }[] = [
    { id: "src", title: "数据源", sub: `${lin.sources.filter((s) => s.enabled).length}/${lin.sources.length} 个启用`,
      badge: "源头", tone: c.accent, target: "lineage" },
    { id: "bronze", title: "Bronze 原始层", sub: `${bronzeFiles} 文件 · ${bronzeMb.toFixed(1)} MB`,
      badge: "O", tone: c.muted, target: "lineage" },
    { id: "silver", title: "Silver 清洗层", sub: `${silverN} 文件 · 质检${lin.layers.silver.quality ? "已出" : "无"}`,
      badge: "◐", tone: c.muted, target: "lineage" },
    { id: "gold", title: "Gold 资产层", sub: `${fmtRows(goldTables)} 行 · K线至 ${fmtDate(g.latest.kline)}`,
      badge: "★", tone: c.down, target: "assets", group: "行情" },
    { id: "app", title: "应用层", sub: `因子 ${fmtRows(g.tables.factor_daily ?? 0)} · 回测/选股/信号`,
      badge: "→", tone: c.down, target: "ops" },
  ];

  return (
    <div style={{ overflowX: "auto" }}>
      <div style={{ display: "flex", alignItems: "stretch", gap: 0, minWidth: 900 }}>
        {LAYERS.map((ly, i) => (
          <div key={ly.id} style={{ display: "flex", alignItems: "center", flex: 1 }}>
            <div
              onClick={() => onPick(ly.target, ly.group)}
              style={{
                flex: 1, padding: "13px 12px", borderRadius: 9, cursor: "pointer",
                background: c.card, border: `1.5px solid ${ly.tone}55`,
                borderTop: `3px solid ${ly.tone}`,
                transition: "transform .12s",
              }}
              title={`点击查看 → ${ly.target === "assets" ? "资产明细" : ly.target === "lineage" ? "数据血缘" : "执行与运行"}`}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <span style={{ fontSize: 11, color: ly.tone, fontWeight: 700 }}>{ly.badge}</span>
                <b style={{ fontSize: 12.5 }}>{ly.title}</b>
              </div>
              <div style={{ fontSize: 11, color: c.muted, marginTop: 6, lineHeight: 1.5 }}>{ly.sub}</div>
            </div>
            {i < LAYERS.length - 1 && (
              <span style={{ color: c.muted, fontSize: 17, padding: "0 5px", flexShrink: 0 }}>→</span>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

/* ============ 基金数据管道（独立库，按披露日历调度） ============ */
function FundPipelineCard({ colors }: { colors: ThemeColors }) {
  const [st, setSt] = useState<FundPipelineStatus | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [openKey, setOpenKey] = useState<string | null>(null);
  const [detail, setDetail] = useState<Record<string, string>>({});

  const load = useCallback(() => {
    api.fundPipeline().then(setSt).catch(() => {});
  }, []);

  // 有环节在跑时 5s 一刷，闲着 20s 一刷（避免无意义轮询）。
  // 依赖用布尔量而不是 stages 数组：数组每次刷新都是新引用，
  // 会让 effect 每轮重建定时器，等于永远刷不到稳态。
  const anyRunning = !!st?.stages?.some((s) => s.running || s.today_status === "running");
  useEffect(() => {
    load();
    const t = setInterval(load, anyRunning ? 5000 : 20000);
    return () => clearInterval(t);
  }, [load, anyRunning]);

  const run = async (key: string) => {
    setBusy(key);
    try {
      const r = await api.fundPipelineRun(key, true);
      if (!r.ok) window.alert(r.error || "启动失败");
      else if (r.skipped) window.alert("该环节今天已成功，已跳过");
      setTimeout(load, 800);
    } catch (e) {
      window.alert("触发失败：" + (e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const showDetail = async (key: string) => {
    if (openKey === key) { setOpenKey(null); return; }
    setOpenKey(key);
    if (detail[key] !== undefined) return;
    try {
      const d = await api.fundPipelineDetail(key);
      setDetail((p) => ({ ...p, [key]: d.ok ? (d.detail || "（无输出）") : (d.error || "无记录") }));
    } catch {
      setDetail((p) => ({ ...p, [key]: "读取失败" }));
    }
  };

  // 应急：清掉卡住的 running 记录。本进程内真有活线程时后端会拒绝，不会跑重。
  const reset = async (key: string) => {
    if (!window.confirm("确认重置？仅在进度卡住（容器重启等）时使用。")) return;
    setBusy(key);
    try {
      const r = await api.fundPipelineReset(key);
      window.alert(r.ok ? (r.message || "已重置") : (r.error || "重置失败"));
      setTimeout(load, 500);
    } catch (e) {
      window.alert("重置失败：" + (e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  // 应急：今天没成功的环节按依赖顺序补跑
  const runAll = async () => {
    setBusy("__all__");
    try {
      const r = await api.fundPipelineRunAll();
      const n = r.started?.length || 0;
      window.alert(r.ok ? `已排队 ${n} 个环节${n ? "：" + r.started!.join("、") : "（今天都已完成）"}`
                        : (r.error || "补跑失败"));
      setTimeout(load, 800);
    } catch (e) {
      window.alert("补跑失败：" + (e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  // 应急：暂停/恢复自动巡检
  const togglePause = async () => {
    const next = !st?.paused;
    if (next && !window.confirm("暂停后调度器不再自动触发任何环节（手动「运行」仍可用）。确认暂停？")) return;
    setBusy("__pause__");
    try {
      const r = await api.fundPipelinePause(next);
      if (!r.ok) window.alert(r.error || "操作失败");
      setTimeout(load, 400);
    } catch (e) {
      window.alert("操作失败：" + (e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  if (!st) return null;
  const stages = st.stages || [];
  const nBad = stages.filter((s) => s.today_status === "fail" || s.today_status === "running").length;
  const nOk = stages.filter((s) => s.today_status === "ok").length;
  const data = st.data || {};
  const fmt = (k: string) => data[k]?.latest || "—";
  const navLatest = fmt("fund_nav_daily");
  const holdLatest = fmt("fund_hold_coverage");
  const penLatest = fmt("fund_industry_exposure");
  const fofLatest = fmt("fund_fof_holdings");
  const regLatest = fmt("fund_industry_regression");

  return (
    <Card title="⑤ 基金数据管道（独立库 · 按披露日历调度）" colors={colors} style={{ marginTop: 14 }} pad={0}>
      <div style={{ padding: "10px 14px", borderBottom: `1px solid ${colors.border}`,
                    display: "flex", flexWrap: "wrap", gap: 14, alignItems: "center", fontSize: 12 }}>
        <Badge text={st.enabled ? "调度已启用" : "调度未启用"}
               color={st.enabled ? colors.down : colors.muted} soft />
        {st.paused && <Badge text="已暂停自动触发" color={colors.up} soft />}
        <span style={{ color: colors.muted }}>
          披露窗口：<b style={{ color: st.in_disclosure_window ? colors.accent : colors.muted }}>
            {st.in_disclosure_window ? "进行中" : "未到"}</b>
          {" · "}今日{st.is_trading_day ? "交易日" : "非交易日"}
          {" · "}成功 <b style={{ color: colors.down }}>{nOk}</b>/{stages.length}
          {nBad > 0 && <> · <b style={{ color: colors.up }}>异常 {nBad}</b></>}
        </span>
        <span style={{ color: colors.muted }}>净值 <b>{navLatest}</b></span>
        <span style={{ color: colors.muted }}>持仓 <b>{holdLatest}</b></span>
        <span style={{ color: colors.muted }}>穿透 <b>{penLatest}</b></span>
        <span style={{ color: colors.muted }}>FOF <b>{fofLatest}</b></span>
        <span style={{ color: colors.muted }}>回归 <b>{regLatest}</b></span>
        <button
          onClick={runAll} disabled={busy === "__all__" || anyRunning}
          title="把今天还没成功的环节按依赖顺序补跑"
          style={{ padding: "2px 8px", fontSize: 11,
                   cursor: anyRunning ? "default" : "pointer",
                   background: "transparent",
                   color: anyRunning ? colors.muted : colors.accent,
                   border: `1px solid ${anyRunning ? colors.border : colors.accent}`, borderRadius: 4 }}
        >{busy === "__all__" ? "…" : "补跑未完成"}</button>
        <button
          onClick={togglePause} disabled={busy === "__pause__"}
          title={st.paused ? "恢复自动巡检" : "手工补数/排障时暂停自动触发，避免抢库锁"}
          style={{ padding: "2px 8px", fontSize: 11, cursor: "pointer",
                   background: "transparent",
                   color: st.paused ? colors.up : colors.muted,
                   border: `1px solid ${st.paused ? colors.up : colors.border}`, borderRadius: 4 }}
        >{busy === "__pause__" ? "…" : st.paused ? "恢复调度" : "暂停调度"}</button>
        <span style={{ marginLeft: "auto", color: colors.muted, fontSize: 11 }}>
          巡检 {st.last_tick ? st.last_tick.slice(11, 19) : "—"}
        </span>
      </div>

      <div style={{ overflowX: "auto" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
          <thead>
            <tr style={{ color: colors.muted, textAlign: "left" }}>
              <th style={{ padding: "7px 10px", fontWeight: 500 }}>环节</th>
              <th style={{ padding: "7px 10px", fontWeight: 500 }}>时点</th>
              <th style={{ padding: "7px 10px", fontWeight: 500 }}>今日</th>
              <th style={{ padding: "7px 10px", fontWeight: 500 }}>最近成功</th>
              <th style={{ padding: "7px 10px", fontWeight: 500 }}>耗时</th>
              <th style={{ padding: "7px 10px", fontWeight: 500 }}>累计</th>
              <th style={{ padding: "7px 10px", fontWeight: 500, textAlign: "right" }}>操作</th>
            </tr>
          </thead>
          <tbody>
            {stages.map((s) => {
              const running = s.running || s.today_status === "running";
              const stt = running ? "RUNNING" : (s.today_status || "");
              // 僵尸判定：库里写着 running，但服务进程内已没有该环节的线程
              // （容器重启/进程被杀）。这是确定性信号，不必等时长阈值。
              // 次要信号：跑得比该环节自身 timeout 还久，也一定是卡住。
              const elapsedMin = running && s.today_started
                ? (Date.now() - new Date(s.today_started).getTime()) / 60000 : 0;
              const zombie = running && (!s.running || elapsedMin * 60 > s.timeout);
              return (
                <Fragment key={s.key}>
                  <tr style={{ borderTop: `1px solid ${colors.border}` }}>
                    <td style={{ padding: "7px 10px" }}>
                      <b>{s.label}</b>
                      <div style={{ color: colors.muted, fontSize: 11, marginTop: 2, maxWidth: 420 }}>
                        {s.desc}
                      </div>
                    </td>
                    <td style={{ padding: "7px 10px", color: colors.muted }}>{s.run_at}</td>
                    <td style={{ padding: "7px 10px" }}>
                      <Badge text={stt === "ok" ? "成功" : stt === "fail" ? "失败"
                                   : stt === "RUNNING" ? "运行中" : "未跑"}
                             color={statusColor(stt, colors)} soft />
                      {s.today_error && (
                        <div style={{ color: colors.up, fontSize: 11, marginTop: 2 }}>{s.today_error}</div>
                      )}
                      {!!s.today_attempts && s.today_attempts > 1 && (
                        <div style={{ color: colors.muted, fontSize: 11, marginTop: 2 }}>
                          已重试 {s.today_attempts - 1} 次
                        </div>
                      )}
                    </td>
                    <td style={{ padding: "7px 10px", color: colors.muted }}>
                      {s.last_ok_at ? s.last_ok_at.replace("T", " ").slice(0, 16) : "—"}
                    </td>
                    <td style={{ padding: "7px 10px", color: colors.muted }}>
                      {s.today_duration != null ? `${Math.round(s.today_duration)}s` : "—"}
                    </td>
                    <td style={{ padding: "7px 10px", color: colors.muted }}>
                      {s.runs_total} 次{s.fails_total ? ` / 失败 ${s.fails_total}` : ""}
                    </td>
                    <td style={{ padding: "7px 10px", textAlign: "right", whiteSpace: "nowrap" }}>
                      <button
                        onClick={() => run(s.key)} disabled={running || busy === s.key}
                        style={{ marginRight: 6, padding: "2px 8px", fontSize: 11, cursor: running ? "default" : "pointer",
                                 background: "transparent", color: running ? colors.muted : colors.accent,
                                 border: `1px solid ${running ? colors.border : colors.accent}`, borderRadius: 4 }}
                      >{busy === s.key ? "…" : "运行"}</button>
                      {zombie && (
                        <button
                          onClick={() => reset(s.key)} disabled={busy === s.key}
                          title={`记录为运行中但进程已不存在（已 ${Math.round(elapsedMin)} 分钟）。调度器会在 4 分钟内自动接管重跑；急用可点此立即作废`}
                          style={{ marginRight: 6, padding: "2px 8px", fontSize: 11, cursor: "pointer",
                                   background: "transparent", color: colors.up,
                                   border: `1px solid ${colors.up}`, borderRadius: 4 }}
                        >重置</button>
                      )}
                      <button
                        onClick={() => showDetail(s.key)}
                        style={{ padding: "2px 8px", fontSize: 11, cursor: "pointer",
                                 background: "transparent", color: colors.muted,
                                 border: `1px solid ${colors.border}`, borderRadius: 4 }}
                      >{openKey === s.key ? "收起" : "输出"}</button>
                    </td>
                  </tr>
                  {openKey === s.key && (
                    <tr>
                      <td colSpan={7} style={{ padding: "0 10px 10px" }}>
                        <pre style={{ margin: 0, padding: 10, maxHeight: 220, overflow: "auto",
                                      background: colors.bg, border: `1px solid ${colors.border}`,
                                      borderRadius: 6, fontSize: 11, lineHeight: 1.5,
                                      color: colors.text, whiteSpace: "pre-wrap" }}>
                          {detail[s.key] ?? "读取中…"}
                        </pre>
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

/* ============ 近 12 日覆盖度条 ============ */
function CoverageStrip({ cov, colors }: { cov: CoverageBlock; colors: ThemeColors }) {
  const max = Math.max(cov.median, ...cov.days.map((d) => d.symbols), 1);
  return (
    <div style={{ marginTop: 10, paddingTop: 10, borderTop: `1px dashed ${colors.border}` }}>
      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 5 }}>
        <span style={{ fontSize: 11.5, color: colors.muted }}>
          近 {cov.days.length} 个交易日，个股日K 每天入库的标的数量
        </span>
        <span style={{ flex: 1 }} />
        <span style={{ fontSize: 11, color: colors.muted }}>峰值 {cov.peak ?? cov.median}</span>
        {cov.pending_date && (
          <span style={{ fontSize: 11.5, color: colors.muted }}>
            {cov.pending_date.slice(5)} 盘中，16:00 后发布
          </span>
        )}
        {cov.partial_count > 0 && (
          <span style={{ fontSize: 11.5, color: colors.up, fontWeight: 600 }}>
            {cov.partial_count} 天残缺（抓取不完整）
          </span>
        )}
      </div>
      <div style={{ display: "flex", gap: 3, alignItems: "flex-end", height: 46 }}>
        {cov.days.map((d) => {
          const h = Math.max(3, (d.symbols / max) * 34);
          // 待发布的当天用灰色虚框：既显示「已有少量数据」，又不误报为断供
          const tone = d.pending ? colors.muted : d.partial ? colors.up : colors.down;
          return (
            <div key={d.date} style={{ flex: 1, minWidth: 18, textAlign: "center" }}
              title={d.pending
                ? `${d.date}：当日数据尚未发布（16:00 后可拉）`
                : `${d.date}：${d.symbols} 只${d.partial ? "（残缺）" : ""}`}>
              <div style={{ fontSize: 9.5, color: colors.muted, marginBottom: 2 }} className="num">
                {d.symbols}
              </div>
              <div style={{
                height: h, background: tone, opacity: d.partial ? 0.95 : d.pending ? 0.2 : 0.55,
                borderRadius: 3,
                border: d.partial ? `1px solid ${colors.up}`
                  : d.pending ? `1px dashed ${colors.muted}` : "none",
              }} />
              <div style={{
                fontSize: 9, marginTop: 2,
                color: d.partial ? colors.up : d.pending ? colors.muted : colors.muted,
              }}>
                {d.date.slice(5).replace("-", "/")}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

/* ============ 资产清单单行 ============ */
function AssetRow({ it, colors, onRepair, onLineage }: {
  it: AssetItem; colors: ThemeColors; onRepair?: (key: string) => void; onLineage?: () => void;
}) {
  const tone = statusColor(it.status, colors);
  const meta = STATUS_META[it.status] || STATUS_META.warn;
  // 新鲜度条：以 max_lag*3 为满格基准
  const cap = Math.max(1, it.max_lag * 3 || 1);
  const ratio = it.lag_trading_days === null ? 0 : Math.min(1, it.lag_trading_days / cap);
  return (
    <tr style={{ borderTop: `1px solid ${colors.border}` }}>
      <td style={{ padding: "7px 12px" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <span style={{ width: 7, height: 7, borderRadius: 4, background: tone, display: "inline-block" }} />
          <b style={{ fontSize: 12.5 }}>{it.label}</b>
        </div>
        <div style={{ fontSize: 10.5, color: colors.muted, marginTop: 2, paddingLeft: 13 }}>{it.note}</div>
        <div style={{ fontSize: 10, marginTop: 3, paddingLeft: 13, color: colors.muted }}>
          {it.group === "基金" ? "基金独立库" : it.group === "元数据" ? "元数据链路" : "ETL 主链"}
          {onLineage && <>
            {" · "}
            <span onClick={onLineage} title="切换到数据血缘视图"
              style={{ color: colors.accent, cursor: "pointer" }}>看血缘</span>
          </>}
        </div>
      </td>
      <td className="num" style={{ padding: "7px 8px", textAlign: "right", fontSize: 12.5 }}>
        {fmtRows(it.rows)}
        <div style={{ fontSize: 10, color: colors.muted }}>
          {it.key === "__bronze_text__" || it.key === "__silver__" ? "文件" : "行"}
        </div>
      </td>
      <td className="num" style={{ padding: "7px 8px", textAlign: "right", fontSize: 12.5 }}>
        {it.symbols != null ? it.symbols.toLocaleString() : "—"}
        <div style={{ fontSize: 10, color: colors.muted }}>
          {it.symbols != null ? (it.key === "factor_registry" ? "登记" : "标的") : ""}
        </div>
      </td>
      <td style={{ padding: "7px 8px", fontSize: 11.5, color: colors.muted, whiteSpace: "nowrap" }}>
        {it.start ? `${fmtDate(it.start)} →` : "—"}
        <div className="num" style={{ fontSize: 12, color: tone }}>{fmtDate(it.latest)}</div>
      </td>
      <td style={{ padding: "7px 12px", minWidth: 168 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 7 }}>
          <div style={{ flex: 1, height: 6, background: colors.tableStripe, borderRadius: 3, overflow: "hidden" }}>
            <div style={{ width: `${ratio * 100}%`, height: "100%", background: tone }} />
          </div>
          <span style={{ fontSize: 11.5, color: tone, whiteSpace: "nowrap" }}>
            {it.status === "empty" ? meta.short : it.lag_trading_days === null ? meta.short : `滞后 ${it.lag_trading_days} 日`}
          </span>
        </div>
        <div style={{ fontSize: 10, color: colors.muted, marginTop: 2 }} title={meta.text}>
          {it.lag_calendar_days !== null ? `自然日 ${it.lag_calendar_days} 天 · ` : ""}
          {meta.text}
        </div>
        {it.status !== "ok" && onRepair && (
          <button
            onClick={() => onRepair(it.key)}
            style={{
              marginTop: 5, padding: "2px 9px", fontSize: 11, borderRadius: 5,
              border: `1px solid ${colors.accent}`, background: "transparent",
              color: colors.accent, cursor: "pointer",
            }}
            title="只重跑该数据集对应的管道步骤"
          >
            修复
          </button>
        )}
      </td>
    </tr>
  );
}

/* ============ 健康分环 ============ */
function ScoreRing({ score, status, colors }: { score: number; status: string; colors: ThemeColors }) {
  const tone = status === "healthy" ? colors.down : status === "warn" ? colors.accent : colors.up;
  const R = 34, C = 2 * Math.PI * R;
  return (
    <div style={{ position: "relative", width: 88, height: 88, flexShrink: 0 }}>
      <svg width={88} height={88} style={{ transform: "rotate(-90deg)" }}>
        <circle cx={44} cy={44} r={R} fill="none" stroke={colors.tableStripe} strokeWidth={8} />
        <circle
          cx={44} cy={44} r={R} fill="none" stroke={tone} strokeWidth={8} strokeLinecap="round"
          strokeDasharray={`${(C * Math.min(100, score)) / 100} ${C}`}
        />
      </svg>
      <div style={{
        position: "absolute", inset: 0, display: "flex", flexDirection: "column",
        alignItems: "center", justifyContent: "center",
      }}>
        <b className="num" style={{ fontSize: 21, color: tone }}>{score}</b>
        <span style={{ fontSize: 10, color: colors.muted }}>健康分</span>
      </div>
    </div>
  );
}

