import {useState,useEffect} from "react"
import {duration,bill,blank,type Rates} from "./executionMath"
import {teams,type Role} from "./dispatch"
import type {Run} from "./Studio"
import "./execution.css"

export function ledger(run:Run){
  const r=run.review,t=r?.trace??[],rates=run.rates??blank,b=bill(t,rates,r?.calls??0)
  return ["本地流程用时 "+duration(run.localMs),"模型复核请求用时 "+duration(run.modelMs),
    ...run.pieces.map(p=>teams[p.role]+" "+duration(p.ms)+" "+(p.answer?"已返回":p.error||"未完成")),
    ...(r?.calls?["模型 "+(r.engine||"未知")+" · 已知输入 / 输出 "+b.input+" / "+b.output+" tokens · 缺用量 "+b.missing+" 次",
      "每百万输入 / 输出 "+(rates.input||"—")+" / "+(rates.output||"—")+" "+rates.unit+" · 本轮估算 "+b.estimate+"（非账单）",
      ...t.map(x=>[x.name,"第 "+x.attempt+" 次",x.status,"偏移 "+x.start+" ms",duration(x.ms),x.prompt_tokens??"—",x.completion_tokens??"—",x.sources.join(",")].join(" | "))]:[]),
    ...(run.reviewError?[run.reviewError]:[])]
}
export default function Execution({run,busy,start,model,repeat,toggle,retry,price}:{
  run:Run;busy:boolean;start:number;model:boolean;repeat:boolean;toggle:(v:boolean)=>void;retry:(role:Role)=>void;price:(rates:Rates)=>void
}){
  const [,render]=useState(0)
  useEffect(()=>{if(busy){const timer=setInterval(()=>render(v=>v+1),250);return ()=>clearInterval(timer)}},[busy])
  const r=run.review,t=r?.trace??[],rates=run.rates??blank,calls=r?.calls??0
  const cost=bill(t,rates,calls)
  const uncertain=!!run.reviewError&&run.modelMs!=null
  const end=Math.max(1,...t.map(x=>x.start+x.ms))
  const done=run.pieces.filter(p=>p.answer).length
  const elapsed=duration(Math.max(0,Math.round(performance.now()-start)))
  return <section className="unit exec16">
    <header><b>智能体执行中心</b><small role="status">{busy?(model?"等待模型复核":"本地查询与证据核对")+" · "+elapsed:run.reviewError?"复核请求失败":r?.partial||done<run.pieces.length?"部分完成":r?.summary?"已汇总":"本地查询结束"}</small></header>
    <div className="e16-stats">{[["本地数据",done+" / "+run.pieces.length],["本地流程",duration(run.localMs)],["模型请求",model&&busy?elapsed:duration(run.modelMs)],["调用尝试",uncertain?"未知":busy&&model?"等待回执":calls+" 次"],["本轮估算",uncertain?"无法估算":busy&&model?"等待回执":cost.estimate]].map(([label,value])=><div key={label}><small>{label}</small><strong>{value}</strong></div>)}</div>
    <div className="e16-grid">{run.pieces.map(p=><div key={p.role}>
      <header><b>{teams[p.role]}</b><small>{p.error?"查询失败":p.answer?"已返回":p.pending?"查询中":"等待执行"} · {duration(p.ms)}</small></header>
      {p.answer?<><p>{p.answer.title}</p><small>{p.answer.source}</small></>:p.error?<><p role="alert">{p.error}</p><button disabled={busy} onClick={()=>retry(p.role)}>单独重试 · {teams[p.role]}</button></>:<small>等待本地数据…</small>}
    </div>)}</div>
    {!!calls&&<><header><b>{r?.engine||"型号未记录"} · 本轮调用</b><small>已知输入 {cost.input} / 输出 {cost.output} tokens · 缺用量 {cost.missing} 次</small></header>
    <div className="e16-log">{t.map((x,i)=><details key={i}><summary>
      <span>{x.name}{x.attempt>1?" · 重试":""}</span>
      <span className="e16-track"><i style={{left:x.start/end*100+"%",width:x.ms/end*100+"%",background:x.status==="通过"?"var(--v9)":"#df8c52"}}/></span>
      <span>{duration(x.ms)}</span><span>{x.status}</span><span>{x.prompt_tokens??"—"} / {x.completion_tokens??"—"}</span></summary>
      <p>第 {x.attempt} 次 · 从首个模型阶段起 {x.start} ms 后启动 · 估算 {bill([x],rates,1).estimate}</p>
      {x.sources.map(id=><div key={id}>{id}　{r?.evidence[id]?.name}　{r?.evidence[id]?.date}</div>)}</details>)}</div>
    <small>展开查看输入来源和分项费用。横条按启动时间对齐，重叠表示并行。格式与引用校验通过仍需核对原文。</small>
    <div className="e16-rates"><label>每百万输入<input type="number" min="0" step="any" placeholder="单价" value={rates.input} disabled={busy} onChange={e=>price({...rates,input:e.target.value})}/></label>
    <label>每百万输出<input type="number" min="0" step="any" placeholder="单价" value={rates.output} disabled={busy} onChange={e=>price({...rates,output:e.target.value})}/></label>
    <select aria-label="估算币种" value={rates.unit} disabled={busy} onChange={e=>price({...rates,unit:e.target.value})}><option>¥</option><option>$</option></select></div>
    <small>按本轮返回的用量和手填单价估算，含有用量的失败尝试。未区分缓存、折扣和阶梯价，实际以服务商账单为准。</small></>}
    {run.reviewError&&<p role="alert">{run.reviewError}</p>}
    <label className="e16-retry"><input type="checkbox" disabled={busy} checked={repeat} onChange={e=>toggle(e.target.checked)}/> 下一轮模型阶段失败时，允许该阶段额外重试一次（可能计费）</label>
    <small>公司与估值共用查询，各项耗时不可相加。单项重试另建记录。模型重新委托将重新采集证据并执行整轮，历史结果在驾驶舱查看。</small>
  </section>
}
