import {useEffect,useState} from "react"
import {get} from "../api/client"
import "./rotation.css"

type IC={mean:number|null;n:number}
type Group={n:number;wins:number;excess:number|null;ic:IC[]}
type Sample={all:Group;recent:Group;previous:Group;last:string|null}
type Account={start:string;end:string;n:number;net:number;stress:number;dd:number;current:number;annual:number|null;alerts:string[];base?:number;excess?:number;stressExcess?:number;recent?:number;previous?:number;rate?:number;wins?:number;windows:{start:string;end:string;diff:number}[]}
type State={account?:Account;issue?:string;issues:string[];forward:Sample;history:Sample}
const pct=(v?:number|null)=>v==null?"—":(v*100).toFixed(2)+"%"
const point=(v?:number|null)=>v==null?"—":(v*100).toFixed(2)+" 个百分点"
const score=(v:IC)=>v.mean==null?"—":v.mean.toFixed(3)+" ("+v.n+")"
const names=["动量","盈利代理","财报","分析师预期","新高扩散","总分"]
function sampleLine(s:Sample){
  const x=s.all
  return !x.n?"尚无已结算信号":x.wins+" / "+x.n+" 期跑赢，平均超额 "+point(x.excess)+" · 信号截至 "+s.last
}
export default function Health39({expanded=false}:{expanded?:boolean}){
  const [data,set]=useState<State>(),[issue,fail]=useState(""),[rev,refresh]=useState(0)
  useEffect(()=>{
    let live=true
    fail("");set(undefined)
    get<State>("/rotation/health39").then(x=>{if(live)set(x)}).catch(()=>{if(live)fail("体检读取失败，请核对研究库和评分归档")})
    return ()=>{live=false}
  },[rev])
  const a=data?.account,f=data?.forward,h=data?.history
  const watch=f?names.filter((_,i)=>[f.recent.ic[i],f.previous.ic[i]].every(x=>x.n===6&&x.mean!=null&&x.mean<0)):[]
  return <div style={{display:"grid",gap:9,gridTemplateColumns:"minmax(0,1fr)",padding:"12px 0",borderBlock:"1px solid #8994a638"}}>
    <div className="rot-line"><b>策略体检</b><button onClick={()=>refresh(rev+1)}>重新核验</button></div>
    {issue||(!data?"核对账本与信号中…":data.issue)}
    {data?.issues.map((s,i)=><small key={i}>{s}</small>)}
    {a?.alerts.map(s=><div className="lag19" key={s}>{s}</div>)}
    {!!watch.length&&<div className="lag19">{watch.join("、")} 在最近两组各 6 期前推中平均秩相关均为负，建议复核。</div>}
    {a&&<div>{a.start} 至 {a.end} · 已观察 {a.n} 个收益日。{a.n<252?"距首个年度窗口还差 "+(252-a.n)+" 个收益日。":a.rate==null?"基准缺失，暂不计算滚动胜率。":"年度窗口跑赢 "+a.wins+" / "+a.windows.length+"（"+pct(a.rate)+"）。"}</div>}
    {data&&f&&h&&<details open={expanded||undefined}><summary>查看成本压力、滚动胜率与五维因子</summary>
      {a&&<>
        <div className="rot-summary">{[["5 bp 年化 ≥ 15%",pct(a.annual)],["最大回撤 ≤ 15%",pct(Math.abs(a.dd))],["滚动胜率 ≥ 65%",pct(a.rate)],["20 bp 年化超额 > 0",point(a.stressExcess)]].map(([label,value])=><section key={label}><small>{label}</small><strong style={{fontSize:18}}>{value}</strong></section>)}</div>
        <div className="rot-scroll"><table><thead><tr><th>单边成本</th><th>累计收益</th><th>等权基准</th><th>累计超额</th></tr></thead><tbody>
          {[a.net,a.stress].map((x,i)=><tr key={i}><td>{i?20:5} bp</td><td>{pct(x)}</td><td>{pct(a.base)}</td><td>{point(a.base==null?null:x-a.base)}</td></tr>)}
        </tbody></table></div>
        <small>5 bp 当前回撤 {pct(a.current)}　近 63 日超额 {point(a.recent)}　之前 63 日超额 {point(a.previous)}</small>
        {!!a.windows.length&&<details><summary>滚动窗口明细</summary><div className="rot-scroll"><table><thead><tr><th>起点</th><th>终点</th><th>费后超额</th></tr></thead><tbody>
          {a.windows.slice().reverse().map(w=><tr key={w.end}><td>{w.start}</td><td>{w.end}</td><td>{point(w.diff)}</td></tr>)}
        </tbody></table></div></details>}
      </>}
      <p><b>月末前推</b>　{sampleLine(f)}</p>
      <p><b>历史回看</b>　{sampleLine(h)}</p>
      <small>下表为行业分数与后续 21 日收益的平均秩相关（有效期数）。正值表示高分行业倾向于跑赢低分行业。历史结果不含本机补算。</small>
      <div className="rot-scroll"><table><thead><tr><th>维度</th><th>前推全部</th><th>前推最近 6 期</th><th>此前 6 期</th><th>历史全部</th></tr></thead><tbody>
        {names.map((n,i)=><tr key={n}><td>{n}</td><td>{score(f.all.ic[i])}</td><td>{score(f.recent.ic[i])}</td><td>{score(f.previous.ic[i])}</td><td>{score(h.all.ic[i])}</td></tr>)}
      </tbody></table></div>
      <small>前推仅 {f.all.n} 期。{f.all.n<12?"距两组 6 期比较还需 "+(12-f.all.n)+" 期。":""}缺项剔除后少于 15 个行业或无排名差异的因子当期不计。总分沿用原始信号。</small>
      <p><small>模拟账户从首次建仓计算，按同一批冻结目标重算 5 和 20 bp。基准在调仓日以相同目标股票仓位配置 30 个行业，剩余现金不计息，不扣费。每 21 日取 252 个收益日，平手不算赢。窗口重叠，体检仅提示复核，不判定策略达标或失效。</small></p>
    </details>}
  </div>
}
