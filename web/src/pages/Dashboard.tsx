import {useEffect,useState} from "react"
import {get} from "../api/client"
import type {Daily} from "./Brief"
import type {Entry} from "./Archive"
import type {Item} from "./briefMath"
import {current,climate} from "./cockpitMath"
import {type Profile,type Watch,today,risks} from "./memoryMath"
import {agenda,exposure,leaders,phase,recent,taskKey,tasks} from "./deskMath"
import "./dashboard.css"

const indices=[["sh000001","上证指数"],["sz399001","深证成指"],["sz399006","创业板指"],["sh000300","沪深300"]]
type Quote={symbol:string;price:number|null;change_pct:number|null;updated_at:string|null}
const fmt=(v:number)=> (v>0?"+":"")+v.toFixed(2)+"%"
const tone=(v:number)=>v>0?"d15-up":v<0?"d15-down":""
const sector=(name:string):Watch=>({name,industry:name,code:""})
function jump(selector:string){
  document.querySelector(selector)?.scrollIntoView({block:"center"})
}
export default function Dashboard({daily,profile,rows,items,gaps,restore,prepare,filter,busy,archiveError}:{
  daily:Daily;profile:Profile|null;rows:Entry[];items:Item[];gaps:string[];restore:(a:Entry)=>void
  prepare:(w:Watch,g:string)=>void;filter:(kind:string)=>void;busy:boolean;archiveError:boolean
}){
  const day=today()
  const [overview,setOverview]=useState(false)
  const [quotes,put]=useState<Quote[]>(),[fetching,wait]=useState(true)
  const [period,span]=useState(20),[mode,switchMode]=useState("领先")
  const [tab,view]=useState("任务"),[expanded,expand]=useState(false)
  useEffect(()=>{
    let live=true
    wait(true);put(undefined)
    get<Quote[]>("/market/quote?symbols="+indices.map(x=>x[0]).join(","))
      .then(x=>{if(live&&Array.isArray(x))put(x)}).catch(()=>{}).finally(()=>{if(live)wait(false)})
    return ()=>{live=false}
  },[daily.tick])
  const {feed,history,pins,pin}=daily
  const data=feed?.rows??[],watch=profile?.watch??[]
  const ranked=leaders(data,period,mode,watch)
  const top=ranked.slice(0,5)
  const scale=Math.max(.0001,...top.map(r=>Math.abs(r.returns[period]!)))
  const market=climate(data,feed?.asOf||"",day)
  const usable=feed&&recent(feed.asOf,day)&&data.filter(r=>Number.isFinite(r.returns[20])).length===31
  const book=exposure(current,day)
  const schedule=agenda(profile&&!archiveError?rows:[],profile?.closed??{},day)
  const queue=tasks(pins,[...items.flatMap(i=>i.watch?[i.watch]:[]),...watch,...(usable?leaders(data,20,"领先",watch).slice(0,2).map(r=>sector(r.name)):[])])
  const alerts=items.filter(i=>["条件触发","持仓风险"].includes(i.kind))
  const pinned=(w:Watch)=>pins.some(x=>taskKey(x)===taskKey(w))
  function toggle(w:Watch){
    pin(pinned(w)?pins.filter(x=>taskKey(x)!==taskKey(w)):[w,...pins])
    view("任务");expand(false)
  }
  const group=tab==="任务"?queue:tab==="日程"?schedule.list:history
  const count=expanded?group.length:4
  function go(kind:string){
    filter(kind)
    requestAnimationFrame(()=>jump(".brief14"))
  }
  return <div className="dash15">
    <div className="bar19">
      <button aria-expanded={overview} onClick={()=>setOverview(!overview)}>{overview?"收起概览 ↑":"市场与组合 ↓"}</button>
      <span className={usable?"":"lag19"}>申万日线 {feed?.asOf||"暂无日期"}{!usable&&" · 日期或覆盖待核对，仅供历史参考"}</span>
      <button disabled={busy||fetching} onClick={daily.reload}>刷新</button>
    </div>
    {overview&&<>
    <div className="d15-quotes">{indices.map(([symbol,label])=>{
      const q=quotes?.find(x=>x.symbol?.toLowerCase()===symbol),stamp=q?.updated_at?.slice(0,10)||""
      const change=q?.change_pct
      return <a href="#market" key={symbol}><b>{label}</b><div><strong>{q?.price!=null&&q.price>0?q.price.toFixed(2):"—"}</strong>
        {change!=null&&Number.isFinite(change)&&<em className={tone(change)}>{fmt(change)}</em>}</div>
        <small>{fetching?"读取行情…":!q?"行情不可用":!stamp?"时间缺失":(recent(stamp,day)?"":"日期待核对 · ")+q.updated_at!.replace("T"," ").slice(0,16)}</small></a>
    })}</div>
    <div className="d15-grid">
      <section className="d15-panel">
        <header><b>行业强弱</b><a href="#rotation">申万全景 ↗</a></header>
        <div className="d15-line"><small>{feed?.asOf||"缺少日线"} · {usable?"20 日上涨 "+data.filter(r=>r.returns[20]!>0).length+" / 31":"日期或覆盖待核对"}</small><small title="以20日上涨占比与站上120日均线占比的均值衡量。低于35%风险偏高，高于65%偏低。">市场风险 {market.label}</small></div>
        <div className="d15-line"><div>{[5,20,60].map(n=><button key={n} aria-pressed={n===period} onClick={()=>span(n)}>{n}日</button>)}</div>
          <div>{["领先","落后","关注"].map(m=><button key={m} aria-pressed={mode===m} onClick={()=>switchMode(m)}>{m}</button>)}</div></div>
        <div className="d15-ranks">{top.map(r=>{
          const v=r.returns[period]!,w=sector(r.name)
          return <div key={r.name}>
            <button title="准备 20 日轮动复核" className="d15-name" onClick={()=>prepare(w,"多空辩论")}>{r.name}</button>
            <div className="d15-track"><i className={tone(v)} style={{width:Math.abs(v)/scale*50+"%",[v<0?"right":"left"]:"50%"}}/></div>
            <b className={tone(v)}>{fmt(v*100)}</b>
            <button aria-label={(pinned(w)?"取消置顶":"置顶任务")+r.name} onClick={()=>toggle(w)}>{pinned(w)?"✓":"＋"}</button>
          </div>
        })}</div>
        {!top.length&&<p>{mode==="关注"?"暂无可比关注行业，请先添加关注。":"无可用区间收益。"}</p>}
        <div className="d15-breadth"><small>站上 120 日均线　{market.n?market.above+" / "+market.n:"—"}</small>
        <div>{data.map(r=><i key={r.name} title={r.name+(r.above==null?" · 缺数据":r.above?" · 线上":" · 线下")} className={r.above==null?"":r.above?"d15-up":"d15-down"}/>)}</div></div>
        <small>竖线为零 · 点击行业准备 20 日轮动复核 · ＋ 置顶</small>
      </section>
      <section className="d15-panel">
        <header><b>组合与风险</b><a href="#personal">组合管理 ↗</a></header>
        {book?<><small>{book.asOf} · {book.valid?"个人摘要":"历史摘要，待更新"}</small>
          <div className="d15-hold">{book.parts.slice(0,3).map(([name,w])=><div key={name}><span>{name}</span><i style={{width:Math.min(1,w)*100+"%"}}/><b>{(w*100).toFixed(1)}%</b></div>)}</div>
          <small>市场 β {book.beta?.toFixed(2)??"—"}　未穿透 {(book.unknown*100).toFixed(1)}%</small></>:
          <div className="d15-empty"><b>{current?.demo?"示例组合已排除":"尚无个人摘要"}</b><p>在组合管理中选择“带摘要回首页”，即可查看行业权重和集中度。</p><a href="#personal">带入组合 ↗</a></div>}
        <div className="d15-line"><b>风险与证伪</b><small>{busy?"核查中":alerts.length+" 条提醒"}</small></div>
        {!busy&&!alerts.length&&<small>已检查范围内暂无触发项。</small>}
        {!busy&&alerts.slice(0,2).map((x,i)=><button key={i} className="d15-alert" onClick={()=>go(x.kind)}>{x.title} ↘</button>)}
        {!!gaps.length&&<button className="d15-gap" onClick={()=>{go("全部");requestAnimationFrame(()=>{const d=document.querySelector<HTMLDetailsElement>(".brief14 details");if(d){d.open=true;jump(".brief14 details")}})}}>核对 {gaps.length} 项数据缺口 ↓</button>}
      </section>
      <section className="d15-panel">
        <header><b>智能体与研究日程</b><small>{profile&&!archiveError?schedule.due+" 项到期":"日程不可用"}</small></header>
        <div className="d15-line"><div>{["任务","日程","本次结果"].map((m,i)=><button key={m} aria-pressed={tab===m} onClick={()=>{view(m);expand(false)}}>{m} {[queue.length,schedule.list.length,history.length][i]}</button>)}</div></div>
        {tab==="任务"&&queue.slice(0,count).map(w=><div key={taskKey(w)} className="d15-task">
          <div><b>{w.name}</b><small>{w.code?"公司研究 · 估值分析":"行业轮动 · 行业筛选"}</small></div>
          <button aria-label={(pinned(w)?"移出置顶":"优先处理")+w.name} aria-pressed={pinned(w)} onClick={()=>toggle(w)}>{pinned(w)?"已置顶":"置顶"}</button>
          <button aria-label={"调入"+w.name} onClick={()=>prepare(w,w.code?risks[profile?.risk||"均衡"]:"多空辩论")}>调入 ↗</button>
        </div>)}
        {tab==="日程"&&schedule.list.slice(0,count).map(a=><button key={a.id} className="d15-event" onClick={()=>restore(a)}><small>{a.due} · {a.due<=day?"到期":"待复核"}</small>{a.run.q}</button>)}
        {tab==="本次结果"&&history.slice(0,count).map((h,i)=><button className="d15-event" key={i} onClick={()=>daily.resume(structuredClone(h))}><small>{h.time} · {phase(h)}</small>{h.q}</button>)}
        {!group.length&&<p>{tab==="日程"?"归档时填写复核日期，待办会按日期排列。":tab==="本次结果"?"开始研究后，返回驾驶舱可查看本次结果。":"关注公司或置顶行业后可调入任务。"}</p>}
        {group.length>4&&<button onClick={()=>expand(!expanded)}>{expanded?"收起":"查看其余 "+(group.length-4)+" 项"}</button>}
        <small>{tab==="任务"?"调入仅预填问题，模型调用需确认。":tab==="日程"?"点击查看历史快照。":"仅本次会话，最多 8 项。"}</small>
      </section>
    </div>
    </>}
  </div>
}
