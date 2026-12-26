export type Position = {code:string;kind:string;name:string;value:number;cost:number|null;industry:string}
type Series=(number|null)[]
export type Reference={days:string[];market:Series;industries:Record<string,Series>;universe:string[];warnings:string[];
  assets:Record<string,{weights:Record<string,number>;period:string|null;returns:Series;source:string}>}
const sum=(a:number[])=>a.reduce((s,v)=>s+v,0)
const avg=(a:number[])=>sum(a)/a.length
function cov(a:number[],b:number[]){
  const x=avg(a),y=avg(b)
  return sum(a.map((v,i)=>(v-x)*(b[i]-y)))/(a.length-1)
}
function beta(a:Series,b?:Series){
  if(!b)return null
  const ids=a.map((_,i)=>i).filter(i=>a[i]!=null&&b[i]!=null)
  if(ids.length<60)return null
  const x=ids.map(i=>a[i]!),y=ids.map(i=>b[i]!),v=cov(y,y)
  return v>1e-14?cov(x,y)/v:null
}
export function parsePositions(raw:unknown[][]):Position[]{
  const lines=raw.filter(row=>row.some(x=>String(x??"").trim()))
  if(lines.length<2||lines.length>151)throw Error("请导入 1 至 150 条持仓及一行表头")
  const header=lines[0].map(x=>String(x).trim())
  for(const k of ["代码","类型","市值"])if(!header.includes(k))throw Error("缺少列 "+k)
  if(new Set(header).size!==header.length)throw Error("表头重复")
  const seen=new Set<string>()
  return lines.slice(1).map((line,i)=>{
    const cell=(s:string)=>String(line[header.indexOf(s)]??"").trim()
    const kind=cell("类型").toUpperCase(),cash=kind==="现金"
    const code=cash?"CASH":cell("代码").replace(/^(sh|sz|bj)/i,"").replace(/\.(SH|SZ|BJ|OF)$/i,"")
    const value=Number(cell("市值").replace(/,/g,""))
    const cost=cell("成本金额")?Number(cell("成本金额").replace(/,/g,"")):null
    const err=(m:string)=>{throw Error("第 "+(i+2)+" 行"+m)}
    if(!["股票","ETF","基金","现金"].includes(kind))err("类型需为股票、ETF、基金或现金")
    if(!cash&&!/^\d{1,6}$/.test(code))err("代码无效")
    if(!Number.isFinite(value)||value<=0||value>1e15)err("市值应为正数")
    if(cost!=null&&(!Number.isFinite(cost)||cost<0||cost>1e15))err("成本金额无效")
    const id=cash?code:code.padStart(6,"0")
    if(seen.has(kind+id))err("重复，请合并同品种持仓")
    seen.add(kind+id)
    return {kind,code:id,value,cost:cash?value:cost,name:cell("名称")||id,industry:cell("行业")}
  })
}

export function analyse(pos:Position[],r?:Reference){
  const total=sum(pos.map(p=>p.value))
  const exposures=new Map<string,number>()
  const add=(n:string,w:number)=>exposures.set(n,(exposures.get(n)??0)+w)
  const rows=pos.map(p=>{
    const cash=p.kind==="现金",w=p.value/total,asset=r?.assets[p.kind+p.code]
    const manual=p.kind==="股票"&&r?.universe.includes(p.industry)
    const weights:Record<string,number>=cash?{"现金":1}:manual?{[p.industry]:1}:asset?.weights??{}
    for(const [n,x] of Object.entries(weights))add(n,x*w)
    const remain=1-sum(Object.values(weights))
    if(remain>1e-6)add("未穿透",remain*w)
    const industry=Object.keys(weights).sort((a,b)=>weights[b]-weights[a])[0]
    const ret:Series=cash&&r?r.days.map(()=>0):asset?.returns??[]
    const mkt=r?beta(ret,r.market):null
    const sector=industry?beta(ret,r?.industries[industry]):null
    return {...p,industry:industry||"未穿透",w,ret,mkt,sector,period:asset?.period,source:cash?"现金":asset?.source,manual}
  }).sort((a,b)=>b.w-a.w)
  const ids=(r?.market??[]).map((_,i)=>i).filter(i=>r?.market[i]!=null&&rows.every(x=>x.ret[i]!=null))
  const portfolio=ids.map(i=>sum(rows.map(x=>x.ret[i]!*x.w)))
  const enough=ids.length>=60
  const variance=enough?cov(portfolio,portfolio):0
  const shocks=rows.map(x=>variance>1e-14?cov(ids.map(i=>x.ret[i]!),portfolio)/variance:null)
  const risk=rows.map((x,i)=>shocks[i]==null?null:x.w*shocks[i]!)
  const mb=enough?beta(portfolio,ids.map(i=>r!.market[i])):null
  const sectors=Array.from(exposures).sort((a,b)=>b[1]-a[1])
  return {total,rows,sectors,mb,risk,shocks,ids,vol:enough?Math.sqrt(252*variance):null,
    pnl:rows.every(x=>x.cost!=null)?sum(rows.map(x=>x.value-x.cost!)):null,
    cash:exposures.get("现金")??0,unknown:exposures.get("未穿透")??0}
}

export type Snapshot={date:string;rows:{name:string;score:number;miss:string}[]}
export function cutoffScore(months:Snapshot[],day:string){
  return months.filter(m=>m.date<=day).sort((a,b)=>b.date.localeCompare(a.date))[0]
}
export function transfer(pos:Position[],from:number,to:number,value:number){
  const n=pos.length
  if(!pos[from]||from===to||to<0||to>n||!Number.isFinite(value)||value<0||value>pos[from].value)
    return null
  const next=pos.map((p,i)=>({...p,value:p.value+(i===to?value:i===from?-value:0),cost:null}))
  if(to===n&&value)next.push({code:"CASH",kind:"现金",name:"现金",industry:"",value,cost:null})
  return next.filter(p=>p.value>0)
}
export function exposureView(universe:string[],sectors:[string,number][]){
  const byName=new Map(sectors)
  const covered=sum(universe.map(n=>byName.get(n)??0))
  const base=covered/universe.length
  const rows=universe.map(name=>{
    const weight=byName.get(name)??0
    return {name,weight,gap:covered>0?weight-base:null}
  }).sort((a,b)=>b.weight-a.weight)
  return {covered,base,rows,top3:sum(rows.slice(0,3).map(r=>r.weight))}
}
