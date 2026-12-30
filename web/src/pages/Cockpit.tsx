import Radar from "./Radar"
import {useEffect,useState} from "react"
import {get,type NewsFeedItem} from "../api/client"
import {climate,current,matches,publish,symbolFor,type Sector} from "./cockpitMath"

type Quote={symbol:string;name:string;price:number|null;change_pct:number|null;updated_at:string|null}
const fmt=(v:number|null|undefined)=>v==null?"—":(100*v).toFixed(1)+"%"
const key="quant.watch.v5"
function read():string[]{
  try{
    const a=JSON.parse(localStorage.getItem(key)||"[]")
    return Array.isArray(a)?a.filter(x=>typeof x==="string").slice(0,30):[]
  }catch{return []}
}
function Link({r}:{r:NewsFeedItem}){
  return <a className="qd-item" href={/^https?:\/\//i.test(r.url)?r.url:"#news"} target="_blank" rel="noreferrer">
    <small>{r.published_at?.slice(0,16).replace("T"," ")||"时间未知"} · {r.source_label}</small><br/>{r.title}</a>
}
export default function Cockpit({board,day,news,rev}:{board?:{rows:Sector[];asOf:string};day:string;news?:NewsFeedItem[];rev:number}){
  const [snap,set]=useState(current)
  const [watch,update]=useState(read)
  const [code,edit]=useState("")
  const [error,warn]=useState("")
  const [quotes,fill]=useState<Quote[]>()
  const [failed,fail]=useState(false)
  const [ann,toggle]=useState(false)
  const symbols=watch.map(symbolFor).filter(Boolean).join(",")
  useEffect(()=>{
    let live=true
    fill(undefined);fail(false)
    if(symbols)get<Quote[]>("/market/quote?symbols="+symbols).then(q=>{if(live)fill(q)}).catch(()=>{if(live)fail(true)})
    return ()=>{live=false}
  },[symbols,rev])
  function store(next:string[]){
    update(next);warn("")
    try{localStorage.setItem(key,JSON.stringify(next));window.dispatchEvent(new Event("watch47"))}catch{warn("自选仅本次有效，浏览器存储不可用")}
  }
  function add(v:string){
    if(!v||watch.includes(v))return
    if(watch.length>=30)return warn("最多关注 30 项")
    store([...watch,v]);edit("")
  }
  const rows=board?.rows??[]
  const m=climate(rows,board?.asOf||"",day)
  const weak=snap?.weights.filter(([n])=>{
    const r=rows.find(x=>x.name===n)
    return r?.above===false&&(r.delta??0)<0
  })??[]
  const targets=[...new Set([...(snap?.codes??[]),...watch.filter(symbolFor)])]
  const hits=news?.filter(r=>matches(r.symbols,targets).length&&(!ann||/公告/.test(r.title+" "+r.source_label)))
  const top=snap?.weights[0]
  return <>
    <Radar board={board} watch={watch} snap={snap} news={news} rev={rev}/>
    {board&&<div className="cp-main">
      <section>
        <div className="qd-line"><h3>市场风险温度</h3><small>申万一级 · {board?.asOf||"无日线"}</small></div>
        <div className="cp-head"><strong>{m.label}</strong><span>行业广度 {fmt(m.ratio)}</span></div>
        <div className="cp-track"><i style={{width:fmt(m.ratio??0)}}/></div>
        <p>20 日上涨 {m.rising}/{m.n}　·　站上 120 日线 {m.above}/{m.n}</p>
        <details><summary>查看分级依据</summary>两项有效行业占比的均值低于 35% 为风险偏高，高于 65% 为偏低。有效行业不足 25 个或行情超过 7 个自然日不评级。仅为观察规则，未经收益验证。</details>
      </section>
      {snap&&<section>
        <div className="qd-line"><h3>{snap?.demo?"示例组合":"个人组合"}复核</h3>{snap?<button onClick={()=>{publish();set(undefined)}}>清除摘要</button>:<a href="#personal">导入持仓 →</a>}</div>
        {snap?<><div className="cp-head"><strong>{top?top[0]+" "+fmt(top[1]):"无已识别行业"}</strong><span>β {snap.beta?.toFixed(2)??"—"}</span></div>
          <p>未穿透 {fmt(snap.unknown)} · {weak.length?"排名下降且未站上均线的敞口 "+fmt(weak.reduce((a,x)=>a+x[1],0))+"（"+weak.map(x=>x[0]).join("、")+"）":"暂无可确认的双重走弱行业"}</p>
          <small>查询 {snap.query} · 共同样本截至 {snap.asOf} · 20 日排名较 5 日前变化，均线为 120 日。{snap.asOf!==board?.asOf?"日期不一致，请分开复核。":""}</small></>:
          <p>在个人组合页确认持仓后，点击「带摘要回首页」查看最大行业敞口、走弱行业和股票相关资讯。刷新页面自动清除。</p>}
      </section>}
    </div>}
    <div className="qd-grid v8-watch">
      <section>
        <div className="qd-line"><h3>我的自选 <small>{watch.length}/30</small></h3><small>仅保存在此浏览器</small></div>
        <form className="qd-line" onSubmit={e=>{e.preventDefault();if(symbolFor(code))add(code);else warn("请输入六位 A 股代码")}}>
          <input aria-label="自选股票" placeholder="六位股票代码" value={code} maxLength={6} onChange={e=>edit(e.target.value.trim())}/>
          <button type="submit">添加股票</button>
          <select aria-label="关注行业" value="" onChange={e=>add(e.target.value)}><option value="">＋ 关注行业</option>{rows.map(r=><option key={r.name} disabled={watch.includes(r.name)}>{r.name}</option>)}</select>
        </form>
        {error&&<small role="alert">{error}</small>}
        {!watch.length&&<p>添加股票查看收盘快照，添加行业跟踪 20 日表现和排名变化。</p>}
        {watch.map(v=>{
          const sym=symbolFor(v),q=quotes?.find(x=>x.symbol.toLowerCase()===sym),r=rows.find(x=>x.name===v)
          return <div key={v} className="cp-row"><b>{sym?<a href={"#equity/0/"+v}>{q?.name} {v}</a>:v}</b>
            <span>{sym?q?(q.price??"—")+" · "+(q.change_pct==null?"—":q.change_pct.toFixed(2)+"%"):failed?"读取失败":quotes?"无快照":"读取中":fmt(r?.returns[20])+" · 第 "+(r?.rank??"—")+" 名"}</span>
            <small>{sym?q?.updated_at?.slice(0,16).replace("T"," "):"5 日名次 "+(r?.delta==null?"—":r.delta>0?"↑"+r.delta:r.delta<0?"↓"+(-r.delta):"持平")}</small>
            <button aria-label={"移除"+v} onClick={()=>store(watch.filter(x=>x!==v))}>×</button></div>
        })}
      </section>
      <section>
        <div className="qd-line"><h3>持仓与自选股资讯</h3><button aria-pressed={ann} onClick={()=>toggle(!ann)}>仅公告线索</button></div>
        <small>近 72 小时最多 200 条，按股票代码标签匹配。公告按标题或来源筛选，覆盖有限。</small>
        {hits?.slice(0,4).map(r=><div key={r.id}><b>{matches(r.symbols,targets).map(c=>(snap?.codes.includes(c)?"持仓 ":"自选 ")+c).join(" · ")}</b><Link r={r}/></div>)}
        {!hits?.length&&<p>{!targets.length?"等待添加股票或带回摘要":!news?"暂无资讯数据":"当前范围无匹配条目"}</p>}
      </section>
    </div>
  </>
}
