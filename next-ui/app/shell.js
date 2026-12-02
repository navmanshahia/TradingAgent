'use client';
import Link from 'next/link';
import {usePathname} from 'next/navigation';
import {createContext,useContext,useEffect,useState,useCallback} from 'react';
import {sections} from './sections';
const Context=createContext(null);
export function useWorkspace(){return useContext(Context)}
export function Shell({children}){
 const pathname=usePathname(),[token,setToken]=useState(''),[schema,setSchema]=useState(null),[mode,setMode]=useState(null),[principal,setPrincipal]=useState(null),[error,setError]=useState(''),[revision,setRevision]=useState(0),[drawer,setDrawer]=useState(false);
 const call=useCallback(async(path,method='GET',body,override)=>{
   const headers={};const auth=override===undefined?token:override;
   if(auth)headers.Authorization='Bearer '+auth;
   if(method==='POST')headers['Content-Type']='application/json';
   const r=await fetch('/backend'+path,{method,headers,body:method==='POST'?JSON.stringify(body??{}):undefined,cache:'no-store'});
   if(!r.ok){let detail;try{detail=(await r.json()).detail}catch{}throw Error(typeof detail==='string'?detail:detail?JSON.stringify(detail):'HTTP '+r.status)}
   if((r.headers.get('content-type')||'').includes('text/csv')){const url=URL.createObjectURL(await r.blob()),a=document.createElement('a');a.href=url;a.download='nexus-trades.csv';a.click();URL.revokeObjectURL(url);return {downloaded:true}}
   return r.json();
 },[token]);
 useEffect(()=>{let active=true;Promise.all([call('/openapi.json'),call('/api/auth/mode')]).then(([s,m])=>{if(active){setSchema(s);setMode(m);setError('')}}).catch(e=>{if(active)setError(e.message)});return()=>{active=false}},[call]);
 useEffect(()=>{let active=true;call('/api/auth/whoami').then(v=>{if(active)setPrincipal(v)}).catch(()=>{if(active)setPrincipal(null)});return()=>{active=false}},[call]);
 async function login(e){e.preventDefault();const form=e.currentTarget;const f=new FormData(form);form.reset();setError('');try{
   if(mode?.session_auth){const r=await call('/api/auth/login','POST',{username:f.get('username')||'',token:f.get('token'),otp:f.get('otp')||''});setToken(r.access_token)}
   else{await call('/api/status','GET',undefined,f.get('token'));setToken(f.get('token'))}
   setRevision(x=>x+1)
 }catch(err){setError(err.message)}}
 async function logout(){try{if(mode?.session_auth)await call('/api/auth/logout','POST',{})}catch{}setToken('');setPrincipal(null);setRevision(x=>x+1)}
 return <Context.Provider value={{call,schema,principal,revision,changed:()=>setRevision(x=>x+1)}}><div className="app">
 <aside className={drawer?'sidebar open':'sidebar'}><Link className="brand" href="/overview" onClick={()=>setDrawer(false)}><span className="brand-mark">QN</span><span>QUANT NEXUS<small>Research workstation</small></span></Link>
 {['Workspace','Execution','Research','Oversight'].map(group=><div className="nav-group" key={group}><p>{group}</p>{sections.filter(x=>x.group===group).map(s=><Link key={s.id} onClick={()=>setDrawer(false)} aria-current={pathname==='/'+s.id?'page':undefined} href={'/'+s.id}>{s.title}</Link>)}</div>)}</aside>
 <main><header className="top"><button className="menu" onClick={()=>setDrawer(v=>!v)}>Menu</button><div><span className="status-dot"/> LOCAL PAPER ONLY <span className="subtle">· No broker orders</span></div><div className="top-right">{principal?principal.role:'Session required'}</div></header>
 <div className="content"><details className="auth"><summary>Local access & authentication {principal?'· '+principal.username:''}</summary><form className="form-grid" onSubmit={login}>{mode?.rbac&&<label>Username<input name="username" required autoComplete="username"/></label>}<label>Local token<input name="token" type="password" required autoComplete="off"/></label>{mode?.session_auth&&<label>Authenticator code<input name="otp" required pattern="[0-9]{6}" autoComplete="one-time-code"/></label>}<button>Authenticate</button><button type="button" className="secondary" onClick={logout}>Clear / sign out</button></form><p className="muted">Token stays in page memory. Authentication and permissions are enforced by FastAPI.</p></details>
 {error&&<div role="alert" className="alert">{error}</div>}{children}</div></main></div></Context.Provider>
}
