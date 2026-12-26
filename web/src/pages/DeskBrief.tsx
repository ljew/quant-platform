import {useState} from "react";
import type {BriefDigest, HotBrief, NewsFeedItem, PortfolioSnapshot} from "../api/client";

type Read<T> = {data?:T;error?:string};
type Props = {
  day:string; digest:Read<BriefDigest>; hot:Read<HotBrief>; pf:Read<PortfolioSnapshot>;
  news:Read<{items:NewsFeedItem[]}>; picks:NewsFeedItem[]; keywords:string[];
  period:number; date?:string; sectors:{name:string;delta:number|null;returns:Record<number,number|null>}[];
};
type Task = {title:string; reason:string; href:string; source:string};
const time=(s?:string|null)=>s?.replace("T"," ").slice(0,16)||"时间未标注";
const safe=(url?:string)=>url&&/^https?:\/\//i.test(url)?url:"";
const codes=(s:string)=>s.match(/(?<!\d)\d{6}(?!\d)/g)??[];
const fmt=(x:number)=> (100*x).toFixed(2)+"%";

function Review({task,day}:{task:Task;day:string}){
  const key="quant.review."+day+"."+task.title+"."+task.reason;
  const [checked,set]=useState(()=>{try{return localStorage.getItem(key)==="1"}catch{return false}});
  const [temporary,warn]=useState(false);
  return <div className="qb-task">
    <input type="checkbox" checked={checked} aria-label={"已复核 "+task.title} onChange={e=>{
      set(e.target.checked);
      try{if(e.target.checked)localStorage.setItem(key,"1");else localStorage.removeItem(key)}
      catch{warn(true)}
    }}/>
    <div><b style={{textDecoration:checked?"line-through":"none"}}>{task.title}</b>
    <div>{task.reason}</div>
    <a href={task.href} target={task.href.startsWith("#")?undefined:"_blank"} rel="noreferrer">{task.source}</a>
    {temporary&&<small> 仅本次有效</small>}</div>
  </div>;
}

export default function DeskBrief({day,digest,hot,pf,news,picks,keywords,period,date,sectors}:Props){
  const [open,toggle]=useState(false);
  const daily=digest.data;
  const brief=hot.data;
  const hotDay=brief?.date||brief?.latest_at?.slice(0,10)||brief?.created_at?.slice(0,10);
  const useHot=Boolean(brief?.summary && (!daily?.summary || (hotDay&&hotDay>daily.day)));
  const report=useHot?brief:daily;
  const reportDay=useHot?hotDay:daily?.day;
  const body=report?.summary?.trim();
  const themes=brief?.items??[];
  const holdings=pf.data?.ok?pf.data.holdings??[]:[];
  const held=new Set(holdings.flatMap(x=>codes(x.symbol)));
  const hit=(s:string)=>codes(s).filter(x=>held.has(x));
  const related=(news.data?.items??[]).filter(x=>hit(x.symbols||"").length);
  const hotRelated=themes.filter(t=>hit((t.tickers??[]).join(" ")).length);
  const watch=themes.filter(t=>keywords.some(k=>[t.theme,t.why,...(t.sectors??[]),...(t.tickers??[])].join(" ").includes(k)));
  const selected=Array.from(new Set([...hotRelated,...watch,...themes])).slice(0,5);
  const tasks:Task[]=[];
  if(related.length){
    const n=related[0];
    tasks.push({title:"核对模拟持仓 "+hit(n.symbols).join("、"),reason:n.title,href:safe(n.url)||"#news",source:n.source_label+" · "+time(n.published_at)});
  }else if(hotRelated.length){
    const h=hotRelated[0];
    tasks.push({title:"核对模拟持仓 "+hit(h.tickers.join(" ")).join("、"),reason:h.theme,href:safe(h.source_url)||"#today",source:"热点简报 · "+(hotDay||"日期未知")});
  }else if(pf.data?.ok){
    const curve=pf.data.equity, last=curve[curve.length-1];
    const peak=curve.reduce((v,x)=>Math.max(v,x.total),pf.data.summary.capital);
    if(last&&peak>0)tasks.push({title:"复核组合回撤",reason:"模拟组合距历史峰值 "+fmt(last.total/peak-1)+"，核对持仓变化。",href:"#signal",source:"信号组合 · "+pf.data.as_of});
  }else if(pf.error||pf.data?.ok===false){
    tasks.push({title:"核对组合数据",reason:"未取得有效模拟组合，无法匹配持仓。",source:"数据健康",href:"#datahealth"});
  }
  const leader=sectors[0];
  if(leader&&date){
    const moved=sectors.filter(x=>x.delta!=null&&x.delta>0).sort((a,b)=>Number(b.delta)-Number(a.delta))[0];
    const target=moved||leader;
    tasks.push({title:moved?"跟踪排名上升 · "+target.name:"核对领涨行业 · "+target.name,
      reason:(moved?"较 5 个交易日前上升 "+moved.delta+" 位，":"")+period+" 日涨跌幅 "+fmt(target.returns[period]!),
      href:"#rotation/0/"+period+"-"+encodeURIComponent(target.name),source:"申万日线 · "+date});
  }else if(date){
    tasks.push({title:"检查行业覆盖",reason:"行业排名尚未就绪，暂不判断强弱。",href:"#datahealth",source:"数据健康"});
  }
  const topic=picks.find(x=>x.id!==related[0]?.id);
  if(topic)tasks.push({title:"复核关注主题",reason:topic.title,href:safe(topic.url)||"#news",source:topic.source_label+" · "+time(topic.published_at)});
  else if(watch.length&&watch[0]!==hotRelated[0])tasks.push({title:"复核关注主题",reason:watch[0].theme,href:safe(watch[0].source_url)||"#today",source:"热点简报 · "+(hotDay||"日期未知")});
  else if(report?.mainline)tasks.push({title:"核对市场主线",reason:report.mainline,href:"#today",source:"今日观点 · "+(reportDay||"日期未知")});
  const holdingStatus=!pf.data?.ok?"暂无可核对的组合":!holdings.length?"模拟组合无持仓":!news.data?"持仓资讯未就绪":
    "模拟持仓截至 "+pf.data.as_of+" · 最新 "+news.data.items.length+" 条资讯中有 "+related.length+" 条命中持仓代码";
  function exportBrief(){
    const content=["# 每日投研 "+day,"",reportDay||"无简报日期",report?.mainline||"",body||"暂无 AI 综述",holdingStatus,
      ...tasks.map(t=>"- "+t.title+"　"+t.reason+"　"+t.source+" "+(safe(t.href)||t.href)),
      ...selected.map(t=>"- "+t.theme+"　"+t.why+" "+(safe(t.source_url)||"")),
      "仅供研究，持仓代码关联不代表实际影响。"].join("\n\n");
    const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([content],{type:"text/markdown"}));
    a.download="投研简报-"+day+".md";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
  }
  return <section className="qb">
    <div className="qd-line"><h3>AI 投研简报</h3><div><a href="#today">完整观点</a>　<button onClick={exportBrief}>导出简报</button></div></div>
    <div className="qb-columns"><div>
      {body?<><small>{useHot?"热点综述":"收盘综述"} · {reportDay??"日期未知"} {reportDay!==day?" · 历史记录":""} {report?.model}</small>
        {report?.mainline&&<h4>{report.mainline}</h4>}
        <p className="qb-copy">{open?body:body.slice(0,160)+(body.length>160?"…":"")}</p>
        {body.length>160&&<button onClick={()=>toggle(!open)}>{open?"收起":"展开全文"}</button>}</>:
        <p>{(!digest.data&&!digest.error)||(!hot.data&&!hot.error)?"正在读取平台简报…":"暂无可用 AI 综述。可先核对下方行情和资讯。"}</p>}
      {date&&leader&&<p><b>行情核对</b>　{date} · 近 {period} 日，{sectors.filter(x=>Number(x.returns[period])>0).length}/{sectors.length} 个有效行业上涨，{leader.name}领先（{fmt(leader.returns[period]!)}）。</p>}
      {selected.length>0&&<details><summary>热点依据 · {hotDay||"日期未知"} · {selected.length} 条</summary>
        {selected.map((t,i)=><div key={i} className="qd-item"><b>{t.theme}</b>　{t.first_seen}<br/>{t.why}<br/>
          {(t.sources??[]).some(x=>safe(x.url))?t.sources?.filter(x=>safe(x.url)).map((x,j)=><a key={j} href={safe(x.url)} rel="noreferrer" target="_blank">{x.label||x.ref}　</a>):
            <a href={safe(t.source_url)||"#today"} target={safe(t.source_url)?"_blank":undefined} rel="noreferrer">{t.source_label||"查看简报"}</a>}</div>)}
      </details>}
      <small>{holdingStatus}。仅按六位证券代码关联，未命中不代表没有影响。</small>
    </div><div><b>优先研究 · {tasks.length} 项</b>
      {tasks.map(t=><Review key={day+t.title+t.reason} day={day} task={t}/>)}
    </div></div>
  </section>;
}
