import Changes47 from "./ResearchChanges47"
import {Health,Trend,type Check,type Line} from "./Health20"
import {recent} from "./deskMath"
import Cockpit from "./Cockpit";
import { useEffect, useState } from "react";
import DeskBrief from "./DeskBrief";
import { api, get, newsApi, signalApi, type PortfolioSnapshot } from "../api/client";
import { localDate } from "../utils/date";
import "./desk.css";

const indices = [["sh000001","上证指数"],["sz399001","深证成指"],["sz399006","创业板指"],["sh000300","沪深300"]];
type Quote = {symbol:string;price:number|null;change_pct:number|null;updated_at:string|null};
type Industry = { rank:number|null;name:string;returns:Record<number,number|null>;above:boolean|null;delta:number|null };
type Rotation = {quality?:Check;asOf:string;rows:Industry[]};
const pct = (x:number|null|undefined) => x==null?"—":(x>0?"+":"")+x.toFixed(2)+"%";
const tone = (v:number|null|undefined)=>v==null||v===0?"":v>0?"qd-up":"qd-down";
const stamp = (s:string|null|undefined)=>s?.replace("T"," ").slice(0,16)||"日期未知";
const formatDate = (s:string)=>s.replace(/^(\d{4})(\d{2})(\d{2})$/, "$1-$2-$3");
function useRead<T>(load:()=>Promise<T>, revision:number) {
  const [state,set]=useState<{data?:T;error?:string}>({});
  useEffect(()=>{
    let live=true;
    set({});
    const timer=setTimeout(()=>{if(live){set({error:"读取超时，请重试"});live=false}},15000);
    load().then(data=>{if(live)set({data})}).catch(e=>{if(live)set({error:String(e.message||"读取失败")})}).finally(()=>clearTimeout(timer));
    return ()=>{live=false;clearTimeout(timer)};
  },[revision]);
  return state;
}

function Journal({day}:{day:string}) {
  const key="quant.desk.note."+day;
  const [date,pick]=useState(day);
  const [text,edit]=useState(()=>{try{return localStorage.getItem(key)||""}catch{return ""}});
  const [msg,status]=useState("仅保存在此浏览器");
  function save(v:string){
    edit(v);
    try{localStorage.setItem("quant.desk.note."+date,v);status("已保存到此浏览器")}
    catch{status("存储不可用，请先导出")}
  }
  function download(){
    const url=URL.createObjectURL(new Blob(["# 投研记录 "+date+"\n\n"+text],{type:"text/markdown"}));
    const a=document.createElement("a");a.href=url;a.download="投研记录-"+date+".md";a.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  return <section><div className="qd-line"><h3>研究记录</h3>
    <input aria-label="记录日期" type="date" value={date} max={day} onChange={e=>{
      const d=e.target.value;if(!d||d>day)return;
      try{edit(localStorage.getItem("quant.desk.note."+d)||"");pick(d);status("仅保存在此浏览器")}catch{status("无法读取记录")}
    }}/></div>
    <textarea aria-label="研究记录" value={text} onChange={e=>save(e.target.value)}
      placeholder="今天的判断依据是什么？什么变化会推翻判断？下次何时复核？"/>
    <div className="qd-line"><small>{msg}</small><button onClick={()=>save(text+(text?"\n\n":"")+"## 观点复盘\n原判断与依据 ➜ \n实际变化 ➜ \n反证与修正 ➜ \n下次复核日期 ➜ ")}>追加复盘模板</button><button disabled={!text.trim()} onClick={download}>导出笔记</button></div>
  </section>;
}

function Risk({p}:{p:PortfolioSnapshot}){
  const {equity,summary}=p;
  const last=equity[equity.length-1];
  const peak=equity.reduce((v,x)=>Math.max(v,x.total),summary.capital);
  const dd=last&&peak>0?(last.total/peak-1)*100:null;
  const exposure=last?.total>0?last.market_value/last.total*100:null;
  const recent=equity.slice(-60).map(r=>r.total),lo=Math.min(...recent),hi=Math.max(...recent);
  return <>
    <small>信号组合模拟 · 截至 {formatDate(p.as_of)}</small>
    <div className="qd-risk"><div><small>累计收益</small><b className={tone(summary.return_pct)}>{pct(summary.return_pct)}</b></div>
      <div><small>当前回撤</small><b>{pct(dd)}</b></div><div><small>历史最大回撤</small><b>{pct(summary.max_drawdown_pct)}</b></div></div>
    {recent.length>1&&<><svg viewBox="0 0 400 85" role="img" aria-label="组合总资产历史走势">
      {[5,42,80].map(y=><path key={y} d={"M0 "+y+"H400"} stroke="var(--border)"/>)}
      <polyline stroke="currentColor" strokeWidth="2.4" fill="none" points={recent.map((v,i)=>[i*400/(recent.length-1),hi===lo?42:80-75*(v-lo)/(hi-lo)].join(",")).join(" ")}/>
    </svg><div className="qd-line"><small>{equity[equity.length-recent.length].date}</small><small>总资产走势 · {last.date}</small></div></>}
    <p>持仓 {summary.n_holdings} 只　·　持仓市值占比 {exposure==null?"—":exposure.toFixed(1)+"%"}</p>
  </>;
}

const panels=["指数行情","市场与组合风险","自选与持仓资讯","AI 投研简报","行业轮动与信号","重点资讯与笔记"]
const layoutKey="quant.desk.panels.v8"
export default function DeskPage(){
  const [editing,configure]=useState(false)
  const [hidden,hide]=useState<number[]>(()=>{
    try{const saved=JSON.parse(localStorage.getItem(layoutKey)||"[2,3,5]")
      return Array.isArray(saved)?saved.filter(x=>Number.isInteger(x)&&x>=0&&x<panels.length):[]
    }catch{return []}
  })
  function layout(next:number[]){
    hide(next)
    try{localStorage.setItem(layoutKey,JSON.stringify(next))}catch{/* session only */}
  }
  const [rev,reload]=useState(0),[period,switchTo]=useState(20);
  const [keyword,type]=useState(()=>{try{return localStorage.getItem("quant.desk.focus")??"创新药 博瑞医药"}catch{return ""}});
  const [only,filter]=useState(false);
  const day=localDate();
  useEffect(()=>{const id=setInterval(()=>reload(x=>x+1),900000);return ()=>clearInterval(id)},[])
  const quotes=useRead(()=>get<Quote[]>("/market/quote?symbols="+indices.map(i=>i[0]).join(",")),rev);
  const trends=useRead(()=>get<Record<string,Line>>("/desk-schedule/index-trend"),rev);
  const fixed=useRead(()=>get<Rotation>("/rotation?period=20"),rev);
  const other=useRead(()=>period===20?Promise.resolve(undefined):get<Rotation>("/rotation?period="+period),rev*1000+period);
  const rotation=period===20?fixed:other;
  const pf=useRead(()=>signalApi.portfolio(),rev);
  const news=useRead(()=>newsApi.feedItems({hours:72,limit:200}),rev);
  const signal=useRead(()=>get<{date:string;symbols:number}[]>("/signal/dates"),rev);
  const digest=useRead(()=>api.briefDigestLatest(day),rev);
  const hot=useRead(()=>api.hotBriefToday(),rev);
  const board=rotation.data;
  const covered=board?.rows.filter(r=>r.above!=null)??[];
  const ranked=(board?.rows??[]).filter(r=>r.returns[period]!=null);
  const up=ranked.filter(r=>Number(r.returns[period])>0).length;
  const width=covered.filter(r=>r.above).length;
  const scale=Math.max(.0001,...ranked.map(r=>Math.abs(Number(r.returns[period]))));
  const match=keyword.split(/[\s,，、]+/).filter(Boolean);
  const items=news.data?.items??[];
  const picks=items.filter(r=>match.some(k=>[r.title,r.summary,r.symbols].join(" ").includes(k)));
  const sig=signal.data?.[0];
  const dates=[board?.asOf,pf.data?.ok?pf.data.as_of:null,sig?.date].filter((x):x is string=>!!x).map(formatDate);
  const incomplete=!fixed.data?.quality?.ok||dates.length<3||ranked.length<31||covered.length<31;
  const line=ranked.length?ranked[0].name+"领跑，"+ranked[ranked.length-1].name+"居末":"等待有效行业行情";
  return <div className={"qd-home "+hidden.map(i=>"v8-off-"+i).join(" ")}>
    <div className="qd-line"><h2>市场看板 <small>{day} · 每 15 分钟刷新</small></h2>
      <div className="qd-line"><a href="#datahealth">{incomplete?"检查数据覆盖":new Set(dates).size>1?"数据日期不一致":"行业、信号与组合日期一致"}</a><button onClick={()=>reload(x=>x+1)}>刷新总览</button><button aria-pressed={editing} onClick={()=>configure(!editing)}>自定义布局</button></div>
    </div>
    <Health refresh={()=>reload(x=>x+1)} q={fixed.data?.quality} rows={fixed.data?.rows} error={fixed.error}/>
    <Changes47 board={fixed.data} tick={rev}/>
    {editing&&<section className="v8-settings">{panels.map((p,i)=><label key={p}>
      <input type="checkbox" checked={!hidden.includes(i)} onChange={()=>layout(hidden.includes(i)?hidden.filter(n=>n!==i):[...hidden,i])}/>{p}</label>)}
      <button onClick={()=>layout([2,3,5])}>精简布局</button><button onClick={()=>layout([])}>显示全部</button><button onClick={()=>configure(false)}>完成</button></section>}
    <div className="qd-quotes">{indices.map(([id,name])=>{
      const q=quotes.data?.find(x=>x.symbol.toLowerCase()===id);
      return <a key={id} href="#market"><div className="qd-line">{name}<small>{q?"更新 "+stamp(q.updated_at):quotes.error?"读取失败":quotes.data?"无快照":"读取中"}</small></div>
        <div className="qd-line"><strong>{q?.price?.toFixed(2)??"—"}</strong><b className={tone(q?.change_pct)}>{pct(q?.change_pct)}</b></div><Trend line={trends.data?.[id]}/></a>
    })}</div>
    <Cockpit board={fixed.data?.quality?.ok?fixed.data:undefined} day={day} news={news.data?.items} rev={rev}/>
    <DeskBrief day={day} digest={digest} hot={hot} pf={pf} news={news} picks={picks}
      keywords={match} period={period} date={board?.asOf} sectors={board?.quality?.ok?ranked:[]}/>
    <div className="qd-grid v8-signals"><section>
      <div className="qd-line"><h3>行业轮动 · {board?.asOf||"日期待核对"}</h3><div>{[5,20,60,120].map(w=><button key={w} aria-pressed={w===period} onClick={()=>switchTo(w)}>{w}日</button>)}</div></div>
      {!board?<p>{rotation.error||"正在读取申万日线…"}</p>:!board.quality?.ok||!recent(board.asOf,day)?<p className="lag19">行业日线日期待核对，暂不展示排名。可在行业明细查看历史数据。</p>:<>
        <p><b>{line}</b> · {up}/{ranked.length} 个有效行业上涨</p>
        <div className="qd-map">{board.rows.map(r=>{
          const v=r.returns[period];
          return <a key={r.name} href={"#rotation/0/"+period+"-"+encodeURIComponent(r.name)}
            title={r.name+" · 较5日前排名变化 "+(r.delta??"未知")}
            style={{background:!v?"var(--bg)":"color-mix(in srgb,var(--"+(v>0?"up":"down")+") "+(6+Math.abs(v)/scale*22)+"%,var(--card))"}}>
            {r.name}<b className={tone(v)}>{v==null?"—":pct(v*100)}</b></a>})}</div>
        <p><small>申万一级 · {board.asOf} · {width}/{covered.length} 个行业站上120日线 · 缺失 {board.rows.length-ranked.length} 个</small></p></>}
      <a href="#rotation">行业明细与五维评分</a>
    </section>
    <div className="qd-side"><section>
      <div className="qd-line"><h3>组合风险</h3><a href="#personal">个人组合</a><a href="#signal">信号组合</a></div>
      {pf.data?.ok?<Risk p={pf.data}/>:<p>{pf.error||pf.data?.error||(pf.data?"暂无模拟数据":"读取中…")}</p>}
    </section>
    <section><h3>数据与信号</h3>
      <a className="qd-task" href="#today"><b>策略信号</b><span>{sig?formatDate(sig.date)+" · "+sig.symbols+" 个标的":signal.error?"读取失败":signal.data?"无记录":"读取中"}</span></a>
      <a className="qd-task" href="#datahealth"><b>数据日期</b><span>{incomplete?"覆盖不完整，请核对":new Set(dates).size>1?"核对各模块截止日":dates[0]}</span></a>
      <a className="qd-task" href="#news"><b>关注主题</b><span>{news.data?"近72小时命中 "+picks.length+" 条":news.error?"资讯不可用":"读取中"}</span></a>
    </section></div></div>
    <div className="qd-grid v8-journal"><section>
      <div className="qd-line"><h3>重点资讯</h3><a href="#news">资讯库</a></div>
      <div className="qd-line"><input aria-label="关注关键词" placeholder="关键词以空格分隔" value={keyword} onChange={e=>{
        type(e.target.value);try{localStorage.setItem("quant.desk.focus",e.target.value)}catch{}
      }}/><button aria-pressed={only} onClick={()=>filter(!only)}>只看关注 · {picks.length}</button></div>
      <small>近72小时最新 {items.length} 条中筛选，最多读取 200 条</small>
      {(only?picks:items).slice(0,6).map(r=><a key={r.id} className="qd-item" href={/^https?:\/\//i.test(r.url)?r.url:"#news"} target="_blank" rel="noreferrer">
        <small>{stamp(r.published_at)} · {r.source_label} {picks.includes(r)?" · 关注":""}</small><br/>{r.title}</a>)}
      {!(only?picks:items).length&&<p>{news.error||(news.data?"没有匹配的资讯":"读取中…")}</p>}
    </section><Journal day={day} key={day}/></div>
  </div>
}
