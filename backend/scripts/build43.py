import csv,json,sys,hashlib
from pathlib import Path
d=json.loads(Path(sys.argv[1]).read_text())
path=Path(sys.argv[2])
with path.open('x') as f:
 w=csv.writer(f,lineterminator='\n')
 w.writerow(['date','industry','revision','high'])
 for t in sorted(set(d[9])|set(d[11])):
    if not '2018-03'<=t<='2026-11-30':continue
    A=d[9].get(t,[None]*30)
    H=d[11].get(t,{}).get('rows',[None]*30)
    assert len(A)==len(H)==len(d[6][1])-1==30
    for name,x,y in zip(d[6][1][1:],A,H):
        w.writerow([t,name,x[0] if x else None,y[3] if y else None])
print(hashlib.sha256(path.read_bytes()).hexdigest())
