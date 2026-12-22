import { useMemo } from "react";
import type { JobItem, JobsReport } from "../api/client";
import type { ThemeColors } from "../theme";

/** 业务工作流定义 —— 全貌 / 下钻两视图共用，避免两处漂移。 */
export const WORKFLOWS: { id: string; name: string; desc: string; ids?: string[]; group?: string }[] = [
  { id: "data", name: "数据主链", desc: "行情因子 → 估值财报 → 策略验证 → 热备",
    ids: ["etl_daily", "valuation", "financials", "membership", "strategy_verify", "db_backup"] },
  { id: "research", name: "研究编排", desc: "17:30 八步流水线（内部顺序执行）", ids: ["orchestrator"] },
  { id: "news", name: "资讯与日报", desc: "四路采集 → 热点简报 → 投研日报",
    ids: ["news_feed", "foreign_news", "quote_snapshot", "wechat_collect", "hot_brief", "brief_digest"] },
  { id: "market", name: "行情与 ETF", desc: "盘中采样 → 日级更新 → 份额 + NSI 信号",
    ids: ["etf_sample", "etf_daily", "etf_share", "nsi_signal"] },
  { id: "fund", name: "基金链路", desc: "13 个采集/派生阶段，调度器自带 depends", group: "基金链路" },
  { id: "strategy", name: "策略研究", desc: "GP 因子挖矿 + 周度复盘", ids: ["auto_mining", "auto_review"] },
  { id: "guard", name: "系统守护", desc: "看门狗六层体检 + 交易日补跑", ids: ["watchdog"] },
];

export const STATUS_RANK: Record<string, number> = {
  FAIL: 5, RUNNING: 4, WARN: 3, OK: 2, IDLE: 1, DISABLED: 0,
};

const STATUS_COLOR: Record<string, (c: ThemeColors) => string> = {
  OK: (c) => c.down, RUNNING: (c) => c.accent, WARN: (c) => "#BA7517",
  FAIL: (c) => c.up, IDLE: (c) => c.muted, DISABLED: (c) => c.muted,
};

export interface WorkflowView {
  id: string; name: string; desc: string;
  jobs: JobItem[]; status: string; last: string | null;
  window: string;
}

/** 从调度文案里抽所有 HH:MM；「每 10 分钟」「交易日盘中」这类留给右侧条件区。 */
function clocks(schedule: string): number[] {
  const out: number[] = [];
  const re = /(\d{1,2}):(\d{2})/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(schedule || ""))) {
    const h = Number(m[1]);
    const mi = Number(m[2]);
    if (h <= 24 && mi < 60) out.push(h * 60 + mi);
  }
  return [...new Set(out)].sort((a, b) => a - b);
}

function hhmm(min: number): string {
  return `${String(Math.floor(min / 60)).padStart(2, "0")}:${String(min % 60).padStart(2, "0")}`;
}

function windowOf(jobs: JobItem[]): string {
  const mins = jobs.flatMap((j) => clocks(j.schedule));
  if (!mins.length) return "按条件触发";
  return `${hhmm(Math.min(...mins))}–${hhmm(Math.max(...mins))}`;
}

export function buildWorkflows(jobs: JobItem[]): WorkflowView[] {
  const byId = new Map(jobs.map((j) => [j.id, j]));
  return WORKFLOWS.map((w) => {
    const js = w.group
      ? jobs.filter((j) => j.group === w.group)
      : (w.ids || []).map((id) => byId.get(id)).filter((j): j is JobItem => !!j);
    const status = js.reduce((worst, j) =>
      (STATUS_RANK[j.status] || 0) > (STATUS_RANK[worst] || 0) ? j.status : worst, "OK");
    const last = js.map((j) => j.last_run).filter(Boolean).sort().pop() || null;
    return { ...w, jobs: js, status, last, window: windowOf(js) };
  }).filter((w) => w.jobs.length > 0);
}

const TICKS = [0, 3, 6, 9, 12, 15, 18, 21, 24];

/**
 * 全局任务流全貌：上=工作流串联（真实跨工作流依赖），下=24h 泳道时间轴。
 * 时间轴让「一天里什么时间谁在跑」一眼可见；工作流卡可下钻到单链路 DAG。
 */
export function JobOverview({
  report, workflows, colors, selectedJob, onPickWorkflow, onPickJob,
}: {
  report: JobsReport;
  workflows: WorkflowView[];
  colors: ThemeColors;
  selectedJob: string | null;
  onPickWorkflow: (id: string) => void;
  onPickJob: (id: string) => void;
}) {
  const owner = useMemo(() => {
    const m = new Map<string, string>();
    workflows.forEach((w) => w.jobs.forEach((j) => m.set(j.id, w.id)));
    return m;
  }, [workflows]);

  const cross = useMemo(() => {
    const seen = new Map<string, { from: string; to: string; kinds: Set<string>; n: number }>();
    for (const e of report.edges || []) {
      const a = owner.get(e.from);
      const b = owner.get(e.to);
      if (!a || !b || a === b) continue;
      const k = `${a}>${b}`;
      const rec = seen.get(k) || { from: a, to: b, kinds: new Set<string>(), n: 0 };
      rec.kinds.add(e.kind);
      rec.n += 1;
      seen.set(k, rec);
    }
    return [...seen.values()];
  }, [report.edges, owner]);

  const totalTimed = workflows.reduce((n, w) => n + w.jobs.filter((j) => clocks(j.schedule).length).length, 0);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      {/* 1. 工作流串联 */}
      <div>
        <div style={{ fontSize: 11.5, color: colors.muted, marginBottom: 8 }}>
          工作流串联 · 卡片下方连线是<b style={{ color: colors.text }}>真实的跨工作流依赖</b>
          （实线=全部依赖，虚线=任一依赖）。没有连线的链路靠时点错峰串行，重跑下游请用「带上游重跑」。
        </div>
        <div style={{ overflowX: "auto" }}>
          <div style={{ display: "grid", gridTemplateColumns: `repeat(${workflows.length}, minmax(158px, 1fr))`,
            gap: 8, minWidth: workflows.length * 166 }}>
            {workflows.map((w) => {
              const col = STATUS_COLOR[w.status]?.(colors) || colors.muted;
              const blocked = w.jobs.filter((j) => j.deps && !j.deps.ready).length;
              const up = cross.filter((e) => e.to === w.id).length;
              const down = cross.filter((e) => e.from === w.id).length;
              return (
                <div key={w.id} onClick={() => onPickWorkflow(w.id)} style={{
                  padding: "10px 11px", borderRadius: 9, cursor: "pointer",
                  background: colors.card, border: `1px solid ${colors.border}`,
                  borderTop: `3px solid ${col}`,
                }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    <span style={{ width: 7, height: 7, borderRadius: "50%", background: col }} />
                    <b style={{ fontSize: 12.5, color: colors.text }}>{w.name}</b>
                    <span style={{ fontSize: 10, color: colors.muted, marginLeft: "auto" }}>{w.jobs.length} 项</span>
                  </div>
                  <div style={{ fontSize: 15, fontWeight: 650, color: colors.text, margin: "7px 0 3px",
                    fontFamily: "ui-monospace,Menlo,monospace" }}>{w.window}</div>
                  <div style={{ fontSize: 10.5, color: colors.muted, lineHeight: 1.5, minHeight: 30 }}>{w.desc}</div>
                  <div style={{ fontSize: 10, color: colors.muted, marginTop: 6 }}>
                    {w.status === "OK" ? "正常" : w.status === "FAIL" ? "有失败" : w.status === "WARN" ? "有滞后" : w.status}
                    {blocked ? ` · ${blocked} 项受阻` : ""}
                    {(up || down) ? ` · 依赖 ${up} 入 ${down} 出` : ""}
                  </div>
                </div>
              );
            })}
          </div>
          {cross.length > 0 && (
            <svg viewBox={`0 0 ${workflows.length * 100} 34`} preserveAspectRatio="none"
              style={{ width: "100%", height: 34, display: "block" }}>
              <defs>
                <marker id="jo-arrow" viewBox="0 0 10 10" refX="9" refY="5"
                  markerWidth="5" markerHeight="5" orient="auto-start-reverse">
                  <path d="M1 1L9 5L1 9" fill="none" stroke="context-stroke" strokeWidth="1.6" />
                </marker>
              </defs>
              {cross.map((e, i) => {
                const a = workflows.findIndex((w) => w.id === e.from);
                const b = workflows.findIndex((w) => w.id === e.to);
                if (a < 0 || b < 0) return null;
                const x1 = (a + 0.5) * 100;
                const x2 = (b + 0.5) * 100;
                const mid = (x1 + x2) / 2;
                return (
                  <path key={i} d={`M${x1} 2 C${x1} 26 ${x2} 26 ${x2} 32`}
                    fill="none" stroke={colors.muted} strokeWidth={1.2}
                    strokeDasharray={[...e.kinds].includes("any") && ![...e.kinds].includes("all") ? "4 3" : undefined}
                    strokeOpacity={0.9} markerEnd="url(#jo-arrow)" />
                );
              })}
            </svg>
          )}
        </div>
      </div>

      {/* 2. 24h 泳道时间轴 */}
      <div>
        <div style={{ fontSize: 11.5, color: colors.muted, marginBottom: 8 }}>
          全天时间轴 · {totalTimed} 个任务有明确时点；右侧「按条件 / 周期」放的是
          「每 10 分钟」「交易日盘中」这类不落在固定时刻的任务。点任务看下钻详情。
        </div>
        <div style={{ border: `1px solid ${colors.border}`, borderRadius: 9, overflowX: "auto" }}>
          <div style={{ minWidth: 1020 }}>
            {/* 刻度 */}
            <div style={{ display: "grid", gridTemplateColumns: "112px 1fr 208px",
              background: colors.tableStripe, borderBottom: `1px solid ${colors.border}` }}>
              <div style={{ padding: "6px 9px", fontSize: 10.5, color: colors.muted }}>工作流</div>
              <div style={{ position: "relative", height: 26 }}>
                {TICKS.map((t) => (
                  <span key={t} style={{ position: "absolute", left: `${(t / 24) * 100}%`,
                    transform: t === 24 ? "translateX(-100%)" : t === 0 ? "none" : "translateX(-50%)",
                    top: 6, fontSize: 9.5, color: colors.muted,
                    fontFamily: "ui-monospace,Menlo,monospace" }}>{String(t).padStart(2, "0")}</span>
                ))}
              </div>
              <div style={{ padding: "6px 9px", fontSize: 10.5, color: colors.muted,
                borderLeft: `1px dashed ${colors.border}` }}>按条件 / 周期</div>
            </div>

            {workflows.map((w) => {
              const timed = w.jobs.filter((j) => clocks(j.schedule).length > 0);
              const conditional = w.jobs.filter((j) => !clocks(j.schedule).length);
              return (
                <div key={w.id} style={{ display: "grid", gridTemplateColumns: "112px 1fr 208px",
                  borderBottom: `1px solid ${colors.border}` }}>
                  <div onClick={() => onPickWorkflow(w.id)} style={{
                    padding: "8px 9px", cursor: "pointer",
                    fontSize: 11, color: colors.text, fontWeight: 550,
                  }} title={w.desc}>{w.name}</div>
                  <div style={{ position: "relative", height: 62,
                    backgroundImage: `repeating-linear-gradient(to right, transparent 0, transparent calc(${100 / 8}% - 1px), ${colors.border} calc(${100 / 8}% - 1px), ${colors.border} ${100 / 8}%)` }}>
                    {timed.slice().sort((a, b) => Math.min(...clocks(a.schedule)) - Math.min(...clocks(b.schedule)))
                      .flatMap((j, ji) => clocks(j.schedule).map((min, ti) => {
                        const pct = Math.max(1, Math.min(99, (min / 1440) * 100));
                        const col = STATUS_COLOR[j.status]?.(colors) || colors.muted;
                        const isPicked = selectedJob === j.id;
                        return (
                          <button key={`${j.id}-${ti}`} onClick={() => onPickJob(j.id)}
                            title={`${j.name} · ${j.schedule} · ${j.status}`}
                            style={{
                              position: "absolute", left: `${pct}%`, top: 2 + ((ji + ti) % 4) * 15,
                              transform: "translateX(-50%)", zIndex: isPicked ? 6 : 2,
                              padding: "1px 5px", borderRadius: 5, whiteSpace: "nowrap",
                              fontSize: 9, lineHeight: 1.35, cursor: "pointer",
                              color: isPicked ? colors.card : colors.text,
                              background: isPicked ? colors.accent : colors.card,
                              border: `1px solid ${col}`,
                              boxShadow: `inset 3px 0 0 ${col}`,
                            }}>
                            {j.name.length > 5 ? j.name.slice(0, 4) + "…" : j.name}
                          </button>
                        );
                      }))}
                  </div>
                  <div style={{ padding: "5px 7px", borderLeft: `1px dashed ${colors.border}`,
                    display: "flex", flexWrap: "wrap", gap: 4, alignContent: "flex-start" }}>
                    {conditional.map((j) => (
                      <button key={j.id} onClick={() => onPickJob(j.id)}
                        title={`${j.name} · ${j.schedule} · ${j.status}`}
                        style={{
                          padding: "2px 6px", borderRadius: 5, cursor: "pointer",
                          fontSize: 9.5, color: colors.text, background: colors.card,
                          border: `1px solid ${STATUS_COLOR[j.status]?.(colors) || colors.border}`,
                        }}>{j.name}</button>
                    ))}
                    {!conditional.length && <span style={{ fontSize: 10, color: colors.muted }}>—</span>}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>

      <div style={{ fontSize: 10.5, color: colors.muted, lineHeight: 1.7 }}>
        ℹ 全貌只回答「谁在什么时候跑、谁依赖谁」。健康详情看运行矩阵，单链路依赖看下钻工作流，
        逐条依赖校验与重跑看任务列表。当前共 {workflows.length} 条工作流 / {report.jobs.length} 个任务 /
        {(report.edges || []).length} 条任务依赖（其中 {cross.length} 条跨工作流）。
      </div>
    </div>
  );
}
