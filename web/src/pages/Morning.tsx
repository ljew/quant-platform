import {useState,useEffect} from "react"
import {get} from "../api/client"
import {current,type Sector} from "./cockpitMath"
import "./morning.css"
import "./decision21.css"
import {environment,groups,judge} from "./decision21"

import type {Daily} from "./Brief"
type Screen={day:string;period:string;benchmark:number|null;coverage:number;rows:{name:string;pe:number;change:number}[]}
import {type Ticket,type Result,prefix,today,pct,outcome,key} from "./memoryMath"
export default function Morning({prepare,watch,report,daily}:{daily:Daily;watch:string[];report:(items:Ticket[])=>void;prepare:(s:string)=>void}){
  const {feed,tick}=daily
  const [screen,load]=useState<Screen>()
  const [group,filter]=useState("全部")
  const [pick,choose]=useState(daily.history[0]?.sector??""),[books,write]=useState<Ticket[]>([])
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
              t.result=await get<Result>("/personal/observation?industry="+encodeURIComponent(t.row.name)+"&locked="+t.day+(t.case21?"&strict=true":""))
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
  const env=environment(rows)
  const order=rows.filter(r=>group==="全部"||judge(r).tag===group).sort((a,b)=>Number(watch.includes(b.name))-Number(watch.includes(a.name))||Number(names.includes(b.name))-Number(names.includes(a.name))||Math.abs(b.delta!)-Math.abs(a.delta!))
  const row=order.find(x=>x.name===pick)??order[0]
  const age=feed?(Date.parse(today())-Date.parse(feed.asOf))/86400000:NaN
  const ready=!!feed?.quality?.ok&&age>=0&&!!env
  const c=row&&judge(row)
  const recent=daily.history.find(h=>h.sector===row?.name&&h.review?.evidence.R2?.date===feed?.asOf&&h.review?.summary)
  const opinion=recent?.review?.summary
  const done=books.filter(outcome),hits=done.filter(x=>outcome(x)==="命中").length
  const tied=done.filter(x=>outcome(x)==="持平").length
  const n=done.length-tied
  async function lock(side:number){
    if(!feed||!row||!ready||busy)return
    if(!env||!c)return
    const t:Ticket={day:today(),asOf:feed.asOf,row,side,case21:{tag:c.tag,bull:c.bull,bear:c.bear,test:c.test,trend:env.trend,style:env.style,summary:opinion?.text,counter:opinion?.counter}}
    if(!confirm("登记 "+row.name+" 相对沪深300"+(side>0?"跑赢":"跑输")+"，同日同业只登记一次。仅本机研究模拟，确认后方向不可修改。同步保存当前规则与同日线日期的总监摘要（如有）。"))return
    wait(true)
    try{
      const fresh=await get<{asOf:string;quality?:{ok:boolean};rows:Sector[]}>("/rotation?period=20")
      const latest=fresh.rows.find(r=>r.name===row.name)
      if(!fresh.quality?.ok||fresh.asOf!==feed.asOf||t.day!==today()||!latest||latest.delta!==row.delta||latest.rank!==row.rank||latest.above!==row.above||[5,20].some(k=>latest.returns[k]!==row.returns[k])){
        return tell("行情或核验状态已变化，请刷新后重新登记。")
      }
      if(localStorage.getItem(key(t)))return tell("今天该行业已有判断。")
      localStorage.setItem(key(t),JSON.stringify(t));write([t,...books]);tab(true);tell("")
    }catch{tell("核验或保存失败，请检查服务和本机存储。")}finally{wait(false)}
  }
  return <section className="morning unit">
    <header><b>投研决策中心　<small>{feed?.asOf||"行情缺失"} · 申万 {rows.length}/31</small></b>
      <button disabled={busy||daily.pending} onClick={daily.reload}>{busy?"核对中…":"刷新数据"}</button></header>
    <div className="mb-tabs"><button aria-pressed={!view} onClick={()=>tab(false)}>行业雷达</button>
      <button aria-pressed={view} onClick={()=>tab(true)}>判断跟踪 · {books.length}</button></div>
    {msg&&<p role="alert">{msg}</p>}
    {!view?<>{!ready&&!busy&&<p className="lag19">申万日线未通过核验或样本不全，暂停判断和登记。<a href="#desk">查看数据检查 ↗</a></p>}
      {ready&&env&&<>
        <div className="d21-metrics">
          <div><small>市场趋势</small><strong>{env.trend}</strong><small>20 日上涨 {env.up} / 31</small></div>
          <div><small>风格对比</small><strong>{env.style}</strong><small>成长 − 防御 {env.spread==null?"—":env.spread.toFixed(2)+" 个百分点"}</small></div>
          <div><small>风险偏好代理</small><strong>{env.appetite}</strong><small>站上 120 日线 {env.above} / 31</small></div>
        </div>
        <div className="mb-tabs">{groups.map(g=><button key={g} aria-pressed={group===g} onClick={()=>{filter(g);choose("")}}>{g} {g==="全部"?rows.length:rows.filter(r=>judge(r).tag===g).length}</button>)}</div>
        {!row?<p>本期暂无符合该条件的行业。</p>:<>
        <small>关注与持仓优先，其余按 20 日排名近 5 日变动幅度排列。下方可选全部匹配行业。</small>
        <div className="mb-grid">{order.slice(0,4).map(r=><button key={r.name} aria-pressed={row===r} onClick={()=>choose(r.name)}>
          <strong>{r.name}</strong><small>{judge(r).tag} · 第 {r.rank} 名</small>
          <div style={{color:r.delta!>0?"var(--up)":r.delta!<0?"var(--down)":"inherit"}}>{r.delta!>0?"↑ ":r.delta!<0?"↓ ":""}{Math.abs(r.delta!)} 位</div>
          <i style={{width:Math.abs(r.delta!)/30*100+"%"}}/></button>)}</div>
        <div className="mb-tabs"><select aria-label="关注行业" value={row.name} onChange={e=>choose(e.target.value)}>{order.map(r=><option key={r.name}>{r.name}</option>)}</select>
          <span>{c.tag}　5 日 {pct(row.returns[5]!)}　20 日 {pct(row.returns[20]!)}　排名 {row.rank!+row.delta!} → {row.rank}</span></div>
        <div className="d21-case"><div><b>支持走强</b>{c.bull}</div><div><b>反证与不足</b>{c.bear}</div></div>
        <div className="d21-sub">复核条件　{c.test}。此前 15 日折算每 5 日 {pct(c.pace)}。</div>
        {opinion&&<details><summary>本次会话 · 同期总监复核</summary><p>{opinion.text}</p><p>{opinion.counter}</p></details>}
        <div className="d21-track"><button className="d21-main" disabled={busy} onClick={()=>prepare(row.name)}>准备多空辩论 ↗</button>
        <small>登记未来 21 日相对沪深 300 判断</small>
        {[1,-1].map(d=><button key={d} disabled={!ready||busy} onClick={()=>lock(d)}>{d===1?"跑赢":"跑输"}</button>)}</div>
        </>}
        <details className="d21-sub"><summary>查看方法与限制</summary>
          <p>上涨家数和站上均线家数均 ≥21 判广泛走强，均 ≤10 判偏弱。两者之差达到 ±6 家标注扩散或收缩，只衡量短长周期差异。</p>
          <p>成长与防御各选五个行业，比较 20 日等权涨幅，差超过 1 个百分点标注占优。样本依次为 {env.members}。</p>
          <p>排名下降至少 5 位且近 5 日下跌为转弱。上升至少 5 位且近 5 日上涨、此前 15 日未涨为修复。此前 15 日上涨且近 5 日增速超过前段等效速度、排名上升至少 5 位为加速。其余前十、5 日和 20 日均上涨且站上均线为延续，余下为观察。仅描述价格特征，不代表未来胜率。</p>
        </details>
      </>}
      <hr/><b>低估值 × 盈利改善</b>
      {screen?.benchmark!=null?<><p>{screen.rows.map(x=>x.name+" "+x.pe.toFixed(1)+" 倍 / +"+x.change.toFixed(1)+" 个百分点").join("　")||"暂无交集"}</p>
      <small>估值 {screen.day} · 报告期 {screen.period} · 覆盖 {screen.coverage} 行业。正 PE 中位数低于行业间中位数，净利增速同比改善。与行情分开核对。</small></>:<p>估值或可比财报覆盖不足，未生成筛选结果。</p>}</>:
      <><h3>全部登记方向胜率 {n?pct(hits/n):"—"}　<small>命中 {hits} / {n}　持平 {tied}　未结算 {books.length-done.length}</small></h3>
      <small>登记次日起取沪深 300 首个收盘至第 22 个收盘，仅核算昨日及以前的数据。持平、未到期及缺数排除。重叠样本不独立，非 ETF 扣费收益。仅保存在此浏览器。V21 按交易日历核对 22 个收盘价；旧记录沿用登记时口径。打开本页或刷新时复核。</small>
      <div className="d21-sub">{groups.slice(1).map(g=>{
        const sample=done.filter(t=>t.case21?.tag===g&&outcome(t)!=="持平")
        return sample.length?<p key={g}>{g} · 命中 {sample.filter(t=>outcome(t)==="命中").length}/{sample.length} · 平均方向超额 {pct(sample.reduce((a,t)=>a+t.side*(t.result!.stock!-t.result!.market!),0)/sample.length)}</p>:null
      })}</div>
      {!books.length&&<p>尚无登记。请先在行业雷达中选择行业和方向。</p>}
      {books.map(t=><details key={key(t)}><summary>{t.day}　{t.row.name} · {t.side>0?"跑赢":"跑输"}　{outcome(t)||t.result?.state||"观察中"}</summary>
        <p>信号 {t.asOf} · 第 {t.row.rank} 名 · 名次变化 {t.row.delta}　{t.result?.count!=null&&t.result.count+"/21"}</p>
        {outcome(t)&&<p>{t.result!.start} 至 {t.result!.end}　行业 {pct(t.result!.stock!)}　沪深 300 {pct(t.result!.market!)}</p>}
        {t.case21?<><p>登记快照 · {t.case21.trend} / {t.case21.style} / {t.case21.tag}</p><p>{t.case21.bull}。{t.case21.bear}。复核条件 · {t.case21.test}</p>
          {t.case21.summary&&<p>总监复核 · {t.case21.summary}　反证 · {t.case21.counter}</p>}</>:<p>旧版登记 · 按原沪深 300 可用收盘记录复核</p>}
        <p>{t.note}</p><button disabled={busy} onClick={()=>{
          const note=prompt("记录判断偏差或下次核对事项",t.note||"")
          if(note===null)return
          try{const saved={...JSON.parse(localStorage.getItem(key(t))!),note};localStorage.setItem(key(t),JSON.stringify(saved));write(books.map(x=>x===t?{...x,note}:x))}
          catch{tell("保存复盘失败")}
        }}>记录复盘</button></details>)}</>}
  </section>
}
