"""Source-explicit options chain and technical chart research. No orders."""
import math,re
from datetime import datetime,timezone
from dataclasses import asdict
from statistics import mean
from .market import load_csv,ema,indicators
from .historical_paper import digest,utc
from .engine import Rejected

def time(value):
    try:
        d=datetime.fromisoformat(value.replace('Z','+00:00'))
        if d.tzinfo is None:raise ValueError()
        return d.astimezone(timezone.utc)
    except (AttributeError,TypeError,ValueError,OverflowError):raise Rejected('Timezone-aware timestamp required') from None
def n(x,lo,hi):
    if type(x) not in (int,float) or not math.isfinite(x) or not lo<=x<=hi:raise Rejected('Invalid bounded numeric value')
    return x
def identity(symbol,currency,source):
    if not re.fullmatch(r'[A-Z0-9.\-]{1,15}',symbol) or currency not in ('CAD','USD') or not source.strip() or len(source)>1000:raise Rejected('Explicit symbol, currency and source required')
def chart(symbol,currency,source,csv_text):
    identity(symbol,currency,source);bars=load_csv(csv_text)
    if time(bars[-1].time)>datetime.now(timezone.utc):raise Rejected('Future bars prohibited')
    close=[b.close for b in bars];fast=ema(close,9);slow=ema(close,21);raw=[asdict(b)|{'time':utc(b.time)} for b in bars]
    rows=[b|{'ema9':fast[i],'ema21':slow[i],'sma20':mean(close[i-19:i+1]) if i>=19 else None} for i,b in enumerate(raw)]
    return {'symbol':symbol,'currency':currency,'source':source,'data_sha256':digest(raw),'candles':rows,'indicators':indicators(bars),'market_verified':False,'authorization':False,'warning':'User-supplied data, not a live quote. Indicators use only the supplied prefix; no independently verified corporate-action adjustment.'}
def norm(x):return .5*math.erfc(-x/math.sqrt(2))
def pdf(x):return math.exp(-.5*x*x)/math.sqrt(2*math.pi)
def european(S,K,t,r,q,v,side):
    d1=(math.log(S/K)+(r-q+.5*v*v)*t)/(v*math.sqrt(t));d2=d1-v*math.sqrt(t)
    a=math.exp(-q*t);b=math.exp(-r*t);sign=1 if side=='call' else -1
    price=max(0,sign*(S*a*norm(sign*d1)-K*b*norm(sign*d2)))
    return {'model_price':price,'delta':sign*a*norm(sign*d1),'gamma':a*pdf(d1)/(S*v*math.sqrt(t)),'vega_per_volatility_point':S*a*pdf(d1)*math.sqrt(t)/100}
def chain(symbol,currency,source,asof,spot,contracts,risk_free_rate=.04,dividend_yield=0,max_quote_age_seconds=900,max_spread_fraction=.20,min_open_interest=0):
    identity(symbol,currency,source);at=time(asof)
    if at>datetime.now(timezone.utc):raise Rejected('Future snapshot prohibited')
    S=n(spot,.01,10000000);r=n(risk_free_rate,-.1,.3);q=n(dividend_yield,0,.3);n(max_spread_fraction,0,1);n(max_quote_age_seconds,1,86400);n(min_open_interest,0,1000000000)
    if not 1<=len(contracts)<=1000:raise Rejected('1–1000 explicit chain contracts required')
    seen=set();rows=[];expiries={}
    for x in contracts:
        expiry=time(x['expiry']);quote=time(x['quote_asof']);side=x['side'];strike=n(x['strike'],.01,10000000)
        if side not in ('call','put') or expiry<=at or (expiry-at).days>3650 or quote>at:raise Rejected('Invalid side, expiry or future quote')
        key=(expiry.isoformat(),strike,side)
        if key in seen:raise Rejected('Duplicate contract')
        seen.add(key)
        bid=n(x['bid'],0,10000000);ask=n(x['ask'],0,10000000)
        if bid>ask:raise Rejected('Crossed quote')
        vol=n(x['volume'],0,1000000000);oi=n(x['open_interest'],0,1000000000)
        iv=x.get('implied_volatility')
        if iv is not None:n(iv,.001,5)
        mid=(bid+ask)/2;spread=(ask-bid)/mid if mid>0 else None;age=(at-quote).total_seconds()
        fresh=age<=max_quote_age_seconds;liquid=fresh and bid>0 and spread is not None and spread<=max_spread_fraction and oi>=min_open_interest
        t=(expiry-at).total_seconds()/(365.25*86400)
        model=european(S,strike,t,r,q,iv,side) if iv is not None else None
        row={'expiry':expiry.isoformat(),'strike':strike,'side':side,'quote_asof':quote.isoformat(),'bid':bid,'ask':ask,'mid':mid,'spread_fraction':spread,'volume':vol,'open_interest':oi,'implied_volatility':iv,'quote_age_seconds':age,'fresh':fresh,'passes_liquidity_screen':liquid,'moneyness':S/strike,'model':model}
        rows.append(row);summary=expiries.setdefault(expiry.isoformat(),{'call_volume':0,'put_volume':0,'call_open_interest':0,'put_open_interest':0,'stale_contracts':0,'liquid_contracts':0})
        if fresh:summary[side+'_volume']+=vol;summary[side+'_open_interest']+=oi
        else:summary['stale_contracts']+=1
        if liquid:summary['liquid_contracts']+=1
    summaries=[]
    for expiry,v in sorted(expiries.items()):
        summaries.append({'expiry':expiry,**v,'put_call_volume':v['put_volume']/v['call_volume'] if v['call_volume'] else None,'put_call_open_interest':v['put_open_interest']/v['call_open_interest'] if v['call_open_interest'] else None})
    return {'symbol':symbol,'currency':currency,'source':source,'asof':at.isoformat(),'spot':spot,'chain_sha256':digest(contracts),'expiries':summaries,'contracts':rows,'market_verified':False,'authorization':False,'warning':'User-provided quotes and implied volatilities; no live chain entitlement verified. Put/call totals exclude stale quotes. Open interest is not signed flow. Greeks use European Black–Scholes with constant rates, not American exercise, actual prices or executable quotes.'}
