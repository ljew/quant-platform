import type {Sector} from "./cockpitMath"
export type Result={state:string;count?:number;stock?:number;market?:number;start?:string;end?:string}
export type Ticket={case21?:{tag:string;bull:string;bear:string;test:string;trend:string;style:string;summary?:string;counter?:string};day:string;row:Sector;asOf:string;side:number;result?:Result;note?:string}
export const prefix="quant.obs12."
export const today=()=>new Date(Date.now()+28800000).toISOString().slice(0,10)
export const pct=(x:number)=> (100*x).toFixed(2)+"%"
export function outcome(x:Ticket){
  const r=x.result
  if(r?.state!=="已到期"||!Number.isFinite(r.stock)||!Number.isFinite(r.market))return ""
  const diff=(r.stock!-r.market!)*x.side
  return Math.abs(diff)<1e-10?"持平":diff>0?"命中":"未中"
}
export const key=(x:Ticket)=>prefix+x.day+x.row.name

export type Watch={code:string;name:string;industry:string}
export type Profile={watch:Watch[];risk:string;tags:Record<string,string>;closed:Record<string,string>}
export const storage="quant.profile13"
export const empty:Profile={watch:[],risk:"均衡",tags:{},closed:{}}
export const risks:Record<string,string>={"谨慎":"反方审查","均衡":"多空辩论","积极":"增长质量"}
export function score(list:Ticket[]){
  const hits=list.filter(t=>outcome(t)==="命中").length
  const misses=list.filter(t=>outcome(t)==="未中")
  const flat=list.filter(t=>outcome(t)==="持平").length
  const n=hits+misses.length
  return {n,hits,misses,flat,pending:list.length-n-flat,rate:n?(100*hits/n).toFixed(1)+"%":"—"}
}
export function readProfile():Profile{
  const raw=localStorage.getItem(storage)
  if(!raw)return empty
  const p=JSON.parse(raw)
  if(!Array.isArray(p.watch)||!p.watch.every((w:Watch)=>typeof w?.code==="string"&&typeof w.name==="string"&&typeof w.industry==="string")||
    !Object.hasOwnProperty.call(risks,p.risk)||!p.tags||!p.closed)throw Error()
  return p
}
