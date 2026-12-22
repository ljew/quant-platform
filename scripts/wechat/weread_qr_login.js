#!/usr/bin/env node
/**
 * 微信读书「扫码登录」—— 平台页面点一下 → 出二维码 → 手机扫 → cookie 自动落盘。
 *
 * 为什么做这个
 * ------------
 * 公众号正文只能从微信读书官方接口拿（/web/mp/content），它要一份有效登录态。
 * 现状是每次过期都要：浏览器登录 → F12 → Network → 找请求 → 复制整串 Cookie →
 * 粘贴到平台。wr_vid / wr_skey 是 HttpOnly，document.cookie 读不到，照着旧提示
 * 复制还很容易漏，漏了直接 401。老刘反馈「有点麻烦」。
 *
 * 而 -2012 的根因不是「过期」而是**会话失效**：注入旧 cookie 打开首页让前端刷
 * skey（refresh_weread_cookie.js 的老做法）实测无效 —— 06:11 刚续期、skey 显示
 * 有效到一个月后，正文接口照样 3 个号全 -2012。唯一恢复手段就是重新走一次
 * 微信扫码登录。既然躲不掉，就把扫码这一步做成一键。
 *
 * 流程
 * ----
 *   1. 起一个一次性无头浏览器，打开 weread.qq.com，点「登录」弹出微信二维码
 *   2. 把二维码区域截图写到 data/wechat/state/login_qr.png，状态置 waiting
 *   3. 轮询 cookie：wr_rt / wr_skey 变了（= 扫码成功拿到新会话）→ 立刻用新 cookie
 *      实测一次正文接口，通过才认定成功（不通过就报出来，别再假绿）
 *   4. 原子写回 data/wechat/weread_cookie.json（旧文件先备份），状态置 success
 *
 * 状态文件 data/wechat/state/login_state.json 供后端 API / 前端轮询：
 *   status = starting | waiting | success | failed | expired
 *
 * 退出码：0 成功 / 2 二维码超时 / 1 其他异常
 */
const { chromium } = require("playwright-core");
const fs = require("fs");
const path = require("path");

const EXE = process.env.WEREAD_CHROME ||
  "/Users/happyljew/Library/Caches/ms-playwright/chromium-1228/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing";
const ROOT = path.resolve(__dirname, "../..");           // quant-platform/
const DATA = process.env.WEREAD_DATA || path.join(ROOT, "data/wechat");
const COOKIE = path.join(DATA, "weread_cookie.json");
const STATE_DIR = path.join(DATA, "state");
const QR = path.join(STATE_DIR, "login_qr.png");
const STATE = path.join(STATE_DIR, "login_state.json");

const QR_TIMEOUT_MS = Number(process.env.WEREAD_QR_TIMEOUT || 240000);   // 微信二维码约 300s 有效
const POLL_MS = 2000;
const UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36";

function setState(status, extra) {
  fs.mkdirSync(STATE_DIR, { recursive: true });
  const rec = { status, updated_at: new Date().toISOString(), ...(extra || {}) };
  const tmp = STATE + ".tmp";
  fs.writeFileSync(tmp, JSON.stringify(rec, null, 1));
  fs.renameSync(tmp, STATE);
  console.log(`[state] ${status}`, JSON.stringify(extra || {}));
}

function readSeed() {
  try {
    const raw = JSON.parse(fs.readFileSync(COOKIE, "utf8"));
    const list = Array.isArray(raw) ? raw : (raw.cookies || []);
    const map = {};
    for (const c of list) if (c && c.name) map[c.name] = String(c.value ?? "");
    return map;
  } catch (e) {
    return {};
  }
}

function cookieHeader(list) {
  return list.filter(c => c && c.name).map(c => `${c.name}=${c.value}`).join("; ");
}

/** 用新 cookie 实测「列表 + 正文」两个接口，只有正文也通才算真的有效。 */
async function verify(ck) {
  const header = cookieHeader(ck);
  const cover = await fetch("https://weread.qq.com/api/mp/cover?bookId=MP_WXS_3698093049", {
    headers: { Cookie: header, Referer: "https://weread.qq.com/", "User-Agent": UA },
  }).then(r => r.json()).catch(e => ({ _err: String(e).slice(0, 120) }));
  const rid = cover && cover.reviewId;
  if (!rid) return { ok: false, reason: `列表接口没拿到 reviewId：${JSON.stringify(cover).slice(0, 120)}` };
  const body = await fetch(`https://weread.qq.com/web/mp/content?reviewId=${rid}`, {
    headers: { Cookie: header, Referer: "https://weread.qq.com/", "User-Agent": UA },
  }).then(r => r.text()).catch(e => `ERR ${String(e).slice(0, 120)}`);
  if (body.trimStart().startsWith("{")) {
    let ej = {};
    try { ej = JSON.parse(body); } catch (e) { /* 保持空 */ }
    return { ok: false, reason: `正文接口仍失败：${ej.errCode ?? ""} ${ej.errMsg ?? body.slice(0, 80)}` };
  }
  if (!body.includes("js_content")) return { ok: false, reason: `正文接口通了但没有正文结构（${body.length} 字节）` };
  return { ok: true, reason: "列表 + 正文都通", title: String(cover.title || "").slice(0, 40) };
}

(async () => {
  setState("starting", { started_at: new Date().toISOString() });
  try { fs.unlinkSync(QR); } catch (e) { /* 没有旧图，忽略 */ }

  const seed = readSeed();
  const browser = await chromium.launch({
    executablePath: EXE, headless: true,
    args: ["--use-mock-keychain", "--password-store=basic"],
  });

  try {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, locale: "zh-CN", userAgent: UA });
    const p = await ctx.newPage();
    await p.goto("https://weread.qq.com/", { waitUntil: "domcontentloaded", timeout: 60000 });
    await p.waitForTimeout(2500);

    // 点「登录」→ 弹出微信扫码 iframe
    let clicked = false;
    for (const sel of ["text=登录", ".login_btn", ".wr_login"]) {
      try {
        const el = await p.$(sel);
        if (el) { await el.click({ timeout: 3000 }); clicked = true; break; }
      } catch (e) { /* 换下一个选择器 */ }
    }
    await p.waitForTimeout(3500);

    const frame = p.frames().find(f => /open\.weixin\.qq\.com/.test(f.url()));
    if (!frame) {
      setState("failed", { reason: `没找到微信扫码框（点登录${clicked ? "成功" : "失败"}）` });
      process.exitCode = 1;
      return;
    }

    // 二维码在 iframe 里，截 iframe 元素最干净；拿不到就截整页弹窗区域
    const box = await frame.frameElement().then(el => el.boundingBox()).catch(() => null);
    if (box && box.width > 50) {
      await p.screenshot({ path: QR, clip: box });
    } else {
      await p.screenshot({ path: QR });
    }
    setState("waiting", { qr: path.basename(QR), expire_sec: Math.round(QR_TIMEOUT_MS / 1000) });

    const t0 = Date.now();
    let lastShot = t0;
    while (Date.now() - t0 < QR_TIMEOUT_MS) {
      await p.waitForTimeout(POLL_MS);
      const ck = await ctx.cookies();
      const skey = ck.find(c => c.name === "wr_skey");
      const rt = ck.find(c => c.name === "wr_rt");
      const changed = skey && (skey.value !== seed.wr_skey || (rt && rt.value !== seed.wr_rt));
      if (changed) {
        setState("verifying", {});
        const v = await verify(ck);
        if (!v.ok) {
          setState("failed", { reason: `扫码成功但凭证仍不可用：${v.reason}` });
          process.exitCode = 1;
          return;
        }
        // 旧 cookie 留一份备份，写错时能回滚
        try { fs.copyFileSync(COOKIE, `${COOKIE}.bak_${new Date().toISOString().slice(0, 10).replace(/-/g, "")}`); } catch (e) { /* 首次没有旧文件 */ }
        const tmp = COOKIE + ".tmp";
        fs.writeFileSync(tmp, JSON.stringify(ck, null, 1));
        fs.renameSync(tmp, COOKIE);
        setState("success", { n_cookies: ck.length, reason: v.reason, title: v.title });
        return;
      }
      // 二维码会过期，每 60s 重截一次，让前端拿到新图
      if (Date.now() - lastShot > 60000) {
        lastShot = Date.now();
        try { if (box && box.width > 50) await p.screenshot({ path: QR, clip: box }); } catch (e) { /* 页面已跳走 */ }
      }
    }
    setState("expired", { reason: "二维码超时未扫码，重新点一次即可" });
    process.exitCode = 2;
  } finally {
    await browser.close();
  }
})().catch((e) => {
  setState("failed", { reason: String(e).slice(0, 300) });
  process.exitCode = 1;
});
