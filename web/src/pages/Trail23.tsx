import {useEffect,useRef,useState,type ReactNode} from "react"
import type {Run} from "./Studio"
import type {Review} from "./Director"
import type {Event22,Stage} from "./live22"
import {teams} from "./dispatch"
import {duration} from "./executionMath"
import "./trail23.css"

type Step={name:string;input:string;detail?:ReactNode;output?:string;time?:number;status?:string}
type Attempt={x:Stage;answer?:Extract<Event22,{kind:"finish"|"start"}>["answer"]}
export default function Trail23({run,facts,busy,model,attempts,badge}:{run:Run;facts?:Review;busy:boolean;model:boolean;attempts:Attempt[];badge:(id:string)=>ReactNode}){
  const [all,expand]=useState(false)
  const [follow,auto]=useState(true)
  const list=useRef<HTMLDivElement>(null)
  const log:Step[]=[]
  const tools=(run.events??[]).filter((e):e is Extract<Event22,{kind:"tool"}>=>e.kind==="tool")
  const choices=run.pieces.filter(p=>p.role!=="rotation"||!run.actions?.some(x=>x.name==="确认所属行业")).map(p=>teams[p.role])
  log.push({name:"明确研究任务",input:run.q,output:run.goal+" · "+choices.join("、"),status:"已分派",
    detail:<p>{run.flow?.serial?"按顺序执行":"可并行查询"}。{choices.includes("公司研究")&&choices.includes("估值分析")?"公司和估值共用同一份公司数据。":""}个人持仓、市场和资讯只在本地核对。</p>})
  for(const e of run.actions??[]){
    const gap=e.result?.includes("不足")||e.result?.includes("未通过")||e.result?.includes("未确认")
    log.push({name:e.name,input:e.input,output:e.error||e.result,status:e.ms==null&&!e.result?undefined:e.error?"失败":gap?"有缺口":"已返回",time:e.ms,
      detail:<p>发起时间　{new Date(e.started).toLocaleTimeString("zh-CN",{hour12:false})}</p>})
  }
  const queried=run.pieces.filter(p=>p.answer||p.error)
  if(queried.length||!run.actions?.length)log.push({
    name:"整理本地结果",input:run.pieces.map(p=>teams[p.role]).join("、"),output:queried.map(p=>teams[p.role]+(p.error?"缺失":"已返回")).join(" · "),
    status:queried.length===run.pieces.length?queried.some(p=>p.error)?"有缺口":"已整理":undefined,
    detail:<>{run.pieces.map(p=><div className="t23-result" key={p.role}><b>{teams[p.role]}</b>　{p.error||p.answer?.title||(p.pending?"查询中":"等待中")}
      {p.answer&&<><p>{p.answer.detail}</p><small>{p.answer.source}</small></>}</div>)}</>})
  const prior=(run.preflight??[]).filter((e):e is Extract<Event22,{kind:"tool"}>=>e.kind==="tool")
  function appendChecks(sequence:typeof tools,local:boolean){
  for(const e of sequence.filter(x=>x.ms==null)){
    const finish=sequence.find(x=>x.name===e.name&&x.ms!=null)
    const notes=finish?.notes??[],result=finish?.result??[]
    log.push({name:e.name,input:e.params||"",time:finish?.ms,status:!finish?undefined:notes.length?"待核对":"已完成",
      output:notes[0]||(e.name.startsWith("自主补查")&&result[0])||(result.length?"取得 "+result.length+" 项证据":finish?"已完成检查":""),
      detail:<>{result.map(x=><p key={x}>{x}</p>)}{notes.map(x=><p key={x} className="warn">{x}</p>)}<div className="p22-list">{!local&&facts&&finish?.refs?.map(badge)}</div></>})
  }
  }
  if(prior.length){
    appendChecks(prior,true)
    log.push({name:"启动模型复核",input:run.goal,output:"重新读取公开证据 · 本地持仓与笔记不提交",status:"已确认"})
  }
  const later=attempts.length?tools.filter(x=>x.name.startsWith("自主补查")):[]
  appendChecks(tools.filter(x=>!later.includes(x)),false)
  if(facts)log.push({name:model||run.modelMs!=null||attempts.length?"确认模型可用证据":"汇总可用证据",input:"核对资料日期、覆盖和分工范围",
    output:Object.keys(facts.evidence).length+" 项证据 · "+facts.checks.length+" 条核对提示",status:Object.keys(facts.evidence).length?"已整理":"有缺口",
    detail:<><div className="p22-list">{Object.keys(facts.evidence).map(badge)}</div>{facts.checks.map((x,i)=><p key={i}>{x}</p>)}</>})
  for(const [index,{x,answer}] of attempts.entries()){
    if(index>0&&attempts[index-1].x.name==="总监分工"&&x.name!=="总监分工")appendChecks(later,false)
    const opinion=answer&&"refs" in answer&&Array.isArray(answer.refs)?answer:null
    log.push({name:x.name+(x.attempt>1?" · 第 "+x.attempt+" 次尝试":""),input:"引用范围　"+(x.sources.join("、")||"无"),
      output:opinion?.text||(answer?Object.values(answer).join(" · "):x.status||"等待模型返回"),status:x.status,time:x.ms,
      detail:opinion?<><p>反证　{opinion.counter}</p><p>下一步　{opinion.next}</p><div className="p22-list">{Array.isArray(opinion.refs)&&opinion.refs.map(badge)}</div></>:null})
  }
  if(attempts[attempts.length-1]?.x.name==="总监分工")appendChecks(later,false)
  if(!busy)log.push({name:run.reviewError?"结束本轮连接":facts?.summary?"生成研究备忘":"结束本轮核对",input:run.goal,
    output:run.reviewError||facts?.summary?.text||(facts?.partial?"已保留可用资料，缺口见核对提示。":"可展开查看各项结果。"),status:run.reviewError?"中断":facts?.partial?"部分完成":"已完成"})
  const next=busy?currentStage():""
  function currentStage(){
    if(!facts)return run.pieces.some(p=>p.pending)?"等待查询返回并整理本地结果":"核验数据来源和日期"
    if(!model)return "整理本地结果"
    if(!Object.keys(facts.tasks).length)return "检查缺口"
    if(run.goal==="多空辩论")return attempts.some(t=>t.x.name==="风险复核")?"汇总结果":"双方意见有效后进行风险复核"
    return attempts.some(t=>t.x.name==="总监汇总")?"核对引用":"分项研究通过后汇总"
  }
  const done=log.filter(x=>x.status).length
  const current=log.filter(x=>!x.status).map(x=>x.name)
  useEffect(()=>{
    const el=list.current
    if(el&&follow)el.scrollTop=el.scrollHeight
  },[log.length,done,follow])
  const lead=run.sector&&run.pieces.find(p=>p.role==="rotation")?.answer?.title
  return <div className="t23">
    {busy&&lead&&<p style={{fontWeight:600}}>{lead}</p>}
    <div className="t23-head"><small>{log.length} 步 · 按启动顺序　{busy?current.length?"进行中 · "+current.join("、"):"等待下一步":"点击任一步查看输入与结果"}</small>
      <button aria-pressed={follow} onClick={()=>auto(!follow)}>{follow?"跟随最新":"恢复跟随"}</button>
      <button onClick={()=>{auto(false);expand(!all);list.current?.scrollTo(0,0)}}>{all?"全部收起":"全部展开"}</button></div>
    {next&&<p className="t23-next">下一步 · {next}</p>}
    <div className="t23-list" ref={list} onWheel={e=>{if(e.deltaY<0)auto(false)}} onTouchMove={()=>auto(false)}>
      {log.map((s,i)=><details key={i+"-"+s.name} open={all} className={!s.status&&busy?"live":""}>
        <summary onClick={()=>auto(false)}>
          <i>{String(i+1).padStart(2,"0")}</i><b>{s.name}</b>
          <span className={!s.status&&busy?"working":!s.status||/缺口|失败|异常|中断|待核对|部分/.test(s.status)?"warn":""}>{s.status||(busy?"执行中":"未确认")}</span>
          <small>{s.time!=null?duration(s.time):""}</small>
          <div>{s.output||s.input}</div>
        </summary>
        <article><small>输入</small><p>{s.input}</p><small>返回</small><p>{s.output||(!busy?"结果未知":"尚未返回")}</p>{s.detail}</article>
      </details>)}
    </div>
  </div>
}
