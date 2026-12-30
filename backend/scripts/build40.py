"""Extract only the original thirty SW series, without filling any dates."""
import json,sys,hashlib
from pathlib import Path

if __name__=='__main__':
    dates,names,_,rows=json.loads(Path(sys.argv[1]).read_text())[6]
    lines=[','.join(['date']+names[1:])]
    for d,row in zip(dates,rows,strict=True):
        if '2015-02-27'<=d<='2026-12-14':
            lines.append(','.join([d]+[str(r[1]) for r in row[1:]]))
    data=('\n'.join(lines)+'\n').encode()
    with Path(sys.argv[2]).open('xb') as out:
        out.write(data)
    print(hashlib.sha256(data).hexdigest())
