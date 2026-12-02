"""Explicitly synthetic fixtures and user-provided historical OHLCV data."""
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta, timezone
import csv, math, random, io
from statistics import mean, pstdev
@dataclass(frozen=True)
class Bar:
    time: str; open: float; high: float; low: float; close: float; volume: int

def fixture(symbol='DEMO', n=240, seed=42):
    r=random.Random(f'{seed}:{symbol}'); p=100.; result=[]
    start=datetime(2025,1,2,14,30,tzinfo=timezone.utc)
    for i in range(n):
        o=p; p=max(1,o*(1+0.0005+0.002*math.sin(i/14)+r.gauss(0,.0025))); h=max(o,p)*(1+r.random()*.002); l=min(o,p)*(1-r.random()*.002)
        result.append(Bar((start+timedelta(minutes=i)).isoformat(),round(o,4),round(h,4),round(l,4),round(p,4),r.randrange(1000,15000)))
    return result

def validate(bars):
    if not bars: raise ValueError('No bars')
    prev=None
    for b in bars:
        t=datetime.fromisoformat(b.time.replace('Z','+00:00'))
        if t.tzinfo is None or (prev and t<=prev): raise ValueError('Timestamps must be timezone-aware and strictly increasing')
        if not all(math.isfinite(x) and .01<=x<=10_000_000 for x in (b.open,b.high,b.low,b.close)) or b.low>min(b.open,b.close) or b.high<max(b.open,b.close) or b.volume<0: raise ValueError('Invalid OHLCV')
        prev=t
    return bars

def load_csv(text):
    rows=[]
    for r in csv.DictReader(io.StringIO(text)):
        if len(rows)>=2500: raise ValueError('Local research limit: 2500 bars')
        rows.append(Bar(r['time'],*[float(r[k]) for k in ('open','high','low','close')],int(r['volume'])))
    return validate(rows)

def ema(xs,n):
    a=2/(n+1); out=[xs[0]]
    for x in xs[1:]: out.append(a*x+(1-a)*out[-1])
    return out

def indicators(bars):
    c=[b.close for b in bars]; b=bars[-1]; w=c[-20:]; e9=ema(c,9); e21=ema(c,21); mac=[x-y for x,y in zip(ema(c,12),ema(c,26))]; dif=[y-x for x,y in zip(c,c[1:])][-14:]; gain=mean([max(0,d) for d in dif]) if dif else 0; loss=mean([max(0,-d) for d in dif]) if dif else 0
    trs=[max(x.high-x.low,abs(x.high-y.close),abs(x.low-y.close)) for y,x in zip(bars,bars[1:])][-14:]; session=[x for x in bars if x.time[:10]==b.time[:10]]; v=sum(x.volume for x in session)
    return dict(close=b.close,ema9=e9[-1],ema21=e21[-1],prev_ema9=e9[-2] if len(c)>1 else e9[-1],prev_ema21=e21[-2] if len(c)>1 else e21[-1],sma20=mean(w),rsi=100-100/(1+gain/loss) if loss else (100 if gain else 50),macd=mac[-1],macd_signal=ema(mac,9)[-1],vwap=sum((x.high+x.low+x.close)/3*x.volume for x in session)/v if v else b.close,bb_upper=mean(w)+2*pstdev(w),bb_lower=mean(w)-2*pstdev(w),atr=mean(trs) if trs else b.high-b.low,relative_volume=b.volume/max(1,mean([x.volume for x in bars[-21:-1]] or [b.volume])),resistance=max(x.high for x in bars[-21:-1] or bars),support=min(x.low for x in bars[-21:-1] or bars),previous_close=c[-2] if len(c)>1 else c[-1])
