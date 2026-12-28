"""新数据中心门户：把宿主机 :8100（~/quant-data 的 FastAPI + Vite dist）反代到平台同域 /datacenter/ 下。

为什么同域反代 + iframe（与 /agent/ 同一套路）：
1. 一个入口：日常从 Quant Desk（:8000）进，左栏「问数」/「新数据中心」页签直接打开新中心；
2. 新中心前端已按相对 base 构建（vite base './'，资源 ./assets/...），挂在 /datacenter/ 下
   天然对得上；API 请求由新中心 api.js 按 pathname 自动补 /datacenter 前缀；
3. 直连 http://127.0.0.1:8100/ 仍然可用（无前缀、绝对 /api），两条路都通。

容器里访问宿主用 host.docker.internal（与 dsh 反代一致）。
"""

from __future__ import annotations

import logging
from pathlib import Path

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse

logger = logging.getLogger(__name__)

DATACENTER_UPSTREAM = (
    "http://host.docker.internal:8100" if Path("/.dockerenv").exists() else "http://127.0.0.1:8100"
)

_HOP_HEADERS = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade",
}

proxy_router = APIRouter(tags=["datacenter"])


def _offline_page() -> HTMLResponse:
    return HTMLResponse(
        """<!doctype html><meta charset="utf-8"><title>新数据中心未起</title>
<body style="margin:0;display:grid;place-items:center;min-height:100vh;background:#0f172a;color:#cbd5e1;
font-family:-apple-system,'PingFang SC',sans-serif">
<div style="max-width:520px;padding:28px;text-align:center">
<h2 style="margin:0 0 14px;font-weight:600">新数据中心没在跑</h2>
<p style="color:#94a3b8;font-size:13px;line-height:1.8">平台已把数据中心收进同一个入口，但它是宿主机上的
独立服务（<code>:8100</code>，launchd: <code>com.quant.datacenter-api</code>）。</p>
<pre style="text-align:left;background:#1e293b;border-radius:8px;padding:10px 12px;font-size:12px;overflow:auto">launchctl kickstart -k gui/$(id -u)/com.quant.datacenter-api</pre>
<p style="color:#8b93a7;font-size:13px">起来之后刷新这一页即可。</p>
</div></body>""",
        status_code=503,
    )


async def _proxy(request: Request) -> Response:
    raw = request.scope.get("raw_path", b"").decode("latin-1")
    qs = request.scope.get("query_string", b"").decode("latin-1")
    # /datacenter（无尾斜杠）必须 307 到 /datacenter/：新中心 index.html 的资源是相对
    # ./assets/...，在无斜杠地址下会被浏览器解析成 /assets/... 落到旧平台自家 SPA 上。
    if raw == "/datacenter":
        return RedirectResponse(f"/datacenter/{'?' + qs if qs else ''}", status_code=307)
    sub = raw[len("/datacenter"):] or "/"
    if not sub.startswith("/"):
        sub = "/" + sub
    url = DATACENTER_UPSTREAM + sub
    if qs:
        url = f"{url}?{qs}"

    headers = {k: v for k, v in request.headers.items() if k.lower() not in _HOP_HEADERS}
    headers["host"] = "127.0.0.1:8100"

    client = httpx.AsyncClient(trust_env=False, timeout=httpx.Timeout(30.0, read=None))
    try:
        req = client.build_request(request.method, url, headers=headers, content=request.stream())
        resp = await client.send(req, stream=True)
    except httpx.ConnectError:
        await client.aclose()
        return _offline_page()
    except httpx.HTTPError as exc:
        await client.aclose()
        logger.warning("datacenter 反代失败：%s", exc)
        return JSONResponse({"detail": f"datacenter upstream error: {exc}"}, status_code=502)

    out_headers = {k: v for k, v in resp.headers.items() if k.lower() not in _HOP_HEADERS}

    async def body():
        try:
            async for chunk in resp.aiter_raw():
                yield chunk
        finally:
            await resp.aclose()
            await client.aclose()

    return StreamingResponse(body(), status_code=resp.status_code, headers=out_headers)


# include_in_schema=False：根级透传入口，不是平台 API（理由同 agent_portal 的注释）。
@proxy_router.api_route("/datacenter", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"],
                        include_in_schema=False)
async def datacenter_root(request: Request) -> Response:
    return await _proxy(request)


@proxy_router.api_route("/datacenter/{path:path}",
                        methods=["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"],
                        include_in_schema=False)
async def datacenter_any(request: Request, path: str) -> Response:
    return await _proxy(request)
