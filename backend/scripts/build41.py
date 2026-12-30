"""Extract archived R21 adjusted closes, with no interpolation or external data."""
import json,sys,hashlib
from pathlib import Path

if __name__=='__main__':
    db=json.loads(Path(sys.argv[1]).read_text())
    lines=['date,511010,518880']
    for d in db[6][0]:
        if '2018-01-01'<=d<='2026-12-14':
            bond,gold=db[3][d]
            lines.append(f'{d},{bond[1]},{gold[1]}')
    raw=('\n'.join(lines)+'\n').encode()
    with Path(sys.argv[2]).open('xb') as out:
        out.write(raw)
    print(hashlib.sha256(raw).hexdigest())
