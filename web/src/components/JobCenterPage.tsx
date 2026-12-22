import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../api/client";
import type { PipelineRunRec, PipelineStepRec, PipelineRunsReport } from "../api/client";
import { Badge, Card, PageHeader } from "./ui";
import type { ThemeColors } from "../theme";
import { useTheme } from "../theme";

const STEP_LABEL: Record<string, string> = {
  extract_index_kline: "指数行情",
  extract_stock_kline: "个股行情",
  extract_attributes: "股票属性",
  clean_bars: "K线清洗",
  extract_eastmoney_news: "东财资讯",
  extract_announcements: "公告",
  extract_wechat_articles: "微信文章",
  extract_cls_telegraph: "财联社",
  extract_tushare_news: "Tushare资讯",
  extract_social_heat: "社交热度",
  extract_guba_heat: "股吧热度",
  clean_text: "文本清洗",
  score_sentiment: "情绪打分",
  compute_mined_factors: "挖掘因子",
  compute_factors: "因子计算",
  sync_duckdb: "同步DuckDB",
};

const STEP_PHASE: Record<string, string> = {
  extract_index_kline: "采集", extract_stock_kline: "采集", extract_attributes: "采集",
  extract_eastmoney_news: "采集", extract_announcements: "采集", extract_wechat_articles: "采集",
  extract_cls_telegraph: "采集", extract_tushare_news: "采集", extract_social_heat: "采集",
  extract_guba_heat: "采集", clean_bars: "清洗", clean_text: "清洗",
  score_sentiment: "加工", compute_mined_factors: "因子", compute_factors: "因子",
  sync_duckdb: "同步",
};

const S_COLOR: Record<string, (c: ThemeColors) => string> = {
  OK: (c) => c.down, WARN: (c) => "#BA7517", FAIL: (c) => c.up,
  RUNNING: (c) => c.accent, SKIPPED: (c) => c.muted,
};
const S_MARK: Record<string, string> = {
  OK: "✓", WARN: "!", FAIL: "✕", RUNNING: "◉", SKIPPED: "—",
};

function fmtT(s: string | null | undefined): string {
  return s ? String(s).replace("T", " ").slice(5, 19) : "—";
}
function fmtDur(j: PipelineStepRec | null): string {
  return j ? `${Number(j.duration_sec || 0).toFixed(1)}s` : "—";
}

export default function JobCenterPage() {
  const { colors } = useTheme();
  const [data, setData] = useState<PipelineRunsReport | null>(null);
  const [runId, setRunId] = useState<number | null>(null);
  const [step, setStep] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const d = await api.monitorPipelineRuns(12);
      setData(d);
      setRunId((prev) => (prev != null && d.runs.some((r) => r.run_id === prev)
        ? prev : d.runs[0]?.run_id ?? null));
    } catch (e) {
      setToast(`加载失败：${(e as Error).message}`);
    }
  }, []);

  useEffect(() => {
    load();
    const id = setInterval(load, 10000);
    return () => clearInterval(id);
  }, [load]);

  const run: PipelineRunRec | null = useMemo(
    () => data?.runs.find((r) => r.run_id === runId) || data?.runs[0] || null,
    [data, runId],
  );
  const byName = useMemo(() => new Map((run?.steps || []).map((s) => [s.name, s])), [run]);
  const order = data?.order || Object.keys(STEP_LABEL);
  const bad = (run?.steps || []).filter((s) => s.status === "FAIL" || s.status === "WARN");
  const failed = bad.filter((s) => s.status === "FAIL");
  const picked: PipelineStepRec | null = step
    ? byName.get(step) || { name: step, status: "PENDING", rows: 0, duration_sec: 0,
        message: "本次运行未执行该步骤（可能在失败前中断，或该 run 只重跑了部分步骤）",
        started_at: null, finished_at: null }
    : null;
  const totalSec = (run?.steps || []).reduce((n, s) => n + Number(s.duration_sec || 0), 0);

  // 自动选中失败步骤，不用用户去一列列找
  useEffect(() => {
    if (!run) return;
    setStep((prev) => {
      if (prev && order.includes(prev)) return prev;
      return run.steps.find((s) => s.status === "FAIL")?.name
        || run.steps.find((s) => s.status === "WARN")?.name
        || run.steps[run.steps.length - 1]?.name || null;
    });
  }, [run, byName, order]);

  const rerunStep = async (name: string) => {
    if (busy) return;
    if (!window.confirm(`确认重跑「${STEP_LABEL[name] || name}」？\n\n该步骤幂等，只补缺口，不会重复写入。`)) return;
    setBusy(name);
    try {
      const r = await api.monitorPipelineStepRun(name);
      setToast(r.ok ? `已触发重跑：${STEP_LABEL[name] || name}，后台执行中` : (r.error || "触发失败"));
      setRunId(null);
      setTimeout(load, 1500);
    } catch (e) {
      setToast(`重跑失败：${(e as Error).message}`);
    } finally {
      setBusy(null);
    }
  };

  const rerunAll = async () => {
    if (busy) return;
    if (!window.confirm("确认从头重跑整条数据管道？16 步顺序执行，幂等增量。")) return;
    setBusy("all");
    try {
      const r = await api.monitorPipelineRun();
      setToast(r.ok ? "已触发整条管道重跑，后台执行中" : (r.error || "触发失败"));
      setRunId(null);
      setTimeout(load, 1500);
    } catch (e) {
      setToast(`重跑失败：${(e as Error).message}`);
    } finally {
      setBusy(null);
    }
  };

  const kpis = [
    { label: "本次运行", value: run ? `#${run.run_id}` : "—", hint: run?.trigger || "—" },
    { label: "步骤状态", value: run ? `${run.steps.filter((s) => s.status === "OK").length}/${run.steps.length}` : "—", hint: "成功 / 总步数" },
    { label: "异常步骤", value: bad.length, hint: failed.length ? `${failed.length} 步失败` : bad.length ? "仅告警" : "全部正常" },
    { label: "总耗时", value: `${totalSec.toFixed(1)}s`, hint: run ? fmtT(run.started_at) : "—" },
  ];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <PageHeader
        title="批处理执行"
        desc="一次数据管道运行的全部步骤。绿=成功、红=失败、黄=告警；点任意一步看完整日志并可单独重跑（幂等增量）。"
        actions={
          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            <span onClick={() => load()}
              style={{ padding: "4px 10px", borderRadius: 6, fontSize: 11.5, cursor: "pointer",
                color: colors.text, background: colors.card, border: `1px solid ${colors.border}` }}>↻ 刷新</span>
            <span onClick={rerunAll} style={{
              padding: "4px 11px", borderRadius: 6, fontSize: 11.5, cursor: busy ? "wait" : "pointer",
              color: colors.card, background: colors.accent, border: `1px solid ${colors.accent}`,
              opacity: busy ? 0.55 : 1 }}>{busy === "all" ? "触发中…" : "▶ 重跑整条管道"}</span>
          </div>
        }
      />

      {toast && (
        <div onClick={() => setToast(null)} style={{
          padding: "9px 13px", borderRadius: 8, cursor: "pointer", fontSize: 12,
          color: colors.text, background: colors.tableStripe, border: `1px solid ${colors.border}`,
        }}>{toast} <span style={{ color: colors.muted }}>· 点击关闭</span></div>
      )}

      <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 10 }}>
        {kpis.map((k) => (
          <Card key={k.label} colors={colors} style={{ padding: "12px 14px" }}>
            <div style={{ fontSize: 11, color: colors.muted }}>{k.label}</div>
            <div style={{ fontSize: 24, fontWeight: 650, color: colors.text, lineHeight: 1.3 }}>{k.value}</div>
            <div style={{ fontSize: 10, color: colors.muted }}>{k.hint}</div>
          </Card>
        ))}
      </div>

      <Card colors={colors} title="运行步骤图"
        extra={<span style={{ fontSize: 11, color: colors.muted }}>
          {data?.runs.length || 0} 次历史运行 · 点节点看日志 / 重跑
        </span>}>
        {!run && <div style={{ fontSize: 12, color: colors.muted, padding: 20 }}>暂无运行记录</div>}

        {run && (
          <>
            <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", marginBottom: 12 }}>
              <select value={run.run_id} onChange={(e) => setRunId(Number(e.target.value))}
                style={{ padding: "5px 9px", borderRadius: 6, fontSize: 11.5,
                  color: colors.text, background: colors.card, border: `1px solid ${colors.border}` }}>
                {data?.runs.map((r) => (
                  <option key={r.run_id} value={r.run_id}>
                    #{r.run_id} · {r.status} · {fmtT(r.started_at)} · {r.trigger}
                  </option>
                ))}
              </select>
              <Badge text={run.status} color={S_COLOR[run.status]?.(colors) || colors.muted} soft />
              <span style={{ fontSize: 11, color: colors.muted }}>
                开始 {fmtT(run.started_at)} · 结束 {fmtT(run.finished_at)}
              </span>
              {run.error && <span style={{ fontSize: 11, color: colors.up }}>{run.error}</span>}
              <span style={{ flex: 1 }} />
              <span style={{ fontSize: 10.5, color: colors.muted }}>
                ✓ 成功　<span style={{ color: "#BA7517" }}>! 告警</span>　<span style={{ color: colors.up }}>✕ 失败</span>
              </span>
            </div>

            {run.error && !failed.length && (
              <div style={{ marginBottom: 10, padding: "8px 11px", borderRadius: 7,
                background: colors.card, border: `1px solid ${colors.up}`, fontSize: 11.5,
                color: colors.up }}>
                ⚠ 本次运行整体失败：{run.error}。没有单步 FAIL 记录（多为子进程被终止）。
                {run.steps.length > 0 && <> 停在「{STEP_LABEL[run.steps[run.steps.length - 1].name] || run.steps[run.steps.length - 1].name}」之后。</>}
                建议点右上角「重跑整条管道」。
              </div>
            )}

            {/* 从左到右 16 步；失败节点加粗红框，点一下出下方详情 */}
            <div style={{ overflowX: "auto", paddingBottom: 6 }}>
              <div style={{ display: "flex", alignItems: "stretch", minWidth: 1480 }}>
                {order.map((name, i) => {
                  const s = byName.get(name) || null;
                  const st = s?.status || "PENDING";
                  const col = S_COLOR[st]?.(colors) || colors.muted;
                  const isFail = st === "FAIL";
                  const isPicked = step === name;
                  return (
                    <div key={name} style={{ display: "flex", alignItems: "stretch" }}>
                      <div onClick={() => setStep(name)} title={`${name}\n${s?.message || "本次运行未执行"}`}
                        style={{
                          width: 80, minWidth: 80, padding: "8px 4px", cursor: "pointer",
                          borderRadius: 8, textAlign: "center",
                          background: isPicked ? colors.tableStripe : colors.card,
                          border: `1.5px solid ${col}`,
                          borderStyle: s ? "solid" : "dashed",
                          boxShadow: isFail ? `0 0 0 2px ${colors.up}22` : undefined,
                        }}>
                        <div style={{ fontSize: 9, color: colors.muted }}>{i + 1} · {STEP_PHASE[name] || "步骤"}</div>
                        <div style={{ fontSize: 11.5, fontWeight: 600, color: col, margin: "3px 0" }}>
                          {S_MARK[st] || "○"} {STEP_LABEL[name] || name}
                        </div>
                        <div style={{ fontSize: 9.5, color: colors.muted }}>{fmtDur(s)}</div>
                        <div style={{ fontSize: 9, color: colors.muted }}>
                          {s && s.rows > 0 ? `${s.rows.toLocaleString()} 行` : "—"}
                        </div>
                      </div>
                      {i < order.length - 1 && (
                        <div style={{ flex: 1, minWidth: 9, display: "flex", alignItems: "center",
                          justifyContent: "center", color: colors.muted, fontSize: 13 }}>
                          →
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>

            {/* 点中步骤的日志 + 重跑 */}
            {picked && (
              <div style={{ marginTop: 14, padding: "12px 14px", borderRadius: 9,
                background: colors.tableStripe, border: `1px solid ${colors.border}` }}>
                <div style={{ display: "flex", gap: 9, alignItems: "center", flexWrap: "wrap" }}>
                  <span style={{ fontWeight: 650, fontSize: 13, color: colors.text }}>
                    {STEP_LABEL[picked.name] || picked.name}
                  </span>
                  <code style={{ fontSize: 10.5, color: colors.muted }}>{picked.name}</code>
                  <Badge text={picked.status} color={S_COLOR[picked.status]?.(colors) || colors.muted} soft />
                  <span style={{ fontSize: 11, color: colors.muted }}>
                    {fmtDur(picked)} · {picked.rows.toLocaleString()} 行 · {fmtT(picked.started_at)}
                  </span>
                  <button onClick={() => rerunStep(picked.name)} disabled={!!busy}
                    style={{ marginLeft: "auto", padding: "4px 11px", borderRadius: 6, fontSize: 11.5,
                      cursor: busy ? "wait" : "pointer", color: colors.card, background: colors.accent,
                      border: `1px solid ${colors.accent}`, opacity: busy ? 0.55 : 1 }}>
                    {busy === picked.name ? "触发中…" : "↻ 重跑此步"}
                  </button>
                </div>
                <pre style={{ margin: "10px 0 0", padding: 9, borderRadius: 6, whiteSpace: "pre-wrap",
                  wordBreak: "break-all", fontSize: 10.5, lineHeight: 1.6, maxHeight: 150, overflow: "auto",
                  color: picked.status === "FAIL" ? colors.up : colors.text,
                  background: colors.card, border: `1px solid ${colors.border}` }}>
                  {picked.message || "（本次运行没有该步骤的记录）"}
                </pre>
              </div>
            )}
          </>
        )}
      </Card>

      {data && data.runs.length > 1 && (
        <Card colors={colors} title="最近运行"
          extra={<span style={{ fontSize: 11, color: colors.muted }}>点一次切换上面的步骤图</span>}>
          <div style={{ display: "flex", flexDirection: "column" }}>
            {data.runs.slice(0, 8).map((r) => {
              const nf = r.steps.filter((s) => s.status === "FAIL").length;
              const nw = r.steps.filter((s) => s.status === "WARN").length;
              return (
                <div key={r.run_id} onClick={() => setRunId(r.run_id)} style={{
                  display: "flex", gap: 10, alignItems: "center", padding: "7px 10px",
                  cursor: "pointer", borderBottom: `1px solid ${colors.border}`,
                  background: r.run_id === run?.run_id ? colors.tableStripe : "transparent",
                }}>
                  <span style={{ fontSize: 11, color: colors.text, width: 58 }}>#{r.run_id}</span>
                  <Badge text={r.status} color={S_COLOR[r.status]?.(colors) || colors.muted} soft />
                  <span style={{ fontSize: 11, color: colors.muted, width: 150 }}>{fmtT(r.started_at)}</span>
                  <span style={{ fontSize: 11, color: colors.muted, width: 90 }}>{r.trigger}</span>
                  <span style={{ fontSize: 11, color: colors.muted }}>
                    {r.steps.length} 步 · {nf ? `${nf} 失败` : nw ? `${nw} 告警` : "全部成功"}
                  </span>
                  {nf > 0 && <span style={{ fontSize: 11, color: colors.up }}>
                    {r.steps.filter((s) => s.status === "FAIL").map((s) => STEP_LABEL[s.name] || s.name).join("、")}
                  </span>}
                </div>
              );
            })}
          </div>
        </Card>
      )}

      <div style={{ fontSize: 10.5, color: colors.muted, lineHeight: 1.7 }}>
        ℹ 步骤来自 pipeline_run_steps 落盘记录；重跑单步会生成只含该步的新 run 记录，不覆盖历史。
        每步幂等增量补数，不会重复写入。
      </div>
    </div>
  );
}
