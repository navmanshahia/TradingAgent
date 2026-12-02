'use client';
import {useState} from 'react';
export default function CandleChart({rows}){
 const [count,setCount]=useState(80),[offset,setOffset]=useState(0),[hover,setHover]=useState(null),[overlays,setOverlays]=useState({ema9:true,ema21:true,sma20:false});
 if(!rows.length)return null;
 const end=Math.max(1,rows.length-Math.min(offset,Math.max(0,rows.length-1))),start=Math.max(0,end-count),data=rows.slice(start,end);
 const W=900,H=270,left=55,right=18,top=12,bottom=210,step=(W-left-right)/data.length;
 const values=data.flatMap(d=>[d.high,d.low,...Object.keys(overlays).filter(k=>overlays[k]&&Number.isFinite(d[k])).map(k=>d[k])]);
 const min=Math.min(...values),max=Math.max(...values),range=Math.max(.01,max-min),y=v=>bottom-(v-min)/range*(bottom-top),x=i=>left+(i+.5)*step;
 const maxVol=Math.max(1,...data.map(d=>d.volume)),active=data[Math.min(hover??data.length-1,data.length-1)];
 const colors={ema9:'#e8bc6b',ema21:'#8ab9ef',sma20:'#bd99ec'};
 function move(e){const rect=e.currentTarget.getBoundingClientRect(),px=(e.clientX-rect.left)/rect.width*W;setHover(Math.max(0,Math.min(data.length-1,Math.floor((px-left)/step))))}
 return <figure className="chart candle-chart">
 <div className="candle-controls"><label>Bars displayed <select value={count} onChange={e=>{setCount(+e.target.value);setHover(null)}}>{[30,80,150,250].map(v=><option key={v}>{v}</option>)}</select></label>{Object.keys(overlays).map(k=><label key={k}><input type="checkbox" checked={overlays[k]} onChange={e=>setOverlays(o=>({...o,[k]:e.target.checked}))}/><span style={{color:colors[k]}}>{k.toUpperCase()}</span></label>)}</div>
 <div className="candle-inspect" aria-live="polite">{active.time} · O {active.open.toFixed(2)} · H {active.high.toFixed(2)} · L {active.low.toFixed(2)} · C {active.close.toFixed(2)} · Vol {active.volume.toLocaleString()}</div>
 <svg viewBox={'0 0 '+W+' '+H} role="img" aria-label="OHLCV candlestick chart" onPointerMove={move} onPointerLeave={()=>setHover(null)}>
 {Array.from({length:5},(_,i)=>{const price=min+range*i/4;return <g key={i}><line x1={left} x2={W-right} y1={y(price)} y2={y(price)} stroke="#314052" strokeDasharray="4 5"/><text x={left-7} y={y(price)+3} fill="#a0afbd" textAnchor="end" fontSize="9">{price.toFixed(2)}</text></g>})}
 {data.map((d,i)=>{const color=d.close>=d.open?'#75d1b2':'#ef8c90';return <g key={d.time}><line x1={x(i)} x2={x(i)} y1={y(d.high)} y2={y(d.low)} stroke={color}/><rect x={x(i)-Math.max(1,step*.32)} y={Math.min(y(d.open),y(d.close))} width={Math.max(2,step*.64)} height={Math.max(1,Math.abs(y(d.close)-y(d.open)))} fill={color}/><rect x={x(i)-step*.32} y={H-12-38*d.volume/maxVol} width={Math.max(1,step*.64)} height={38*d.volume/maxVol} fill={color} opacity=".6"/></g>})}
 {Object.entries(overlays).filter(([,enabled])=>enabled).map(([k])=><polyline key={k} points={data.map((d,i)=>Number.isFinite(d[k])?x(i)+','+y(d[k]):null).filter(Boolean).join(' ')} fill="none" stroke={colors[k]} strokeWidth="1.5" vectorEffect="non-scaling-stroke"/>)}
 {hover!==null&&<line x1={x(Math.min(hover,data.length-1))} x2={x(Math.min(hover,data.length-1))} y1={top} y2={H-12} stroke="#98a8ba" strokeDasharray="3 3"/>}
 </svg><label className="candle-range">History position (0 = latest)<input aria-label="History position" type="range" min="0" max={Math.max(0,rows.length-1)} value={offset} onChange={e=>{setOffset(+e.target.value);setHover(null)}}/></label>
 <figcaption>Imported data · bars {start+1}–{end} of {rows.length} · volume below price · source unverified</figcaption></figure>
}
