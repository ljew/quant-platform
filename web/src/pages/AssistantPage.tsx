import {local46,summary46,type Snapshot} from "./Lens46"
import type {Tools23} from "./tools23"
import {useState} from "react"
import {get,post,newsApi} from "../api/client"
import {localDate} from "../utils/date"
import {current,matches,type Sector} from "./cockpitMath"
import {intent,stress,worsened,type Company} from "./askMath"
import "./ask.css"
type Value=number|null
export type Answer={[local46]?:Snapshot;companySector?:string;comparison?:{day:string;name:string;stock:number;sector:number};sectorReturn?:number|null;day?:string;title:string;detail:string;source:string;heading?:string[];rows?:(string|number)[][];code?:string;topic?:string;links?:{text:string;url:string}[]}
type Screen={day:string;period:string;coverage:number;benchmark:Value;rows:{name:string;n:number;pe:number;change:number}[]}
type Equity=Snapshot&{name:string;industry:string;asOf:string;end:string;pe:{value:Value;rank:Value};pb:{value:Value;rank:Value};perf:{days:number;stock:Value;sector:Value}[];facts:{end:string;published:string}[]}
const prompts=["博瑞医药最近一季度的投资逻辑发生了什么变化？","我的持仓中哪些股票基本面走弱？","哪些行业估值低、盈利改善？","医药行业下跌 15%，组合损失多少？","今天有哪些持仓公告？","行业轮动排名前五是谁？"]
const fmt=(x:Value|undefined,s="",k=1)=>x==null?"—":(x*k).toFixed(2)+s
const pct=(x:Value|undefined)=>fmt(x,"%",100)
const labels=["营收增速","净利增速","ROE"]
const money=(n:number)=>n.toLocaleString("zh-CN",{maximumFractionDigits:2})
const source="基本面历史快照 · 最新报告期与上年同期比较，变动单位为百分点。报告期不等于公告日。"
export async function research(q:string,mode:string=intent(q),sector?:string,shock?:string,tools?:Tools23,period=20,historyDay?:string):Promise<Answer>{
  const query=tools?.query??get
  const s=current
  const personal=["stress","weak","events"].includes(mode)
  if(personal&&!s)throw Error("请先在个人组合页导入持仓，点击「带摘要回首页」，然后回到投研助手。")
  const prefix=s?.demo?"示例持仓 · ":""
  if(mode==="stress"&&s){
    const x=stress(q,shock?s.weights.filter(([n])=>n===shock):s.weights,s.total)
    if(!x)throw Error("请指定一个已识别的持仓行业和 0 到 100% 之间的正跌幅，例如银行下跌 10%。已识别行业有 "+(s.weights.map(x=>x[0]).join("、")||"无"))
    return {title:prefix+"模拟损失 ¥"+money(x.money)+"（"+pct(x.impact)+"）",detail:"组合市值 ¥"+money(s.total)+" × "+x.name+"权重 "+pct(x.weight)+" × 跌幅 "+pct(x.loss)+"。假设其他敞口不变，未穿透 "+pct(s.unknown)+" 未施加冲击。",source:"持仓摘要 · 查询日 "+s.query+"。使用导入市值，未计费用、关联冲击及流动性。"}
  }
  if(personal&&!s?.codes.length)throw Error("摘要中没有直接持有的股票。基金和 ETF 底层股票不在本次筛查范围内。")
  if(mode==="events"&&s){
    const day=localDate()
    const feed=await (tools?.feedItems??newsApi.feedItems)({hours:48,limit:200})
    const items=feed.items.filter(r=>r.published_at?.slice(0,10)===day&&matches(r.symbols,s.codes).length&&/公告/.test(r.source_label+r.title))
    return {title:prefix+"今日匹配 "+items.length+" 条公告线索",detail:"按发布日期和股票代码标签筛选，标题或来源含“公告”。没有命中也可能是资讯库未覆盖。",source:day+" · 平台近 48 小时最新 "+feed.items.length+" 条资讯，仅匹配直接持股，重要事项请核实公告原文。",links:items.map(r=>({text:matches(r.symbols,s.codes).join("、")+" · "+r.title,url:/^https?:\/\//i.test(r.url)?r.url:"#news"}))}
  }
  if(mode==="rotation"){
    const b=await query<{asOf:string;rows:Sector[];quality?:{ok:boolean}}>("/rotation?period="+period+(historyDay?"&as_of="+encodeURIComponent(historyDay):""))
    if(historyDay&&b.asOf!==historyDay)throw Error("历史交易日不一致，暂停比较。")
    if(historyDay&&(b.rows.length!==31||b.rows.some(x=>x.rank==null||x.returns[period]==null)))throw Error("历史样本不足 31 个行业，暂停排名。")
    if(!historyDay&&!b.quality?.ok)throw Error("申万日线未通过核验，暂停当前排名。请在今日总览查看数据检查。")
    const target=sector?b.rows.find(r=>r.name===sector&&r.rank!=null):undefined
    if(sector&&!target)throw Error("未找到 "+sector+" 的有效排名，未替换为其他行业。")
    const rows=target?[target,...b.rows.filter(r=>r!==target&&r.rank!=null&&r.rank<=5)]:b.rows.filter(r=>r.rank!=null&&r.rank<=5)
    return {day:b.asOf,sectorReturn:target?.returns[period],title:target?target.name+" · "+period+" 日 "+pct(target.returns[period])+" · 第 "+target.rank+" 名":period+" 日行业涨幅前五",detail:"同名次并列展示。变化为相对五个交易日前的排名升降，正数代表上升。",heading:["行业","排名",period+" 日涨幅","名次变化"],rows:rows.map(r=>[r.name,r.rank??"—",pct(r.returns[period]),r.delta??"—"]),source:"申万一级日线 · "+b.asOf+" · 有效 "+b.rows.filter(r=>r.rank!=null).length+" 个行业"}
  }
  if(mode==="industry"){
    const x=await query<Screen>("/assistant/industries")
    return {title:x.benchmark==null?"行业样本不足，暂不筛选":x.rows.length+" 个行业符合相对低估值及盈利增速改善条件",detail:"取可比公司最多的报告期。每行业至少 5 家正 PE 且有同期利润增速的公司，至少 10 个行业。行业 PE 中位数低于各行业中位数的中位数（"+fmt(x.benchmark)+"），且个股净利增速同比变化的中位数为正。",heading:["行业","公司数","PE TTM","改善 (百分点)"],rows:x.rows.map(r=>[r.name,r.n,fmt(r.pe),fmt(r.change)]),source:"估值 "+(x.day||"缺失")+" · 报告期 "+(x.period||"缺失")+" · 有效行业 "+x.coverage+" / 31。排除亏损样本可能导致偏差。"}
  }
  if(mode==="unknown")throw Error("暂不支持该问题。可询问下方六类研究问题，暂不提供价格预测或交易指令。")
  const all=await query<Company[]>("/assistant/coverage")
  if(mode==="weak"&&s){
    const list=s.codes.map(c=>({code:c,r:all.find(x=>x.code===c)})).map(x=>({...x,flag:worsened(x.r?.pair??null)}))
    const flagged=list.filter(x=>x.flag)
    return {title:prefix+flagged.length+" 只股票需复核 · "+list.filter(x=>x.flag==null).length+" 只数据不足",detail:"营收增速、净利润增速和 ROE 中至少两项较去年同期下降时标记。仅检查直接持股。",heading:["股票","报告期",...labels,"状态"],rows:list.map(({r,flag,code})=>[r?.name||code,r?.pair?.end||"—",...labels.map((_,i)=>fmt(r?.pair?.diff[i])),flag==null?"不足":flag?"复核":"未触发"]),source}
  }
  const found=all.filter(x=>q.includes(x.code)||(x.name.length>=2&&q.includes(x.name)))
  if(found.length!==1)throw Error("请使用一只股票的六位代码或本地库中的完整名称。")
  const r=found[0],p=r.pair,d=await query<Equity>("/equity/"+r.code+"?lens=true"),m=d.perf.find(v=>v.days===period)
  const topic=/估值/.test(q)?"估值":/趋势/.test(q)?"趋势":/盈利|利润|财报/.test(q)?"盈利":"综合"
  const companySector=d.industry&&d.industry!=="其他"?d.industry:undefined
  const comparison=companySector&&d.asOf&&m?.days===period&&m.stock!=null&&m.sector!=null?
    {day:d.asOf,name:d.name,stock:m.stock,sector:m.sector}:undefined
  return {[local46]:d,companySector,comparison,title:d.name+" · "+r.code+"　"+(d.industry||"未映射行业"),code:r.code,topic,
    detail:"PE "+fmt(d.pe.value)+"（分位 "+pct(d.pe.rank)+"），PB "+fmt(d.pb.value)+"（分位 "+pct(d.pb.rank)+"）。"+period+" 日涨跌 "+pct(m?.stock)+"，行业 "+pct(m?.sector)+"。"+(p?.previous?"可比报告期 "+p.end+" 与 "+p.previous+"。":"缺少同报告期对照。")+"最近原始财报 "+(d.facts[0]?.end||"缺失")+"，公告 "+(d.facts[0]?.published||"缺失")+"。若仅有年度快照，不能据此判断最新单季变化。"+summary46(d,period),
    heading:["指标",p?.end||"本期","较上年同期 (百分点)"],rows:labels.map((k,i)=>[k,fmt(p?.values[i],"%"),fmt(p?.diff[i])]),source:"行情 "+(d.asOf||"缺失")+" · 估值 "+(d.end||"缺失")+" · "+source}
}
export default function AssistantPage(){
  const [q,edit]=useState(""),[busy,wait]=useState(false),[err,fail]=useState("")
  const [answer,set]=useState<Answer>(),[asked,show]=useState(""),[ai,write]=useState("")
  async function ask(v:string){
    if(!v.trim()||busy)return
    edit(v);show(v);wait(true);fail("");set(undefined);write("")
    try{set(await research(v.trim()))}catch(e){fail(e instanceof Error?e.message:"读取失败")}finally{wait(false)}
  }
  async function explain(){
    if(!answer?.code||!confirm("向平台配置的模型发送 "+answer.code+" 公开指标及主题「"+answer.topic+"」，可能计费。不含原问题、笔记和持仓。是否继续？"))return
    wait(true);fail("")
    try{write((await post<{text:string}>("/equity/"+answer.code+"/report?topic="+answer.topic,{})).text)}
    catch(e){fail(e instanceof Error?e.message:"模型不可用")}finally{wait(false)}
  }
  function download(){
    if(!answer)return
    const parts=[asked,answer.title,answer.detail,answer.heading?.join(" | "),...answer.rows?.map(r=>r.join(" | "))??[],...answer.links?.map(x=>x.text+" "+x.url)??[],answer.source,ai]
    const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([parts.filter(Boolean).join("\n\n")],{type:"text/plain"}));a.download="投研问答-"+localDate()+".txt";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
  }
  const a=answer
  return <div className="ask">
    <header><h2>投研助手</h2><a href="#personal">{current?(current.demo?"示例":"个人")+"摘要 · 查询 "+current.query:"导入个人组合 →"}</a></header>
    <section><form onSubmit={e=>{e.preventDefault();ask(q)}}><input value={q} aria-label="研究问题" onChange={e=>edit(e.target.value)} maxLength={200} placeholder="输入股票名称或代码，或选择下方问题"/><button disabled={busy||!q.trim()}>{busy?"处理中…":"查询"}</button></form>
    <small>六类问题采用本地规则查询。仅在确认后调用模型解读个股。问题和回答不自动保存。</small></section>
    {err&&<section role="alert">{err}</section>}
    {a&&<section><header><small>{asked}</small><button onClick={download}>导出回答</button></header>
      <h2>{a.title}</h2><p>{a.detail}</p>
      {!!a.rows?.length&&<div className="ask-list"><table><thead><tr>{a.heading?.map(h=><th key={h}>{h}</th>)}</tr></thead><tbody>{a.rows.map((r,i)=><tr key={i}>{r.map((x,j)=><td key={j}>{x}</td>)}</tr>)}</tbody></table></div>}
      {a.links?.map((x,i)=><p key={i}><a href={x.url} target="_blank" rel="noreferrer">{x.text}</a></p>)}
      <small>{a.source}</small>
      {a.code&&<header><a href={"#equity/0/"+a.code}>查看个股底稿 →</a><button disabled={busy} onClick={explain}>AI 解读 · {a.topic}</button></header>}
      {ai&&<article><b>模型草稿 · 需核实</b><p>{ai}</p></article>}</section>}
    <h3>常用研究问题</h3><div className="ask-ex">{prompts.map((p,i)=><button key={p} disabled={busy} onClick={()=>ask(p)}><b>{["个股研究","基本面复核","行业筛选","压力测试","公告线索","行业轮动"][i]}</b>{p}</button>)}</div>
  </div>
}
