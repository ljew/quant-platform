import type {Tools23} from "./tools23"
import {get,newsApi} from "../api/client"
import {teams,type Role} from "./dispatch"
import type {Answer} from "./AssistantPage"
import type {Flow} from "./workflowMath"
import type {Run} from "./Studio"
import {today} from "./memoryMath"

export async function supplement(r:Role,f?:Flow,tools?:Tools23):Promise<Answer>{
  const query=tools?.query??get
  if(r==="wire"){
    const hours=f?.hours??24
    const result=await (tools?.feedItems??newsApi.feedItems)({hours,limit:30})
    const list=result.items.filter(x=>x.published_at&&x.published_at.slice(0,10)<=today()).sort((a,b)=>b.published_at!.localeCompare(a.published_at!)).slice(0,8)
    return {title:"近期资讯 · "+list.length+" 条",detail:"按接口发布时间排序，仅作线索，需核对原文。未命中可能是覆盖不足。",
      source:"平台资讯库 · 请求近 "+hours+" 小时 · 最新 "+(list[0]?.published_at||"缺失"),
      links:list.map(x=>({text:x.title,url:/^https?:\/\//i.test(x.url)?x.url:"#news"})),
      heading:["发布时间","来源","标题"],rows:list.map(x=>[x.published_at!,x.source_label||"—",x.title])}
  }
  const symbols=[["sh000001","上证指数"],["sz399001","深证成指"],["sz399006","创业板指"],["sh000300","沪深300"]].filter(x=>f?.index!=="沪深300"||x[0]==="sh000300")
  const data=await query<{symbol:string;price:number|null;change_pct:number|null;updated_at:string|null}[]>("/market/quote?symbols="+symbols.map(x=>x[0]).join(","))
  let valid=0
  const rows=symbols.map(([id,label])=>{
    const q=data.find(x=>x.symbol?.toLowerCase()===id)
    if(!q?.price||q.price<0||!q.updated_at||q.updated_at.slice(0,10)>today())return [label,"—","—","日期或点位无效"]
    valid++
    return [label,q.price.toFixed(2),q.change_pct==null?"—":q.change_pct.toFixed(2)+"%",q.updated_at]
  })
  if(!valid)throw Error("没有可核对日期的指数点位。")
  return {title:"指数快照 · "+valid+" / "+symbols.length,detail:"按接口更新时间展示，未确认正式收盘。历史快照不能代表当日行情。",source:"Quant 指数行情 · "+[...new Set(rows.map(r=>r[3]))].join("、"),heading:["指数","点位","涨跌幅","更新时间"],rows}
}
export function report(run:Run){
  const f=run.flow!
  const risk=f.layout==="风险清单",short=f.layout==="要点简报"
  const notes=run.pieces.map(p=>{
    const a=p.answer
    const check=!a?"待补数据":p.role==="stress"?"情景冲击":p.role==="weak"?"盈利变化":"核查依据"
    return [(risk?"【"+check+"】":"")+teams[p.role]+" · "+(p.error||a?.title||"未执行"),
      a?.detail, a?.heading?.join(" | "),...a?.rows?.slice(0,short?3:undefined).map(x=>x.join(" | "))??[],
      short&&a?.rows&&a.rows.length>3?"仅列前三行，完整结果见研究底稿。":"",
      ...(!short?a?.links?.map(l=>l.text+" "+l.url)??[]:[]),a?.source].filter(Boolean).join("\n")
  })
  const gaps=[run.reviewError,...run.review?.checks??[],...run.pieces.filter(p=>p.error).map(x=>teams[x.role]+" · "+x.error)].filter(Boolean)
  return [run.q+" · "+f.layout,run.time+" · "+(f.serial?"顺序":"并行")+" · 模型调用上限 "+f.budget+" 次",
    risk?"优先核对："+(gaps.join(" / ")||"核对持仓日期、行业穿透与情景假设。"):"",
    run.review?.summary?.text,run.review?.summary?.counter,...notes,!risk&&gaps.length?"复核提示　"+gaps.join(" / "):""].filter(Boolean).join("\n\n")
}
