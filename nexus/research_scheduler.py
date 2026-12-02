"""Durable, opt-in market research scheduler. Never sends orders or calls paid AI.
A fenced schedule lease covers provider polling. Batch creation and publication
are atomic; completed-bar timestamps never produce a second batch for a schedule.
"""
import argparse,csv,io,json,os,re,time,uuid
from datetime import datetime,timezone
from .store import Store,now
from .engine import Rejected
from .market_watch import MarketWatch,INTERVALS
from .agent_queue import AgentQueue
from .historical import STRATEGIES
from .historical_paper import dump
from .providers import ProviderUnavailable

class ResearchScheduler:
    def __init__(self,store):self.s=store;self.q=AgentQueue(store)
    def create(self,symbol,currency,interval,entitlement,strategy,seconds=900):
        if not re.fullmatch(r'[A-Z0-9.\-]{1,15}',symbol) or symbol.startswith('DEMO') or currency not in ('USD','CAD') or interval not in INTERVALS or entitlement not in ('realtime','delayed') or strategy not in STRATEGIES or type(seconds) is not int or not 60<=seconds<=86400:raise Rejected('Invalid research schedule')
        sid=uuid.uuid4().hex;meta={'symbol':symbol,'currency':currency,'interval':interval,'entitlement':entitlement,'strategy':strategy,'seconds':seconds}
        with self.s.tx() as c:
            if c.execute("SELECT 1 FROM research_schedules WHERE symbol=? AND interval=? AND entitlement=?",(symbol,interval,entitlement)).fetchone():raise Rejected('Schedule already exists')
            c.execute('INSERT INTO research_schedules VALUES(?,?,?,?,?,?,?,?,?,?)',(sid,symbol,interval,entitlement,dump(meta),'paused',0,None,None,now()))
        return self.status(sid)
    def status(self,sid):
        with self.s.tx() as c:
            row=c.execute('SELECT * FROM research_schedules WHERE id=?',(sid,)).fetchone()
            if not row:raise Rejected('Unknown research schedule')
            cycles=[dict(r) for r in c.execute('SELECT asof,batch_id,created FROM scheduled_batches WHERE schedule_id=? ORDER BY asof DESC LIMIT 20',(sid,))]
            state=row['state'];next_due=row['next_due'];meta=json.loads(row['meta'])
        for x in cycles:x['batch_state']=self.q.status(x['batch_id'])['state']
        return meta|{'id':sid,'state':state,'next_due_epoch':next_due,'batches':cycles,'authorization':False}
    def history(self):
        with self.s.tx() as c:ids=[r[0] for r in c.execute('SELECT id FROM research_schedules ORDER BY created DESC LIMIT 100')]
        return [self.status(sid) for sid in ids]
    def control(self,sid,action):
        if action not in ('resume','pause'):raise Rejected('Invalid schedule action')
        with self.s.tx() as c:
            r=c.execute('SELECT state FROM research_schedules WHERE id=?',(sid,)).fetchone()
            if not r:raise Rejected('Unknown research schedule')
            if action=='resume':
                if r[0]=='paused':c.execute("UPDATE research_schedules SET state='active',next_due=0,lease=NULL,token=NULL WHERE id=?",(sid,))
            else:c.execute("UPDATE research_schedules SET state='paused',lease=NULL,token=NULL WHERE id=?",(sid,))
        return self.status(sid)
    def claim(self,t):
        with self.s.tx() as c:
            r=c.execute("SELECT * FROM research_schedules WHERE state='active' AND next_due<=? AND (lease IS NULL OR lease<=?) ORDER BY next_due,id LIMIT 1",(t,t)).fetchone()
            if not r:return None
            token=uuid.uuid4().hex
            c.execute('UPDATE research_schedules SET lease=?,token=? WHERE id=?',(t+300,token,r['id']))
            return {'id':r['id'],'token':token,'meta':json.loads(r['meta'])}
    def _complete(self,claim,snapshot,t,error=None):
        sid=claim['id'];meta=claim['meta'];bid=None;state='blocked' if error else 'stale'
        with self.s.tx() as c:
            r=c.execute('SELECT * FROM research_schedules WHERE id=?',(sid,)).fetchone()
            if not r or r['state']!='active' or r['token']!=claim['token'] or r['lease']<=t:return {'state':'lease lost','authorization':False}
            if snapshot is not None and snapshot['freshness']=='within configured age window' and len(snapshot['bars'])>=30:
                at=snapshot['asof'];previous=c.execute('SELECT MAX(asof) FROM scheduled_batches WHERE schedule_id=?',(sid,)).fetchone()[0]
                if previous and at<=previous:state='duplicate or older bar'
                else:
                    buf=io.StringIO();writer=csv.DictWriter(buf,fieldnames=['time','open','high','low','close','volume']);writer.writeheader();writer.writerows(x['bar'] for x in snapshot['bars'])
                    batch=self.q.start(meta['symbol'],snapshot['source'],meta['currency'],buf.getvalue(),meta['strategy'],conn=c)
                    if batch['asof']!=at:raise Rejected('Snapshot timestamp mismatch')
                    bid=batch['id'];c.execute('INSERT INTO scheduled_batches VALUES(?,?,?,?)',(sid,at,bid,now()));state='queued'
            c.execute('UPDATE research_schedules SET next_due=?,lease=NULL,token=NULL WHERE id=?',(t+meta['seconds'],sid))
            c.execute('INSERT INTO research_schedule_events VALUES(?,?,?,?,?)',(uuid.uuid4().hex,sid,now(),state,error))
        return {'schedule_id':sid,'state':state,'batch_id':bid,'authorization':False}
    def tick(self,*,clock=None,watch=None):
        if os.getenv('NEXUS_ENABLE_RESEARCH_SCHEDULER')!='1':raise ProviderUnavailable('Research scheduler disabled; explicit local opt-in required')
        clock=clock or (lambda:datetime.now(timezone.utc))
        at=clock();j=self.claim(at.timestamp())
        if not j:return {'state':'idle','authorization':False}
        m=j['meta']
        try:
            snapshot=(watch or MarketWatch(self.s)).poll(m['symbol'],m['interval'],m['entitlement'],clock=at)
            if snapshot['symbol']!=m['symbol'] or snapshot['interval']!=m['interval'] or snapshot['requested_entitlement']!=m['entitlement']:raise Rejected('Provider snapshot mismatch')
            return self._complete(j,snapshot,clock().timestamp())
        except (ProviderUnavailable,ValueError,KeyError,TypeError) as e:
            return self._complete(j,None,clock().timestamp(),type(e).__name__)
    def drain_scheduled(self):
        # Existing SQL job leases are authoritative, including after scheduler restart.
        with self.s.tx() as c:
            rows=[r[0] for r in c.execute("SELECT b.batch_id FROM scheduled_batches b JOIN research_schedules s ON s.id=b.schedule_id WHERE s.state='active' AND EXISTS(SELECT 1 FROM research_agent_jobs j WHERE j.batch_id=b.batch_id AND j.state IN ('queued','running')) AND NOT EXISTS(SELECT 1 FROM research_agent_jobs j WHERE j.batch_id=b.batch_id AND j.state='dead') ORDER BY b.created LIMIT 10")]
        for bid in rows:
            if self.q.work(bid):return bid
        return None
    def events(self,sid):
        self.status(sid)
        with self.s.tx() as c:return [dict(r) for r in c.execute('SELECT created,state,error FROM research_schedule_events WHERE schedule_id=? ORDER BY created DESC LIMIT 100',(sid,))]

def main():
    p=argparse.ArgumentParser(description='Explicit local continuous market research scheduler');p.add_argument('--db');p.add_argument('--once',action='store_true');p.add_argument('--seconds',type=int,default=5);a=p.parse_args()
    if not 1<=a.seconds<=60:p.error('Worker delay must be 1–60 seconds')
    s=ResearchScheduler(Store(a.db))
    while True:
        try:
            result=s.tick();print(json.dumps(result),flush=True)
            for _ in range(25):
                if not s.drain_scheduled():break
        except ProviderUnavailable as e:
            print(json.dumps({'state':'blocked','reason':str(e)}),flush=True);return
        if a.once:return
        time.sleep(a.seconds)
if __name__=='__main__':main()
