import {useEffect,useState} from "react"
import {get} from "../api/client"
import {analyse,cutoffScore,exposureView,transfer,type Position,type Reference,type Snapshot} from "./portfolioMath"

type Trend={name:string;rank:number|null;delta:number|null;returns:Record<number,number|null>;above:boolean|null}
type Board={asOf:string;previous:string|null;rows:Trend[]}
const pct=(v:number|null)=>v==null?"—":(100*v).toFixed(2)+"%"
const signed=(v:number|null)=>v==null?"—":(v>0?"+":"")+(100*v).toFixed(2)
const beta=(v:number|null)=>v==null?"—":v.toFixed(2)

export default function Diagnosis({positions,reference,day}:{positions:Position[];reference:Reference;day:string}){
  const [board,setBoard]=useState<Board>()
  const [score,setScore]=useState<Snapshot>()
  const [ready,done]=useState(false)
  const [all,expand]=useState(false)
  const [from,source]=useState(0)
  const [to,dest]=useState(1)
  const [amount,change]=useState("0")
  useEffect(()=>{
    let active=true
    Promise.allSettled([get<Board>("/rotation?period=20&as_of="+day),get<Snapshot[]>("/rotation/archive")]).then(([daily,months])=>{
      if(!active)return
      if(daily.status==="fulfilled"&&daily.value.asOf<=day)setBoard(daily.value)
      if(months.status==="fulfilled")setScore(cutoffScore(months.value,day))
      done(true)
    })
    return ()=>{active=false}
  },[day])
  const options=positions.map(p=>p.name+" · "+p.code)
  if(!positions.some(p=>p.kind==="现金"))options.push("现金")
  const before=analyse(positions,reference)
  const trial=amount.trim()?transfer(positions,from,to,Number(amount)):null
  const after=trial?analyse(trial,reference):null
  const base=exposureView(reference.universe,before.sectors)
  const next=after?exposureView(reference.universe,after.sectors):null
  const same=after&&after.ids.length===before.ids.length
  const trend=(name:string)=>board?.rows.find(t=>t.name===name)
  const weak=base.rows.filter(r=>{
    const t=trend(r.name)
    return r.weight>0&&t?.above===false&&(t.delta??0)<0
  })
  const stale=board&&Math.abs(Date.parse(day)-Date.parse(board.asOf))>7*86400000
  const compare=[
    ["前三行业占比",pct(base.top3),pct(next?.top3??null)],
    ["现金",pct(before.cash),pct(after?.cash??null)],
    ["未穿透",pct(before.unknown),pct(after?.unknown??null)],
    ["沪深300 β",beta(before.mb),same?beta(after.mb):"—"],
    ["年化波动",pct(before.vol),same?pct(after.vol):"—"],
  ]
  return <section className="diag">
    <div className="pc-line"><h3>组合诊断与调整模拟</h3>
    <small>{ready?"申万日线 "+(board?.asOf??"缺失")+" · 五维评分 "+(score?.date??"无可用快照"):"正在读取轮动数据…"}</small></div>
    <div className="dg-insight">
      <b>已识别 {pct(base.covered)}　·　等权参考 {base.covered?pct(base.base):"—"} / 行业</b>
      <p>{base.covered?base.rows[0].name+"占组合 "+pct(base.rows[0].weight)+"，相对等权偏差 "+signed(base.rows[0].gap)+" 个百分点。":"没有已识别的行业敞口。"}
      {weak.length?" 截至日线样本末日，"+weak.map(r=>r.name).join("、")+"的 20 日涨幅排名下降，且未站上 120 日均线。":""}</p>
      {stale&&<b>日线比查询日期早超过 7 天，仅供历史对照。</b>}
    </div>
    <div className="dg-form">
      <label>从<select value={from} onChange={e=>{source(+e.target.value);if(to===+e.target.value)dest(from);change("0")}}>
        {positions.map((_,i)=><option key={i} value={i}>{options[i]}</option>)}</select></label>
      <label>转至<select value={to} onChange={e=>dest(+e.target.value)}>
        {options.map((s,i)=><option key={i} disabled={from===i} value={i}>{s}</option>)}</select></label>
      <label>模拟金额（元）<input type="number" min="0" step="any" max={positions[from].value} value={amount} onChange={e=>change(e.target.value)}/></label>
      <button onClick={()=>change(String(positions[from].value))}>全部转出</button>
      <button onClick={()=>change("0")}>重置金额</button>
    </div>
    {!after&&<p role="alert">请输入 0 至 {positions[from].value.toLocaleString()} 元之间的金额。</p>}
    <div className="dg-metrics">{compare.map(([label,a,b])=><div key={label}><small>{label}</small><b>{a} → {b}</b></div>)}</div>
    <small>当前 → 模拟。仅在导入持仓和现金间转移，不计费用，不修改原持仓。{after&&!same?"共同样本发生变化，模拟 β 和波动率不作比较。":""}</small>
    <div className="pc-line"><b>申万一级行业对照</b><button onClick={()=>expand(!all)}>{all?"仅看持有":"查看全部 "+reference.universe.length+" 个行业"}</button></div>
    <div className="pc-scroll"><table><thead><tr>{["行业","当前","偏离等权 (百分点)","模拟","变化 (百分点)","20 日涨幅","排名","5 日名次变化","120 日均线","月末五维分"].map(h=><th key={h}>{h}</th>)}</tr></thead>
    <tbody>{base.rows.filter(r=>all||r.weight>0).map(r=>{
      const t=trend(r.name),s=score?.rows.find(x=>x.name===r.name)
      const w=next?.rows.find(x=>x.name===r.name)?.weight
      return <tr key={r.name}><td>{r.name}</td><td>{pct(r.weight)}</td>
        <td><div className="dg-gap"><span><i style={{width:Math.abs(r.gap??0)*50+"%",left:50+Math.min(0,r.gap??0)*50+"%"}}/></span>{signed(r.gap)}</div></td>
        <td>{pct(w??null)}</td><td>{signed(w==null?null:w-r.weight)}</td>
        <td>{pct(t?.returns[20]??null)}</td><td>{t?.rank??"—"}</td><td>{t?.delta==null?"—":t.delta===0?"持平":t.delta>0?"↑ "+t.delta:"↓ "+(-t.delta)}</td>
        <td>{t?.above==null?"—":t.above?"上方":"下方或持平"}</td><td>{s?s.score.toFixed(2)+(s.miss!=="00000"?" *":""):"—"}</td></tr>
    })}</tbody></table></div>
    <small>偏离为当前权重减去已识别行业总权重的 1/{reference.universe.length}，正为超配，负为低配。排名仅比较有效行业{board?"（"+board.rows.filter(r=>r.rank!=null).length+" 个）":""}，名次变化对比 {board?.previous??"—"}。五维分为历史归档，* 表示有缺失项。各数据源独立截取，未用于收益预测。</small>
  </section>
}
