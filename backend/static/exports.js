function bookPath(r){return '/reports/'+r.id}
function renderBook(data,container){
  node('h3',data.report_title||data.info.name+'可行性研究报告',container)
  node('small',data.label.replace('虚构样例初稿','内置项目初稿')+'　·　9 章　·　正文 '+data.characters+' 字',container)
  for(const ch of data.chapters){
    const section=node('article','',container)
    node('h3','第 '+ch.n+' 章　'+ch.title,section)
    node('small','版本 '+ch.version,section)
    renderText(section,ch.paragraphs,ch.items)
  }
}
function downloads(r,meta){
  return api(bookPath(r)+'/exports/'+meta.id).then(async res=>{
    const link=document.createElement('a')
    link.download=meta.filename
    link.href=URL.createObjectURL(await res.blob())
    link.click()
    setTimeout(()=>URL.revokeObjectURL(link.href),5000)
  })
}
function bookControls(r,data){
  const bar=node('div','',panel,'controls')
  if(data.completed===9){
    action(bar,view==='full'?'返回逐章':'查看全文',()=>guard(async()=>{
      if(view==='full'){view='body';renderChapters(r,data);return}
      const book=await (await api(bookPath(r)+'/fulltext')).json()
      if(r!==current)return
      if(book.chapters.some((ch,i)=>data.chapters[i].version!==ch.version))throw Error('版本已更新，请先刷新。')
      view='full';renderChapters(r,data)
      renderBook(book,node('div','',panel,'fulltext'))
    }))
    action(bar,'导出 Word',()=>guard(async()=>{
      if(!confirm(r.result.info.name+'\n导出当前九章初稿为 .docx？\n不改写正文，不计入采纳，不产生模型费用。'))return
      const meta=await (await api(bookPath(r)+'/exports',{confirmed:true,versions:data.chapters.map(c=>c.version)})).json()
      history.replaceChildren()
      await downloads(r,meta)
      status('Word 已生成，已请求浏览器下载。可从“导出记录”重新下载。')
    }),'solid')
  }
  action(bar,'导出记录',()=>guard(async()=>{
    if(history.childElementCount){history.replaceChildren();return}
    const rows=await (await api(bookPath(r)+'/exports')).json()
    if(!rows.length)node('small','还没有导出文件。',history)
    for(const item of rows){
      const block=node('article','',history)
      node('b',item.filename,block)
      const same=item.versions.every((v,i)=>v===data.chapters[i].version)
      node('small',item.created+'　·　'+item.characters+' 字　·　'+(same?'与当前版本相同':'历史快照'),block)
      action(block,'重新下载',()=>guard(()=>downloads(r,item)),'text')
    }
  }))
  const history=node('div','',panel,'exports')
}
