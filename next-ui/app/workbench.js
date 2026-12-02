'use client';
import {useEffect,useState} from 'react';
import {useWorkspace} from './shell';
import CandleChart from './candle-chart';
function human(s){return s.replaceAll('_',' ').replace(/(^|\s)\S/g,t=>t.toUpperCase())}
function primitive(x){return x===null||['number','string','boolean'].includes(typeof x)}
function text(x){return x===null?'—':typeof x==='boolean'?(x?'Yes':'No'):String(x)}
function unwrap(s,schema){
 if(!s)return {};
 if(s.$ref)return unwrap(schema?.components?.schemas?.[s.$ref.split('/').at(-1)],schema);
 if(s.anyOf){const v=s.anyOf.find(x=>x.type!=='null');return {...unwrap(v,schema),default:s.default??v?.default,title:s.title??v?.title}}
 return s
}
function inputKind(s){return s.type==='array'||s.type==='object'||!s.type?'json':s.type}
function initial(s){if(s.default!==undefined&&s.default!==null)return inputKind(s)==='json'?JSON.stringify(s.default,null,2):s.default;if(s.type==='boolean')return false;return ''}
function formatValue(value,s){if(value===''&&s.type!=='boolean')return undefined;if(inputKind(s)==='json')return JSON.parse(value);if(s.type==='number'||s.type==='integer'){const n=Number(value);if(!Number.isFinite(n))throw Error('Invalid number');return n}return value}
function EquityCurve({rows}){
 const v=rows.map(x=>Number(x.value??x.equity_cents)).filter(Number.isFinite);
 if(v.length<2)return null;
 const lo=Math.min(...v),hi=Math.max(...v),points=v.map((x,i)=>[12+i/(v.length-1)*736,150-(x-lo)/(hi-lo||1)*132].join(',')).join(' ');
 return <figure className="chart"><svg viewBox="0 0 760 166" role="img" aria-label="Research equity curve"><path d="M12 150 H748 M12 84 H748 M12 18 H748" stroke="#314052" strokeDasharray="4 6" fill="none"/><polyline points={points} stroke="#75d1b2" strokeWidth="2.5" fill="none" vectorEffect="non-scaling-stroke"/></svg><figcaption>Equity series · {v.length} observations</figcaption></figure>
}
function Result({value,depth=0}){
 if(value===undefined)return null;
 if(primitive(value))return <span>{text(value)}</span>;
 if(depth>4)return <pre>{JSON.stringify(value,null,2)}</pre>;
 if(Array.isArray(value)){
   if(!value.length)return <p className="muted">No records yet.</p>;
   if(value.every(primitive))return <div className="chips">{value.map((x,i)=><span key={i}>{text(x)}</span>)}</div>;
   if(value.every(x=>x&&typeof x==='object'&&!Array.isArray(x))){
     const keys=[...new Set(value.flatMap(x=>Object.keys(x).filter(k=>primitive(x[k]))))].slice(0,12);
     return <div className="table-scroll"><table><thead><tr>{keys.map(k=><th key={k}>{human(k)}</th>)}<th>Details</th></tr></thead><tbody>{value.slice(0,100).map((x,i)=><tr key={i}>{keys.map(k=><td key={k}>{x[k]===undefined?'—':text(x[k])}</td>)}<td><details><summary>Inspect</summary><Result value={x} depth={depth+1}/></details></td></tr>)}</tbody></table>{value.length>100&&<p className="muted">Showing 100 of {value.length} records. Export JSON for complete results.</p>}</div>
   }
   return <pre>{JSON.stringify(value,null,2)}</pre>
 }
 const basic=Object.entries(value).filter(([,x])=>primitive(x)),nested=Object.entries(value).filter(([,x])=>!primitive(x));
 return <div>{basic.length>0&&<dl className="facts">{basic.map(([k,v])=><div key={k}><dt>{human(k)}</dt><dd>{text(v)}</dd></div>)}</dl>}{nested.map(([k,v])=><section className="result-section" key={k}><h4>{human(k)}</h4>{k==='curve'&&Array.isArray(v)&&<EquityCurve rows={v}/>} {k==='candles'&&Array.isArray(v)&&<CandleChart rows={v}/>}<Result value={v} depth={depth+1}/></section>)}</div>
}
function save(value,label){const u=URL.createObjectURL(new Blob([JSON.stringify(value,null,2)],{type:'application/json'})),a=document.createElement('a');a.href=u;a.download=label.toLowerCase().replace(/[^a-z0-9]+/g,'-')+'.json';a.click();URL.revokeObjectURL(u)}
function Summary({action}){
 const {call,revision}=useWorkspace(),[data,setData]=useState(),[error,setError]=useState(''),[busy,setBusy]=useState(true),[n,setN]=useState(0);
 useEffect(()=>{let active=true;setBusy(true);call(action.path).then(v=>{if(active){setData(v);setError('')}}).catch(e=>{if(active){setData(undefined);setError(e.message)}}).finally(()=>{if(active)setBusy(false)});return()=>{active=false}},[call,revision,n,action.path]);
 return <section className="panel"><div className="panel-head"><h2>{action.label}</h2><div><button className="secondary" onClick={()=>setN(x=>x+1)} disabled={busy}>Refresh</button>{data!==undefined&&<button className="secondary" onClick={()=>save(data,action.label)}>Export JSON</button>}</div></div>{busy&&<p className="muted">Loading…</p>}{error&&<p role="alert" className="alert">{error}</p>}<Result value={data}/></section>
}
function Field({name,s,required,value,onChange}){
 const label=human(name),kind=inputKind(s);
 if(kind==='boolean')return <label className="check"><input type="checkbox" checked={!!value} onChange={e=>onChange(e.target.checked)}/>{label}</label>;
 if(kind==='json'||name==='csv_text')return <label className="wide">{label}{required?' *':''}{name==='csv_text'&&<input type="file" accept=".csv" aria-label={label+' file'} onChange={async e=>{const f=e.target.files[0];if(f&&f.size<=2000000)onChange(await f.text())}}/>}<textarea rows={name==='csv_text'?5:3} value={value??''} required={required} onChange={e=>onChange(e.target.value)} placeholder={kind==='json'?(s.type==='array'?'[]':'{}'):''}/><small>{kind==='json'?'Enter valid JSON.':'Paste CSV or choose a file.'}</small></label>;
 if(s.enum)return <label>{label}{required?' *':''}<select value={value??''} required={required} onChange={e=>onChange(e.target.value)}><option value="">Select…</option>{s.enum.map(v=><option key={v} value={v}>{v}</option>)}</select></label>;
 const secret=/^(token|otp|password)$/.test(name);
 return <label>{label}{required?' *':''}<input type={secret?'password':kind==='number'||kind==='integer'?'number':'text'} value={value??''} onChange={e=>onChange(e.target.value)} required={required} min={s.minimum} max={s.maximum} step={kind==='integer'?1:kind==='number'?'any':undefined} maxLength={s.maxLength} autoComplete={secret?'off':undefined}/>{['oid','order_id','new_id'].includes(name)&&<button type="button" className="secondary tiny" onClick={()=>onChange(crypto.randomUUID())}>Generate ID</button>}</label>
}
function Action({action}){
 const {call,schema,changed}=useWorkspace();
 const op=schema?.paths?.[action.path]?.[action.method.toLowerCase()];
 const body=unwrap(op?.requestBody?.content?.['application/json']?.schema,schema);
 const props=body.properties||{},params=(op?.parameters||[]).filter(x=>x.in==='path'),fields=[...params.map(p=>({name:p.name,s:unwrap(p.schema,schema),required:true,path:true})),...Object.entries(props).map(([name,s])=>({name,s:unwrap(s,schema),required:(body.required||[]).includes(name),path:false}))];
 const [values,setValues]=useState({}),[result,setResult]=useState(),[err,setErr]=useState(''),[busy,setBusy]=useState(false);
 async function submit(e){e.preventDefault();setErr('');setBusy(true);try{
   let path=action.path,payload={};
   for(const f of fields){const v=formatValue(values[f.name]??initial(f.s),f.s);if(f.path){if(v===undefined)throw Error('Enter '+f.name);path=path.replace('{'+f.name+'}',encodeURIComponent(String(v)))}else if(v!==undefined)payload[f.name]=v}
   const r=await call(path,action.method,payload);setResult(r);if(action.method==='POST')changed();
 }catch(e){setErr(e.message)}finally{setBusy(false)}}
 return <section className="panel action"><h2>{action.label}</h2>{!op?<p className="muted">Backend schema unavailable for this operation.</p>:<form className="form-grid" onSubmit={submit}>{fields.map(f=><Field key={f.name} name={f.name} s={f.s} required={f.required} value={values[f.name]??initial(f.s)} onChange={v=>setValues(x=>({...x,[f.name]:v}))}/>)}<div className="wide action-footer"><button disabled={busy}>{busy?'Running…':action.method==='POST'?'Run '+action.label.toLowerCase():action.label}</button><span className="muted">{action.method} {action.path}</span></div></form>}{err&&<p role="alert" className="alert">{err}</p>}{result!==undefined&&<div className="output"><button className="secondary" onClick={()=>save(result,action.label)}>Export result</button><Result value={result}/></div>}</section>
}
export default function Workbench({section}){
 return <><div className="page-heading"><div className="eyebrow">{section.group}</div><h1>{section.title}</h1><p>{section.description}</p></div>{section.reads.map(a=><Summary key={a.path} action={a}/>)}{section.actions.length>0&&<div className="operations"><h2>Operations</h2>{section.actions.map((a,i)=><Action key={a.path+a.method+i} action={a}/>)}</div>}</>
}
