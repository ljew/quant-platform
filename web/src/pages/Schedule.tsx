import {useEffect,useRef,useState} from "react"
import {get,post} from "../api/client"
import {current} from "./cockpitMath"
import "./schedule.css"

type Plan={kind:string;name:string;at:string;enabled:boolean;freq:string}
type Log={uid:string;kind:string;planned:string;created:string;manual:boolean;ms:number;status:string}
type State={clock:string;worker:boolean;pulse:string|null;fault:boolean;plans:Plan[];days:{day:string;open:boolean|null;cache:boolean;jobs:string[]}[];scope:{until:string;n:number}|null;cacheEnd:string|null;runs:Log[]}
type Report={title:string;body:string;status:string;created:string}
const base="/desk-schedule"
const short=(t:string)=>t.replace("T"," ").slice(0,16)
const bad=(x:Log)=>!["已生成","执行中"].includes(x.status)
function download(r:Report){
  const a=document.createElement("a")
  a.href=URL.createObjectURL(new Blob([r.title+" · "+short(r.created)+" · "+r.status+"\n\n"+r.body],{type:"text/plain;charset=utf-8"}))
  a.download=r.title+"-"+r.created.slice(0,19).replace(/:/g,"-")+".txt";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
export default function Schedule(){
  const [opened,show]=useState(false),[data,put]=useState<State>(),[month,choose]=useState("")
  const [date,day]=useState(""),[kind,select]=useState(""),[alerts,only]=useState(false)
  const [report,read]=useState<Report>(),[msg,tell]=useState(""),[busy,wait]=useState(false)
  const [draft,edit]=useState<Record<string,string>>({})
  const generation=useRef(0)
  async function load(m=month){
    const id=++generation.current
    try{
      const x=await get<State>(base+(m?"?month="+m:""))
      if(id===generation.current){put(x);tell("")}
    }catch{if(id===generation.current)tell("调度服务不可用，请检查 Quant 后端版本和数据库。")}
  }
  useEffect(()=>{
    if(busy)return
    void load()
    const timer=setInterval(()=>{if(!document.hidden&&!busy)void load()},60000)
    return ()=>{clearInterval(timer);generation.current++}
  },[month,busy])
  async function act(fn:()=>Promise<void>){
    if(busy)return
    wait(true);tell("")
    try{await fn()}
    catch(e){alert(e instanceof Error?e.message:"操作未完成，请检查服务。")}
    finally{wait(false)}
  }
  function configure(p:Plan,on:boolean){
    const at=draft[p.kind]??p.at
    if(!at)return
    if(on&&!confirm("启用 "+p.name+"，北京时间 "+at+"（"+p.freq+"）。本机后端运行时读取本地数据并保存报告。确认？"))return
    void act(async()=>{
      await post(base+"/setup",{kind:p.kind,enabled:on,at})
      edit(old=>{const x={...old};delete x[p.kind];return x})
    })
  }
  function run(p:Plan){
    void act(async()=>{
      const x=await post<{uid:string}>(base+"/run/"+p.kind,{})
      read(await get<Report>(base+"/report/"+x.uid));choose("");day("");only(false);select("")
      requestAnimationFrame(()=>document.querySelector(".s18-report")?.scrollIntoView({block:"center"}))
    })
  }
  const logs=data?.runs??[],issues=logs.filter(bad)
  const visible=logs.filter(r=>(!date||r.created.startsWith(date))&&(!kind||kind===r.kind)&&(!alerts||bad(r)))
  const find=(k:string)=>data?.plans.find(p=>p.kind===k)?.name||k
  const enabled=data?.plans.filter(p=>p.enabled).length??0
  const codes=current&&!current.demo?current.codes:[]
  const stale=data?.scope&&data.scope.until<=data.clock
  const target=data?.days.find(d=>d.day===date)
  const pulseOk=data?.worker&&!data.fault&&data.pulse&&Date.parse(data.clock)-Date.parse(data.pulse)<120000
  return <section className="s18">
    <button className="s18-open" aria-expanded={opened} onClick={()=>show(!opened)}>
      <b>自动化投研调度中心</b><span>{msg?"连接异常":data?(pulseOk?"调度在线":"调度未就绪")+"　·　"+enabled+" 项启用　·　所选月 "+issues.length+" 项异常":"连接中"}　{opened?"收起 ↑":"展开 ↓"}</span>
    </button>
    {opened&&<div className="s18-body">
      {msg&&<p role="alert">{msg}</p>}
      {data&&<>
      <header><small>北京时间 {short(data.clock)}　·　心跳 {data.pulse?short(data.pulse):"无"}　·　每分钟刷新</small>
        <button disabled={busy} onClick={()=>load()}>刷新状态</button></header>
      {!pulseOk&&<p role="alert">调度线程未启动、心跳超时或运行异常。请检查后端进程与 QUANT_SCHEDULERS。手动运行仍可用。</p>}
      <div className="s18-grid">
        <div><h3>定时任务</h3>
          {data.plans.map(p=><div className="s18-plan" key={p.kind}>
            <div><b>{p.name}</b><small>{p.freq} · {p.enabled?"已启用":"已暂停"}</small></div>
            <input type="time" disabled={busy} aria-label={p.name+"时间"} value={draft[p.kind]??p.at} onChange={e=>edit({...draft,[p.kind]:e.target.value})}/>
            <button disabled={busy} aria-label={(p.enabled?"暂停":"启用")+p.name} aria-pressed={p.enabled} onClick={()=>configure(p,!p.enabled)}>{p.enabled?"暂停":"启用"}</button>
            <button disabled={busy} aria-label={"运行"+p.name} onClick={()=>run(p)}>运行</button>
            {draft[p.kind]!==undefined&&draft[p.kind]!==p.at&&<button className="s18-save" disabled={busy||!draft[p.kind]} onClick={()=>configure(p,p.enabled)}>保存时间</button>}
          </div>)}
          <small>运行会按当前时间另存一份报告，不改变定时计划。收盘行情可能晚于 15:30 入库，请核对日期。</small>
        </div>
        <div><header><h3>任务日历</h3><input aria-label="日历月份" type="month" min="2000-01" max="2099-12" value={month||data.clock.slice(0,7)} onChange={e=>{choose(e.target.value);day("");read(undefined)}}/></header>
          <div className="s18-cal">{[..."一二三四五六日"].map(w=><small key={w}>{w}</small>)}
          {data.days.map((d,i)=>{
            const hits=logs.filter(l=>l.created.startsWith(d.day))
            return <button key={d.day} aria-label={d.day} aria-pressed={date===d.day} className={d.open===false?"s18-off":""} style={!i?{gridColumnStart:new Date(d.day+"T12:00:00").getDay()||7}:undefined} onClick={()=>{day(d.day===date?"":d.day);read(undefined);only(false);select("")}}>
              {Number(d.day.slice(-2))}<small className={hits.some(bad)?"s18-warn":""}>{hits.some(bad)?"! ":d.open===null?"? ":""}{d.jobs.length||"　"}</small></button>
          })}</div>
          <small>数字为按当前配置推算的任务数　! 异常　? 日历未知</small>
          <p>{target?target.day+"　"+(target.jobs.map(find).join("、")||"无已知计划"):"选择日期筛选日志，实际运行以日志为准。"}</p>
          <small>平台日历缓存截至 {data.cacheEnd||"未知"}。{data.days.some(d=>!d.cache)?"未覆盖部分使用内置 2020—2026 休市表，范围外交易日待核实，自动任务跳过。":""}</small>
        </div>
      </div>
      <div className="s18-scope"><b>持仓扫描范围</b><span>{data.scope?data.scope.n+" 只 · "+(stale?"已过期":short(data.scope.until)+" 到期"):"未提供直接持股"}</span>
        <button disabled={busy||!codes.length} onClick={()=>{if(confirm("将 "+codes.length+" 个直接持股代码保存到此 Quant 服务七天。报告会留存并可被该服务的其他使用者查看。仅限可信私有部署，确认同步？"))void act(async()=>{await post(base+"/scope",{codes})})}}>同步代码</button>
        <button disabled={!data.scope||busy} onClick={()=>{if(confirm("清除扫描范围？历史报告仍保留。"))void act(async()=>{await post(base+"/scope",{codes:[]})})}}>清除范围</button>
        {!codes.length&&<a href="#personal">带入组合 ↗</a>}</div>
      <div className="s18-log">
        <header><h3>运行日志与报告库 · {visible.length}</h3>
          <select aria-label="任务筛选" value={kind} onChange={e=>{select(e.target.value);read(undefined)}}><option value="">全部任务</option>{data.plans.map(p=><option key={p.kind} value={p.kind}>{p.name}</option>)}</select>
          <button aria-pressed={alerts} onClick={()=>{only(!alerts);read(undefined)}}>只看异常</button>
          {date&&<button onClick={()=>day("")}>清除日期</button>}</header>
        {report&&<div className="s18-report"><header><b>{report.title} · {report.status}</b><button onClick={()=>download(report)}>下载报告</button><button onClick={()=>read(undefined)}>关闭报告</button></header><pre>{report.body||"执行中，请稍后重新打开。"}</pre></div>}
        {!visible.length&&<p>暂无匹配记录。</p>}
        <div className="s18-scroll">{visible.map(r=><button key={r.uid} disabled={busy} onClick={()=>act(async()=>read(await get<Report>(base+"/report/"+r.uid)))}>
          <span>{short(r.created)}</span><b>{find(r.kind)}</b><small>{r.manual?"手动":"计划 "+r.planned.slice(11,16)}</small>
          <span className={bad(r)?"s18-warn":""}>{r.status}</span><small>{r.ms} ms　↗</small></button>)}</div>
      </div></>}
    </div>}
  </section>
}
