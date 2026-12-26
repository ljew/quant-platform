import {useState,useEffect} from "react"
import {get} from "../api/client"
import type {Run} from "./Studio"
import type {Entry} from "./Archive"
import {type Watch,type Profile,type Ticket,prefix,key,score,today,storage,readProfile,risks,pct} from "./memoryMath"
import "./memory.css"

export type MemoryProps={profile:Profile|null;update:(p:Profile|null)=>void;tickets:Ticket[];prepare:(w:Watch,g:string)=>void}
const id=(w:Watch)=>w.code||w.name
const reasons=["趋势反转","估值误判","盈利预期偏差","事件冲击","数据缺口","其他"]
export default function Memory({profile:p,update,tickets,prepare,readRows,rows,restore,busy}:MemoryProps & {
  readRows:()=>Promise<Entry[]>;rows:Entry[];restore:(r:Run)=>void;busy:boolean
}){
  const [open,show]=useState(false),[filter,pick]=useState(""),[term,search]=useState("")
  const [sectors,set]=useState<string[]>([]),[stocks,load]=useState<Watch[]>([])
  const [notice,tell]=useState(""),[failed,flag]=useState(false)
  useEffect(()=>{
    function sync(e:StorageEvent){
      if(e.key===storage||!e.key)try{update(readProfile())}catch{update(null)}
    }
    window.addEventListener("storage",sync)
    return ()=>window.removeEventListener("storage",sync)
  },[update])
  useEffect(()=>{
    if(!open)return
    let live=true
    flag(false)
    get<{rows:{name:string}[]}>("/rotation?period=20").then(x=>{if(live)set(x.rows.map(r=>r.name))}).catch(()=>{if(live)flag(true)})
    get<Watch[]>("/assistant/coverage").then(x=>{if(live)load(x.map(w=>({code:w.code,name:w.name,industry:w.industry||""})))}).catch(()=>{if(live)flag(true)})
    return ()=>{live=false}
  },[open])
  if(!p)return <p>本机偏好无法读取，已暂停保存。原研究档案仍可单独打开。</p>
  const selected=p.watch.find(w=>id(w)===filter)
  const sector=selected?.industry
  const matches=rows.filter(x=>!selected||(selected.code?x.code===selected.code:x.run.sector===selected.name))
  const due=(x:Entry)=>!!x.due&&x.due<=today()&&!p.closed[x.id]
  const agenda=matches.filter(due).sort((a,b)=>a.due.localeCompare(b.due))
  const history=matches.filter(x=>!due(x))
  const sample=tickets.filter(x=>!selected||x.row.name===sector)
  const stats=score(sample)
  const found=term.trim()?stocks.filter(w=>w.code.startsWith(term.trim())||w.name.includes(term.trim())).slice(0,6):[]
  const counts=reasons.map(r=>({r,n:stats.misses.filter(t=>p.tags[key(t)]===r).length})).filter(v=>v.n).sort((a,b)=>b.n-a.n)
  function change(delta:Partial<Profile>){
    try{
      const prev=readProfile()
      if(JSON.stringify(prev)!==JSON.stringify(p)){update(prev);tell("其他页面已更新，请重新操作。");return false}
      const next={...prev,...delta}
      localStorage.setItem(storage,JSON.stringify(next));update(next);tell("");return true
    }catch{tell("保存失败，请检查本地存储权限或剩余空间。");return false}
  }
  function add(w:Watch){
    if(p!.watch.some(v=>id(v)===id(w))||change({watch:[...p!.watch,w]})){pick(id(w));search("")}
  }
  async function exportData(){
    if(!confirm("导出全部本地关注、偏好、档案与判断，可能含持仓信息。文件未加密，请妥善保管。"))return
    let snapshot
    try{
      const data=await readRows()
      const records=Object.keys(localStorage).filter(k=>k.startsWith(prefix)).map(k=>{
        const record=JSON.parse(localStorage.getItem(k)!)
        if(key(record)!==k)throw Error()
        return record
      })
      snapshot={version:13,at:new Date(),profile:readProfile(),rows:data,tickets:records}
    }catch{tell("无法读取完整记录，已取消导出。请检查存储权限和跟踪数据。");return}
    const a=document.createElement("a")
    a.href=URL.createObjectURL(new Blob([JSON.stringify(snapshot,null,2)],{type:"application/json"}))
    a.download="个人研究记忆-"+today()+".json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
  }
  return <div className="mem13">
    <button className="mem-toggle" aria-expanded={open} onClick={()=>show(!open)}>个人投研记忆中心　·　关注 {p.watch.length}　·　待复核 {rows.filter(due).length}　{open?"收起 ↑":"展开 ↓"}</button>
    {open&&<section className="unit">
      <header><b>研究回顾　/　{selected?.name||"全部关注与档案"}</b><button onClick={exportData}>导出全部 JSON</button></header>
      <div className="mem-line">
        <select aria-label="添加行业" value="" onChange={e=>add({name:e.target.value,code:"",industry:e.target.value})}><option value="" disabled>＋ 关注行业</option>{sectors.map(n=><option key={n}>{n}</option>)}</select>
        <input aria-label="搜索个股" placeholder="搜索个股代码或简称" value={term} onChange={e=>search(e.target.value)}/>
        <label>风险偏好　<select value={p.risk} onChange={e=>change({risk:e.target.value})}>{Object.keys(risks).map(r=><option key={r}>{r}</option>)}</select></label>
      </div>
      {failed&&<p>本地行业或股票列表读取不完整，已保存的关注仍可查看。</p>}
      {notice&&<p role="alert">{notice}</p>}
      {term&&<div className="mem-line">{found.length?found.map(w=><button key={w.code} onClick={()=>add(w)}>＋ {w.name} {w.code}</button>):"暂无匹配或列表加载中"}</div>}
      <div className="mem-line"><button aria-pressed={!selected} onClick={()=>pick("")}>全部</button>
        {p.watch.map(w=><button key={id(w)} aria-pressed={selected===w} onClick={()=>pick(id(w))}>{w.name} {w.code}</button>)}
      </div>
      {selected&&<div className="mem-line">
        <button className="st-primary" disabled={busy} onClick={()=>{prepare(selected,risks[p.risk]);show(false)}}>继续研究 · {risks[p.risk]} ↗</button>
        <button onClick={()=>{if(change({watch:p.watch.filter(w=>w!==selected)}))pick("")}}>取消关注</button>
      </div>}
      <small>偏好仅设置从此处发起的研究重点。关注行业及个股所属行业优先显示在晨报。</small>
      <div className="mem-cards">{[["相关档案",matches.length],["待复核",agenda.length],["行业方向胜率",stats.rate],["命中 / 有效",stats.hits+" / "+stats.n]].map(([k,v])=><div key={k}><small>{k}</small><strong>{v}</strong></div>)}</div>
      <small>{selected?.code?"档案按个股代码筛选，胜率仅对应关注时所属行业 "+(sector||"未知，暂无统计"):sector||"全部行业"} · 沪深 300 相对表现 · 21 日 · 持平 {stats.flat} · 未结算 {stats.pending}。重叠样本不独立。</small>
      <div className="mem-columns">
        <div><h3>研究时间线 · 到期优先</h3>
          {!matches.length&&<small>尚无对应档案。完成研究后可在研究记忆中归档。</small>}
          {[...agenda,...history].map(x=><article key={x.id}>
            <small>{new Date(x.at).toLocaleDateString()}　{p.closed[x.id]?"已复核 "+p.closed[x.id]:due(x)?"到期 "+x.due:x.due||"未设日期"}</small>
            <b>{x.run.q}</b><p>{x.thesis||"未记录判断"}</p>
            {x.counter&&<p>证伪条件　{x.counter}</p>}
            <button disabled={busy} onClick={()=>{restore(structuredClone(x.run));show(false)}}>查看原始证据</button>
            {(x.due||x.rule)&&<button onClick={()=>change({closed:{...p.closed,[x.id]:p.closed[x.id]?"":today()}})}>{p.closed[x.id]?"重新打开":"标记已复核"}</button>}
          </article>)}
        </div>
        <div><h3>误判复盘 · {stats.misses.length} 次</h3>
          <small>仅汇总手动标注的未命中记录。</small>
          {counts.map(({r,n})=><div className="mem-bar" key={r}>{r}<i style={{width:45*n/stats.misses.length+"%"}}/>{n} 次</div>)}
          {!stats.misses.length&&<p>暂无可复盘的未命中记录。</p>}
          {stats.misses.map(t=><article key={key(t)}>
            <small>{t.day}　{t.result!.start} — {t.result!.end}</small>
            <b>{t.row.name} · 判断{t.side>0?"跑赢":"跑输"}</b>
            <p>行业 {pct(t.result!.stock!)}　沪深 300 {pct(t.result!.market!)}</p>
            {t.note&&<p>{t.note}</p>}
            <select aria-label={"归因"+t.day+t.row.name} value={p.tags[key(t)]||""} onChange={e=>change({tags:{...p.tags,[key(t)]:e.target.value}})}>
              <option value="">选择误判原因</option>{reasons.map(r=><option key={r}>{r}</option>)}
            </select>
          </article>)}
        </div>
      </div>
      <small>仅保存在此浏览器，未加密。清除站点数据会丢失记录。取消关注保留档案和判断。</small>
    </section>}
  </div>
}
