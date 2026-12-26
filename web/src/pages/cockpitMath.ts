export type Sector={name:string;returns:Record<number,number|null>;above:boolean|null;delta:number|null;rank:number|null}
export type Summary={asOf:string;query:string;demo:boolean;beta:number|null;unknown:number;total:number;weights:[string,number][];codes:string[]}
export let current:Summary|undefined
export function publish(snapshot?:Summary){current=snapshot}

export function climate(rows:Sector[],asOf:string,day:string){
  const valid=rows.filter(r=>r.above!=null&&r.returns[20]!=null)
  const rising=valid.filter(r=>r.returns[20]!>0).length
  const above=valid.filter(r=>r.above).length
  const age=(Date.parse(day)-Date.parse(asOf))/86400000
  const ratio=(rising+above)/(2*valid.length)
  const label=valid.length<25?"覆盖不足":!(age>=0&&age<=7)?"日期待核对":
    ratio<.35?"偏高":ratio>.65?"偏低":"中等"
  return {label,rising,above,n:valid.length,ratio:valid.length?ratio:null}
}
export function symbolFor(code:string){
  if(!/^[046893]\d{5}$/.test(code))return ""
  return (/^(4|8|92)/.test(code)?"bj":code.startsWith("6")?"sh":"sz")+code
}
export function matches(symbols:string,codes:string[]){
  const tags=new Set((symbols||"").match(/(?<!\d)\d{6}(?!\d)/g))
  return codes.filter(c=>tags.has(c))
}
