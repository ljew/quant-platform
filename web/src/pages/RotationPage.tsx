import Lab40 from "./Lab40"
import Account37 from "./Account37"
import Continuous36 from "./Continuous36"
import { useEffect, useState } from "react";
import { get } from "../api/client";
import "./rotation.css";
import {ask31,offer} from "./bridge31"

type Num = number | null;
type Row = {name:string; rank:Num; delta:Num; close:Num; returns:Record<number,Num>; above:boolean|null; series:Num[]};
type Board = {quality?:{ok:boolean};asOf:string; latest:string; previous:string|null; rows:Row[]; dates:string[]; period:number};
type Month = {date:string; rows:{name:string;score:number;factors:number[];miss:string}[]};
const windows = [5,20,60,120];
const pct = (x:Num) => x == null ? "—" : (x>0?"+":"")+(100*x).toFixed(2)+"%";
const tone = (x:Num) => x == null || x===0 ? "" : x>0 ? "rise" : "fall";
const diff = (x:Num) => x==null?"—": x>0?"↑ "+x:x<0?"↓ "+(-x):"持平";
const factors = ["动量","盈利代理","财报","分析师预期","新高扩散"];

function download(file:string,rows:(string|Num)[][]) {
  const url=URL.createObjectURL(new Blob(["\uFEFF"+rows.map(row=>row.join(",")).join("\r\n")],{type:"text/csv;charset=utf-8"}));
  const a=document.createElement("a");a.href=url;a.download=file+".csv";a.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}

function Trend({row,dates}:{row:Row;dates:string[]}) {
  const p=row.series;
  const values=p.filter((x):x is number=>x!=null);
  const min=Math.min(...values), max=Math.max(...values);
  const path=p.map((v,i)=>v==null?"":((!i||p[i-1]==null)?"M":"L")+
    (i*330/Math.max(1,p.length-1))+" "+(max===min?55:103-(v-min)*96/(max-min))).join(" ");
  return <section className="rot-focus">
    <div className="rot-line"><b>{row.name}</b><span>收盘 {row.close?.toFixed(2)??"—"}</span></div>
    <small>最近 {p.length} 个交易日 · 行业指数</small>
    {values.length>1?<svg viewBox="0 0 330 110" role="img" aria-label={row.name+"指数走势"}>
      {[7,55,103].map(y=><path key={y} stroke="var(--border)" d={"M0 "+y+"h330"}/>)}
      <path d={path} fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinejoin="round"/>
    </svg>:<p>暂无足够数据</p>}
    <div className="rot-line"><small>{dates[0]}</small><small>{dates[dates.length-1]}</small></div>
    <div className="rot-metrics">{windows.map(w=><div key={w}><small>{w} 日</small><strong className={tone(row.returns[w])}>{pct(row.returns[w])}</strong></div>)}</div>
    <p>120 日均线　{row.above==null?"数据不足":row.above?"收盘在上方":"收盘在下方或持平"}</p>
  </section>;
}

type Stats={n:number;wins:number;positive:number;mean:Num}
type Checked=Month&{trade?:string;external?:boolean;issued?:string;forward?:boolean;check:{status:string;start?:string;end?:string;count?:number;top?:number;base?:number;diff?:number;returns?:Record<string,number>;local?:boolean}}
type Report32={collection?:{auto:boolean;message:string;stamp?:string};months:Checked[];through:string;issues:string[];all:Stats;clean:Stats;local:Stats;forward:Stats}
const climate32=(r:Month["rows"][number])=>{
  if(r.miss.slice(1,4).includes("1"))return "分项不足"
  const n=r.factors.slice(1,4).filter(v=>v>0).length
  return n===3?"三项偏强":n===0&&r.factors.slice(1,4).every(v=>v<0)?"三项偏弱":"分化"
}
type Holding35={industry:string;candidates:number;code?:string;name?:string;benchmark?:string;state:string;weight:number;amount?:number;management?:Num;custody?:Num;gross?:number;gap?:number;te?:number}
type Sim35={status:string;rows:Holding35[];cash?:number;observed?:number;gross?:number;net5?:number;net20?:number;top?:number;base?:number;start?:string;end?:string}
function Paper35({signal}:{signal:string}){
  const [sim,set]=useState<Sim35>(),[rev,reload]=useState(0)
  const [bp,choose]=useState(5)
  const [series,switchMode]=useState(false)
  useEffect(()=>{
    let live=true
    set(undefined)
    if(series)return
    get<Sim35>("/rotation/etf35?signal="+signal).then(r=>{if(live)set(r)}).catch(()=>{if(live)set({rows:[],status:"读取失败，请检查后端版本和数据卷"})})
    return ()=>{live=false}
  },[signal,rev,series])
  const net=bp===5?sim?.net5:sim?.net20
  const fee=(x?:Num)=>x==null?"—":x.toFixed(2)+"%"
  return <div style={{margin:"12px 0",padding:"12px 0",borderBlock:"1px solid #8994a638"}}>
    <div className="rot-line"><div className="rot-switch"><button aria-pressed={!series} onClick={()=>switchMode(false)}>单期 21 日</button><button aria-pressed={series} onClick={()=>switchMode(true)}>连续组合</button></div>
      <select aria-label="单边模拟成本" value={bp} onChange={e=>choose(+e.target.value)}><option value={5}>单边 5 bp</option><option value={20}>单边 20 bp</option></select>
      {!series&&<button onClick={()=>reload(rev+1)}>重新读取</button>}
    </div>
    {series?<Continuous36 signal={signal} bp={bp}/>:<>
    <div role="status">{sim?.status??"读取本机基金资料…"}{sim?.cash!=null&&" · 现金 "+(100*sim.cash).toFixed(0)+"%"}{sim?.start?" · "+sim.start+" 至 "+sim.end:sim?.observed!=null?" · "+sim.observed+"/21 日":""}</div>
    {net!=null&&sim&&<div className="rot-summary">{[["费前收益",sim.gross],["费后收益",net],["相对行业前五",sim.top==null?null:net-sim.top],["相对行业等权",sim.base==null?null:net-sim.base]].map(([label,v])=><section key={label}><small>{label}</small><strong>{pct(typeof v==="number"?v:null)}</strong></section>)}</div>}
    {!!sim?.rows.length&&<div className="rot-scroll"><table><thead><tr>{["行业","代理 ETF / 基准","状态","权重","日均成交额","管理 / 托管年费","费前收益","相对行业","年化跟踪误差"].map(x=><th key={x}>{x}</th>)}</tr></thead>
    <tbody>{sim.rows.map(r=><tr key={r.industry}><td>{r.industry}</td><td>{r.code?r.code+" "+r.name:"—"}<small>{r.benchmark}</small></td><td>{r.state}</td><td>{(r.weight*100).toFixed(0)}%</td><td>{r.amount==null?"—":r.amount.toFixed(2)+" 亿"}</td><td>{fee(r.management)} / {fee(r.custody)}</td><td>{pct(r.gross??null)}</td><td>{pct(r.gap??null)}</td><td>{r.te==null?"—":(100*r.te).toFixed(2)+"%"}</td></tr>)}</tbody></table></div>}
    <small>仅事后模拟，不计入前推。缺数时在安装包运行 ETF-Update.command，输入 {signal} 后重新读取。</small>
    <details><summary>选基与费用口径</summary>
      <small>按当前基金资料匹配行业指数代理，可能存在幸存偏差。每行业 20%，取截至信号日 20 日日均成交额最高且至少 1000 万元的候选，未匹配或不足门槛留现金。缺成交额暂停结算。次日收盘买入，第 21 个交易日后收盘卖出，按复权净值与单位净值之比调整收盘价，属于近似值。管理及托管费仅展示，单边成本在买卖各计一次。未模拟整手、冲击或最低佣金。跟踪误差为相对申万行业日收益差的样本标准差乘 √252。</small>
    </details>
    </>}
  </div>
}

function Scores(){
  const [paper,togglePaper]=useState(false)
  const [data,set]=useState<Report32>(),[selected,pick]=useState(""),[error,fail]=useState("")
  const [sample,filter]=useState<"all"|"clean"|"local"|"forward">("all"),[rev,refresh]=useState(0)
  useEffect(()=>{
    let live=true
    fail("")
    get<Report32>("/rotation/review32").then(x=>{if(live)set(x)}).catch(e=>{if(live){set(undefined);fail(e.message)}})
    const id=setInterval(()=>{if(document.visibilityState==="visible")refresh(v=>v+1)},900000)
    return ()=>{live=false;clearInterval(id)}
  },[rev])
  if(!data)return <section>{error||"正在核对月末信号和后续行情…"}{error&&<button onClick={()=>refresh(v=>v+1)}>重试</button>}</section>
  const months=data.months,m=months.find(x=>x.date===selected)??months[months.length-1]
  const prev=months[months.indexOf(m)-1],v=m.check,s=data[sample]
  const eligible=months.filter(x=>x.check.status==="已结算"&&(sample==="forward"?x.forward:sample==="local"?x.check.local&&!x.forward:!x.check.local&&(sample==="all"||x.rows.every(r=>r.miss==="00000"))))
  const rate=(n:number)=>s.n?(100*n/s.n).toFixed(1)+"%":"—"
  const missing=m.rows.filter(r=>r.miss.includes("1")).length
  return <>
    <section className="check32">
      <div className="rot-line"><b>前五行业 · 后续 21 日验证</b>
        <select aria-label="验证范围" value={sample} onChange={e=>filter(e.target.value as typeof sample)}>
          <option value="all">历史回看</option><option value="clean">历史 · 五维完整月份</option><option value="forward">月末前推</option><option value="local">本机复核 · 不含前推</option>
        </select></div>
      <div className="rot-summary">{[["跑赢等权",rate(s.wins)],["取得正收益",rate(s.positive)],["平均超额",s.mean==null?"—":(s.mean*100).toFixed(2)+" 个百分点"],["跑赢 / 已结算",s.wins+" / "+s.n]].map(([label,value])=><section key={label}><small>{label}</small><strong>{value}</strong></section>)}</div>
      <small>{sample==="forward"?"仅统计月末当晚冻结、已核验并结算的信号。共 "+months.filter(x=>x.forward).length+" 期留档。":sample==="local"?"含补算及本机追加核对，排除月末前推。":"原始行情截至 "+data.through+"。仅为历史检验。"}{!s.n?" 暂无已结算样本。":""} 月末取前五等权，次交易日收盘起算，对比 30 个有评分行业等权。窗口可能重叠，未扣 ETF 费用。</small>
      <details><summary>逐期明细与导出</summary>
      <button disabled={!s.n} onClick={()=>download("行业验证-"+sample,[["信号日","实际生成时间（北京时间）","起算","结算","前五收益(小数)","等权收益(小数)","超额(小数)"],...eligible.map(x=>[x.date,x.issued??"",x.check.start!,x.check.end!,x.check.top!,x.check.base!,x.check.diff!])])}>导出当前样本</button>
      <div className="rot-scroll"><table><thead><tr><th>信号日</th><th>起算</th><th>结算</th><th>前五</th><th>等权</th><th>超额</th></tr></thead><tbody>{eligible.slice().reverse().map(x=><tr key={x.date}><td><button onClick={()=>pick(x.date)}>{x.date}</button></td><td>{x.check.start}</td><td>{x.check.end}</td><td>{pct(x.check.top!)}</td><td>{pct(x.check.base!)}</td><td>{pct(x.check.diff!)}</td></tr>)}</tbody></table></div></details>
    </section>
    <section className="check32">
      {data.collection&&<div style={{overflowWrap:"anywhere"}}><b>月度采集 · {data.collection.auto?"自动":"手动"}</b>　{data.collection.message} <small>{data.collection.stamp}</small></div>}
      <div className="rot-line"><label>信号日　<select aria-label="评分日期" value={m.date} onChange={e=>pick(e.target.value)}>{months.slice().reverse().map(v=><option key={v.date}>{v.date}</option>)}</select></label>
       <button onClick={()=>{pick("");refresh(v=>v+1)}}>刷新至最新</button>
       <button aria-expanded={paper} onClick={()=>togglePaper(!paper)}>{paper?"收起模拟":"ETF 模拟"}</button>
       <button onClick={()=>download("五维评分-"+m.date,[["信号日","生成时间（北京时间）","分组","排名","行业","总分",...factors,"缺失标识","相对景气","后续21日收益(小数)"],...m.rows.map((r,i)=>[m.date,m.issued??"",m.forward?"月末前推":m.external?"本机复核":"原评分存档",i+1,r.name,r.score,...r.factors,r.miss,climate32(r),v.returns?.[r.name]??null])])}>导出评分</button></div>
      {paper&&<Paper35 key={m.date+":"+rev} signal={m.date}/>}
      <div><b>{m.forward?"月末前推":m.external?"本机复核":"原评分存档"} · {v.status}</b>{m.issued&&<small>　生成于 {m.issued} 北京时间</small>}　{v.end?v.start+" 至 "+v.end+" · 前五 "+pct(v.top!)+" · 等权 "+pct(v.base!)+" · 超额 "+((v.diff??0)*100).toFixed(2)+" 个百分点":v.count!=null?"已观察 "+v.count+"/21 个交易日":"不计胜率"}</div>
      <small>最近信号 {months[months.length-1].date} · 本期 {m.rows.length} 个行业，综合无评分。星号表示底层分项不完整，涉及 {missing} 个行业。相对景气按盈利代理、财报、分析师预期三项标准分的正负判断，不参与总分。后续收益仅作复核。</small>
      {data.issues.map(x=><small key={x} className="lag19">{x}</small>)}
      <div className="rot-scroll"><table><thead><tr>{["排名","行业","较上期","总分","相对景气",...factors,"后续21日"].map(x=><th key={x}>{x}</th>)}</tr></thead>
      <tbody>{m.rows.map((r,i)=>{const old=prev?.rows.findIndex(x=>x.name===r.name)??-1;return <tr key={r.name}>
        <td>{i+1}</td><td>{r.name}</td><td>{diff(old<0?null:old-i)}</td><td><b>{r.score.toFixed(2)}</b></td><td>{climate32(r)}</td>
        {r.factors.map((x,k)=><td key={k}>{x.toFixed(2)}{r.miss[k]==="1"?"*":""}</td>)}<td>{pct(v.returns?.[r.name]??null)}</td></tr>})}</tbody></table></div>
      <small>每 15 分钟读取本机五维输入与行情。运行安装包中的 Monthly-Update.command 管理采集。分数并非上涨概率。</small>
    </section>
  </>
}
export default function RotationPage({initial=""}:{initial?:string}){
  const [windowId,label]=initial.split("-");
  let industry="";
  try{industry=decodeURIComponent(label||"")}catch{ /* invalid shared URL */ }

  const [mode,tab]=useState("日线轮动"),[period,change]=useState(windows.includes(+windowId)?+windowId:20),[date,asOf]=useState(""),[rev,reload]=useState(0);
  const [data,set]=useState<Board>(),[error,fail]=useState(""),[name,choose]=useState(industry),[search,filter]=useState("");
  useEffect(()=>{
    let live=true;set(undefined);fail("");
    get<Board>("/rotation?period="+period+(date?"&as_of="+date:"")).then(x=>{if(live)set(x)}).catch(e=>{if(live)fail(e.message)});
    return ()=>{live=false};
  },[date,period,rev]);
  const rows=data?.rows??[], ranked=rows.filter(x=>x.rank!=null), valid=rows.filter(x=>x.above!=null);
  const focus=rows.find(x=>x.name===name)??rows[0];
  useEffect(()=>{
    if(mode!=="日线轮动"||!focus||!data||period!==data.period)return
    const label=focus.name+" · "+period+" 日 · "+data.asOf
    return offer({page:"rotation",prompt:focus.name+"近"+period+"日"+(date?"排名如何？":"趋势如何？"),label,day:data.asOf,historical:!!date})
  },[mode,focus,data,period,date])
  const shown=rows.filter(r=>r.name.includes(search.trim()));
  function select(n:string){choose(n);filter("")}
  const peak=Math.max(.0001,...ranked.map(r=>Math.abs(r.returns[period]??0)));
  return <div className="rotation">
    {mode==="日线轮动"&&data&&!data.quality?.ok&&<strong className="lag19">{date?"历史查询":"日线未通过当前核验"} · 截至 {data.asOf}，仅供历史对照</strong>}
    <div className="rot-line"><h2>行业轮动 <small>申万一级</small></h2><div className="rot-switch">{["日线轮动","五维评分","模拟账户","策略实验室"].map(t=><button key={t} aria-pressed={mode===t} onClick={()=>tab(t)}>{t}</button>)}</div></div>
    {mode==="策略实验室"?<Lab40/>:mode==="模拟账户"?<Account37/>:mode==="五维评分"?<Scores/>:<>
      <div className="rot-line"><div className="rot-switch">{windows.map(w=><button key={w} aria-pressed={period===w} onClick={()=>change(w)}>{w} 日</button>)}</div>
      <div className="rot-line"><input aria-label="截至日期" type="date" value={date} onChange={e=>asOf(e.target.value)}/>
      <button onClick={()=>{asOf("");reload(x=>x+1)}}>最新数据</button></div></div>
      {!data?<section role="status">{error||"正在读取研究库…"}</section>:<>
        <div className="rot-summary">
        {[["实际交易日",data.asOf],["有效行业",ranked.length+" / "+rows.length],["区间上涨",ranked.filter(r=>Number(r.returns[period])>0).length+" / "+ranked.length],["站上 120 日均线",valid.filter(r=>r.above).length+" / "+valid.length]].map(([label,value])=><section key={label}><small>{label}</small><strong>{value}</strong></section>)}
        </div>
        <div className="rot-panels"><section><div className="rot-line"><b>{period} 日强弱地图</b><small>按涨幅排列 · 点选查看走势</small></div>
          <div className="rot-map">{rows.map(r=>{const v=r.returns[period];return <button key={r.name} aria-pressed={focus===r} onClick={()=>select(r.name)}
            style={{background:v==null||!v?"var(--bg)":"color-mix(in srgb, var(--"+(v>0?"up":"down")+") "+(5+Math.abs(v)/peak*20)+"%,var(--card))"}}>
            {r.name}<b className={tone(v)}>{pct(v)}</b></button>})}</div></section>
          {focus&&<div><Trend row={{...focus,series:focus.series.slice(-period-1)}} dates={data.dates.slice(-period-1)}/>
          <a href="#ai" onClick={e=>{e.preventDefault();ask31("rotation")}}>问 AI · {focus.name} {period} 日 ↗</a></div>}</div>
        <section><div className="rot-line"><b>行业明细</b><input placeholder="搜索行业" aria-label="搜索行业" value={search} onChange={e=>filter(e.target.value)}/>
          <button disabled={!shown.length} onClick={()=>download("行业轮动-"+data.asOf+"-"+period+"日",[["日期","行业",period+"日排名","5日排名变化",...windows.map(x=>x+"日涨跌幅")],...shown.map(r=>[data.asOf,r.name,r.rank,r.delta,...windows.map(w=>pct(r.returns[w]))])])}>导出 CSV</button></div>
        <div className="rot-scroll"><table><thead><tr>{["排名","行业","较5日前",...windows.map(w=>w+"日涨跌幅"),"120日均线"].map(x=><th key={x}>{x}</th>)}</tr></thead>
          <tbody>{shown.map(r=><tr key={r.name} data-active={focus===r}><td>{r.rank??"—"}</td><td><button onClick={()=>{choose(r.name);document.querySelector(".rot-focus")?.scrollIntoView({block:"center"})}}>{r.name}</button></td><td className={tone(r.delta)}>{diff(r.delta)}</td>
          {windows.map(w=><td key={w} className={tone(r.returns[w])}>{pct(r.returns[w])}</td>)}<td>{r.above==null?"—":r.above?"上方":"未站上"}</td></tr>)}</tbody></table></div>
          {!shown.length&&<p>无匹配行业</p>}
          <small>来源为研究库 sw_industry_daily，库内截止 {data.latest}。按所选日期或之前最近交易日计算，排名变化对比 {data.previous??"历史不足"}。按收盘价计算区间收益，缺报价不填补。历史强弱不代表未来收益。</small>
        </section>
      </>}
    </>}
  </div>
}
