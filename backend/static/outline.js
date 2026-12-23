// The editor owns a draft only until an explicit local save.
let editing=null
function discardEdits(){
  if(!editing)return true
  if(busy||editing.dirty&&!confirm('大纲还有未保存的修改。放弃这些修改？'))return false
  finishEditing()
  return true
}
function finishEditing(){
  editing=null
  panel.classList.remove('editing')
  $('download').hidden=false
  $('reload').hidden=false
}
window.addEventListener('beforeunload',event=>{
  if(editing?.dirty){event.preventDefault();event.returnValue=''}
})
function editOutline(r,focusChapter=0){
  if(busy||current!==r||editing||progress?.confirmed)return
  const chapters=structuredClone(r.result.chapters)
  const local=r.mode==='demo'
  const draft=editing={dirty:false,key:null}
  let drag=null
  $('download').hidden=true
  $('reload').hidden=true
  panel.replaceChildren()
  content.replaceChildren()
  panel.classList.add('editing')
  const bar=node('div','',panel,'row')
  node('h2','编辑大纲',bar)
  const buttons=node('div','',bar,'editActions')
  const cancel=action(buttons,'取消',()=>{if(discardEdits())show(r)},'text')
  const save=action(buttons,local?'保存大纲':'另存本机副本',saveChanges,'primary')
  const message=node('p','',panel)
  message.setAttribute('role','status')
  const hint=local?'仅在本机保存，不消耗模型额度。':'修改会保存为本机副本，保留原报告，不发送给模型。'
  message.textContent=hint
  node('p','九章顺序固定。可修改标题，拖动或用箭头调整章内小节顺序，每章保留 1–20 节。',content,'editHelp')
  function changed(){
    draft.dirty=true
    draft.key=null
    message.className=''
    message.textContent='未保存 · '+hint
    save.disabled=false
  }
  save.disabled=true
  function field(parent,value,label,change){
    const input=node('input','',parent)
    input.type='text'
    input.value=value
    input.maxLength=160
    input.spellcheck=false
    input.autocomplete='off'
    input.setAttribute('aria-label',label)
    input.oninput=()=>{change(input.value);changed()}
    return input
  }
  const blocks=chapters.map((chapter,i)=>{
    const block=node('article','',content,'editChapter')
    const head=node('div','',block,'editHead')
    node('b',String(i+1).padStart(2,'0'),head)
    field(head,chapter.title,'第'+(i+1)+'章标题',v=>chapter.title=v)
    const list=node('div','',block)
    const add=action(block,'＋ 添加小节',()=>{
      chapter.items.push('')
      changed()
      draw(chapter.items.length-1)
    },'text addItem')
    function move(from,to){
      if(from===to||to<0||to>=chapter.items.length)return
      chapter.items.splice(to,0,chapter.items.splice(from,1)[0])
      changed()
      draw(to)
    }
    function draw(focus){
      list.replaceChildren()
      add.disabled=chapter.items.length>=20
      chapter.items.forEach((value,j)=>{
        const row=node('div','',list,'editItem')
        const label=(i+1)+'.'+(j+1)
        const grip=node('span','⠿',row,'grip')
        grip.title='拖动调整小节顺序'
        grip.draggable=true
        grip.ondragstart=e=>{
          drag={i,j}
          e.dataTransfer.effectAllowed='move'
          e.dataTransfer.setData('text/plain',label)
        }
        grip.ondragend=()=>{drag=null;list.querySelectorAll('.over').forEach(el=>el.classList.remove('over'))}
        row.ondragover=e=>{
          if(drag?.i===i){e.preventDefault();row.classList.add('over')}
        }
        row.ondragleave=()=>row.classList.remove('over')
        row.ondrop=e=>{
          e.preventDefault()
          row.classList.remove('over')
          if(drag?.i===i)move(drag.j,j)
          drag=null
        }
        node('span',label,row,'subIndex')
        const input=field(row,value,'小节 '+label,v=>chapter.items[j]=v)
        input.placeholder='输入小节标题'
        const tools=node('div','',row,'itemTools')
        for(const [text,name,delta] of [['↑','上移',-1],['↓','下移',1],['删除','删除',0]]){
          const btn=action(tools,text,()=>{
            if(delta)return move(j,j+delta)
            if(!chapter.items[j].trim()||confirm('删除小节 '+label+'？保存前可以取消本次编辑。')){
              chapter.items.splice(j,1)
              changed()
              draw(Math.min(j,chapter.items.length-1))
            }
          },delta?'shift':'remove')
          btn.setAttribute('aria-label',name+'小节 '+label)
          btn.title=name
          btn.disabled=delta?j+delta<0||j+delta>=chapter.items.length:chapter.items.length===1
        }
        if(j===focus)input.focus()
      })
    }
    draw()
    return block
  })
  blocks[focusChapter].scrollIntoView({block:'start'})
  blocks[focusChapter].querySelector('input').focus({preventScroll:true})
  function saveChanges(){
    const titles=new Set()
    for(const [i,ch] of chapters.entries()){
      const items=new Set()
      for(const [j,raw] of [ch.title,...ch.items].entries()){
        const value=raw.trim(),seen=j?items:titles
        if(!value||seen.has(value)){
          message.textContent='第 '+(i+1)+' 章'+(j?'的小节标题':'的章名')+(value?'重复。':'不能为空。')
          message.className='error'
          const input=blocks[i].querySelectorAll('input')[j]
          input.scrollIntoView({block:'center'})
          input.focus()
          return
        }
        seen.add(value)
      }
    }
    guard(async()=>{
      draft.key??=crypto.randomUUID()
      save.disabled=cancel.disabled=content.inert=true
      message.textContent='正在保存到本机…'
      try{
        const res=await api('/reports/'+r.id+'/outline',{revision:r.revision,chapters},{'Idempotency-Key':draft.key})
        const saved=await res.json()
        finishEditing()
        history.replaceState(null,'','#report/'+saved.id)
        show(saved)
        window.scrollTo(0,0)
        status(saved.id!==r.id?'本机副本已保存，原报告已保留。可继续编辑或确认离线演示。':saved.revision===r.revision?'大纲未变化。':'大纲已保存至本机，可继续编辑或确认离线演示。')
      }catch(e){
        message.textContent=e.message==='Failed to fetch'?'连接失败，修改仍在。请重试保存。':e.message
        message.className='error'
      }finally{
        save.disabled=cancel.disabled=content.inert=false
      }
    })
  }
}
