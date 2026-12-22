import { useMemo, useState } from "react";
import type { LineageReport } from "../api/client";
import type { ThemeColors } from "../theme";

type Node = NonNullable<LineageReport["detail"]>["nodes"][number];

const LAYER_TONE: Record<string, string> = {
  "源": "#378ADD", Bronze: "#BA7517", Silver: "#7F77DD", ETL: "#1D9E75", Gold: "#D85A30", 库表: "#9AA0A6",
};

const NW = 152;
const NH = 36;
const COL_GAP = 196;
const ROW_GAP = 46;
const PAD_X = 26;
const PAD_Y = 54;

/** 按 in/out 拓扑深度分层（带环保护：最长入链 +1，迭代有上限）。 */
function topoDepth(nodes: Node[]): Map<string, number> {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const depth = new Map<string, number>();
  for (let iter = 0; iter <= nodes.length; iter++) {
    let changed = false;
    for (const n of nodes) {
      const ins = n.in.filter((id) => byId.has(id));
      if (!ins.length) {
        if (depth.get(n.id) !== 0) { depth.set(n.id, 0); changed = true; }
        continue;
      }
      if (ins.some((id) => !depth.has(id))) continue;
      const d = Math.max(...ins.map((id) => depth.get(id)!)) + 1;
      if (d !== depth.get(n.id)) { depth.set(n.id, d); changed = true; }
    }
    if (!changed) break;
  }
  nodes.forEach((n) => { if (!depth.has(n.id)) depth.set(n.id, 0); });
  return depth;
}

function walk(id: string, byId: Map<string, Node>, dir: "in" | "out"): Set<string> {
  const seen = new Set<string>();
  const stack = [id];
  while (stack.length) {
    const cur = stack.pop()!;
    const nb = byId.get(cur)?.[dir] || [];
    for (const x of nb) {
      if (byId.has(x) && !seen.has(x)) { seen.add(x); stack.push(x); }
    }
  }
  return seen;
}

/** 血缘关系图：从左到右分层，连线箭头，点节点高亮整条上下游。 */
export function LineageGraphView({
  lin, colors, onPick, showAll, onToggleAll,
}: {
  lin: LineageReport; colors: ThemeColors; onPick?: (id: string) => void;
  showAll: boolean; onToggleAll: () => void;
}) {
  const allNodes = lin.detail?.nodes || [];
  const orphanCount = allNodes.filter((n) => n.orphan).length;
  const nodes = showAll ? allNodes : allNodes.filter((n) => !n.orphan);
  const [selected, setSelected] = useState<string | null>(null);
  const [hover, setHover] = useState<string | null>(null);

  const byId = useMemo(() => new Map(nodes.map((n) => [n.id, n])), [nodes]);
  const depth = useMemo(() => topoDepth(nodes), [nodes]);

  const layout = useMemo(() => {
    const cols = new Map<number, Node[]>();
    nodes.forEach((n) => {
      const d = depth.get(n.id) ?? 0;
      cols.set(d, [...(cols.get(d) || []), n]);
    });
    const pos = new Map<string, { x: number; y: number }>();
    const heads: { d: number; label: string; x: number }[] = [];
    [...cols.keys()].sort((a, b) => a - b).forEach((d) => {
      const list = cols.get(d)!.slice().sort((a, b) => {
        const la = LAYER_TONE[a.layer] ? Object.keys(LAYER_TONE).indexOf(a.layer) : 9;
        const lb = LAYER_TONE[b.layer] ? Object.keys(LAYER_TONE).indexOf(b.layer) : 9;
        return la - lb || a.name.localeCompare(b.name);
      });
      const x = PAD_X + d * COL_GAP;
      list.forEach((n, i) => pos.set(n.id, { x, y: PAD_Y + i * ROW_GAP }));
      heads.push({ d, label: list[0]?.layer || "", x });
    });
    const maxRows = Math.max(1, ...[...cols.values()].map((v) => v.length));
    const maxDepth = Math.max(0, ...[...cols.keys()]);
    return {
      pos, heads,
      width: PAD_X * 2 + maxDepth * COL_GAP + NW,
      height: PAD_Y + maxRows * ROW_GAP + 24,
    };
  }, [nodes, depth]);

  const edges = useMemo(() => nodes.flatMap((n) =>
    (n.out || []).filter((id) => byId.has(id) && layout.pos.has(id))
      .map((id) => ({ from: n.id, to: id }))
  ), [nodes, byId, layout]);

  const focus = hover || selected;
  const active = useMemo(() => {
    if (!focus) return null;
    const s = new Set<string>([focus]);
    walk(focus, byId, "in").forEach((x) => s.add(x));
    walk(focus, byId, "out").forEach((x) => s.add(x));
    return s;
  }, [focus, byId]);

  const pick = (id: string) => {
    setSelected((prev) => (prev === id ? null : id));
    onPick?.(id);
  };

  const cur = focus ? byId.get(focus) : null;

  return (
    <div>
      <div style={{
        display: "flex", flexWrap: "wrap", gap: 12, alignItems: "center",
        fontSize: 11.5, color: colors.muted, marginBottom: 10,
      }}>
        {Object.entries(LAYER_TONE).map(([ly, tone]) => (
          <span key={ly} style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
            <span style={{ width: 9, height: 9, borderRadius: 2, background: tone }} />{ly}
          </span>
        ))}
        <span style={{ flex: 1 }} />
        <span>点节点高亮上下游 · {selected ? "再点一次取消" : "悬停可临时查看"}</span>
        <span style={{ flex: 1 }} />
        <span onClick={onToggleAll}
          title={showAll ? "切回主链路视图" : "叠加 SQLite 全部库表（含孤立表）"}
          style={{
            padding: "2px 9px", borderRadius: 5, fontSize: 10.5, cursor: "pointer",
            color: showAll ? colors.card : colors.muted,
            background: showAll ? colors.accent : colors.tableStripe,
            border: `1px solid ${showAll ? colors.accent : colors.border}`,
          }}>
          {showAll ? `显示全部 ${allNodes.length} 节点` : `叠加全部库表 +${orphanCount}`}
        </span>
      </div>

      <div style={{ overflowX: "auto", border: `1px solid ${colors.border}`, borderRadius: 9 }}>
        <svg width="100%" style={{ minWidth: layout.width, display: "block" }}
          viewBox={`0 0 ${layout.width} ${layout.height}`}>
          <defs>
            <marker id="lg-arrow" viewBox="0 0 10 10" refX="9" refY="5"
              markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M1 1L9 5L1 9" fill="none" stroke="context-stroke"
                strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
            </marker>
          </defs>

          {layout.heads.map((h) => (
            <g key={h.d}>
              <rect x={h.x} y={12} width={NW} height={22} rx={5}
                fill={colors.tableStripe} stroke={colors.border} strokeWidth={0.5} />
              <text x={h.x + NW / 2} y={23} textAnchor="middle" dominantBaseline="central"
                fontSize={11.5} fontWeight={500} fill={colors.text}>{h.label}</text>
            </g>
          ))}

          {edges.map((e, i) => {
            const a = layout.pos.get(e.from)!;
            const b = layout.pos.get(e.to)!;
            const x1 = a.x + NW;
            const y1 = a.y + NH / 2;
            const x2 = b.x;
            const y2 = b.y + NH / 2;
            const mid = (x1 + x2) / 2;
            const on = active && active.has(e.from) && active.has(e.to);
            const dim = active && !on;
            return (
              <path key={i}
                d={`M${x1} ${y1} C${mid} ${y1} ${mid} ${y2} ${x2} ${y2}`}
                fill="none"
                stroke={on ? colors.accent : colors.border}
                strokeWidth={on ? 1.8 : 1}
                strokeOpacity={dim ? 0.22 : on ? 1 : 0.7}
                markerEnd="url(#lg-arrow)"
              />
            );
          })}

          {nodes.map((n) => {
            const p = layout.pos.get(n.id);
            if (!p) return null;
            const tone = LAYER_TONE[n.layer] || colors.muted;
            const on = active && active.has(n.id);
            const dim = active && !on;
            const isCur = focus === n.id;
            const short = n.name.length > 20 ? n.name.slice(0, 18) + "…" : n.name;
            return (
              <g key={n.id} onClick={() => pick(n.id)}
                onMouseEnter={() => setHover(n.id)} onMouseLeave={() => setHover(null)}
                style={{ cursor: "pointer", opacity: dim ? 0.32 : 1 }}>
                <title>{`${n.layer} · ${KIND[n.kind] || n.kind} · ${n.name}\n${n.desc}\n入 ${n.in.length} / 出 ${n.out.length}`}</title>
                <rect x={p.x} y={p.y} width={NW} height={NH} rx={7}
                  fill={isCur ? tone : colors.card}
                  stroke={tone} strokeWidth={isCur ? 2 : on ? 1.6 : 0.9} />
                <rect x={p.x} y={p.y} width={4} height={NH} rx={2} fill={tone} />
                <text x={p.x + 11} y={p.y + 14} fontSize={11} fontWeight={500}
                  fill={isCur ? "#fff" : colors.text}>{short}</text>
                <text x={p.x + 11} y={p.y + 28} fontSize={9.5}
                  fill={isCur ? "#ffffffcc" : colors.muted}>
                  {n.kind === "table" && n.rows != null
                    ? `${n.rows >= 10000 ? (n.rows / 10000).toFixed(0) + " 万" : n.rows} 行`
                    : n.kind === "file" && n.file_count != null
                      ? `${n.file_count} 文件`
                      : n.layer === "Gold" ? "数据表" : n.kind === "step" ? "处理步骤" : n.desc.slice(0, 16)}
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
            <span style={{ width: 8, height: 8, borderRadius: 2, background: LAYER_TONE[cur.layer] }} />
            <b style={{ color: colors.text }}>{cur.name}</b>
            <span style={{ color: colors.muted }}>{cur.layer} · {KIND[cur.kind] || cur.kind} · {cur.desc}</span>
          </div>
          <div style={{ marginTop: 5, color: colors.muted }}>
            上游 {cur.in.length} 个 / 下游 {cur.out.length} 个
            {cur.rows != null && ` · ${cur.rows.toLocaleString()} 行`}
            {cur.file_count != null && ` · ${cur.file_count} 个文件`}
            {cur.last_run && ` · 上次 ${cur.last_run.status} ${cur.last_run.rows} 行`}
          </div>
        </div>
      )}
    </div>
  );
}

const KIND: Record<string, string> = {
  source: "数据源", file: "文件集", step: "步骤", table: "表",
};
