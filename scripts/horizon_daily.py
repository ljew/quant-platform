#!/usr/bin/env python3
"""每日 Horizon 新闻雷达（headless，不经过 dsh 会话）。

为什么调 HorizonPipelineService 而不是 CLI `python -m src.main`：
  CLI 走 orchestrator 写 data/summaries；dsh 的 mcp-horizon 和平台「Horizon」页读的是
  vendor/horizon/data/mcp-runs/<run-id>/（含 meta.json / summary-zh.md）。
  这里复用 MCP 的同一个服务类，产物落在同一处，看门狗才能读同一份。

调度：scripts/com.quant.horizon-daily.plist（每日 20:55）→ scripts/horizon_daily.sh。
凭据：HORIZON_PATH=quant-platform/data/horizon，服务内部 load_environment 读
      data/mcp.secrets.json 的 DEEPSEEK_API_KEY（不进 git）。
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HORIZON = ROOT / "vendor" / "horizon"
os.chdir(HORIZON)
sys.path.insert(0, str(HORIZON))
os.environ.setdefault("HORIZON_PATH", str(ROOT / "data" / "horizon"))


async def _run() -> dict:
    from src.mcp.service import HorizonPipelineService

    svc = HorizonPipelineService()
    res = await svc.run_pipeline(hours=24)
    meta = res.get("meta") or {}
    return {
        "run_id": res.get("run_id"),
        "fetch_status": meta.get("fetch_status"),
        "raw_count": meta.get("raw_count"),
        "scored_count": meta.get("scored_count"),
        "filtered_count": meta.get("filtered_count"),
    }


def main() -> int:
    try:
        out = asyncio.run(_run())
        print(json.dumps(out, ensure_ascii=False))
        return 0 if out.get("fetch_status") in ("success", "partial_failure") else 1
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
