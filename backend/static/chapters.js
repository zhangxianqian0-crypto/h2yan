// The chapter queue belongs to the server. Navigation only cancels polling.
const panel=$('chapterPanel')
let ticket=0,timer,selected=1,view='body',progress=null
function closeChapters(){
  ticket++
  clearTimeout(timer)
  panel.hidden=true
  panel.replaceChildren()
  content.hidden=false
  selected=1;view='body';progress=null
}
function endpoint(r){return '/reports/'+r.id+'/chapters'}
async function loadChapters(r){
  const seq=++ticket
  try{
    const data=await (await api(endpoint(r))).json()
    if(seq!==ticket||r!==current)return
    if(!progress||JSON.stringify(progress)!==JSON.stringify(data)){
      renderChapters(r,data)
      if(data.confirmed)await recent()
    }
    if(seq===ticket&&data.chapters.some(c=>['running','queued'].includes(c.state))){
      timer=setTimeout(()=>loadChapters(r),850)
    }
  }catch(e){if(seq===ticket)status('无法读取最新进度，请点上方刷新。',true)}
}
function action(parent,label,cb,style='soft'){
  const b=node('button',label,parent,style)
  b.type='button'
  b.onclick=cb
  return b
}
function submitWork(r,suffix,body,description,count=0){
  if(busy||current!==r)return
  const hub=r.mode==='aihubmix'
  if(count){
    const fee=r.mode==='demo'?'离线演示，不产生费用。':
      (hub?'仅将内置虚构项目字段、大纲和已完成章节标题发给 AIHubMix，可能经境外处理。':'仅限已授权的脱敏项目。提取字段、大纲和已完成章节标题将发给北京百炼。')+
      '最多 '+count+' 次请求，合计预留 '+(count*(hub?.20:.12)).toFixed(2)+' 元。'
    if(!confirm(r.result.info.name+'\n'+description+'\n'+fee+'\n不发送前章正文。'))return
    body.consent=r.mode!=='demo'
    body.allow_cross_border=hub
  }
  guard(async()=>{
    ticket++;clearTimeout(timer)
    try{
      const result=await (await api(endpoint(r)+suffix,body)).json()
      if(r!==current)return
      if(body.action==='next')selected=Math.min(selected+1,9)
      if(suffix==='/confirm')selected=1
      view='body'
      renderChapters(r,result)
      await recent()
    }finally{
      if(current===r)timer=setTimeout(()=>loadChapters(r),350)
    }
  })
}
function renderText(parent,paragraphs,items){
  paragraphs.forEach((text,i)=>{
    const section=node('div','',parent,'paragraph')
    node('h4',items[i],section)
    node('p',text,section)
  })
}
function renderChapters(r,data){
  progress=data
  panel.hidden=false;panel.replaceChildren()
  content.hidden=!!data.confirmed&&view!=='outline'
  if(!data.confirmed){
    const bar=node('div','',panel,'reviewBar')
    const intro=node('div','',bar)
    node('h2','核对大纲',intro)
    node('small','可修改标题、增删小节或调整顺序。',intro)
    action(bar,'编辑大纲',()=>editOutline(r),'soft editLink')
    content.querySelectorAll('article h3').forEach((h,i)=>{
      const b=action(h,'编辑',()=>editOutline(r,i),'text')
      b.setAttribute('aria-label','编辑第'+(i+1)+'章')
    })
    let simulate
    if(r.mode==='demo' && new URLSearchParams(location.search).has('debug')){
      const label=node('label','',panel,'trial')
      simulate=node('input','',label);simulate.type='checkbox';simulate.id='simulate'
      label.append('模拟第四章失败，验证其他章节继续生成')
    }
    const btn=action(panel,r.mode==='demo'?'确认大纲并生成离线演示正文 →':'确认大纲并生成九章正文 →',()=>submitWork(r,'/confirm',{confirmed:true,revision:r.revision,simulate_failure:!!simulate?.checked},'确认当前九章大纲并开始生成正文？',9),'primary')
    btn.id='approve'
    return
  }
  const active=data.chapters.find(c=>c.state==='running')
  const pending=data.chapters.filter(c=>c.state==='queued'||c.state==='running')
  const failures=data.failed?'　·　'+data.failed+' 章失败':''
  const summary=active?'正在生成第 '+active.n+' 章 · '+active.title:pending.length?'排队中':data.failed?'内容生成中，请处理失败章':'内容已生成'
  status(source(r)+'　/　'+summary+failures)
  const row=node('div','',panel,'row')
  node('b','完成 '+data.completed+' / 9',row)
  node('span','已采纳 '+data.adopted+' / 9'+(data.rate===null?'':'　'+(data.rate*100).toFixed(1)+'%'),row,'stat')
  action(row,view!=='outline'?'查看大纲':'返回正文',()=>{view=view!=='outline'?'outline':'body';renderChapters(r,data)},'text')
  const bar=node('progress','',panel);bar.max=9;bar.value=data.completed
  const unstarted=data.chapters.filter(c=>c.error==='NOT_STARTED').length
  if(unstarted&&!pending.length)action(panel,'继续未开始的 '+unstarted+' 章',()=>submitWork(r,'/resume',{},'继续尚未发起请求的章节？',unstarted))
  bookControls(r,data)
  if(view!=='body')return
  const nav=node('div','',panel,'numbers')
  data.chapters.forEach(c=>{
    const b=action(nav,String(c.n).padStart(2,'0')+(c.accepted?' ✓':c.error?' !':''),()=>{selected=c.n;renderChapters(r,data)},c.state+(c.n===selected?' chosen':''))
    b.title=c.title
    b.setAttribute('aria-label','第'+c.n+'章 '+c.title)
  })
  const c=data.chapters[selected-1]
  const block=node('div','',panel,'chapter')
  node('h3','第 '+c.n+' 章　'+c.title,block)
  const items=r.result.chapters[c.n-1].items
  const states={queued:'等待生成',running:'正在撰写，完成后显示整章',done:'已生成',failed:'生成失败'}
  node('small',states[c.state]+(c.version?'　·　版本 '+c.version+(c.accepted?'　·　已采纳':'　·　待核对'):'')+'　·　大纲确认于 '+data.confirmed,block)
  const controls=node('div','',block,'controls')
  if(c.error){
    const reasons={DEMO_FAILURE:'已按演示设置模拟失败',BUDGET:'已触发预算上限',UNSETTLED:'上一笔用量待核，请先核对账单',INTERRUPTED:'服务中断，请先核对上次用量',NOT_STARTED:'尚未开始，点击上方继续',FORMAT:'正文结构不合格',QUALITY:'段落数量或内容不合格',UNGROUNDED:'出现未提供的数值',TIMEOUT:'模型请求超时',REFERENCE:'来源不可核实',AUTH:'生成服务不可用，请联系管理员'}
    node('p',(reasons[c.error]||'本章未通过')+' · '+c.error+(c.version?'。下方保留上一版。':''),block,'warning')
  }
  if(c.version&&['done','failed'].includes(c.state)){
    if(!c.accepted)action(controls,'确认采纳',()=>submitWork(r,'/'+c.n+'/accept',{version:c.version,action:'confirm'}),'solid')
    if(c.n<9)action(controls,c.accepted?'下一章 →':'采纳并看下一章 →',()=>{
      if(!c.accepted)submitWork(r,'/'+c.n+'/accept',{version:c.version,action:'next'})
      else {selected++;renderChapters(r,data)}
    })
  }
  if(!pending.length&&c.error!=='NOT_STARTED'){
    action(controls,c.error?'重试本章':'重新生成本章',()=>submitWork(r,'/'+c.n+'/retry',
      {attempt:c.attempt,rewrite:!!c.version},'只重新生成第 '+c.n+' 章？'+(c.version?'新的正文成功后需重新采纳，旧版可回看。':''),1))
  }
  if(c.version>1){
    const history=node('div','',block)
    action(controls,'历史版本',()=>guard(async()=>{
      if(history.childElementCount){history.replaceChildren();return}
      const versions=await (await api(endpoint(r)+'/'+c.n+'/versions')).json()
      versions.slice(1).forEach(v=>{
        const det=node('details','',history)
        node('summary','版本 '+v.version+'　'+v.created,det)
        renderText(det,v.paragraphs,items)
      })
    }))
  }
  if(!c.version){
    node('small','本章写作要点',block)
    const list=node('ul','',block)
    for(const item of items)node('li',item,list)
  }else renderText(block,c.paragraphs,items)
}
