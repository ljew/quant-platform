import type {Review} from "./Director"
import type {Trace} from "./executionMath"

export type Stage=Partial<Trace>&Pick<Trace,"name"|"attempt"|"sources">
type Opinion=NonNullable<Review["summary"]>
export type Event22={kind:"tool";name:string;params?:string;ms?:number;result?:string[];notes?:string[];refs?:string[]}|{kind:"start"|"finish";step:Stage;answer?:Opinion|Record<string,string>}|{kind:"facts"|"result";review:Review}|{kind:"error"}

export async function readEvents(input:ReadableStream<Uint8Array>,notify:(event:Event22)=>void):Promise<Review>{
  const reader=input.getReader()
  const decoder=new TextDecoder()
  let buffer=""
  try{
    while(true){
      const {value,done}=await reader.read()
      buffer+=decoder.decode(value,{stream:!done})
      const lines=buffer.split("\n")
      buffer=done?"":lines.pop()!
      for(const line of lines){
        if(!line.trim())continue
        const event:Event22=JSON.parse(line)
        if(event.kind==="error")throw Error("服务未完成汇总")
        if(event.kind==="result")return event.review
        notify(event)
      }
      if(done)throw Error("进度连接提前结束")
    }
  }finally{reader.releaseLock()}
}

export async function liveReview(body:unknown,notify:(event:Event22)=>void){
  const url=(import.meta.env.VITE_API_BASE||"/api/v1")+"/director/review?live=true&steps=true"
  const response=await fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)})
  if(!response.ok)throw Error("服务返回 "+response.status)
  if(!response.headers.get("content-type")?.includes("application/x-ndjson"))return await response.json() as Review
  if(!response.body)throw Error("没有收到进度数据")
  return readEvents(response.body,notify)
}
