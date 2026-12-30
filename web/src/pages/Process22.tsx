import Trail23 from "./Trail23"
import {useEffect,useState} from "react"
import {teams,modelRoles} from "./dispatch"
import {duration} from "./executionMath"
import type {Run} from "./Studio"
import type {Event22,Stage} from "./live22"
import "./process22.css"

function jump(selector:string){
  const el=document.querySelector<HTMLElement>(selector)
  el?.scrollIntoView({block:"start"})
  el?.focus({preventScroll:true})
}

export default function Process22({children,run,busy,model,start,launch,retry,blocked}:{children?:import("react").ReactNode;run:Run;busy:boolean;model:boolean;start:number;launch:()=>void;retry:(role:Run["pieces"][number]["role"])=>void;blocked:boolean}){
  const [,tick]=useState(0)
  useEffect(()=>{
    if(!busy)return
    const timer=setInterval(()=>tick(i=>i+1),500)
    return ()=>clearInterval(timer)
  },[busy])
  const events=run.events??[]
  const factEvent=events.slice().reverse().find(e=>e.kind==="facts")
  const facts=run.review??(factEvent?.kind==="facts"?factEvent.review:undefined)
  const steps:Stage[]=run.review?.trace??events.flatMap(e=>e.kind==="start"?[e.step]:[])
  const attempts=steps.map(x=>{
    const end=events.find((e):e is Extract<Event22,{step:Stage}>=>e.kind==="finish"&&e.step.name===x.name&&e.step.attempt===x.attempt)
    return {x:end?.step??x,answer:end?.answer}
  })
  const pending=attempts.filter(({x})=>!x.status).map(({x})=>x.name)
  const missing=run.pieces.filter(p=>p.error)
  const done=run.pieces.filter(p=>p.answer).length
  const available=run.pieces.filter(p=>p.answer&&modelRoles.includes(p.role))
  function taskState(p:Run["pieces"][number]){
    if(!p.answer)return p.pending?"查询中":p.error?"未取得":"排队中"
    if(!modelRoles.includes(p.role))return "仅本地 ↗"
    if(!facts)return "已返回 ↗"
    return Object.prototype.hasOwnProperty.call(facts.tasks,p.role)?"有证据 ↗":"证据不足 ↗"
  }
  const incomplete=!!missing.length||facts?.partial||!!run.reviewError
  const active=model?pending.map(name=>name+"执行中").join(" · ")||(facts?"等待复核结果":"重新核对证据"):done+missing.length<run.pieces.length?"读取本地数据":"交叉核对"
  const label=busy?active:run.reviewError?"连接中断":facts?.summary?incomplete?"部分汇总":"汇总完成":incomplete?"部分完成":facts?.calls?"未形成汇总":"本地核对完成"
  const [id,select]=useState("")
  const [seen,load]=useState(false)
  const evidence=id&&facts?.evidence[id]
  const badge=(key:string)=><button className="p22-chip" type="button" key={key} aria-pressed={id===key} onClick={()=>select(id===key?"":key)}>{key} · {facts?.evidence[key]?.name||"证据"}</button>
  const recent=events[events.length-1]
  const working=recent?.kind==="tool"&&recent.ms==null?recent.name:run.actions?.find(x=>x.ms==null&&!x.result&&!x.error)?.name||active
  return <section className="p22 simple29" aria-label="研究过程">
    {busy&&<header><span role="status" className="working">{working}</span><small>{duration(Math.round(performance.now()-start))}</small></header>}
    {run.reviewError&&<p className="warn">{run.reviewError} 请先核对用量。</p>}
    {!busy&&!run.origin?.historical&&!!available.length&&<button className="ai29" disabled={blocked} onClick={launch}>{run.modelMs!=null?"重新复核":run.goal==="多空辩论"?"启动多空辩论":"让 AI 深入分析"}</button>}
    <details className="log29" onToggle={e=>{if(e.currentTarget.open)load(true)}}><summary>{busy?"查看实时步骤":"查看过程与依据"}{!busy&&incomplete?" · 部分未完成":""}</summary>
    {seen&&<div className="stack29">
    <small>{label}　{run.time}</small>
    <Trail23 run={run} facts={facts} busy={busy} model={model} attempts={attempts} badge={badge}/>
    <div className="p22-list">{run.pieces.map(p=>p.error?
      <button key={p.role} disabled={busy} onClick={()=>retry(p.role)}>重试 · {teams[p.role]}</button>:
      <button className="p22-chip" key={p.role} disabled={!p.answer} onClick={()=>jump("#evidence-"+p.role)}>{teams[p.role]} · {taskState(p)}</button>)}</div>
    {facts?.checks.map((s,i)=><p key={i} className="warn">{s}</p>)}
    {evidence&&<dialog ref={el=>{if(el&&!el.open)el.showModal()}} onCancel={()=>select("")} className="p22-dialog">
      <header><b>{id} · {evidence.name}</b><button onClick={()=>select("")}>关闭</button></header>
      <p>{evidence.date}　{teams[evidence.role]}</p><pre>{JSON.stringify(evidence.value,null,2)}</pre>
    </dialog>}
    {children}
    </div>}</details>
  </section>
}
