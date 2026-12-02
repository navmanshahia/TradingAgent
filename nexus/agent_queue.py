"""Persistent independently leased research-agent jobs.
Computations use frozen inputs outside the write transaction. No order authority.
"""
import argparse,json,uuid,time
from contextlib import nullcontext
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime,timezone
from .market import load_csv,Bar,indicators
from .historical import STRATEGIES
from .strategies import RULES,signal
from .evidence import EvidenceStore,analyze,event_signals,EVENT_RULES
from .agents import NAMES,EXTERNAL
from .engine import size_order,Rejected
from .replay import backtest
from .historical_paper import dump,digest,utc
from .store import Store,now
import re

def role(agent,meta,raw,evidence,results):
    b=[Bar(**x) for x in raw];last=b[-1];m=indicators(b);name=meta['strategy']
    ev=analyze(evidence)
    sig=event_signals(b,evidence)[name]['signal'] if name in EVENT_RULES else signal(name,b)
    if agent in EXTERNAL:
        r=ev[agent];return r['status'],r['findings']
    distance=max(.01,m['atr']*1.5)
    if agent==1: return 'ready',{'indicators':m,'signal':sig}
    if agent==3:return 'ready',{'reference':last.close,'signal':sig,'next_open_only':True}
    if agent==4:return 'ready',{'stop':last.close-distance,'target':last.close+2*distance,'max_hold_bars':30}
    if agent==5:
        if name not in RULES:return 'blocked',{'reason':'Technical backtest requires a technical rule; use historical event research separately'}
        r=backtest(b,name,initial=meta['initial_cents']/100)
        return 'ready',{'trades':len(r['trades']),'pnl':r['pnl'],'drawdown':r['max_drawdown'],'market_validated':False}
    if agent==6:return 'ready',{'risk_per_trade_fraction':.005,'position_limit_fraction':.10,'actual_execution':False,'veto':'Unverified historical data'}
    if agent==7:return 'ready',{'virtual_capital_cents':meta['initial_cents'],'quantity':size_order(meta['initial_cents'],meta['initial_cents'],round(last.close*100),round((last.close-distance)*100))}
    if agent==8:return 'ready',{'order_submitted':False,'mode':'research only'}
    if agent==9:return 'ready',{'support':m['support'],'resistance':m['resistance']}
    if agent==12:return 'ready',{'decision':'NO TRADE','reason':'Research only; no execution authorization','completed_roles':len(results),'blocked_roles':[x['agent_id'] for x in results if x['status']=='blocked']}
    if agent==19:return 'ready',{'regime':'uptrend' if m['ema9']>m['ema21'] else 'downtrend','atr_fraction':m['atr']/last.close}
    if agent==20:return 'ready',{'technical_matches':sum(signal(x,b) for x in RULES),'event_matches':sum(x['signal'] for x in event_signals(b,evidence).values())}
    if agent==21:return 'ready',{'veto':'No independently authenticated market data','extended':last.close>m['ema9']+3*m['atr'],'zero_volume':last.volume==0}
    if agent==22:return 'ready',{'proposal':'Evaluate a shadow challenger on a disjoint chronological holdout','approved':False}
    if agent==23:return 'ready',{'ohlcv_validated':True,'data_sha256':meta['data_sha256'],'point_in_time':last.time==meta['asof'],'market_verified':False}
    if agent==24:return 'ready',{'paid_api_cost_usd':0,'external_execution':False,'frozen_inputs':True}
    if agent==25:
        if name not in RULES:return 'blocked',{'reason':'No completed technical performance sample'}
        r=backtest(b,name,initial=meta['initial_cents']/100)
        pnl=[x['pnl'] for x in r['trades']]
        return 'ready',{'closed_trades':len(pnl),'net_pnl':sum(pnl),'win_rate':sum(x>0 for x in pnl)/len(pnl) if pnl else None,'market_validated':False}
    raise ValueError('Unknown research role')

class AgentQueue:
    def __init__(self,store):self.s=store
    def start(self,symbol,source,currency,csv_text,strategy='Trend continuation',initial=10000,*,conn=None):
        if not re.fullmatch(r'[A-Z0-9.\-]{1,15}',symbol) or symbol.startswith('DEMO') or not source.strip() or currency not in ('USD','CAD') or strategy not in STRATEGIES or not 1<=initial<=100000000:raise Rejected('Invalid research batch configuration')
        bars=[asdict(x)|{'time':utc(x.time)} for x in load_csv(csv_text)]
        if len(bars)<30 or bars[-1]['time']>utc(now()):raise Rejected('At least 30 completed historical bars required')
        ev=EvidenceStore(self.s).asof(symbol,bars[-1]['time'],conn=conn)
        bid=uuid.uuid4().hex;meta={'id':bid,'symbol':symbol,'source':source,'currency':currency,'strategy':strategy,'initial_cents':round(initial*100),'asof':bars[-1]['time'],'data_sha256':digest(bars),'evidence_sha256':digest(ev),'authorization':False}
        with (nullcontext(conn) if conn is not None else self.s.tx()) as c:
            c.execute('INSERT INTO research_agent_batches VALUES(?,?,?,?,?)',(bid,now(),dump(meta),dump(bars),dump(ev)))
            c.executemany("INSERT INTO research_agent_jobs(batch_id,agent,state,attempts) VALUES(?,?,'queued',0)",[(bid,i) for i in range(1,26)])
        return meta if conn is not None else self.status(bid)
    def _batch(self,c,bid):
        r=c.execute('SELECT * FROM research_agent_batches WHERE id=?',(bid,)).fetchone()
        if not r:raise Rejected('Unknown research agent batch')
        return r
    def status(self,bid):
        with self.s.tx() as c:
            r=self._batch(c,bid);jobs=[dict(x) for x in c.execute('SELECT agent,state,attempts,result,error FROM research_agent_jobs WHERE batch_id=? ORDER BY agent',(bid,))]
            for j in jobs:j['result']=json.loads(j['result']) if j['result'] else None;j['name']=NAMES[j['agent']-1]
            state='failed' if any(x['state']=='dead' for x in jobs) else 'completed' if all(x['state']=='done' for x in jobs) else 'running'
            return json.loads(r['meta'])|{'state':state,'jobs':jobs,'decision':'NO TRADE','authorization':False}
    def history(self):
        with self.s.tx() as c:ids=[x[0] for x in c.execute('SELECT id FROM research_agent_batches ORDER BY created DESC LIMIT 30')]
        return [self.status(i) for i in ids]
    def claim(self,bid,lease_seconds=120,agent=None):
        if not 1<=lease_seconds<=600 or (agent is not None and (type(agent) is not int or not 1<=agent<=25)):raise Rejected('Invalid lease or role')
        with self.s.tx() as c:
            r=self._batch(c,bid);t=time.time()
            c.execute("UPDATE research_agent_jobs SET state=CASE WHEN attempts>=3 THEN 'dead' ELSE 'queued' END,lease=NULL,token=NULL,error='worker lease expired' WHERE batch_id=? AND state='running' AND lease<=?",(bid,t))
            if c.execute("SELECT 1 FROM research_agent_jobs WHERE batch_id=? AND state='dead'",(bid,)).fetchone():return None
            query="SELECT agent FROM research_agent_jobs WHERE batch_id=? AND state='queued' AND (agent!=12 OR NOT EXISTS(SELECT 1 FROM research_agent_jobs WHERE batch_id=? AND agent!=12 AND state!='done'))"
            args=(bid,bid)
            if agent is not None:query+=' AND agent=?';args+=(agent,)
            j=c.execute(query+' ORDER BY agent LIMIT 1',args).fetchone()
            if not j:return None
            agent=j[0];token=uuid.uuid4().hex
            c.execute("UPDATE research_agent_jobs SET state='running',attempts=attempts+1,lease=?,token=? WHERE batch_id=? AND agent=?",(t+lease_seconds,token,bid,agent))
            results=[json.loads(x[0]) for x in c.execute("SELECT result FROM research_agent_jobs WHERE batch_id=? AND state='done' AND result IS NOT NULL",(bid,))] if agent==12 else []
            return {'batch_id':bid,'agent':agent,'token':token,'meta':json.loads(r['meta']),'bars':json.loads(r['bars']),'evidence':json.loads(r['evidence']),'results':results}
    def finish(self,job,result=None,error=None):
        with self.s.tx() as c:
            r=c.execute('SELECT * FROM research_agent_jobs WHERE batch_id=? AND agent=?',(job['batch_id'],job['agent'])).fetchone()
            if not r or r['state']!='running' or r['token']!=job['token'] or r['lease']<=time.time():return False
            if error:
                c.execute("UPDATE research_agent_jobs SET state=?,error=?,lease=NULL,token=NULL WHERE batch_id=? AND agent=?",('dead' if r['attempts']>=3 else 'queued',str(error)[:200],job['batch_id'],job['agent']))
            else:
                c.execute("UPDATE research_agent_jobs SET state='done',result=?,error=NULL,lease=NULL,token=NULL WHERE batch_id=? AND agent=?",(dump(result),job['batch_id'],job['agent']))
            return True
    def work(self,bid,agent=None):
        j=self.claim(bid,agent=agent)
        if not j:return False
        started=time.perf_counter()
        try:
            status,findings=role(j['agent'],j['meta'],j['bars'],j['evidence'],j['results'])
            out={'agent_id':j['agent'],'agent':NAMES[j['agent']-1],'status':status,'findings':findings,'asof':j['meta']['asof'],'source':j['meta']['source'],'authorization':False,'processing_ms':round((time.perf_counter()-started)*1000,3)}
        except Exception as e:
            self.finish(j,error=type(e).__name__);return True
        self.finish(j,out);return True
    def drain(self,bid,workers=4,max_rounds=80):
        if not 1<=workers<=8 or not 1<=max_rounds<=80:raise Rejected('Invalid worker settings')
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for _ in range(max_rounds):
                if not any(list(pool.map(lambda _:self.work(bid),range(workers)))):break
        return self.status(bid)

def main():
    p=argparse.ArgumentParser(description='Drain a persisted research agent batch');p.add_argument('batch');p.add_argument('--db');p.add_argument('--workers',type=int,default=4);a=p.parse_args()
    print(json.dumps(AgentQueue(Store(a.db)).drain(a.batch,a.workers),indent=2))
if __name__=='__main__':main()
