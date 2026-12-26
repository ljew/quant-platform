export function sessionTime(date:Date){
  const stamp=new Date(date.getTime()+8*3600000).toISOString()
  const clock=stamp.slice(11,16)
  return {day:stamp.slice(0,10),clock,phase:clock<"09:30"?"盘前":clock<"15:00"?"盘中":"盘后"}
}
export function breadth(values:number[]){
  const counts=[0,0,0,0,0,0,0]
  for(const x of values)counts[x<-.1?0:x<-.05?1:x<0?2:x===0?3:x<.05?4:x<.1?5:6]++
  return counts
}
export function movement(rank:number|null,delta:number|null){
  if(rank==null||delta==null)return ""
  if(rank<=5&&rank+delta>5)return "进入前五"
  if(rank>5&&rank+delta<=5)return "退出前五"
  return ""
}
