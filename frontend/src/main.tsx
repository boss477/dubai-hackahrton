import React,{useState,useEffect} from 'react'
import {createRoot} from 'react-dom/client'
import {Layers,Folder,Archive,House,Files,ListChecks,Route,GitBranch,SquareCheck,History,Printer,Settings,Menu} from 'lucide-react'
import {Project} from './Project'
import {ProjectLibrary} from './features/ProjectLibrary'
import './product.css'
const pages = [
 ['overview','Overview',House],['workspace','Drawings',Files],['dna','Requirements',ListChecks],
 ['impact','Impact analysis',Route],['alternatives','Alternatives',GitBranch],['coordination','Issues',SquareCheck],
 ['memory','History',History],['report','Reports',Printer],['settings','Settings',Settings]
] as const
class Boundary extends React.Component<React.PropsWithChildren,{failed:boolean}>{
 state={failed:false}
 static getDerivedStateFromError(){return {failed:true}}
 render(){return this.state.failed?<section role="alert"><h2>Unable to display this view</h2><button className="pl-btn" onClick={()=>location.reload()}>Reload</button></section>:this.props.children}
}
function App(){
 const [path,route]=useState(location.hash),[small,toggle]=useState(false)
 useEffect(()=>{const change=()=>{route(location.hash);window.scrollTo(0,0)};window.addEventListener('hashchange',change);return()=>window.removeEventListener('hashchange',change)},[])
 const [,id,tab='overview']=path.split('/')
 const archive=path==='#archive'
 const title=id?pages.find(p=>p[0]===tab)?.[1]:archive?'Archive':'Projects'
 return <div className={'product '+(small?'compact':'')}>
 <aside className="rail"><a href="#projects" className="logo" aria-label="Plotline"><Layers size={30}/><span>Plotline</span></a>
 <nav><a href="#projects" title="Projects" className={!id&&!archive?'active':''}><Folder/><span>Projects</span></a>
 {!id?<a href="#archive" title="Archive" className={archive?'active':''}><Archive/><span>Archive</span></a>:<><hr/>{pages.map(([key,name,Icon])=><a key={key} title={name} className={key===tab?'active':''} href={'#/'+id+'/'+key}><Icon/><span>{name}</span></a>)}</>}</nav></aside>
 <div className="stage"><header className="crumb"><button aria-label="Toggle navigation" onClick={()=>toggle(!small)}><Menu/></button><a href="#projects">Workspace</a> / <strong>{title}</strong>{id&&tab!=='workspace'&&<a className="pl-btn" style={{marginLeft:'auto'}} href={'#/'+id+'/workspace'}>Drawings</a>}</header>
 <main><Boundary key={path}>{id?<Project key={id} id={id} tab={tab} setTab={name=>location.hash='/'+id+'/'+name}/>:<ProjectLibrary key={path} archived={archive}/>}</Boundary></main></div></div>
}
createRoot(document.getElementById('root')!).render(<App/>)
