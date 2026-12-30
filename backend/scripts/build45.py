import csv,json,sys,hashlib
from datetime import date,timedelta
from pathlib import Path
d=json.loads(Path(sys.argv[1]).read_text())
out=Path(sys.argv[2])
with out.open('x') as f:
    w=csv.writer(f,lineterminator='\n')
    w.writerow(['signal','industry','report','flowStart','flowEnd','revision','large','positive','breadth'])
    for t in sorted(d[11]):
        if not '2018-04'<=t<'2026-12': continue
        b=d[11][t]
        assert b['days']==5 and b['start']<b['end']<t
        for n,x,y in zip(d[6][1][1:],d[9][t],b['rows'],strict=True):
            rev=x[1] if x else None
            stamp=x[-1] if x else None
            if rev is not None:
                assert date.fromisoformat(stamp)<=date.fromisoformat(t)-timedelta(days=2),(t,n,stamp)
            w.writerow([t,n,stamp,b['start'],b['end'],rev,*y[:3]])
print(hashlib.sha256(out.read_bytes()).hexdigest())
