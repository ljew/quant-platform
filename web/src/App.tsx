import "./simple19.css"
import { useRef, lazy, Suspense, useEffect, useState } from "react";
import DeskPage from "./pages/DeskPage";
import TodayPage from "./pages/TodayPage";
import "./terminal.css";
import "./dual.css";
import {pick,type Context31} from "./pages/bridge31"
const Studio = lazy(() => import("./pages/Studio"));
import { useTheme } from "./theme";

// 首页保持直出，其余页面按导航拆分，避免一次性下载全部研究与管理模块。
const BacktestOptimizePage = lazy(() => import("./pages/BacktestOptimizePage"));
const AssistantPage = lazy(() => import("./pages/AssistantPage"));
const EquityPage = lazy(() => import("./pages/EquityPage"));
const PersonalPage = lazy(() => import("./pages/PersonalPage"));
const PaperPage = lazy(() => import("./pages/PaperPage"));
const FactorMinePage = lazy(() => import("./pages/FactorMinePage"));
const StrategyOverviewPage = lazy(() => import("./pages/StrategyOverviewPage"));
const ResearchCardsPage = lazy(() => import("./pages/ResearchCardsPage"));
const SignalPage = lazy(() => import("./pages/SignalPage"));
const AttributionPage = lazy(() => import("./pages/AttributionPage"));
const DataPipelinePage = lazy(() => import("./pages/DataPipelinePage"));
const JobCenterPage = lazy(() => import("../src/components/JobCenterPage"));
const MonitorPage = lazy(() => import("./pages/MonitorPage"));
const AutoResearchHubPage = lazy(() => import("./pages/AutoResearchHubPage"));
const DataHealthPage = lazy(() => import("./pages/DataHealthPage"));
const DataTimelinePage = lazy(() => import("./pages/DataTimelinePage"));
const RotationPage = lazy(() => import("./pages/RotationPage"));
const FundResearchPage = lazy(() => import("./pages/FundResearchPage"));
const NewsHubPage = lazy(() => import("./pages/NewsHubPage"));
const MarketHubPage = lazy(() => import("./pages/MarketHubPage"));
const AgentPortalPage = lazy(() => import("./pages/AgentPortalPage"));
const ApprovalsPage = lazy(() => import("./pages/ApprovalsPage"));

/**
 * 重构 v2.1：13 个二级 Tab → 9 个（2026-10-08 精简）。
 * 回测+寻优、自动研究+驾驶舱、管道+监控 三对重叠页面壳合并（MergedTabs，
 * 原组件未改可无损拆开）；因子检验改名「因子实验室」明确分工（实验室造因子，
 * 研究卡管上岗）。旧 quant-nav tab 名自动映射到新位置。
 */

type HubKey = "today" | "research" | "track" | "data" | "lake" | "agent";

const HUBS: { key: HubKey; label: string; icon: string; tabs: { key: string; label: string }[] }[] = [
  { key: "today", label: "投研工作台", icon: "☀", tabs: [
    { key: "desk", label: "今日总览" },
    { key: "assistant", label: "投研助手" },
    { key: "equity", label: "个股研究" },
    { key: "today", label: "今日观点" },
    // 资讯库：全部 / 境外 / 四时段报告 / 公众号 合一（设计文档 08 节：3 个 tab）
    { key: "news", label: "资讯库" },
    // 行情：看板 + 资金流合一
    { key: "market", label: "行情" },
  ] },
  { key: "research", label: "策略研究", icon: "⚗", tabs: [
    // 总览当门面：几条线、各自走到哪、今天该处理什么（设计文档 09 节）
    { key: "strategy-overview", label: "总览" },
    // 「卡」是内部黑话，用户说的是「策略」；因子卡也在这个库里（设计文档 09 节）
    { key: "cards", label: "策略库" },
    // 基金研究：持续性 + 持仓穿透合一（设计文档 09 节）
    { key: "rotation", label: "行业轮动" },
    { key: "fund-research", label: "基金研究" },
    { key: "btopt", label: "回测寻优" },
    { key: "factorlab", label: "因子实验室" },
    // 信号归因：测的是「信号有没有效」，不涉及资金 —— 属于研究，不属于跟踪（设计文档 10 节）
    { key: "attribution", label: "信号归因" },
  ] },
  { key: "track", label: "组合跟踪", icon: "◷", tabs: [
    // 模拟盘 + 镜像 / 实验合成一张表（设计文档 10 节），tab 名改「组合」
    { key: "personal", label: "个人组合" },
    { key: "paper", label: "组合" },
    { key: "signal", label: "信号组合" },
  ] },
  { key: "data", label: "数据中心", icon: "⇉", tabs: [
    // 健康当门面（设计文档 11 节：第⑦块提到第一位）
    { key: "datahealth", label: "数据健康" },
    // 到达时点：健康回答「新不新」，这里回答「几点该到、实际几点到、卡在哪一段」。
    // 排期早于数据发布（基金净值曾排 19:40 vs 当晚才公布）只有这一页看得出来。
    { key: "timeline", label: "到达时点" },
    // 血缘 / 步骤 / 运行（原「自动研究 → 流水线实况」并进来了）
    { key: "pipeline", label: "数据管道" },
    // 容器 / 调度 / 告警（原来和管道各存一份运行记录，已去重）
    { key: "monitor", label: "系统服务" },
    // 批处理执行：一次运行的步骤图 + 失败日志 + 单步重跑
    { key: "jobs", label: "批处理执行" },
    // ⚠️ 与设计偏差：「自动研究」保留。设计说它的 8 步已搬到策略研究总览，
    // 但那只是**状态横条**；这里还有编排的运行记录、闸门审批、自动化开关、研究纪律 ——
    // 而且它是「8 步 DAG（data→…→publish）」，跟数据管道那条 ETL 是两套东西。
    // 删掉会真丢功能，所以留着，位置降到最后一个。
    { key: "auto", label: "自动研究" },
  ] },
  // 新数据中心（2026-12-29 修订）：问数 / 总览不再 iframe 嵌入，菜单点击直接整页打开
  // /datacenter/#ask、/datacenter/#overview（同域反代到宿主 :8100，见 backend/app/routers/datacenter.py）。
  // 这里的 tab 仅用于「全部功能」目录和旧链接 #ask / #dc 的兜底跳转。
  { key: "lake", label: "新数据中心", icon: "◈", tabs: [
    { key: "ask", label: "问数" },
    { key: "dc", label: "总览" },
    { key: "glance", label: "数据全景" },
  ] },
  // 智能体：不是第 5 个工作台，是「谁干活」那一层（设计文档 05 节）。
  // 单 tab，用同域反代把 dsh 嵌进来 —— 补上「两个平台一个入口」的最后一块。
  { key: "agent", label: "智能体", icon: "◎", tabs: [
    { key: "agent", label: "智能体" },
    // 审批中心：状态机早就跑通了，但批准只能走 CLI —— 人不在终端就没法批，
    // 「提议 → 人批 → 带令牌执行」这条链就断在中间。
    { key: "approvals", label: "审批" },
  ] },
];

/** 旧 tab 名 → 新二级 tab（兼容各处 dispatch 的 quant-nav 跳转）。 */
const LEGACY_TAB_MAP: Record<string, string> = {
  backtest: "btopt",      // v2.1 合并
  optimize: "btopt",
  factor: "factorlab",    // 因子检验 → 因子实验室
  cockpit: "auto",        // 研究驾驶舱 → 自动研究 · 流水线实况
  datasys: "pipeline",    // 数据与系统 → 数据管道（拆成三个平级 tab）
  etf_flow: "etfflow",
  etf: "etfflow",
  report: "reports",      // 市场资讯报告
  market_report: "reports",
  foreign: "foreign-news",
  overseas_news: "foreign-news",
  fund: "fund-research",          // 2026-11-10 合并
  "fund-holding": "fund-research",
  "foreign-news": "news",         // 2026-11-10 资讯 4 合 1
  reports: "news",
  wechat: "news",
  etfflow: "market",              // 2026-11-10 行情 2 合 1
};

function findHub(sub: string): { hub: HubKey; sub: string } | null {
  if(sub==="ai")return {hub:"today" as HubKey,sub}
  const mapped = LEGACY_TAB_MAP[sub] ?? sub;
  for (const h of HUBS) {
    if (h.tabs.some((t) => t.key === mapped)) return { hub: h.key, sub: mapped };
  }
  return null;
}

/**
 * 读地址栏 hash 作为初始页面：#wechat / #btopt / #cards/384。
 * 第二段是可选的记录 id —— 智能体平台的产物「跳回核对」就靠它：
 * 那边只能拼 URL，派不了 quant-nav 事件（跨进程、跨端口）。
 */
type Nav = { hub: HubKey; sub: string; id?: number; inner?: string };

function parseHash(raw: string): Nav | null {
  const [tab, idRaw, inner] = raw.split("/");
  const hit = tab ? findHub(tab) : null;
  if (!hit) return null;
  const id = Number(idRaw);
  const withId = Number.isFinite(id) && id > 0 ? { ...hit, id } : hit;
  // 第三段是页面内部的子页签（如 #cards/2/backtests）
  return inner ? { ...withId, inner } : withId;
}

function initialNav(): Nav {
  const raw = typeof window !== "undefined" ? window.location.hash.replace(/^#/, "") : "";
  if(raw)return parseHash(raw) || {hub:"today",sub:"desk"}
  try{if(localStorage.getItem("quant.entry")==="ai")return {hub:"today",sub:"ai"}}catch{}
  return {hub:"today",sub:"desk"}
}

/** 新数据中心独立页面地址（宿主 :8100 经 /datacenter/ 反代，整页打开，不嵌 iframe）。 */
const LAKE_URLS: Record<string, string> = {
  ask: "/datacenter/#ask",
  dc: "/datacenter/#overview",
  // 数据全景：quant-data 的独立静态页（web/public/dashboard.html，经 /datacenter/ 反代同域打开）
  glance: "/datacenter/dashboard.html",
};

/** 旧 #ask / #dc 链接的兜底：整页跳到新中心对应页面。 */
function LakeRedirect({ to }: { to: string }) {
  useEffect(() => { window.location.replace(to); }, [to]);
  return <div role="status" style={{ padding: 36 }}>正在打开…</div>;
}

function HubContent({ sub, id, inner }: { sub: string; id?: number; inner?: string }) {
  switch (sub) {
    case "desk": return <DeskPage />;
    case "assistant": return <AssistantPage />;
    case "equity": return <EquityPage key={String(id)+inner} initial={inner} range={id} />;
    case "today": return <TodayPage />;
    case "news": return <NewsHubPage />;
    case "market": return <MarketHubPage />;
    case "strategy-overview": return <StrategyOverviewPage />;
    case "cards": return <ResearchCardsPage initialDetailId={id} initialTab={inner} />;
    case "rotation": return <RotationPage key={inner} initial={inner} />;
    case "fund-research": return <FundResearchPage initialTab={inner} />;
    case "btopt": return <BacktestOptimizePage inner={inner} />;
    case "factorlab": return <FactorMinePage />;
    case "personal": return <PersonalPage />;
    case "paper": return <PaperPage inner={inner} />;
    case "signal": return <SignalPage />;
    case "attribution": return <AttributionPage />;
    case "datahealth": return <DataHealthPage />;
    case "timeline": return <DataTimelinePage />;
    case "pipeline": return <DataPipelinePage />;
    case "monitor": return <MonitorPage />;
    case "jobs": return <JobCenterPage />;
    case "auto": return <AutoResearchHubPage />;
    case "ask": return <LakeRedirect to={LAKE_URLS.ask} />;
    case "dc": return <LakeRedirect to={LAKE_URLS.dc} />;
    case "glance": return <LakeRedirect to={LAKE_URLS.glance} />;
    case "agent": return <AgentPortalPage cardId={id} />;
    case "approvals": return <ApprovalsPage />;
    default: return null;
  }
}

/** 应用骨架：左侧 4 入口导航 + 枢纽页（二级 Tab）。 */
const primary = [
  ["ask","问数","✦"],["desk","今日总览","▦"],["market","市场行情","⌁"],["rotation","行业轮动","◈"],
  ["equity","个股研究","⌕"],["personal","个人组合","◫"],["cards","策略库","▤"]
]
function Directory({sub,tspUrl,close}:{sub:string;tspUrl:string;close:()=>void}){
  const ref=useRef<HTMLDialogElement>(null)
  const [query,search]=useState("")
  const q=query.trim().toLowerCase()
  const groups=[...HUBS,{key:"help",label:"外部与帮助",tabs:[
    {key:tspUrl,label:"TSP 工作台"},{key:"/docs/architecture.html",label:"系统架构设计"},
    {key:"/docs/manual.html",label:"使用说明书"},{key:"/docs/methodology.html",label:"量化方法论"}
  ]}].map(g=>({...g,tabs:g.tabs.filter(t=>(g.label+t.label+t.key+(t.key==="paper"?"模拟组合":"")).toLowerCase().includes(q))})).filter(g=>g.tabs.length)
  function show(){search("");ref.current?.showModal();ref.current?.querySelector("input")?.focus()}
  useEffect(()=>{
    function key(e:KeyboardEvent){
      if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="k"){e.preventDefault();show()}
    }
    window.addEventListener("keydown",key)
    return ()=>window.removeEventListener("keydown",key)
  },[])
  return <><button className="all19" title="全部功能" aria-label="全部功能" onClick={show}><i>⊞</i><span>全部功能</span><kbd>⌘ K</kbd></button>
    <dialog className="dir19" ref={ref} aria-label="全部功能" onClick={e=>{if(e.target===ref.current)ref.current.close()}}>
      <div><header><input placeholder="搜索功能，例如 数据管道" aria-label="搜索功能" value={query} onChange={e=>search(e.target.value)}
        onKeyDown={e=>{if(e.key==="Enter"&&!e.nativeEvent.isComposing&&q)ref.current?.querySelector("a")?.click()}}/>
        <button onClick={()=>ref.current?.close()} aria-label="关闭目录">×</button></header>
        {!groups.length&&<p>未找到功能，请换个关键词。</p>}
        {groups.map(g=><section key={g.key}><b>{g.label}</b><div>{g.tabs.map(t=><a key={t.key} href={g.key==="help"?t.key:(g.key==="lake"?LAKE_URLS[t.key]:"#"+t.key)}
          target={g.key==="help"?"_blank":undefined} rel="noreferrer" aria-current={sub===t.key?"page":undefined}
          onClick={()=>{ref.current?.close();close()}}>{t.key==="strategy-overview"?"策略总览":t.key==="paper"?"模拟组合":t.label}</a>)}</div></section>)}
      </div>
    </dialog></>
}

export default function App() {
  const [{ hub, sub, id, inner }, setNav] = useState<Nav>(initialNav);
  const {mode,toggle}=useTheme()
  const ai=sub==="ai"
  const [handoff,send]=useState<Context31>()
  const [kept,keep]=useState<Nav>()
  const classic=ai?kept:{hub,sub,id,inner}
  const [back,remember]=useState("desk")
  const [started,visit]=useState(ai)
  useEffect(()=>{
    if(ai)visit(true)
    else {keep(["rotation","equity"].includes(sub)?{hub,sub,id,inner}:undefined);remember(sub+(id||inner?"/"+(id||0):"")+(inner?"/"+inner:""))}
    try{localStorage.setItem("quant.entry",ai?"ai":"classic")}catch{}
  },[ai,sub,id,inner])
  useEffect(()=>{
    const receive=(e:Event)=>send((e as CustomEvent<Context31>).detail)
    window.addEventListener("desk-handoff",receive)
    return ()=>window.removeEventListener("desk-handoff",receive)
  },[])
  const modes=<div className="dual-switch" aria-label="工作方式">
    <a href={"#"+(ai?back:sub)} aria-current={!ai?"page":undefined} onClick={e=>{if(!ai)e.preventDefault()}}>古法投研</a>
    <a href="#ai" onClick={()=>{if(!ai)send(pick(sub))}} aria-current={ai?"page":undefined}>✧ AI 投研</a>
  </div>
  const [compact,fold]=useState(false)
  const [drawer,open]=useState(false)
  useEffect(()=>{open(false)},[sub])
  // 地址栏 hash 跟随当前页：刷新不回首页、也方便存链接直达（如 /#wechat、/#cards/384）
  useEffect(() => {
    // inner 但无 id 时补一个 0 占位（如 #fund-research/0/holding）：
    // parseHash 里 Number("0") 不 > 0，会被当成「无 id」，但 inner 段能留下，
    // 这样「子页签直达」刷新后不丢。
    const want = id
      ? `${sub}/${id}${inner ? `/${inner}` : ""}`
      : inner ? `${sub}/0/${inner}` : sub;
    if (window.location.hash.replace(/^#/, "") !== want) {
      window.history.replaceState(null, "", `#${want}`);
    }
  }, [sub, id, inner]);

  // 跨页跳转：dispatch(new CustomEvent("quant-nav", { detail: { tab } }))，tab 可为新旧任意 tab 名
  useEffect(() => {
    const onNav = (e: Event) => {
      const detail = (e as CustomEvent<{ tab?: string; id?: number | null; inner?: string }>).detail;
      const t = detail?.tab;
      if (!t) return;
      const hit = findHub(t);
      if (hit) setNav({ ...hit, id: detail?.id ?? undefined, inner: detail?.inner });
    };
    window.addEventListener("quant-nav", onNav as EventListener);
    return () => window.removeEventListener("quant-nav", onNav as EventListener);
  }, []);

  // 地址栏 hash 反向驱动导航。
  // 之前只写了「导航 → hash」单向同步，没有反向监听：
  // 于是 `window.location.hash = "cards/2"` 这类跳转、页面里的 <a href="#...">、
  // 以及浏览器前进/后退，全都不生效 —— 看着有链接，点了没反应。
  // replaceState 不触发 hashchange，所以和我们自己写 hash 的那条不会打架。
  useEffect(() => {
    const onHash = () => {
      const raw = window.location.hash.replace(/^#/, "");
      const hit = parseHash(raw);
      if (!hit) return;
      setNav(hit);
      // 把旧 tab 名就地归一（#foreign-news → #news）。
      // 不能只靠「写 hash」那条副作用：它依赖 [sub,id,inner]，
      // 跳到的目标正好是当前页时状态没变、副作用不跑，地址栏就停在旧名上。
      const canonical = hit.id
        ? `${hit.sub}/${hit.id}${hit.inner ? `/${hit.inner}` : ""}`
        : hit.inner?hit.sub+"/0/"+hit.inner:hit.sub;
      if (raw !== canonical) {
        window.history.replaceState(null, "", `#${canonical}`);
      }
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const activeHub = HUBS.find((h) => h.key === hub)!;
  // TSP 是独立容器服务（:3018），菜单只负责开新窗口，不在平台内嵌。
  // localhost 常解析到 ::1，而容器只绑 IPv4 → 强制 127.0.0.1。
  const host = window.location.hostname || "127.0.0.1";
  const tspUrl = `http://${host === "localhost" ? "127.0.0.1" : host}:3018/`;

  return <>
    {(ai||started)&&<div hidden={!ai}>
      <Suspense fallback={<p>载入研究工作区…</p>}><Studio handoff={handoff} modes={modes} toggle={toggle} dark={mode==="dark"}/></Suspense>
    </div>}
    {classic&&<div style={ai?{display:"none"}:undefined} className={"terminal"+(compact?" compact":"")+(drawer?" drawer":"")}>
    {drawer&&<button className="v8-mask" aria-label="关闭菜单" onClick={()=>open(false)}/>}
    <div className="v8-side">
      <div className="v8-brand"><b>◩</b><strong>Quant Desk</strong><button aria-label="折叠导航" onClick={()=>fold(!compact)}>{compact?"›":"‹"}</button></div>
      <nav aria-label="常用功能">
        {primary.map(([key,label,icon])=><a key={key} href={key==="ask"?"/datacenter/#ask":"#"+key} title={label} aria-label={label} onClick={()=>open(false)} aria-current={sub===key?"page":undefined}><i>{icon}</i><span>{label}</span></a>)}
        <Directory sub={sub} tspUrl={tspUrl} close={()=>open(false)}/>
      </nav>
      <a href="#datahealth" title="数据健康" aria-label="数据健康" aria-current={sub==="datahealth"?"page":undefined} onClick={()=>open(false)}><i>◎</i><span>数据健康</span></a>
      <button className="v8-mode" onClick={toggle} aria-label="切换主题">{mode==="dark"?"☼":"☾"} <span>{mode==="dark"?"浅色模式":"暗色模式"}　·　V48</span></button>
    </div>
    <main>
      <div className="v8-top">
        <button aria-label="打开导航" onClick={()=>open(true)}>☰</button>
        <b>{activeHub.tabs.find(t=>t.key===sub)?.label}</b>
        <span className="hub-caption">{activeHub.label}</span>
        {modes}

      </div>
      <Suspense fallback={<div role="status" style={{padding:36}}>页面加载中…</div>}>
        <HubContent sub={classic.sub} id={classic.id} inner={classic.inner}/>
      </Suspense>
    </main>
  </div>}
  </>
}
