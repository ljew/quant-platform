import {useEffect,useState} from "react"
import {get} from "../api/client"

type Point={day:string;nav:number;base:number|null;cash:number}
type Event36={day:string;signal:string;retained:number;turnover:number;buy:number;sell:number;fee:number;cash:number;holdings:{code?:string;industry:string;state:string}[]}
type Run={curve:Point[];events:Event36[];net:number;drawdown:number;fee:number;turnover:number;base:number|null;annual:number|null;positions:Record<string,number>}
type Report={status:string;runs?:Record<string,Run>}
const pct=(n:number|null)=>n==null?"—":(n*100).toFixed(2)+"%"
const day=(s:string)=>s.slice(0,4)+"-"+s.slice(4,6)+"-"+s.slice(6)

function Chart({curve}:{curve:Point[]}){
  const [i,pick]=useState<number|null>(null)
  const p=curve[i??curve.length-1]??curve[curve.length-1]
  const all=curve.flatMap(x=>[x.nav,x.base??1])
  const lo=Math.min(.999,...all),hi=Math.max(1.001,...all)
  const y=(v:number)=>10+130*(hi-v)/(hi-lo)
  const x=(j:number)=>600*j/Math.max(1,curve.length-1)
  const line=(key:"nav"|"base")=>curve.map((v,j)=>x(j)+","+y(v[key]??1)).join(" ")
  return <div>
    <div>{day(p.day)}　<b style={{color:"#608dfa"}}>组合 {p.nav.toFixed(4)}</b>　{p.base!=null?<span>行业等权 {p.base.toFixed(4)}</span>:"行业日线不足，未计算基准"}　现金 {pct(p.cash)}</div>
    <svg role="img" aria-label="组合和同行业仓位等权基准净值走势" viewBox="0 0 600 150" style={{width:"100%",display:"block",height:155,overflow:"visible"}} preserveAspectRatio="none"
      onPointerMove={e=>{const r=e.currentTarget.getBoundingClientRect();pick(Math.round((e.clientX-r.left)/r.width*(curve.length-1)))}} onPointerLeave={()=>pick(null)}>
      <path d={'M0 '+y(1)+'h600'} stroke="currentColor" opacity=".22" strokeDasharray="4 4"/>
      {p.base!=null&&<polyline points={line("base")} fill="none" stroke="#969cab" strokeWidth="1.6" vectorEffect="non-scaling-stroke"/>}
      <polyline points={line("nav")} fill="none" stroke="#608dfa" strokeWidth="2.2" vectorEffect="non-scaling-stroke"/>
      {i!=null&&<path d={'M'+x(i)+' 0v150'} stroke="currentColor" opacity=".4"/>}
    </svg>
    <small style={{display:"flex",justifyContent:"space-between"}}><span>{day(curve[0].day)}</span><span>虚线为初始净值 1</span><span>{day(curve[curve.length-1].day)}</span></small>
  </div>
}

export default function Continuous36({signal,bp}:{signal:string;bp:number}){
  const [count,months]=useState(3),[rev,reload]=useState(0)
  const [data,set]=useState<Report>()
  useEffect(()=>{
    let live=true
    set(undefined)
    get<Report>("/rotation/continuous36?signal="+signal+"&count="+count).then(x=>{if(live)set(x)}).catch(()=>{if(live)set({status:"读取失败，请核对后端版本"})})
    return ()=>{live=false}
  },[signal,count,rev])
  const run=data?.runs?.[String(bp)]
  function save(){
    if(!run)return
    const rows=run.curve.map(p=>{const t=run.events.find(e=>e.day===p.day);return [day(p.day),p.nav,p.base,p.cash,t?.signal,t?.buy,t?.sell,t?.fee,t?.holdings.map(h=>h.industry+" "+(h.code||"现金")).join(" / ")]})
    const a=document.createElement("a")
    a.href=URL.createObjectURL(new Blob(["\uFEFF日期,组合净值,基准净值,现金比例,调仓信号,买入比例,卖出比例,费用占初始资金,调仓目标\r\n"+rows.map(x=>x.join(",")).join("\r\n")],{type:"text/csv;charset=utf-8"}))
    a.download="连续模拟-"+signal+"-"+count+"月-"+bp+"bp.csv";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
  }
  return <div>
    <div className="rot-line"><label>截至信号 {signal}　<select aria-label="连续月份" value={count} onChange={e=>months(+e.target.value)}>{[3,6,12,24].map(n=><option key={n} value={n}>近 {n} 期</option>)}</select></label>
      <button onClick={()=>reload(rev+1)}>重新读取</button>{run&&<button onClick={save}>导出逐日净值</button>}</div>
    {!run?<div role="status">{data?.status??"正在核对跨月持仓…"}{data&&<small>缺数时运行安装包中的 ETF-Series.command，输入 {signal} 和 {count}。若还没到下一交易日，请改选上一期信号。</small>}</div>:<>
      <div className="rot-summary">{[["费后累计",run.net],["最大回撤",run.drawdown],["同期行业等权",run.base],["累计双边换手",run.turnover]].map(([k,v],j)=><section key={j}><small>{k}</small><strong>{pct(v as number|null)}</strong></section>)}</div>
      <Chart curve={run.curve}/>
      <small>费前累计 {pct(data!.runs!["0"].net)}　实际模拟费用占初始资金 {(run.fee*100).toFixed(3)}%　{run.annual==null?"未满 252 个收益日，不年化":"年化 "+pct(run.annual)}</small>
      <details><summary>调仓记录与期末持仓</summary>
        <p>{Object.entries(run.positions).map(([c,w])=>c+" "+pct(w)).join("　")}　现金 {pct(run.curve[run.curve.length-1].cash)}</p>
        <div className="rot-scroll"><table><thead><tr>{["调仓日","沿用只数","买入","卖出","费用 / 初始资金","现金","目标持仓"].map(t=><th key={t}>{t}</th>)}</tr></thead>
        <tbody>{run.events.map(e=><tr key={e.day}><td>{day(e.day)}</td><td>{e.retained}</td><td>{pct(e.buy)}</td><td>{pct(e.sell)}</td><td>{(e.fee*100).toFixed(4)}%</td><td>{pct(e.cash)}</td><td>{e.holdings.map(h=><div key={h.industry}>{h.industry} · {h.code??h.state}</div>)}</td></tr>)}</tbody></table></div>
      </details>
    </>}
    <small>仅作事后模拟。月末前五各 20%，次交易日收盘调仓，按实际买卖额计费。未匹配留现金，不计息。基准每次用相同目标股票仓位等权配置 30 行业，不扣费。累计双边换手为各期买卖额占调仓前净值之比的总和，含首笔建仓。最后持有至所选信号的次月末或当前核验截止日，不强制卖出。</small>
  </div>
}
