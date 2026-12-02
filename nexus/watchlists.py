"""Persistent research watchlists and no-network, freshness-gated cache screens."""
import json,re,uuid,math
from datetime import datetime,timezone
from .engine import Rejected
from .market_watch import INTERVALS
from .historical_paper import dump
from .store import now

class Watchlists:
    def __init__(self,store):self.s=store
    def save(self,name,symbols,interval='5min',entitlement='delayed',wid=None):
        if not name.strip() or len(name)>80 or not 1<=len(symbols)<=50 or len(set(symbols))!=len(symbols) or any(not re.fullmatch(r'[A-Z0-9.\-]{1,15}',x) or x.startswith('DEMO') for x in symbols) or interval not in INTERVALS or entitlement not in ('delayed','realtime'):raise Rejected('Invalid watchlist')
        p={'name':name.strip(),'symbols':symbols,'interval':interval,'entitlement':entitlement}
        with self.s.tx() as c:
            if wid:
                if not c.execute('SELECT 1 FROM watchlists WHERE id=?',(wid,)).fetchone():raise Rejected('Unknown watchlist')
                c.execute('UPDATE watchlists SET payload=?,updated=? WHERE id=?',(dump(p),now(),wid))
            else:
                wid=uuid.uuid4().hex;c.execute('INSERT INTO watchlists VALUES(?,?,?)',(wid,now(),dump(p)))
        return p|{'id':wid,'authorization':False}
    def history(self):
        with self.s.tx() as c:return [json.loads(r['payload'])|{'id':r['id'],'updated':r['updated']} for r in c.execute('SELECT * FROM watchlists ORDER BY updated DESC LIMIT 100')]
    def remove(self,wid):
        with self.s.tx() as c:
            if not c.execute('SELECT 1 FROM watchlists WHERE id=?',(wid,)).fetchone():raise Rejected('Unknown watchlist')
            c.execute('DELETE FROM watchlists WHERE id=?',(wid,))
        return {'id':wid,'removed':True}
    def screen(self,wid,min_matches=0,min_relative_volume=0,sort_by='matches',*,clock=None):
        if type(min_matches) is not int or not 0<=min_matches<=20 or type(min_relative_volume) not in (int,float) or not math.isfinite(min_relative_volume) or not 0<=min_relative_volume<=10000 or sort_by not in ('matches','relative_volume','symbol'):raise Rejected('Invalid screening settings')
        at=clock or datetime.now(timezone.utc)
        if at.tzinfo is None:raise Rejected('Timezone-aware clock required')
        rows=[]
        with self.s.tx() as c:
            r=c.execute('SELECT payload FROM watchlists WHERE id=?',(wid,)).fetchone()
            if not r:raise Rejected('Unknown watchlist')
            p=json.loads(r[0])
            for sym in p['symbols']:
                result={'symbol':sym,'status':'missing','matches':None,'relative_volume':None,'passes':False}
                args=(sym,p['interval'],p['entitlement'])
                snap=c.execute('SELECT payload FROM watch_snapshots WHERE symbol=? AND interval=? AND entitlement=?',args).fetchone()
                last=c.execute('SELECT id,state FROM watch_attempts WHERE symbol=? AND interval=? AND entitlement=? ORDER BY requested DESC LIMIT 1',args).fetchone()
                if snap:
                    x=json.loads(snap[0]);result.update(asof=x['asof'],source=x['source'],status='stale or incomplete')
                    age=(at-datetime.fromisoformat(x['estimated_available_at'])).total_seconds()
                    if last and last['state']=='completed' and last['id']==x['id'] and datetime.fromisoformat(x['fetched_at'])<=at and 0<=age<=INTERVALS[p['interval']]*120+120 and x['freshness']=='within configured age window' and x.get('technical_signals') and x.get('indicators'):
                        matches=[k for k,v in x['technical_signals'].items() if v];v=x['indicators']['relative_volume']
                        result.update(status='freshness window only',matches=len(matches),relative_volume=v,matched_rules=matches,close=x['indicators']['close'],passes=len(matches)>=min_matches and v>=min_relative_volume)
                rows.append(result)
        if sort_by=='symbol':rows.sort(key=lambda x:x['symbol'])
        else:
            k='matches' if sort_by=='matches' else 'relative_volume';rows.sort(key=lambda x:(x[k] is None,-(x[k] or 0),x['symbol']))
        return {'watchlist':p|{'id':wid},'rows':rows,'passed':sum(x['passes'] for x in rows),'authorization':False,'warning':'Cache-only research, no additional data requests. Freshness is estimated, match counts are not probabilities or investment recommendations.'}
