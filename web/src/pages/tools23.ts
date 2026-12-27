import {get,newsApi} from "../api/client"
export type Action23={name:string;input:string;started:number;ms?:number;result?:string;error?:string}
export function localTools(push:(a:Action23)=>void){
  async function use<T>(name:string,input:string,read:()=>Promise<T>){
    const step:Action23={name,input,started:Date.now()}
    const start=performance.now()
    push(step)
    try{
      const x=await read()
      const r=x as {asOf?:string;end?:string;quality?:{ok:boolean};benchmark?:number|null;rows?:unknown[];items?:unknown[]}
      const count=Array.isArray(x)?x.length:r?.rows?.length??r?.items?.length
      step.result=[count!=null?count+" 条记录":"已返回",r?.asOf||r?.end,r?.quality?.ok===false?"日线未通过核验":"",r?.benchmark===null?"可比样本不足":""].filter(Boolean).join(" · ")
      return x
    }catch(e){
      step.error=e instanceof Error?e.message:"请求失败"
      throw e
    }finally{
      step.ms=Math.round(performance.now()-start)
      push(step)
    }
  }
  let coverage:Promise<unknown>|undefined
  function query<T>(url:string){
    const title=url.startsWith("/rotation")?"查询申万行业排名":url.startsWith("/equity/")?"获取公司指标":url.startsWith("/market/")?"读取指数行情":url.endsWith("/coverage")?"检索可研究公司":"筛选盈利改善行业"
    if(url==="/assistant/coverage")return (coverage??=use(title,"GET "+url,()=>get<T>(url))) as Promise<T>
    return use(title,"GET "+url,()=>get<T>(url))
  }
  function feedItems(params:{hours:number;limit:number}){
    return use("查询资讯库","近 "+params.hours+" 小时 · 上限 "+params.limit+" 条",()=>newsApi.feedItems(params))
  }
  return {query,feedItems}
}
export type Tools23=ReturnType<typeof localTools>
