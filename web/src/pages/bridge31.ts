export type Context31={period38?:number;page:string;prompt:string;label:string;day?:string;historical?:boolean}
let current:Context31|undefined
export function offer(x:Context31){
  current=x
  return ()=>{if(current===x)current=undefined}
}
export function pick(page:string){
  return current?.page===page?{...current}:undefined
}
export const industries31=["农林牧渔", "基础化工", "钢铁", "有色金属", "电子", "汽车", "家用电器", "食品饮料", "纺织服饰", "轻工制造", "医药生物", "公用事业", "交通运输", "房地产", "商贸零售", "社会服务", "银行", "非银金融", "综合", "建筑材料", "建筑装饰", "电力设备", "机械设备", "国防军工", "计算机", "传媒", "通信", "煤炭", "石油石化", "环保", "美容护理"]
export function premise(text:string,change:number|null|undefined,n:number){
  if(change==null||!Number.isFinite(change)||/相比|跑赢|跑输|相对|比上|排名|是否|有没有|如果|假如/.test(text))return ""
  const up=/走强|上涨|大涨|上升|领涨/.test(text)
  const down=/走弱|下跌|大跌|领跌/.test(text)
  if(up===down||(!/为何|为什么|原因|怎么会|缘何/.test(text)))return ""
  const actual=change===0?"持平":(change>0?"上涨":"下跌")+Math.abs(change*100).toFixed(2)+"%"
  if(up?change<=0:change>=0)return "先核对前提。近 "+n+" 日实际"+actual+"，不支持按"+(up?"上涨":"下跌")+"解释。相对强弱还需指定基准。"
  return "近 "+n+" 日实际"+actual+"。涨跌和排名只能说明表现，尚不能确定原因。"
}

export function ask31(page:string,explicit?:Context31){
  window.dispatchEvent(new CustomEvent("desk-handoff",{detail:explicit??pick(page)}))
  location.hash="ai"
}
