import {useEffect,useState} from "react"
import {get} from "../api/client"
import {ask31} from "./bridge31"
import "./rotation.css"

const labels={market:"行业等权基准",allocation:"仓位影响",selection:"行业选择",tracking:"ETF 跟踪偏差",cost:"交易费用",unknown:"未拆分盈亏"}
type Parts=Record<keyof typeof labels,number>
type Day=Parts&{day:string;pnl:number;complete:boolean}
type Item={code:string;industry:string;pnl:number;tracking:number;selection:number;unknown:number;days:number;covered:number}
type Result={start:string;end:string;parts:Parts;pnl:number;missing:string[];daily:Day[];rows:Item[];inception:boolean}
const money=(x:number)=>(x>=.005?"+":"")+(Math.abs(x)<.005?0:x).toLocaleString("zh-CN",{minimumFractionDigits:2,maximumFractionDigits:2})
const tone=(x:number)=>x>=.005?"rise":x<=-.005?"fall":""
const keys=Object.keys(labels) as (keyof Parts)[]
const ranges=[[1,"当日"],[5,"近 5 日"],[20,"近 20 日"],[0,"成立以来"]] as const

function explanation(r:Result){
  const top=r.rows[0]
  const lines=[r.start===r.end?r.end:r.start+" 至 "+r.end,"模拟账户净盈亏 "+money(r.pnl)+" 元。"]
  if(top&&Math.abs(top.pnl)>=.005)lines.push("持仓中影响最大的是"+top.industry+" "+top.code+"，费前贡献 "+money(top.pnl)+" 元。")
  if(!r.rows.length)lines.push(r.parts.cost<-.005?"期内没有隔夜持仓，净亏损来自交易费用。":"期内没有隔夜持仓。")
  if(!r.missing.length&&Math.abs(r.parts.allocation)>=.005)lines.push(r.parts.allocation>0?"留存现金减轻了行业下跌的影响。":"留存现金使账户少获得了一部分行业涨幅。")
  if(r.missing.length)lines.push(r.missing.length+" 天行业行情不全，只对齐备日期拆分。")
  else if(r.rows.length){
    const driver=(["allocation","selection","tracking","cost"] as const).slice().sort((a,b)=>Math.abs(r.parts[b])-Math.abs(r.parts[a]))[0]
    if(Math.abs(r.parts[driver])>=.005)lines.push("相对满仓等权基准，影响最大的项目是"+labels[driver]+"，贡献 "+money(r.parts[driver])+" 元。")
  }
  return lines.join(" ")
}

export default function Attribution38({day,initial=1,ai=false}:{day?:string;initial?:number;ai?:boolean}){
  const [count,range]=useState(initial),[r,show]=useState<Result>(),[issue,fail]=useState("")
  useEffect(()=>{
    let live=true
    show(undefined);fail("")
    get<Result&{issue?:string}>("/rotation/attribution38?count="+count+(day?"&end="+encodeURIComponent(day):"")).then(x=>{
      if(live){if(x.issue)fail(x.issue);else show(x)}
    }).catch(()=>{if(live)fail("无法读取模拟账本，请检查后端版本")})
    return ()=>{live=false}
  },[day,count])
  const max=r?Math.max(.01,...Object.values(r.parts).map(Math.abs)):1
  return <div style={{display:"grid",gap:10,gridTemplateColumns:"minmax(0,1fr)"}}>
    <div className="rot-line"><b>{ai?"模拟账户复盘 · 本地核验":"盈亏归因"}</b>
      <select aria-label="归因区间" value={count} onChange={e=>range(+e.target.value)}>{ranges.map(([n,t])=><option key={n} value={n}>{t}</option>)}</select>
      {r&&!ai&&<button onClick={()=>ask31("rotation",{page:"paper38",label:"模拟账户盈亏归因",prompt:"模拟账户盈亏归因",day:r.end,period38:count})}>去 AI 投研复盘 ↗</button>}
    </div>
    {issue?<div role="status">{issue}</div>:!r?<small>正在核对账本…</small>:<>
      <div style={{lineHeight:1.7}}>{explanation(r)}</div>
      {r.missing.length>0&&<small>缺行情日期 {r.missing.join("、")}。下列前四项仅含数据完整日，缺失日持仓盈亏单列。</small>}
      {keys.filter(k=>k!=="unknown"||r.missing.length).map(k=>{
        const v=r.parts[k],width=50*Math.abs(v)/max
        const unavailable=r.missing.length===r.daily.length&&k!=="cost"&&k!=="unknown"
        return <div key={k} style={{display:"grid",alignItems:"center",gridTemplateColumns:"7.2em minmax(24px,1fr) minmax(82px,auto)",gap:6,fontVariantNumeric:"tabular-nums"}}>
          <span>{labels[k]}</span><div style={{height:8,background:"var(--bg)",position:"relative"}}><div style={{position:"absolute",left:"50%",top:-2,height:12,borderLeft:"1px solid var(--border)"}}/>
          <div style={{position:"absolute",height:8,left:(v<0?50-width:50)+"%",width:width+"%",background:v<0?"#129974":"#e7685c",borderRadius:3}}/></div>
          <b className={tone(v)} style={{textAlign:"right"}}>{unavailable?"—":money(v)}</b></div>
      })}
      <details open={ai}><summary>持仓贡献与逐日核对 · 元</summary>
        {!!r.rows.length&&<div className="rot-scroll"><table><thead><tr>{["行业","ETF","持有日","费前盈亏","行业选择","跟踪偏差","未拆分"].map(h=><th key={h}>{h}</th>)}</tr></thead>
        <tbody>{r.rows.map(x=><tr key={x.code+x.industry}><td>{x.industry}</td><td>{x.code}</td><td>{x.days}</td><td>{money(x.pnl)}</td><td>{x.covered?money(x.selection):"—"}</td><td>{x.covered?money(x.tracking):"—"}</td><td>{money(x.unknown)}</td></tr>)}</tbody></table></div>}
        <div className="rot-scroll"><table><thead><tr><th>日期</th>{keys.map(k=><th key={k}>{labels[k]}</th>)}<th>净盈亏</th></tr></thead>
        <tbody>{r.daily.slice().reverse().map(d=><tr key={d.day}><td>{d.day}</td>{keys.map(k=><td key={k}>{d.complete||k==="cost"||k==="unknown"?money(d[k]):"—"}</td>)}<td>{money(d.pnl)}</td></tr>)}</tbody></table></div>
        <small>逐日用期初资产计算申万 30 行业满仓等权收益，仓位影响为未投资现金错过或避开的收益。行业选择按原持仓市值乘行业超额收益，跟踪偏差包含指数口径差异。首个记账日从现金开始，仅计费用。归因读取本机行业收盘价，行情修订会改变拆分。各项按元相加，显示值可能因四舍五入相差几分钱。</small>
      </details>
      {ai&&<small>本地规则复盘，不调用外部模型。贡献说明损益来自哪里，无法单独说明涨跌的原因。</small>}
    </>}
  </div>
}
