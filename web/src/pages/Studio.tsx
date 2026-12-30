import Changes47 from "./ResearchChanges47"
import Lens46,{local46,type Snapshot} from "./Lens46"
import Health39 from "./Health39"
import Attribution38 from "./Attribution38"
import {get} from "../api/client"
import {localTools,type Action23} from "./tools23"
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
import {teams,periodQuestion,comparePeer,planQuestion,scenario,modelRoles,type Role} from "./dispatch"
import {current} from "./cockpitMath"
import "./start27.css"
import "./simple29.css"
import "./Ask48.css"
import {industries31,premise,type Context31} from "./bridge31"
import Registry30,{readOff} from "./Registry30"
import Process22 from "./Process22"
import {liveReview,type Event22} from "./live22"

import type {Company} from "./askMath"
type Piece={ms?:number;role:Role;answer?:Answer;error?:string;ai?:string;warning?:string;pending?:boolean}
export type Run={origin?:Context31;adaptive?:boolean;period?:number;peer?:boolean;preflight?:Event22[];actions?:Action23[];events?:Event22[];flow?:Flow;roundId?:string;rates?:Rates;localMs?:number;modelMs?:number;reviewError?:string;resolved?:string;sector?:string;review?:Review;goal:string;q:string;pieces:Piece[];time:string}
const starters=[
 ["行业趋势","银行近20日行业轮动排名"],
 ["个股对比","博瑞医药跑赢所属行业了吗？"],
 ["市场扫描","近 20 日哪些行业领涨？"]
]
const message=(e:unknown)=>e instanceof Error?e.message:"暂时无法读取，请稍后再试"
function downloadPlan(run:Run){
  const a=document.createElement("a")
  a.href=URL.createObjectURL(new Blob([flowReport(run)],{type:"text/plain;charset=utf-8"}))
  a.download=run.flow!.name+"-"+run.time.slice(0,10)+".txt";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
function save(run:Run){
  const body=[run.q,run.time,...ledger(run),...(run.actions??[]).map(x=>[x.name,x.input,x.result||x.error,x.ms+" ms"].join(" · ")),...[...(run.preflight??[]),...(run.events??[])].flatMap(x=>x.kind==="tool"&&x.ms!=null?[[x.name,...(x.result??[]),...(x.notes??[]),x.ms+" ms"].join(" · ")]:[]),...exportReview(run.review),...run.pieces.flatMap(p=>[teams[p.role],p.error,p.answer?.title,p.answer?.detail,
    p.answer?.heading?.join(" | "),...p.answer?.rows?.map(r=>r.join(" | "))??[],...p.answer?.links?.map(l=>l.text+" "+l.url)??[],
    p.answer?.source,p.ai?"模型草稿 · "+p.ai:p.warning])].filter(Boolean).join("\n\n")
  const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([body],{type:"text/plain"}))
  a.download="联合研究-"+run.time.slice(0,10)+".txt";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
function Evidence({p}:{p:Piece}){
  const a=p.answer
  return <section className="unit" tabIndex={-1} id={"evidence-"+p.role}>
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
function More29({title,children}:{title:string;children:ReactNode}){
  const [seen,load]=useState(false)
  return <details className="more29" onToggle={e=>{if(e.currentTarget.open)load(true)}}>
    <summary>{title}</summary>{seen&&<div className="stack29">{children}</div>}
  </details>
}

function LocalComparison({d,period,quick}:{d:Snapshot;period:number;quick:(q:string)=>void}){
  const [n,choose]=useState(period)
  const w=d.lens?.windows.find(x=>x.days===period)
  const pct=(x?:number|null)=>x==null?"—":(x*100).toFixed(2)+"%"
  return <><div className="stats48">{[["个股 · "+period+" 日",pct(w?.curves[0]?.[period])],[d.industry||"行业",pct(w?.curves[1]?.[period])],["沪深300",pct(w?.curves[2]?.[period])]].map(([label,v],i)=><div key={i}>{label}<b>{v}</b></div>)}</div>
  <details className="lens48"><summary>走势、估值与财报　·　{d.asOf?.replace(/^(\d{4})(\d\d)(\d\d)$/,"$1-$2-$3")||"日期待核对"}</summary>
  <Lens46 d={d} n={n} pick={choose} ai ask={()=>quick(d.code+" 近"+n+"日跑赢所属行业了吗？")}/></details></>
}
export default function Studio({handoff,modes,toggle,dark}:{handoff?:Context31;modes:ReactNode;toggle:()=>void;dark:boolean}){
  const [profile,update]=useState<Profile|null>(()=>{try{return readProfile()}catch{return null}})
  const [repeat,toggleRetry]=useState(false),[model,modelStage]=useState(false),[start,begin]=useState(0)
  const [pins,pin]=useState<Watch[]>([])
  const [tickets,report]=useState<Ticket[]>([])
  const [goal,focus]=useState(goals[0])
  const [q,edit]=useState(""),[run,set]=useState<Run>(),[busy,wait]=useState(false)
  const [tick,refresh]=useState(0),[feed,setFeed]=useState<Feed>(),[pending,loading]=useState(true)
  const reload=()=>refresh(v=>v+1)
  const home=!run
  const [panel,panelTo]=useState("")
  const switchPanel=(v:string)=>panelTo(v===panel?"":v)
  const [paper38,review38]=useState<{day?:string;count:number}>()
  const [origin,carry]=useState<Context31>()
  const [incoming,hold]=useState<Context31>()
  function accept(c:Context31){
    clear();panelTo("");carry(c);edit(c.prompt);focus(goals[0]);hold(undefined)
  }
  useEffect(()=>{
    if(handoff?.page==="paper38"){
      review38({day:handoff.day,count:handoff.period38??1});window.scrollTo(0,0);return
    }
    review38(undefined)
    if(!handoff){hold(undefined);return}
    if(run&&run.origin?.label===handoff.label&&run.origin?.prompt===handoff.prompt&&run.origin?.historical===handoff.historical&&run.q===handoff.prompt&&handoff.page!=="personal")return
    if(busy||q.trim()&&q!==handoff.prompt)hold(handoff)
    else accept(handoff)
  },[handoff])
  useEffect(()=>{
    if(!home)return
    let live=true
    const day=today()
    const polling=setInterval(()=>{if(document.visibilityState==="visible"&&location.hash==="#ai")reload()},900000)
    const check=()=>{if(document.visibilityState==="visible"&&day!==today())reload()}
    const timer=setInterval(check,60000)
    document.addEventListener("visibilitychange",check)
    loading(true);setFeed(undefined)
    get<Feed>("/rotation?period=20").then(x=>{if(live)setFeed(x.quality?.ok?x:{...x,rows:[]})}).catch(()=>{}).finally(()=>{if(live)loading(false)})
    return ()=>{live=false;clearInterval(polling);clearInterval(timer);document.removeEventListener("visibilitychange",check)}
  },[home,tick])
  const [last,context]=useState(""),[err,fail]=useState(""),[history,store]=useState<Run[]>([])
  const [off,updateOff]=useState<Role[]>(readOff)
  function blocked30(required:Role[]){
    const missing=off.filter(r=>required.includes(r))
    if(missing.length)fail("请在「MCP 与智能体」开启"+missing.map(r=>teams[r]).join("、")+"，再重新提问。")
    return missing.length>0
  }
  const [manual,select]=useState<Role[]>([]),[open,show]=useState(false)
  const local=run?.pieces.find(p=>p.answer?.[local46])?.answer?.[local46]
  const priorCode=local?.code??run?.pieces.find(p=>p.role==="stock")?.answer?.code
  const priorSector=run?.pieces.find(p=>p.role==="rotation")?.answer?.day?run.sector:undefined
  const parse=(value:string)=>periodQuestion(value,priorCode?{code:priorCode}:{sector:priorSector})
  const classify=(text:string)=>planQuestion(text,last,industries31)
  const auto=classify(parse(q).text)
  const roles=manual.length?manual:auto.roles
  const active=run?.pieces.filter(p=>p.answer&&modelRoles.includes(p.role))??[]
  function clear(){panelTo("");carry(undefined);hold(undefined);toggleRetry(false);set(undefined);edit("");context("");select([]);fail("");show(false);window.scrollTo(0,0)}
  function resume(h:Run){carry(h.origin);hold(undefined);toggleRetry(false);set(h);focus(h.goal);context(h.pieces.find(p=>p.answer?.code)?.answer?.code??"");fail("");edit("");select([]);show(false);window.scrollTo(0,0)}
  const daily={tick,feed,reload,pending,history,pins,pin,resume}
  async function ask(only?:Role,plan?:Flow,shortcut?:string){
    const text38=(shortcut??q).trim()
    if(!only&&!plan&&/策略体检|模拟账户体检|轮动体检/.test(text38)){
      fail("");review38({count:-1});window.scrollTo(0,0);return
    }
    if(!only&&!plan&&/模拟账户|模拟组合/.test(text38)&&/盈亏|归因|赚|亏|复盘/.test(text38)){
      const span=text38.match(/(\d+)\s*(?:个)?(?:交易)?[日天]/)
      const count=/成立以来|全部/.test(text38)?0:span?Number(span[1]):1
      if(![0,1,5,20].includes(count)){fail("模拟账户支持当日、近 5 日、近 20 日或成立以来。");return}
      fail("");review38({count})
      window.scrollTo(0,0);return
    }
    const request=parse(shortcut??q)
    const auto=classify(request.text)
    const automatic=(!!shortcut||!manual.length)&&!plan&&!only
    const roles=automatic?auto.roles:manual
    if(automatic&&request.issue&&(request.only||roles.includes("rotation")||roles.includes("stock")||roles.includes("valuation")||auto.lookup)){fail(request.issue);return}
    if(automatic&&auto.issue){fail(auto.issue);return}
    const previous=only?run:undefined
    const flow=plan??previous?.flow
    const text=plan?reportTitle(plan):previous?.q??(automatic?request.text:q.trim())
    const period=previous?.period??(automatic&&(auto.lookup||roles.includes("rotation")||roles.includes("stock")||roles.includes("valuation"))?request.period:20)
    const chosen=only?[only]:plan?.steps??roles
    if(!text||busy)return
    if(!chosen.length||/买入|卖出|下单|目标价|推荐|预测/.test(text)){
      fail("尚未匹配研究任务。请明确股票、行业或持仓问题，也可以手动选研究员。不提供交易指令或价格预测。");return
    }
    const sourceContext=previous?.origin??(plan?undefined:origin)
    if(origin?.historical&&plan){fail("请先退出历史回看再启动工作流。");return}
    if(sourceContext?.historical&&(!automatic&&!only||chosen.length!==1||chosen[0]!=="rotation"||!sourceContext.day)){
      fail("历史回看仅查询行业排名。请先退出回看再研究其他问题。");return
    }
    const adaptive=automatic&&/为什么|为何|持续|趋势|反转|背离|多周期|深度|交叉验证|稳不稳|能否延续|强势|走强|走弱/.test(text)
    if(blocked30(automatic&&(auto.lookup||(adaptive&&chosen.includes("stock")))?[...chosen,"rotation"]:chosen))return
    fail("");wait(true);toggleRetry(false);modelStage(false)
    const started=performance.now();begin(started)
    const job:Run={origin:sourceContext,adaptive,period,peer:automatic&&auto.lookup,flow,roundId:crypto.randomUUID?.()??String(performance.now()),sector:previous?.sector||flow?.sector||(automatic&&auto.sector)||text.match(/^【([^】]+)】行业轮动/)?.[1],goal:plan?.goal??previous?.goal??(shortcut?goals[0]:goal),q:text,time:new Date().toLocaleString("sv-SE"),pieces:chosen.map(role=>({role}))}
    panelTo("");window.scrollTo(0,0);set(job);edit("");select([]);show(false);if(flow){context("");focus(job.goal);window.scrollTo(0,0)}
    if(automatic)context("")
    job.actions=[]
    const tools=localTools(step=>{
      if(!job.actions!.includes(step))job.actions!.push(step)
      set({...job})
    })
    const source=async()=>{
      let query=flow?.code||previous?.resolved||text
      if(!previous&&!/\d{6}/.test(query)&&last&&/^(它|该股|这家|再看|继续|那它|所属行业|同行业|跑赢行业|相对行业)|^(估值|盈利|现金流|基本面|市盈率|市净率)(如何|呢|怎么样)?[？?。]?$/.test(query)){
        const all=await tools.query<Company[]>("/assistant/coverage")
        if(!all.some(c=>c.name.length>1&&query.includes(c.name)))query=last+" "+query
      }
      job.resolved=query
      return research(query,"stock",undefined,undefined,tools,period)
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
        }else if(p.role==="market"||p.role==="wire")p.answer=await supplement(p.role,flow,tools)
        else p.answer=await research(p.role==="stress"?scenario(text):text,p.role,job.sector,flow?.shock,tools,period,job.origin?.historical?job.origin.day:undefined)
      }catch(e){p.error=message(e)}
      p.pending=false
      p.ms=Math.round(performance.now()-at)
      set({...job})
    }
    if(flow?.serial){for(const piece of job.pieces)await execute(piece)}
    else await Promise.all(job.pieces.map(execute))
    if(automatic&&(auto.lookup||(job.adaptive&&roles.includes("stock")&&!roles.includes("rotation")))){
      job.peer=true
      const company=job.pieces.find(p=>p.role==="stock")?.answer
      const sector=company?.companySector
      const reason=sector?"已确认 "+company?.code+" 属于"+sector+"，补查该行业排名":"公司或所属行业未确认，跳过行业对比"
      job.actions!.push({name:"确认所属行业",input:text,started:Date.now(),result:reason})
      if(sector){
        job.sector=sector
        const extra:Piece={role:"rotation"}
        job.pieces.push(extra)
        await execute(extra)
        if(extra.answer){
          const result=comparePeer(company?.comparison,sector,extra.answer.day,extra.answer.sectorReturn,period)
          extra.answer.detail=result+"。"+extra.answer.detail
          extra.answer.title=result
        }
      }
    }
    if(!job.origin?.historical&&job.pieces.some(p=>p.answer&&modelRoles.includes(p.role)))await review(job,false)
    job.localMs=Math.round(performance.now()-started)
    store(h=>[job,...h].slice(0,8));set({...job});wait(false)
  }
  async function review(job:Run,model:boolean){
    const tasks=job.pieces.filter(p=>p.answer&&modelRoles.includes(p.role))
    const code=tasks.find(p=>p.answer?.code)?.answer?.code
    try{
      const next=await liveReview({adaptive:!!job.adaptive,objective:/为什么|为何/.test(job.q)?"寻找解释":/交叉验证|深度/.test(job.q)?"交叉验证":"趋势核对",period:job.period,roles:tasks.map(p=>p.role),focus:job.goal,code,model,retry:model&&repeat,sector:job.sector,call_limit:job.flow?.budget},event=>{job.events=[...(job.events??[]),event];set({...job})})
      job.review=next
      job.events=job.events?.filter(e=>e.kind!=="facts")
      set({...job})
    }catch(e){job.reviewError="复核请求未完成，无法确认模型用量。"+message(e)}
  }
  async function interpret(){
    if(!run||busy||!active.length||run.origin?.historical)return
    if(blocked30(active.map(p=>p.role)))return
    const max=cap(active.length,run.goal==="多空辩论",repeat)
    if(run.flow&&max>run.flow.budget){fail("本轮最多需 "+max+" 次调用，超过配置上限，未发送。");return}
    if(!confirm((run.adaptive?"允许总监在本地补查最多两次行业排名或估值盈利筛选，并使用公开结果。":"")+"本轮重新读取证据，最多调用平台模型 "+max+" 次，可能计费。"+(repeat?"每个失败阶段最多重试一次。":"不自动重试。")+"发送固定研究重点、公开数据与模型意见，不发送原问题、个人持仓或笔记。继续吗？"))return
    const started=performance.now()
    const job:Run={...run,preflight:run.preflight??run.events?.filter(e=>e.kind==="tool"),events:[],roundId:crypto.randomUUID?.()??String(performance.now()),time:new Date().toLocaleString("sv-SE"),review:undefined,reviewError:undefined,modelMs:undefined,rates:undefined}
    window.scrollTo(0,0);begin(started);modelStage(true);wait(true);fail("");set(job)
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
  const rotation=run?.pieces.find(p=>p.role==="rotation")
  const correction=run&&run.sector&&!run.peer?premise(run.q,rotation?.answer?.sectorReturn,run.period??20):""
  const first=rotation?.answer??run?.pieces.find(p=>p.answer)?.answer
  const notes=[...new Set(run?.pieces.flatMap(p=>p.error?[p.error]:[])??[])]
  const extra=Object.entries(run?.review?.evidence??{}).filter(([id])=>/^X[12]$/.test(id))
  const quick=(text:string)=>{if(q.trim()&&!confirm("用这个问题替换当前草稿？"))return;focus(goals[0]);void ask(undefined,undefined,text)}
  return <div className="studio">
    <header className="st-nav"><strong>◩　Quant Desk</strong>{modes}<button onClick={toggle}>{dark?"浅色":"深色"}</button></header>
    {paper38?<div className="rotation" style={{maxWidth:900,margin:"22px auto",padding:"0 12px"}}>
      <section className="check32"><div className="rot-line"><button onClick={()=>review38(undefined)}>← 返回提问</button><small>数据仅在本机核算</small></div>
      {paper38.count===-1?<Health39 expanded/>:<Attribution38 key={String(paper38.day)+paper38.count} day={paper38.day} initial={paper38.count} ai/>}</section>
    </div>:<div className={home?"st-body home15":"st-body result22"}>

      {incoming&&<div className="from31"><span>来自古法 · {incoming.label}</span><button disabled={busy} onClick={()=>accept(incoming)}>替换草稿</button><button onClick={()=>hold(undefined)}>保留原问题</button></div>}
      {origin&&<div className="from31"><span>{origin.historical?"历史回看 · 仅本地日线，未经当期完整性核验":"来自古法"}　{origin.label}</span><button disabled={busy} onClick={clear}>{origin.historical?"退出回看":"清除"}</button></div>}
      {run&&<div className="question29"><button disabled={busy} onClick={clear}>← 新问题</button><h2>{run.q}</h2></div>}
      {run&&!busy&&<section className="answer27" aria-label="本次回答">
        <small>{run.review?.summary?"AI 复核结果":first?"本地查询结果":"没有取得结果"}{first?.day&&!run.peer?"　·　"+first.day:""}</small>
        {run.origin?.day&&first?.day&&first.day!==run.origin.day&&<p className="warn">数据日期已变化，原页面为 {run.origin.day}，本轮为 {first.day}。</p>}
        {correction&&<p className="warn">{correction}</p>}
        <h3>{run.review?.summary?.text??(run.peer&&!rotation?.answer?"暂时无法比较公司与行业":first?.title??"请检查数据或换个问题")}</h3>
        {!run.review?.summary&&rotation?.answer&&!run.sector&&<p>{rotation.answer.rows?.map(r=>r[0]+" "+r[2]).join("　·　")}</p>}
        {!run.review?.summary&&!rotation&&first&&(local?<details className="lens48"><summary>公司数据摘要</summary><p>{first.detail}</p></details>:<p>{first.detail}</p>)}
        {run.review?.summary&&<p>需要注意　{run.review.summary.counter}</p>}
        {!run.review?.summary&&run.modelMs!=null&&!run.reviewError&&<p className="warn">未生成 AI 汇总，保留本地结果。请展开过程查看原因。</p>}
        {!run.review?.summary&&extra.map(([id,e])=><p key={id}>{e.name.replace("结束补查。","")}</p>)}
        {notes.map(note=><p key={note} role="alert">{note}</p>)}
        {rotation?.error&&<a href="#desk">前往今日总览检查行业数据 ↗</a>}
        {run.review?.partial&&run.review.summary&&<p className="warn">部分证据或分析未完成，详见过程。</p>}
        {run.review?.checks.filter(v=>/早于|日期不同|未核验|停止补查|停止跨期|补查失败/.test(v)).map((v,i)=><p key={i} className="warn">{v}</p>)}
        {local&&!run.origin?.historical&&!run.flow&&<LocalComparison key={run.roundId||run.time} d={local} period={run.period??20} quick={quick}/>}
        {!local&&rotation?.answer&&(!run.peer||priorCode)&&!run.flow&&<div><small>换个周期</small>{[5,20,60,120].filter(n=>n!==run.period).map(n=><button key={n} onClick={()=>quick(run.sector?"近"+n+"日呢？":"近"+n+"日行业排名前五是谁？")}>近 {n} 日</button>)}</div>}

      </section>}
      {run&&<Process22 key={run.roundId||run.time} run={run} busy={busy} model={model} start={start} launch={interpret} retry={role=>ask(role)} blocked={!!run.flow&&cap(active.length,run.goal==="多空辩论",repeat)>run.flow.budget}>
      {run?.review&&<Director result={run.review}/>}
        {run.flow&&<section className="f17-result"><b>{run.flow.name} · {run.flow.layout}</b>
          <p>上限 {run.flow.budget} 次 / 轮　{!active.length?"无可委托的模型任务":cap(active.length,run.goal==="多空辩论",repeat)>run.flow.budget?"当前上限不足，模型委托已禁用。":"本轮最多调用 "+cap(active.length,run.goal==="多空辩论",repeat)+" 次。"} 仅公司、估值、行业轮动及筛选可提交模型。</p>
          {!busy&&<><button onClick={()=>downloadPlan(run)}>下载流程报告</button><details><summary>预览报告</summary><pre>{flowReport(run)}</pre></details></>}
        </section>}
        <details className="p22-more"><summary>用时、调用费用与重试设置</summary><Execution run={run} busy={busy} start={start} model={model} repeat={repeat} toggle={toggleRetry} price={price} retry={role=>ask(role)}/></details>

        {!busy&&run.pieces.some(p=>p.answer)&&<Harness key={run.time} run={run}/>}
        {run.pieces.map(p=><Evidence key={p.role} p={p}/>)}
      </Process22>}
      {home&&!origin&&<div className="hero48">
        <svg viewBox="0 0 48 48" width="42" height="42" aria-hidden="true"><path fill="currentColor" d="M5 36 20 10h9L14 36zM20 36l12-21 11 21H32l-2-6-3 6z"/></svg>
        <h1>今天想研究什么？</h1>
      </div>}
      <form onSubmit={e=>{e.preventDefault();if(!busy)ask()}}>
        {open&&<label className="director-goal">研究重点<select value={goal} onChange={e=>focus(e.target.value)}>{goals.map(g=><option key={g}>{g}</option>)}</select><span>本地核对免费 · 模型调用需确认</span></label>}
        <textarea aria-label="投研问题" placeholder={busy?"可以先写下一问，完成后发送…":run?"继续追问…":"输入股票代码、行业或问题…"} value={q} maxLength={300} onChange={e=>edit(e.target.value)} onKeyDown={e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();if(!busy)ask()}}}/>
        <footer><button type="button" onClick={()=>show(!open)}>{manual.length?"手动分工":open?"收起":"自动分工"} ⌄</button>
          {open&&<div>{roles.map(r=><span key={r}>{teams[r]}</span>)}</div>}<button className="st-primary" disabled={busy||!q.trim()}>{busy?"查询中…":"发送 ↑"}</button>
        </footer>
        {open&&<div className="st-roles">{(Object.keys(teams) as Role[]).map(r=><button key={r} type="button" disabled={off.includes(r)&&!manual.includes(r)} aria-pressed={manual.includes(r)} onClick={()=>select(manual.includes(r)?manual.filter(x=>x!==r):[...manual,r])}>{teams[r]}</button>)}<button type="button" onClick={()=>select([])}>恢复自动</button></div>}
      </form>

      {home&&!origin&&!q.trim()&&<div className="ideas48">{starters.map(([label,text])=><button key={label} onClick={()=>quick(text)}>{text} ↗</button>)}</div>}
      <div className="nav48">
       {home&&!origin&&<button aria-expanded={panel==="changes"} onClick={()=>switchPanel("changes")}>研究动态</button>}
       <button aria-expanded={panel==="past"} onClick={()=>switchPanel("past")}>最近提问</button>
       <Registry30 off={off} update={updateOff} busy={busy}/>
      </div>
      {home&&!origin&&<div className="panel48" hidden={panel!=="changes"}><Changes47 board={feed} tick={tick} run={quick}/></div>}
      {panel==="past"&&<div className="panel48 past48">{!history.length&&<small>本次打开工作台后还没有提问。</small>}
       {history.map((h,i)=><button key={i} disabled={busy} onClick={()=>{if(q.trim()&&!confirm("放弃草稿并查看此前回答？"))return;panelTo("");resume(h)}}><span>{h.q}</span><small>{h.time.slice(5,16)}</small></button>)}</div>}
      {err&&<p role="alert" style={{order:home?-9:-3}}>{err}</p>}
      <More29 key={home?"home":"records"} title={home?"更多工具":"更多工具与导出"}>
      {run&&<button disabled={busy} onClick={()=>save(run)}>导出研究记录</button>}
      <div className="st-meta"><span>{current?(current.demo?"示例组合":"个人摘要")+" · "+current.query:"未带入个人组合"}　<a href="#personal">组合管理 ↗</a></span>
</div>
      <Archive daily={daily} profile={profile} update={update} tickets={tickets} prepare={(w,g)=>{
        carry(undefined);set(undefined);context("");fail("");show(false);focus(g)
        edit(w.code?w.code+" 的基本面与估值如何？":"【"+w.name+"】行业轮动排名变化与估值、盈利改善能否相互印证？")
        select(w.code?["stock","valuation"]:["rotation","industry"])
        requestAnimationFrame(()=>{document.querySelector(".studio form")?.scrollIntoView({block:"center"});document.querySelector<HTMLTextAreaElement>(".studio textarea")?.focus()})
      }} run={run} busy={busy} restore={resume}/>
      {!run&&<Morning daily={daily} report={report} watch={(profile??empty).watch.map(w=>w.industry)} prepare={name=>{edit("【"+name+"】行业轮动排名变化与估值、盈利改善能否相互印证？");select(["market","rotation","industry","wire"]);focus("多空辩论");fail("");document.querySelector<HTMLTextAreaElement>(".studio form textarea")?.focus()}}/>}
      {home&&<Schedule/>}
      {home&&<Workflow industries={feed?.rows.map(r=>r.name)??[]} launch={f=>ask(undefined,f)}/>}
      {run&&history.length>1&&<details><summary>本次研究记录 · {history.length}</summary>{history.map((h,i)=><button key={i} disabled={busy} onClick={()=>resume(structuredClone(h))}>{h.time} · {h.q}</button>)}</details>}
      <small>本地规则分工 · 最近 8 次记录保存在当前标签页内存，刷新页面清除临时记录，已归档版本保留。持仓与公告任务仅本地核查。<a href="#agent">独立智能体工作台 ↗</a></small>
      </More29>
    </div>}
  </div>
}
