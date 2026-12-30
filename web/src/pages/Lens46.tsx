import {Track47} from "./ResearchChanges47"
import {useState} from "react"
import "./lens46.css"

type N=number|null
type Window46={days:number;curves:(number[]|null)[];drawdown:N;vol:N;beta:N;wins:N}
export type Snapshot={code:string;name:string;industry:string|null;asOf:string|null;end:string|null;pe:{value:N;rank:N};pb:{value:N;rank:N};
 lens?:{dates:string[];amount:N;ratio:N;windows:Window46[]}
 growth:{end:string;revenue:N;profit:N;roe:N}[];facts:{end:string;published:string;roe:N;cash:N;capex:N}[]}
// Symbol keys survive object spread but are excluded from JSON requests and saved reports.
export const local46=Symbol("local equity chart")
const f=(v:N|undefined,k=1,s="")=>v==null?"—":(v*k).toFixed(2)+s
const pct=(v?:N)=>f(v,100,"%")
const iso=(s?:string|null)=>s?.replace(/^(\d{4})(\d\d)(\d\d)$/,"$1-$2-$3")||"—"
const diff=(a?:N,b?:N)=>a==null||b==null?"—":((a-b)>0?"+":"")+f(a-b)
const end=(a:number[]|null)=>a?a[a.length-1]:null
export function summary46(d:Snapshot,n:number){
 const w=d.lens?.windows.find(x=>x.days===n)
 if(!w)return ""
 return n+" 日最大回撤 "+pct(w.drawdown)+"，年化波动 "+pct(w.vol)+"，跑赢行业 "+(w.wins==null?"—":w.wins+"/"+n+" 天")+"，对沪深300 β "+f(w.beta)+"。近 5 日平均成交额 "+f(d.lens?.amount,1," 亿元")+"，为此前 20 日日均的 "+f(d.lens?.ratio,1," 倍")+"。"
}
export default function Lens46({d,n,pick,ask,ai=false}:{d:Snapshot;n:number;pick:(v:number)=>void;ask:()=>void;ai?:boolean}){
 const [at,hover]=useState<number>()
 const l=d.lens,w=l?.windows.find(x=>x.days===n)
 if(!l||!w)return <small>行情对照暂不可用，请核对后端版本。</small>
 const lines=w.curves,vals=[0,...lines.flatMap(x=>x??[])],lo=Math.min(...vals),hi=Math.max(...vals)
 const x=(j:number)=>4+592*j/n,y=(r:number)=>126-116*(r-lo)/Math.max(hi-lo,.00001)
 const k=Math.min(at??n,n),day=iso(l.dates[l.dates.length-n+k-1])
 const names=[d.name,d.industry||"所属行业","沪深300"],colors=["#5186ed","#de9136","#84939f"]
 const g=d.growth[0],old=g&&d.growth.find(v=>v.end===String(+g.end.slice(0,4)-1)+g.end.slice(4))
 const c=d.facts[0]
 const stock=end(lines[0]),peer=end(lines[1])
 return <div className="lens46">
  <div className="l46row"><strong>相对走势 · {iso(d.asOf)}</strong>
   <div>{[5,20,60,120].map(i=><button key={i} type="button" aria-pressed={n===i} onClick={()=>{hover(undefined);pick(i)}}>{i}日</button>)}</div>
  </div>
  {lines.some(Boolean)?<>
   <div className="l46key"><span>{day}</span>{lines.map((line,i)=><span key={i}><i style={{background:colors[i]}}/>{names[i]} <b>{pct(line?.[k])}</b></span>)}</div>
   <svg role="img" aria-label="个股、行业和沪深300累计涨跌" viewBox="0 0 600 136" preserveAspectRatio="none" onPointerLeave={()=>hover(undefined)} onPointerMove={e=>{const b=e.currentTarget.getBoundingClientRect();hover(Math.max(1,Math.min(n,Math.round(((e.clientX-b.left)/b.width*600-4)*n/592))))}}>
    <path d={"M4 "+y(0)+"h592"} stroke="currentColor" opacity=".3" strokeDasharray="4 4"/>
    {[2,1,0].map(i=>lines[i]&&<polyline key={i} points={lines[i]!.map((r,j)=>x(j)+","+y(r)).join(" ")} stroke={colors[i]} vectorEffect="non-scaling-stroke" strokeWidth={i?1.6:2.5} fill="none"/>)}
    <path d={"M"+x(k)+" 0v136"} opacity=".35" stroke="currentColor"/>
   </svg>
  </>:<small>该周期没有完整序列，试试更短周期。</small>}
  {lines.some(v=>!v)&&<small>{names.filter((_,i)=>!lines[i]).join("、")} 缺少完整的 {n} 日数据，未补值。</small>}
  <div className="l46stats">{[
    ["超行业 · 百分点",stock==null||peer==null?"—":diff(stock*100,peer*100)],
    ["跑赢行业天数",w.wins==null?"—":w.wins+" / "+n],["最大回撤",pct(w.drawdown)],["年化波动",pct(w.vol)]
  ].map(([label,value])=><div key={label}>{label}<b>{value}</b></div>)}</div>
  <div className="l46row"><span>近 5 日平均成交额 <b>{f(l.amount,1," 亿")}</b>　相对此前 20 日 <b>{f(l.ratio,1," 倍")}</b></span>
   {n>=20&&<span>沪深300 β <b>{f(w.beta)}</b></span>}</div>
  {l.ratio==null&&<small>成交额缺少连续有效记录，不能比较近 5 日和此前 20 日。</small>}
  <details><summary>盈利、现金流与估值　·　查看口径</summary>
   <div>估值 {d.end||"—"}　PE {f(d.pe.value)}（分位 {pct(d.pe.rank)}）　PB {f(d.pb.value)}（分位 {pct(d.pb.rank)}）</div>
   {g?<div>快照 {g.end}　营收同比 {f(g.revenue,1,"%")}　净利同比 {f(g.profit,1,"%")}　ROE {f(g.roe,1,"%")}<br/>{old?"较 "+old.end+" 依次变化 "+[diff(g.revenue,old.revenue),diff(g.profit,old.profit),diff(g.roe,old.roe)].join(" / ")+" 个百分点":"缺少上年同期快照"}。快照无公告日。</div>:<div>暂无财务快照</div>}
   {c?<div>报表 {c.end} · 公告 {c.published}　经营现金流 {f(c.cash,1e-8," 亿")}　资本开支 {f(c.capex,1e-8," 亿")}</div>:<div>暂无现金流报表</div>}
   <small>本地复权收盘价、当前申万分类、沪深300交易日。曲线从期初零收益起算，逐日比较涨跌，平局不算赢。日收益样本标准差按 252 日年化，β 至少需 20 日。成交额按千元转亿元，缺失或非正不计算。各数据日期独立。</small>
  </details>
  <div className="l46row"><small>{ai?"切换图表不会改写上方回答":"仅预填问题，确认后再研究"}</small>
   {ai&&<a href={"#equity/"+n+"/"+d.code}>打开个股底稿 ↗</a>}
   <button className="l46go" type="button" onClick={ask}>{ai?"复核 "+n+" 日表现":"带到 AI 投研 ↗"}</button></div>
  <Track47 d={d}/>
 </div>
}
