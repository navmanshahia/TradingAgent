// Loopback-only backend bridge. Never forwards cookies, arbitrary destinations or query strings.
export const dynamic='force-dynamic';
export const runtime='nodejs';
const safeHeaders={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','X-Frame-Options':'DENY'};
const fail=(status,detail)=>Response.json({detail},{status,headers:safeHeaders});
async function bridge(request,ctx){
 const host=request.headers.get('host')||'';
 if(!/^(127\.0\.0\.1|localhost|\[::1\])(?::[0-9]{1,5})?$/.test(host))return fail(403,'Local loopback host required');
 const origin=request.headers.get('origin');
 if(origin&&origin!==request.nextUrl.origin&&origin!=='http://'+host)return fail(403,'Cross-origin request rejected');
 const {path}=await ctx.params;
 if(!Array.isArray(path)||path.length>8||path.some(x=>!/^[A-Za-z0-9_.-]{1,150}$/.test(x)||x==='.'||x==='..'))return fail(400,'Invalid API route');
 if(path.join('/')!=='openapi.json'&&path[0]!=='api'&&path.join('/')!=='healthz')return fail(404,'Backend route not exposed');
 let backend;
 try{backend=new URL(process.env.NEXUS_API_ORIGIN||'http://127.0.0.1:8000')}catch{return fail(503,'Invalid local backend configuration')}
 if(backend.protocol!=='http:'||!['127.0.0.1','localhost','[::1]'].includes(backend.hostname)||backend.username||backend.password||backend.pathname!=='/'||backend.search||backend.hash)return fail(503,'Backend must be local loopback');
 const headers=new Headers();const auth=request.headers.get('authorization');if(auth)headers.set('Authorization',auth);
 let body;
 if(request.method==='POST'){
   if(+(request.headers.get('content-length')||0)>6000000)return fail(413,'Request too large');
   body=await request.text();if(Buffer.byteLength(body)>6000000)return fail(413,'Request too large');
   headers.set('Content-Type','application/json');
 }
 try{
   const r=await fetch(new URL('/'+path.map(encodeURIComponent).join('/'),backend),{method:request.method,headers,body,cache:'no-store',redirect:'error',signal:AbortSignal.timeout(120000)});
   return new Response(r.body,{status:r.status,headers:{...safeHeaders,'Content-Type':r.headers.get('content-type')||'application/octet-stream'}});
 }catch{return fail(502,'Local FastAPI backend unavailable or timed out')}
}
export const GET=bridge;
export const POST=bridge;
