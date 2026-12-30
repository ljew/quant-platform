import {useEffect,useRef,useState} from "react"
import {get,agentPortalApi} from "../api/client"
import {teams,modelRoles,type Role} from "./dispatch"
import template from "./catalog30.json"
import "./registry30.css"

const key="quant.desk.roles30"
const all=Object.keys(teams) as Role[]
export function readOff():Role[]{
  try{
    const saved=JSON.parse(localStorage.getItem(key)??"[]")
    return all.filter(k=>Array.isArray(saved)&&saved.includes(k))
  }catch{return []}
}
type State={state:string;time?:string;items?:typeof template}
const names:Record<string,string>={
 "mcp-quant":"Quant · 量化平台","mcp-tsp":"TSP · 市场研究","mcp-horizon":"Horizon · 新闻雷达",
 "preset-strategy-researcher":"策略研究员","preset-risk":"风控","preset-data-eng":"数据工程师","preset-news":"资讯研究员","preset-ops":"运维","preset-factor":"因子研究员","preset-portfolio":"组合经理","preset-trader":"交易员","preset-standard":"通用助手"
}
const why:Record<string,string>={missing:"未找到独立 DSH 配置",invalid:"配置或快照解析失败",parser:"请使用已安装 PyYAML 的 Python 扫描",unscanned:"尚未扫描本机配置",error:"未取得配置快照，请确认后端已升级"}
const scan="cd /Users/happyljew/quant-platform && python3 agent/registry30.py"
export default function Registry30({off,update,busy}:{off:Role[];update:(x:Role[])=>void;busy:boolean}){
  const ref=useRef<HTMLDialogElement>(null)
  const [state,set]=useState<State>(),[dsh,status]=useState(""),[err,warn]=useState("")
  function refresh(){
    set(undefined);status("检测中")
    get<State>("/portal/inventory30").then(set).catch(()=>set({state:"error"}))
    agentPortalApi.status().then(x=>status(x.alive?"可连接":"无法连接")).catch(()=>status("未核实"))
  }
  useEffect(()=>{
    function sync(){update(readOff())}
    window.addEventListener("storage",sync)
    return ()=>window.removeEventListener("storage",sync)
  },[update])
  const rows=state?.items??template
  const local=state?.state==="profile"&&!!state.items
  function count(kind:string){
    const items=rows.filter(x=>x.kind===kind)
    return items.filter(x=>x.on).length+"/"+items.length
  }
  function save(next:Role[]){
    try{localStorage.setItem(key,JSON.stringify(next));update(next);warn("")}
    catch{warn("浏览器未允许保存，设置未改变。")}
  }
  return <>
    <button className="reg30-open" onClick={()=>{ref.current?.showModal();ref.current?.scrollTo(0,0);refresh()}}>MCP 与智能体</button>
    <dialog ref={ref} className="reg30" aria-label="MCP 与智能体">
      <div className="r30-top"><b>MCP 与智能体</b><button onClick={refresh}>刷新</button><button onClick={()=>ref.current?.close()}>关闭</button></div>
      <div className="r30-counts"><b>内置角色 {all.length-off.length}/{all.length}</b><b>MCP {state?count("mcp"):"…"}</b><b>DSH 角色 {state?count("agent"):"…"}</b>
        <small>{!state?"正在读取":local?"DSH 配置启用数 · 非在线数":"DSH 仅显示模板"}</small></div>
      <section>
        <h3>AI 投研 · 已启用 {all.length-off.length}/{all.length}</h3>
        <p>只影响此浏览器的 AI 投研新任务。关闭后，涉及该角色的任务会提示你先开启。不会修改 DSH、定时任务或历史记录。</p>
        <div className="r30-grid">{all.map(k=><label key={k}><input type="checkbox" checked={!off.includes(k)} disabled={busy} onChange={()=>save(off.includes(k)?off.filter(x=>x!==k):[...off,k])}/>{teams[k]}<small>{modelRoles.includes(k)?"可复核":"本地"}</small></label>)}</div>
        {off.length>0&&<button disabled={busy} onClick={()=>save([])}>恢复全部启用</button>}
        {err&&<p role="alert">{err}</p>}
      </section>
      <section>
        <h3>DSH · {dsh}</h3>
        <p>{!state?"正在读取…":local?"本机配置快照 · "+state.time?.slice(0,19).replace("T"," ")+" 北京时间":(why[state.state]||"未核实")+"，下方仅为项目模板。"} 连接状态仅代表 DSH 入口，单项是否已加载需在工作台核对。</p>
        {state&&<div className="r30-grid">{["mcp","agent"].map(kind=><div key={kind}>
          <b>{kind==="mcp"?"MCP 服务":"DSH 角色"} · {local?"配置启用":"模板"} {count(kind)}</b>
          {rows.filter(x=>x.kind===kind).map(x=><div className="r30-row" key={x.id}><span>{names[x.id]||x.id}<small>{x.id}</small></span><small>{!x.on?"已禁用":local?"配置启用":"预设"}</small></div>)}
        </div>)}</div>}
        <details><summary>如何修改 DSH 配置或重新扫描？</summary>
          <p>在 Mac 终端运行下方命令，再点上方“刷新”。页面刷新只读取最近一次快照。</p><pre>{scan}</pre>
          <p>修改前备份项目和本机 DSH 配置。打开项目中的 <code>agent/dsh-profile/cordis.patch.yml</code>，搜索上方对应 ID。在该项与 name 或 config 同级设置 <code>disabled: true</code> 停用，移除该字段恢复。修改专业角色的工具许可时，检查该角色的 tool-guard → allow。勿修改凭据或直接编辑自动生成的运行文件。</p>
          <p>确认没有运行中任务且 3081 端口仅供独立 DSH 使用后，在项目目录同步配置并重启独立 DSH。同步脚本会重新生成配置并可能同步模型凭据。重新打开会话核对工具。</p>
          <pre>{"python3 agent/install_dsh_profile.py &&\nbash scripts/dsh-web.sh stop &&\nbash scripts/dsh-web.sh start"}</pre>
        </details>
        <a href="#agent" onClick={()=>ref.current?.close()}>打开 DSH 工作台 ↗</a>
      </section>
    </dialog>
  </>
}
