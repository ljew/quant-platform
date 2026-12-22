/**
 * Horizon 新闻雷达（资讯库 · Horizon Tab）
 *
 * 只读展示独立服务 Horizon 的跑批产物：run 列表 + 中文日报全文。
 * 数据来自 GET /api/v1/horizon/runs 与 /runs/{id}/html（后端读只读挂载的
 * vendor/horizon/data/mcp-runs）。页面不触发抓取/生成 —— 那走 MCP 工具
 * hz_run_pipeline，避免点一下就吃 LLM token。
 */
import { useCallback, useEffect, useState } from "react";
import { Badge, Card, PageHeader, Btn } from "../components/ui";
import { get } from "../api/client";
import { useTheme } from "../theme";

interface RunRow {
  run_id: string;
  created_at: string | null;
  hours: number | null;
  raw_count: number | null;
  fetch_status: string | null;
  scored_count: number | null;
  filtered_count: number | null;
}

interface RunsResp {
  ok: boolean;
  runs: RunRow[];
  total?: number;
  note?: string;
}

const fmt = (v: string | null) => {
  if (!v) return "—";
  const d = new Date(v);
  return isNaN(d.getTime()) ? v : d.toLocaleString("zh-CN", { hour12: false });
};

export default function HorizonPage() {
  const { mode, colors } = useTheme();
  const [runs, setRuns] = useState<RunRow[]>([]);
  const [note, setNote] = useState("");
  const [active, setActive] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setErr("");
    try {
      const d = await get<RunsResp>("/horizon/runs?limit=30");
      setRuns(d.runs || []);
      setNote(d.note || "");
      setActive((prev) => (prev && (d.runs || []).some((r) => r.run_id === prev) ? prev : (d.runs || [])[0]?.run_id ?? null));
    } catch (e) {
      setErr(String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  const htmlUrl = active
    ? `/api/v1/horizon/runs/${encodeURIComponent(active)}/html`
    : "";
  const cardBg = mode === "dark" ? "#171a21" : "#fafbfc";
  const border = colors.border;
  const muted = colors.muted;

  return (
    <div>
      <PageHeader
        title="Horizon 新闻雷达"
        desc="AI 多源财经/科技资讯 · 按日评分去重后的中文速递（只读）"
        actions={<Btn onClick={() => void load()} disabled={loading}>{loading ? "加载中…" : "刷新"}</Btn>}
      />

      {note && <div style={{ color: muted, fontSize: 13, margin: "8px 0" }}>{note}</div>}
      {err && <div style={{ color: "#e5484d", fontSize: 13, margin: "8px 0" }}>加载失败：{err}</div>}

      <div style={{ display: "grid", gridTemplateColumns: "280px 1fr", gap: 16, alignItems: "start" }}>
        <Card colors={colors}>
          <div style={{ padding: "10px 12px", borderBottom: `1px solid ${border}`, fontWeight: 600, fontSize: 13 }}>
            跑批记录 <span style={{ color: muted, fontWeight: 400 }}>({runs.length})</span>
          </div>
          <div style={{ maxHeight: "72vh", overflowY: "auto" }}>
            {runs.length === 0 && !loading && (
              <div style={{ padding: 18, color: muted, fontSize: 13 }}>还没有跑批记录。让智能体跑一次 hz_run_pipeline 后会出现在这里。</div>
            )}
            {runs.map((r) => {
              const on = r.run_id === active;
              const badgeColor = r.fetch_status === "success" ? "#2e9b5b" : r.fetch_status === "partial_failure" ? "#c8860d" : "#e5484d";
              return (
                <button
                  key={r.run_id}
                  onClick={() => setActive(r.run_id)}
                  style={{
                    display: "block", width: "100%", textAlign: "left", cursor: "pointer",
                    padding: "10px 12px", border: "none", borderBottom: `1px solid ${border}`,
                    borderLeft: on ? "3px solid #4c8dff" : "3px solid transparent",
                    background: on ? cardBg : "transparent", color: "inherit",
                  }}
                >
                  <div style={{ fontSize: 13, fontWeight: on ? 600 : 400 }}>{fmt(r.created_at)}</div>
                  <div style={{ fontSize: 11, color: muted, marginTop: 4, display: "flex", gap: 6, alignItems: "center" }}>
                    <Badge text={r.fetch_status || "unknown"} color={badgeColor} soft />
                    <span>抓 {r.raw_count ?? "—"}</span>
                    <span>选 {r.filtered_count ?? "—"}</span>
                  </div>
                </button>
              );
            })}
          </div>
        </Card>

        <Card colors={colors}>
          <div style={{ padding: "10px 12px", borderBottom: `1px solid ${border}`, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <span style={{ fontWeight: 600, fontSize: 13 }}>中文日报</span>
            {active && <a href={htmlUrl} target="_blank" rel="noreferrer" style={{ color: "#6ea8fe", fontSize: 12, textDecoration: "none" }}>新窗口打开 ↗</a>}
          </div>
          {active ? (
            <iframe
              key={active}
              src={htmlUrl}
              title="Horizon 中文日报"
              style={{ width: "100%", height: "72vh", border: 0, background: mode === "dark" ? "#0f1115" : "#fff" }}
            />
          ) : (
            <div style={{ padding: 40, color: muted, textAlign: "center", fontSize: 13 }}>选择左侧一次跑批查看日报</div>
          )}
        </Card>
      </div>
    </div>
  );
}
