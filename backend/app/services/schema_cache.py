"""库表清单的轻量缓存，供血缘页等处复用。

只取「表名 → 行数」与 DuckDB 表名集合，不取列定义（那部分在 /monitor/schema）。
60 秒缓存：91 张表里有三张千万级，全量 count 不能每次请求都跑。
路径统一从 config.DUCKDB_PATH 推导（迁移铁律：两库同目录）。
"""
from __future__ import annotations

import os
import time

_CACHE: dict = {"at": 0.0, "data": {}}
_TTL = 60


def all_tables(force: bool = False) -> dict:
    """返回 {"sqlite": {表名: 行数}, "duckdb": {表名}}。失败时返回空结构，不影响调用方。"""
    now = time.time()
    if not force and _CACHE["data"] and now - _CACHE["at"] < _TTL:
        return _CACHE["data"]

    from pathlib import Path

    from app.config import DUCKDB_PATH

    ddb = Path(DUCKDB_PATH)
    sqlite_path = str(ddb.parent / "quant_dev.db")
    out: dict = {"sqlite": {}, "duckdb": set()}

    if os.path.exists(sqlite_path):
        import sqlite3

        con = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True, timeout=5)
        try:
            names = [r[0] for r in con.execute(
                "select name from sqlite_master where type='table' "
                "and name not like 'sqlite_%' order by name").fetchall()]
            for t in names:
                try:
                    out["sqlite"][t] = con.execute(f'select count(*) from "{t}"').fetchone()[0]
                except Exception:  # noqa: BLE001
                    out["sqlite"][t] = -1
        finally:
            con.close()

    if os.path.exists(str(ddb)):
        import duckdb

        con = duckdb.connect(str(ddb), read_only=True)
        try:
            out["duckdb"] = {r[0] for r in con.execute(
                "select table_name from information_schema.tables").fetchall()}
        finally:
            con.close()

    _CACHE["data"] = out
    _CACHE["at"] = now
    return out
