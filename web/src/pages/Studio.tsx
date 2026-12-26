import Schedule from "./Schedule"
import Workflow from "./Workflow"
import {type Flow,reportTitle} from "./workflowMath"
import {supplement,report as flowReport} from "./workflowData"
import Execution,{ledger} from "./Execution"
import {cap,type Rates} from "./executionMath"
import {today} from "./memoryMath"
import type {Feed} from "./briefMath"
import {type Watch,type Ticket,type Profile,readProfile,empty} from "./memoryMath"
import Morning from "./Morning"
import {Archive} from "./Archive"
import Harness from "./Harness"
import {Director,exportReview,goals,type Review} from "./Director"
import {useState,useEffect,type ReactNode} from "react"
import {research,type Answer} from "./AssistantPage"
import {teams,dispatch,scenario,modelRoles,type Role} from "./dispatch"
import {current} from "./cockpitMath"
import {get,post} from "../api/client"
import type {Company} from "./askMath"
type Piece={ms?:number;role:Role;answer?:Answer;error?:string;ai?:string;warning?:string;pending?:boolean}
export type Run={flow?:Flow;roundId?:string;rates?:Rates;localMs?:number;modelMs?:number;reviewError?:string;resolved?:string;sector?:string;review?:Review;goal:string;q:string;pieces:Piece[];time:string}
const examples=[
 ["公司研究 × 估值分析","博瑞医药的基本面和估值如何？"],
 ["行业轮动 × 行业筛选","哪些行业领涨？再筛选低估值、盈利改善的行业。"],
 ["持仓体检 × 公告跟踪","检查我的持仓基本面和今天的公告。"],
 ["风险测算","如果医药行业下跌 15%，我的组合损失多少？"]
]
const message=(e:unknown)=>e instanceof Error?e.message:"暂时无法读取，请稍后再试"
function downloadPlan(run:Run){
  const a=document.createElement("a")
  a.href=URL.createObjectURL(new Blob([flowReport(run)],{type:"text/plain;charset=utf-8"}))
  a.download=run.flow!.name+"-"+run.time.slice(0,10)+".txt";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
function save(run:Run){
  const body=[run.q,run.time,...ledger(run),...exportReview(run.review),...run.pieces.flatMap(p=>[teams[p.role],p.error,p.answer?.title,p.answer?.detail,
    p.answer?.heading?.join(" | "),...p.answer?.rows?.map(r=>r.join(" | "))??[],...p.answer?.links?.map(l=>l.text+" "+l.url)??[],
    p.answer?.source,p.ai?"模型草稿 · "+p.ai:p.warning])].filter(Boolean).join("\n\n")
  const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([body],{type:"text/plain"}))
  a.download="联合研究-"+run.time.slice(0,10)+".txt";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
function Evidence({p}:{p:Piece}){
  const a=p.answer
  return <section className="unit">
    <header><b>{teams[p.role]}</b><small>{p.error?"缺少条件":p.pending?"查询中…":p.ai?"模型已返回":a?"本地数据":"等待执行"}</small></header>
    {p.error&&<p role="alert">{p.error}</p>}
    {a&&<><h3>{a.title}</h3><p>{a.detail}</p>
    {!!a.rows?.length&&<div className="unit-scroll"><table><thead><tr>{a.heading?.map(h=><th key={h}>{h}</th>)}</tr></thead><tbody>
      {a.rows.map((r,i)=><tr key={i}>{r.map((x,j)=><td key={j}>{x}</td>)}</tr>)}</tbody></table></div>}
    {a.links?.map((x,i)=><p key={i}><a href={x.url} target="_blank" rel="noreferrer">{x.text}</a></p>)}
    <small>{a.source}</small>
    {p.ai&&<article><b>模型解读 · 请核实</b><p>{p.ai}</p></article>}
    {p.warning&&<p role="alert">{p.warning}</p>}
    <footer><a href={a.code?"#equity/0/"+a.code:["industry","rotation"].includes(p.role)?"#rotation":p.role==="market"?"#market":["wire","events"].includes(p.role)?"#news":"#personal"}>查看原始页面 ↗</a></footer></>}
  </section>
}
export default function Studio({modes,toggle,dark}:{modes:ReactNode;toggle:()=>void;dark:boolean}){
  const [profile,update]=useState<Profile|null>(()=>{try{return readProfile()}catch{return null}})
  const [repeat,toggleRetry]=useState(false),[model,modelStage]=useState(false),[start,begin]=useState(0)
  const [pins,pin]=useState<Watch[]>([])
  const [tickets,report]=useState<Ticket[]>([])
  const [goal,focus]=useState(goals[0])
  const [q,edit]=useState(""),[run,set]=useState<Run>(),[busy,wait]=useState(false)
  const [tick,refresh]=useState(0),[feed,setFeed]=useState<Feed>(),[pending,loading]=useState(true)
  const reload=()=>refresh(v=>v+1)
  const home=!run
  useEffect(()=>{
    if(!home)return
    let live=true
    const day=today()
    const check=()=>{if(document.visibilityState==="visible"&&day!==today())reload()}
    const timer=setInterval(check,60000)
    document.addEventListener("visibilitychange",check)
    loading(true);setFeed(undefined)
    get<Feed>("/rotation?period=20").then(x=>{if(live)setFeed(x.quality?.ok?x:{...x,rows:[]})}).catch(()=>{}).finally(()=>{if(live)loading(false)})
    return ()=>{live=false;clearInterval(timer);document.removeEventListener("visibilitychange",check)}
  },[home,tick])
  const [last,context]=useState(""),[err,fail]=useState(""),[history,store]=useState<Run[]>([])
  const [manual,select]=useState<Role[]>([]),[open,show]=useState(false)
  const roles=manual.length?manual:dispatch(q,last)
  const active=run?.pieces.filter(p=>p.answer&&modelRoles.includes(p.role))??[]
  function clear(){toggleRetry(false);set(undefined);edit("");context("");select([]);fail("");show(false);window.scrollTo(0,0)}
  function resume(h:Run){toggleRetry(false);set(h);focus(h.goal);context(h.pieces.find(p=>p.answer?.code)?.answer?.code??"");fail("");edit("");select([]);show(false);window.scrollTo(0,0)}
  const daily={tick,feed,reload,pending,history,pins,pin,resume}
  async function ask(only?:Role,plan?:Flow){
    const previous=only?run:undefined
    const flow=plan??previous?.flow
    const text=plan?reportTitle(plan):previous?.q??q.trim()
    const chosen=only?[only]:plan?.steps??roles
    if(!text||busy)return
    if(!chosen.length||/买入|卖出|下单|目标价|推荐|预测/.test(text)){
      fail("尚未匹配研究任务。请明确股票、行业或持仓问题，也可以手动选研究员。不提供交易指令或价格预测。");return
    }
    fail("");wait(true);toggleRetry(false);modelStage(false)
    const started=performance.now();begin(started)
    const job:Run={flow,roundId:crypto.randomUUID?.()??String(performance.now()),sector:flow?.sector||text.match(/^【([^】]+)】行业轮动/)?.[1],goal:plan?.goal??previous?.goal??goal,q:text,time:new Date().toLocaleString("sv-SE"),pieces:chosen.map(role=>({role}))}
    set(job);edit("");select([]);show(false);if(flow){context("");focus(job.goal);window.scrollTo(0,0)}
    const source=async()=>{
      let query=flow?.code||previous?.resolved||text
      if(!previous&&!/\d{6}/.test(query)&&last&&/^(它|该股|这家|再看|继续|那它)|^(估值|盈利|现金流|基本面|市盈率|市净率)(如何|呢|怎么样)?[？?。]?$/.test(query)){
        const all=await get<Company[]>("/assistant/coverage")
        if(!all.some(c=>c.name.length>1&&query.includes(c.name)))query=last+" "+query
      }
      job.resolved=query
      return research(query,"stock")
    }
    let shared:Promise<Answer>|undefined
    async function execute(p:Piece){
      const at=performance.now()
      p.pending=true
      set({...job})
      try{
        if(p.role==="stock"||p.role==="valuation"){
          const a=await (shared??=source())
          if(a.code)context(a.code)
          const parts=a.detail.split("。")
          if(p.role==="stock")p.answer={...a,detail:parts.slice(2).join("。")}
          else p.answer={...a,detail:parts.slice(0,2).join("。")+"。",rows:undefined,heading:undefined}
        }else if(p.role==="market"||p.role==="wire")p.answer=await supplement(p.role,flow)
        else p.answer=await research(p.role==="stress"?scenario(text):text,p.role,flow?.sector,flow?.shock)
      }catch(e){p.error=message(e)}
      p.pending=false
      p.ms=Math.round(performance.now()-at)
      set({...job})
    }
    if(flow?.serial){for(const piece of job.pieces)await execute(piece)}
    else await Promise.all(job.pieces.map(execute))
    if(job.pieces.some(p=>p.answer&&modelRoles.includes(p.role)))await review(job,false)
    job.localMs=Math.round(performance.now()-started)
    store(h=>[job,...h].slice(0,8));set({...job});wait(false)
  }
  async function review(job:Run,model:boolean){
    const tasks=job.pieces.filter(p=>p.answer&&modelRoles.includes(p.role))
    const code=tasks.find(p=>p.answer?.code)?.answer?.code
    try{
      const next=await post<Review>("/director/review",{roles:tasks.map(p=>p.role),focus:job.goal,code,model,retry:model&&repeat,sector:job.sector,call_limit:job.flow?.budget})
      job.review=next
      set({...job})
    }catch(e){job.reviewError="复核请求未完成，无法确认模型用量。"+message(e)}
  }
  async function interpret(){
    if(!run||busy||!active.length)return
    const max=cap(active.length,run.goal==="多空辩论",repeat)
    if(run.flow&&max>run.flow.budget){fail("本轮最多需 "+max+" 次调用，超过配置上限，未发送。");return}
    if(!confirm("本轮重新读取证据，最多调用平台模型 "+max+" 次，可能计费。"+(repeat?"每个失败阶段最多重试一次。":"不自动重试。")+"发送固定研究重点、公开数据与模型意见，不发送原问题、个人持仓或笔记。继续吗？"))return
    const started=performance.now()
    const job:Run={...run,roundId:crypto.randomUUID?.()??String(performance.now()),time:new Date().toLocaleString("sv-SE"),review:undefined,reviewError:undefined,modelMs:undefined,rates:undefined}
    begin(started);modelStage(true);wait(true);fail("");set(job)
    await review(job,true)
    job.modelMs=Math.round(performance.now()-started)
    store(h=>[job,...h].slice(0,8));set({...job});wait(false);toggleRetry(false);modelStage(false)
  }
  function price(rates:Rates){
    if(!run)return
    const next={...run,rates}
    set(next)
    store(h=>h.map(old=>run.roundId&&old.roundId===run.roundId?next:old))
  }
  return <div className="studio">
    <header className="st-nav"><strong>◩　Quant Desk</strong>{modes}<button onClick={toggle}>{dark?"浅色":"深色"}</button></header>
    <div className={home?"st-body home15":"st-body"}>
      <div className="st-meta"><span>{current?(current.demo?"示例组合":"个人摘要")+" · "+current.query:"未带入个人组合"}　<a href="#personal">组合管理 ↗</a></span>
        <button disabled={busy} onClick={clear}>{home?"清空输入":"← 返回提问"}</button></div>
      <Archive daily={daily} profile={profile} update={update} tickets={tickets} prepare={(w,g)=>{
        set(undefined);context("");fail("");show(false);focus(g)
        edit(w.code?w.code+" 的基本面与估值如何？":"【"+w.name+"】行业轮动排名变化与估值、盈利改善能否相互印证？")
        select(w.code?["stock","valuation"]:["rotation","industry"])
        requestAnimationFrame(()=>{document.querySelector(".studio form")?.scrollIntoView({block:"center"});document.querySelector<HTMLTextAreaElement>(".studio textarea")?.focus()})
      }} run={run} busy={busy} restore={resume}/>
      {run&&<div className="st-meta"><h2>{run.q}</h2><button disabled={busy} onClick={()=>save(run)}>导出研究记录</button></div>}
      {home&&<Schedule/>}
      {home&&<Workflow industries={feed?.rows.map(r=>r.name)??[]} launch={f=>ask(undefined,f)}/>}
      {home&&<h1 className="ask19">今天想研究什么？</h1>}
      <form onSubmit={e=>{e.preventDefault();ask()}}>
        <label className="director-goal">研究重点<select value={goal} onChange={e=>focus(e.target.value)}>{goals.map(g=><option key={g}>{g}</option>)}</select><span>本地核对免费 · 模型调用需确认</span></label>
        <textarea aria-label="投研问题" placeholder={last?"继续追问 "+last+"，或输入新问题…":"例如，看看博瑞医药的盈利趋势和估值，再查行业轮动排名"} value={q} maxLength={300} onChange={e=>edit(e.target.value)} onKeyDown={e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();ask()}}}/>
        <footer><button type="button" onClick={()=>show(!open)}>{manual.length?"手动分工":"自动分工"} ⌄</button>
          <div>{roles.map(r=><span key={r}>{teams[r]}</span>)}</div><button className="st-primary" disabled={busy||!q.trim()}>{busy?"处理中…":"开始研究 ↑"}</button>
        </footer>
        {open&&<div className="st-roles">{(Object.keys(teams) as Role[]).map(r=><button key={r} type="button" aria-pressed={manual.includes(r)} onClick={()=>select(manual.includes(r)?manual.filter(x=>x!==r):[...manual,r])}>{teams[r]}</button>)}<button type="button" onClick={()=>select([])}>恢复自动</button></div>}
      </form>
      {!run&&<Morning daily={daily} report={report} watch={(profile??empty).watch.map(w=>w.industry)} prepare={name=>{edit("【"+name+"】行业轮动排名变化与估值、盈利改善能否相互印证？");select(["rotation","industry"]);focus("多空辩论");fail("");document.querySelector("textarea")?.focus()}}/>}
      {err&&<p role="alert">{err}</p>}
      {run?<><div className="st-meta"><span>{run.pieces.filter(p=>p.answer).length} / {run.pieces.length} 项已取得数据 · {run.time}</span>
        {active.length>0&&<button className="st-primary" disabled={busy||!!run.flow&&cap(active.length,run.goal==="多空辩论",repeat)>run.flow.budget} onClick={interpret}>{busy?"研究中…":run.goal==="多空辩论"?"启动多空辩论 · 3 个角色":"委托投研总监 · "+active.length+" 位研究员"}</button>}</div>
        {run.flow&&<section className="f17-result"><b>{run.flow.name} · {run.flow.layout}</b>
          <p>上限 {run.flow.budget} 次 / 轮　{!active.length?"无可委托的模型任务":cap(active.length,run.goal==="多空辩论",repeat)>run.flow.budget?"当前上限不足，模型委托已禁用。":"本轮最多调用 "+cap(active.length,run.goal==="多空辩论",repeat)+" 次。"} 仅公司、估值、行业轮动及筛选可提交模型。</p>
          {!busy&&<><button onClick={()=>downloadPlan(run)}>下载流程报告</button><details><summary>预览报告</summary><pre>{flowReport(run)}</pre></details></>}
        </section>}
        <Execution run={run} busy={busy} start={start} model={model} repeat={repeat} toggle={toggleRetry} price={price} retry={role=>ask(role)}/>
        {run.review&&<Director result={run.review}/>}
        {!busy&&run.pieces.some(p=>p.answer)&&<Harness key={run.time} run={run}/>}
        {run.pieces.map(p=><Evidence key={p.role} p={p}/>)}</>:<div className="st-ex">{examples.map(([k,v])=><button key={k} title={v} onClick={()=>{edit(v);select([]);fail("");document.querySelector<HTMLTextAreaElement>(".studio form textarea")?.focus()}}><b>{k.split(" × ")[0]}</b></button>)}</div>}
      {run&&history.length>1&&<details><summary>本次研究记录 · {history.length}</summary>{history.map((h,i)=><button key={i} disabled={busy} onClick={()=>resume(structuredClone(h))}>{h.time} · {h.q}</button>)}</details>}
      <small>本地规则分工 · 最近 8 次记录保存在当前标签页内存，刷新页面清除临时记录，已归档版本保留。持仓与公告任务仅本地核查。<a href="#agent">独立智能体工作台 ↗</a></small>
    </div>
  </div>
}
