import React,{useState,useEffect} from 'react'
import {api} from './api'
import type {V2Event,V2Workspace} from './types'

export function Activity({workspace,open}:{workspace:V2Workspace;open:(id:string,title:string,page:number)=>void}){
  const [query,search]=useState('')
  const [offset,move]=useState(0)
  const [events,setEvents]=useState<V2Event[]>([])
  const [status,setStatus]=useState('')
  const [retry,refresh]=useState(0)
  useEffect(()=>{
    const controller=new AbortController()
    setStatus('Loading activity…')
    const timer=setTimeout(async()=>{
      try {
        const rows=await api<V2Event[]>('/api/v2/projects/'+workspace.project.id+'/activity?search='+encodeURIComponent(query)+'&offset='+offset,{signal:controller.signal})
        if(!controller.signal.aborted){setEvents(rows);setStatus('')}
      }catch{if(!controller.signal.aborted)setStatus('Could not load activity.')}
    },150)
    return ()=>{clearTimeout(timer);controller.abort()}
  },[query,offset,workspace.project.id,workspace.events,retry])
  return <section className="panel">
    <h2>Project activity</h2>
    <input type="search" placeholder="Search activity" aria-label="Search activity" value={query} onChange={e=>{search(e.target.value);move(0)}}/>
    {status?<p role="status">{status} {status.startsWith('Could')&&<button onClick={()=>refresh(retry+1)}>Retry</button>}</p>:<>
      {!events.length&&<p>No matching activity.</p>}
      {events.slice(0,50).map(event=>{
        const doc=workspace.documents.find(d=>event.metadata.document_id?d.id===event.metadata.document_id:!!event.metadata.revision_id&&d.revision_id===event.metadata.revision_id&&d.role==='drawing')
        return <article key={event.id}><p><strong>{event.detail}</strong> · {event.actor} · {event.created_at}
          {doc&&<button onClick={()=>open(doc.id,doc.title,doc.selected_page||1)}>Open {doc.title}</button>}</p></article>
      })}
      {offset>0&&<button onClick={()=>move(offset-50)}>Previous</button>}
      {events.length>50&&<button onClick={()=>move(offset+50)}>Next</button>}
    </>}
  </section>
}
