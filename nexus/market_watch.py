"""Opt-in licensed intraday research polling. No broker order path."""
import argparse,json,os,re,time,uuid
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo
from dataclasses import asdict
import httpx
from .market import Bar,validate,indicators
from .strategies import RULES,signal
from .providers import ProviderUnavailable
from .historical_paper import dump,digest
from .store import Store,now

INTERVALS={'1min':1,'5min':5,'15min':15,'30min':30,'60min':60}
ENDPOINT='https://www.alphavantage.co/query'

class IntradayProvider:
    def __init__(self,key,client=None):
        if not key:raise ProviderUnavailable('Set ALPHA_VANTAGE_API_KEY locally')
        self.key=key;self.client=client
    def fetch(self,symbol,interval,entitlement,*,clock=None):
        if not re.fullmatch(r'[A-Z0-9.\-]{1,15}',symbol) or interval not in INTERVALS or entitlement not in ('realtime','delayed'):raise ValueError('Invalid symbol, interval or entitlement')
        at=clock or datetime.now(timezone.utc)
        if at.tzinfo is None:raise ValueError('Timezone-aware clock required')
        params={'function':'TIME_SERIES_INTRADAY','symbol':symbol,'interval':interval,'adjusted':'false','extended_hours':'false','outputsize':'compact','entitlement':entitlement,'apikey':self.key}
        try:
            if self.client is None:
                with httpx.Client(timeout=20,follow_redirects=False,trust_env=False) as c:r=c.get(ENDPOINT,params=params)
            else:r=self.client.get(ENDPOINT,params=params)
            r.raise_for_status();data=r.json();meta=data.get('Meta Data',{});series=data.get('Time Series ('+interval+')')
            if not series or meta.get('2. Symbol','').upper()!=symbol or meta.get('4. Interval')!=interval:raise ProviderUnavailable('No matching intraday series; verify subscription and entitlement')
            zone=meta.get('6. Time Zone')
            if zone not in ('US/Eastern','America/New_York'):raise ProviderUnavailable('Only documented US Eastern timestamps supported by this adapter')
            tz=ZoneInfo('America/New_York');delay=15 if entitlement=='delayed' else 0;minutes=INTERVALS[interval]
            rows=[]
            for ts,v in sorted(series.items()):
                raw=datetime.strptime(ts,'%Y-%m-%d %H:%M:%S').replace(tzinfo=tz).astimezone(timezone.utc)
                # Conservative close/availability estimate: allow a full interval after provider timestamp,
                # then entitlement delay and one minute buffer; no assertion about provider label convention.
                end=raw+timedelta(minutes=minutes);available=end+timedelta(minutes=delay+1)
                if available>at:continue
                bar=Bar(end.isoformat(),float(v['1. open']),float(v['2. high']),float(v['3. low']),float(v['4. close']),int(v['5. volume']))
                rows.append({'provider_timestamp':ts,'estimated_available_at':available.isoformat(),'bar':asdict(bar)})
            validate([Bar(**x['bar']) for x in rows])
            return rows
        except ProviderUnavailable:raise
        except (httpx.HTTPError,ValueError,TypeError,KeyError,OverflowError):raise ProviderUnavailable('Intraday data unavailable; no synthetic fallback') from None

class MarketWatch:
    def __init__(self,store):self.s=store
    def poll(self,symbol,interval='5min',entitlement='delayed',*,provider=None,clock=None):
        if os.getenv('NEXUS_ENABLE_MARKET_WATCH')!='1':raise ProviderUnavailable('Market watch disabled; configure entitlement and opt in locally')
        if not re.fullmatch(r'[A-Z0-9.\-]{1,15}',symbol) or interval not in INTERVALS or entitlement not in ('realtime','delayed'):raise ValueError('Invalid symbol, interval or entitlement')
        if entitlement!=os.getenv('NEXUS_AV_ENTITLEMENT',''):raise ProviderUnavailable('Requested entitlement must match local configuration')
        limit=int(os.getenv('NEXUS_AV_DAILY_REQUEST_LIMIT','25'));gap=int(os.getenv('NEXUS_AV_MIN_GAP_SECONDS','15'))
        if not 1<=limit<=10000 or not 1<=gap<=3600:raise ValueError('Invalid market watch limits')
        provider=provider or IntradayProvider(os.getenv('ALPHA_VANTAGE_API_KEY'))
        at=clock or datetime.now(timezone.utc)
        if at.tzinfo is None:raise ValueError('Timezone-aware clock required')
        stamp=at.timestamp();day=at.astimezone(timezone.utc).date().isoformat();rid=uuid.uuid4().hex
        with self.s.tx() as c:
            count=c.execute('SELECT COUNT(*) FROM watch_attempts WHERE day=?',(day,)).fetchone()[0]
            last=c.execute('SELECT MAX(requested) FROM watch_attempts').fetchone()[0]
            if count>=limit:raise ProviderUnavailable('Local market watch daily request limit reached')
            if last is not None and stamp-last<gap:raise ProviderUnavailable('Local market watch request spacing limit')
            c.execute('INSERT INTO watch_attempts VALUES(?,?,?,?,?,?,?)',(rid,day,stamp,symbol,interval,entitlement,'reserved'))
        try:
            rows=provider.fetch(symbol,interval,entitlement,clock=at);bars=validate([Bar(**x['bar']) for x in rows])
            last=datetime.fromisoformat(rows[-1]['estimated_available_at'])
            age=(at-last).total_seconds()
            fresh=0<=age<=INTERVALS[interval]*120+120
            matches={k:signal(k,bars) for k in RULES} if fresh and len(bars)>=30 else {}
            result={'id':rid,'symbol':symbol,'interval':interval,'requested_entitlement':entitlement,'source':'ALPHA VANTAGE INTRADAY (requested entitlement; unverified live access)','fetched_at':at.astimezone(timezone.utc).isoformat(),'asof':bars[-1].time,'estimated_available_at':rows[-1]['estimated_available_at'],'freshness':'within configured age window' if fresh else 'stale','bar_count':len(bars),'data_sha256':digest(rows),'technical_signals':matches,'indicators':indicators(bars) if matches else None,'bars':rows,'authorization':False,'warning':'Provider timestamps use conservative interval/delay estimates; session calendar and entitlement not independently verified. Raw bars; no corporate-action adjustments. Research only.'}
            with self.s.tx() as c:
                c.execute('INSERT INTO watch_snapshots VALUES(?,?,?,?,?) ON CONFLICT(symbol,interval,entitlement) DO UPDATE SET payload=excluded.payload,fetched=excluded.fetched WHERE excluded.fetched>=watch_snapshots.fetched',(symbol,interval,entitlement,stamp,dump(result)))
                c.execute("UPDATE watch_attempts SET state='completed' WHERE id=?",(rid,))
            return result
        except Exception as e:
            with self.s.tx() as c:c.execute("UPDATE watch_attempts SET state='failed' WHERE id=?",(rid,))
            if isinstance(e,ProviderUnavailable):raise
            raise ProviderUnavailable('Market watch request failed; no synthetic fallback') from None
    def history(self,*,clock=None):
        at=(clock or datetime.now(timezone.utc)).timestamp()
        with self.s.tx() as c:
            rows=[]
            for r in c.execute('SELECT * FROM watch_snapshots ORDER BY fetched DESC LIMIT 50'):
                p=json.loads(r['payload']);last=c.execute('SELECT state FROM watch_attempts WHERE symbol=? AND interval=? AND entitlement=? ORDER BY requested DESC LIMIT 1',(r['symbol'],r['interval'],r['entitlement'])).fetchone()
                age=at-datetime.fromisoformat(p['estimated_available_at']).timestamp()
                if age<0 or age>INTERVALS[p['interval']]*120+120 or not last or last[0]!='completed':
                    p['freshness']='stale or last request incomplete';p['technical_signals']={};p['indicators']=None
                p.pop('bars',None);rows.append(p)
            return rows

def main():
    p=argparse.ArgumentParser(description='Explicit local licensed intraday research watch');p.add_argument('symbols',nargs='+');p.add_argument('--db');p.add_argument('--interval',choices=INTERVALS,default='5min');p.add_argument('--entitlement',choices=['delayed','realtime'],required=True);p.add_argument('--seconds',type=int,default=60);p.add_argument('--once',action='store_true');a=p.parse_args()
    if not 15<=a.seconds<=86400 or not 1<=len(a.symbols)<=20:p.error('15–86400 seconds, 1–20 symbols')
    watch=MarketWatch(Store(a.db));i=0
    while True:
        try:
            r=watch.poll(a.symbols[i%len(a.symbols)].upper(),a.interval,a.entitlement)
            print(json.dumps({k:v for k,v in r.items() if k!='bars'}),flush=True)
        except (ProviderUnavailable,ValueError) as e:print(json.dumps({'status':'blocked','reason':str(e)}),flush=True)
        i+=1
        if a.once and i>=len(a.symbols):break
        time.sleep(a.seconds)
if __name__=='__main__':main()
