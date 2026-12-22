#!/usr/bin/env python3
"""
把 quant-platform 的数据导出成 TSP 能直接读的 parquet 目录。

在 quant-backend 容器内运行（那里有 pyarrow 且能读 /dbdata/quant_dev.db）：
    docker cp export_quant_to_tsp.py quant-backend:/tmp/
    docker exec quant-backend python /tmp/export_quant_to_tsp.py --symbols sh688166 --out /data/tsp_export

输出目录结构（写到宿主机可见路径，再 copy 到 tsp-data）：
    tsp_export/
      kline_daily/date=YYYY-MM-DD/part.parquet   # 按日分区
      adj_factor/all.parquet                      # 8 列，单事件比值
      instruments/instruments.parquet             # 全量覆盖

字段转换（详见 TSP接入数据管道改造量评估.md）：
- symbol: sh600000 -> 600000.SH
- amount: 千元 -> 元 (x1000)
- volume: 手 (int -> double)
- 日期: Date 类型
- adj_factor: 累积 -> 单事件比值 (f[t]/f[t-1])
- instruments: stocks + circ_mv/close 反推 float_shares

缺失数据如实留空，不编造：涨跌停 limit_up/limit_down、事件明细 dividend/bonus 等。
"""
import argparse
import sqlite3
from datetime import date
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

DB = "/dbdata/quant_dev.db"

# TSP 官方 schema（/app/app/parquet.py:13-23 DAILY_STORAGE_SCHEMA）
DAILY_SCHEMA = pa.schema([
    ("symbol", pa.large_string()),
    ("date", pa.date32()),
    ("open", pa.float64()),
    ("high", pa.float64()),
    ("low", pa.float64()),
    ("close", pa.float64()),
    ("volume", pa.float64()),
    ("amount", pa.float64()),
])
ADJ_SCHEMA = pa.schema([
    ("symbol", pa.large_string()),
    ("trade_date", pa.date32()),
    ("ex_factor", pa.float64()),
    ("dividend", pa.float64()),
    ("bonus", pa.float64()),
    ("allot", pa.float64()),
    ("allot_price", pa.float64()),
    ("prev_close", pa.float64()),
])
INST_SCHEMA = pa.schema([
    ("symbol", pa.large_string()),
    ("name", pa.large_string()),
    ("code", pa.large_string()),
    ("exchange", pa.large_string()),
    ("region", pa.large_string()),
    ("type", pa.large_string()),
    ("listing_date", pa.large_string()),
    ("total_shares", pa.float64()),
    ("float_shares", pa.float64()),
    ("tick_size", pa.float64()),
    ("limit_up", pa.float64()),
    ("limit_down", pa.float64()),
    ("as_of", pa.date32()),
])


def to_tsp(sym: str) -> str:
    """sh600000 -> 600000.SH；已是 TSP 格式则原样返回。"""
    if sym.startswith(("sh", "sz", "bj")) and "." not in sym:
        code, mkt = sym[2:], sym[:2].upper()
        return f"{code}.{mkt}"
    return sym


def iso(d) -> str:
    """sqlite DATE 字段可能是 str 或 date，统一 YYYY-MM-DD。"""
    s = str(d)
    return s[:10]


def as_date(s: str) -> date:
    """YYYY-MM-DD -> datetime.date（pyarrow date32 需要 date 对象）。"""
    return date(int(s[:4]), int(s[5:7]), int(s[8:10]))


def export_daily(conn, out: Path, symbols: list[str] | None, since: str | None):
    """日线：按 trade_date 分区写 parquet。"""
    daily_dir = out / "kline_daily"
    daily_dir.mkdir(parents=True, exist_ok=True)
    sql = ("SELECT symbol,trade_date,open,high,low,close,volume,amount "
           "FROM kline_daily WHERE adj='none'")
    args: list = []
    if symbols:
        sql += " AND symbol IN (%s)" % ",".join("?" * len(symbols))
        args += symbols
    if since:
        sql += " AND trade_date >= ?"
        args.append(since)
    rows = conn.execute(sql, args).fetchall()
    print(f"[daily] rows={len(rows)}")

    # 按日期分组
    by_date: dict[str, list] = {}
    for sym, dt, o, h, l, c, v, a in rows:
        d = iso(dt)
        by_date.setdefault(d, []).append([
            to_tsp(sym), as_date(d), float(o), float(h), float(l), float(c),
            float(v or 0), float(a or 0) * 1000.0,  # 千元 -> 元
        ])

    for d, recs in sorted(by_date.items()):
        part = daily_dir / f"date={d}" / "part.parquet"
        part.parent.mkdir(parents=True, exist_ok=True)
        tbl = pa.Table.from_pylist(
            [dict(zip(DAILY_SCHEMA.names, r)) for r in recs], schema=DAILY_SCHEMA
        )
        pq.write_table(tbl, part, compression="zstd")
    print(f"[daily] wrote {len(by_date)} partitions -> {daily_dir}")
    return len(rows)


def export_adj(conn, out: Path, symbols: list[str] | None, since: str | None):
    """复权因子：累积 -> 单事件比值。"""
    adj_dir = out / "adj_factor"
    adj_dir.mkdir(parents=True, exist_ok=True)
    sql = "SELECT symbol,trade_date,adj_factor FROM adj_factor_daily"
    args: list = []
    if symbols:
        sql += " WHERE symbol IN (%s)" % ",".join("?" * len(symbols))
        args += symbols
    if since:
        sql += (" WHERE " if not symbols else " AND ") + "trade_date >= ?"
        args.append(since)
    sql += " ORDER BY symbol, trade_date"
    rows = conn.execute(sql, args).fetchall()
    print(f"[adj] rows={len(rows)}")

    # 按 symbol 分组，相邻相除
    by_sym: dict[str, list] = {}
    for sym, dt, f in rows:
        by_sym.setdefault(sym, []).append((iso(dt), float(f)))

    recs = []
    for sym, series in by_sym.items():
        prev = None
        for d, f in series:
            if prev is None:
                ex = 1.0  # 区间首个交易日无事件
            else:
                ex = f / prev if prev else 1.0
            recs.append([to_tsp(sym), as_date(d), ex, None, None, None, None, None])
            prev = f

    tbl = pa.Table.from_pylist(
        [dict(zip(ADJ_SCHEMA.names, r)) for r in recs], schema=ADJ_SCHEMA
    )
    pq.write_table(tbl, adj_dir / "all.parquet", compression="zstd")
    print(f"[adj] wrote {len(recs)} events -> {adj_dir / 'all.parquet'}")
    return len(recs)


def export_instruments(conn, out: Path, cap: int | None = None):
    """基础信息：stocks + 最新 circ_mv/close 反推流通股本。"""
    inst_dir = out / "instruments"
    inst_dir.mkdir(parents=True, exist_ok=True)

    # 取每个 symbol 最新一条有效 circ_mv（单位：亿元）
    # 用窗口函数让 SQLite 侧完成排序，避免把 915 万行拉进 Python 内存（会 OOM）
    latest = {}
    for sym, dt, cm, tm in conn.execute(
        "WITH ranked AS ("
        "  SELECT symbol,trade_date,circ_mv,total_mv,"
        "         ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY trade_date DESC) rn"
        "  FROM stock_valuation_daily WHERE circ_mv IS NOT NULL AND circ_mv>0"
        ") SELECT symbol,trade_date,circ_mv,total_mv FROM ranked WHERE rn=1"
    ):
        latest[sym] = (iso(dt), float(cm), float(tm))
    print(f"[inst] valuation symbols={len(latest)}")

    # 取对应日期的 close（用最新估值日的价格反推股本）
    recs = []
    for sym, name, market, raw_code, list_date, delist_date, status in conn.execute(
        "SELECT symbol,name,market,raw_code,list_date,delist_date,list_status FROM stocks"
    ):
        v = latest.get(sym)
        total_shares = float_shares = None
        as_of = None
        if v:
            dt, cm, tm = v
            row = conn.execute(
                "SELECT close FROM kline_daily WHERE symbol=? AND trade_date=? LIMIT 1",
                (sym, dt),
            ).fetchone()
            if row and row[0]:
                close = float(row[0])
                # circ_mv/total_mv 单位亿元 -> 股数
                float_shares = cm * 1e8 / close if cm else None
                total_shares = tm * 1e8 / close if tm else None
                as_of = dt

        listing = iso(list_date) if list_date else None
        recs.append({
            "symbol": to_tsp(sym),
            "name": name,
            "code": raw_code,
            "exchange": (market or "").upper(),
            "region": "CN",
            "type": "stock",
            "listing_date": listing,
            "total_shares": total_shares,
            "float_shares": float_shares,
            "tick_size": 0.01,  # A股普通股最小变动价位（规则常量，非编造数据）
            "limit_up": None,   # quant 无此字段，如实留空
            "limit_down": None,
            "as_of": as_date(as_of) if as_of else None,
        })

    tbl = pa.Table.from_pylist(recs, schema=INST_SCHEMA)
    pq.write_table(tbl, inst_dir / "instruments.parquet", compression="zstd")
    print(f"[inst] wrote {len(recs)} instruments -> {inst_dir / 'instruments.parquet'}")
    # 统计覆盖率
    with_fs = sum(1 for r in recs if r["float_shares"])
    print(f"[inst] float_shares 覆盖 {with_fs}/{len(recs)}")
    return len(recs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", help="逗号分隔的 quant 格式代码，如 sh688166,sz000001；不填=全量")
    ap.add_argument("--since", help="起始日期 YYYY-MM-DD；不填=全部历史")
    ap.add_argument("--out", required=True, help="输出目录（宿主机可见路径）")
    ap.add_argument("--skip-inst", action="store_true", help="跳过 instruments（小样本验证时可省）")
    args = ap.parse_args()

    symbols = [s.strip() for s in args.symbols.split(",")] if args.symbols else None
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        export_daily(conn, out, symbols, args.since)
        export_adj(conn, out, symbols, args.since)
        if not args.skip_inst:
            export_instruments(conn, out)
    finally:
        conn.close()
    print("DONE ->", out)


if __name__ == "__main__":
    main()
