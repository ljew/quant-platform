import type {Entry} from "./Archive"
import type {Summary,Sector} from "./cockpitMath"
import type {Company} from "./askMath"
import {type Profile,type Ticket,type Watch,key,outcome,pct} from "./memoryMath.ts"

export type Feed={quality?:{ok:boolean};asOf:string;previous?:string;rows:Sector[]}
export const metrics={revenue:"营收同比",profit:"净利同比",roe:"ROE",rank:"行业排名"}
export type Metric=keyof typeof metrics
export type Rule={metric:Metric;limit:number;base:string}
export type Item={kind:string;title:string;detail:string;date:string;watch?:Watch;archive?:Entry}
const series:Metric[]=["revenue","profit","roe"]
const fresh=(day:string,stamp:string,limit=7)=>{
  const age=(Date.parse(day)-Date.parse(stamp))/86400000
  return age>=0&&age<=limit
}
export function scan(day:string,profile:Profile,archives:Entry[],tickets:Ticket[],feed?:Feed,companies?:Company[],summary?:Summary){
  const items:Item[]=[],gaps:string[]=[]
  const held=summary&&!summary.demo?summary:undefined
  const byCode=new Map(companies?.map(c=>[c.code,c]))
  const sectors=new Map(feed?.rows.filter(r=>r.rank!=null&&r.delta!=null).map(r=>[r.name,r]))
  const usable=!!feed&&fresh(day,feed.asOf)&&sectors.size===31
  if(!usable)gaps.push("行业日期超过 7 天、异常或覆盖不足 31 个，暂停排名信号")
  const portfolio=held&&fresh(day,held.asOf)&&fresh(day,held.query)?held:undefined
  if(!portfolio)gaps.push(held?"组合日期过旧或异常，暂停持仓检查":"未带入个人组合，跳过持仓检查")
  const active=archives.filter(a=>!profile.closed[a.id])
  const watched=new Set([...profile.watch.filter(w=>w.code).map(w=>w.code),...portfolio?.codes??[]])
  const targets=new Set([...profile.watch.map(w=>w.industry),...portfolio?.weights.map(x=>x[0])??[]])
  let skipped=0,waiting=0,checked=0
  for(const a of active){
    const rule=a.rule
    const sector=a.run.sector
    const company=byCode.get(a.code)
    const target=company|| (sector?{name:sector,industry:sector,code:""}:undefined)
    let hit=false
    if(rule){
      const rank=rule.metric==="rank"
      const stamp=rank?feed?.asOf:company?.pair?.end
      const value=rank?sectors.get(sector||"")?.rank:company?.pair?.values[series.indexOf(rule.metric)]
      if(!stamp||value==null||!Number.isFinite(value)||(rank?!usable:!fresh(day,stamp,200))||stamp<rule.base)skipped++
      else if(stamp===rule.base)waiting++
      else{
        checked++
        if(rank?value>rule.limit:value<rule.limit){
          hit=true
          items.push({kind:"条件触发",title:(company?.name||sector)+" · "+metrics[rule.metric]+" "+(rank?"第 "+value+" 名":value.toFixed(2)+"%"),
            detail:(rank?"超出前 "+rule.limit+" 名":"低于 "+rule.limit+"%")+"，归档基准 "+rule.base+"。"+(a.counter||a.thesis||"请复核原始判断。"),date:stamp,archive:a,watch:target})
        }
      }
    }
    if(!hit&&a.due&&a.due<=day)items.push({kind:"到期复核",title:a.run.q,date:a.due,detail:a.counter||a.thesis||"请核对原始证据。",archive:a,watch:target})
  }
  if(skipped)gaps.push(skipped+" 条条件缺少有效数据，未判定")
  if(portfolio){
    if(portfolio.unknown>=.1)items.push({kind:"持仓风险",title:"未穿透占比 "+pct(portfolio.unknown),date:portfolio.asOf,detail:"未穿透部分达到 10%，请检查基金披露和行业映射。"})
    for(const [name,weight] of portfolio.weights){
      const delta=usable?sectors.get(name)?.delta:null
      if(weight>=.25||(weight>=.1&&delta!=null&&delta<=-5))items.push({kind:"持仓风险",title:name+" · 占比 "+pct(weight),date:portfolio.asOf,
        detail:(weight>=.25?"行业权重达到 25%。":"")+(delta!=null&&delta<=-5?"截至 "+feed?.asOf+" 排名下降 "+(-delta)+" 位。":"")+"核对集中度与穿透口径。",watch:{name,industry:name,code:""}})
    }
  }
  for(const code of watched){
    const company=byCode.get(code),p=company?.pair
    if(!company||!p||!fresh(day,p.end,200)||!p.previous){gaps.push(code+" 缺少近 200 天内的可比财报");continue}
    const prior=archives.find(a=>a.code===code&&a.run.review?.evidence.F1)?.run.review?.evidence.F1
    const changes=series.flatMap((m,i)=>{
      const v=p.diff[i]
      return v!=null&&Number.isFinite(v)&&Math.abs(v)>=(i===2?2:10)?[metrics[m]+(v>0?"提高":"下降")+Math.abs(v).toFixed(1)+" 个百分点"]:[]
    })
    const update=prior&&p.end>prior.date?"归档报告期 "+prior.date+" 已更新。":""
    if(changes.length||update)items.push({kind:"公司变化",title:company.name+" · "+code,date:p.end,detail:update+(changes.length?"较 "+p.previous+"，"+changes.join("，")+"。":"")+"请核实公告与累计口径。",watch:company})
  }
  if(usable)for(const name of targets){
    const r=sectors.get(name)
    if(!r||r.delta==null||Math.abs(r.delta)<5)continue
    items.push({kind:"行业异动",title:name+" · "+(r.delta>0?"上升 ":"下降 ")+Math.abs(r.delta)+" 位",date:feed.asOf,detail:"20 日涨幅排名，近 5 个交易日从第 "+(r.rank!+r.delta)+" 名变为第 "+r.rank+" 名。核对估值与盈利是否支持。",watch:{name,industry:name,code:""}})
  }
  const causes=new Map<string,Ticket[]>()
  for(const t of tickets){
    const tag=profile.tags[key(t)]
    if(!tag||outcome(t)!=="未中"||!targets.has(t.row.name))continue
    const k=t.row.name+" · "+tag
    causes.set(k,[...causes.get(k)??[],t])
  }
  for(const [title,list] of causes)if(list.length>=2){
    const name=list[0].row.name
    items.push({kind:"重复误判",title,date:list.map(t=>t.day).sort().reverse()[0],detail:"同一行业有 "+list.length+" 次未命中被手动标注为此原因。复核上次遗漏的反证，重叠窗口可能重复。",watch:{name,industry:name,code:""}})
  }
  return {items,gaps,checked,waiting,skipped}
}
