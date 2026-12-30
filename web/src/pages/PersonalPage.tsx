import {ask31} from "./bridge31"
import {publish} from "./cockpitMath";
import Diagnosis from "./Diagnosis";
import {useEffect,useState} from "react";
import Papa from "papaparse";
import readXlsxFile from "read-excel-file";
import {api,post,type HotBrief} from "../api/client";
import {localDate} from "../utils/date";
import {analyse,parsePositions,type Position,type Reference} from "./portfolioMath";
import "./personal.css";

const columns=["代码","类型","名称","市值","成本金额","行业"];
const example=[
 ["688166","股票","博瑞医药",180000,170000,"医药生物"],
 ["600036","股票","招商银行",220000,230000,"银行"],
 ["510300","ETF","沪深300ETF",300000,290000,""],
 ["000001","基金","示例基金",100000,null,""],
 ["","现金","现金",200000,null,""]
];
const cash=(n:number|null)=>n==null?"—":n.toLocaleString("zh-CN",{maximumFractionDigits:2});
const pct=(n:number|null)=>n==null?"—":(100*n).toFixed(2)+"%";
const num=(n:number|null)=>n==null?"—":n.toFixed(2);
const iso=(x?:string|null)=>x?.replace(/^(\d{4})(\d\d)(\d\d)$/,"$1-$2-$3")||"—";
function csv(name:string,rows:unknown[][]){
 const blob=new Blob(["\uFEFF"+Papa.unparse(rows,{escapeFormulae:true})],{type:"text/csv;charset=utf-8"});
 const link=document.createElement("a");link.href=URL.createObjectURL(blob);link.download=name+".csv";link.click();
 setTimeout(()=>URL.revokeObjectURL(link.href),1000);
}

export default function PersonalPage(){
 const [pos,set]=useState<Position[]>([]),[pending,stage]=useState<Position[]>([]);
 const [day,date]=useState(localDate()),[demo,mark]=useState(false);
 const [ref,data]=useState<Reference>(),[err,error]=useState(""),[loading,busy]=useState(false);
 const [brief,news]=useState<HotBrief>();
 const [fall,shock]=useState(10),[target,loss]=useState(5),[industry,focus]=useState("全部非现金");
 const [version,refresh]=useState(0);
 async function load(file:File){
   stage([]);error("");
   try{
    if(file.size>2*1024*1024)throw Error("文件不能超过 2 MB");
    let lines:unknown[][];
    if(/\.xlsx$/i.test(file.name))lines=await readXlsxFile(file);
    else if(/\.csv$/i.test(file.name)){
     const result=Papa.parse<string[]>(await file.text(),{skipEmptyLines:true,delimiter:","});
     if(result.errors.length)throw Error("CSV 格式异常，请检查引号与分隔符");
     lines=result.data;
    } else throw Error("仅支持 XLSX 或 UTF-8 CSV");
    stage(parsePositions(lines));
   }catch(e){error(e instanceof Error?e.message:"读取失败")}
 }
 function usePositions(p:Position[],sample=false){
   publish()
   mark(sample);stage([]);set(p);data(undefined);focus("全部非现金");error("");news(undefined)
 }
 useEffect(()=>{
   if(!pos.length||!day){busy(false);data(undefined);return;}
   let active=true;
   busy(true);focus("全部非现金");data(undefined);error("");
   const assets=pos.filter(p=>p.kind!=="现金").map(({kind,code})=>({kind,code}));
   post<Reference>("/personal/reference",{day,assets}).then(x=>{if(active)data(x)})
    .catch(()=>{if(active)error("行情接口不可用，请检查后端版本与数据库。仍可查看导入金额。")})
    .finally(()=>{if(active)busy(false)});
   api.hotBriefToday().then(x=>{if(active)news(x)}).catch(()=>{if(active)news(undefined)});
   return ()=>{active=false}
 },[pos,day,version]);
 const a=analyse(pos,ref);
 const groups=a.sectors.filter(([n])=>!["现金","未穿透"].includes(n));
 function share(toAI:boolean){
   if(!ref)return
   publish({asOf:iso(ref.days[a.ids[a.ids.length-1]]),query:day,demo,beta:a.mb,unknown:a.unknown,total:a.total,weights:groups,codes:pos.filter(p=>p.kind==="股票").map(p=>p.code)})
   if(toAI)ask31("personal",{page:"personal",label:(demo?"示例组合":"个人组合")+" · "+day+" · 本地核对",prompt:"检查我的持仓基本面是否走弱"})
   else location.hash="desk"
 }
 const exposure=industry==="全部非现金"?1-a.cash:groups.find(([n])=>n===industry)?.[1]??0;
 const reverse=a.shocks.every(x=>x!=null&&x*target<=100);
 const hits=(brief?.items??[]).filter(x=>(x.tickers??[]).some(t=>pos.some(p=>p.kind==="股票"&&((t.match(/(?<!\d)\d{6}(?!\d)/g)??([] as string[])).includes(p.code)||p.name===t))));
 const top=a.rows.find(p=>p.kind!=="现金");
 return <div className="personal">
  <div className="pc-line"><h2>个人组合 <small>持仓快照 · 人民币</small></h2><a href="#desk">投研总览</a></div>
  <section>
   <div className="pc-line"><div><b>导入持仓</b><p>文件在浏览器解析。确认后仅向平台发送证券代码、类型和查询日期。离开页面清空明细。主动带回的总市值、行业权重、风险指标和股票代码仅留在本标签页内存，刷新即清除。</p></div>
   <div className="pc-actions">
    <button onClick={()=>csv("持仓模板",[columns,...example])}>下载示例模板</button>
    <button onClick={()=>usePositions(parsePositions([columns,...example]),true)}>查看示例</button>
    <label className="pc-import">选择 CSV / Excel<input hidden type="file" accept=".xlsx,.csv" onChange={e=>{const f=e.target.files?.[0];e.target.value="";if(f)load(f)}}/></label>
   </div></div>
   {err&&<p role="alert">{err}</p>}
   {pending.length>0&&<><h3>待确认 · {pending.length} 项 · ¥{cash(pending.reduce((s,p)=>s+p.value,0))}</h3>
    <div className="pc-scroll"><table><thead><tr>{columns.map(c=><th key={c}>{c}</th>)}</tr></thead><tbody>
    {pending.map(p=><tr key={p.kind+p.code}><td>{p.code}</td><td>{p.kind}</td><td>{p.name}</td><td>{cash(p.value)}</td><td>{cash(p.cost)}</td><td>{p.industry}</td></tr>)}</tbody></table></div>
    <button onClick={()=>usePositions(pending)}>确认并分析</button> <button onClick={()=>stage([])}>取消</button></>}
   {!pos.length&&!pending.length&&<p>必填列为代码、类型和市值。支持股票、ETF、基金和现金，现金代码留空。成本金额填持仓总成本。模板含示例行，请全部替换。</p>}
  </section>
  {!!pos.length&&<>
   <div className="pc-line"><b>{demo?"示例持仓 · 金额虚构":"已导入持仓"} · {pos.length} 项</b>
    <div className="pc-actions">行情截至 <input aria-label="行情截至" type="date" max={localDate()} value={day} onChange={e=>{if(e.target.value&&e.target.value<=localDate()){date(e.target.value);focus("全部非现金")}}}/>
     {ref&&<><button onClick={()=>share(false)}>带摘要回首页</button><button onClick={()=>share(true)}>带摘要问 AI</button></>}
     <button onClick={()=>refresh(version+1)}>重新读取</button><button onClick={()=>usePositions([])}>清空持仓</button></div></div>
   <div className="pc-grid">{[["总市值",cash(a.total)],["持仓浮盈亏",cash(a.pnl)],["非现金占比",pct(1-a.cash)],["沪深300 Beta",num(a.mb)],["年化波动",pct(a.vol)]].map(([k,v])=><section key={k}><small>{k}</small><strong>{v}</strong></section>)}</div>
   <small>{loading?"读取中…":(ref?.warnings??[]).join(" ")} 行情共同样本 {a.ids.length} 日 · {iso(ref?.days[a.ids[0]])} 至 {iso(ref?.days[a.ids[a.ids.length-1]])}。不足 60 日不计算组合统计。金额来自文件，切换日期不会重估市值。</small>
   {ref&&pos.some(p=>p.kind!=="现金")&&<Diagnosis key={day+"-"+version} positions={pos} reference={ref} day={day}/>}
   <div className="pc-pair"><section><div className="pc-line"><h3>行业敞口估算</h3><small>未穿透 {pct(a.unknown)}</small></div>
   {a.sectors.map(([n,w])=><div key={n} className="pc-bar"><span>{n}</span><div><i style={{width:pct(w)}}/></div><b>{pct(w)}</b></div>)}
   <small>股票优先采用导入的申万一级行业。基金与 ETF 按研究库最近报告期行业比例估算，可能包含推算持仓，不代表实时资产配置。</small></section>
   <section><h3>风险复核</h3>
   {top&&<p>最大非现金持仓为 <b>{top.name}</b>，占 {pct(top.w)}。</p>}
   {groups[0]&&<p>已识别行业中，{groups[0][0]}占比最高，为 {pct(groups[0][1])}。</p>}
   {a.unknown>0&&<p>有 ¥{cash(a.total*a.unknown)} 未识别，单行业压力结果可能低估损失。</p>}
   <h3>AI 热点关联 <small>{brief?.date}</small></h3>
   {hits.length?hits.slice(0,4).map((x,i)=><p key={i}><a href={/^https?:\/\//i.test(x.source_url||"")?x.source_url:"#today"} target="_blank" rel="noreferrer">{x.theme}</a> · {x.why}</p>):<p>{brief?.items?.length?"未匹配到直接股票持仓。":"暂无可用的 AI 热点简报。"}</p>}
   <small>浏览器内匹配已有简报中的股票代码或全名，不向模型传送持仓。</small>
   </section></div>
   <section><div className="pc-line"><h3>盈亏与风险贡献</h3><button onClick={()=>csv("组合分析-"+day,[["名称","代码","权重","浮盈亏","市场Beta","行业Beta","风险贡献"],...a.rows.map((p,i)=>[p.name,p.code,p.w,p.cost==null?null:p.value-p.cost,p.mkt,p.sector,a.risk[i]])])}>导出分析</button></div>
   <div className="pc-scroll"><table><thead><tr>{["证券","类型","市值","权重","浮盈亏","主要行业","报告期","市场 β","行业 β","风险贡献","有效日"].map(t=><th key={t}>{t}</th>)}</tr></thead>
    <tbody>{a.rows.map((p,i)=><tr key={p.kind+p.code}><td>{p.kind==="股票"?<a target="_blank" rel="noopener" href={"#equity/0/"+p.code}>{p.name}</a>:p.name}<br/><small>{p.code}</small></td><td>{p.kind}</td><td>{cash(p.value)}</td><td>{pct(p.w)}</td><td>{cash(p.cost==null?null:p.value-p.cost)}</td><td>{p.industry}{p.manual?" · 导入":""}</td><td>{iso(p.period)}</td><td>{num(p.mkt)}</td><td>{num(p.sector)}</td><td>{pct(a.risk[i])}</td><td title={p.source}>{p.ret.filter(x=>x!=null).length}</td></tr>)}</tbody></table></div>
    <small>个券 β 使用各自可用的配对样本，行业 β 对应主要行业。风险贡献为当前权重下的组合方差占比，可为负。成本缺失时不推算总浮盈亏。</small>
   </section>
   <div className="pc-pair"><section><h3>正向压力测试</h3>
    <select aria-label="冲击范围" value={industry} onChange={e=>focus(e.target.value)}>{["全部非现金",...groups.map(g=>g[0])].map(n=><option key={n}>{n}</option>)}</select>
    <p>假设下跌 {fall}% · 覆盖 {pct(exposure)}</p><input aria-label="假设跌幅" type="range" min={0} max={50} value={fall} onChange={e=>shock(+e.target.value)}/>
    <strong>{pct(-exposure*fall/100)}</strong>模拟损失 ¥{cash(a.total*exposure*fall/100)}
    <p>选中范围同步下跌，其他敞口不变。</p></section>
   <section><h3>反向压力测试</h3><p>目标组合损失 {target}% · ¥{cash(a.total*target/100)}</p>
    <input aria-label="目标损失" type="range" min={1} max={30} value={target} onChange={e=>loss(+e.target.value)}/>
    {reverse?<>{a.rows.map((p,i)=><div className="pc-line" key={p.kind+p.code}><span>{p.name}</span><b>{pct(-a.shocks[i]!*target/100)}</b></div>)}</>:<p>共同样本不足、组合波动为零或冲击超出可行范围。</p>}
    <small>按历史协方差给出一组满足损失目标的线性冲击，不代表发生概率或最坏损失。</small></section></div>
  </>}
 </div>
}
