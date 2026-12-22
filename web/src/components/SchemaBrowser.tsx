import { useEffect, useMemo, useState } from "react";
import { api } from "../api/client";
import type { SchemaReport, SchemaTable } from "../api/client";
import { Badge, Card } from "./ui";
import type { ThemeColors } from "../theme";

type DbKey = "sqlite" | "duckdb";

const fmtRows = (n: number) => n >= 10000 ? `${(n / 10000).toFixed(1)} 万` : n.toLocaleString();

/** 数据模型说明 + 两库表结构浏览器 */
export function SchemaBrowser({ colors }: { colors: ThemeColors }) {
  const [schema, setSchema] = useState<SchemaReport | null>(null);
  const [error, setError] = useState("");
  const [db, setDb] = useState<DbKey>("duckdb");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<string | null>("kline_daily");
  const [preview, setPreview] = useState<Record<string, unknown>[] | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [onlySynced, setOnlySynced] = useState(false);

  useEffect(() => {
    api.monitorSchema().then(setSchema).catch((e) => setError((e as Error).message));
  }, []);

  const cur = schema?.[db];
  // 两库交集 = 同步到 DuckDB 的分析表，用于着色标记
  const syncedNames = useMemo(
    () => new Set(schema?.duckdb.tables.map((t) => t.name) || []), [schema]);
  const tables = useMemo(() => {
    let all = cur?.tables || [];
    if (onlySynced) all = all.filter((t) => syncedNames.has(t.name));
    if (!q) return all;
    const k = q.toLowerCase();
    return all.filter((t) => t.name.toLowerCase().includes(k)
      || (t.label || "").includes(q)
      || (t.note || "").includes(q)
      || t.columns.some((c) => c.name.toLowerCase().includes(k)));
  }, [cur, q, onlySynced, syncedNames]);

  const pickTable = async (t: SchemaTable) => {
    if (open === t.name) { setOpen(null); setPreview(null); return; }
    setOpen(t.name);
    setPreview(null);
    setPreviewBusy(true);
    try {
      const r = await api.monitorSchemaPreview(db, t.name, 10);
      setPreview(r.rows);
    } catch {
      setPreview([]);
    } finally {
      setPreviewBusy(false);
    }
  };

  const switchDb = (d: DbKey) => {
    setDb(d); setQ(""); setOpen(null); setPreview(null); setOnlySynced(false);
  };

  if (!schema) {
    return <Card title="数据模型" colors={colors}>
      <div style={{ color: colors.muted, fontSize: 12 }}>
        {error ? `加载失败：${error}` : "读取库表结构…"}
      </div>
    </Card>;
  }

  return (
    <>
      <Card title="数据模型：从源到应用怎么流" colors={colors}
        extra={<span style={{ fontSize: 11.5, color: colors.muted }}>
          写 SQLite · 读 DuckDB · 中间 parquet 留痕
        </span>}>
        {/* 分层链路 */}
        <div style={{ display: "flex", flexWrap: "wrap", alignItems: "stretch", gap: 6, marginBottom: 14 }}>
          {[
            { t: "源 · 10 个采集源", s: "外部 API / 微信读书库，不落地", c: "#378ADD" },
            { t: "Bronze · parquet", s: "data/raw/ 每日一文件", c: "#BA7517" },
            { t: "Silver · parquet", s: "data/silver/ 覆盖式快照", c: "#7F77DD" },
            { t: "Gold · SQLite", s: "/dbdata/quant_dev.db 唯一写库", c: "#1D9E75" },
            { t: "DuckDB · 只读副本", s: "/dbdata/quant.duckdb 分析加速", c: "#D85A30" },
          ].map((x, i) => (
            <div key={x.t} style={{ display: "flex", alignItems: "center", gap: 6 }}>
              <div style={{
                minWidth: 148, padding: "8px 10px", borderRadius: 8,
                background: colors.tableStripe, border: `1px solid ${x.c}`,
              }}>
                <div style={{ fontSize: 12, fontWeight: 600, color: x.c }}>{x.t}</div>
                <div style={{ fontSize: 10.5, color: colors.muted, marginTop: 3 }}>{x.s}</div>
              </div>
              {i < 4 && <span style={{ color: colors.muted, fontSize: 16 }}>→</span>}
            </div>
          ))}
        </div>
        <div style={{ fontSize: 11.5, color: colors.muted, lineHeight: 1.9 }}>
          <div>
            <b style={{ color: colors.text }}>源头不是 10 张表，是 10 个采集源</b>
            （指数/个股 K 线、截面属性、东财新闻公告、公众号、财联社、tushare 资讯、雪球微博、股吧）。
            行情类落到 Bronze 的 <code>market/</code>，文本类落到 <code>text/</code>，属性类直接进 Gold 的 <code>stocks</code> 表。
          </div>
          <div>
            <b style={{ color: colors.text }}>Bronze/Silver 是 parquet 文件，不是数据库</b>
            —— 宿主目录 <code>~/quant-platform/data/</code> 下能直接翻；
            <b style={{ color: colors.text }}>三个 .db 在容器 /dbdata</b>（Docker named volume，宿主 Finder 看不到，宿主直开会抢锁损坏）。
          </div>
          <div>
            <b style={{ color: colors.text }}>应用不是只读 DuckDB</b>
            —— 写入一律 SQLite；回测/因子/取价走 DuckDB；基金、资讯、资产清单、到达时点、编排、健康规则等
            运营类表没同步进 DuckDB，直读 SQLite。DuckDB 只是 8 张读密集分析表的列存副本。
          </div>
          <div style={{ marginTop: 6, padding: "6px 9px", borderRadius: 6, background: colors.card }}>
            {schema.note}
          </div>
        </div>
      </Card>

      <Card title="库表结构浏览器" colors={colors} style={{ marginTop: 14 }}
        extra={<span style={{ fontSize: 11.5, color: colors.muted }}>
          点表名展开列定义 / 索引 / 前 10 行样本
        </span>}>
        <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 10, flexWrap: "wrap" }}>
          {(["duckdb", "sqlite"] as const).map((k) => (
            <span key={k} onClick={() => switchDb(k)}
              style={{
                padding: "4px 12px", borderRadius: 6, fontSize: 12, cursor: "pointer",
                color: db === k ? colors.card : colors.muted,
                background: db === k ? colors.accent : colors.tableStripe,
                border: `1px solid ${db === k ? colors.accent : colors.border}`,
              }}>
              {k === "duckdb" ? "DuckDB" : "SQLite"} · {schema[k].tables.length} 表
            </span>
          ))}
          <span style={{ flex: 1 }} />
          <input value={q} onChange={(e) => setQ(e.target.value)}
            placeholder="搜中文名 / 表名 / 列名…"
            style={{
              width: 200, padding: "4px 9px", fontSize: 11.5, borderRadius: 6,
              color: colors.text, background: colors.card, border: `1px solid ${colors.border}`,
            }} />
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", marginBottom: 8 }}>
          <span onClick={() => setOnlySynced(!onlySynced)}
            style={{
              padding: "3px 9px", borderRadius: 6, fontSize: 11, cursor: "pointer",
              color: onlySynced ? colors.card : colors.muted,
              background: onlySynced ? colors.accent : "transparent",
              border: `1px solid ${onlySynced ? colors.accent : colors.border}`,
            }}>
            只看同步表（{syncedNames.size}）
          </span>
          <span style={{ fontSize: 10.5, color: colors.muted, display: "flex", alignItems: "center", gap: 5 }}>
            <span style={{ width: 9, height: 9, borderRadius: 2, background: colors.accent, opacity: 0.22,
              border: `1px solid ${colors.accent}` }} />
            {db === "sqlite" ? "高亮 = 同步到 DuckDB 的表（只读副本）" : "这 8 张表来自 SQLite，是只读分析副本"}
          </span>
          <span style={{ flex: 1 }} />
          <span style={{ fontSize: 10.5, color: colors.muted }}>
            路径 <code style={{ color: colors.accent }}>{cur?.path}</code> · {cur?.size_mb} MB · {tables.length} 张表
          </span>
        </div>

        <div style={{ maxHeight: 560, overflow: "auto", border: `1px solid ${colors.border}`, borderRadius: 8 }}>
          {tables.map((t) => {
            const isOpen = open === t.name;
            const synced = syncedNames.has(t.name);
            return (
              <div key={t.name} style={{ borderBottom: `1px solid ${colors.border}` }}>
                <div onClick={() => pickTable(t)}
                  style={{
                    display: "flex", alignItems: "center", gap: 10, padding: "7px 11px",
                    cursor: "pointer",
                    background: isOpen ? colors.tableStripe
                      : synced ? `${colors.accent}14` : "transparent",
                    borderLeft: `3px solid ${synced ? colors.accent : "transparent"}`,
                  }}>
                  <span style={{ color: colors.muted, fontSize: 10, width: 10 }}>{isOpen ? "▾" : "▸"}</span>
                  <span style={{ display: "flex", flexDirection: "column", minWidth: 180 }}>
                    <span style={{ fontSize: 12.5, color: synced ? colors.accent : colors.text }}>
                      {t.label || t.name}
                    </span>
                    <span style={{ fontSize: 10, fontFamily: "ui-monospace,Menlo,monospace", color: colors.muted }}>
                      {t.name}
                    </span>
                  </span>
                  <span style={{ fontSize: 10.5, color: colors.muted, flex: 1, minWidth: 120 }}>
                    {t.note}
                  </span>
                  {synced && <Badge text={db === "sqlite" ? "→ DuckDB 副本" : "来自 SQLite"} color={colors.accent} soft />}
                  <Badge text={`${t.columns.length} 列`} color={colors.muted} soft />
                  {t.indexes.length > 0 && <Badge text={`${t.indexes.length} 索引`} color={colors.muted} soft />}
                  {t.latest && <span className="num" style={{ fontSize: 10.5, color: colors.muted }}>
                    至 {String(t.latest).slice(0, 10)}
                  </span>}
                  <span className="num" style={{ fontSize: 11.5, color: colors.text, fontWeight: 600 }}>
                    {fmtRows(t.rows)} 行
                  </span>
                </div>
                {isOpen && (
                  <div style={{ padding: "8px 12px 12px 30px", background: colors.tableStripe }}>
                    {/* 列定义 */}
                    <div style={{ fontSize: 11, color: colors.muted, marginBottom: 4 }}>
                      列定义 {t.columns.length} 个
                      {t.indexes.length > 0 && <> · 索引 <span style={{ color: colors.accent }}>
                        {t.indexes.join(", ")}</span></>}
                    </div>
                    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(200px,1fr))", gap: 4, marginBottom: 10 }}>
                      {t.columns.map((c) => (
                        <div key={c.name} style={{ fontSize: 10.5, display: "flex", gap: 6, alignItems: "baseline" }}>
                          <span style={{ color: colors.text, fontFamily: "ui-monospace,Menlo,monospace" }}>
                            {c.name}{c.pk ? " 🔑" : ""}
                          </span>
                          <span style={{ color: colors.muted }}>{c.type}</span>
                        </div>
                      ))}
                    </div>
                    {/* 样本数据 */}
                    <div style={{ fontSize: 11, color: colors.muted, marginBottom: 4 }}>前 10 行样本</div>
                    {previewBusy ? (
                      <div style={{ fontSize: 11, color: colors.muted }}>读取中…</div>
                    ) : preview && preview.length > 0 ? (
                      <div style={{ overflow: "auto", background: colors.card, borderRadius: 6 }}>
                        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 10.5 }}>
                          <thead>
                            <tr>
                              {Object.keys(preview[0]).map((k) => (
                                <th key={k} style={{
                                  textAlign: "left", padding: "4px 7px", whiteSpace: "nowrap",
                                  color: colors.muted, borderBottom: `1px solid ${colors.border}`,
                                }}>{k}</th>
                              ))}
                            </tr>
                          </thead>
                          <tbody>
                            {preview.map((r, i) => (
                              <tr key={i}>
                                {Object.values(r).map((v, j) => (
                                  <td key={j} style={{
                                    padding: "3px 7px", whiteSpace: "nowrap", maxWidth: 240,
                                    overflow: "hidden", textOverflow: "ellipsis", color: colors.text,
                                  }}>{v === null ? <span style={{ color: colors.muted }}>—</span> : String(v)}</td>
                                ))}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ) : (
                      <div style={{ fontSize: 11, color: colors.muted }}>无数据或读取失败</div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
          {tables.length === 0 && (
            <div style={{ padding: 16, fontSize: 12, color: colors.muted, textAlign: "center" }}>
              没有匹配的表
            </div>
          )}
        </div>
      </Card>
    </>
  );
}
