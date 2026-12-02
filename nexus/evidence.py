"""User-supplied point-in-time research records. No order authorization.
Availability times are source assertions, not independently authenticated data.
Corrections are new records; as-of queries exclude later publications.
"""
import json, math, re, hashlib
from datetime import datetime
from statistics import mean
from .pending import utc
from .market import validate, indicators
from .store import now
from .engine import Rejected

# Explicit required fields; numeric inputs are finite and never silently imputed.
NUM={
 'earnings':('eps','expected_eps','revenue','expected_revenue'),
 'fundamentals':('revenue','prior_revenue','net_income','free_cash_flow','debt','cash','shares','prior_shares','price'),
 'sector':('return_20d','benchmark_return_20d'),
 'sentiment':('positive','negative','neutral'),
 'macro':('value','previous'),
 'options':('call_volume','put_volume','call_open_interest','put_open_interest','implied_volatility'),
 'congress':('value_low','value_high'), 'institutional':('shares','previous_shares'), 'news':(),
}
TEXT={'news':('headline','text'), 'congress':('person','transaction_date','side'), 'institutional':('holder','period_end','form'), 'macro':('series','units')}
NONNEG={'revenue','prior_revenue','expected_revenue','debt','cash','shares','prior_shares','price','positive','negative','neutral','call_volume','put_volume','call_open_interest','put_open_interest','implied_volatility','value_low','value_high','previous_shares'}

def validate_record(category,payload,available_at):
    if category not in NUM or not isinstance(payload,dict): raise Rejected('Unknown evidence category or invalid payload')
    for k in NUM[category]:
        v=payload.get(k)
        if type(v) not in (int,float) or not math.isfinite(v) or abs(v)>1e16 or (v!=0 and abs(v)<1e-12) or (k in NONNEG and v<0): raise Rejected('Invalid or missing numeric field: '+k)
    for k in TEXT.get(category,()):
        if not isinstance(payload.get(k),str) or not payload[k].strip() or len(payload[k])>20000: raise Rejected('Missing text field: '+k)
    if category=='congress':
        if payload['side'] not in ('buy','sell') or payload['value_low']>payload['value_high']: raise Rejected('Invalid disclosure range or side')
    if category in ('congress','institutional'):
        field='transaction_date' if category=='congress' else 'period_end'
        try: d=datetime.strptime(payload[field],'%Y-%m-%d').date()
        except ValueError: raise Rejected('Expected YYYY-MM-DD for '+field) from None
        if d>datetime.fromisoformat(available_at).date(): raise Rejected('Transaction/period date later than disclosure')
    if category=='fundamentals' and (payload['shares']<=0 or payload['prior_shares']<=0 or payload['price']<=0 or payload['prior_revenue']<=0): raise Rejected('Positive shares, price and prior revenue required')
    try: encoded=json.dumps(payload,sort_keys=True,allow_nan=False)
    except (ValueError,TypeError): raise Rejected('Invalid evidence JSON') from None
    if len(encoded)>100000: raise Rejected('Evidence payload too large')
    return encoded

class EvidenceStore:
    def __init__(self,store): self.s=store
    def add(self,symbol,category,available_at,source,payload,*,conn=None):
        if not re.fullmatch(r'[A-Z0-9.\-]{1,15}',symbol) or not isinstance(source,str) or not 1<=len(source.strip())<=1000: raise Rejected('Invalid symbol/source')
        available_at=utc(available_at); encoded=validate_record(category,payload,available_at)
        ident=hashlib.sha256(json.dumps([symbol,category,available_at,source,encoded]).encode()).hexdigest()
        from contextlib import nullcontext
        with (nullcontext(conn) if conn is not None else self.s.tx()) as c:
            c.execute('INSERT OR IGNORE INTO evidence_records VALUES(?,?,?,?,?,?,?)',(ident,symbol,category,available_at,source,encoded,now()))
            return ident
    def asof(self,symbol,at,*,conn=None):
        from contextlib import nullcontext
        with (nullcontext(conn) if conn is not None else self.s.tx()) as c:
            return [dict(r)|{'payload':json.loads(r['payload'])} for r in c.execute('SELECT * FROM evidence_records WHERE symbol=? AND available_at<=? ORDER BY available_at DESC, imported_at DESC,id DESC LIMIT 1000',(symbol,utc(at)))]

def ratio(a,b): return a/b if b else None

def analyze(records):
    """Nine role-specific analyses; missing categories are explicitly blocked."""
    groups={k:[r for r in records if r['category']==k] for k in NUM}
    out={}
    def emit(i,k,fn):
        rows=groups[k]
        out[i]={'status':'research only' if rows else 'blocked','category':k,'findings':fn(rows) if rows else {'missing':k},'evidence':[{'id':r['id'],'source':r['source'],'available_at':r['available_at']} for r in rows[:20]],'data_quality':'user supplied; availability unverified','authorization':False}
    def news(rows):
        seen=set(); items=[]
        for r in rows:
            p=r['payload']; text=(p['headline']+' '+p['text']).lower(); key=' '.join(p['headline'].lower().split())
            if key in seen: continue
            seen.add(key); positive=sum(w in text for w in ('contract','approval','raises guidance','acquisition')); negative=sum(w in text for w in ('lawsuit','recall','cuts guidance','bankruptcy'))
            items.append({'headline':p['headline'],'positive_keywords':positive,'negative_keywords':negative,'direction':'positive' if positive>negative else 'negative' if negative>positive else 'unclear'})
        return {'unique_headlines':len(items),'items':items[:20],'method':'keyword proxy; not verified sentiment or materiality'}
    def earnings(rows):
        p=rows[0]['payload']; return {'eps_surprise_pct':ratio(p['eps']-p['expected_eps'],abs(p['expected_eps'])),'revenue_surprise_pct':ratio(p['revenue']-p['expected_revenue'],p['expected_revenue'])}
    def congress(rows):
        return {'disclosures':[{'person':r['payload']['person'],'side':r['payload']['side'],'value_range':[r['payload']['value_low'],r['payload']['value_high']],'disclosure_delay_days':(datetime.fromisoformat(r['available_at']).date()-datetime.fromisoformat(r['payload']['transaction_date']).date()).days} for r in rows[:20]],'warning':'Reported historical transactions, not current positions'}
    def institutions(rows):
        return {'filings':[{'holder':r['payload']['holder'],'form':r['payload']['form'],'period_end':r['payload']['period_end'],'share_change':r['payload']['shares']-r['payload']['previous_shares']} for r in rows[:20]],'warning':'Historical reported quantities only'}
    def fundamental(rows):
        p=rows[0]['payload']; cap=p['price']*p['shares']; rev=p['revenue']; fcf=p['free_cash_flow']; pe=ratio(cap,p['net_income']) if p['net_income']>0 else None
        return {'revenue_growth':ratio(rev-p['prior_revenue'],p['prior_revenue']),'margin':ratio(p['net_income'],rev),'fcf_yield':ratio(fcf,cap),'net_debt':p['debt']-p['cash'],'pe':pe,'dilution':ratio(p['shares']-p['prior_shares'],p['prior_shares']),'market_cap':cap,'fcf':fcf}
    def gem(rows):
        f=fundamental(rows); p=rows[0]['payload']; flags={'positive_fcf':f['fcf']>0,'growth':f['revenue_growth']>.10,'fcf_yield':f['fcf_yield']>.05,'limited_dilution':f['dilution']<.05,'manageable_net_debt':f['net_debt']<=3*max(0,f['fcf'])}; return {'screen_flags':flags,'all_pass':all(flags.values()),'fundamentals':f,'warning':'Illustrative research thresholds, not a valuation conclusion'}
    def sentiment(rows):
        p=rows[0]['payload']; return {'net_sentiment':ratio(p['positive']-p['negative'],p['positive']+p['negative']+p['neutral']),'counts':p,'method':'provided classified counts'}
    def macro(rows):
        return {'observations':[{'series':r['payload']['series'],'units':r['payload']['units'],'value':r['payload']['value'],'change':r['payload']['value']-r['payload']['previous']} for r in rows[:20]]}
    def options(rows):
        p=rows[0]['payload']; return {'put_call_volume':ratio(p['put_volume'],p['call_volume']),'put_call_open_interest':ratio(p['put_open_interest'],p['call_open_interest']),'implied_volatility':p['implied_volatility'],'warning':'Not a directional position inference'}
    for i,k,fn in ((2,'news',news),(10,'earnings',earnings),(11,'congress',congress),(13,'institutional',institutions),(14,'fundamentals',gem),(15,'sentiment',sentiment),(16,'macro',macro),(17,'options',options),(18,'fundamentals',fundamental)): emit(i,k,fn)
    return out

EVENT_RULES=('Earnings breakout','News catalyst trading','Sector rotation','Fundamental value investing','Growth investing','Hidden gem discovery')

def event_signals(bars,records):
    """Six hypotheses evaluated using as-of evidence; not execution strategies."""
    validate(bars); at=utc(bars[-1].time); rows=[r for r in records if utc(r['available_at'])<=at]; a=analyze(rows); m=indicators(bars); latest=bars[-1]; history=len(bars)>=30
    e=a[10]['findings']; n=a[2]['findings']; f=a[18]['findings']; g=a[14]['findings']; sector=next((r['payload'] for r in rows if r['category']=='sector'),None)
    # Signal conditions use a completed prefix only. They are fixed illustrative hypotheses.
    conditions=[(a[10]['status']!='blocked',history and e.get('eps_surprise_pct') is not None and e['eps_surprise_pct']>.05 and latest.close>m['resistance']), (a[2]['status']!='blocked',history and any(x['direction']=='positive' for x in n.get('items',[])) and m['relative_volume']>1.5), (sector is not None,history and sector is not None and sector['return_20d']>sector['benchmark_return_20d']+.02 and m['ema9']>m['ema21']), (a[18]['status']!='blocked',f.get('pe') is not None and 0<f['pe']<15 and f.get('fcf_yield',0)>.05), (a[18]['status']!='blocked',f.get('revenue_growth',0)>.15 and (f.get('margin') or 0)>.05 and f.get('dilution',1)<.05), (a[14]['status']!='blocked',g.get('all_pass',False))]
    return {name:{'version':'0.1-research','status':'research only' if have else 'missing evidence','signal':bool(have and sig),'autonomous_eligible':False} for name,(have,sig) in zip(EVENT_RULES,conditions)}
