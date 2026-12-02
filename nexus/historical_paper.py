"""Persistent isolated historical paper experiments, no external order transport."""
import json
import hashlib
import re
import uuid
from datetime import datetime,timezone
from dataclasses import asdict
from .market import load_csv,Bar,indicators
from .engine import cents,exchange_day,size_order,Rejected
from .historical import STRATEGIES
from .strategies import signal
from .evidence import EvidenceStore,EVENT_RULES,event_signals
from .store import now

def dump(v): return json.dumps(v,sort_keys=True,allow_nan=False)
def digest(v): return hashlib.sha256(dump(v).encode()).hexdigest()
def utc(t): return datetime.fromisoformat(t.replace('Z','+00:00')).astimezone(timezone.utc).isoformat()

class HistoricalPaper:
    """One atomic step per bar, deterministic restart, independent virtual balances."""
    def __init__(self,store): self.s=store
    def _prepare(self,symbol,source,currency,csv_text,strategy='Trend continuation',initial=10000,mode='observation',experimental=False):
        if not re.fullmatch(r'[A-Z0-9.\-]{1,15}',symbol) or symbol.startswith('DEMO'): raise Rejected('Actual security symbol required')
        if not source.strip() or len(source)>1000 or currency not in ('CAD','USD'): raise Rejected('Explicit source and currency required')
        if strategy not in STRATEGIES or mode not in ('observation','experiment'): raise Rejected('Invalid strategy or mode')
        if mode=='experiment' and not experimental: raise Rejected('Explicit historical experiment authorization required')
        if not 1<=initial<=100000000 or not csv_text.strip(): raise Rejected('Valid capital and historical CSV required')
        bars=load_csv(csv_text)
        if len(bars)<31: raise Rejected('At least 31 bars required')
        bars=[asdict(b)|{'time':utc(b.time)} for b in bars]
        if bars[-1]['time']>utc(now()): raise Rejected('Future bars prohibited')
        records=EvidenceStore(self.s).asof(symbol,bars[-1]['time'])
        records=sorted(records,key=lambda r:(r['available_at'],r['imported_at'],r['id']),reverse=True)
        rid=uuid.uuid4().hex; cap=round(initial*100)
        meta={'id':rid,'symbol':symbol,'currency':currency,'source':source.strip(),'strategy':strategy,'mode':mode,'initial_cents':cap,'bars':len(bars),'data_sha256':digest(bars),'evidence_sha256':digest(records),'market_validated':False,'broker_execution':False}
        state={'state':'running','cursor':0,'cash_cents':cap,'equity_cents':cap,'peak_cents':cap,'day_base_cents':cap,'day':None,'position':None,'pending':None,'trades':[],'decisions':[],'curve':[]}
        return meta,bars,records,state
    def _insert(self,c,m,b,e,s):
        c.execute('INSERT INTO historical_paper VALUES(?,?,?,?,?,?)',(m['id'],now(),dump(m),dump(b),dump(e),dump(s)))
    def start(self,*args,**kwargs):
        m,b,e,s=self._prepare(*args,**kwargs)
        with self.s.tx() as c:self._insert(c,m,b,e,s)
        return m|s
    def _assert_unowned(self,c,rid):
        if c.execute('SELECT 1 FROM shadow_members WHERE run_id=?',(rid,)).fetchone():raise Rejected('Shadow league controls its member runs')
    def _load(self,c,rid):
        r=c.execute('SELECT * FROM historical_paper WHERE id=?',(rid,)).fetchone()
        if r is None: raise Rejected('Unknown historical paper run')
        return json.loads(r['meta']),json.loads(r['bars']),json.loads(r['evidence']),json.loads(r['state'])
    def _save(self,c,rid,s): c.execute('UPDATE historical_paper SET state=? WHERE id=?',(dump(s),rid))
    def status(self,rid):
        with self.s.tx() as c:
            m,_,_,s=self._load(c,rid)
            return m|s
    def history(self):
        with self.s.tx() as c:
            return [json.loads(r['meta'])|{k:st[k] for k in ('state','cursor','cash_cents','equity_cents')} for r in c.execute('SELECT meta,state FROM historical_paper ORDER BY created DESC LIMIT 50') for st in [json.loads(r['state'])]]
    def _exit(self,s,p,price,at,reason):
        pnl=(price-p['entry'])*p['qty']-200
        s['cash_cents']+=price*p['qty']-100
        s['trades'].append({'entry_time':p['at'],'exit_time':at,'entry_cents':p['entry'],'exit_cents':price,'quantity':p['qty'],'pnl_cents':pnl,'reason':reason})
        s['position']=None
    def control(self,rid,action):
        with self.s.tx() as c:
            self._assert_unowned(c,rid)
            m,b,_,s=self._load(c,rid)
            return self._control(c,rid,m,b,s,action)
    def _control(self,c,rid,m,b,s,action):
        if action=='pause' and s['state']=='running': s['state']='paused'
        elif action=='resume' and s['state']=='paused': s['state']='running'
        elif action=='cancel' and s['state'] in ('running','paused'):
            if s['position']:
                bar=b[s['cursor']-1];self._exit(s,s['position'],max(1,round(cents(bar['close'])*.9995)),bar['time'],'cancelled')
            s.update(state='cancelled',pending=None,equity_cents=s['cash_cents'])
        else: raise Rejected('Invalid historical state transition')
        self._save(c,rid,s);return m|s
    def step(self,rid):
        with self.s.tx() as c:
            self._assert_unowned(c,rid)
            return self._advance(c,rid,*self._load(c,rid))
    def _advance(self,c,rid,m,raw,records,s):
        if s['state']!='running': return m|s
        i=s['cursor'];b=Bar(**raw[i]);o,h,l,cl=map(cents,(b.open,b.high,b.low,b.close)); day=exchange_day(b.time)
        if day!=s['day']: s.update(day=day,day_base_cents=s['equity_cents'])
        s['peak_cents']=max(s['peak_cents'],s['equity_cents'])
        blocked=s['equity_cents']<=.98*s['day_base_cents'] or s['equity_cents']<=.90*s['peak_cents']
        halted=c.execute("SELECT value FROM settings WHERE key='halt'").fetchone()[0]=='true'
        pending=s['pending'];s['pending']=None
        if pending and not s['position']:
            entry=round(o*1.0005);distance=pending['distance'];stop=entry-distance
            qty=min(size_order(s['cash_cents'],s['equity_cents'],entry,stop),raw[i-1]['volume']//100,pending['qty']) if i else 0
            if halted or blocked: why='risk or emergency halt'
            elif abs(entry-pending['reference'])>max(1,pending['reference']//100): why='opening gap outside 1% range'
            elif qty<1: why='insufficient buying power or prior volume'
            else:
                s['cash_cents']-=entry*qty+100
                s['position']={'entry':entry,'stop':stop,'target':entry+2*distance,'qty':qty,'at':b.time,'index':i}
                why='filled at next opening; residual cancelled'
            s['decisions'].append({'time':b.time,'kind':'entry','reason':why})
        p=s['position']
        if p:
            price=None;why=None
            if o<=p['stop']: price=o;why='gap stop'
            elif l<=p['stop']: price=p['stop'];why='stop-first'
            elif o>=p['target'] or h>=p['target']: price=p['target'];why='target'
            elif i-p['index']>=30 or i==len(raw)-1: price=cl;why='time/end exit'
            if price is not None: self._exit(s,p,price if why=='target' else max(1,round(price*.9995)),b.time,why)
        p=s['position'];eq=s['cash_cents']+(p['qty']*cl if p else 0)
        s['equity_cents']=eq;s['peak_cents']=max(eq,s['peak_cents'])
        blocked=eq<=.98*s['day_base_cents'] or eq<=.90*s['peak_cents']
        if i>=29 and i<len(raw)-1 and not p:
            prefix=[Bar(**x) for x in raw[:i+1]]
            if m['strategy'] in EVENT_RULES:
                sig=event_signals(prefix,[r for r in records if r['available_at']<=b.time])[m['strategy']]['signal']
            else: sig=signal(m['strategy'],prefix)
            if sig:
                distance=max(1,round(indicators(prefix)['atr']*150))
                qty=size_order(s['cash_cents'],eq,cl,cl-distance)
                allowed=m['mode']=='experiment' and not halted and not blocked and qty>0 and b.volume>0
                if allowed: s['pending']={'reference':cl,'distance':distance,'qty':qty,'asof':b.time}
                s['decisions'].append({'time':b.time,'kind':'signal','reason':'next-opening paper proposal' if allowed else 'observed or risk-blocked'})
        s['curve'].append({'time':b.time,'equity_cents':eq});s['cursor']=i+1
        if s['cursor']==len(raw):
            s.update(state='completed',pending=None)
            if s['position'] or s['cash_cents']!=m['initial_cents']+sum(t['pnl_cents'] for t in s['trades']): raise RuntimeError('Historical ledger failed reconciliation')
        self._save(c,rid,s);return m|s
