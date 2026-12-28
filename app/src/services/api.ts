import type {Hardware,Model,InstalledModel,Runtime,Settings,Conversation,Message,DownloadJob} from '../types';
const BASE_KEY='void.apiBase';
let token:string|undefined;
async function getToken():Promise<string>{
  if(token)return token;
  let lastError:unknown;
  // Tauri starts the backend sidecar just before the webview loads. Retry briefly
  // so the first screen does not fail simply because Uvicorn is still binding.
  for(let attempt=0;attempt<40;attempt++){
    try{
      const response=await fetch(`${getBase()}/session`,{cache:'no-store'});
      if(response.ok){
        const payload=await response.json();
        if(typeof payload.token==='string' && payload.token){
          token=payload.token;
          return token;
        }
      }
      lastError=new Error(`Backend session endpoint returned ${response.status}`);
    }catch(error){
      lastError=error;
    }
    await new Promise<void>(resolve=>window.setTimeout(resolve,500));
  }
  const detail=lastError instanceof Error?lastError.message:'connection timeout';
  throw new Error(`Void backend did not become ready: ${detail}`);
}
export const getBase=()=>localStorage.getItem(BASE_KEY)||'http://127.0.0.1:8000';
export const setBase=(v:string)=>{token=undefined;localStorage.setItem(BASE_KEY,v.replace(/\/$/,''));};
async function request<T>(path:string,init:RequestInit={}):Promise<T>{
  const session=await getToken();
  const headers=new Headers(init.headers);headers.set('X-Void-Token',session);if(init.body && !(init.body instanceof FormData))headers.set('Content-Type','application/json');
  const response=await fetch(`${getBase()}${path}`,{...init,headers});
  if(!response.ok){let detail:any;try{detail=await response.json()}catch{detail=await response.text()}throw new Error(typeof detail?.detail==='string'?detail.detail:detail?.detail?.message||detail?.message||`Request failed (${response.status})`);}
  if(response.status===204)return undefined as T;
  return response.json();
}
const get=<T,>(p:string)=>request<T>(p);
const post=<T,>(p:string,b?:unknown)=>request<T>(p,{method:'POST',body:b===undefined?undefined:JSON.stringify(b)});
const patch=<T,>(p:string,b:unknown)=>request<T>(p,{method:'PATCH',body:JSON.stringify(b)});
const del=<T,>(p:string)=>request<T>(p,{method:'DELETE'});
export const api={
 health:()=>fetch(`${getBase()}/health`).then(r=>{if(!r.ok)throw new Error('Backend unavailable');return r.json()}),
 capabilities:()=>get<any>('/capabilities'),
 hardware:()=>get<Hardware>('/hardware/'),
 diagnostics:()=>get<any>('/diagnostics'),
 monitor:()=>get<any>('/monitoring'),
 runtime:()=>get<Runtime>('/runtime/status'),
 startRuntime:(body:{model_id:string;context_size?:number;threads?:number;gpu_layers?:number})=>post<Runtime>('/runtime/start',body),
 stopRuntime:()=>post<any>('/runtime/stop'),
 settings:async()=> (await get<{settings:Settings}>('/settings')).settings,
 saveSettings:async(s:Partial<Settings>)=>(await patch<{settings:Settings}>('/settings',s)).settings,
 discover:(search:string,limit=10)=>get<Model[]>(`/models/discover?limit=${limit}${search?`&search=${encodeURIComponent(search)}`:''}`),
 recommendations:(search:string,limit=20)=>get<any>(`/models/recommendations/discover?limit=${limit}${search?`&search=${encodeURIComponent(search)}`:''}`),
 catalogue:(id:string)=>get<Model>(`/models/catalogue/${id.split('/').map(encodeURIComponent).join('/')}`),
 installed:async()=> (await get<{models:InstalledModel[]}>('/models/installed')).models,
 download:(body:any)=>post<any>('/models/download',body),
 downloadStatus:(id:string)=>get<DownloadJob>(`/models/download/${id}`),
 cancelDownload:(id:string)=>post<any>(`/models/download/${id}/cancel`),
 importModel:(path:string,name?:string)=>post<InstalledModel>('/models/import',{path,name}),
 uninstall:(id:string)=>del<any>(`/models/${encodeURIComponent(id)}`),
 conversations:async()=> (await get<{conversations:Conversation[]}>('/conversations')).conversations,
 createConversation:(title='New conversation')=>post<Conversation>('/conversations',{title}),
 conversation:(id:number)=>get<Conversation&{messages:Message[]}>(`/conversations/${id}`),
 renameConversation:(id:number,title:string)=>patch<any>(`/conversations/${id}`,{title}),
 deleteConversation:(id:number)=>del<any>(`/conversations/${id}`),
 messages:async(id:number)=>(await get<{messages:Message[]}>(`/chat/conversations/${id}/messages`)).messages,
 cancelGeneration:()=>post<any>('/chat/stop'),
 exportDiagnostics:async()=>{const session=await getToken();const r=await fetch(`${getBase()}/diagnostics/export`,{headers:{'X-Void-Token':session}});if(!r.ok)throw new Error('Could not export diagnostics');return r.blob()},
 streamChat:async(body:any,onToken:(s:string)=>void,onDone:(id:number)=>void,onError:(s:string)=>void,signal:AbortSignal)=>{
   const session=await getToken();
   const r=await fetch(`${getBase()}/chat/stream`,{method:'POST',headers:{'Content-Type':'application/json','X-Void-Token':session},body:JSON.stringify(body),signal});
   if(!r.ok){let e:any;try{e=await r.json()}catch{}throw new Error(e?.detail||`Chat request failed (${r.status})`);}
   if(!r.body)throw new Error('Streaming response body unavailable');
   const reader=r.body.getReader(),decoder=new TextDecoder();let buffer='';
   while(true){const {value,done}=await reader.read();if(done)break;buffer+=decoder.decode(value,{stream:true});const events=buffer.split('\n\n');buffer=events.pop()||'';for(const ev of events){const line=ev.split('\n').find(x=>x.startsWith('data:'));if(!line)continue;try{const d=JSON.parse(line.slice(5).trim());if(d.type==='token')onToken(d.content);else if(d.type==='done')onDone(d.conversation_id);else if(d.type==='error')onError(d.message);}catch{}}}
 }
};
