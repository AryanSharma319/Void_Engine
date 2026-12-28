import {ReactNode} from 'react';
import {LoaderCircle,AlertCircle,RefreshCw} from 'lucide-react';
export function PageHeader({title,subtitle,actions}:{title:string;subtitle:string;actions?:ReactNode}){return <div className="header"><div><div className="eyebrow">VOID ENGINE / LOCAL WORKSPACE</div><h1 className="title">{title}</h1><p className="subtitle">{subtitle}</p></div>{actions&&<div className="toolbar">{actions}</div>}</div>}
export function Loading(){return <div className="grid grid-2"><div className="skeleton"/><div className="skeleton"/></div>}
export function ErrorBox({error,retry}:{error:string;retry?:()=>void}){return <div className="card" style={{display:'flex',gap:12,alignItems:'center'}}><AlertCircle color="#f87171"/><div style={{flex:1}}><div className="card-title">Something went wrong</div><div className="small muted" style={{marginTop:4}}>{error}</div></div>{retry&&<button className="btn" onClick={retry}><RefreshCw size={13}/> Retry</button>}</div>}
export function Empty({title,body,icon}:{title:string;body:string;icon?:ReactNode}){return <div className="empty">{icon||<LoaderCircle size={22}/>}<h3>{title}</h3><div className="small">{body}</div></div>}
export function fmtBytes(n?:number|null){if(n==null)return '—';if(n===0)return '0 B';const u=['B','KB','MB','GB','TB'];let i=0,v=n;while(v>=1024&&i<u.length-1){v/=1024;i++}return `${v.toFixed(i===0?0:1)} ${u[i]}`}
export function Badge({children,tone=''}:{children:ReactNode;tone?:string}){return <span className={'badge '+tone}>{children}</span>}
