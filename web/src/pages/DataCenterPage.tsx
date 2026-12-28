/**
 * 新数据中心（~/quant-data，宿主 :8100）：同域 /datacenter/ 反代的 iframe 页签。
 *
 * 2026-12-27 收编入口：老刘问「问数入口在哪，是不是和 quant 一起」——
 * 新中心此前是独立地址 http://127.0.0.1:8100/，现在从 Quant Desk 左栏「问数」
 * 与「新数据中心」组（问数 / 总览）直接打开；反代见 backend/app/routers/datacenter.py。
 * 新中心内部还有自己的侧栏（总览 / 数据浏览 / 血缘 / 调度中心…），iframe 里可直接切页。
 */
import { useState } from "react";

export default function DataCenterPage({ page }: { page?: string } = {}) {
  const [nonce, setNonce] = useState(0);
  const src = `/datacenter/#${page || "ask"}`;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 12, fontSize: 11.5, color: "var(--muted)" }}>
        <span>新数据中心（~/quant-data · 宿主机原生）：问数 / 总览 / 数据浏览 / 血缘 / 本体图谱 / 调度中心</span>
        <span style={{ flex: 1 }} />
        <span style={{ cursor: "pointer" }} onClick={() => setNonce((n) => n + 1)}>刷新</span>
        <a href={src} target="_blank" rel="noreferrer" style={{ color: "var(--muted)" }}>新窗口打开 ↗</a>
      </div>
      <iframe
        key={nonce}
        title="数据中心"
        src={src}
        style={{
          width: "100%", height: "calc(100vh - 152px)",
          border: "1px solid var(--border)", borderRadius: 12, background: "var(--card)",
        }}
      />
    </div>
  );
}
