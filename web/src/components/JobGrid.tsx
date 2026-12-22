import { useMemo } from "react";
import type { JobGridReport, JobGridCell } from "../api/client";
import type { ThemeColors } from "../theme";

const CELL: Record<JobGridCell["status"], { label: string; bg: (c: ThemeColors) => string; fg: (c: ThemeColors) => string }> = {
  OK: { label: "成功", bg: (c) => c.down, fg: (c) => c.card },
  FAIL: { label: "失败", bg: (c) => c.up, fg: (c) => c.card },
  RUNNING: { label: "运行中", bg: (c) => c.accent, fg: (c) => c.card },
  SKIP: { label: "跳过", bg: (c) => "#BA7517", fg: (c) => c.card },
  NONE: { label: "无记录", bg: (c) => c.tableStripe, fg: (c) => c.muted },
};

/** Airflow Grid View：行=任务，列=日期，颜色=当天最后一次落盘状态。 */
export function JobGrid({
  grid, colors, onPick, selected,
}: {
  grid: JobGridReport; colors: ThemeColors;
  onPick?: (jobId: string) => void; selected?: string | null;
}) {
  const grouped = useMemo(() => {
    const m = new Map<string, typeof grid.rows>();
    grid.rows.forEach((r) => m.set(r.group, [...(m.get(r.group) || []), r]));
    return [...m.entries()];
  }, [grid.rows]);

  const cols = `196px repeat(${grid.days.length}, minmax(46px, 1fr))`;

  return (
    <div>
      <div style={{
        display: "flex", flexWrap: "wrap", gap: 12, alignItems: "center",
        fontSize: 11, color: colors.muted, marginBottom: 10,
      }}>
        {(Object.keys(CELL) as JobGridCell["status"][]).map((s) => (
          <span key={s} style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
            <span style={{ width: 10, height: 10, borderRadius: 2, background: CELL[s].bg(colors) }} />
            {CELL[s].label}
          </span>
        ))}
        <span style={{ flex: 1 }} />
        <span>点任务名看详情 · 悬停格子看当天运行次数</span>
      </div>

      <div style={{ overflowX: "auto", border: `1px solid ${colors.border}`, borderRadius: 9 }}>
        <div style={{ minWidth: 196 + grid.days.length * 52 }}>
          <div style={{
            display: "grid", gridTemplateColumns: cols, gap: 3,
            padding: "7px 10px", fontSize: 10.5, color: colors.muted,
            background: colors.tableStripe, borderBottom: `1px solid ${colors.border}`,
          }}>
            <span>任务</span>
            {grid.days.map((d, i) => (
              <span key={d.date} style={{ textAlign: "center" }}>
                {d.label}{i === grid.days.length - 1 ? " ·今" : ""}
              </span>
            ))}
          </div>

          {grouped.map(([g, rows]) => (
            <div key={g}>
              <div style={{
                padding: "5px 10px", fontSize: 10.5, color: colors.muted, fontWeight: 600,
                background: colors.card, borderBottom: `1px solid ${colors.border}`,
              }}>{g} · {rows.length} 项</div>
              {rows.map((r) => (
                <div key={r.id} style={{
                  display: "grid", gridTemplateColumns: cols, gap: 3,
                  padding: "3px 10px", alignItems: "center",
                  borderBottom: `1px solid ${colors.border}`,
                  background: selected === r.id ? colors.tableStripe : "transparent",
                }}>
                  <span onClick={() => onPick?.(r.id)} style={{
                    fontSize: 11.5, color: selected === r.id ? colors.accent : colors.text,
                    cursor: "pointer", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap",
                  }} title={r.id}>{r.name}</span>
                  {r.cells.map((cell, i) => {
                    const m = CELL[cell.status] || CELL.NONE;
                    return (
                      <span key={grid.days[i].date}
                        title={`${grid.days[i].date} · ${m.label}${cell.runs ? ` · ${cell.runs} 次记录` : ""}`}
                        style={{
                          height: 20, borderRadius: 4, display: "flex",
                          alignItems: "center", justifyContent: "center",
                          fontSize: 9.5, fontWeight: 600, color: m.fg(colors),
                          background: m.bg(colors),
                          border: cell.status === "NONE" ? `1px solid ${colors.border}` : "none",
                        }}>
                        {cell.runs > 1 ? cell.runs : cell.status === "NONE" ? "" : "●"}
                      </span>
                    );
                  })}
                </div>
              ))}
            </div>
          ))}
        </div>
      </div>

      {grid.note && (
        <div style={{ marginTop: 8, fontSize: 10.5, color: colors.muted, lineHeight: 1.6 }}>
          ℹ {grid.note} 更新于 {grid.generated_at?.slice(5, 16).replace("T", " ")}
        </div>
      )}
    </div>
  );
}
