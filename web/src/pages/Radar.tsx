import {recent} from "./deskMath"
import {useEffect,useState} from "react"
import {get,post,type NewsFeedItem} from "../api/client"
import {matches,symbolFor,type Sector,type Summary} from "./cockpitMath"
import {worsened,type Company} from "./askMath"
import {sessionTime,breadth,movement} from "./radarMath"
import "./radar.css"

type Val={code:string;day:string|null;pe:{rank:number|null};previous:number|null}
type Notice={type:string;title:string;note:string;href:string}
const pct=(v:number)=> (v*100).toFixed(1)+"%"
const stock=(code:string)=>"#equity/0/"+code
function due(day:string){
  const list:Notice[]=[]
  try{
    for(const key of Object.keys(localStorage)){
      if(!/^quant\.thesis\.\d{6}$/.test(key))continue
      try{
        const v=JSON.parse(localStorage.getItem(key)||"[]")
        const code=key.slice(-6)
        if(Array.isArray(v)&&v[3]&&v[3]<=day)list.push({type:"复核",title:code+" · "+(v[2]||"检查原投资逻辑"),note:v[3]+" 到期 · 需人工判断",href:stock(code)})
      }catch{continue}
    }
  }catch{return []}
  return list
}
export default function Radar({board,watch,snap,news,rev}:{board?:{asOf:string;rows:Sector[]};watch:string[];snap?:Summary;news?:NewsFeedItem[];rev:number}){
  const [tab,choose]=useState("全部")
  const [checked,mark]=useState<string[]>([])
  const [companies,set]=useState<Company[]>(),[vals,fill]=useState<Val[]>()
  const [failure,warn]=useState("")
  const codes=watch.filter(symbolFor).join(",")
  const held=snap?.codes.join(",")??""
  const {day,clock,phase}=sessionTime(new Date())
  useEffect(()=>{
    let live=true
    set(undefined);fill(undefined);warn("")
    const tickers=codes?codes.split(","):[]
    Promise.allSettled([tickers.length?post<Val[]>("/assistant/watch",{codes:tickers}):Promise.resolve([] as Val[]),
      (held||codes)?get<Company[]>("/assistant/coverage"):Promise.resolve([] as Company[])]).then(([v,c])=>{
      if(!live)return
      if(v.status==="fulfilled")fill(v.value)
      if(c.status==="fulfilled")set(c.value)
      warn([v.status==="rejected"?"估值不可用":"",c.status==="rejected"?"财务不可用":""].filter(Boolean).join(" · "))
    })
    return ()=>{live=false}
  },[codes,held,rev])
  const list=due(day)
  const rows=board?.rows.filter(r=>r.returns[20]!=null)??[]
  const bins=breadth(rows.map(r=>r.returns[20]!))
  const max=Math.max(1,...bins)
  const names=new Set([...watch,...snap?.weights.map(w=>w[0])??[]])
  const focus=[...new Set([...(snap?.codes??[]),...watch.filter(symbolFor)])]
  const people=focus.map(code=>companies?.find(c=>c.code===code))
  for(const item of news??[]){
    const hits=matches(item.symbols,focus)
    if(hits.length&&/公告/.test(item.title+item.source_label))list.push({type:"公告",title:item.title,note:hits.join(" / ")+" · "+(item.published_at?.slice(0,16)||"时间未知"),href:/^https?:\/\//.test(item.url)?item.url:"#news"})
  }
  for(const c of people){
    if(c?.pair&&worsened(c.pair))list.push({type:"财务",title:c.name+" · 至少两项指标走弱",note:c.pair.end+" 对比 "+c.pair.previous,href:stock(c.code)})
  }
  for(const v of vals??[]){
    if(v.pe.rank!=null&&v.pe.rank<=.2)list.push({type:"估值",title:v.code+" · "+(v.previous!=null&&v.previous>.2?"新进入":"处于")+" PE 低分位",note:v.day+" · 历史分位 "+pct(v.pe.rank),href:stock(v.code)})
  }
  for(const r of rows){
    const signal=movement(r.rank,r.delta)
    if(signal)list.push({type:"轮动",title:(names.has(r.name)?"★ ":"")+r.name+" · "+signal,note:board?.asOf+" · 第 "+(r.rank!+r.delta!)+" → "+r.rank+" 名",href:"#rotation/0/20-"+encodeURIComponent(r.name)})
  }
  const title=(x:Notice)=>[day,x.type,x.title,x.note].join("|")
  const shown=list.filter(x=>tab==="全部"||x.type===tab)
  const open=list.filter(x=>!checked.includes(title(x)))
  const valid=people.filter(c=>worsened(c?.pair??null)!=null).length
  const summary=board&&Date.parse(day)-Date.parse(board.asOf)>604800000?"行业日线已超过七天，排名仅供历史对照。":rows.length?rows.filter(r=>r.returns[20]!>0).length+" / "+rows.length+" 个行业近 20 日上涨，"+rows[0].name+"涨幅排名第一，"+rows[rows.length-1].name+"居末。":"行业日线暂不可用或尚未核验。"
  const notes=[summary,"直接持股与自选 "+focus.length+" 只，财务可比 "+valid+" 只。自选 PE 有效 "+(vals?.filter(v=>v.pe.rank!=null).length??0)+" / "+watch.filter(symbolFor).length+" 只。",
    phase==="盘前"?"优先核对隔夜公告和到期观点。":phase==="盘后"?"核对行业排名变化，再对照持仓与原判断。":"按已入库快照复核，留意数据截止日。"]
  function download(){
    const txt=[day+" "+phase+"研究简报 · "+clock+" 北京时间",snap?.demo?"示例持仓":"", "申万日线 "+(board?.asOf??"缺失"),...notes,failure,news?"资讯样本 "+news.length:"资讯未加载",...list.map(x=>(checked.includes(title(x))?"已复核 ":"待复核 ")+x.type+" · "+x.title+" · "+x.note+" "+x.href)].join("\n\n")
    const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([txt],{type:"text/plain"}));a.download=day+phase+"研究简报.txt";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
  }
  return <div className="v8-radar" style={!board?{gridTemplateColumns:"repeat(auto-fit,minmax(min(330px,100%),1fr))"}:undefined}>
    {board&&<section><h3>行业涨跌分布 <small>20 日</small></h3>
      <div className="v8-bars">{bins.map((v,i)=><div key={i}><b>{v}</b><i style={{height:64*v/max,color:i<3?"var(--down)":i===3?"var(--muted)":"var(--up)"}}/><small>{["＜−10","−10","−5","平","0+","5+","≥10"][i]}</small></div>)}</div>
      <small>区间下界（%） · {board?.asOf??"日线缺失"}</small>
      {board&&!recent(board.asOf,day)?<p className="lag19">行业日线日期待核对，已收起排名。<a href="#rotation">查看历史</a></p>:<div className="v8-leads">{rows.slice(0,3).map(r=><a href={"#rotation/0/20-"+encodeURIComponent(r.name)} key={r.name}>{r.name}<b className={r.returns[20]!>0?"qd-up":"qd-down"}>{pct(r.returns[20]!)}</b></a>)}</div>}
    </section>}
    <section><div className="qd-line"><h3>{phase}研究简报</h3><button onClick={download}>导出简报</button></div>
      <small>{day} {clock} 北京时间 · {snap?.demo?"示例持仓":snap?"个人摘要":"未带入持仓"}</small>
      {notes.map(n=><p key={n}>{n}</p>)}
      <small>日线 {board?.asOf??"缺失"} · {news?"资讯 "+news.length+" 条":"资讯未加载"} · 快照非实时</small>
      {failure&&<p>{failure}</p>}
    </section>
    <section><div className="qd-line"><h3>监控中心 <em>{open.length} 待复核</em></h3><small>勾选仅本次页面有效</small></div>
      <div className="v8-filter">{["全部","公告","财务","估值","轮动","复核"].map(t=><button key={t} aria-pressed={t===tab} onClick={()=>choose(t)}>{t}</button>)}</div>
      <div className="v8-events">{shown.map((x,i)=><div key={i}><input type="checkbox" aria-label={"复核 "+x.title} checked={checked.includes(title(x))} onChange={e=>mark(e.target.checked?[...checked,title(x)]:checked.filter(k=>k!==title(x)))}/>
        <em>{x.type}</em><a href={x.href} target={x.href.startsWith("http")?"_blank":undefined} rel="noreferrer">{x.title}<small>{x.note}</small></a></div>)}
        {!shown.length&&<p>当前可用数据未匹配此类提醒。</p>}</div>
      <details><summary>规则与覆盖</summary>近 72 小时至多 200 条资讯按代码和公告字样匹配。财务按营收增速、净利增速、ROE 与上年同期相比至少两项下降。自选股 PE 正值历史分位 ≤20%，最少 60 条。20 日排名与五个交易日前相比进出前五，★ 为持有或关注行业。复核按本地笔记日期提醒，不自动判断证伪。数据缺失可能漏报。</details>
    </section>
  </div>
}
