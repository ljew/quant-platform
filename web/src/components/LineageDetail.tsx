import { useMemo, useState } from "react";
import type { LineageReport, AssetsReport } from "../api/client";
import { Badge, Card } from "./ui";
import type { ThemeColors } from "../theme";
import { LineageGraphView } from "./LineageGraphView";

type Node = NonNullable<LineageReport["detail"]>["nodes"][number];

const KIND_LABEL: Record<string, string> = {
  source: "数据源", file: "文件集", step: "处理步骤", table: "数据表",
};

const LAYER_ORDER = ["源", "Bronze", "Silver", "ETL", "Gold", "库表"];
const LAYER_TONE: Record<string, string> = {
  "源": "#378ADD", Bronze: "#BA7517", Silver: "#7F77DD", ETL: "#1D9E75", Gold: "#D85A30", 库表: "#9AA0A6",
};

const fmtRows = (n: number) =>
  n >= 10000 ? `${(n / 10000).toFixed(1)} 万` : n.toLocaleString();

/** 逐节点血缘：源 → 文件 → 步骤 → 表，点开可看到输入/输出和具体 parquet 文件。 */
export function LineageDetail({ lin, colors, assets, onPickAsset }: {
  lin: LineageReport; colors: ThemeColors; assets: AssetsReport | null;
  onPickAsset: (key: string) => void;
}) {
  const [expanded, setExpanded] = useState<string | null>(null);
  const [layer, setLayer] = useState<string>("全部");
  const [q, setQ] = useState("");
  const [view, setView] = useState<"graph" | "list">("graph");
  const [showAll, setShowAll] = useState(false);

  const nodes = lin.detail?.nodes || [];
  const byId = useMemo(() => new Map(nodes.map((n) => [n.id, n])), [nodes]);
  // 数据源头的独有信息（启用 / 存量绑定 / 本次运行）合并进源节点
  const srcByName = useMemo(() => new Map(lin.sources.map((s) => [s.name, s])), [lin.sources]);

  const visible = useMemo(() => nodes.filter((n) => {
    if (layer !== "全部" && n.layer !== layer) return false;
    if (q && !(`${n.name} ${n.desc} ${n.id}`.toLowerCase().includes(q.toLowerCase()))) return false;
    return true;
  }), [nodes, layer, q]);

  const groups = useMemo(() => LAYER_ORDER.map((ly) => ({
    layer: ly, items: visible.filter((n) => n.layer === ly && (ly !== "库表" || showAll || !!q)),
  })).filter((g) => g.items.length > 0), [visible, showAll, q]);

  const jump = (id: string) => {
    setExpanded(id);
    const el = document.getElementById(`lin-node-${id.replace(/[^a-zA-Z0-9]/g, "-")}`);
    if (el) el.scrollIntoView({ behavior: "smooth", block: "center" });
  };

  const peer = (id: string, color: string) => {
    const n = byId.get(id);
    const label = n ? n.name : id;
    return (
      <span
        key={id}
        onClick={() => byId.has(id) && jump(id)}
        title={n ? `${n.kind === "step" ? "步骤" : n.kind === "file" ? "文件集" : n.kind === "table" ? "表" : "源"} · ${n.layer} · ${n.desc}` : "应用端节点"}
        style={{
          display: "inline-flex", alignItems: "center", gap: 4,
          padding: "2px 7px", margin: "2px 4px 2px 0", borderRadius: 5,
          fontSize: 11, color: byId.has(id) ? color : colors.muted,
          background: colors.tableStripe, border: `1px solid ${colors.border}`,
          cursor: byId.has(id) ? "pointer" : "default",
        }}
      >{label}</span>
    );
  };

  return (
    <Card
      title={`逐节点血缘（${nodes.length} 个节点）`}
      colors={colors}
      style={{ marginTop: 14 }}
      extra={<span style={{ fontSize: 11.5, color: colors.muted }}>
        图形看全链路 · 列表看文件明细
      </span>}
    >
      <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center", marginBottom: 12 }}>
        {([
          ["graph", "关系图"], ["list", "节点列表"],
        ] as const).map(([k, label]) => (
          <span key={k} onClick={() => setView(k)}
            style={{
              padding: "3px 10px", borderRadius: 6, fontSize: 11.5, cursor: "pointer",
              color: view === k ? colors.card : colors.muted,
              background: view === k ? colors.accent : colors.tableStripe,
              border: `1px solid ${view === k ? colors.accent : colors.border}`,
            }}>{label}</span>
        ))}
        <span style={{ width: 10 }} />
        {["全部", ...LAYER_ORDER].map((ly) => (
          <span key={ly} onClick={() => setLayer(ly)}
            style={{
              padding: "3px 9px", borderRadius: 6, fontSize: 11.5, cursor: "pointer",
              color: layer === ly ? colors.card : colors.muted,
              background: layer === ly ? (LAYER_TONE[ly] || colors.accent) : colors.tableStripe,
              border: `1px solid ${layer === ly ? (LAYER_TONE[ly] || colors.accent) : colors.border}`,
            }}>{ly}</span>
        ))}
        <span style={{ flex: 1 }} />
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="搜表名 / 步骤 / 文件…"
          style={{
            width: 200, padding: "4px 9px", fontSize: 11.5, borderRadius: 6,
            color: colors.text, background: colors.card, border: `1px solid ${colors.border}`,
          }} />
      </div>

      {view === "graph" && (
        <LineageGraphView lin={lin} colors={colors}
          showAll={showAll} onToggleAll={() => setShowAll(!showAll)}
          onPick={(id) => { setExpanded(id); }} />
      )}

      {view === "list" && groups.map((grp) => (
        <div key={grp.layer} style={{ marginBottom: 16 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 7, marginBottom: 7 }}>
            <span style={{ width: 7, height: 7, borderRadius: 2, background: LAYER_TONE[grp.layer] }} />
            <b style={{ fontSize: 12.5 }}>{grp.layer}</b>
            <span style={{ fontSize: 11, color: colors.muted }}>{grp.items.length} 个节点</span>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(260px,1fr))", gap: 8 }}>
            {grp.items.map((n) => {
              const domId = `lin-node-${n.id.replace(/[^a-zA-Z0-9]/g, "-")}`;
              const open = expanded === n.id;
              const lr = n.last_run;
              const stat = n.stat;
              return (
                <div key={n.id} id={domId}
                  onClick={() => setExpanded(open ? null : n.id)}
                  style={{
                    background: colors.tableStripe, borderRadius: 9, padding: "9px 11px",
                    border: `1px solid ${open ? colors.accent : colors.border}`,
                    cursor: "pointer",
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 3 }}>
                    <span style={{ fontSize: 12.5, fontWeight: 500 }}>{n.name}</span>
                    <Badge text={KIND_LABEL[n.kind] || n.kind} color={colors.muted} soft />
                    <span style={{ flex: 1 }} />
                    {n.rows !== undefined && n.rows !== null && (
                      <span className="num" style={{ fontSize: 11, color: colors.muted }}>{fmtRows(n.rows)} 行</span>
                    )}
                    {n.file_count !== undefined && (
                      <span className="num" style={{ fontSize: 11, color: colors.muted }}>{n.file_count} 文件</span>
                    )}
                    <span style={{ fontSize: 10, color: colors.muted }}>{open ? "收起" : "展开"}</span>
                  </div>
                  <div style={{ fontSize: 11, color: colors.muted, marginBottom: open ? 8 : 0 }}>{n.desc}</div>

                  {open && (
                    <div onClick={(e) => e.stopPropagation()} style={{ fontSize: 11, lineHeight: 1.7 }}>
                      {lr && (
                        <div style={{ marginBottom: 6, padding: "4px 7px", borderRadius: 5, background: colors.card }}>
                          <span style={{ color: lr.status === "OK" ? colors.down : colors.up, fontWeight: 600 }}>
                            {lr.status}
                          </span>
                          <span style={{ color: colors.muted }}>
                            {" · "}{lr.rows > 0 ? `本次 ${fmtRows(lr.rows)} 行` : "无新增"}{" · "}{lr.duration_sec}s
                          </span>
                          {lr.message && <div style={{ color: colors.muted, fontSize: 10.5 }}>{lr.message}</div>}
                        </div>
                      )}
                      {n.kind === "source" && (() => {
                        const src = srcByName.get(n.name);
                        const bound = assets?.by_source?.[n.name];
                        const sLast = src?.last_run;
                        return (
                          <div style={{ marginBottom: 6, padding: "5px 7px", borderRadius: 5,
                            background: colors.card, border: `1px solid ${colors.border}` }}>
                            <div style={{ color: colors.muted }}>
                              {src ? (src.enabled ? "启用" : "停用") : "—"} · 产出 {src?.produces || "—"}
                              {sLast && <> · 本次 <span style={{
                                color: sLast.status === "OK" ? colors.down : colors.up, fontWeight: 600 }}>
                                {sLast.status}</span> {sLast.rows > 0 ? `${fmtRows(sLast.rows)} 行` : "无新增"}{" · "}{sLast.duration_sec}s</>}
                            </div>
                            <div style={{ color: colors.muted, marginTop: 2 }}>
                              {bound ? (<>
                                存量 → <span onClick={(e) => { e.stopPropagation(); onPickAsset(bound.group); }}
                                  title={`点击下钻 → 资产明细 · ${bound.label}`}
                                  style={{ color: colors.accent, cursor: "pointer", borderBottom: `1px dashed ${colors.accent}` }}>
                                  {bound.label}</span>{" · "}{fmtRows(bound.rows)} 行
                                {bound.latest && <> · 至 {String(bound.latest).slice(0, 10)}</>}
                              </>) : (<>→ {src?.produces || "—"} · 不入资产清单</>)}
                            </div>
                          </div>
                        );
                      })()}
                      {stat && (
                        <div style={{ marginBottom: 6, color: colors.muted }}>
                          {stat.files !== undefined && <>共 {stat.files} 文件 · </>}
                          {(stat.size_mb ?? stat.size_kb) !== undefined && (
                            <>{(stat.size_mb !== undefined ? `${stat.size_mb} MB` : `${stat.size_kb} KB`)} · </>
                          )}
                          {(stat.latest || stat.mtime) && <>最新 {String(stat.latest || stat.mtime).slice(0, 16)}</>}
                        </div>
                      )}
                      <div style={{ marginBottom: 4 }}>
                        <span style={{ color: colors.muted }}>上游</span>
                        {n.in.length ? n.in.map((id) => peer(id, colors.accent)) : <span style={{ color: colors.muted }}> —</span>}
                      </div>
                      <div style={{ marginBottom: 6 }}>
                        <span style={{ color: colors.muted }}>下游</span>
                        {n.out.length ? n.out.map((id) => peer(id, colors.accent)) : <span style={{ color: colors.muted }}> —</span>}
                      </div>

                      {n.files && n.files.length > 0 && (
                        <div style={{ marginTop: 6, maxHeight: 180, overflow: "auto",
                          background: colors.card, borderRadius: 6, padding: "5px 7px" }}>
                          <div style={{ color: colors.muted, marginBottom: 3 }}>
                            最近 {n.files.length} 个 parquet（按修改时间倒序）
                          </div>
                          {n.files.map((f) => (
                            <div key={f.name} style={{ display: "flex", gap: 8, fontSize: 10.5, padding: "1px 0" }}>
                              <span className="num" style={{ color: colors.text, flex: 1 }}>{f.name}</span>
                              <span className="num" style={{ color: colors.muted }}>{f.size_kb} KB</span>
                              <span className="num" style={{ color: colors.muted }}>{f.mtime?.slice(0, 16) || "—"}</span>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      ))}
      {groups.length === 0 && (
        <div style={{ color: colors.muted, fontSize: 12, padding: 12 }}>没有匹配的节点</div>
      )}
      {lin.detail?.note && (
        <div style={{ marginTop: 4, fontSize: 10.5, color: colors.muted }}>{lin.detail.note}</div>
      )}
    </Card>
  );
}
