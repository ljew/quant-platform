import {useState} from "react"
import {current} from "./cockpitMath"
import {teams,type Role} from "./dispatch"
import {check,presets,sources,layouts,goals,need,order,validPlan,type Flow,type Plan} from "./workflowMath"
import "./workflow.css"

const names=Object.keys(presets)
const storage=(name:string)=>"quant.workflow17."+name
function read(name:string){
  const data=localStorage.getItem(storage(name))
  if(!data)return presets[name]
  const p=JSON.parse(data)
  if(!validPlan(p))throw Error()
  return p as Plan
}
export default function Workflow({launch,industries}:{launch:(f:Flow)=>void;industries:string[]}){
  const [open,show]=useState(false),[name,pick]=useState(names[0]),[p,set]=useState(presets[names[0]])
  const [code,type]=useState(""),[sector,focus]=useState(""),[shock,hit]=useState(""),[drop,loss]=useState("10"),[info,tell]=useState("")
  const patch=(change:Partial<Plan>)=>{set({...p,...change});tell("")}
  const has=(s:Role)=>p.steps.includes(s)
  const personal=!!current&&!current.demo
  const groups=personal?current!.weights.map(x=>x[0]):[]
  const stock=has("stock")||has("valuation")
  const plan:Flow={...p,name,code:stock?code.trim():"",sector:has("rotation")&&industries.includes(sector)?sector:"",shock:has("stress")?shock:"",drop:Number(drop)}
  const error=check(plan,personal,groups)
  function load(n:string){
    pick(n);tell("")
    try{set(read(n))}catch{set(presets[n]);tell("无法读取已保存设置，使用默认配置。")}
  }
  function save(){
    if(!validPlan(p))return tell("请核对步骤和调用上限。")
    try{localStorage.setItem(storage(name),JSON.stringify(p));tell("已保存配置，股票和持仓参数不保存。")}catch{tell("浏览器拒绝保存，当前仍可运行。")}
  }
  return <section className="flow17">
    <button className="f17-open" aria-expanded={open} onClick={()=>{if(!open)load(name);show(!open)}}><b>投研工作流中心</b><span>5 套流程　·　按需运行　{open?"收起 ↑":"展开 ↓"}</span></button>
    {open&&<div className="f17-body">
      <div className="f17-tabs">{names.map(n=><button key={n} aria-pressed={n===name} onClick={()=>load(n)}>{n}</button>)}</div>
      <div className="f17-grid"><div>
        <header><b>研究员与数据源</b><small>选择模块添加或移除</small></header>
        <div className="f17-lines">{(Object.keys(teams) as Role[]).map(r=><button key={r} aria-pressed={has(r)} onClick={()=>patch({steps:has(r)?p.steps.filter(x=>x!==r):[...p.steps,r]})}>{has(r)?"✓ ":"＋ "}{teams[r]}</button>)}</div>
        <div className="f17-list">{p.steps.map((r,i)=><div key={r}><span>{String(i+1).padStart(2,"0")}</span><b>{teams[r]}</b><small>{sources[r]}</small>
          <button aria-label={"上移"+teams[r]} disabled={i===0} onClick={()=>patch({steps:order(p.steps,i,-1)})}>↑</button>
          <button aria-label={"下移"+teams[r]} disabled={i===p.steps.length-1} onClick={()=>patch({steps:order(p.steps,i,1)})}>↓</button></div>)}</div>
        <small>顺序执行时逐步查询，单项失败后继续。公司与估值共用一次查询。</small>
      </div><div>
        <header><b>流程设置</b><button onClick={()=>{set(presets[name]);tell("已载入默认值，保存后生效。")}}>载入默认</button></header>
        {stock&&<label>股票代码<input placeholder="六位代码" value={code} maxLength={6} onChange={e=>type(e.target.value)}/></label>}
        {has("rotation")&&<label>重点行业<select value={plan.sector} onChange={e=>focus(e.target.value)}><option value="">全部行业</option>{industries.map(n=><option key={n}>{n}</option>)}</select></label>}
        {has("stress")&&<><label>持仓行业<select value={shock} onChange={e=>hit(e.target.value)}><option value="">请选择</option>{groups.map(n=><option key={n}>{n}</option>)}</select></label>
        <label>模拟跌幅 %<input type="number" min="0" max="100" value={drop} onChange={e=>loss(e.target.value)}/></label></>}
        {has("market")&&<label>行情范围<select value={p.index} onChange={e=>patch({index:e.target.value})}><option>四大指数</option><option>沪深300</option></select></label>}
        {has("wire")&&<label>资讯窗口<select value={p.hours} onChange={e=>patch({hours:+e.target.value})}>{[12,24,48].map(h=><option value={h} key={h}>近 {h} 小时</option>)}</select></label>}
        <label>本地执行<select value={p.serial?"序":"并"} onChange={e=>patch({serial:e.target.value==="序"})}><option value="序">按顺序</option><option value="并">并行查询</option></select></label>
        <label>报告模板<select value={p.layout} onChange={e=>patch({layout:e.target.value})}>{layouts.map(l=><option key={l}>{l}</option>)}</select></label>
        <label>研究重点<select value={p.goal} onChange={e=>patch({goal:e.target.value})}>{goals.map(g=><option key={g}>{g}</option>)}</select></label>
        <label>单轮调用上限<input type="number" min="0" max="12" value={Number.isNaN(p.budget)?"":p.budget} onChange={e=>patch({budget:e.target.valueAsNumber})}/></label>
        <small>{!need(p)?"当前步骤仅本地处理。":(p.budget<need(p)?"当前预算不足完整模型复核。":"")+"可选模型复核最多 "+need(p)+" 次，开启重试最多 "+need(p,true)+" 次。"} 0 表示仅本地。</small>
      </div></div>
      <footer><div>{error&&<p role="alert">{error} {error.includes("摘要")&&<a href="#personal">组合管理 ↗</a>}</p>}<small role="status">{info||"保存到当前浏览器。切换流程将重新载入保存的配置。"}</small></div>
      <button onClick={save}>保存配置</button><button disabled={!!error} className="st-primary" onClick={()=>launch(plan)}>运行本地流程 →</button></footer>
    </div>}
  </section>
}
