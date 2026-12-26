import type {Run} from "./Studio"
import type {Entry} from "./Archive"
import type {Sector,Summary} from "./cockpitMath"
import type {Watch} from "./memoryMath"

export function recent(date:string,day:string){
  const days=(Date.parse(day)-Date.parse(date))/86400000
  return days>=0&&days<=7
}
export function leaders(rows:Sector[],period:number,mode:string,watch:Watch[]){
  const group=new Set(watch.map(w=>w.industry))
  return rows.filter(r=>Number.isFinite(r.returns[period])&&(mode!=="关注"||group.has(r.name)))
    .sort((a,b)=>(mode==="落后"?1:-1)*(a.returns[period]!-b.returns[period]!))
}
export function agenda(rows:Entry[],closed:Record<string,string>,day:string){
  const list=rows.filter(r=>r.due&&!closed[r.id]).sort((a,b)=>a.due.localeCompare(b.due))
  return {list,due:list.filter(e=>e.due<=day).length}
}
export function exposure(s:Summary|undefined,day:string){
  if(!s||s.demo)return null
  const parts=s.weights.filter(([,w])=>Number.isFinite(w)&&w>0).sort((a,b)=>b[1]-a[1])
  return {parts,valid:recent(s.asOf,day)&&recent(s.query,day),asOf:s.asOf,beta:s.beta,unknown:s.unknown}
}
export function taskKey(w:Watch){return w.code||w.name}
export function tasks(pinned:Watch[],other:Watch[]){
  const result:Watch[]=[]
  const ids=new Set<string>()
  for(const w of [...pinned,...other]){
    if(!ids.has(taskKey(w))){ids.add(taskKey(w));result.push(w)}
  }
  return result
}
export function phase(r:Run){
  if(r.reviewError)return "复核请求失败"
  if(r.review?.calls)return r.review.partial||!r.review.summary?"模型结果不完整":"模型已汇总"
  const n=r.pieces.filter(p=>p.answer).length
  return !n?"未取得数据":n<r.pieces.length?"部分数据":"本地已查询"
}
