import Lens46,{summary46,type Snapshot} from "./Lens46"
import {useEffect,useState} from "react"
import {get,post,newsApi,type NewsItem} from "../api/client"
import {localDate} from "../utils/date"
import "./equity.css"
import {offer,ask31} from "./bridge31"
type N=number|null
type Ratio={value:N;rank:N;n:number}
type Data=Snapshot&{code:string;name:string;industry:string|null;asOf:string|null;start:string|null;end:string|null;pe:Ratio;pb:Ratio;warnings:string[];
  facts:{end:string;published:string;roe:N;cash:N;capex:N}[];
  growth:{end:string;revenue:N;profit:N;roe:N}[];
  perf:{days:number;stock:N;sector:N;market:N}[]}
type Coverage={rows:{end:string;count:number;total:number;common:number;delta:N}[];errors:number}
const fmt=(v:N|undefined,k=1,s="")=>v==null?"—":(k*v).toFixed(2)+s
const pct=(v:N|undefined)=>fmt(v,100,"%")
const gap=(x:N,y:N)=>x==null||y==null?null:x-y
const iso=(x:string|null)=>x?.replace(/^(\d{4})(\d{2})(\d{2})$/,"$1-$2-$3")||"—"
const keys=["投资逻辑","主要风险","证伪条件","下次复核"]
function notesFor(key:string):string[]{
  try{const v=JSON.parse(localStorage.getItem(key)||"[]");if(Array.isArray(v)&&v.length===4&&v.every(s=>typeof s==="string"))return v}catch{}
  return keys.map(()=>"")
}
function Table({head,rows}:{head:string[];rows:(string|number)[][]}){
  return rows.length?<div className="eq-scroll"><table><thead><tr>{head.map(h=><th key={h}>{h}</th>)}</tr></thead>
    <tbody>{rows.map((r,i)=><tr key={i}>{r.map((x,j)=><td key={j}>{x}</td>)}</tr>)}</tbody></table></div>:<p>本地暂无记录</p>
}
export default function EquityPage({initial,range=20}:{initial?:string;range?:number}){
  const code=initial&&/^\d{6}$/.test(initial)?initial:"688166"
  const key="quant.thesis."+code
  const [input,edit]=useState(code),[rev,refresh]=useState(0)
  const [d,set]=useState<Data>(),[err,error]=useState("")
  const [funds,load]=useState<Coverage>(),[missing,fail]=useState(false)
  const [news,feed]=useState<NewsItem[]>(),[ann,only]=useState(false),[reading,read]=useState(false)
  const [notes,write]=useState(()=>notesFor(key)),[local,warn]=useState(true)
  const [ai,report]=useState(""),[msg,status]=useState(""),[busy,wait]=useState(false)
  const [period,choose]=useState([5,20,60,120].includes(range)?range:20)
  const url="/equity/"+code
  useEffect(()=>{
    let live=true
    set(undefined);load(undefined);fail(false);error("");report("");status("");feed(undefined)
    get<Data>(url+"?lens=true").then(v=>{if(live)set(v)}).catch(e=>{if(live)error(String(e.message))})
    get<Coverage>(url+"/funds").then(v=>{if(live)load(v)}).catch(()=>{if(live)fail(true)})
    return ()=>{live=false}
  },[url,rev])
  useEffect(()=>{
    if(d)return offer({page:"equity",prompt:code+"近"+period+"日跑赢所属行业了吗？",label:d.name+" · "+code+" · "+iso(d.asOf),day:d.asOf?iso(d.asOf):undefined})
  },[d,code,period])
  function save(i:number,s:string){
    const v=notes.map((x,j)=>i===j?s:x);write(v)
    try{localStorage.setItem(key,JSON.stringify(v));warn(true)}catch{warn(false)}
  }
  async function events(){
    read(true)
    try{const v=await newsApi.stock(code);feed([...v.items].sort((a,b)=>(b.time||"").localeCompare(a.time||"")))}
    catch{feed([])}finally{read(false)}
  }
  async function generate(){
    if(!confirm("将股票代码、名称、行业及公开财务、估值和行情统计发给平台配置的模型，可能产生费用。不会发送持仓、笔记或资讯。继续吗？"))return
    wait(true);status("");report("")
    try{report((await post<{text:string}>(url+"/report",{})).text)}
    catch(e){status(e instanceof Error?e.message:"生成失败")}finally{wait(false)}
  }
  const shown=news?.filter(x=>!ann||x.source.includes("公告"))
  function download(){
    if(!d)return
    const lines=["# "+d.name+" "+code+" · "+localDate(),"行业 "+(d.industry||"未映射")+" · 行情基准日 "+iso(d.asOf),
      summary46(d,period),
      ...d.perf.map(p=>p.days+" 日个股 "+pct(p.stock)+" / 行业 "+pct(p.sector)+" / 沪深300 "+pct(p.market)),
      "估值 "+d.start+" 至 "+d.end+" · PE "+fmt(d.pe.value)+" 分位 "+pct(d.pe.rank)+" · PB "+fmt(d.pb.value)+" 分位 "+pct(d.pb.rank),
      "## 财务数据",...d.facts.map(x=>x.end+" 公告 "+x.published+" ROE "+fmt(x.roe,1,"%")+" 经营现金流（元）"+fmt(x.cash)+" 资本开支（元）"+fmt(x.capex)),
      ...d.growth.map(x=>x.end+" 营收同比 "+fmt(x.revenue,1,"%")+" 利润同比 "+fmt(x.profit,1,"%")),
      "## 基金披露样本",...(funds?.rows??[]).map(x=>x.end+" "+x.count+"/"+x.total+" 共同样本变化 "+(x.delta??"—")),
      "## 事件",...(news??[]).map(x=>[x.time,x.title,x.url].join(" ")),
      "## 个人记录",...keys.map((k,i)=>k+"　"+notes[i]),"## AI 草稿（待核实）",ai||"未生成",...d.warnings,
      "来源为平台本地库及所载链接。缺失值留空，历史分位仅统计正值，报告期不等于披露日期。"]
    const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([lines.join("\n\n")],{type:"text/markdown"}))
    a.download=code+"-研究底稿-"+localDate()+".md";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
  }
  return <div className="eq">
    <form onSubmit={e=>{e.preventDefault();if(input===code)refresh(x=>x+1);else window.location.hash="equity/"+period+"/"+input}}>
      <h2>个股深度研究</h2><input aria-label="股票代码" pattern="[0-9]{6}" maxLength={6} required value={input} onChange={e=>edit(e.target.value)}/>
      <button disabled={busy||reading}>查询</button><button type="button" disabled={!d} onClick={download}>导出研究底稿</button></form>
    {!d?<section>{err||"读取本地行情与财务记录…"}</section>:<>
      <section><header><h2>{d.name} <small>{code}　{d.industry||"行业未映射"}</small></h2><small>行情对齐日 {iso(d.asOf)}　·　估值 {d.end||"—"}</small></header>
      <div className="eq-strip">{[[period+" 日涨跌",pct(d.perf.find(v=>v.days===period)?.stock)],["沪深300 · "+period+" 日",pct(d.perf.find(v=>v.days===period)?.market)],["市盈率 TTM",fmt(d.pe.value)],["市净率",fmt(d.pb.value)]].map(([k,v])=><div key={k}>{k}<strong>{v}</strong></div>)}</div>
      <Lens46 d={d} n={period} pick={choose} ask={()=>ask31("equity")}/>
      {d.warnings.map(w=><small key={w}>{w}</small>)}</section>
      <section><h3>相对强弱</h3><Table head={["交易日","复权涨跌","申万行业","沪深300","超行业 (百分点)"]} rows={d.perf.map(p=>[p.days,pct(p.stock),pct(p.sector),pct(p.market),fmt(gap(p.stock,p.sector),100)])}/>
      <small>按沪深 300 交易日对齐，全区间完整才计算。行业使用当前分类。</small></section>
      <section><h3>历史估值分位</h3>{[d.pe,d.pb].map((r,i)=><div key={i}><header>{i?"市净率 PB":"市盈率 PE TTM"}<b>{pct(r.rank)}</b></header><div className="eq-bar">{r.rank!=null&&<i style={{width:pct(r.rank)}}/>}</div><small>正值样本 {r.n} 条</small></div>)}
      <small>{d.start||"—"} 至 {d.end||"—"}，近 1260 条记录中不高于最新值的正样本比例。最新非正或不足 60 条不计算。</small></section>
      <section><h3>盈利趋势</h3><Table head={["报告期","营收同比","净利润同比","ROE"]} rows={d.growth.map(x=>[x.end,fmt(x.revenue,1,"%"),fmt(x.profit,1,"%"),fmt(x.roe,1,"%")])}/><small>基本面历史快照无公告时间，仅供研究。不同报告期长度请分开比较。</small></section>
      <section><h3>现金流质量 · 亿元</h3><Table head={["报告期","公告日","经营净额","资本开支","差额"]} rows={d.facts.map(x=>[x.end,x.published,fmt(x.cash,1e-8),fmt(x.capex,1e-8),fmt(gap(x.cash,x.capex),1e-8)])}/><small>原始报表口径，差额为经营现金流净额减资本开支，未拆分单季。</small></section>
      <section><h3>公募持仓变化</h3>{funds?<Table head={["报告期","披露持有","覆盖代码","共同样本","净变化"]} rows={funds.rows.map(x=>[x.end,x.count,x.total,x.common,x.delta??"—"])}/>:<p>{missing?"持仓目录不可用":"读取披露明细…"}</p>}
      <small>仅统计有明确披露的基金代码，不合并份额。净变化按相邻两期共同样本计算，未披露不代表清仓。{funds?.errors?"异常文件或记录 "+funds.errors+" 条。":""}</small></section>
      <section><header><h3>公告与事件</h3><button disabled={reading} onClick={events}>{reading?"读取中…":"查询东财"}</button></header>
        <small>点击后通过现有资讯接口查询证券代码，返回范围有限。</small>
        {news&&<><button aria-pressed={ann} onClick={()=>only(!ann)}>仅公告</button>{shown?.length?shown.map((x,i)=><p key={i}><small>{x.time} · {x.source}</small><br/><a href={/^https?:\/\//i.test(x.url)?x.url:"#news"} target="_blank" rel="noreferrer">{x.title}</a></p>):<p>未获得匹配记录，请核对来源。</p>}</>}</section>
      <section><h3>观点与证伪</h3>{keys.map((k,i)=><label key={k}>{k}<input type={i===3?"date":"text"} value={notes[i]} onChange={e=>save(i,e.target.value)}/></label>)}<small>{local?"按股票代码保存在本浏览器，导出包含这些记录。":"浏览器保存失败，请导出。"}</small></section>
      <section><header><h3>AI 研究备忘</h3><button disabled={busy} onClick={generate}>{busy?"生成中…":"生成报告"}</button></header><small>使用平台模型分析本地基本面、估值和相对表现。不含个人持仓、观点、事件或基金披露数据。结论需核对。</small><p style={{whiteSpace:"pre-wrap"}}>{ai||msg}</p></section>
    </>}
  </div>
}
