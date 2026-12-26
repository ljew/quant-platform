export type Pair={end:string;previous:string|null;diff:(number|null)[];values:(number|null)[]}
export type Company={code:string;name:string;industry:string;pair:Pair|null}
export function intent(q:string){
  if(/买入|卖出|推荐|目标价|下单|预测|明天|明日/.test(q))return "unknown"
  if(/下跌|跌幅|冲击|压力|跌\s*\d/.test(q))return "stress"
  if(/公告|新闻/.test(q))return "events"
  if(/持仓|组合/.test(q)&&/基本面|盈利|恶化|走弱|财务/.test(q))return "weak"
  if(/行业/.test(q)&&/低估|便宜|盈利改善/.test(q))return "industry"
  if(/轮动|行业排名|行业强弱/.test(q))return "rotation"
  if(/\d{6}|估值|投资逻辑|利润|财报|趋势|基本面|季度|盈利|分析/.test(q))return "stock"
  return "unknown"
}
export function stress(q:string,weights:[string,number][],total:number){
  const hits=[...q.matchAll(/(\d+(?:\.\d+)?)\s*[%％]/g)]
  const names=weights.filter(([n])=>q.includes(n)||(n==="医药生物"&&q.includes("医药")))
  if(names.length!==1||hits.length!==1||/[+\-－.]\s*\d+(?:\.\d+)?\s*[%％]/.test(q.replace(/\d+\.\d+/g,"1"))||/和|以及|、|同时|上涨/.test(q))return null
  const loss=Number(hits[0][1])/100
  if(loss<=0||loss>1)return null
  const [name,weight]=names[0]
  return {name,weight,loss,impact:weight*loss,money:weight*loss*total}
}
export function worsened(pair:Pair|null){
  if(!pair||pair.diff.filter(x=>x!=null).length<2)return null
  return pair.diff.filter(x=>x!=null&&x<0).length>=2
}
