import type {Trace} from "./executionMath"
import {teams,type Role} from "./dispatch"
import "./director.css"
type Opinion={text:string;counter:string;next:string;refs:string[]}
type Fact={name:string;date:string;role:Role;value:unknown}
export type Review={trace?:Trace[];engine?:string;debate?:Record<string,Opinion>;focus:string;planner:string;tasks:Partial<Record<Role,string>>;evidence:Record<string,Fact>;
  checks:string[];opinions:Partial<Record<Role,Opinion>>;summary:Opinion|null;calls:number;partial:boolean}
export {goals} from "./workflowMath"
function opinionText(x:Opinion){
  return [x.text,"反证与分歧　"+x.counter,"复核任务　"+x.next,"引用　"+x.refs.join("、")]
}
export function exportReview(r?:Review){
  if(!r)return []
  return ["投研总监 · "+r.focus+" · "+r.planner,"模型调用尝试 "+r.calls+" 次",...r.checks,
    ...Object.entries(r.debate??{}).flatMap(([k,o])=>[k,...opinionText(o)]),
    ...(r.summary?opinionText(r.summary):["未生成模型汇总"]),
    ...Object.entries(r.tasks).flatMap(([k,t])=>{const role=k as Role,x=r.opinions[role];return [teams[role],t,...(x?opinionText(x):[])]}),
    ...Object.entries(r.evidence).map(([k,v])=>k+" "+v.date+" "+v.name+" "+JSON.stringify(v.value))]
}
function OpinionView({o}:{o:Opinion}){
  return <div className="director-op"><p>{o.text}</p><p><b>反证与分歧</b>{o.counter}</p><p><b>下一步</b>{o.next}</p>
    <small>引用　{o.refs.join(" · ")}</small></div>
}
export function Director({result:r}:{result:Review}){
  return <section className="unit director">
    <header><b>投研总监　/　{r.focus}</b><small>{r.planner} · 调用尝试 {r.calls} 次{r.partial?" · 部分缺失":""}</small></header>
    {r.summary?<><h3>联合研究备忘</h3><OpinionView o={r.summary}/></>:<p>{r.calls?"未获得合格的模型汇总。":"已核对本地证据，模型尚未生成意见。"}</p>}
    <div className="director-tasks">{Object.entries(r.tasks).map(([k,t])=>{
      const role=k as Role,x=r.opinions[role]
      return <div key={k}><b>{teams[role]}</b><p>{t}</p>{x&&<OpinionView o={x}/>}</div>
    })}</div>
    {r.debate&&<div className="director-tasks">{Object.entries(r.debate).map(([k,o])=><div key={k}><b>{k}观点</b><OpinionView o={o}/></div>)}</div>}
    <h3>交叉核对</h3>
    {r.checks.length?r.checks.map((c,i)=><p key={i}>· {c}</p>):<p>暂无可交叉比对的异常提示，不能据此判断结论可靠。</p>}
    <details><summary>证据清单 · {Object.keys(r.evidence).length} 项</summary>
      {Object.entries(r.evidence).map(([id,f])=><details key={id}><summary><b>{id}</b>　{f.date}　{f.name}</summary>
        <pre>{JSON.stringify(f.value,null,2)}</pre></details>)}</details>
    <small>各角色使用同一模型通道。编号校验仅检查引用存在和角色范围。个人组合与公告不参与模型汇总，详见本地分项。</small>
  </section>
}
