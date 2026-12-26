export const teams={
  stock:"公司研究",valuation:"估值分析",rotation:"行业轮动",industry:"行业筛选",
  weak:"持仓体检",stress:"风险测算",events:"公告跟踪",market:"市场观察",wire:"资讯研究"
}
export type Role=keyof typeof teams
export const modelRoles:Role[]=["stock","valuation","rotation","industry"]
export function dispatch(text:string,last=""){
  const q=text.trim()
  if(/买入|卖出|下单|目标价|推荐|预测|明天|明日/.test(q))return []
  const results=new Set<Role>()
  const personal=/持仓|组合|持股/.test(q)
  const screening=/行业/.test(q)&&/低估|便宜|盈利改善|筛选/.test(q)
  const named=/\d{6}|博瑞医药|个股|公司/.test(q)
  if(/轮动|行业排名|行业强弱|领涨|强势行业|板块排名/.test(q))results.add("rotation")
  if(screening)results.add("industry")
  if(/下跌|跌幅|冲击|压力|跌\s*\d/.test(q))results.add("stress")
  if(personal&&/体检|基本面|风险|盈利|财务|走弱|恶化/.test(q))results.add("weak")
  if(/公告|新闻/.test(q)&&!named)results.add("events")
  if((named||(!personal&&!screening&&(!results.size||last)))&&!/公告|新闻/.test(q)){
    const v=/估值|市盈率|市净率|PE|PB/i.test(q)
    if(/基本面|盈利|现金流|利润|财报|季度|业绩|逻辑|分析|研究|深度/.test(q)||(!v&&named))results.add("stock")
    if(v||/深度|全面/.test(q))results.add("valuation")
  }
  return [...results]
}
export function scenario(q:string){
  return q.split(/[，,；;。！？]/).find(s=>/下跌|冲击|跌幅|跌\s*\d/.test(s)&&/%|％/.test(s))??q
}
