import type {Snapshot} from "./Lens46"
import type {Sector} from "./cockpitMath"

export type Mark={code:string;name:string;day:string;sector:string;edge:number|null;pe:number|null;valuation:string;report:string;published:string}
export type Story={since?:number;rolling?:number;count?:number;label:string;title:string;facts:string[];prompt:string;order:number;code?:string;day:string}
const date=(d?:string|null)=>(d||"").replace(/^(\d{4})(\d\d)(\d\d)$/,"$1-$2-$3")
const pct=(x:number)=>(x*100).toFixed(2)+"%"
const pp=(x:number)=>(x>0?"+":"")+(x*100).toFixed(2)+" 个百分点"
const iso=(d:string)=>/^\d{4}-\d\d-\d\d$/.test(d)&&Number.isFinite(Date.parse(d))
export function fresh(day:string,now:string){
 const age=(Date.parse(now)-Date.parse(day))/86400000
 return age>=0&&age<=7
}
export function snapshot(d:Snapshot):Mark{
 const curves=d.lens?.windows.find(w=>w.days===20)?.curves
 const s=curves?.[0]?.[20],i=curves?.[1]?.[20]
 return {code:d.code,name:d.name,day:date(d.asOf),sector:d.industry||"",edge:s==null||i==null?null:s-i,pe:d.pe.rank,valuation:date(d.end),report:date(d.facts[0]?.end),published:date(d.facts[0]?.published)}
}
export function valid(m:Mark){
 return m&&/^\d{6}$/.test(m.code)&&iso(m.day)&&[m.name,m.sector,m.valuation,m.report,m.published].every(x=>typeof x==="string")&&[m.pe,m.edge].every(x=>x===null||Number.isFinite(x))
}
export function compare(m:Mark,d:Snapshot,now:string):Story{
 const v=snapshot(d),facts:string[]=[]
 let since:number|undefined,countSince:number|undefined
 let title="",order=0,prompt=m.code+" 近20日跑赢所属行业了吗？"
 const flag=(n:number,t:string)=>{if(n>order){title=t;order=n}}
 const usable=v.code===m.code&&fresh(v.day,now)&&v.day>=m.day
 if(!usable)return {code:m.code,label:m.name,title:"行情日期待核对",order:0,prompt:"",day:v.day,facts:["记录日 "+m.day+"，本次行情 "+(v.day||"缺失")+"，暂停比较。"]}
 const same=v.sector&&v.sector===m.sector
 if(v.report&&iso(m.report)&&v.report>m.report&&v.published&&v.published<=now){
   flag(4,"有更新的财报");facts.push("报告期 "+m.report+" → "+v.report+"，公告 "+v.published)
   prompt=m.code+" 最新财报的盈利和现金流如何？"
 }else if(m.report&&v.report&&v.report<m.report)facts.push("财报数据早于记录，请检查来源")
 else if(!m.report||!v.report)facts.push("财报基准或本期缺失")
 if(same&&m.edge!=null&&v.edge!=null){
   if(v.day>m.day&&v.edge*m.edge<0)flag(3,v.edge>0?"由跑输转为跑赢行业":"由跑赢转为跑输行业")
   facts.push("滚动 20 日超"+v.sector+" "+pp(m.edge)+" → "+pp(v.edge))
 }else facts.push(same?"20 日序列不完整":"行业缺失或分类变化，暂停行业比较")
 if(v.day>m.day){
   const days=d.lens?.dates.map(date)??[],pos=days.indexOf(m.day)
   const count=days.length-1-pos
   const w=d.lens?.windows.find(w=>w.days>=count&&w.curves[0]&&(!same||w.curves[1]))??d.lens?.windows.find(w=>w.days>=count&&w.curves[0])
   if(pos>=0&&count>0&&w&&days[days.length-1]===v.day){
     const gain=(a:number[])=>(1+a[w.days])/(1+a[w.days-count])-1
     const [a,b]=w.curves
     if(a&&same&&b){since=gain(a)-gain(b);countSince=count}
     if(a)facts.unshift("记录后 "+count+" 日个股 "+pct(gain(a))+(same&&b?"，行业 "+pct(gain(b))+"，相差 "+pp(gain(a)-gain(b)):"，行业不可比"))
   }else facts.unshift("记录后区间超出可用行情或有缺口")
 }
 if(m.pe!=null&&v.pe!=null&&m.valuation&&v.valuation>m.valuation&&v.valuation<=now){
   facts.push("PE 分位 "+pct(m.pe)+" → "+pct(v.pe)+"（"+m.valuation+" → "+v.valuation+"）")
   if(Math.abs(v.pe-m.pe)>=.10-1e-10&&order<2){flag(2,"PE 分位变化至少 10 个百分点");prompt=m.code+" 的估值如何？"}
 }else if(v.pe==null||m.pe==null||v.valuation<m.valuation)facts.push("PE 分位缺少可比数据")
 if(!title)title=v.day===m.day?"行情尚未跨日":"未触发重点变化"
 return {label:v.name,code:m.code,title,order,prompt,day:v.day,since,count:countSince,rolling:same?v.edge??undefined:undefined,facts:["记录 "+m.day+" → "+v.day,...facts]}
}
export function sectors(rows:Sector[],day:string,now:string,watch:string[]):Story[]{
 if(!fresh(day,now)||rows.length!==31||new Set(rows.map(r=>r.name)).size!==31)return []
 return rows.filter(r=>r.rank!=null&&r.delta!=null&&Math.abs(r.delta)>=5&&Number.isFinite(r.returns[5])&&Number.isFinite(r.returns[20]))
 .sort((a,b)=>Number(watch.includes(b.name))-Number(watch.includes(a.name))||Math.abs(b.delta!)-Math.abs(a.delta!))
 .map(r=>({label:r.name,title:"20 日排名"+(r.delta!>0?"上升":"下降")+Math.abs(r.delta!)+" 位",day,order:1,
 facts:["5 个交易日前第 "+(r.rank!+r.delta!)+" → 第 "+r.rank+"，近 5 日 "+pct(r.returns[5]!)+"，近 20 日 "+pct(r.returns[20]!)],
 prompt:r.name+"近20日行业轮动排名"}))
}
