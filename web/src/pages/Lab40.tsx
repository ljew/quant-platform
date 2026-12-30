import Allocation41 from "./Allocation41"
import {useEffect,useState} from "react"
import {get} from "../api/client"
type Run={annual:number;excess:number;dd:number;turn:number;wins:number;n:number;curve:number[]}
type Plan={signal:string;day:string;targets:string[][];missing:number}
type History={start:string;end:string;dates:string[];models:{name:string;runs:Run[]}[];base:{annual:number;dd:number;curve:number[]};plans:Plan[]}
type Log={date:string;stamp:string;status:string;targets:string[][];diff?:number[]}
type Report={history?:History;issue?:string;forward:{logs:Log[];issues:string[]}}
const names=["原五维","五维等权","动量＋财报＋预期"]
const colors=["#3885ed","#13ab87","#db922d","#9998aa"]
const pct=(v:number)=>(v*100).toFixed(2)+"%"
const pp=(v:number)=>(v*100).toFixed(2)+" 点"
function download(h:History,i:number){
  const csv=[["日期",...names,"行业等权"],...h.dates.map((d,j)=>[d,...h.models.map(m=>m.runs[i].curve[j]),h.base.curve[j]])]
  const a=document.createElement("a")
  a.href=URL.createObjectURL(new Blob(["\uFEFF"+csv.map(r=>r.join(",")).join("\r\n")],{type:"text/csv;charset=utf-8"}))
  a.download="行业实验-"+h.start+"-"+(i?20:5)+"bp.csv";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
function Replay({h,i,cost}:{h:History;i:number;cost:(j:number)=>void}){
  const [at,pick]=useState(h.dates.length-1)
  const data=[...h.models.map(m=>m.runs[i].curve),h.base.curve]
  const max=Math.max(1,...data.flat()),min=Math.min(1,...data.flat())
  const x=(k:number)=>600*k/h.dates.length
  const y=(v:number)=>10+144*(max-v)/Math.max(.01,max-min)
  const plan=h.plans[at]
  return <>
    <div className="rot-line"><b>{h.start} 至 {h.end} · {h.plans.length} 次调仓</b>
      <div className="rot-switch">{[5,20].map((bp,j)=><button key={j} aria-pressed={i===j} onClick={()=>cost(j)}>单边 {bp} bp</button>)}</div>
      <button onClick={()=>download(h,i)}>导出净值</button>
    </div>
    <div className="rot-scroll"><table><thead><tr>{["模型","复合年化","最大回撤","年化超额","年度窗口跑赢","月均双边换手"].map(s=><th key={s}>{s}</th>)}</tr></thead>
    <tbody>{h.models.map((m,k)=>{const r=m.runs[i];return <tr key={k}><td><span style={{color:colors[k]}}>● </span>{m.name}</td><td>{pct(r.annual)}</td><td className="fall">{pct(r.dd)}</td><td>{pp(r.excess)}</td><td>{r.wins} / {r.n} · {pct(r.wins/r.n)}</td><td>{pct(r.turn)}</td></tr>})}
    <tr><td><span style={{color:colors[3]}}>● </span>行业等权</td><td>{pct(h.base.annual)}</td><td>{pct(h.base.dd)}</td><td>—</td><td>—</td><td>—</td></tr></tbody></table></div>
    <small>净值从 1 起算，图中每月取最后一个可用收盘日。回撤和滚动窗口使用日线。超额按年化收益率之差计算，单位为百分点。</small>
    <svg aria-label="三组模型及行业等权净值" role="img" viewBox="0 0 600 166" preserveAspectRatio="none" style={{width:"100%",height:180}}
      onPointerMove={e=>{const b=e.currentTarget.getBoundingClientRect();pick(Math.max(0,Math.min(h.dates.length-1,Math.round((e.clientX-b.left)/b.width*h.dates.length)-1)))}}>
      <path d={"M0 "+y(1)+"h600"} stroke="currentColor" opacity=".25" strokeDasharray="4 4"/>
      {data.map((seq,j)=><polyline key={j} fill="none" stroke={colors[j]} strokeWidth={j===0?2.3:1.6} vectorEffect="non-scaling-stroke" points={[1,...seq].map((v,k)=>x(k)+","+y(v)).join(" ")}/>)}
      <path d={"M"+x(at+1)+" 0v166"} stroke="currentColor" opacity=".45"/>
    </svg>
    <div className="rot-line"><label>净值日　<select aria-label="净值日" value={at} onChange={e=>pick(+e.target.value)}>{h.dates.map((d,k)=><option value={k} key={d}>{d}</option>).reverse()}</select></label>
      <span>信号 {plan.signal}　成交 {plan.day}</span></div>
    <div className="rot-scroll"><table><thead><tr><th>模型</th><th>净值</th><th>当期入选行业</th></tr></thead><tbody>
      {[...names,"行业等权"].map((n,k)=><tr key={n}><td>{n}</td><td>{data[k][at].toFixed(4)}</td><td>{plan.targets[k]?.join(" · ")??"30 行业"}</td></tr>)}
    </tbody></table></div>
    <small>该期 {plan.missing} 个行业有缺项。采用归档标准分及原缺失处理。基准不扣费，三个模型仅对实际买卖额扣费。窗口每 21 日取 252 个收益日，有重叠。</small>
  </>
}
export default function Lab40(){
  const [i,cost]=useState(0)
  const [assets,allocate]=useState(false)
  const [year,start]=useState("2015"),[data,set]=useState<Report>(),[forward,tab]=useState(false),[rev,reload]=useState(0)
  useEffect(()=>{
    let live=true;set(undefined)
    get<Report>("/rotation/lab40?start="+year).then(x=>{if(live)set(x)}).catch(()=>{if(live)set({issue:"读取实验记录失败",forward:{logs:[],issues:["读取失败"]}})})
    return ()=>{live=false}
  },[year,rev])
  const logs=data?.forward.logs??[],done=logs.filter(x=>x.diff)
  return <section className="check32">
    <div className="rot-line"><div className="rot-switch"><button aria-pressed={!forward&&!assets} onClick={()=>{tab(false);allocate(false)}}>历史对照</button><button aria-pressed={assets} onClick={()=>allocate(true)}>大类配置</button><button aria-pressed={forward&&!assets} onClick={()=>{tab(true);allocate(false)}}>冻结后观察</button></div>
    {assets?null:forward?<button onClick={()=>reload(rev+1)}>刷新观察</button>:<label>起始年　<select aria-label="实验起始年" value={year} onChange={e=>start(e.target.value)}>{["2015","2020","2023"].map(v=><option key={v}>{v}</option>)}</select></label>}</div>
    {assets?<Allocation41/>:<>
    <small>原五维沿用归档总分。五维等权给每项 20%。三维组只取动量、财报与分析师预期，各占三分之一。均选前五等权，次交易日收盘起算。仅模拟行业指数，不代表 ETF 实际收益。</small>
    {!data?"正在核验实验数据…":forward?<>
      <b>已留档 {logs.length} 期 · 已结算 {done.length} 期</b>
      {data.forward.issues.map((s,j)=><small key={j}>{s}</small>)}
      <small>仅从安装后成功生成的月末实验计划开始。按后续 21 个交易日复核，未扣费，不拼接净值。不会追认以往月份。</small>
      {done.length>0&&<div className="rot-summary">{names.map((n,j)=><section key={n}><small>{n} · 跑赢等权</small><strong>{done.filter(x=>x.diff![j]>1e-12).length} / {done.length}</strong></section>)}</div>}
      {logs.slice().reverse().map(l=><details key={l.date}><summary>{l.date} · {l.status}</summary><small>计划生成 {l.stamp}</small>{names.map((n,j)=><p key={n}>{n}　{l.targets[j].join("、")}{l.diff&&"　超额 "+pp(l.diff[j])}</p>)}</details>)}
    </>:data.history?<Replay key={year} h={data.history} i={i} cost={cost}/>:data.issue}
    </>}
  </section>
}
