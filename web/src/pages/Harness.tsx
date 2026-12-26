import {useEffect,useRef,useState} from "react"
import {agentPortalApi,type AgentPortalStatus} from "../api/client"
import type {Run} from "./Studio"

const presets={
  factor:["因子研究员","用 Quant 的 get_valuation 或 list_factors 与 TSP 的 get_market_overview、get_regime_state 复核估值和市场环境。"],
  news:["资讯研究员","用 Quant 的 get_latest_digest、search_articles 与 TSP 的 get_market_overview 查找相关公开资讯和相反证据。"],
  "data-eng":["数据工程师","用 Quant 的 get_table_freshness 和 TSP 的 list_ext_tables 核实数据覆盖和截止日。"]
}
type Role=keyof typeof presets
export default function Harness({run}:{run:Run}){
  const initial=run.pieces.some(p=>p.role==="events")?"news":run.review?.partial?"data-eng":"factor"
  const [role,pick]=useState<Role>(initial)
  const [st,probe]=useState<AgentPortalStatus>(),[error,fail]=useState(false)
  const [opened,display]=useState(false),[ready,connect]=useState(false)
  const [state,set]=useState(""),[pending,wait]=useState(false)
  const frame=useRef<HTMLIFrameElement>(null),request=useRef("")
  const code=run.pieces.find(p=>p.answer?.code)?.answer?.code
  const dates=[...new Set(Object.values(run.review?.evidence||{}).map(f=>f.date).filter(d=>/^\d{4}-\d{2}-\d{2}$/.test(d)))].sort().reverse().slice(0,4)
  const draft="【Quant 只读复核】"+(code?"股票 "+code:"A 股市场")+" · "+run.goal+"。"+presets[role][1]+
    (dates.length?"已有报告或行情日期 "+dates.join("、")+"。":"")+"注明来源、数据日期、分歧与缺口。不执行交易、写入、任务调度或对外发信。"
  async function check(){
    fail(false);probe(undefined)
    try{probe(await agentPortalApi.status())}catch{fail(true)}
  }
  useEffect(()=>{void check()},[])
  useEffect(()=>{
    if(!opened)return
    const origin=window.location.origin
    function send(){frame.current?.contentWindow?.postMessage({type:"quant-dsh-v11",action:"probe"},origin)}
    function receive(ev:MessageEvent){
      if(ev.origin!==origin||ev.source!==frame.current?.contentWindow||ev.data?.type!=="quant-dsh-v11")return
      const {state,id}=ev.data
      if(state==="ready"){connect(true);clearInterval(timer);return}
      if(!request.current||id!==request.current)return
      request.current="";wait(false)
      set(state==="accepted"?"已请求预填，请在 DSH 核对角色和内容后手动发送。":state==="busy"?"DSH 已有未发送草稿，请先处理。":"角色切换失败，未自动发送。")
    }
    const timer=setInterval(send,900)
    window.addEventListener("message",receive)
    const timeout=setTimeout(()=>clearInterval(timer),20000)
    return ()=>{clearInterval(timer);clearTimeout(timeout);window.removeEventListener("message",receive)}
  },[opened])
  function transfer(){
    const id=crypto.randomUUID()
    request.current=id;wait(true);set("等待插件响应…")
    frame.current?.contentWindow?.postMessage({type:"quant-dsh-v11",action:"draft",role,prompt:draft,id},window.location.origin)
    setTimeout(()=>{if(request.current===id){request.current="";wait(false);set("未收到回执，请核对 DSH 输入框。")}},8000)
  }
  return <section className="unit harness">
    <header><b>DeepSeek Harness · 二次复核</b><small>{error?"状态探测失败":!st?"探测中…":!st.alive?"DSH 离线":ready?"插件已连接":"服务可达 · 插件待确认"}</small></header>
    <div className="st-roles">{(Object.keys(presets) as Role[]).map(r=><button disabled={pending} key={r} aria-pressed={r===role} onClick={()=>{pick(r);set("")}}>{presets[r][0]}</button>)}</div>
    <p>{draft}</p>
    <small>只预填以上草稿，未传入个人记录或原问题。工具是否在线以 DSH 实际返回为准。DSH 会话由其自身保存。</small>
    <footer>
      <button disabled={pending} onClick={()=>{display(false);connect(false);set("");void check()}}>重新检测</button>
      <button onClick={async()=>{try{await navigator.clipboard.writeText(draft);set("已复制")}catch{set("请手动复制上方草稿")}}}>复制草稿</button>
      {st?.alive&&!opened&&<button className="st-primary" onClick={()=>display(true)}>连接 DSH</button>}
      {opened&&<button className="st-primary" disabled={!ready||pending} onClick={transfer}>预填到 DSH</button>}
    </footer>
    {state&&<p role="status">{state}</p>}
    {opened&&<><small>若插件未连接，请检查独立 quant 配置中的 @quant/quant-ui 版本，可手动粘贴草稿。</small>
      <iframe ref={frame} title="DSH 复核窗口" src="/agent/" onLoad={()=>frame.current?.contentWindow?.postMessage({type:"quant-dsh-v11",action:"probe"},window.location.origin)}/></>}
  </section>
}
