// DSH inherited tools are intersected across masks. Never leave a permissive
// interval while MCP registers. Missing tools remain inaccessible.
export const inject = ['tools']

export function apply(ctx, config) {
  const allow = config?.allow
  if (!Array.isArray(allow) || !allow.length || !allow.every(x=>typeof x==="string" && x))
    throw new Error("tool-guard: invalid allow list")
  ctx.effect(()=>{
    let release=ctx.tools.restrict({allow:[]})
    let timer,attempts=0,closed=false
    let enabled=[]
    function sync(){
      if(closed)return
      const ready=[]
      for(const name of new Set(allow)){
        try{
          const dispose=ctx.tools.restrict({allow:[name]})
          dispose()
          ready.push(name)
        }catch(e){
          if(!/unknown (global|inherited) tool/i.test(String(e))){
            ctx.logger?.warn?.('tool-guard: cannot verify tool scope, keeping current mask')
            return
          }
        }
      }
      if(ready.length>enabled.length){
        const next=ctx.tools.restrict({allow:ready})
        release()
        release=next
        enabled=ready
      }
      if(ready.length<new Set(allow).size){
        if(++attempts<75)timer=setTimeout(sync,400)
        else ctx.logger?.warn?.('tool-guard: some MCP tools unavailable, keeping verified subset')
      }
    }
    sync()
    return ()=>{closed=true;clearTimeout(timer);release()}
  })
}
