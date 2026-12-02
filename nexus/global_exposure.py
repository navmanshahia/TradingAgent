"""Optional cross-ledger fixed CAD scenario budget; no real orders."""
import json,re,math
from decimal import Decimal,ROUND_CEILING
from .engine import Rejected
from .store import now

def load(c):
    r=c.execute("SELECT payload FROM global_exposure_policy WHERE id='shared'").fetchone()
    return json.loads(r[0]) if r else None
def base(n,cur,p):
    if cur not in ('CAD','USD'):raise Rejected('Unsupported risk currency')
    return int((Decimal(n)*(Decimal(str(p['usd_cad'])) if cur=='USD' else Decimal(1))).to_integral_value(rounding=ROUND_CEILING))
def entries(c,p,override=None):
    rows=[]
    def add(sym,cur,sector,value,risk,owner,kind):
        rows.append({'symbol':sym,'sector':(sector or '').strip().casefold() or None,'owner':owner,'kind':kind,'value_cad_cents':base(value,cur,p),'risk_cad_cents':base(risk,cur,p)})
    if p['include_legacy']:
        marks={r['symbol']:r['price'] for r in c.execute('SELECT symbol,price FROM marks')}
        for x in c.execute('SELECT * FROM positions'):
            price=max(x['entry'],marks.get(x['symbol'],0))
            add(x['symbol'],'USD',p['legacy_sectors'].get(x['symbol']),price*x['qty'],max(0,price-x['stop'])*x['qty']+200,x['department'],'position')
        for x in c.execute("SELECT * FROM pending_orders WHERE state='open'"):
            add(x['symbol'],'USD',p['legacy_sectors'].get(x['symbol']),max(0,x['qty']-x['filled_qty'])*x['cap'],x['reserved_risk'],x['department'],'reservation')
    for aid in p['accounts']:
        if override and override['id']==aid:s=override
        else:
            row=c.execute('SELECT state FROM mc_accounts WHERE id=?',(aid,)).fetchone()
            if not row:raise Rejected('Configured risk account missing')
            s=json.loads(row[0])
        for lot in s['lots']:
            price=max(lot['entry'],s['marks'][lot['symbol']]['price_cents'])
            add(lot['symbol'],lot['currency'],lot['sector'],price*lot['qty'],max(0,price-lot['stop'])*lot['qty']+200,aid,'position')
        for x in s.get('pending',{}).values():
            sector=s.get('asset_metadata',{}).get(x['symbol'],s['marks'].get(x['symbol'],{})).get('sector')
            add(x['symbol'],x['currency'],sector,x['cap']*x['qty'],x['risk'],aid,'reservation')
    return rows
def summarize(p,rows):
    symbols={};sectors={};labels={}
    for x in rows:
        sym=x['symbol'];sec=x['sector'];v=x['value_cad_cents']
        symbols[sym]=symbols.get(sym,0)+v
        if sec:sectors[sec]=sectors.get(sec,0)+v;labels.setdefault(sym,set()).add(sec)
    cap=p['capital_cad_cents'];total=sum(x['risk_cad_cents'] for x in rows);issues=[]
    if any(not x['sector'] for x in rows):issues.append('Missing sector classification')
    if any(len(v)>1 for v in labels.values()):issues.append('Conflicting sector classification')
    if any(x>cap*p['symbol_limit'] for x in symbols.values()):issues.append('Shared symbol concentration limit')
    if any(x>cap*p['sector_limit'] for x in sectors.values()):issues.append('Shared sector concentration limit')
    if total>cap*p['risk_limit']:issues.append('Shared planned open risk limit')
    return {'positions_and_reservations':rows,'symbol_exposure_cad_cents':symbols,'sector_exposure_cad_cents':sectors,'planned_risk_cad_cents':total,'issues':issues,'entry_gate':'blocked' if issues else 'within fixed budget'}
def gate(c,owner,symbol,currency,sector,value,risk,*,state_override=None):
    p=load(c)
    if not p:return
    legacy=owner=='legacy'
    if (legacy and not p['include_legacy']) or (not legacy and owner not in p['accounts']):return
    if legacy:sector=p['legacy_sectors'].get(symbol)
    rows=entries(c,p,state_override)
    rows.append({'symbol':symbol,'sector':sector.casefold() if sector else None,'owner':owner,'kind':'proposed','value_cad_cents':base(value,currency,p),'risk_cad_cents':base(risk,currency,p)})
    issues=summarize(p,rows)['issues']
    if issues:raise Rejected('; '.join(issues))

class GlobalExposure:
    def __init__(self,store):self.s=store
    def configure(self,capital_cad,usd_cad,accounts,legacy_sectors,include_legacy=True,symbol_limit=.10,sector_limit=.25,risk_limit=.03):
        nums=(capital_cad,usd_cad,symbol_limit,sector_limit,risk_limit)
        if any(type(x) not in (int,float) or not math.isfinite(x) for x in nums) or not 100<=capital_cad<=1e9 or not .1<=usd_cad<=10 or not .01<=symbol_limit<=.25 or not symbol_limit<=sector_limit<=.5 or not .001<=risk_limit<=.05:raise Rejected('Invalid fixed shared risk budget')
        if (not include_legacy and not accounts) or len(accounts)>50 or len(accounts)!=len(set(accounts)) or len(legacy_sectors)>1000:raise Rejected('Select explicit accounts and classifications')
        if any(not re.fullmatch(r'[A-Z0-9.\-]{1,15}',k) or not isinstance(v,str) or not 1<=len(v.strip())<=100 for k,v in legacy_sectors.items()):raise Rejected('Invalid legacy symbol classifications')
        p={'capital_cad_cents':round(capital_cad*100),'usd_cad':usd_cad,'accounts':accounts,'legacy_sectors':{k:v.strip().casefold() for k,v in legacy_sectors.items()},'include_legacy':include_legacy,'symbol_limit':symbol_limit,'sector_limit':sector_limit,'risk_limit':risk_limit,'configured':now()}
        with self.s.tx() as c:
            for aid in accounts:
                if not c.execute('SELECT 1 FROM mc_accounts WHERE id=?',(aid,)).fetchone() or c.execute('SELECT 1 FROM portfolio_replays WHERE account_id=?',(aid,)).fetchone():raise Rejected('Select existing non-replay currency accounts only')
            c.execute("INSERT INTO global_exposure_policy VALUES('shared',?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",(json.dumps(p,allow_nan=False),))
            self.s.event(c,'global_exposure_configured',{'policy':p})
        return self.status()
    def clear(self):
        with self.s.tx() as c:
            c.execute("DELETE FROM global_exposure_policy WHERE id='shared'");self.s.event(c,'global_exposure_disabled',{})
        return self.status()
    def status(self):
        with self.s.tx() as c:
            p=load(c)
            return {'enabled':bool(p),'policy':p,'exposure':summarize(p,entries(c,p)) if p else None,'authorization':False,'warning':'Fixed CAD budget and scenario FX; conservative price proxies, not synchronized global equity. Independent replays excluded.'}
