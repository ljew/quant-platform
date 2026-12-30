import {useEffect,useState} from "react"
import {get} from "../api/client"
import {today,readProfile} from "./memoryMath"
import {ask31} from "./bridge31"
import type {Snapshot} from "./Lens46"
import type {Feed} from "./briefMath"
import {snapshot,valid,compare,fresh,sectors,type Mark,type Story} from "./changes47"
import "./changes47.css"

function Evidence47({x}:{x:Story}){
 const pp=(n:number|undefined)=>n==null?"—":(n>0?"+":"")+(n*100).toFixed(2)
 return <>
   {x.since!=null&&<div className="compare47">
    <span>记录后 {x.count} 日<b>{pp(x.since)}</b></span>
    <span>滚动 20 日<b>{pp(x.rolling)}</b></span>
    <small>相对行业<br/>单位为百分点</small>
   </div>}
   {x.facts.filter(f=>x.since==null||!f.startsWith("记录后")).map(f=><div key={f}>{f}</div>)}
   {x.since!=null&&<div>{x.facts.find(f=>f.startsWith("记录后"))}</div>}
 </>
}
const key="quant.review47",event="quant-review47"
function read():Mark[]{
 const rows=JSON.parse(localStorage.getItem(key)||"[]")
 if(!Array.isArray(rows)||!rows.every(valid))throw Error("记录无法读取")
 return rows
}
function useMarks(){
 const [marks,set]=useState<Mark[]>([]),[error,fail]=useState("")
 useEffect(()=>{
   function sync(){try{set(read());fail("")}catch{set([]);fail("无法读取浏览器记录，已暂停跟踪")}}
   sync();window.addEventListener(event,sync);window.addEventListener("storage",sync)
   return ()=>{window.removeEventListener(event,sync);window.removeEventListener("storage",sync)}
 },[])
 function save(m:Mark,remove=false){
   try{
     const all=read(),old=all.find(x=>x.code===m.code)
     if(!remove&&!valid(m))return fail("行情日期缺失，无法记录")
     if(old&&!remove&&(m.day<old.day||m.report<old.report||m.valuation<old.valuation))return fail("行情、报告或估值早于现有基准，未替换")
     if(old&&!confirm(remove?"停止跟踪 "+old.name+" 并移除这条浏览器记录？":"将 "+old.name+" 的对照基准从 "+old.day+" 更新为 "+m.day+"？旧基准会被替换。"))return
     const rows=all.filter(x=>x.code!==m.code)
     if(!remove)rows.unshift(m)
     if(rows.length>12)return fail("已跟踪 12 只，可先停止一项")
     localStorage.setItem(key,JSON.stringify(rows));window.dispatchEvent(new Event(event))
   }catch{fail("本地存储不可用，未写入")}
 }
 return {marks,save,error}
}
export function Track47({d}:{d:Snapshot}){
 const {marks,save,error}=useMarks(),m=snapshot(d),old=marks.find(x=>x.code===d.code)
 const x=old&&compare(old,d,today())
 return <div className="track47">
   <div><button type="button" disabled={!valid(m)} onClick={()=>save(m)}>{old?"更新对照基准":"记住本次研究"}</button>
   <small>{error||(old?"已跟踪 · "+old.day:"仅在本浏览器保存，首页自动对比")}</small></div>
   {x&&<details><summary>{x.title} · 查看差异</summary><Evidence47 x={x}/><button onClick={()=>save(old!,true)}>停止跟踪</button></details>}
 </div>
}
export default function Changes47({board,tick,run}:{board?:Feed;tick:number;run?:(q:string)=>void}){
 const {marks,save,error}=useMarks()
 const [items,put]=useState<Story[]>([]),[waiting,wait]=useState(false),[more,expand]=useState(false)
 const [retry,reload]=useState(0)
 const [watch,follow]=useState<string[]>([])
 useEffect(()=>{
   function sync(){
     try{follow([...JSON.parse(localStorage.getItem("quant.watch.v5")||"[]"),...readProfile().watch.map(x=>x.industry)])}catch{follow([])}
   }
   sync();window.addEventListener("watch47",sync);window.addEventListener("hashchange",sync)
   return ()=>{window.removeEventListener("watch47",sync);window.removeEventListener("hashchange",sync)}
 },[tick])
 useEffect(()=>{
   let live=true
   const rows:Story[]=[]
   put([]);wait(!!marks.length)
   async function load(){
     for(let i=0;i<marks.length&&live;i+=3){
       const batch=await Promise.all(marks.slice(i,i+3).map(async m=>{
         try{return compare(m,await get<Snapshot>("/equity/"+m.code+"?lens=true"),today())}
         catch{return {label:m.name,code:m.code,day:"",title:"本地查询失败",order:0,prompt:"",facts:["未取得可比行情，请检查个股底稿。"]}}
       }))
       rows.push(...batch)
     }
     if(live){put(rows);wait(false)}
   }
   load()
   return ()=>{live=false}
 },[marks,tick,retry])
 const ready=board&&board.quality?.ok&&board.rows.length===31&&fresh(board.asOf,today())
 const sector=ready&&board?sectors(board.rows,board.asOf,today(),watch):[]
 const list=[...items,...sector].sort((a,b)=>b.order-a.order)
 const shown=more?list:list.slice(0,3)
 return <div className="changes47" style={{order:run?-10:0}}>
  <div className="ch47head"><strong>研究动态</strong><small>跟踪 {marks.length} 只 · {waiting?"正在对照…":items.filter(x=>x.order>=2).length+" 只重点变化"}</small>
   {!marks.length&&<a href="#equity">跟踪个股 ↗</a>}
   {!!marks.length&&<button disabled={waiting} onClick={()=>reload(x=>x+1)}>重查个股</button>}</div>
  {error&&<div role="alert">{error}</div>}
  {shown.map(x=><div className="ch47item" key={x.code||x.label}>
   <details><summary><i className={"signal47 level"+x.order}/><b>{x.label}</b>　{x.title}<small>　{x.day}</small></summary>
    <Evidence47 x={x}/>
    {x.code&&<div className="actions47"><a href={"#equity/20/"+x.code}>个股底稿 ↗</a>　<button onClick={()=>save(marks.find(m=>m.code===x.code)!,true)}>停止跟踪</button></div>}
   </details>
   {x.prompt?<button onClick={()=>run?run(x.prompt):ask31("desk",{page:"desk",label:x.label+" · "+x.title,prompt:x.prompt,day:x.day})}>{run?"本地复核":"问 AI"} ↗</button>:<a href="#datahealth">查数据</a>}
  </div>)}
  {!shown.length&&!waiting&&<small>{ready?"暂无可展示的行业异动。":"行业数据待核验。"}在个股页或 AI 单股回答中点「记住本次研究」，下次打开首页即可对照。</small>}
  <div className="ch47foot"><small>展开查看依据 · {ready?sector.length+" 个行业排名变动 ≥ 5 位 · "+board?.asOf:"行业数据待核验"}</small>
   {list.length>3&&<button onClick={()=>expand(!more)}>{more?"收起":"查看全部 "+list.length+" 项"}</button>}</div>
 </div>
}
