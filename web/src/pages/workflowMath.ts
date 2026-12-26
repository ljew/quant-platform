import {type Role,teams,modelRoles} from "./dispatch.ts"
import {cap} from "./executionMath.ts"
export type Plan={steps:Role[];goal:string;budget:number;layout:string;hours:number;index:string;serial:boolean}
export type Flow=Plan & {name:string;code:string;sector:string;shock:string;drop:number}
export const sources:Record<Role,string>={
  market:"指数行情快照",wire:"平台资讯库",stock:"财报与经营现金流",valuation:"历史 PE、PB 及分位",
  rotation:"申万一级日线",industry:"行业估值与盈利快照",weak:"持股与同期财报",events:"持股与公告标签",stress:"本次组合行业权重"
}
export const layouts=["要点简报","证据详报","风险清单"]
export const goals=["综合复核","增长质量","相对估值","行业趋势","反方审查","多空辩论"]
const base=(steps:Role[],goal:string,layout=0):Plan=>({steps,goal,layout:layouts[layout],hours:24,index:"四大指数",budget:0,serial:true})
export const presets:Record<string,Plan>={
  "开盘前研究":base(["wire","market","rotation"],"综合复核"),
  "收盘复盘":base(["market","rotation","industry","wire"],"行业趋势",1),
  "个股深度研究":base(["stock","valuation","industry"],"增长质量",1),
  "行业轮动研究":base(["rotation","industry","market"],"多空辩论",1),
  "持仓风险排查":base(["weak","events","stress"],"反方审查",2)
}
export function validPlan(p:Plan){
  return !!p&&Array.isArray(p.steps)&&p.steps.length>0&&new Set(p.steps).size===p.steps.length&&p.steps.every(k=>Object.hasOwnProperty.call(teams,k))&&
    goals.includes(p.goal)&&layouts.includes(p.layout)&&[12,24,48].includes(p.hours)&&["四大指数","沪深300"].includes(p.index)&&
    typeof p.serial==="boolean"&&Number.isInteger(p.budget)&&p.budget>=0&&p.budget<=12
}
export function need(p:Plan,retry=false){
  const n=p.steps.filter(r=>modelRoles.includes(r)).length
  return n?cap(n,p.goal==="多空辩论",retry):0
}
export function check(f:Flow,canUse:boolean,industries:string[]){
  if(!validPlan(f))return "至少选择一步，单轮模型调用上限须为 0 至 12 的整数。"
  if(f.steps.some(r=>r==="stock"||r==="valuation")&&!/^\d{6}$/.test(f.code))return "请输入六位股票代码。"
  if(f.steps.some(r=>["weak","stress","events"].includes(r))&&!canUse)return "请先从组合管理带入个人摘要。示例组合不参与工作流。"
  if(f.steps.includes("stress")&&(!industries.includes(f.shock)||!(f.drop>0&&f.drop<=100)))return "请选择持仓行业并输入大于 0、不超过 100 的跌幅。"
  return ""
}
export function reportTitle(f:Flow){
  return [(f.sector?"【"+f.sector+"】":"")+f.name,f.code,f.shock?f.shock+"下跌 "+f.drop+"%":""].filter(Boolean).join("，")
}
export function order<T>(list:T[],from:number,by:number){
  const arr=list.slice(),to=from+by
  if(to>=0&&to<arr.length&&from>=0&&from<arr.length)[arr[to],arr[from]]=[arr[from],arr[to]]
  return arr
}
