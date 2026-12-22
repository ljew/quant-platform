"""Horizon 新闻雷达 —— 只读展示 API。

数据链路：
    vendor/horizon/data/mcp-runs/<run>/   （独立 MCP 服务产出，宿主机）
      → 只读挂载到容器 /data/horizon-runs
      → 本路由列出 run / 读中文日报 → 平台「资讯库 · Horizon」页

为什么全只读：Horizon 是独立服务，自带 venv 和 workspace，不碰 quant 的任何数据库。
这里只是把它的产出给人看；抓取/生成仍走 MCP 工具（hz_run_pipeline），页面不触发。
"""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/horizon", tags=["horizon"])

# 容器内只读挂载点；本地直跑（宿主 uvicorn）时回退到仓库相对路径，方便开发调试。
_CONTAINER_RUNS = Path("/data/horizon-runs")
_LOCAL_RUNS = Path(__file__).resolve().parents[2] / "vendor" / "horizon" / "data" / "mcp-runs"


def _runs_dir() -> Path:
    return _CONTAINER_RUNS if _CONTAINER_RUNS.is_dir() else _LOCAL_RUNS


def _safe_run_dir(run_id: str) -> Path:
    """防目录穿越：run_id 必须是纯目录名，不接受 / .. 和路径分隔符。"""
    if not run_id or run_id in (".", "..") or "/" in run_id or "\\" in run_id:
        raise HTTPException(status_code=400, detail="非法的 run_id")
    d = _runs_dir() / run_id
    if not d.is_dir():
        raise HTTPException(status_code=404, detail=f"run 不存在：{run_id}")
    return d


@router.get("/runs")
def list_runs(limit: int = 20):
    """按创建时间倒序列出 Horizon 跑批记录。

    ⚠️ 只列「有 summary-zh.md」的 run —— 中途失败的半成品不展示，
    免得点进去是空页。meta.json 解析失败不致命，用文件名兜底。
    """
    base = _runs_dir()
    if not base.is_dir():
        return {"ok": True, "runs": [], "note": "Horizon 尚未产出 run（还没跑过 pipeline）"}
    runs = []
    for d in base.iterdir():
        if not d.is_dir() or not (d / "summary-zh.md").is_file():
            continue
        meta = {}
        try:
            meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        # 从 run 目录名取 UTC 时间（run-20261213T141022Z-xxxx），meta 缺失时兜底
        m = re.match(r"run-(\d{8})T(\d{6})Z", d.name)
        created = meta.get("created_at") or (f"{m.group(1)}T{m.group(2)}Z" if m else d.name)
        runs.append({
            "run_id": d.name,
            "created_at": created,
            "hours": meta.get("hours"),
            "raw_count": meta.get("raw_count"),
            "fetch_status": meta.get("fetch_status"),
            "scored_count": meta.get("scored_count"),
            "filtered_count": meta.get("filtered_count"),
            "languages": meta.get("languages"),
        })
    runs.sort(key=lambda r: str(r["created_at"]), reverse=True)
    return {"ok": True, "runs": runs[:limit], "total": len(runs)}


@router.get("/runs/{run_id}/summary")
def run_summary(run_id: str):
    """返回指定 run 的中文日报 markdown 原文（供前端渲染）。"""
    d = _safe_run_dir(run_id)
    p = d / "summary-zh.md"
    if not p.is_file():
        raise HTTPException(status_code=404, detail="该 run 没有中文日报")
    return {"ok": True, "run_id": run_id, "markdown": p.read_text(encoding="utf-8", errors="replace")}


@router.get("/runs/{run_id}/html")
def run_summary_html(run_id: str):
    """把日报 markdown 渲染成 HTML 返回。

    白名单式极简渲染：先整体 html.escape 再套标签，只认标题/有序列表/分隔线/
    加粗/行内链接。RSS 标题是外部内容，绝不能原样塞进 DOM —— escape 先行杜绝 XSS。
    行内链接只允许 http(s)，且 URL 同样 escape。
    """
    d = _safe_run_dir(run_id)
    p = d / "summary-zh.md"
    if not p.is_file():
        raise HTTPException(status_code=404, detail="该 run 没有中文日报")
    md = p.read_text(encoding="utf-8", errors="replace")
    from fastapi.responses import HTMLResponse
    return HTMLResponse(_md_to_html(md))


# 行内链接：[text](url) —— URL 仅放行 http(s)，防 javascript: 注入
_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")


def _inline(text: str) -> str:
    """行内渲染：先 escape 全部文本，再套白名单标签。"""
    out: list[str] = []
    pos = 0
    for m in _LINK_RE.finditer(text):
        out.append(_inline_bold(text[pos:m.start()]))
        label = html.escape(m.group(1))
        url = html.escape(m.group(2), quote=True)
        out.append(f'<a href="{url}" target="_blank" rel="noreferrer">{label}</a>')
        pos = m.end()
    out.append(_inline_bold(text[pos:]))
    return "".join(out)


def _inline_bold(text: str) -> str:
    return _BOLD_RE.sub(lambda m: f"<strong>{html.escape(m.group(1))}</strong>", html.escape(text))


def _md_to_html(md: str) -> str:
    lines = md.splitlines()
    out: list[str] = []
    in_ol = False
    for raw in lines:
        line = raw.rstrip()
        if line.startswith("### "):
            if in_ol:
                out.append("</ol>"); in_ol = False
            out.append(f"<h3>{_inline(line[4:])}</h3>")
        elif line.startswith("## "):
            if in_ol:
                out.append("</ol>"); in_ol = False
            out.append(f"<h2>{_inline(line[3:])}</h2>")
        elif line.startswith("# "):
            if in_ol:
                out.append("</ol>"); in_ol = False
            out.append(f"<h1>{_inline(line[2:])}</h1>")
        elif line.strip() in ("---", "***", "___"):
            if in_ol:
                out.append("</ol>"); in_ol = False
            out.append("<hr>")
        elif re.match(r"^\d+\.\s", line):
            if not in_ol:
                out.append("<ol>"); in_ol = True
            out.append(f"<li>{_inline(re.sub(r'^\d+\.\s', '', line))}</li>")
        elif not line.strip():
            if in_ol:
                out.append("</ol>"); in_ol = False
        elif line.startswith("> "):
            if in_ol:
                out.append("</ol>"); in_ol = False
            out.append(f"<blockquote>{_inline(line[2:])}</blockquote>")
        elif line.startswith("<a id="):
            # Horizon 生成的锚点 <a id="item-..."></a>，只保留白名单 id
            am = re.match(r'^<a id="([\w-]+)"></a>$', line)
            if am:
                out.append(f'<a id="{html.escape(am.group(1))}"></a>')
        else:
            if in_ol:
                out.append("</ol>"); in_ol = False
            out.append(f"<p>{_inline(line)}</p>")
    if in_ol:
        out.append("</ol>")
    body = "\n".join(out)
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<style>'
        'body{font-family:-apple-system,system-ui,sans-serif;line-height:1.75;'
        'color:#e6e8ee;background:#0f1115;margin:0;padding:28px 34px;max-width:860px}'
        'h1{font-size:22px;margin:0 0 12px}h2{font-size:18px;margin:22px 0 10px;'
        'border-bottom:1px solid #2a2f3a;padding-bottom:6px}h3{font-size:15px;margin:16px 0 6px}'
        'a{color:#6ea8fe;text-decoration:none}a:hover{text-decoration:underline}'
        'li{margin:6px 0}blockquote{margin:8px 0;padding:6px 14px;border-left:3px solid #4b5568;'
        'color:#a8b0c2;background:#171a21}hr{border:0;border-top:1px solid #2a2f3a;margin:20px 0}'
        'p{margin:6px 0}strong{color:#fff}'
        '</style></head><body>' + body + "</body></html>"
    )
