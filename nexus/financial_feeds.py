"""Optional licensed Alpha Vantage read-only financial snapshot adapter.

No guessed as-of fields, no external order transport, no secret persistence.
Only explicit operator calls; bounded request budget shared with intraday watch.
"""
import json,math,os,re,uuid
from datetime import datetime,timezone
from urllib.parse import urlparse
import httpx
from .engine import Rejected
from .providers import ProviderUnavailable
from .evidence import EvidenceStore
from .historical_paper import dump,digest
from .store import now

ENDPOINT='https://www.alphavantage.co/query'
DOCS='https://www.alphavantage.co/documentation/'
FUNCTIONS={'news':'NEWS_SENTIMENT','earnings':'EARNINGS','overview':'OVERVIEW','income':'INCOME_STATEMENT','balance':'BALANCE_SHEET','cashflow':'CASH_FLOW','institutional':'INSTITUTIONAL_HOLDINGS','congress':'CONGRESS_TRADES','options':'REALTIME_OPTIONS','insiders':'INSIDER_TRANSACTIONS','dividends':'DIVIDENDS','splits':'SPLITS','macro_cpi':'CPI','macro_rate':'FEDERAL_FUNDS_RATE'}
MAX_BYTES=2*1024*1024
def request_params(symbol,kind):
    if kind not in FUNCTIONS:raise Rejected('Unknown financial feed')
    if kind.startswith('macro_'):
        if symbol!='MACRO':raise Rejected('Use MACRO for economic series')
        return {'function':FUNCTIONS[kind],'interval':'monthly'}
    if not re.fullmatch(r'[A-Z0-9.\-]{1,15}',symbol) or symbol.startswith('DEMO'):raise Rejected('Explicit market symbol required')
    params={'function':FUNCTIONS[kind]}
    if kind=='news':params.update(tickers=symbol,limit=50,sort='LATEST')
    else:params['symbol']=symbol
    if kind=='options':params['require_greeks']='true'
    return params

class AlphaFinancial:
    def __init__(self,key,client=None):
        if not key:raise ProviderUnavailable('Set ALPHA_VANTAGE_API_KEY locally')
        self.key=key;self.client=client
    def fetch(self,params):
        def get(c):
            with c.stream('GET',ENDPOINT,params=params|{'apikey':self.key}) as r:
                r.raise_for_status();raw=bytearray()
                for chunk in r.iter_bytes():
                    raw.extend(chunk)
                    if len(raw)>MAX_BYTES:raise ProviderUnavailable('Provider response exceeds local size cap')
                return json.loads(raw)
        try:
            if self.client is None:
                with httpx.Client(timeout=20,trust_env=False,follow_redirects=False) as c:d=get(c)
            else:d=get(self.client)
            if not isinstance(d,dict) or not d or any(k in d for k in ('Information','Note','Error Message','error','message')):raise ProviderUnavailable('Provider returned no usable data; verify entitlement or quota')
            encoded=dump(d)
            if self.key in encoded:raise ProviderUnavailable('Provider response unexpectedly included secret; discarded')
            return d
        except ProviderUnavailable:raise
        except (httpx.HTTPError,ValueError,TypeError,OverflowError):raise ProviderUnavailable('Financial feed unavailable; no fallback') from None

def numeric(x):
    try:v=float(x)
    except (TypeError,ValueError,OverflowError):return None
    return v if math.isfinite(v) and abs(v)<=1e16 else None

def summary(kind,d,symbol):
    if kind=='earnings':
        if d.get('symbol')!=symbol or not isinstance(d.get('quarterlyEarnings'),list):raise ProviderUnavailable('Unexpected earnings response shape')
        rows=[]
        for row in d['quarterlyEarnings'][:20]:
            actual=numeric(row.get('reportedEPS'));expected=numeric(row.get('estimatedEPS'))
            rows.append({'reported_date':row.get('reportedDate'),'fiscal_period':row.get('fiscalDateEnding'),'reported_eps':actual,'estimated_eps':expected,'eps_surprise_fraction':(actual-expected)/abs(expected) if actual is not None and expected not in (None,0) else None})
        return {'quarterly_eps':rows,'revenue_surprise':None,'warning':'Reported EPS and estimates as retrieved, not point-in-time consensus or revenue data'}
    if kind=='news':
        if not isinstance(d.get('feed'),list):raise ProviderUnavailable('Unexpected news response shape')
        return {'items':len(d['feed']),'warning':'Provider news as retrieved; ticker relevance checked on import'}
    if kind in ('overview','income','balance','cashflow') and d.get('Symbol',d.get('symbol'))!=symbol:raise ProviderUnavailable('Financial statement symbol mismatch')
    return {'top_level_fields':list(d)[:50],'normalization':'Raw response only; review fields and disclosure timestamps before importing into research agents'}

class FinancialFeeds:
    def __init__(self,store):self.s=store
    def poll(self,symbol,kind,consent=False,*,provider=None,clock=None):
        if consent is not True or os.getenv('NEXUS_ENABLE_FINANCIAL_FEEDS')!='1':raise ProviderUnavailable('Explicit licensed feed opt-in and per-request consent required')
        params=request_params(symbol,kind)
        clock=clock or (lambda:datetime.now(timezone.utc))
        at=clock()
        if at.tzinfo is None:raise Rejected('Timezone-aware clock required')
        limit=int(os.getenv('NEXUS_AV_DAILY_REQUEST_LIMIT','25'));gap=int(os.getenv('NEXUS_AV_MIN_GAP_SECONDS','15'))
        if not 1<=limit<=10000 or not 1<=gap<=3600:raise Rejected('Invalid request budget')
        stamp=at.timestamp();day=at.astimezone(timezone.utc).date().isoformat();rid=uuid.uuid4().hex
        client=provider or AlphaFinancial(os.getenv('ALPHA_VANTAGE_API_KEY'))
        with self.s.tx() as c:
            count=c.execute('SELECT COUNT(*) FROM watch_attempts WHERE day=?',(day,)).fetchone()[0]
            last=c.execute('SELECT MAX(requested) FROM watch_attempts').fetchone()[0]
            if count>=limit or (last is not None and stamp-last<gap):raise ProviderUnavailable('Shared local Alpha Vantage request budget or spacing reached')
            c.execute('INSERT INTO watch_attempts VALUES(?,?,?,?,?,?,?)',(rid,day,stamp,symbol,kind,'financial','reserved'))
        try:
            data=client.fetch(params);s=summary(kind,data,symbol);received=clock().astimezone(timezone.utc).isoformat()
            if received<at.astimezone(timezone.utc).isoformat():raise Rejected('Clock moved backward')
            result={'id':rid,'symbol':symbol,'kind':kind,'function':params['function'],'source':DOCS,'received_at':received,'sha256':digest(data),'summary':s,'payload':data,'authorization':False,'warning':'Licensed provider snapshot as retrieved; source entitlement and schema not independently authenticated. No historical availability or executable market data inferred.'}
            if len(dump(result).encode())>MAX_BYTES:raise ProviderUnavailable('Snapshot exceeds local size cap')
            with self.s.tx() as c:
                c.execute('INSERT INTO financial_feed_snapshots VALUES(?,?,?,?,?)',(rid,symbol,kind,received,dump(result)))
                c.execute("UPDATE watch_attempts SET state='completed' WHERE id=?",(rid,))
            return {k:v for k,v in result.items() if k!='payload'}
        except Exception as e:
            with self.s.tx() as c:c.execute("UPDATE watch_attempts SET state='failed' WHERE id=?",(rid,))
            if isinstance(e,ProviderUnavailable):raise
            raise ProviderUnavailable('Financial feed normalization failed; no fallback') from None
    def _get(self,c,rid):
        row=c.execute('SELECT payload FROM financial_feed_snapshots WHERE id=?',(rid,)).fetchone()
        if not row:raise Rejected('Unknown financial snapshot')
        return json.loads(row[0])
    def get(self,rid):
        with self.s.tx() as c:return self._get(c,rid)
    def history(self):
        with self.s.tx() as c:return [{k:v for k,v in json.loads(r[0]).items() if k!='payload'} for r in c.execute('SELECT payload FROM financial_feed_snapshots ORDER BY received DESC LIMIT 50')]
    def import_news(self,rid):
        # Store only provider-provided title/summary and receipt-time availability.
        # Repeated imports of the same snapshot deduplicate by evidence content hash.
        with self.s.tx() as c:
            p=self._get(c,rid)
            if p['kind']!='news':raise Rejected('Only reviewed news snapshot import is normalized automatically')
            ids=[];skipped=0
            for row in p['payload']['feed'][:50]:
                if not isinstance(row,dict):skipped+=1;continue
                url=row.get('url','');headline=row.get('title');body=row.get('summary')
                tickers=row.get('ticker_sentiment',[])
                if not isinstance(url,str) or len(url)>800 or urlparse(url).scheme not in ('http','https') or not urlparse(url).hostname or not isinstance(tickers,list) or not any(isinstance(t,dict) and t.get('ticker')==p['symbol'] for t in tickers) or not isinstance(headline,str) or not headline.strip() or not isinstance(body,str) or not body.strip():skipped+=1;continue
                payload={'headline':headline[:20000],'text':body[:20000],'provider_publication_label':str(row.get('time_published',''))[:100],'snapshot_id':rid,'availability_basis':'observed receipt time'}
                ids.append(EvidenceStore(self.s).add(p['symbol'],'news',p['received_at'],'Alpha Vantage: '+url,payload,conn=c))
            return {'snapshot_id':rid,'evidence_ids':ids,'skipped':skipped,'available_at':p['received_at'],'authorization':False}
    def import_reviewed(self,rid,records):
        # Explicit human mapping for disclosures / statements / options. Do not invent values.
        if not 1<=len(records)<=100:raise Rejected('1–100 reviewed evidence records required')
        with self.s.tx() as c:
            p=self._get(c,rid);ids=[]
            for r in records:
                category=r['category'];payload=r['payload']
                allowed={'earnings':{'earnings'},'overview':{'fundamentals'},'income':{'fundamentals'},'balance':{'fundamentals'},'cashflow':{'fundamentals'},'institutional':{'institutional'},'congress':{'congress'},'options':{'options'},'macro_cpi':{'macro'},'macro_rate':{'macro'},'news':{'news','sentiment'}}
                if category not in allowed.get(p['kind'],set()):raise Rejected('Category does not match snapshot kind')
                if not isinstance(payload,dict):raise Rejected('Reviewed payload object required')
                symbol=r.get('symbol',p['symbol'])
                if p['symbol']!='MACRO' and symbol!=p['symbol']:raise Rejected('Reviewed symbol mismatch')
                ids.append(EvidenceStore(self.s).add(symbol,category,p['received_at'],'Reviewed mapping of Alpha Vantage snapshot '+rid,payload|{'snapshot_id':rid,'availability_basis':'observed receipt time; operator mapped values'},conn=c))
            return {'snapshot_id':rid,'evidence_ids':ids,'authorization':False}
