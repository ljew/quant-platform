import Brief,{type Daily} from "./Brief"
import {metrics,type Metric,type Rule} from "./briefMath"
import Memory from "./Memory"
import type {MemoryProps} from "./Memory"
import {useEffect,useState} from "react"
import type {Run} from "./Studio"

export type Entry={rule?:Rule;id:string;at:string;code:string;thesis:string;counter:string;due:string;run:Run}
function db<T>(mode:IDBTransactionMode,action:(s:IDBObjectStore)=>IDBRequest<T>):Promise<T>{
  return new Promise((resolve,reject)=>{
    const open=indexedDB.open("quant.research.v11",1)
    open.onupgradeneeded=()=>open.result.createObjectStore("snapshots",{keyPath:"id"})
    open.onerror=()=>reject(open.error)
    open.onblocked=()=>reject(Error("blocked"))
    open.onsuccess=()=>{
      const handle=open.result
      const tx=handle.transaction("snapshots",mode)
      const r=action(tx.objectStore("snapshots"))
      tx.oncomplete=()=>{handle.close();resolve(r.result)}
      tx.onabort=()=>{handle.close();reject(tx.error)}
    }
  })
}
const today=()=>new Date(Date.now()+28800000).toISOString().slice(0,10)
function compare(old:Entry,run:Run){
  const now=run.review?.evidence,prior=old.run.review?.evidence
  if(!now||!prior)return []
  return Object.entries(now).flatMap(([id,value])=>{
    const before=prior[id]
    if(!before||before.name!==value.name)return []
    const label=before.date!==value.date?"更新":JSON.stringify(before.value)!==JSON.stringify(value.value)?"同日数据有调整":"无变化"
    return [id+" · "+label+"　"+before.date+" → "+value.date]
  })
}
export function Archive({run,busy,restore,daily,...memory}:MemoryProps & {daily:Daily;run?:Run;busy:boolean;restore:(r:Run)=>void}){
  const [rows,set]=useState<Entry[]>([]),[visible,show]=useState(false),[query,filter]=useState("")
  const [thesis,write]=useState(""),[counter,against]=useState(""),[due,plan]=useState("")
  const [metric,choose]=useState<Metric|"">(""),[limit,threshold]=useState(""),[archiveError,warn]=useState(false)
  const [saved,status]=useState(""),[working,lock]=useState(false)
  const code=run?.pieces.find(x=>x.answer?.code)?.answer?.code||""
  const facts=run?.review?.evidence
  const stockBase=code?facts?.F1?.date:undefined
  const rankBase=run?.sector?facts?.R2?.date:undefined
  const key=run?.pieces
  useEffect(()=>{choose("");threshold("");write("");against("");plan("");status("")},[key])
  async function refresh(){
    try{const data=await db<Entry[]>("readonly",s=>s.getAll());warn(false);set(data.sort((a,b)=>b.at.localeCompare(a.at)))}
    catch{warn(true);set([]);status("无法读取浏览器研究库，请检查存储权限。")}
  }
  useEffect(()=>{void refresh()},[daily.tick])
  async function save(){
    if(!run||working)return
    let rule:Rule|undefined
    if(metric){
      const base=metric==="rank"?rankBase:stockBase
      const value=Number(limit)
      if(!base||!limit.trim()||!Number.isFinite(value)||(metric==="rank"&&(!Number.isInteger(value)||value<1||value>30))){
        status("请填写有效阈值，排名须为 1 至 30 的整数。");return
      }
      rule={metric,limit:value,base}
    }
    lock(true)
    try{
      const entry={rule,id:crypto.randomUUID(),at:new Date().toISOString(),code,run,thesis,counter,due}
      await db("readwrite",s=>s.add(entry));await refresh()
      status("已保存独立快照 · "+new Date().toLocaleTimeString())
    }catch{status("归档失败，请检查浏览器存储空间或导出。")}finally{lock(false)}
  }
  const done=(x:Entry)=>!!memory.profile?.closed[x.id]
  const dueCount=rows.filter(r=>!done(r)&&r.due&&r.due<=today()).length
  return <>{!run&&<Brief {...memory} daily={daily} rows={rows} archiveError={archiveError} restore={x=>{show(false);restore(structuredClone(x.run))}}/>}
  <Memory {...memory} readRows={()=>db<Entry[]>("readonly",s=>s.getAll())} rows={rows} busy={busy} restore={r=>{show(false);restore(r)}}/>
  <div className="archive">
    <button aria-expanded={visible} onClick={()=>show(!visible)}>研究记忆　{rows.length} 条{dueCount?" · "+dueCount+" 条到期":""}　{visible?"收起":"展开"}</button>
    {visible&&<section className="unit">
      <header><b>本地研究档案</b><small>手动保存 · 每次新增版本</small></header>
      <p>仅存当前浏览器，未加密。包含问题、已显示的持仓分析及证据。清除站点数据会丢失档案，重要记录请另行导出。</p>
      {run&&<><label>我的判断<input maxLength={600} value={thesis} onChange={e=>write(e.target.value)}/></label>
      <label>证伪条件<input maxLength={600} value={counter} onChange={e=>against(e.target.value)}/></label>
      <label>复核日期<input type="date" value={due} onChange={e=>plan(e.target.value)}/></label>
      {(stockBase||rankBase)&&<><label>自动检查<select value={metric} onChange={e=>{choose(e.target.value as Metric|"");threshold("")}}>
        <option value="">仅人工复核</option>
        {stockBase&&<><option value="profit">净利同比低于</option><option value="revenue">营收同比低于</option><option value="roe">ROE 低于</option></>}
        {rankBase&&<option value="rank">行业排名跌出前 N</option>}</select></label>
        {metric&&<><label>检查阈值<input type="number" step="any" value={limit} onChange={e=>threshold(e.target.value)}/>{metric==="rank"?"名":"%"}</label>
        <small>基准 {metric==="rank"?rankBase:stockBase} · 仅检查更晚的最新{metric==="rank"?"行业日线":"财报期"}，不追溯中间信号。设置复核日期可在记忆中心标记完成。</small></>}</>}
      <button className="st-primary" disabled={busy||working||!run.pieces.some(p=>p.answer)} onClick={save}>归档本次研究</button></>}
      {saved&&<p role="status">{saved}</p>}
      <label>搜索记录<input placeholder="代码、问题、观点" value={query} onChange={e=>filter(e.target.value)}/></label>
      {rows.filter(x=>[x.code,x.run.q,x.thesis,x.counter].join(" ").includes(query.trim())).map(x=>
        <details key={x.id}><summary>{done(x)?"已复核 · ":x.due&&x.due<=today()?"到期 · ":""}{x.code}　{x.run.q}　<small>{new Date(x.at).toLocaleString()}</small></summary>
          <p>原判断　{x.thesis||"未记录"}<br/>证伪条件　{x.counter||"未记录"}<br/>复核日期　{x.due||"未设定"}</p>
          {x.rule&&<p>自动检查 · {metrics[x.rule.metric]}{x.rule.metric==="rank"?"跌出前 "+x.rule.limit+" 名":"低于 "+x.rule.limit+"%"} · 基准 {x.rule.base}</p>}
          {code&&code===x.code&&run&&<p>与当前结果对照（按证据栏位）<br/>{compare(x,run).join("\n")||"无共同证据"}</p>}
          <button disabled={busy} onClick={()=>{restore(structuredClone(x.run));show(false)}}>查看当时结果</button>
          <button onClick={()=>{
            const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([JSON.stringify(x,null,2)],{type:"application/json"}))
            a.download=(x.code||"投研")+"-"+x.id+".json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
          }}>导出快照</button>
          <button disabled={working} onClick={async()=>{if(confirm("永久删除此条本地档案？"))try{await db("readwrite",s=>s.delete(x.id));await refresh();status("已删除")}catch{status("删除失败")}}}>删除</button>
        </details>)}
    </section>}
  </div></>
}
