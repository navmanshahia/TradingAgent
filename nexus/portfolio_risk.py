"""Multi-currency portfolio scenario analytics, explicit as-of inputs only.
This is a separate research valuation, not a modification to the trading ledger.
"""
import math,re
from datetime import datetime,timezone
from statistics import mean,pstdev
from decimal import Decimal,ROUND_HALF_UP
from .market import load_csv
from .historical_paper import utc

def decimal(x):
    if type(x) not in (int,float) or not math.isfinite(x):raise ValueError('Finite numeric values required')
    return Decimal(str(x))
def cents(x):return int((x*100).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
def date(t):
    d=datetime.fromisoformat(t.replace('Z','+00:00'))
    if d.tzinfo is None:raise ValueError('Timezone-aware timestamp required')
    return d.astimezone(timezone.utc)
def corr(a,b):
    keys=sorted(set(a)&set(b))
    if len(keys)<20:return None,len(keys)
    x=[a[k] for k in keys];y=[b[k] for k in keys];sx=pstdev(x);sy=pstdev(y)
    if not sx or not sy:return None,len(keys)
    return max(-1,min(1,mean((u-mean(x))*(v-mean(y)) for u,v in zip(x,y))/(sx*sy))),len(keys)

def portfolio_risk(items,cash,base_currency,usd_cad,fx_asof,asof,sector_cap=.25,correlation_threshold=.8,max_age_hours=168):
    at=date(asof);fx_at=date(fx_asof)
    if at>datetime.now(timezone.utc) or fx_at>at or (at-fx_at).total_seconds()>max_age_hours*3600:raise ValueError('Future or stale FX rate')
    if base_currency not in ('CAD','USD') or not .1<=usd_cad<=10 or not .05<=sector_cap<=1 or not 0<=correlation_threshold<=1 or not 1<=max_age_hours<=720:raise ValueError('Invalid risk settings')
    if not 1<=len(items)<=20 or set(cash)-{'CAD','USD'}:raise ValueError('Invalid portfolio universe or cash currency')
    fx=decimal(usd_cad)
    def convert(v,currency):
        if currency not in ('CAD','USD'):raise ValueError('Unsupported currency')
        return v if currency==base_currency else v*fx if currency=='USD' else v/fx
    cash_cents={k:cents(convert(decimal(v),k)) for k,v in cash.items()}
    if any(v<0 or v>10000000000000 for v in cash_cents.values()):raise ValueError('Cash out of range')
    rows=[];series={};symbols=set()
    for item in items:
        sym=item['symbol'];currency=item['currency'];sector=item['sector'].strip();source=item['source'].strip()
        if not re.fullmatch(r'[A-Z0-9.\-]{1,15}',sym) or sym in symbols or not sector or not source:raise ValueError('Unique ticker, sector and source required')
        symbols.add(sym);qty=decimal(item['quantity'])
        if not 0<qty<=1000000:raise ValueError('Quantity out of range')
        b=[x for x in load_csv(item['csv_text']) if date(x.time)<=at]
        if len(b)<2 or (at-date(b[-1].time)).total_seconds()>max_age_hours*3600:raise ValueError('Missing or stale market data for '+sym)
        # Match identical return intervals, not merely end timestamps.
        series[sym]={(utc(p.time),utc(q.time)):q.close/p.close-1 for p,q in zip(b,b[1:])}
        v=cents(convert(qty*decimal(b[-1].close),currency))
        rows.append({'symbol':sym,'sector':sector,'currency':currency,'quantity':float(qty),'last_price':b[-1].close,'mark_asof':utc(b[-1].time),'value_base_cents':v,'source':source})
    total=sum(cash_cents.values())+sum(x['value_base_cents'] for x in rows)
    if total<=0:raise ValueError('Positive portfolio value required')
    sectors={};currencies=dict(cash_cents)
    for row in rows:
        v=row['value_base_cents'];row['weight']=v/total
        sectors[row['sector']]=sectors.get(row['sector'],0)+v
        currencies[row['currency']]=currencies.get(row['currency'],0)+v
    sector_rows=[{'sector':k,'base_cents':v,'weight':v/total,'cap_exceeded':v/total>sector_cap} for k,v in sorted(sectors.items(),key=lambda x:-x[1])]
    pairs=[]
    for i,a in enumerate(rows):
        for b in rows[i+1:]:
            r,n=corr(series[a['symbol']],series[b['symbol']])
            pairs.append({'a':a['symbol'],'b':b['symbol'],'correlation':r,'matched_intervals':n,'high_correlation':r is not None and r>=correlation_threshold,'combined_weight':a['weight']+b['weight']})
    # Separate stress tests; not probabilities, not additive.
    invested=sum(x['value_base_cents'] for x in rows);foreign=sum(v for k,v in currencies.items() if k!=base_currency)
    stresses=[{'scenario':'All securities -10%, FX unchanged','pnl_base_cents':round(-.10*invested)},
              {'scenario':'Foreign currency -10% versus base, local prices unchanged','pnl_base_cents':round(-.10*foreign)}]
    if sector_rows:stresses.append({'scenario':'Largest sector -20%, others unchanged','pnl_base_cents':round(-.20*sector_rows[0]['base_cents'])})
    return {'base_currency':base_currency,'asof':utc(asof),'fx_asof':utc(fx_asof),'usd_cad':usd_cad,'total_base_cents':total,'cash_base_cents':cash_cents,'positions':rows,'sectors':sector_rows,'currency_exposures':[{'currency':k,'base_cents':v,'weight':v/total} for k,v in currencies.items()],'correlations':pairs,'stress_tests':stresses,'authorization':False,'warning':'User-supplied prices, sector labels and FX rate. Correlations use local-currency close returns over identical observed intervals; not FX-adjusted. Stress tests are hypothetical, not forecasts or execution limits.'}
