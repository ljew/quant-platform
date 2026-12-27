import type {Sector} from "./cockpitMath"
import {pct} from "./memoryMath.ts"
export const groups=["全部","加速","修复","转弱","延续","观察"]
const growth=["计算机","电子","通信","电力设备","国防军工"]
const defensive=["公用事业","银行","食品饮料","交通运输","医药生物"]
export function judge(r:Sector){
  const five=r.returns[5]!,month=r.returns[20]!,delta=r.delta!
  const earlier=(1+month)/(1+five)-1
  const pace=(1+earlier)**(1/3)-1
  const tag=five<0&&delta<=-5?"转弱":five>0&&earlier<=0&&delta>=5?"修复":
    earlier>0&&five>pace&&delta>=5?"加速":month>0&&five>0&&r.above&&r.rank!<=10?"延续":"观察"
  const bull=[five>0?"近 5 日上涨 "+pct(five):"",delta>0?"排名上升 "+delta+" 位":"",r.above?"站上 120 日均线":""].filter(Boolean)
  const bear=[five<=0?"近 5 日未上涨":"",delta<0?"排名下降 "+(-delta)+" 位":"",!r.above?"未站上 120 日均线":"",five<=pace?"短期速度未超过前段":"",earlier<=0?"此前 15 日未上涨":""].filter(Boolean)
  const test=tag==="转弱"?"排名回升至少 5 位且近 5 日转正":tag==="修复"?"近 5 日涨幅回落至零或以下":tag==="加速"?"近 5 日涨幅降至此前 15 日等效速度以下":tag==="延续"?"跌出前十或回落至 120 日均线及以下":"下次复核排名与趋势是否同向"
  return {tag,pace,bull:bull.join("，")||"暂无同向价格证据",bear:bear.join("，")||"仅有价格证据，盈利和估值尚待核实",test}
}
export function environment(rows:Sector[]){
  if(rows.length!==31||new Set(rows.map(r=>r.name)).size!==31||rows.some(r=>r.rank==null||r.delta==null||r.above==null||[5,20].some(w=>!Number.isFinite(r.returns[w])||r.returns[w]!<=-1)))return
  const up=rows.filter(r=>r.returns[20]!>0).length,above=rows.filter(r=>r.above).length
  const mean=(names:string[])=>{
    const matches=rows.filter(r=>names.includes(r.name))
    return matches.length===names.length?matches.reduce((sum,r)=>sum+r.returns[20]!,0)/matches.length:null
  }
  const a=mean(growth),b=mean(defensive)
  const spread=a==null||b==null?null:(a-b)*100
  return {up,above,trend:up>=21&&above>=21?"广泛走强":up<=10&&above<=10?"广泛偏弱":"趋势分化",
    style:spread==null?"样本不全":spread>1?"成长占优":spread< -1?"防御占优":"风格接近",spread,
    appetite:up-above>=6?"短期扩散":above-up>=6?"短期收缩":"广度接近",
    members:growth.join("、")+" ｜ "+defensive.join("、")}
}
