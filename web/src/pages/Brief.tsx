import Dashboard from "./Dashboard"
import type {Run} from "./Studio"
import type {Watch} from "./memoryMath"
import {useState,useEffect} from "react"
import type {Entry} from "./Archive"
import type {MemoryProps} from "./Memory"
import {type Feed,scan} from "./briefMath"
import {today,empty} from "./memoryMath"
import {current} from "./cockpitMath"
import type {Company} from "./askMath"
import {get} from "../api/client"
import "./brief.css"
export type Daily={pins:Watch[];pin:(list:Watch[])=>void;history:Run[];resume:(r:Run)=>void;feed?:Feed;tick:number;reload:()=>void;pending:boolean}
export default function Brief({rows,restore,profile,tickets,prepare,daily,archiveError}:MemoryProps & {rows:Entry[];restore:(a:Entry)=>void;daily:Daily;archiveError:boolean}){
  const [companies,load]=useState<Company[]>(),[loading,wait]=useState(false)
  const [filter,pick]=useState("全部"),[all,more]=useState(false)
  const needs=profile?.watch.some(w=>w.code)||rows.some(a=>a.code&&a.rule)||!!(current&&!current.demo&&current.codes.length)
  useEffect(()=>{
    let live=true
    if(!needs){load(undefined);wait(false);return}
    wait(true);load(undefined)
    get<Company[]>("/assistant/coverage").then(x=>{if(live)load(x)}).catch(()=>{}).finally(()=>{if(live)wait(false)})
    return ()=>{live=false}
  },[daily.tick,needs])
  const day=today(),{items,gaps,checked,waiting,skipped}=scan(day,profile??empty,profile?rows:[],tickets,daily.feed,companies,current)
  if(!profile)gaps.unshift("偏好读取失败，暂停档案条件检查")
  if(archiveError)gaps.unshift("档案不可用，复核列表可能不全")
  const kinds=["全部",...new Set(items.map(x=>x.kind))]
  const selected=kinds.includes(filter)?filter:"全部"
  const list=items.filter(x=>selected==="全部"||x.kind===selected)
  const busy=daily.pending||loading
  function save(){
    if(!confirm("简报可能含有个人判断与持仓比例。确认下载到本机？"))return
    const body=["个人投研简报 · "+day,"行业日线 "+(daily.feed?.asOf||"缺失")+" · 公司日期为报告期，需核实公告。",...gaps,...items.map(x=>[x.kind,x.date,x.title,x.detail].join("　"))]
    const a=document.createElement("a")
    a.href=URL.createObjectURL(new Blob([body.join("\n\n")],{type:"text/plain;charset=utf-8"}))
    a.download="投研简报-"+day+".txt";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
  }
  return <><Dashboard daily={daily} rows={rows} items={items} gaps={gaps} profile={profile} restore={restore} prepare={prepare} filter={kind=>{pick(kind);more(false)}} busy={busy} archiveError={archiveError}/>
  <section className="unit brief14">
    <header><div><small>{day}　/　北京时间 · 本地规则</small><h2>今日研究清单</h2></div>
    <div><button disabled={busy} onClick={daily.reload}>{busy?"核对中…":"重新检查"}</button> <button disabled={busy} onClick={save}>导出简报</button></div></header>
    <small>行业日线 {daily.feed?.asOf||"—"}　·　条件已检查 {checked}　·　等待新数据 {waiting}　·　未判定 {skipped}</small>
    {!busy&&<><div className="brief-tabs">{kinds.map(k=><button key={k} aria-pressed={selected===k} onClick={()=>{pick(k);more(false)}}>{k} {k==="全部"?items.length:items.filter(x=>x.kind===k).length}</button>)}</div>
    {!list.length&&<p>当前可核对的数据中暂无提醒。可在记忆中心添加关注，或在归档时设置检查条件。</p>}
    {(all?list:list.slice(0,3)).map((x,i)=><article key={i}>
      <div><span>{x.kind}</span><small>{x.date}</small></div>
      <div><b>{x.title}</b><p>{x.detail}</p></div>
      <div>{x.archive&&<button onClick={()=>restore(x.archive!)}>查看原判断</button>}
      {x.watch&&<button onClick={()=>prepare(x.watch!,x.kind==="行业异动"?"多空辩论":"反方审查")}>准备复核 ↗</button>}
      {x.kind==="持仓风险"&&<a href="#personal">组合管理 ↗</a>}</div>
    </article>)}
    {list.length>3&&<button onClick={()=>more(!all)}>{all?"收起清单":"展开其余 "+(list.length-3)+" 条"}</button>}
    {!!gaps.length&&<details><summary>数据缺口 · {gaps.length} 项</summary>{gaps.map((g,i)=><p key={i}>{g}</p>)}</details>}
    <small>公司日期为报告期。条件触发只提示复核，自由文本需人工判断。<a href="#personal">带入组合摘要 ↗</a></small></>}
  </section></>
}
