export type Trace={name:string;attempt:number;status:string;start:number;ms:number;sources:string[];prompt_tokens?:number;completion_tokens?:number}
export type Rates={input:string;output:string;unit:string}
export const blank:Rates={input:"",output:"",unit:"¥"}
export const duration=(ms?:number)=>ms==null?"—":ms<1000?ms+" ms":(ms/1000).toFixed(2)+" s"
export function bill(trace:Trace[],rates:Rates,calls:number){
  let input=0,output=0,missing=Math.max(0,calls-trace.length)
  for(const t of trace){
    const a=t.prompt_tokens,b=t.completion_tokens
    if(a==null||b==null||!Number.isSafeInteger(a)||!Number.isSafeInteger(b)||a<0||b<0){missing++;continue}
    input+=a;output+=b
  }
  const valid=[rates.input,rates.output].every(x=>x.trim()!==""&&Number.isFinite(Number(x))&&+x>=0&&+x<=1e8)
  const cost=(input*+rates.input+output*+rates.output)/1e6
  const estimate=!calls?"未调用":missing||trace.length!==calls?"用量不全":!valid?"待填单价":rates.unit+(cost>0&&cost<.000001?"<0.000001":cost.toFixed(6))
  return {input,output,missing,estimate}
}
export const cap=(count:number,debate:boolean,retry:boolean)=>(debate?3:count+2)*(retry?2:1)
