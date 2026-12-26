import type {Sector} from "./cockpitMath"
import "./health20.css"
export type Check={ok:boolean;expected?:string;latest?:string;invalid?:number;verified?:boolean;coverage?:number;error?:string;missingDays?:number;missingRows?:number;sample?:[string,string[]][];last?:[string,string,number];auto?:boolean}
export type Line={day:string;value:number}[]
const iso=(v?:string)=>v?.replace(/^(\d{4})(\d\d)(\d\d)$/,"$1-$2-$3")||"待核对"
export function Trend({line}:{line?:Line}){
  if(!line||line.length<2)return <small>日线趋势暂无数据</small>
  const values=line.map(v=>v.value),low=Math.min(...values),high=Math.max(...values)
  const last=line[line.length-1],change=last.value/line[0].value-1
  const points=values.map((v,i)=>[2+196*i/(line.length-1),high===low?19:35-(v-low)*32/(high-low)].join(",")).join(" ")
  const caption=line[0].day+" 至 "+last.day+" · "+line.length+" 个收盘价 · 区间 "+(change*100).toFixed(2)+"%"
  return <div title={caption} className="trend20">
    <svg viewBox="0 0 200 38" preserveAspectRatio="none" role="img" aria-label={caption}>
      <path d="M 0 19 H 200" stroke="var(--border)" strokeDasharray="3 4"/>
      <polyline fill="none" stroke={change===0?"var(--muted)":change>0?"var(--up)":"var(--down)"} points={points} strokeWidth="2" strokeLinejoin="round" vectorEffect="non-scaling-stroke"/>
    </svg><small>{line.length} 个收盘价 · 至 {last.day}</small>
  </div>
}
export function Health({rows,q,error}:{rows?:Sector[];q?:Check;error?:string}){
  const up=rows?.filter(x=>(x.returns[20]??0)>0).length??0
  const above=rows?.filter(x=>x.above).length??0
  const ready=q?.ok&&rows?.length===31&&rows.every(x=>x.returns[20]!=null&&x.above!=null)
  const message=up>=21?"多数行业近 20 日上涨":up<=10?"近 20 日上涨行业不足三分之一":"近 20 日行业表现分化"
  return <section className="health20">
    <div><small>今日核心判断　/　申万一级</small>
    <h3>{ready?message:q||error?"行业数据待核验，暂停当前排名":"正在核验行业日线…"}</h3>
    <span>{ready?("近 20 日上涨 "+up+"/31　·　站上 120 日均线 "+above+"/31　·　仅描述历史表现"):q?.error||error||("最新 "+iso(q?.latest)+"　·　"+(q?.verified?"应到 ":"日历待核对，预估 ")+iso(q?.expected))}</span></div>
    {q&&!q.error&&<details><summary className={ready?"":"lag19"}>数据检查　{q.coverage}/31　·　{ready?"已核验 "+iso(q.latest):"查看原因"}</summary>
      <p>近 126 个交易日 · {q.verified?"已核对交易日历":"未核实日历，以下为估算"} · 缺口 {q.missingDays} 天 / {q.missingRows} 条 · 异常 {q.invalid} 条</p>
      {q.sample?.map(([day,names])=><p key={day}>{iso(day)}　{names.length===31?"全行业缺失":names.slice(0,4).join("、")+(names.length>4?"等 "+names.length+" 个行业":"")}</p>)}
      <p>自动更新{q.auto?"已开启":"未开启"}　{q.last?q.last[0].slice(0,16)+" · "+q.last[1]+" · 新增 "+q.last[2]+" 条":"尚无更新记录"}</p>
      {!ready&&<p>请在 Mac 运行升级包中的 SW-Update.command 检查。历史排名可在<a href="#rotation">行业轮动</a>查阅。</p>}
    </details>}
  </section>
}
