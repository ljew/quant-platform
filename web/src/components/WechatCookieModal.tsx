/**
 * 微信读书凭证更新弹窗。
 *
 * 为什么要在界面里做：Cookie 是浏览器登录态，会失效。失效后
 * **列表接口还能用、正文接口先挂**（-2012 登录超时）—— 采集日志会显示
 * 「已最新 7 / 失败 0」，看起来正常，实际一篇没采到。2026-11-10 早上
 * 就是这样，查了半天才发现。
 *
 * 2026-12-07 改版：主路径从「F12 抓 Cookie 粘贴」换成「扫码」。
 * 原因：-2012 的根因是会话失效，注入旧 cookie 刷首页没用（实测 06:11 刚续期、
 * skey 显示有效到一个月后，正文接口照样全 -2012），唯一恢复手段就是重新扫码。
 * 既然躲不掉，就把扫码做成一键 —— 页面点一下 → 宿主机起浏览器出二维码 →
 * 手机扫 → 自动验证并写盘。粘贴方式保留为兜底（扫码服务没起来时还能用）。
 */
import { useEffect, useRef, useState } from "react";
import { Btn } from "./ui";
import { useTheme } from "../theme";

const API = "/api/v1/wechat";

interface SaveResult {
  ok: boolean;
  saved: number;
  valid: boolean;
  reason: string;
  code: number | null;
}

type LoginStatus = "none" | "starting" | "waiting" | "verifying" | "success" | "failed" | "expired";

const LOGIN_TEXT: Record<LoginStatus, string> = {
  none: "",
  starting: "正在唤起浏览器，请稍候（宿主机守护进程每 10 秒扫一次请求）…",
  waiting: "请用手机微信扫下面的二维码",
  verifying: "扫码成功，正在实测正文接口…",
  success: "登录成功，凭证已自动更新",
  failed: "登录失败",
  expired: "二维码超时，请重新点一次「扫码登录」",
};

export default function WechatCookieModal({
  onClose, onSaved,
}: { onClose: () => void; onSaved: () => void }) {
  const { colors } = useTheme();
  const [mode, setMode] = useState<"qr" | "paste">("qr");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<SaveResult | null>(null);
  const [err, setErr] = useState("");

  // —— 扫码状态 ——
  const [st, setSt] = useState<LoginStatus>("none");
  const [reason, setReason] = useState("");
  const [qrReady, setQrReady] = useState(false);
  const [qrVer, setQrVer] = useState(0);
  const timer = useRef<number | null>(null);

  const stopPoll = () => {
    if (timer.current !== null) { window.clearInterval(timer.current); timer.current = null; }
  };
  useEffect(() => stopPoll, []);

  const poll = async () => {
    try {
      const r = await fetch(`${API}/login/status`);
      const d = await r.json();
      setSt(d.status as LoginStatus);
      setReason(String(d.reason || ""));
      setQrReady(!!d.qr_ready);
      if (d.qr_mtime) setQrVer(d.qr_mtime);
      if (d.status === "success") { stopPoll(); onSaved(); }
      if (d.status === "failed" || d.status === "expired") stopPoll();
    } catch { /* 网络抖动，下一轮再试 */ }
  };

  const startQr = async () => {
    setBusy(true); setErr(""); setResult(null); setSt("starting"); setQrReady(false);
    try {
      const r = await fetch(`${API}/login/start`, { method: "POST" });
      const d = await r.json();
      if (!r.ok) { setErr(String(d.detail || r.status)); setSt("failed"); return; }
      stopPoll();
      timer.current = window.setInterval(poll, 3000);
      poll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
      setSt("failed");
    } finally {
      setBusy(false);
    }
  };

  const save = async () => {
    if (!text.trim()) { setErr("请先粘贴 Cookie"); return; }
    setBusy(true); setErr(""); setResult(null);
    try {
      const r = await fetch(`${API}/cookie`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });
      const d = await r.json();
      if (!r.ok) { setErr(String(d.detail || r.status)); return; }
      setResult(d);
      if (d.valid) onSaved();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const ok = st === "success";
  const bad = st === "failed" || st === "expired";

  return (
    <div
      style={{
        position: "fixed", inset: 0, background: "#0007", zIndex: 1000,
        display: "flex", alignItems: "center", justifyContent: "center", padding: 20,
      }}
      onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}
    >
      <div style={{
        background: colors.card, borderRadius: 12, padding: 22, width: 640,
        maxWidth: "100%", maxHeight: "90vh", overflowY: "auto",
        border: `1px solid ${colors.border}`,
      }}>
        <div style={{ fontSize: 15, fontWeight: 700, marginBottom: 4 }}>
          更新微信读书凭证
        </div>
        <div style={{ fontSize: 12, color: colors.muted, lineHeight: 1.8, marginBottom: 12 }}>
          凭证失效后<b>列表接口还能用、正文接口先挂</b>（-2012 登录超时），
          采集会显示「成功」但实际一篇没采到。重新扫码即可恢复。
        </div>

        <div style={{ display: "flex", gap: 8, marginBottom: 14 }}>
          {(["qr", "paste"] as const).map((m) => (
            <button
              key={m}
              onClick={() => { setMode(m); setErr(""); setResult(null); }}
              style={{
                fontSize: 12.5, padding: "5px 14px", borderRadius: 999, cursor: "pointer",
                border: `1px solid ${mode === m ? colors.accent : colors.border}`,
                background: mode === m ? colors.accent + "18" : "transparent",
                color: mode === m ? colors.accent : colors.muted, fontWeight: mode === m ? 600 : 400,
              }}
            >
              {m === "qr" ? "扫码登录（推荐）" : "手动粘贴 Cookie（兜底）"}
            </button>
          ))}
        </div>

        {mode === "qr" ? (
          <div>
            <div style={{
              fontSize: 12.5, lineHeight: 1.9, background: colors.bg,
              borderRadius: 8, padding: "10px 14px", marginBottom: 14,
            }}>
              <div><b>①</b> 点下面的「扫码登录」</div>
              <div><b>②</b> 等几秒，二维码出现后用<b>手机微信</b>扫（不是电脑微信）</div>
              <div><b>③</b> 手机上确认登录，本页会自动验证并保存，不用再碰 F12</div>
              <div style={{ marginTop: 6, color: colors.muted, fontSize: 11.5 }}>
                二维码由宿主机上的无头浏览器生成，约 4 分钟内有效；超时重新点一次即可。
              </div>
            </div>

            {st !== "none" && (
              <div style={{ textAlign: "center", marginBottom: 12 }}>
                {qrReady && !ok && !bad && (
                  <img
                    src={`${API}/login/qr?v=${qrVer}`}
                    alt="微信登录二维码"
                    style={{
                      width: 220, height: "auto", borderRadius: 8,
                      border: `1px solid ${colors.border}`, background: "#fff", padding: 6,
                    }}
                  />
                )}
                <div style={{
                  marginTop: 10, fontSize: 12.5, lineHeight: 1.7,
                  color: ok ? "#1e8449" : bad ? "#b9770e" : colors.text,
                }}>
                  {ok ? "✅ " : bad ? "⚠️ " : ""}{LOGIN_TEXT[st]}
                  {reason ? `（${reason}）` : ""}
                </div>
              </div>
            )}
          </div>
        ) : (
          <div>
            <div style={{
              fontSize: 12.5, lineHeight: 2, background: colors.bg,
              borderRadius: 8, padding: "10px 14px", marginBottom: 14,
            }}>
              <div><b>①</b> 浏览器打开 <code>weread.qq.com</code>，用微信扫码登录</div>
              <div style={{ marginTop: 6 }}>
                <b>②</b> 按 <kbd>F12</kbd> → 切到 <b>Network / 网络</b> 标签 → 刷新页面
              </div>
              <div><b>③</b> 点列表里任意一条 <code>weread.qq.com</code> 的请求</div>
              <div>
                <b>④</b> 右侧 <b>Request Headers</b> 里的 <code>Cookie:</code>，
                冒号后面<b>整串</b>复制
              </div>
              <div><b>⑤</b> 粘到下面，点保存</div>
              <div style={{
                marginTop: 10, padding: "8px 12px", borderRadius: 6,
                background: "#b9770e14", border: "1px solid #b9770e44",
                color: "#b9770e", fontSize: 11.5, lineHeight: 1.75,
              }}>
                ⚠️ <b>不要</b>用 Console 里的 <code>document.cookie</code> ——
                关键字段 <code>wr_vid</code> / <code>wr_skey</code> 是 <b>HttpOnly</b>，
                那一行读不到，复制出来会缺两条，服务端直接返回 401。
              </div>
            </div>

            <textarea
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="粘贴 Cookie（形如 wr_fp=...; wr_vid=...; ...）也可以直接粘 JSON 数组"
              rows={5}
              style={{
                width: "100%", boxSizing: "border-box", fontSize: 12,
                fontFamily: "ui-monospace, monospace", lineHeight: 1.6,
                padding: "8px 10px", borderRadius: 8,
                border: `1px solid ${colors.border}`, background: colors.bg,
                color: colors.text, resize: "vertical",
              }}
            />
          </div>
        )}

        {err && (
          <div style={{ marginTop: 10, fontSize: 12.5, color: colors.up }}>{err}</div>
        )}
        {result && (
          <div style={{
            marginTop: 10, padding: "10px 12px", borderRadius: 8, fontSize: 12.5,
            lineHeight: 1.7,
            background: result.valid ? "#1e844912" : "#b9770e14",
            border: `1px solid ${result.valid ? "#1e844944" : "#b9770e44"}`,
            color: result.valid ? "#1e8449" : "#b9770e",
          }}>
            {result.valid
              ? `✅ 已保存 ${result.saved} 条 Cookie，验证通过：${result.reason}`
              : `⚠️ 已保存 ${result.saved} 条，但验证没过：${result.reason}`}
          </div>
        )}

        <div style={{ marginTop: 16, display: "flex", gap: 10, justifyContent: "flex-end" }}>
          <Btn kind="ghost" onClick={onClose}>关闭</Btn>
          {mode === "qr" ? (
            <Btn onClick={startQr} disabled={busy || st === "starting" || st === "waiting" || st === "verifying"}>
              {st === "waiting" || st === "verifying" ? "等待扫码…" : "扫码登录"}
            </Btn>
          ) : (
            <Btn onClick={save} disabled={busy}>{busy ? "验证中…" : "保存并验证"}</Btn>
          )}
        </div>
      </div>
    </div>
  );
}
