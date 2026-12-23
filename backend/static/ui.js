const $=id=>document.getElementById(id)
const desc=$('description'), content=$('content'), start=$('start')
const labels={name:'项目名称',client:'客户',location:'地点',scale:'规模',technology:'技术路线'}
const phases={draft:'待生成',running:'生成中',ready:'大纲待确认',failed:'未成功'}
let current=null, busy=false
const source=r=>({real:'百炼 Qwen-Plus',aihubmix:'Qwen-Plus',demo:'离线示例'})[r.mode]
let saveKey=null, pageSize=12, visible=pageSize, listSeq=0
const reportName=$('reportName')
const localHint='自填项目仅保存在本机。'
const phase=r=>r.writing||(r.mode==='demo'&&r.status==='draft'?'已保存至本机':phases[r.status])
function notice(text,style=''){
  $('notice').textContent=text
  $('notice').className=style
}
function node(tag,value,parent,style){
  const n=document.createElement(tag)
  n.textContent=value
  if(style)n.className=style
  parent.append(n)
  return n
}
function status(text,failed=false){
  $('status').textContent=text
  $('status').className=failed?'error':''
}
async function api(url,data,headers={}){
  const res=await fetch('/api/v1'+url,data?{method:'POST',headers:{'Content-Type':'application/json','X-Local-UI':'1',...headers},body:JSON.stringify(data)}:{})
  if(!res.ok)throw Error((await res.json()).error.message)
  return res
}
async function guard(action){
  if(busy)return
  busy=true
  const controls=[start,desc,reportName,$('refresh'),$('more'),$('back'),$('reload')]
  for(const el of controls)el.disabled=true
  try{await action()}catch(e){
    const msg=e.message==='Failed to fetch'?'本机服务连接失败，请重新启动后重试。':e.message
    if(current)status(msg,true)
    else notice(msg,'error')
  }finally{
    busy=false
    for(const el of controls)el.disabled=false
    start.textContent='创建报告'
  }
}
function show(r){
  closeChapters()
  current=r
  $('home').hidden=true
  $('paper').hidden=false
  $('title').textContent=r.name==='未命名报告'&&r.result?r.result.info.name:r.name
  content.replaceChildren()
  $('download').hidden=!r.result
  const local=r.mode==='demo'&&r.status==='draft'
  status(local?'已保存至本机 · 未调用模型':source(r)+'　/　'+phases[r.status]+(r.result?'　/　9 章':r.error?' · '+r.error:''),r.status==='failed')
  if(!r.result){
    node('h3','项目描述',content)
    node('p',r.description,content,'description')
    if(r.status==='running')node('p','生成中，请稍后刷新查看。',content)
    if(['draft','failed'].includes(r.status)){
      const button=node('button',r.mode==='demo'?'预览离线演示大纲（仅本机）':'继续生成大纲（按量计费）',content,'soft')
      button.onclick=()=>guard(async()=>{if(!confirmGeneration(r))return;try{await generate(r)}finally{await recent()}})
    }
    return
  }
  loadChapters(r)
  const dl=node('dl','',content)
  for(const [k,label] of Object.entries(labels)){
    node('dt',label,dl)
    const v=r.result.info[k]
    node('dd',v,dl,v==='待补充'?'missing':'')
  }
  r.result.chapters.forEach((chapter,i)=>{
    const block=node('article','',content), heading=node('h3','',block)
    node('b','0'+(i+1),heading)
    node('span',chapter.title,heading)
    const ul=node('ul','',block)
    for(const item of chapter.items)node('li',item,ul)
  })
}
async function recent(){
  const seq=++listSeq
  const reports=[]
  // Fetch one extra item so the last page never shows an empty "more" action.
  while(reports.length<=visible){
    const limit=Math.min(50,visible+1-reports.length)
    const batch=await (await api('/reports?offset='+reports.length+'&limit='+limit)).json()
    if(seq!==listSeq)return
    reports.push(...batch)
    if(batch.length<limit)break
  }
  const list=$('recent')
  list.replaceChildren()
  $('more').hidden=reports.length<=visible
  for(const r of reports.slice(0,visible)){
    const item=node('div','',list,'entry')
    const bar=node('div','',item,'row')
    const meta=node('div','',bar,'meta')
    node('strong',r.name,meta)
    node('span',(r.mode==='demo'&&r.status==='ready'?'离线演示 · ':'')+phase(r),meta,'tag '+(r.writing==='内容已生成'?'done':r.status))
    node('time',r.created.slice(0,16),meta)
    const b=node('button','打开',bar)
    b.onclick=()=>guard(async()=>{
      const report=await (await api('/reports/'+r.id)).json()
      history.pushState(null,'','#report/'+r.id)
      show(report)
      window.scrollTo(0,0)
    })
    node('p',r.description,item)
  }
  if(!reports.length)list.textContent='还没有报告。创建后可以在这里查看。'
}
function confirmGeneration(r){
  if(r.mode==='aihubmix'&&!confirm('确认将以下示例项目发送至 AIHubMix？数据可能经境外处理。按量计费，最多尝试两次，合计预留不超过 0.40 元。\n\n'+r.description))return false
  if(r.mode==='real'&&!confirm('仅限公开且已脱敏、有权提供的内容。确认将以下描述发送至北京百炼？厂商依法存储调用数据，按量计费，最多自动重试一次。预算上限 5 元/份、100 元/月。\n\n'+r.description))return false
  return true
}
async function generate(r){
  $('download').hidden=true
  content.replaceChildren()
  status(source(r)+'　/　正在提取项目信息…')
  const pre=node('pre','',content)
  const res=await api('/reports/'+r.id+'/generate',{consent:r.mode!=='demo',allow_cross_border:r.mode==='aihubmix'})
  let buffer='',raw='',finished=false
  for await(const part of res.body.pipeThrough(new TextDecoderStream())){
    buffer+=part
    const events=buffer.split('\n\n')
    buffer=events.pop()
    for(const e of events){
      const [kind,line]=e.split('\n')
      const val=JSON.parse(line.slice(6))
      if(kind==='event: chunk'){
        raw=val.reset?'':raw+val.text
        status(source(r)+'　/　'+(val.reset?'重新尝试中…':'正在生成大纲…'))
        pre.textContent=raw.includes('\n')?raw.slice(raw.indexOf('\n')+1):'正在梳理项目条件…'
      }else if(kind==='event: done'){finished=true;show(val)}
      else if(kind==='event: error'){
        finished=true
        show(await (await api('/reports/'+r.id)).json())
        status(val.error.message+' · '+val.error.code,true)
      }
    }
  }
  if(!finished)throw Error('连接中断，请刷新查看已保存的任务。')
}
$('create').oninput=()=>{
  saveKey=null
  desc.setCustomValidity('')
  $('count').textContent=desc.value.length+' / 2000'
  notice(localHint)
}
$('create').onsubmit=e=>{
  e.preventDefault()
  if(!desc.value.trim()){
    desc.setCustomValidity('请先填写项目描述。')
    desc.reportValidity()
    return
  }
  guard(async()=>{
    start.textContent='正在保存…'
    saveKey??=crypto.randomUUID()
    const body={description:desc.value.trim(),name:reportName.value.trim()}
    const r=await (await api('/local-reports',body,{'Idempotency-Key':saveKey})).json()
    saveKey=null
    $('create').reset()
    $('count').textContent='0 / 2000'
    visible=pageSize
    notice('「'+r.name+'」已保存至本机。','saved')
    try{await recent()}catch{notice('已保存至本机。列表加载失败，请点击刷新。','error')}
  })
}
$('refresh').onclick=()=>guard(async()=>{await recent();notice(localHint)})
$('more').onclick=()=>guard(async()=>{visible+=pageSize;await recent()})
$('reload').onclick=()=>guard(async()=>show(await (await api('/reports/'+current.id)).json()))
$('back').onclick=()=>{
  history.replaceState(null,'',location.pathname)
  navigate()
}
function navigate(){
  if(!discardEdits()){
    history.replaceState(null,'','#report/'+current.id)
    return
  }
  const match=location.hash.match(/^#report\/([a-f0-9]{32})$/)
  if(match){
    guard(async()=>show(await (await api('/reports/'+match[1])).json()))
  }else{
    closeChapters()
    current=null
    $('paper').hidden=true
    $('home').hidden=false
    guard(recent)
  }
}
window.addEventListener('popstate',navigate)
$('download').onclick=()=>{
  const r=current
  if(!r?.result)return
  const clean=s=>s.replace(/([\\`*_{}[\]()<>#+!|~-])/g,'\\$1')
  const heading=r.mode==='demo'&&r.name!=='未命名报告'?clean(r.name)+' · 大纲':'氢能可研报告大纲'
  const lines=['# '+heading,'',source(r),'']
  for(const [k,l] of Object.entries(labels))lines.push('- '+l+'：'+clean(r.result.info[k]))
  r.result.chapters.forEach((c,i)=>lines.push('','## '+(i+1)+' '+c.title,'',...c.items.map(v=>'- '+clean(v))))
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([lines.join('\n')],{type:'text/markdown;charset=utf-8'}))
  a.download='九章大纲-'+(r.mode==='demo'?'离线演示-':'')+r.id.slice(0,8)+'.md'
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
window.addEventListener('DOMContentLoaded',navigate)
