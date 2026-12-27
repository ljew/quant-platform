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

// Use the platform's industry names, never substitute a different sector for a company.
export function planQuestion(text:string,last:string,names:string[]){
  const q=text.trim()
  const base=dispatch(q,last)
  const plain={roles:base,sector:"",lookup:false,issue:""}
  if(!q||/买入|卖出|下单|目标价|推荐|预测|明天|明日|持仓|组合|持股|压力|冲击|跌\s*\d/.test(q))return plain
  const hits=names.filter(n=>{
    const i=q.indexOf(n)
    if(i<0)return false
    const before=q.slice(0,i)
    return (!before||/(研究|分析|对比|复核|看|查|一下|和|与|及|比|是|说|请问|[\s，、：:【])$/.test(before))&&!/公司|股份|集团/.test(q.slice(i+n.length,i+n.length+2))
  })
  if(hits.length>1)return {...plain,issue:"一次先核对一个行业，请保留一个行业名称。"}
  const peer=/所属行业|同行业|行业对比|行业相比|跑赢行业|跑输行业|相对行业|对比行业/.test(q)
  const follow=!!last&&/^(它|这家|该股|那它|所属行业|同行业|跑赢行业|相对行业)/.test(q)
  if(peer||(/行业轮动/.test(q)&&base.some(r=>r==="stock"||r==="valuation")&&/\d{6}|博瑞医药/.test(q))){
    const roles:Role[]=["stock"]
    if(base.includes("valuation"))roles.push("valuation")
    if(base.includes("industry"))roles.push("industry")
    return {...plain,roles,lookup:true}
  }
  if(hits.length===1&&!/\d{6}|博瑞医药|综合复核|综合分析|综合研究/.test(q)){
    const roles:Role[]=["rotation"]
    if(/估值|市盈率|盈利|便宜|低估/.test(q))roles.push("industry")
    return {...plain,roles,sector:hits[0]}
  }
  if(/大盘|上证指数|深证成指|沪深300|创业板指/.test(q)&&!base.length)return {...plain,roles:["market"] as Role[]}
  if(!base.length&&!follow&&/怎么样|怎么看|如何|走强|走弱/.test(q))return {...plain,roles:["stock"] as Role[]}
  return plain
}

export function comparePeer(x:{day:string;name:string;stock:number;sector:number}|undefined,sector:string,day?:string,ret?:number|null,period=20){
  if(!x||!day||ret==null||![ret,x.stock,x.sector].every(Number.isFinite))return "缺少可比数据，暂不判断相对表现"
  if(x.day.replace(/-/g,"")!==day.replace(/-/g,"")||Math.abs(ret-x.sector)>1e-6)return "日期或行业收益不一致，暂不比较"
  const diff=(x.stock-x.sector)*100
  const change=Math.abs(diff)<.005?"与"+sector+"基本持平":(diff>0?"跑赢":"跑输")+sector+" "+Math.abs(diff).toFixed(2)+" 个百分点"
  return x.name+"近 "+period+" 日"+change+" · "+day
}

// Only a period-only follow-up may inherit the last verified subject.
export function periodQuestion(raw:string,prior?:{code?:string;sector?:string}){
  const q=raw.trim()
  const hits=Array.from(q.matchAll(/(\d+)\s*(?:个)?(?:交易)?[日天]/g))
  const period=Number(hits[0]?.[1]??20)
  const only=/^(?:那|再看|换成|改成|看)?\s*(?:近|最近|过去)?\s*\d+\s*(?:个)?(?:交易)?[日天](?:的)?(?:呢|如何|怎么样)?[？?。]?$/.test(q)
  const text=only&&prior?.code?prior.code+" 近"+period+"日跑赢所属行业了吗？":
    only&&prior?.sector?prior.sector+"近"+period+"日行业轮动排名":q
  const issue=hits.length>1||![5,20,60,120].includes(period)?"请一次选择 5、20、60 或 120 个交易日中的一个周期。":
    only&&text===q?"请先指定行业，或输入公司名称与所属行业对比。":""
  return {text,period,issue,only}
}
