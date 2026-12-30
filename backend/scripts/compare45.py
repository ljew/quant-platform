from app.routers import rotation as r
from pathlib import Path
import csv
import sys
r.score_folder=lambda:Path(sys.argv[1])
with open(sys.argv[2],'x',encoding='utf-8-sig') as out:
 w=csv.writer(out)
 w.writerow(['成交日序号','开始','截止','模型','单边bp','年化%','最大回撤%','跑赢窗口','窗口数','跑赢率%','同仓位基准年化%','超额百分点','黄金改国债年化%','黄金年化增量百分点','黄金对回撤改善百分点','黄金直接盈亏占初始资金%','峰值日','谷底日','行业回撤贡献百分点','国债回撤贡献百分点','黄金回撤贡献百分点','费用回撤贡献百分点','平均股票目标%','平均黄金目标%','平均现金目标%', '改变期数','估算波动超过10%期数','总期数'])
 for delay in (0,1):
  for year in ('2018','2020','2023'):
   h=r.select45(year,delay)
   if 'issue' in h: raise RuntimeError(h)
   for m in h['models']:
    for a in m['runs']:
     pct=lambda v:round(v*100,4)
     row=[delay+1,h['start'],h['end'],m['name'],a['bp'],pct(a['annual']),pct(a['dd']),a['wins'],a['n'],pct(a['wins']/a['n']),pct(m['base']),pct(a['excess'])]
     row+=[pct(a[k]) for k in ['noGold','goldEdge','ddEdge','goldGain']]
     row+=[a['worst']['start'],a['worst']['end']]+[pct(v) for v in a['worst']['parts'].values()]
     row+=[pct(sum(o[k] for o in m['orders'])/len(m['orders'])) for k in ('equity','gold','cash')]
     row.extend([m['changed'],m['active'],len(m['orders'])])
     w.writerow(row)
     if year=='2018' and not delay or a['bp']==5:print(*row[:12],*(row[12:] if year=='2018' and not delay else []))
