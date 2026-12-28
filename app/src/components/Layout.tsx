import {NavLink,Outlet,useLocation} from 'react-router-dom';
import {Activity,Box,Command,Download,LayoutDashboard,MessageSquare,Settings,Stethoscope,PanelLeftClose,PanelLeftOpen,Sparkles} from 'lucide-react';
import {useUI} from '../stores/ui';
const links=[['Overview','/',LayoutDashboard],['Model Explorer','/explorer',Box],['Installed Models','/installed',Command],['Downloads','/downloads',Download],['Chat Workspace','/chat',MessageSquare],['Hardware Monitor','/monitor',Activity]] as const;
const systemLinks=[['Settings','/settings',Settings],['Diagnostics','/diagnostics',Stethoscope]] as const;
const pageNames:Record<string,string>={'/':'Overview','/explorer':'Model Explorer','/installed':'Installed Models','/downloads':'Downloads','/chat':'Chat Workspace','/monitor':'Hardware Monitor','/settings':'Settings','/diagnostics':'Diagnostics'};
export default function Layout(){
 const {collapsed,toggle,toast}=useUI();const location=useLocation();const current=pageNames[location.pathname]||'Workspace';
 return <div className={'app-shell'+(collapsed?' is-collapsed':'')}>
  <aside className="sidebar"><div className="brand"><div className="brand-mark"><img src="/void-icon.png" alt="Void Engine icon"/></div>{!collapsed&&<div className="brand-copy"><div className="brand-name">VOID ENGINE</div><div className="version">LOCAL AI WORKSTATION</div></div>}</div>
   {!collapsed&&<div className="nav-label">WORKSPACE</div>}<nav className="primary-nav">{links.map(([label,path,Icon])=><NavLink key={path} to={path} end={path==='/'} className={({isActive})=>'nav-link'+(isActive?' active':'')} title={label}><Icon size={17}/>{!collapsed&&<span>{label}</span>}{!collapsed&&path==='/chat'&&<span className="nav-pill">LOCAL</span>}</NavLink>)}</nav>
   <div className="side-bottom">{!collapsed&&<div className="nav-label">PREFERENCES</div>}{systemLinks.map(([label,path,Icon])=><NavLink key={path} to={path} className={({isActive})=>'nav-link'+(isActive?' active':'')} title={label}><Icon size={17}/>{!collapsed&&<span>{label}</span>}</NavLink>)}
    <div className="sidebar-foot"><div className="status-line"><span className="dot good"/>{!collapsed&&<span>Local environment</span>}</div><button className="collapse-button" onClick={toggle} title={collapsed?'Expand sidebar':'Collapse sidebar'}>{collapsed?<PanelLeftOpen size={16}/>:<><PanelLeftClose size={16}/><span>Collapse sidebar</span></>}</button></div>
   </div>
  </aside>
  <main className="main"><div className="topbar"><div className="breadcrumb"><span>VOID ENGINE</span><i>/</i><strong>{current}</strong></div><div className="topbar-right"><span className="privacy-indicator"><span className="dot good"/> Local-first workspace</span><div className="topbar-avatar"><Sparkles size={15}/></div></div></div><div className="route-stage"><Outlet/></div></main>
  {toast&&<div className="toast"><span className="toast-mark">✓</span>{toast}</div>}
 </div>
}
