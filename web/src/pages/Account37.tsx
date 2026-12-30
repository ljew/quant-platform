import Health39 from "./Health39"
import Attribution38 from "./Attribution38"
import {useEffect,useState} from "react"
import {get,post} from "../api/client"

type Mark={day:string;value:number;pnl:number;ret:number;drawdown:number;fee:number;cash:number}
type Plan={signal:string;created:string;filled?:string;missing:string[];targets:{industry:string;code?:string;weight:number;state:string}[]}
type Trade={day:string;industry:string;code:string;amount:number;fee:number;close:number;signal:string}
type Book={created:string;capital:number;bp:number;cash:number;plans:Plan[];days:Mark[];auto:boolean;trades:Trade[];status:string;attempt?:string;through:string;positions:Record<string,{industry:string;name:string;value:number;close:number;pnl:number}>}
type View={account:Book|null;monthly:boolean;scheduler:boolean}
const money=(n:number)=>n.toLocaleString("zh-CN",{minimumFractionDigits:2,maximumFractionDigits:2})
const pct=(n:number)=>(n*100).toFixed(2)+"%"
const tone=(n:number)=>n>0?"rise":n<0?"fall":""
const path="/rotation/account37"
function History({days,capital}:{days:Mark[];capital:number}){
  const [index,pick]=useState<number|null>(null)
  const m=days[index??days.length-1]??days[days.length-1]
  const values=[1,...days.map(d=>d.value/capital)]
  const low=Math.min(.999,...values),high=Math.max(1.001,...values)
  const y=(n:number)=>8+104*(high-n)/(high-low)
  return <div>
    <div className="rot-line"><b>账户净值</b><small>{m.day}　{(m.value/capital).toFixed(4)}　当日 {pct(m.ret)}</small></div>
    <svg role="img" aria-label="模拟账户每日净值" viewBox="0 0 600 120" preserveAspectRatio="none" style={{width:"100%",height:132,display:"block"}}
     onPointerMove={e=>{const b=e.currentTarget.getBoundingClientRect();pick(Math.max(0,Math.round((e.clientX-b.left)/b.width*days.length)-1))}} onPointerLeave={()=>pick(null)}>
      <path d={"M0 "+y(1)+"h600"} stroke="currentColor" opacity=".25" strokeDasharray="4 4"/>
      <polyline points={values.map((v,i)=>600*i/days.length+","+y(v)).join(" ")} stroke="var(--accent)" fill="none" strokeWidth="2" vectorEffect="non-scaling-stroke"/>
    </svg>
    <div className="rot-line"><small>{days[0].day}</small><small>{days[days.length-1].day}</small></div>
  </div>
}
export default function Account37(){
  const [view,set]=useState<View>(),[busy,wait]=useState(false),[error,fail]=useState("")
  const [capital,amount]=useState(100000),[bp,rate]=useState(5),[auto,schedule]=useState(false)
  async function update(mode=""){
    if(busy)return
    wait(true);fail("")
    try{set(await (mode?post<View>(path,{mode,capital,bp,auto}):get<View>(path)))}
    catch(e){fail(e instanceof Error?e.message:"读取失败")}
    finally{wait(false)}
  }
  useEffect(()=>{void update()},[])
  const a=view?.account
  const last=a?.days[a.days.length-1],total=last?.value??a?.capital??0
  const plan=a?.plans.find(p=>!p.filled)
  return <section className="check32">
    <div className="rot-line"><b>行业 ETF 模拟账户</b><button disabled={busy} onClick={()=>update()}>{busy?"核验中…":"刷新账本"}</button></div>
    {error&&<div role="alert" className="lag19">{error}</div>}
    {view&&!view.scheduler&&<div className="lag19">容器已关闭自动调度，请手动更新。</div>}
    {view&&!view.monthly&&<div className="lag19">月度评分未自动采集。请运行 Monthly-Update.command 选 2，或在月末当晚手动生成评分。</div>}
    {view&&!a&&<>
      <p>从现金开始，等待下一份月末当晚冻结的评分。每个行业最多分配 20% 的初始目标仓位。只模拟，不接券商。</p>
      <div className="rot-line">
        <label>初始资金　<select value={capital} onChange={e=>amount(+e.target.value)}>{[100000,500000,1000000].map(n=><option key={n} value={n}>{n/10000} 万元</option>)}</select></label>
        <label>单边成本　<select value={bp} onChange={e=>rate(+e.target.value)}><option value="5">5 bp</option><option value="20">20 bp</option></select></label>
        <label><input type="checkbox" disabled={!view.scheduler} checked={auto} onChange={e=>schedule(e.target.checked)}/> 每晚自动更新</label>
      </div>
      <small>本机共享一个账本。创建后本金及成本固定。创建、更新和自动任务均可能消耗容器的 Tushare 查询额度。</small>
      <button disabled={busy} onClick={()=>update("create")}>创建模拟账户并核验</button>
    </>}
    {view&&<Health39 key={a?.attempt??"empty"}/>}
    {a&&<>
      <div className="rot-line"><span>本金 {money(a.capital)} 元　单边 {a.bp} bp</span>
        <div className="rot-switch"><button disabled={busy||(!view?.scheduler&&!a.auto)} onClick={()=>update(a.auto?"pause":"enable")}>{a.auto?"暂停自动更新":"开启每晚更新"}</button><button disabled={busy} onClick={()=>update("run")}>更新并记账</button></div>
      </div>
      <small>创建于 {a.created.replace("T"," ")}　最近核验 {a.attempt?.replace("T"," ")??"—"} 北京时间。手动及自动更新可能消耗 Tushare 额度。</small>
      <div role="status" className={a.status.includes("待处理")?"lag19":""}>{a.status}</div>
      <div className="rot-summary">{[["资产总额 · 元",money(total)],["当日盈亏 · "+(last?.day??"待记账"),last?money(last.pnl):"—"],["累计收益",last?pct(total/a.capital-1):"—"],["最大回撤",last?pct(Math.min(0,...a.days.map(d=>d.drawdown))):"—"]].map(([k,v],i)=><section key={k}><small>{k}</small><strong style={{overflowWrap:"anywhere"}} className={tone(i===1?last?.pnl??0:i===2?total-a.capital:0)}>{v}</strong></section>)}</div>
      <div className="rot-line"><b>当前持仓 · {Object.keys(a.positions).length} 只</b><span>现金 {money(a.cash)} 元 · {pct(a.cash/total)}</span></div>
      {!!Object.keys(a.positions).length&&<div className="rot-scroll"><table><thead><tr>{["行业","ETF","收盘","市值（元）","占比","当日持有盈亏"].map(k=><th key={k}>{k}</th>)}</tr></thead><tbody>
        {Object.entries(a.positions).map(([k,v])=><tr key={k}><td>{v.industry}</td><td>{v.name} {k}</td><td>{v.close.toFixed(3)}</td><td>{money(v.value)}</td><td>{pct(v.value/total)}</td><td className={tone(v.pnl)}>{money(v.pnl)}</td></tr>)}
      </tbody></table></div>}
      <b>下次调仓 {plan?"· "+plan.signal+" 信号":"· 暂无已冻结计划"}</b>
      {plan&&<><small>生成于 {plan.created.replace("T"," ")}，下一交易日收盘模拟执行。{plan.missing.length?"评分有缺项："+plan.missing.join("、"):""}</small>
      <div className="rot-scroll"><table><thead><tr><th>行业</th><th>目标 ETF</th><th>目标权重</th><th>相对现值增减（元）</th></tr></thead><tbody>
        {plan.targets.map(t=><tr key={t.industry}><td>{t.industry}</td><td>{t.weight?t.code:t.state}</td><td>{pct(t.weight)}</td><td>{money(total*t.weight-(t.weight&&t.code?a.positions[t.code]?.value??0:0))}</td></tr>)}
        {Object.entries(a.positions).filter(([k])=>!plan.targets.some(t=>t.weight&&t.code===k)).map(([k,v])=><tr key={k}><td>{v.industry}</td><td>{k} · 退出</td><td>0%</td><td>{money(-v.value)}</td></tr>)}
      </tbody></table></div></>}
      {last&&<Attribution38 key={a.attempt} day={last.day}/>}
      {last&&<History days={a.days} capital={a.capital}/>}
      <details><summary>模拟交易 {a.trades.length} 笔 · 累计费用 {money(a.days.reduce((s,d)=>s+d.fee,0))} 元</summary>
      <div className="rot-scroll"><table><thead><tr>{["成交日","信号日","行业","ETF","方向","收盘价","金额","费用"].map(k=><th key={k}>{k}</th>)}</tr></thead><tbody>
      {a.trades.slice().reverse().map(t=><tr key={t.day+t.code}><td>{t.day}</td><td>{t.signal}</td><td>{t.industry}</td><td>{t.code}</td><td>{t.amount>0?"买入":"卖出"}</td><td>{t.close.toFixed(3)}</td><td>{money(Math.abs(t.amount))}</td><td>{money(t.fee)}</td></tr>)}
      </tbody></table></div></details>
      <details><summary>逐日账本 · {a.days.length} 个交易日</summary>
      <div className="rot-scroll"><table><thead><tr>{["日期","资产","现金","盈亏","费用","回撤"].map(k=><th key={k}>{k}</th>)}</tr></thead><tbody>
      {a.days.slice().reverse().map(d=><tr key={d.day}><td>{d.day}</td><td>{money(d.value)}</td><td>{money(d.cash)}</td><td>{money(d.pnl)}</td><td>{money(d.fee)}</td><td>{pct(d.drawdown)}</td></tr>)}
      </tbody></table></div></details>
    </>}
    <small>每晚更新开启后，22 点和 23 点各检查一次。缺行情暂停记账，错过当晚不追补计划。持仓盈亏为费用前变动，账户盈亏含卖出持仓及费用。按复权净值近似调整收盘价，允许零碎份额，现金不计息。调仓金额是估算值。</small>
  </section>
}
