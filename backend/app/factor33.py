"""Point-in-time filters for the local monthly research snapshot."""
from collections import defaultdict
from datetime import date, timedelta
from statistics import median, fmean
from math import log, isfinite
from app.score32 import z


def number(x):
    try:
        if isfinite(float(x)):
            return float(x)
    except (ValueError, TypeError):
        pass


def unique(values):
    s = {number(v) for v in values} - {None}
    return s.pop() if len(s) == 1 else None


def members(rows, signal):
    groups = defaultdict(set)
    for r in rows:
        if r['in_date'] and r['in_date'] <= signal and (not r['out_date'] or r['out_date'] > signal):
            groups[r['ts_code']].add(r['l1_code'])
    return {k: next(iter(v)) for k, v in groups.items() if len(v) == 1}


def financial(rows, day):
    first = {}
    for r in rows:
        d, period = r['ann_date'], r['end_date']
        if not d or not period or period > d or date.fromisoformat(d) >= day:
            continue
        k = r['ts_code'], period
        if k not in first or d < first[k][0]:
            first[k] = d, []
        if first[k][0] == d:
            first[k][1].append(r)
    recent = {}
    for (stock, p), (d, _) in first.items():
        if (day-date.fromisoformat(d)).days <= 200:
            recent[stock] = max(recent.get(stock,''), p)
    for stock, p in recent.items():
        prior = str(int(p[:4])-1)+p[4:]
        rows = first[stock,p][1]
        a = unique(r['q_roe'] for r in rows)
        b = unique(r['q_roe'] for r in first.get((stock,prior), ('',[]))[1])
        yield stock, (None if None in (a,b) else a-b,
                      unique(r['or_yoy'] for r in rows), unique(r['q_profit_yoy'] for r in rows))


def revisions(rows, day):
    latest = {}
    for r in rows:
        org = ''.join((r['org_name'] or '').split())
        if not org or r['quarter'] != f'{day.year}Q4' or not r['report_date']:
            continue
        age = (day-date.fromisoformat(r['report_date'])).days-2
        if not 0 <= age < 270:
            continue
        windows = latest.setdefault((r['ts_code'],org), {})
        k = age >= 90
        if k not in windows or age < windows[k][0]:
            windows[k] = age, []
        if age == windows[k][0]:
            windows[k][1].append(r['np'])
    changes = defaultdict(list)
    for (stock, org), pair in latest.items():
        if len(pair) == 2:
            a, b = (unique(pair[k][1]) for k in (False,True))
            if b and a is not None:
                changes[stock].append((a-b)/abs(b))
    return changes


def aggregate(stocks, fin, changes, prices):
    def mid(i):
        v = [fin[s][i] for s in stocks if s in fin and fin[s][i] is not None]
        return round(median(v), 6) if len(v) >= max(5,.4*len(stocks)) else None
    pairs = [changes[s] for s in stocks if changes.get(s)]
    a = [None,None]
    if len(pairs) >= 5 and sum(map(len,pairs)) >= 10:
        a = [round(fmean(fmean((x>.01)-(x<-.01) for x in xs) for xs in pairs),6),
             round(fmean(median(max(-.5,min(.5,x)) for x in xs) for xs in pairs),6)]
    highs = []
    for s in stocks:
        v = [p.get(s) for p in prices]
        if len(v)==13 and all(x and x>0 for x in v):
            highs.append(v[-1]>max(v[:-1]))
    h = round(fmean(highs),8) if len(highs)>=max(5,.5*len(stocks)) else None
    return [mid(i) for i in range(3)]+a+[h]


def market(series):
    if len(series)!=241 or any(not c or c<=0 or v is None or v<0 for c,v,_,_ in series):
        raise ValueError('日线不足')
    r = [(log(row[0]/series[i][0]),row[1]) for i,row in enumerate(series[1:])]
    out = []
    for h in (120,240):
        block = r[-h:]
        m = fmean(v for x,v in block)
        if not m:
            raise ValueError('成交量不足')
        out.extend([sum(x for x,v in sorted(block,key=lambda p:abs(p[0]))[:int(.95*h)]),
                    sum(x*min(3,v/m) for x,v in block)])
    def proxy(row):
        _,_,pe,pb = row
        if pe and pb and min(pe,pb)>0:
            return pb/pe
    a,b = proxy(series[-1]),proxy(series[-121])
    return out+[None if None in (a,b) else a-b]


def matrix(raw, strict=True):
    cols = list(zip(*raw,strict=True))
    def rank(col):
        valid = [v for v in col if v is not None]
        if strict and len(valid)<2:
            raise ValueError('有效截面不足')
        return z([sum((x>y)-(x<y) for y in valid) if x is not None else 0 for x in col])
    def group(vs):
        return z(list(map(sum,zip(*vs))))
    p,n1,n2,n3,a1,a2,h = map(rank,cols[4:])
    values = list(zip(group(map(z,cols[:4])),p,group([n1,n2,n3]),group([a1,a2]),h))
    miss = ['0'+''.join(str(int(None in block)) for block in [r[4:5],r[5:8],r[8:10],r[10:]]) for r in raw]
    return values,miss
