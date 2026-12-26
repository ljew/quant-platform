import {useState,useEffect} from "react"
import {get} from "../api/client"
import {current,type Sector} from "./cockpitMath"
import "./morning.css"

import type {Daily} from "./Brief"
type Screen={day:string;period:string;benchmark:number|null;coverage:number;rows:{name:string;pe:number;change:number}[]}
import {type Ticket,type Result,prefix,today,pct,outcome,key} from "./memoryMath"
export default function Morning({prepare,watch,report,daily}:{daily:Daily;watch:string[];report:(items:Ticket[])=>void;prepare:(s:string)=>void}){
  const {feed,tick}=daily
  const [screen,load]=useState<Screen>()
  const [pick,choose]=useState(""),[books,write]=useState<Ticket[]>([])
  const [msg,tell]=useState(""),[busy,wait]=useState(true)
  const [view,tab]=useState(false)
  useEffect(()=>{
    let live=true
    wait(true);tell("")
    async function update(){
      const [s]=await Promise.allSettled([get<Screen>("/assistant/industries")])
      if(!live)return
      load(s.status==="fulfilled"?s.value:undefined)
      try{
        const all=Object.keys(localStorage).filter(k=>k.startsWith(prefix)).sort().reverse()
        const list:Ticket[]=[]
        for(const k of all){
          if(!live)return
          const raw=localStorage.getItem(k)!
          const t:Ticket=JSON.parse(raw)
          if(!outcome(t)&&t.day<today()){
            try{
              t.result=await get<Result>("/personal/observation?industry="+encodeURIComponent(t.row.name)+"&locked="+t.day)
            }catch{t.result={state:"查询失败"}}
            if(live&&outcome(t)&&localStorage.getItem(k)===raw)localStorage.setItem(k,JSON.stringify(t))
          }
          list.push(t)
        }
        if(live)write(list)
      }catch{if(live)tell("本机跟踪记录无法完整读取，请检查浏览器存储。")}
      finally{if(live)wait(false)}
    }
    update()
    return ()=>{live=false}
  },[tick])
  useEffect(()=>{report(books)},[books,report])
  const names=current&&!current.demo?current.weights.map(w=>w[0]):[]
  const rows=(feed?.rows??[]).filter(r=>r.rank!=null&&r.delta!=null)
  const order=[...rows].sort((a,b)=>Number(watch.includes(b.name))-Number(watch.includes(a.name))||Number(names.includes(b.name))-Number(names.includes(a.name))||Math.abs(b.delta!)-Math.abs(a.delta!))
  const row=order.find(x=>x.name===pick)??order[0]
  const age=feed?(Date.parse(today())-Date.parse(feed.asOf))/86400000:NaN
  const ready=age>=0&&age<=7&&rows.length===31
  const done=books.filter(outcome),hits=done.filter(x=>outcome(x)==="命中").length
  const tied=done.filter(x=>outcome(x)==="持平").length
  const n=done.length-tied
  function lock(side:number){
    if(!feed||!row||!ready||busy)return
    const t:Ticket={day:today(),asOf:feed.asOf,row,side}
    if(!confirm("登记 "+row.name+" 相对沪深300"+(side>0?"跑赢":"跑输")+"，同日同业只登记一次。仅本机研究模拟，确认后方向不可修改。"))return
    try{
      if(localStorage.getItem(key(t)))return tell("今天该行业已有判断。")
      localStorage.setItem(key(t),JSON.stringify(t));write([t,...books]);tab(true);tell("")
    }catch{tell("无法保存，请检查本机存储。")}
  }
  return <section className="morning unit">
    <header><b>投研晨报　<small>{feed?.asOf||"行情缺失"} · 申万 {rows.length}/31</small></b>
      <button disabled={busy||daily.pending} onClick={daily.reload}>{busy?"核对中…":"刷新数据"}</button></header>
    <div className="mb-tabs"><button aria-pressed={!view} onClick={()=>tab(false)}>行业异动</button>
      <button aria-pressed={view} onClick={()=>tab(true)}>判断跟踪 · {books.length}</button></div>
    {msg&&<p role="alert">{msg}</p>}
    {!view?<>{!ready&&!busy&&<p>日期超出近 7 天或行业覆盖不全，暂停登记。仅供历史核对。</p>}
      {row&&<><small>20 日涨幅排名近 5 日变化 · {watch.length?"关注优先 · ":""}{names.length?"组合行业优先，再按":"按"}变动幅度排序</small>
      <div className="mb-grid">{order.slice(0,4).map(r=><button key={r.name} aria-pressed={row===r} onClick={()=>choose(r.name)}>
        <strong>{r.name}</strong><small>第 {r.rank} 名</small>
        <div style={{color:r.delta!>0?"#dd635d":r.delta!<0?"#26a488":"inherit"}}>{r.delta!>0?"↑ ":r.delta!<0?"↓ ":""}{Math.abs(r.delta!)} 位</div>
        <i style={{width:Math.abs(r.delta!)/30*100+"%"}}/></button>)}</div>
      <div className="mb-tabs"><select aria-label="关注行业" value={row.name} onChange={e=>choose(e.target.value)}>{rows.map(r=><option key={r.name}>{r.name}</option>)}</select>
        <span>20 日 {pct(row.returns[20]!)}　排名 {row.rank!+row.delta!} → {row.rank}</span>
        <button onClick={()=>prepare(row.name)}>准备多空辩论 ↗</button></div>
      <div className="mb-tabs"><small>登记未来 21 日相对沪深 300 判断</small>
      {[1,-1].map(d=><button key={d} disabled={!ready||busy} onClick={()=>lock(d)}>{d===1?"跑赢":"跑输"}</button>)}</div></>}
      <hr/><b>低估值 × 盈利改善</b>
      {screen?.benchmark!=null?<><p>{screen.rows.map(x=>x.name+" "+x.pe.toFixed(1)+" 倍 / +"+x.change.toFixed(1)+" 个百分点").join("　")||"暂无交集"}</p>
      <small>估值 {screen.day} · 报告期 {screen.period} · 覆盖 {screen.coverage} 行业。正 PE 中位数低于行业间中位数，净利增速同比改善。与行情分开核对。</small></>:<p>估值或可比财报覆盖不足，未生成筛选结果。</p>}</>:
      <><h3>方向胜率 {n?pct(hits/n):"—"}　<small>命中 {hits} / {n}　持平 {tied}　未结算 {books.length-done.length}</small></h3>
      <small>登记次日起取沪深 300 首个收盘至第 22 个收盘，仅核算昨日及以前的数据。持平、未到期及缺数排除。重叠样本不独立，非 ETF 扣费收益。仅保存在此浏览器。</small>
      {!books.length&&<p>尚无登记。请先在行业异动中选择行业和方向。</p>}
      {books.map(t=><details key={key(t)}><summary>{t.day}　{t.row.name} · {t.side>0?"跑赢":"跑输"}　{outcome(t)||t.result?.state||"观察中"}</summary>
        <p>信号 {t.asOf} · 第 {t.row.rank} 名 · 名次变化 {t.row.delta}　{t.result?.count!=null&&t.result.count+"/21"}</p>
        {outcome(t)&&<p>{t.result!.start} 至 {t.result!.end}　行业 {pct(t.result!.stock!)}　沪深 300 {pct(t.result!.market!)}</p>}
        <p>{t.note}</p><button disabled={busy} onClick={()=>{
          const note=prompt("记录判断偏差或下次核对事项",t.note||"")
          if(note===null)return
          try{const saved={...JSON.parse(localStorage.getItem(key(t))!),note};localStorage.setItem(key(t),JSON.stringify(saved));write(books.map(x=>x===t?{...x,note}:x))}
          catch{tell("保存复盘失败")}
        }}>记录复盘</button></details>)}</>}
  </section>
}
