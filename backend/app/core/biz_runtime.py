"""旧平台业务层调度 daemon 运行态桥（二期第十一批）。

二期第十一批把旧平台剩余 9 个业务层调度线程（wechat/news_feed/foreign_news/
hot_brief/paper/auto_research/watchdog/sw_guard/desk_schedule）从旧 FastAPI 进程
剥离到容器内常驻 `legacy_biz_daemon.py`（新中心 `daily_biz_daemon` 每小时 :20
ensure 保活，`daily_checks` 校验存活与线程齐全）。旧 API 进程不再起任何调度线程。

两个进程之间通过 `/tmp/quant_biz_runtime.json` 共享运行态：
  {"pid": ..., "started_at": ..., "heartbeat_at": ...,
   "threads": ["wechat-scheduler", ...], "status": {"wechat": {...}, ...}}
本模块负责读取 runtime、判断 daemon/线程存活、以及把 daemon 进程内模块的
get_status() 快照叠加回旧 API 进程（只在「快照来自另一个进程」时叠加，避免
daemon 自己调用 get_status 时读到上一轮快照形成回环）。
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

RUNTIME_FILE = Path(os.getenv("QUANT_BIZ_RUNTIME_FILE", "/tmp/quant_biz_runtime.json"))

# 兼容模式下应常驻 daemon 的线程名（与旧 main 启动的 9 个调度器一一对应）
EXPECT_THREADS = (
    "wechat-scheduler",
    "news-feed",
    "foreign-news",
    "hot-brief",
    "paper-scheduler",
    "auto-research",
    "watchdog",
    "sw20",
    "desk-18",
)


def compat_skip_daemon() -> bool:
    """兼容模式下旧 API 进程里的 start_* 直接返回（仅 legacy_biz_daemon 进程允许拉起）。"""
    return (os.getenv("QUANT_DUCKDB_COMPAT") == "1"
            and os.getenv("QUANT_BIZ_DAEMON") != "1")


def read() -> dict:
    try:
        data = json.loads(RUNTIME_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _pid_alive(pid: Any) -> bool:
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except Exception:  # noqa: BLE001 权限等异常：保守视为活着
        return True


def pid_is_daemon(pid: Any) -> bool:
    if not _pid_alive(pid):
        return False
    try:
        cmd = Path(f"/proc/{int(pid)}/cmdline").read_bytes().replace(b"\0", b" ").decode(
            "utf-8", "replace")
    except Exception:  # noqa: BLE001
        return False
    return "legacy_biz_daemon.py" in cmd


def daemon_alive(rt: dict | None = None) -> bool:
    rt = rt if rt is not None else read()
    if not pid_is_daemon(rt.get("pid")):
        return False
    hb = rt.get("heartbeat_at")
    if not hb:
        return False
    try:
        age = (datetime.now() - datetime.fromisoformat(str(hb))).total_seconds()
        return age <= 120
    except Exception:  # noqa: BLE001
        return False


def thread_names(rt: dict | None = None) -> set[str]:
    rt = rt if rt is not None else read()
    return {str(x) for x in (rt.get("threads") or [])}


def thread_alive(name: str) -> bool:
    rt = read()
    return daemon_alive(rt) and name in thread_names(rt)


def snapshot(key: str) -> dict | None:
    """取 daemon 进程写下的模块状态快照（仅当快照来自其他进程）。"""
    rt = read()
    try:
        if int(rt.get("pid") or 0) == os.getpid():
            return None
    except (TypeError, ValueError):
        return None
    snap = (rt.get("status") or {}).get(key)
    return dict(snap) if isinstance(snap, dict) else None


def overlay(key: str, data: dict) -> dict:
    """把 daemon 快照叠加到本进程模块 get_status() 结果上（daemon 自身不叠加）。"""
    snap = snapshot(key)
    if snap:
        data.update(snap)
    return data
