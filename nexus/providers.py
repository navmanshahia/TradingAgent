"""Read-only historical data adapter. No order endpoints, no silent fallback."""
import os,re
from datetime import datetime,time,timezone
from zoneinfo import ZoneInfo
import httpx
from .market import Bar,validate

class ProviderUnavailable(ValueError): pass
class AlphaVantageDaily:
    endpoint='https://www.alphavantage.co/query'
    def __init__(self,key,client=None):
        if not key: raise ProviderUnavailable('Set ALPHA_VANTAGE_API_KEY locally')
        self.key=key; self.client=client
    def fetch(self,symbol):
        if not re.fullmatch(r'[A-Z0-9.\-]{1,15}',symbol): raise ProviderUnavailable('Invalid symbol')
        params={'function':'TIME_SERIES_DAILY','symbol':symbol,'outputsize':'compact','apikey':self.key}
        try:
            if self.client is None:
                with httpx.Client(timeout=15,follow_redirects=False) as c: response=c.get(self.endpoint,params=params)
            else: response=self.client.get(self.endpoint,params=params)
            response.raise_for_status(); data=response.json()
            series=data.get('Time Series (Daily)'); meta=data.get('Meta Data',{})
            if not series or meta.get('2. Symbol','').upper()!=symbol: raise ProviderUnavailable('No matching daily series; check provider permissions, symbol and quota')
            zone=meta.get('5. Time Zone','America/New_York')
            # Minimal IANA installations may omit legacy backward-link names.
            zone={'US/Eastern':'America/New_York','US/Central':'America/Chicago','US/Mountain':'America/Denver','US/Pacific':'America/Los_Angeles'}.get(zone,zone)
            tz=ZoneInfo(zone)
            # Daily close timestamps for conventional sessions only; exclude current day
            # to avoid incomplete bars. Early close/corporate-action semantics not verified.
            today=datetime.now(tz).date(); bars=[]
            for day,row in sorted(series.items()):
                date=datetime.fromisoformat(day).date()
                if date>=today: continue
                ts=datetime.combine(date,time(16),tzinfo=tz).astimezone(timezone.utc).isoformat()
                bars.append(Bar(ts,*[float(row[k]) for k in ('1. open','2. high','3. low','4. close')],int(row['5. volume'])))
            return validate(bars)
        except ProviderUnavailable: raise
        except (httpx.HTTPError,ValueError,KeyError,TypeError,OverflowError) as exc: raise ProviderUnavailable('Historical data request failed ('+type(exc).__name__+'); no synthetic fallback') from None

def status():
    return {'local_simulation':'available','alpha_vantage_daily':'configured, unverified' if os.getenv('ALPHA_VANTAGE_API_KEY') else 'missing credentials','webull_paper':'read-only US sandbox SDK diagnostic available locally; unverified; order adapter absent','real_money':'unsupported by design','openai':'optional explicit paid advisory enabled, unverified' if os.getenv('NEXUS_ENABLE_OPENAI')=='1' else 'disabled; paid budget locked at zero','anthropic':'not required; no adapter','ollama':'enabled, unverified loopback advisory' if os.getenv('NEXUS_ENABLE_OLLAMA')=='1' else 'optional local advisory disabled','autonomous_local':'available: synthetic experiments only','market_watch':'opt-in licensed intraday research adapter configured, unverified' if os.getenv('NEXUS_ENABLE_MARKET_WATCH')=='1' else 'disabled; requires authorized data access','news':'optional licensed financial feed and receipt-time evidence import','options':'optional licensed raw chain feed; imported chain analytics','financial_feeds':'configured, unverified' if os.getenv('NEXUS_ENABLE_FINANCIAL_FEEDS')=='1' else 'disabled; explicit local opt-in required','sec_submissions':'configured, unverified' if os.getenv('SEC_USER_AGENT') else 'set SEC_USER_AGENT locally'}

class SECSubmissions:
    """Public SEC submissions metadata, read-only; no 13F holdings parsing.
    Require an identifying User-Agent; one request per explicit invocation.
    """
    def __init__(self,user_agent,client=None):
        if not user_agent or '@' not in user_agent or '\n' in user_agent or '\r' in user_agent: raise ProviderUnavailable('Configure identifying SEC user agent with contact email locally')
        self.agent=user_agent; self.client=client
    def fetch(self,cik):
        if not re.fullmatch(r'\d{1,10}',str(cik)): raise ProviderUnavailable('Invalid CIK')
        url=f'https://data.sec.gov/submissions/CIK{int(cik):010d}.json'
        try:
            if self.client is None:
                with httpx.Client(timeout=15,follow_redirects=False,trust_env=False) as c: response=c.get(url,headers={'User-Agent':self.agent})
            else: response=self.client.get(url,headers={'User-Agent':self.agent})
            response.raise_for_status(); d=response.json()
            if int(d['cik'])!=int(cik): raise ProviderUnavailable('CIK mismatch')
            recent=d['filings']['recent']; result=[]
            for form,accession,accepted,reported in zip(recent['form'],recent['accessionNumber'],recent['acceptanceDateTime'],recent['reportDate'],strict=True):
                if not re.fullmatch(r'\d{10}-\d{2}-\d{6}',accession): continue
                t=datetime.fromisoformat(accepted.replace('Z','+00:00'))
                if t.tzinfo is None: continue # never assume missing acceptance timezone
                result.append({'form':form,'accession':accession,'report_date':reported,'available_at':t.astimezone(timezone.utc).isoformat(),'source':f'https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace("-","")}/'})
            return {'cik':str(cik),'name':d.get('name'),'filings':result,'source':url,'scope':'recent submissions metadata; not current holdings'}
        except ProviderUnavailable: raise
        except (httpx.HTTPError,ValueError,KeyError,TypeError,OverflowError): raise ProviderUnavailable('SEC submissions unavailable; no synthetic fallback') from None
