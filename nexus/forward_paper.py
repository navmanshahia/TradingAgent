"""Forward-only local paper execution from persisted licensed watch snapshots.
Strictly later opening than recorded decision receipt; no broker transport.
Single USD or CAD security/account. Explicit provider-open timestamp assumption.
"""
import json,re,uuid,os
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo
from .store import now
from .engine import Rejected
from .market import Bar,validate,indicators
from .strategies import RULES,signal
from .market_watch import INTERVALS
from .historical_paper import dump,digest
from .currency_ledger import CurrencyLedger,amount
from .settlement import calendar,available

def dt(x):
    d=datetime.fromisoformat(x.replace('Z','+00:00'))
    if d.tzinfo is None:raise Rejected('Timezone-aware timestamp required')
    return d.astimezone(timezone.utc)
def session(exchange,t,width):
    day=t.astimezone(ZoneInfo('America/New_York')).date()
    cal=calendar(exchange,day.year)
    try:
        sess=cal.date_to_session(str(day),direction='none')
        start=cal.session_open(sess).to_pydatetime().astimezone(timezone.utc)
        end=cal.session_close(sess).to_pydatetime().astimezone(timezone.utc)
    except (ValueError,KeyError):raise Rejected('Bar outside supported session') from None
    if t<start or t+width>end or (t-start)%width:raise Rejected('Misaligned full regular-session bar')
    return cal,sess,start,end
def next_open(exchange,t,width):
    cal,sess,_,end=session(exchange,t,width)
    if t+2*width<=end:return t+width
    return cal.session_open(cal.next_session(sess)).to_pydatetime().astimezone(timezone.utc)
class ForwardPaper:
    def __init__(self,store):self.s=store;self.l=CurrencyLedger(store)
    def create(self,symbol,currency,sector,exchange,interval,entitlement,strategy,initial=10000,experimental=False,provider_open_labels=False,research_profile_id=None):
        if experimental is not True or provider_open_labels is not True:raise Rejected('Explicit local paper experiment and provider open-label confirmation required')
        if not re.fullmatch(r'[A-Z0-9.\-]{1,15}',symbol) or symbol.startswith('DEMO') or currency not in ('CAD','USD') or exchange!={'CAD':'XTSE','USD':'XNYS'}[currency] or interval not in INTERVALS or entitlement not in ('realtime','delayed') or strategy not in RULES or not sector.strip() or len(sector)>100:raise Rejected('Invalid forward configuration')
        at=now();calendar(exchange,dt(at).year);rid=uuid.uuid4().hex
        with self.s.tx() as c:
            a=self.l.create('Forward '+symbol,currency,{currency:initial},1.0,at,'Single currency; no FX exposure',execution_mode='managed',settlement_mode='t1',conn=c)
            if research_profile_id:
                from .evolution import EvolutionLab
                profile=EvolutionLab(self.s)._active(c,research_profile_id)
                if profile['symbol']!=symbol or profile['currency']!=currency:raise Rejected('Incompatible research profile')
            meta={'research_profile_id':research_profile_id,'id':rid,'account_id':a['id'],'symbol':symbol,'currency':currency,'sector':sector.strip().casefold(),'exchange':exchange,'interval':interval,'entitlement':entitlement,'strategy':strategy,'created':at,'authorization':False,'warning':'Local forward paper simulation; owner must verify source entitlement and open labels. No real orders. Completed bars received later; modeled protective fills not executable quotes.'}
            state={'state':'paused','last_open':None,'proposal':None,'reason':'Explicit resume required','processed':0,'last_snapshot':None}
            c.execute('INSERT INTO forward_paper VALUES(?,?,?,?,?)',(rid,a['id'],at,dump(meta),dump(state)))
        return self.status(rid)
    def _get(self,c,rid):
        r=c.execute('SELECT meta,state FROM forward_paper WHERE id=?',(rid,)).fetchone()
        if not r:raise Rejected('Unknown forward paper run')
        return json.loads(r[0]),json.loads(r[1])
    def _save(self,c,rid,s):c.execute('UPDATE forward_paper SET state=? WHERE id=?',(dump(s),rid))
    def status(self,rid):
        with self.s.tx() as c:
            m,s=self._get(c,rid)
            observations=[json.loads(x[0]) for x in c.execute('SELECT payload FROM forward_observations WHERE run_id=? ORDER BY asof DESC LIMIT 30',(rid,))]
        return m|s|{'account':self.l.status(m['account_id']),'observations':observations}
    def history(self):
        with self.s.tx() as c:ids=[r[0] for r in c.execute('SELECT id FROM forward_paper ORDER BY created DESC LIMIT 50')]
        return [self.status(i) for i in ids]
    def control(self,rid,action):
        with self.s.tx() as c:
            m,s=self._get(c,rid)
            if s['state']=='stopped':raise Rejected('Stopped run is immutable')
            if action=='resume':s.update(state='active',reason='Awaiting fresh snapshot',proposal=None)
            elif action=='pause':s.update(state='paused',reason='Operator paused; exits not processed until resumed',proposal=None)
            elif action=='stop':
                a=self.l._load(c,m['account_id'])
                if a['lots'] or a['pending']:raise Rejected('Cannot stop while exposure remains; resume to process protective exits')
                s.update(state='stopped',reason='Operator stopped',proposal=None)
            else:raise Rejected('Invalid forward action')
            self._save(c,rid,s)
        return self.status(rid)
    def _parameters(self,c,m,at,latest):
        if not m.get('research_profile_id'):return {'strategy':m['strategy'],'atr_multiplier':1.5,'reward_risk':2,'max_hold':30,'version_id':None}
        from .evolution import EvolutionLab,fingerprint
        lab=EvolutionLab(self.s);p=lab._active(c,m['research_profile_id']);v=lab._version(c,p['active_version'])
        if p['symbol']!=m['symbol'] or p['currency']!=m['currency'] or not v['evaluation_id'] or v['rule_hash']!=fingerprint():raise Rejected('No compatible promoted version')
        e=c.execute('SELECT payload,test_end,created FROM evolution_evaluations WHERE id=?',(v['evaluation_id'],)).fetchone()
        if not e:raise Rejected('Missing research evaluation')
        result=json.loads(e['payload'])
        if not result.get('eligible') or result.get('promoted_version')!=v['id'] or not e['test_end'] or dt(e['test_end'])>=latest or dt(e['created'])>at or dt(v['created'])>at:raise Rejected('Research version not available before forward decision')
        return v['parameters']|{'version_id':v['id']}
    def tick(self,rid,*,clock=None):
        if os.getenv('NEXUS_ENABLE_FORWARD_PAPER')!='1':raise Rejected('Forward paper disabled; opt in locally')
        at=clock or datetime.now(timezone.utc)
        if at.tzinfo is None:raise Rejected('Timezone-aware receipt time required')
        at=at.astimezone(timezone.utc);stamp=at.isoformat()
        with self.s.tx() as c:
            m,s=self._get(c,rid)
            if s['state']!='active':return {'state':s['state'],'authorization':False}
            snap=c.execute('SELECT payload FROM watch_snapshots WHERE symbol=? AND interval=? AND entitlement=?',(m['symbol'],m['interval'],m['entitlement'])).fetchone()
            attempt=c.execute('SELECT id,state FROM watch_attempts WHERE symbol=? AND interval=? AND entitlement=? ORDER BY requested DESC LIMIT 1',(m['symbol'],m['interval'],m['entitlement'])).fetchone()
            if not snap or not attempt or attempt['state']!='completed':return {'state':'awaiting successful snapshot','authorization':False}
            p=json.loads(snap[0]);width=timedelta(minutes=INTERVALS[m['interval']])
            if p['id']!=attempt['id'] or dt(p['fetched_at'])>at or p['freshness']!='within configured age window' or not timedelta(0)<=at-dt(p['estimated_available_at'])<=2*width+timedelta(minutes=2):
                return {'state':'stale or mismatched snapshot','authorization':False}
            if p['id']==s['last_snapshot']:return {'state':'duplicate snapshot','authorization':False}
            # Every row must be causally available and agree with the confirmed open-label convention.
            rows=[]
            for row in p['bars']:
                b=Bar(**row['bar']);end=dt(b.time);opening=end-width
                raw=datetime.strptime(row['provider_timestamp'],'%Y-%m-%d %H:%M:%S').replace(tzinfo=ZoneInfo('America/New_York')).astimezone(timezone.utc)
                if raw!=opening or dt(row['estimated_available_at'])>dt(p['fetched_at']) or end>at:raise Rejected('Invalid snapshot availability or timestamp convention')
                session(m['exchange'],opening,width);rows.append((opening,b))
            validate([b for _,b in rows])
            if not rows or rows[-1][1].time!=p['asof']:raise Rejected('Snapshot tail mismatch')
            # No retroactive first entry: start only after account creation.
            last=dt(s['last_open']) if s['last_open'] else None
            new=[(o,b) for o,b in rows if (o>last if last else dt(b.time)>dt(m['created']))]
            if not new:return {'state':'awaiting first new bar','authorization':False}
            # Preflight the whole unseen span before touching the ledger. Missing bars block.
            expected=next_open(m['exchange'],last,width) if last else new[0][0]
            for o,b in new:
                if o!=expected:
                    s.update(state='blocked',reason='Missing session bar; restore contiguous source before resume',proposal=None)
                    self._save(c,rid,s);return {'state':'blocked','reason':s['reason'],'authorization':False}
                expected=next_open(m['exchange'],o,width)
            aid=m['account_id'];outcomes=[]
            halted=c.execute("SELECT value FROM settings WHERE key='halt'").fetchone()[0]=='true'
            if halted:s['proposal']=None
            for o,b in new:
                proposal=s['proposal'];entry=None
                if proposal and o>dt(proposal['decision_at']):
                    s['proposal']=None
                    if o<=dt(proposal['expires_at']) and not halted:
                        try:
                            self.l.queue(aid,'fwd-entry-'+str(s['processed']),m['symbol'],proposal['qty'],proposal['cap'],proposal['stop'],proposal['target'],max_bars=proposal['max_hold'],conn=c,run_id=rid)
                            entry={'state':'queued','proposal':proposal}
                        except Rejected as e:entry=str(e)
                    else:entry='proposal expired or halted'
                outcome=self.l.advance(aid,'fwd-bar-'+str(s['processed']),b.time,1.0,p['source'],[{'symbol':m['symbol'],'currency':m['currency'],'sector':m['sector'],'open':b.open,'high':b.high,'low':b.low,'close':b.close,'volume':b.volume}],conn=c,run_id=rid)
                obs={'asof':b.time,'opening':o.isoformat(),'received_at':stamp,'snapshot_id':p['id'],'entry_decision':entry,'outcome':outcome['details'],'bar_hash':digest(b.__dict__),'bar':b.__dict__.copy(),'source':p['source']}
                c.execute('INSERT INTO forward_observations VALUES(?,?,?)',(rid,b.time,dump(obs)))
                s['last_open']=o.isoformat();s['processed']+=1;outcomes.append(obs)
            # Decide only on newest received bar, never on each historical bar in a batch.
            acct=self.l._load(c,aid);prefix=[b for _,b in rows]
            reason='Snapshot processed'
            if not halted and not acct['lots'] and not acct['pending'] and not s['proposal'] and len(prefix)>=30:
                try:params=self._parameters(c,m,at,dt(prefix[-1].time))
                except Rejected as e:params=None;reason=str(e)
                if params and signal(params['strategy'],prefix):
                    b=prefix[-1];cap=max(amount(b.close)+1,round(amount(b.close)*1.01));stop=amount(b.close)-max(1,round(indicators(prefix)['atr']*params['atr_multiplier']*100));eq=self.l._value(acct)[0]
                    qty=max(0,min((available(acct,m['currency'])-100)//cap,eq//10//cap,(eq//200-200)//max(1,cap-stop),b.volume//100))
                    if qty and stop>0:s['proposal']={'decision_at':stamp,'signal_asof':b.time,'expires_at':(at+3*width).isoformat(),'qty':qty,'cap':cap/100,'stop':stop/100,'target':(cap+round(params['reward_risk']*(cap-stop)))/100,'max_hold':params['max_hold'],'parameters':params}
            s.update(last_snapshot=p['id'],reason=reason)
            self._save(c,rid,s)
            return {'state':'processed','bars':len(outcomes),'proposal':s['proposal'],'authorization':False}
