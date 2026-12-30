"""Compare aggregate inputs, missing flags and final scores against R21."""
import json
import sys
from app.factor33 import market,matrix
from app.score32 import score


def verify(d,archive):
    dates,names,_,records=d[6]
    if names[1:]!=archive['names'][:30]:
        raise ValueError('行业顺序不一致')
    count=flags=0
    max_score=max_factor=0
    for month in archive['months']:
        t=month['date']
        j=dates.index(t)
        raw=[]
        for i in range(30):
            series=[r[i+1][1:3]+r[i+1][4:6] for r in records[j-240:j+1]]
            raw.append(market(series)+d[7][t][i][:3]+d[9][t][i][:2]+[d[11][t]['rows'][i][3]])
        values,miss=matrix(raw,strict=False)
        scores=score(values)
        if sorted(b['id'] for b in month['rows'])!=list(range(30)):
            raise ValueError('行业编号不完整')
        for b in month['rows']:
            i=b['id']
            count+=1
            flags+=miss[i]!=b['miss']
            max_score=max(max_score,abs(scores[i]-b['s']))
            max_factor=max(max_factor,max(abs(x-y) for x,y in zip(values[i],b['f'],strict=True)))
    print('行业月记录',count,'缺失标记差异',flags,'最大总分误差',max_score,'最大分项误差',max_factor)
    if not count or flags or max_score>1e-9 or max_factor>5.0001e-6:
        raise SystemExit(1)


if __name__=='__main__':
    with open(sys.argv[1]) as src, open(sys.argv[2]) as archive:
        verify(json.load(src),json.load(archive))
