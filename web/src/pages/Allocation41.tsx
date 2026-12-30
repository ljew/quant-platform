import {useEffect,useState} from "react"
import {get} from "../api/client"

type Run={matched?:number;annual:number;dd:number;excess:number;n:number;wins:number;curve:number[];noGold?:number;goldEdge?:number;ddEdge?:number;goldGain:number;worst?:{start:string|null;end:string;parts:{stock:number;bond:number;gold:number;cost:number}}}
type Model={active?:number;changed?:number;name:string;runs:Run[];base:number;benchmark:number[];orders:{entered?:string[];exited?:string[];coverage?:number;state?:string;shadow?:number;leaders?:string[];used?:number;sigma?:number;rc?:number[];corr?:(number|null)[];signal:string;day:string;equity:number;bond:number;gold:number;cash:number;breadth:number;vol:number}[]}
type Result={start:string;end:string;dates:string[];models:Model[]}
const pct=(x:number)=>(100*x).toFixed(2)+"%"
const point=(x:number)=> (x>0?"+":"")+(x*100).toFixed(2)
function Chart({data,index,bp}:{data:Result;index:number;bp:number}){
 const [k,select]=useState(data.dates.length-1)
 const m=data.models[index],r=m.runs[bp],o=m.orders[k]
 const levels=[1,...r.curve,...m.benchmark],lo=Math.min(...levels),hi=Math.max(...levels)
 const x=(i:number)=>600*i/data.dates.length
 const y=(v:number)=>135-125*(v-lo)/Math.max(.001,hi-lo)
 return <>
  <div className="rot-line"><label>净值日　<select aria-label="配置净值日" value={k} onChange={e=>select(+e.target.value)}>{data.dates.map((d,i)=><option key={d} value={i}>{d}</option>).reverse()}</select></label>
   <span><b style={{color:"#5089ed"}}>{m.name} {r.curve[k].toFixed(4)}</b>　同仓位基准 {m.benchmark[k].toFixed(4)}</span></div>
  <svg role="img" aria-label="配置净值与同仓位基准" viewBox="0 0 600 145" preserveAspectRatio="none" style={{width:"100%",height:156}} onPointerMove={e=>{const b=e.currentTarget.getBoundingClientRect();select(Math.max(0,Math.min(data.dates.length-1,Math.round((e.clientX-b.left)/b.width*data.dates.length)-1)))}}>
   <path d={"M0 "+y(1)+"h600"} stroke="currentColor" strokeDasharray="4 4" opacity=".25"/>
   {[m.benchmark,r.curve].map((s,i)=><polyline key={i} vectorEffect="non-scaling-stroke" points={[1,...s].map((v,j)=>x(j)+","+y(v)).join(" ")} fill="none" stroke={i?"#5089ed":"#9999ab"} strokeWidth="2"/>)}
   <path d={"M"+x(k+1)+" 0v145"} stroke="currentColor" opacity=".5"/>
  </svg>
  <small>信号 {o.signal} · 成交 {o.day} · 高于 120 日均线 {o.breadth}/30 · 入选行业组合历史年化波动 {pct(o.vol)}</small>
  <div style={{display:"flex",height:9,borderRadius:8,overflow:"hidden"}}>{[o.equity,o.bond,o.gold,o.cash].map((v,i)=><div key={i} style={{width:v*100+"%",background:["#5089ed","#18ae99","#dba340","#9999ab"][i]}}/>)}</div>
  <small>调仓目标　行业 {pct(o.equity)}　国债 {pct(o.bond)}　黄金 {pct(o.gold)}　现金 {pct(o.cash)}</small>
  {o.entered&&o.sigma!=null&&<small>估算组合波动 {pct(o.sigma)}　{index>0&&<>信号覆盖 {o.coverage}/30　{o.entered.length?"调入 "+o.entered.join("、")+" ｜ 调出 "+o.exited?.join("、"):"与 V42 入选一致"}</>}</small>}
  {o.shadow!=null&&<b>信号日 V42 回撤 {pct(o.shadow)} · {o.state}</b>}
  {o.leaders&&<small>本期入选　{o.leaders.join("、")}</small>}
  {o.sigma!=null&&o.rc&&o.corr&&<div style={{display:"grid",gap:6}}>
    <b>调仓时估算的组合年化波动 {pct(o.sigma)}</b>
    <div>风险贡献（百分点）　行业 {point(o.rc[0])}　国债 {point(o.rc[1])}　黄金 {point(o.rc[2])}</div>
    <small>近 60 日相关系数　{["股债","股金","债金"].map((s,j)=>s+" "+(o.corr?.[j]?.toFixed(2)??"—")).join("　")}。负贡献表示对冲。估算波动不等于未来回撤。</small>
  </div>}
 </>
}
export default function Allocation41(){
 const [mode,toggle]=useState(0),joint=mode===1,enhance=mode>=2,budget=mode===3,selection=mode===4
 const [start,year]=useState("2018"),[delay,shift]=useState(0),[bp,cost]=useState(0),[index,pick]=useState(3)
 const [data,set]=useState<Result>(),[err,fail]=useState("")
 useEffect(()=>{
  let live=true;set(undefined);fail("")
  get<Result&{issue?:string}>((selection?"/rotation/select45":budget?"/rotation/budget44":enhance?"/rotation/enhance43":joint?"/rotation/risk42":"/rotation/allocation41")+"?start="+start+"&delay="+delay).then(x=>{if(live){if(x.issue)fail(x.issue);else set(x)}}).catch(()=>{if(live)fail("读取失败，请核对后端和归档行情")})
  return ()=>{live=false}
 },[start,delay,mode])
 const r=data?.models[index]?.runs[bp],w=r?.worst,old=data?.models[0].runs[bp],next=data?.models[1].runs[bp]
 return <>
  <div className="rot-line">
   <div className="rot-switch">{["原四组","组合风险对照","收益增强","仓位管理","行业选择"].map((name,i)=><button key={name} aria-pressed={mode===i} onClick={()=>{if(mode!==i){set(undefined);toggle(i);pick([3,1,0,0,0][i])}}}>{name}</button>)}</div>
   <label>起始年　<select aria-label="配置起始年" value={start} onChange={e=>year(e.target.value)}>{["2018","2020","2023"].map(s=><option key={s}>{s}</option>)}</select></label>
   <select aria-label="模拟成交" value={delay} onChange={e=>shift(+e.target.value)}><option value={0}>次交易日收盘</option><option value={1}>延迟至第二交易日收盘</option></select>
   <div className="rot-switch">{[5,20].map((n,i)=><button key={i} aria-pressed={i===bp} onClick={()=>cost(i)}>单边 {n} bp</button>)}</div>
  </div>
  {!data||!r?err||"正在核对共同样本…":<>
   <small>历史模拟 · {data.start} 至 {data.end} · 各组对照采用相同目标股债金及现金权重，股票部分为 30 行业等权，不扣费。</small>
   <div className="rot-scroll"><table><thead><tr>{["选择组合","年化","最大回撤","年度窗口跑赢","基准年化","年化超额（百分点）"].map(h=><th key={h}>{h}</th>)}{enhance&&<th>相对 V42 改变期数</th>}</tr></thead><tbody>
    {data.models.map((m,i)=>{const a=m.runs[bp];return <tr key={i}><td><button aria-pressed={index===i} onClick={()=>pick(i)}>{index===i?"● ":""}{m.name}</button></td><td>{pct(a.annual)}</td><td>{pct(a.dd)}</td><td>{a.wins}/{a.n} · {pct(a.wins/a.n)}</td><td>{pct(m.base)}</td><td>{point(a.excess)}</td>{enhance&&<td>{m.changed}/{m.orders.length}</td>}</tr>})}
   </tbody></table></div>
   {enhance&&old&&<>
    <b>{data.models[index].name} · 相对 V42 年化变化 {point(r.annual-old.annual)} 个百分点 · 20 bp 后对等权超额 {point(data.models[index].runs[1].excess)} 个百分点</b>
    <small>{selection?"固定 V42 股债金和现金权重，换行业后预计波动超过 10% 共 "+data.models[index].active+" 期。":budget?"减半 "+data.models[index].active+" 期。":index>=5?"变化因子生效 "+data.models[index].active+" 期。":""}改变期数统计入选行业或最终股债金权重发生变化的月份。仅历史筛选，未修改正式信号。</small>
   </>}
   {joint&&old&&next&&<><b>V42 相对 V41 · 年化变化 {point(next.annual-old.annual)} 个百分点，回撤改善 {point(next.dd-old.dd)} 个百分点</b>
   {old.worst&&next.matched!=null&&<small>V41 最大回撤区间 {old.worst.start??"初始"} 至 {old.worst.end}，V41 收益 {pct(old.dd)}，V42 同期收益 {pct(next.matched)}。两组最大回撤可能发生在不同日期。</small>}
   <small>两组均需同一段 60 日收益预热，2018 年首个可用信号在 4 月末。与原四组页的起点可能不同。</small></>}
   <Chart data={data} index={index} bp={bp}/>
   {w&&<><b>最大回撤 {pct(w.parts.stock+w.parts.bond+w.parts.gold+w.parts.cost)} · {w.start??"初始"} 至 {w.end}</b>
   <small>相对峰值的贡献（百分点）　行业 {point(w.parts.stock)}　国债 {point(w.parts.bond)}　黄金 {point(w.parts.gold)}　费用 {point(w.parts.cost)}</small></>}
   {r.noGold!=null&&<><b>如果把黄金全部换成国债</b><div>年化变为 {pct(r.noGold)}。持有黄金对年化的贡献为 {point(r.goldEdge!)} 个百分点，最大回撤幅度{r.ddEdge!>=0?"减少":"增加"} {Math.abs(r.ddEdge!*100).toFixed(2)} 个百分点。</div><small>黄金直接持仓盈亏为初始资金的 {pct(r.goldGain)}，未单独分摊费用。替换实验保持每次股票目标不变，另算换手及费用。</small></>}
   <details><summary>规则、数据来源与局限</summary>{budget&&<p>每月信号日检查同起点、同成交延迟、固定 5 bp 的 V42 参考净值，首期回撤为零。回撤达 10% 时减半组将股债金权重全部减半，余款留现金，回撤缩小到 10% 以内时解除。恢复组在至少 20 个行业站上 120 日均线时也解除。动态预算组在同一广度条件下将股票波动预算及组合波动上限提高到 12.5%，股票风险贡献上限提高到 10 个百分点。最后一组同时应用动态预算与恢复规则。20 bp 只改变成本。</p>}{selection&&<p>固定 V42 仓位，仅替换行业，未再次缩仓。按月将预测调整幅度、特大单强度、流入日比例、净买入广度分别按行业排名标准化。后三项等权合成后再标准化，作为资金流信号。共同确认取修正和资金两项中较低的分数。分别以原分加 0.25 倍对应信号选前五。缺值不加分。资金为信号日前五个交易日的归档指标。无个股领先排名，未测试龙头股。</p>}{enhance&&!budget&&!selection&&<p>各组只变一项。广度达到 20 个选前三，至多 10 个选前八，其余选五。强趋势组在广度达到 20 个时把初始股仓改为 100%，仍受波动限制。两项变化分别取净上调比例、个股新高比例的月差，原分加 0.25 倍截面标准分。缺值不加分，有效行业不足 15 或无差异时跳过，净上调变化跳过跨年。</p>}{(joint||enhance)&&<p>V42 从 V41 动态配置出发，按近 60 个日收益的年化协方差估算风险。将股票、国债、黄金的正波动贡献限制在 8、2、3 个百分点，超限部分按比例减仓，再把组合估算波动限制在 10% 内，余款留现金。只在月末调整。黄金换国债是固定股票和现金目标的归因实验，不重新套用风险上限。</p>}<p>原五维前五行业等权。月末超过 120 日均线的行业达到 20 个配股 80%，至多 10 个配股 20%，其余配股 50%。余款分别配现金、国债，或三分之一配黄金（总仓位上限 25%）其余国债。动态组在股债金基础上，股票上限为 10% 除以入选行业等权日收益近 60 日年化波动。无杠杆。</p><p>原 R21 行业指数及 511010、518880 调整收盘价，早期拼接来源未逐笔核验。2018 年前缺 18 日，未填补。月度调仓，现金零收益，滚动 252 日每 21 日取样，窗口重叠。行业指数无法直接买入，不计入冻结后成绩。</p></details>
  </>}
 </>
}
