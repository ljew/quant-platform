import { useMemo, useState } from "react";
import type { JobItem, JobsReport } from "../api/client";
import type { ThemeColors } from "../theme";

const GROUP_TONE: Record<string, string> = {
  数据管道: "#1D9E75",
  资讯采集: "#7F77DD",
  "行情与资金": "#378ADD",
  基金链路: "#BA7517",
  策略研究: "#D85A30",
  系统守护: "#9AA0A6",
};

const STATUS_LABEL: Record<string, string> = {
  OK: "正常", RUNNING: "运行中", WARN: "滞后", FAIL: "失败", IDLE: "未运行", DISABLED: "停用",
};
const STATUS_COLOR: Record<string, (c: ThemeColors) => string> = {
  OK: (c) => c.down, RUNNING: (c) => c.accent, WARN: (c) => "#BA7517",
  FAIL: (c) => c.up, IDLE: (c) => c.muted, DISABLED: (c) => c.muted,
};

const NW = 166;
const NH = 46;
const COL_GAP = 212;
const ROW_GAP = 56;
const PAD_X = 28;
const PAD_Y = 56;

type Edge = NonNullable<JobsReport["edges"]>[number];
type Adj = { ins: Map<string, string[]>; outs: Map<string, string[]> };

function buildAdj(jobs: JobItem[], edges: Edge[]): Adj {
  const ins = new Map<string, string[]>();
  const outs = new Map<string, string[]>();
  jobs.forEach((j) => { ins.set(j.id, []); outs.set(j.id, []); });
  edges.forEach((e) => {
    ins.get(e.to)?.push(e.from);
    outs.get(e.from)?.push(e.to);
  });
  return { ins, outs };
}

/** 最长入链分层；迭代有上限，环会被打破并按 0 处理。 */
function topoDepth(jobs: JobItem[], adj: Adj): Map<string, number> {
  const depth = new Map<string, number>();
  for (let iter = 0; iter <= jobs.length; iter++) {
    let changed = false;
    for (const j of jobs) {
      const ins = (adj.ins.get(j.id) || []).filter((id) => jobs.some((x) => x.id === id));
      if (!ins.length) {
        if (depth.get(j.id) !== 0) { depth.set(j.id, 0); changed = true; }
        continue;
      }
      if (ins.some((id) => !depth.has(id))) continue;
      const d = Math.max(...ins.map((id) => depth.get(id)!)) + 1;
      if (d !== depth.get(j.id)) { depth.set(j.id, d); changed = true; }
    }
    if (!changed) break;
  }
  jobs.forEach((j) => { if (!depth.has(j.id)) depth.set(j.id, 0); });
  return depth;
}

function walk(id: string, adj: Adj, dir: "ins" | "outs"): Set<string> {
  const seen = new Set<string>();
  const stack = [id];
  while (stack.length) {
    const cur = stack.pop()!;
    for (const x of adj[dir].get(cur) || []) {
      if (!seen.has(x)) { seen.add(x); stack.push(x); }
    }
  }
  return seen;
}

/** 任务依赖拓扑图：左→右分层，实线=全部依赖，虚线=任一依赖；点节点高亮上下游。 */
export function JobDagView({
  report, colors, onCascade,
}: {
  report: JobsReport; colors: ThemeColors;
  onCascade?: (job: JobItem) => void;
}) {
  const jobs = report.jobs;
  const edges = report.edges || [];
  const [selected, setSelected] = useState<string | null>(null);
  const [hover, setHover] = useState<string | null>(null);

  const byId = useMemo(() => new Map(jobs.map((j) => [j.id, j])), [jobs]);
  const adj = useMemo(() => buildAdj(jobs, edges), [jobs, edges]);
  const depth = useMemo(() => topoDepth(jobs, adj), [jobs, adj]);

  const layout = useMemo(() => {
    const cols = new Map<number, JobItem[]>();
    jobs.forEach((j) => {
      const d = depth.get(j.id) ?? 0;
      cols.set(d, [...(cols.get(d) || []), j]);
    });
    const pos = new Map<string, { x: number; y: number }>();
    const depthKeys = [...cols.keys()].sort((a, b) => a - b);
    depthKeys.forEach((d) => {
      const list = cols.get(d)!.slice().sort((a, b) => {
        const ga = (report.groups || []).indexOf(a.group);
        const gb = (report.groups || []).indexOf(b.group);
        return (ga < 0 ? 99 : ga) - (gb < 0 ? 99 : gb) || a.name.localeCompare(b.name);
      });
      const x = PAD_X + d * COL_GAP;
      list.forEach((j, i) => pos.set(j.id, { x, y: PAD_Y + i * ROW_GAP }));
    });
    const maxRows = Math.max(1, ...[...cols.values()].map((v) => v.length));
    return {
      pos,
      width: PAD_X * 2 + Math.max(0, ...depthKeys) * COL_GAP + NW,
      height: PAD_Y + maxRows * ROW_GAP + 20,
    };
  }, [jobs, depth, report.groups]);

  const focus = hover || selected;
  const active = useMemo(() => {
    if (!focus) return null;
    const s = new Set<string>([focus]);
    walk(focus, adj, "ins").forEach((x) => s.add(x));
    walk(focus, adj, "outs").forEach((x) => s.add(x));
    return s;
  }, [focus, adj]);

  const cur = focus ? byId.get(focus) : null;
  const blocked = jobs.filter((j) => j.deps && !j.deps.ready).length;

  return (
    <div>
      <div style={{
        display: "flex", flexWrap: "wrap", gap: 11, alignItems: "center",
        fontSize: 11, color: colors.muted, marginBottom: 10,
      }}>
        {(report.groups || []).map((g) => (
          <span key={g} style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
            <span style={{ width: 9, height: 9, borderRadius: 2, background: GROUP_TONE[g] || colors.muted }} />{g}
          </span>
        ))}
        <span style={{ width: 10 }} />
        <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}><span style={{ width: 16, borderTop: `1.5px solid ${colors.text}` }} />全部依赖</span>
        <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}><span style={{ width: 16, borderTop: `1.5px dashed ${colors.text}` }} />任一依赖</span>
        <span style={{ flex: 1 }} />
        <span>点节点高亮上下游 · 悬停临时查看 · {jobs.length} 节点 / {edges.length} 条依赖{blocked ? ` · ${blocked} 项受阻` : ""}</span>
      </div>

      <div style={{ overflowX: "auto", border: `1px solid ${colors.border}`, borderRadius: 9 }}>
        <svg width="100%" style={{ minWidth: layout.width, display: "block" }}
          viewBox={`0 0 ${layout.width} ${layout.height}`}>
          <defs>
            <marker id="jd-arrow" viewBox="0 0 10 10" refX="9" refY="5"
              markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M1 1L9 5L1 9" fill="none" stroke="context-stroke"
                strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
            </marker>
          </defs>

          {edges.map((e, i) => {
            const a = layout.pos.get(e.from);
            const b = layout.pos.get(e.to);
            if (!a || !b) return null;
            const x1 = a.x + NW;
            const y1 = a.y + NH / 2;
            const x2 = b.x;
            const y2 = b.y + NH / 2;
            const mid = (x1 + x2) / 2;
            const on = !!active && active.has(e.from) && active.has(e.to);
            const dim = !!active && !on;
            return (
              <path key={i}
                d={`M${x1} ${y1} C${mid} ${y1} ${mid} ${y2} ${x2} ${y2}`}
                fill="none"
                stroke={on ? colors.accent : colors.muted}
                strokeWidth={on ? 2.2 : 1.25}
                strokeDasharray={e.kind === "any" ? "5 4" : undefined}
                strokeOpacity={dim ? 0.16 : on ? 1 : 0.85}
                markerEnd="url(#jd-arrow)"
              />
            );
          })}

          {jobs.map((j) => {
            const p = layout.pos.get(j.id);
            if (!p) return null;
            const tone = GROUP_TONE[j.group] || colors.muted;
            const on = !!active && active.has(j.id);
            const dim = !!active && !on;
            const isCur = focus === j.id;
            const isBlocked = !!j.deps && !j.deps.ready;
            const stColor = (STATUS_COLOR[j.status] || (() => colors.muted))(colors);
            const short = j.name.length > 15 ? j.name.slice(0, 14) + "…" : j.name;
            return (
              <g key={j.id} onClick={() => setSelected((prev) => (prev === j.id ? null : j.id))}
                onMouseEnter={() => setHover(j.id)} onMouseLeave={() => setHover(null)}
                style={{ cursor: "pointer", opacity: dim ? 0.3 : 1 }}>
                <title>{`${j.group} · ${j.name}\n${j.desc}\n调度 ${j.schedule}\n状态 ${STATUS_LABEL[j.status] || j.status}${j.last_run ? ` · 上次 ${j.last_run}` : ""}${isBlocked ? `\n依赖受阻：${j.deps.message}` : ""}`}</title>
                <rect x={p.x} y={p.y} width={NW} height={NH} rx={7}
                  fill={isCur ? tone : colors.card}
                  stroke={isBlocked ? colors.up : tone}
                  strokeWidth={isCur ? 2.2 : isBlocked ? 1.8 : on ? 1.6 : 0.9} />
                <rect x={p.x} y={p.y} width={4} height={NH} rx={2} fill={tone} />
                <circle cx={p.x + 15} cy={p.y + 15} r={3.4} fill={isCur ? "#fff" : stColor} />
                <text x={p.x + 24} y={p.y + 19} fontSize={11} fontWeight={550}
                  fill={isCur ? "#fff" : colors.text}>{short}</text>
                <text x={p.x + 11} y={p.y + 36} fontSize={9.5}
                  fill={isCur ? "#ffffffcc" : isBlocked ? colors.up : colors.muted}>
                  {isBlocked ? "依赖受阻" : `${j.group} · ${STATUS_LABEL[j.status] || j.status}`}
                </text>
              </g>
            );
          })}
        </svg>
      </div>

      {cur && (
        <div style={{
          marginTop: 10, padding: "9px 12px", borderRadius: 8,
          background: colors.tableStripe, border: `1px solid ${colors.border}`, fontSize: 11.5,
        }}>
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <span style={{ width: 8, height: 8, borderRadius: 2, background: GROUP_TONE[cur.group] || colors.muted }} />
            <b style={{ color: colors.text }}>{cur.name}</b>
            <span style={{ color: colors.muted }}>{cur.group} · {cur.schedule} · {cur.desc}</span>
          </div>
          <div style={{ marginTop: 5, color: colors.muted }}>
            上游 {adj.ins.get(cur.id)?.length || 0} 个 / 下游 {adj.outs.get(cur.id)?.length || 0} 个
            {" · "}依赖 <span style={{ color: cur.deps?.ready ? colors.down : colors.up }}>
              {cur.deps?.ready ? "就绪" : `受阻：${cur.deps?.message}`}
            </span>
            {cur.last_run && ` · 上次 ${cur.last_run}`}
          </div>
          {(adj.ins.get(cur.id)?.length || 0) > 0 && cur.triggerable && (
            <button onClick={() => onCascade?.(cur)} style={{
              marginTop: 8, padding: "3px 9px", borderRadius: 5, fontSize: 10.5, cursor: "pointer",
              color: colors.text, background: colors.card, border: `1px solid ${colors.border}`,
            }}>↳ 带上游重跑（{walk(cur.id, adj, "ins").size + 1} 项）</button>
          )}
        </div>
      )}
    </div>
  );
}
