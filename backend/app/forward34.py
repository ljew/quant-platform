"""Local signal receipts. The clock and the filesystem are trusted, not externally certified."""
import calendar
import hashlib
import json
from datetime import date, datetime, timedelta, time, timezone

CN = timezone(timedelta(hours=8))


def month_end(day):
    return day.replace(day=calendar.monthrange(day.year,day.month)[1])


def receipt_path(path):
    return path.with_suffix('.receipt34')


def receipt(path, stamp):
    return dict(issued=stamp.replace(tzinfo=CN).isoformat(),
                digest=hashlib.sha256(path.read_bytes()).hexdigest())


def inspect(path, x, rows):
    proof = receipt_path(path)
    if x.get('version') != 34 and not proof.exists():
        return None, False
    data = json.loads(proof.read_text())
    issued = datetime.fromisoformat(data['issued'])
    start = datetime.fromisoformat(x['started'])
    day = date.fromisoformat(path.stem)
    if (x.get('version') != 34 or data['digest'] != hashlib.sha256(path.read_bytes()).hexdigest()
        or issued.tzinfo != CN or start.tzinfo != CN or start > issued
        or start.date() < day or (start.date()==day and start.time()<time(18,30))
        or x['closeThrough'] != month_end(day).isoformat()
        or x['ranking'] != [[r['name'],r['score']] for r in rows]):
        raise ValueError('Invalid snapshot')
    return issued.strftime('%Y-%m-%d %H:%M:%S'), issued.date()==day


def target(end, provider, key, stop):
    # Confirm every remaining calendar date. Never use next-month prices.
    last = month_end(end)
    prev = end.replace(day=1)-timedelta(days=1)
    if end==last:
        return last
    if (last-end).days>10:
        return prev
    rows = provider('trade_cal','cal_date,is_open',exchange='SSE',
                    start_date=key(end+timedelta(days=1)),end_date=key(last))
    dates = [key(end+timedelta(days=i+1)) for i in range((last-end).days)]
    if sorted(r['cal_date'] for r in rows)!=dates or any(str(r['is_open']) not in ('0','1') for r in rows):
        raise stop('月末交易日历不完整，暂不生成')
    return prev if any(int(r['is_open']) for r in rows) else last
