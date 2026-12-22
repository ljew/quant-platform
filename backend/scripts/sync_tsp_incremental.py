#!/usr/bin/env python3
"""每日增量导出 quant -> 中转目录（在 quant-backend 容器内运行）。

修复要点：
- 因子单事件比值需要前一日做基准，所以从 window_start 往前多取 N 天，
  但只输出 >= window_start 的记录（基准日只用来算第一天的比值）。
- instruments 全量覆盖（IPO 新股要进 TSP）。
- 输出到 /data/tsp_incr_input（宿主机可见），由 tsp_merge_incremental.py 合并。

用法: python sync_tsp_incremental.py --days 3
"""
import argparse
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from export_quant_to_tsp import (
    ADJ_SCHEMA, DAILY_SCHEMA, to_tsp, iso, as_date, export_instruments,
)

DB = "/dbdata/quant_dev.db"
OUT = Path("/data/tsp_incr_input")


def export_daily(conn, dates: list[str]) -> int:
    d = OUT / "kline_daily"
    d.mkdir(parents=True, exist_ok=True)
    n = 0
    for ds in dates:
        rows = conn.execute(
            "SELECT symbol,open,high,low,close,volume,amount FROM kline_daily "
            "WHERE trade_date=? AND adj='none'", (ds,)
        ).fetchall()
        recs = [dict(zip(DAILY_SCHEMA.names, [
            to_tsp(s), as_date(ds), float(o), float(h), float(l), float(c),
            float(v or 0), float(a or 0) * 1000.0,
        ])) for s, o, h, l, c, v, a in rows]
        part = d / f"date={ds}" / "part.parquet"
        part.parent.mkdir(parents=True, exist_ok=True)
        tmp = part.with_suffix(".tmp.parquet")
        pq.write_table(pa.Table.from_pylist(recs, schema=DAILY_SCHEMA), tmp, compression="zstd")
        tmp.replace(part)
        n += len(recs)
    print(f"[daily] {len(dates)} partitions / {n} rows", flush=True)
    return n


def export_adj(conn, window_start: str, base_start: str) -> int:
    """单事件因子：从 base_start 取序列做基准，只输出 >= window_start 的记录。"""
    d = OUT / "adj_factor"
    d.mkdir(parents=True, exist_ok=True)
    rows = conn.execute(
        "SELECT symbol,trade_date,adj_factor FROM adj_factor_daily "
        "WHERE trade_date>=? ORDER BY symbol,trade_date", (base_start,)
    ).fetchall()
    by_sym: dict[str, list] = {}
    for sym, dt, f in rows:
        by_sym.setdefault(sym, []).append((iso(dt), float(f)))

    recs = []
    prev = None
    last_sym = None
    for sym, series in by_sym.items():
        prev = None  # 每只股票重置基准
        for ds, f in series:
            ex = 1.0 if prev is None else (f / prev if prev else 1.0)
            if ds >= window_start:
                recs.append(dict(zip(ADJ_SCHEMA.names, [
                    to_tsp(sym), as_date(ds), ex, None, None, None, None, None,
                ])))
            prev = f
    tmp = (d / "all.parquet").with_suffix(".tmp.parquet")
    pq.write_table(pa.Table.from_pylist(recs, schema=ADJ_SCHEMA), tmp, compression="zstd")
    tmp.replace(d / "all.parquet")
    print(f"[adj] {len(recs)} events (base from {base_start})", flush=True)
    return len(recs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=3)
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        maxd = conn.execute("SELECT MAX(trade_date) FROM kline_daily").fetchone()[0]
        if not maxd:
            print("NO DATA"); return
        end = date.fromisoformat(iso(maxd))
        start = end - timedelta(days=args.days)
        # 基准往前多取 5 天（覆盖长假），保证窗口首日的比值有正确前值
        base = start - timedelta(days=5)
        print(f"window {start}~{end}, base {base}", flush=True)

        dates = [iso(r[0]) for r in conn.execute(
            "SELECT DISTINCT trade_date FROM kline_daily WHERE adj='none' "
            "AND trade_date>=? AND trade_date<=? ORDER BY trade_date",
            (iso(start), iso(end)),
        )]
        if not dates:
            print("NO NEW DATES"); return
        export_daily(conn, dates)
        export_adj(conn, iso(start), iso(base))
        export_instruments(conn, OUT)
    finally:
        conn.close()
    print("EXPORT DONE ->", OUT, flush=True)


if __name__ == "__main__":
    main()
