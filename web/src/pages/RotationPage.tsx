import { useEffect, useState } from "react";
import { get } from "../api/client";
import "./rotation.css";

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

function Scores(){
  const [months,set]=useState<Month[]>([]),[idx,pick]=useState(0),[error,fail]=useState("");
  useEffect(()=>{get<Month[]>("/rotation/archive").then(x=>{set(x);pick(x.length-1)}).catch(e=>fail(e.message))},[]);
  const m=months[idx];
  if(!m)return <section>{error||"读取评分快照…"}</section>;
  const prev=months[idx-1];
  return <section>
    <div className="rot-line"><label>信号月份　<select value={idx} onChange={e=>pick(+e.target.value)}>{months.map((v,i)=><option key={v.date} value={i}>{v.date}</option>)}</select></label>
      <button onClick={()=>download("五维评分-"+m.date,[["排名","行业","总分",...factors,"缺失标识"],...m.rows.map((r,i)=>[i+1,r.name,r.score,...r.factors,r.miss])])}>导出评分</button></div>
    <p>观澜历史评分 · 独立存档至 {months[months.length-1].date}，共 {m.rows.length} 个有分数的行业。综合无评分。星号表示底层分项不完整。</p>
    <div className="rot-scroll"><table><thead><tr>{["排名","行业","较上月","总分",...factors].map(x=><th key={x}>{x}</th>)}</tr></thead>
      <tbody>{m.rows.map((r,i)=>{const old=prev?.rows.findIndex(x=>x.name===r.name)??-1;return <tr key={r.name}>
        <td>{i+1}</td><td>{r.name}</td><td>{diff(old<0?null:old-i)}</td><td><b>{r.score.toFixed(2)}</b></td>
        {r.factors.map((x,k)=><td key={k} className={tone(x)}>{x.toFixed(2)}{r.miss[k]==="1"?"*":""}</td>)}</tr>})}</tbody></table></div>
    <small>分项按行业截面标准化，分数不代表上涨概率。月度快照与当日日线分别更新。</small>
  </section>;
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
  const shown=rows.filter(r=>r.name.includes(search.trim()));
  function select(n:string){choose(n);filter("")}
  const peak=Math.max(.0001,...ranked.map(r=>Math.abs(r.returns[period]??0)));
  return <div className="rotation">
    {mode==="日线轮动"&&data&&!data.quality?.ok&&<strong className="lag19">{date?"历史查询":"日线未通过当前核验"} · 截至 {data.asOf}，仅供历史对照</strong>}
    <div className="rot-line"><h2>行业轮动 <small>申万一级</small></h2><div className="rot-switch">{["日线轮动","五维评分"].map(t=><button key={t} aria-pressed={mode===t} onClick={()=>tab(t)}>{t}</button>)}</div></div>
    {mode==="五维评分"?<Scores/>:<>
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
          {focus&&<Trend row={focus} dates={data.dates}/>}</div>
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
