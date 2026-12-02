"""Persistent, deterministic local experiment runner. No external order or AI transport.
All decisions use committed prefix bars. Each queue job commits atomically; failures
are retried at most 3 times. No network or arbitrary code in a task transaction.
"""
import json, uuid, time
from datetime import datetime,timedelta
from statistics import mean
from .agents import NAMES,EXTERNAL
from .market import Bar,fixture,indicators
from .strategies import RULES,signal
from .engine import Engine,Rejected,cents,equity_snapshot,size_order
from .stream import Tape
from .store import now
from .replay import backtest
from .research import holdout

MANDATORY={1,3,4,6,7,8,12,20,21,23,24}
MODES={'observation','manual','assisted','autonomous'}

def dump(x): return json.dumps(x,allow_nan=False,sort_keys=True)
def data(x): return json.loads(x) if x else None

def qualification(strategy):
    # Disjoint synthetic fixtures, fixed rule, no parameter fitting. Only a smoke gate.
    train=backtest(fixture('TRAIN',600,11),strategy,max_hold=20)
    test=backtest(fixture('TEST',600,12),strategy,max_hold=20)
    summary=lambda r:{'trades':len(r['trades']),'net_pnl':r['pnl'],'drawdown':r['max_drawdown']}
    return {'kind':'SYNTHETIC ENGINE SMOKE TEST ONLY','train':summary(train),'test':summary(test),
            'eligible':all(len(r['trades'])>=10 and r['pnl']>0 and r['max_drawdown']<.10 for r in (train,test)),
            'market_validated':False,'warning':'Not a real market strategy approval or independent profitability validation.'}

class Autonomous:
    def __init__(self,store): self.s=store; self.tape=Tape(store); self.engine=Engine(store)
    def start(self,department='Day Trading',strategy='Trend continuation',mode='observation',total=120,seed=77,experimental=False):
        if strategy not in RULES or mode not in MODES or not 35<=total<=600 or not 0<=seed<=1000000: raise Rejected('Invalid experiment settings')
        if mode=='autonomous' and not experimental: raise Rejected('Explicit synthetic experiment authorization required')
        q=qualification(strategy) if mode=='autonomous' else {'eligible':False,'market_validated':False,'kind':'not evaluated'}
        if mode=='autonomous' and not q['eligible']: raise Rejected('Strategy failed the synthetic smoke gate; use observation mode')
        rid=uuid.uuid4().hex; sym='DEMOA'+rid[:9].upper(); ts=now()
        with self.s.tx() as c:
            if c.execute("SELECT 1 FROM auto_runs WHERE state IN ('running','paused')").fetchone(): raise Rejected('Finish or cancel current run first')
            if not c.execute('SELECT 1 FROM portfolios WHERE name=?',(department,)).fetchone(): raise Rejected('Unknown department')
            c.execute('INSERT INTO auto_runs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(rid,sym,department,mode,'running',0,total,seed,strategy,dump(q),None,ts,ts))
            self.s.event(c,'auto_start',{'run':rid,'symbol':sym,'mode':mode,'source':'SYNTHETIC'})
        return self.status(rid)
    def _run(self,c,rid):
        r=c.execute('SELECT * FROM auto_runs WHERE id=?',(rid,)).fetchone()
        if not r: raise Rejected('Unknown simulation')
        return r
    def _bars(self,c,r,asof):
        return [Bar(**data(x[0])) for x in c.execute('SELECT payload FROM market_bars WHERE symbol=? AND asof<=? ORDER BY asof',(r['symbol'],asof))]
    def _enqueue(self,c,r,oid,agent,asof,kind='analysis',priority=10,payload=None):
        ident=f'{oid}:{agent}:{kind}'
        c.execute('INSERT OR IGNORE INTO auto_tasks(id,run_id,opportunity,agent,kind,priority,asof,payload,state,created) VALUES(?,?,?,?,?,?,?,?,?,?)',(ident,r['id'],oid,agent,kind,priority,asof,dump(payload or {}),'queued',now()))
    def _decision(self,c,r,oid,asof,decision,payload):
        c.execute('INSERT OR IGNORE INTO auto_decisions VALUES(?,?,?,?,?)',(oid,r['id'],asof,decision,dump(payload)))
    def configure(self,agent,enabled):
        if not 1<=agent<=25 or agent in MANDATORY and not enabled: raise Rejected('Mandatory agent cannot be disabled')
        with self.s.tx() as c: c.execute('UPDATE auto_agent_config SET enabled=? WHERE agent=?',(int(enabled),agent))
    def control(self,rid,action):
        with self.s.tx() as c:
            r=self._run(c,rid)
            if action=='pause' and r['state']=='running': state='paused'
            elif action=='resume' and r['state']=='paused':
                if c.execute("SELECT 1 FROM auto_tasks WHERE run_id=? AND state='dead'",(rid,)).fetchone(): raise Rejected('Dead task requires cancellation; fail closed')
                state='running'
            elif action=='cancel' and r['state'] in ('running','paused'):
                # Cancel entries; liquidate only at an already committed synthetic mark.
                mark=c.execute('SELECT * FROM marks WHERE symbol=?',(r['symbol'],)).fetchone()
                for p in c.execute('SELECT * FROM positions WHERE symbol=?',(r['symbol'],)).fetchall():
                    if not mark: raise Rejected('No mark for safe simulated liquidation')
                    self.engine.sell(p['id'],max(1,round(mark['price']*.9995))/100,'cancel-'+p['id'],'synthetic cancellation',conn=c)
                if mark:
                    for shadow in c.execute('SELECT * FROM auto_shadows WHERE run_id=? AND exit_price IS NULL',(rid,)).fetchall():
                        fill=max(1,round(mark['price']*.9995))
                        c.execute('UPDATE auto_shadows SET exit_price=?,exit_asof=?,pnl=?,reason=? WHERE id=?',(fill,mark['asof'],(fill-shadow['entry'])*shadow['qty']-200,'cancelled',shadow['id']))
                c.execute("UPDATE auto_tasks SET state='cancelled',finished=? WHERE run_id=? AND state='queued'",(now(),rid)); state='cancelled'
            else: raise Rejected('Invalid state transition')
            c.execute('UPDATE auto_runs SET state=?,pending=CASE WHEN ?=\'cancelled\' THEN NULL ELSE pending END,updated=? WHERE id=?',(state,state,now(),rid))
        return self.status(rid)
    def _entry(self,c,r,b):
        pending=data(r['pending']); out=None
        if not pending: return out
        oid=pending['opportunity']; entry=round(cents(b.open)*1.0005); distance=pending['distance']; stop=entry-distance; target=entry+2*distance
        reason=None
        if r['mode']!='autonomous' or not data(r['qualification'])['eligible']: reason='Mode or qualification invalid'
        elif b.time!=pending['expected_bar']: reason='Expired proposal or stale simulated bar'
        elif abs(entry-pending['reference'])>max(1,pending['reference']//100): reason='Opening gap exceeds entry range'
        elif stop<=0: reason='Invalid stop'
        elif not all(x['fully_marked'] for x in equity_snapshot(c).values()): reason='Unmarked portfolio exposure; autonomous entry blocked'
        else:
            try:
                out=self.engine.buy(r['department'],r['symbol'],entry/100,stop/100,target/100,'auto-entry-'+oid,'experimental '+r['strategy'],conn=c,managed={'asof':pending['asof'],'trail_bps':0,'max_bars':20},run_id=r['id'])
            except Rejected as e: reason=str(e)
        if out:
            # Prospectively define an alternative wider target before processing this bar.
            c.execute('INSERT INTO auto_shadows(id,run_id,position_id,asof,entry,stop,target,qty) VALUES(?,?,?,?,?,?,?,?)',('shadow-'+oid,r['id'],out['position_id'],b.time,entry,stop,entry+3*distance,out['qty']))
        self.s.event(c,'auto_execution',{'run':r['id'],'opportunity':oid,'filled':bool(out),'rejection':reason,'bar':b.time})
        c.execute('UPDATE auto_runs SET pending=NULL WHERE id=?',(r['id'],))
        return out
    def _shadow_marks(self,c,r,b,final=False):
        o,h,l,cl=map(cents,(b.open,b.high,b.low,b.close))
        for x in c.execute('SELECT * FROM auto_shadows WHERE run_id=? AND exit_price IS NULL',(r['id'],)).fetchall():
            reason=None; fill=None
            if o<=x['stop']: reason,fill='gap stop',o
            elif l<=x['stop']: reason,fill='stop-first',x['stop']
            elif o>=x['target'] or h>=x['target']: reason,fill='target',x['target']
            elif final or x['bars_seen']+1>=20: reason,fill='time/end',cl
            if fill is not None:
                if reason!='target': fill=max(1,round(fill*.9995))
                c.execute('UPDATE auto_shadows SET exit_price=?,exit_asof=?,pnl=?,reason=?,bars_seen=bars_seen+1 WHERE id=?',(fill,b.time,(fill-x['entry'])*x['qty']-200,reason,x['id']))
            else: c.execute('UPDATE auto_shadows SET bars_seen=bars_seen+1 WHERE id=?',(x['id'],))
    def tick(self,rid):
        """Advance one bar only when previous work is drained. Atomic fill+bar+cursor."""
        with self.s.tx() as c:
            r=self._run(c,rid)
            if r['state']!='running': return {'state':r['state']}
            if c.execute("SELECT 1 FROM auto_tasks WHERE run_id=? AND state='queued'",(rid,)).fetchone(): return {'state':'waiting for agents'}
            if c.execute("SELECT 1 FROM auto_tasks WHERE run_id=? AND state='dead'",(rid,)).fetchone():
                c.execute("UPDATE auto_runs SET state='paused',pending=NULL,updated=? WHERE id=?",(now(),rid)); return {'state':'paused: failed task'}
            if r['cursor']>=r['total']:
                c.execute("UPDATE auto_runs SET state='completed',pending=NULL,updated=? WHERE id=?",(now(),rid)); return {'state':'completed'}
            b=fixture('DEMOAUTO',r['total'],r['seed'])[r['cursor']]
            fill=self._entry(c,r,b)
            result=self.tape.append(r['symbol'],b,conn=c,run_id=rid)
            exits=result['exits']
            self._shadow_marks(c,r,b,final=r['cursor']+1==r['total'])
            if r['cursor']+1==r['total']:
                for p in c.execute('SELECT * FROM positions WHERE symbol=?',(r['symbol'],)).fetchall():
                    exits.append(self.engine.sell(p['id'],max(1,round(cents(b.close)*.9995))/100,'end-'+p['id'],'synthetic end',conn=c))
            oid=f'{rid}-{r["cursor"]}'
            for x in exits:
                self._enqueue(c,r,'exit-'+x['id'],25,b.time,'exit_audit',1,{'order':x['id']})
                self._enqueue(c,r,'exit-'+x['id'],22,b.time,'learning',2,{'order':x['id']})
            if r['cursor']>=29: self._enqueue(c,r,oid,1,b.time,'scan',3)
            c.execute('UPDATE auto_runs SET cursor=cursor+1,updated=? WHERE id=?',(now(),rid))
            return {'state':'advanced','asof':b.time,'fill':fill,'exits':exits}
    def _role(self,c,r,t,bars):
        i=t['agent']; b=bars[-1]; m=indicators(bars); sig=signal(r['strategy'],bars); distance=max(1,round(m['atr']*150)); price=cents(b.close)
        pos=c.execute('SELECT * FROM positions WHERE symbol=?',(r['symbol'],)).fetchone(); snap=equity_snapshot(c)[r['department']]
        state='ready'; finding={}; verdict='OBSERVE'
        if not c.execute('SELECT enabled FROM auto_agent_config WHERE agent=?',(i,)).fetchone()[0]: return 'disabled',{'reason':'user disabled optional role'},verdict
        if i in EXTERNAL: return 'blocked',{'required_data':EXTERNAL[i],'reason':'No authorized external provider connected'},verdict
        if i==1: finding={'signal':sig,'indicators':m}; verdict='CANDIDATE' if sig else 'NO TRADE'
        elif i==3: finding={'reference_cents':price,'distance_cents':distance,'next_bar_only':True,'max_gap_pct':1}
        elif i==4: finding={'stop_distance_cents':distance,'target_distance_cents':2*distance,'max_bars':20}
        elif i==5: finding={'qualification':data(r['qualification']),'prefix_bars':len(bars)}
        elif i==6: finding={'halt':c.execute("SELECT value FROM settings WHERE key='halt'").fetchone()[0]=='true','final_gate':'Engine.buy at next open','position_exists':bool(pos)}; verdict='NO TRADE' if finding['halt'] or pos else 'RECHECK'
        elif i==7: finding={'cash_cents':snap['cash'],'equity_cents':snap['equity'],'estimated_quantity':size_order(snap['cash'],snap['equity'],price,price-distance)}
        elif i==8: finding={'transport':'local simulator only','order_submitted':False,'permission':'central deterministic gate'}
        elif i==9: finding={'support':m['support'],'resistance':m['resistance'],'alerts':c.execute('SELECT COUNT(*) FROM alerts WHERE symbol=? AND triggered IS NULL',(r['symbol'],)).fetchone()[0]}
        elif i==12: finding={'role':'adjudication scheduled separately'}
        elif i==19: finding={'regime':'uptrend' if m['ema9']>m['ema21'] else 'downtrend','atr_pct':m['atr']/b.close,'method':'EMA proxy'}
        elif i==20: finding={'signal':sig,'synthetic_gate':data(r['qualification'])['eligible'],'rank':None,'expected_cost_cents':200+max(1,round(price*.001))}; verdict='CANDIDATE' if sig else 'NO TRADE'
        elif i==21: finding={'concerns':['Synthetic data only','No market validation','External evidence missing'],'extended':b.close>m['ema9']+3*m['atr'],'zero_volume':b.volume==0}; verdict='NO TRADE' if finding['extended'] or finding['zero_volume'] else 'EXPERIMENT ONLY'
        elif i==22: finding={'policy':'propose only after completed exits; never deploy automatically'}
        elif i==23: finding={'asof':b.time,'source':'SYNTHETIC','point_in_time':b.time==t['asof'],'positive_volume':b.volume>0}; verdict='RECHECK' if finding['point_in_time'] and finding['positive_volume'] else 'NO TRADE'
        elif i==24: finding={'clock':'synthetic sequence','external_execution':False,'paid_api_budget':0,'queue_failures':c.execute("SELECT COUNT(*) FROM auto_tasks WHERE run_id=? AND state='dead'",(r['id'],)).fetchone()[0]}
        elif i==25:
            xs=[x[0]/100 for x in c.execute("SELECT pnl FROM orders WHERE symbol=? AND side='SELL'",(r['symbol'],))]; wins=[x for x in xs if x>0]; losses=[-x for x in xs if x<0]
            finding={'closed_trades':len(xs),'net_pnl':sum(xs),'expectancy':mean(xs) if xs else None,'win_rate':len(wins)/len(xs) if xs else None,'profit_factor':sum(wins)/sum(losses) if losses else None}
        return state,finding,verdict
    def _adjudicate(self,c,r,t,bars):
        rows={x['agent']:data(x['result']) for x in c.execute("SELECT agent,result FROM auto_tasks WHERE opportunity=? AND state='done' AND kind IN ('scan','analysis')",(t['opportunity'],))}
        b=bars[-1]; reasons=[]
        if r['mode']!='autonomous': reasons.append('Observation/manual/assisted mode: no autonomous orders')
        if not data(r['qualification'])['eligible']: reasons.append('Synthetic gate not passed')
        if r['cursor']>=r['total']: reasons.append('No subsequent bar')
        if any(i not in rows or rows[i]['status']!='ready' for i in MANDATORY-{12}): reasons.append('Mandatory task unavailable')
        if any(rows.get(i,{}).get('recommendation')=='NO TRADE' for i in (1,6,20,21,23)): reasons.append('Agent veto')
        if rows.get(7,{}).get('findings',{}).get('estimated_quantity',0)<1: reasons.append('Insufficient budget')
        if c.execute('SELECT 1 FROM positions WHERE symbol=?',(r['symbol'],)).fetchone(): reasons.append('Position already open')
        if c.execute("SELECT value FROM settings WHERE key='halt'").fetchone()[0]=='true': reasons.append('Emergency halt')
        if not reasons:
            f=rows[3]['findings']; distance=f['distance_cents']; ref=f['reference_cents']
            qty=rows[7]['findings']['estimated_quantity']
            if 2*distance*qty<=round(ref*.001)*qty+200: reasons.append('Estimated round-trip friction exceeds gross target')
        decision='NO TRADE' if reasons else 'QUEUE EXPERIMENTAL PAPER ENTRY'
        payload={'decision':decision,'reasons':reasons,'source':'SYNTHETIC','market_validated':False,'external_roles_blocked':[i for i,v in rows.items() if v['status']=='blocked']}
        if not reasons:
            p={'opportunity':t['opportunity'],'asof':b.time,'expected_bar':(datetime.fromisoformat(b.time)+timedelta(minutes=1)).isoformat(),'distance':distance,'reference':ref}
            c.execute('UPDATE auto_runs SET pending=? WHERE id=?',(dump(p),r['id'])); payload['entry']=p
        self._decision(c,r,t['opportunity'],b.time,decision,payload)
        return 'ready',payload,decision
    def _learning(self,c,r,t,bars):
        order=c.execute('SELECT * FROM orders WHERE id=?',(data(t['payload'])['order'],)).fetchone(); out={'order':order['id'],'pnl_cents':order['pnl'],'proposal':'Compare fixed champion with EMA crossover on observed prefix; no promotion','status':'insufficient history','approved':False}
        if len(bars)>=100:
            candidates=list(dict.fromkeys([r['strategy'],'EMA crossover','MACD momentum'])); result=holdout(bars,candidates,max_hold=20)
            out.update(status='exploratory prefix holdout',selected=result['selected'],test_pnl=result['holdout']['pnl'],test_trades=len(result['holdout']['trades']),warning='Repeated synthetic prefix tests are not independent market validation.')
        c.execute('INSERT OR IGNORE INTO auto_learning VALUES(?,?,?,?)',(t['id'],r['id'],t['asof'],dump(out)))
        return 'ready',out,'RESEARCH ONLY'
    def work(self,rid):
        """One separately persisted task; SQLite serializes workers, no external calls."""
        with self.s.tx() as c:
            r=self._run(c,rid)
            if r['state']!='running': return None
            t=c.execute("SELECT * FROM auto_tasks WHERE run_id=? AND state='queued' ORDER BY priority,created,id LIMIT 1",(rid,)).fetchone()
            if not t: return None
            c.execute('SAVEPOINT agent_job'); started=time.perf_counter()
            try:
                bars=self._bars(c,r,t['asof'])
                if not bars or bars[-1].time!=t['asof']: raise ValueError('Missing as-of bar')
                if t['kind']=='adjudicate': result=self._adjudicate(c,r,t,bars)
                elif t['kind']=='learning': result=self._learning(c,r,t,bars)
                elif t['kind']=='exit_audit':
                    order=c.execute('SELECT * FROM orders WHERE id=?',(data(t['payload'])['order'],)).fetchone()
                    result=('ready',{'order':order['id'],'pnl_cents':order['pnl'],'quantity':order['qty'],'price_cents':order['price'],'exit_reason':order['reason']},'AUDITED')
                else: result=self._role(c,r,t,bars)
                status,findings,verdict=result
                payload={'agent_id':t['agent'],'agent':NAMES[t['agent']-1],'task_id':t['id'],'opportunity_id':t['opportunity'],'timestamp':now(),'asof':t['asof'],'ticker':r['symbol'],'status':status,'findings':findings,'recommendation':verdict,'source':'SYNTHETIC','cost_usd':0,'processing_ms':round((time.perf_counter()-started)*1000,3)}
                c.execute("UPDATE auto_tasks SET state='done',attempts=attempts+1,result=?,finished=? WHERE id=?",(dump(payload),now(),t['id']))
                c.execute('INSERT INTO agent_runs VALUES(?,?,?,?,?)',(t['id'],t['agent'],t['opportunity'],now(),dump(payload)))
                if t['kind']=='scan' and findings.get('signal'):
                    for i in range(2,26):
                        if i!=12: self._enqueue(c,r,t['opportunity'],i,t['asof'])
                    self._enqueue(c,r,t['opportunity'],12,t['asof'],'adjudicate',30)
                elif t['kind']=='scan': self._decision(c,r,t['opportunity'],t['asof'],'NO TRADE',{'reasons':['Rule did not match'],'source':'SYNTHETIC'})
                c.execute('RELEASE agent_job'); return payload
            except Exception as e:
                c.execute('ROLLBACK TO agent_job'); c.execute('RELEASE agent_job')
                dead=t['attempts']+1>=3
                c.execute('UPDATE auto_tasks SET state=?,attempts=attempts+1,error=?,finished=? WHERE id=?',('dead' if dead else 'queued',type(e).__name__+': '+str(e)[:200],now() if dead else None,t['id']))
                if dead: c.execute("UPDATE auto_runs SET state='paused',pending=NULL,updated=? WHERE id=?",(now(),rid))
                return {'status':'dead' if dead else 'retry','task_id':t['id']}
    def step(self,rid):
        result=self.tick(rid)
        for _ in range(80):
            if self.work(rid) is None: break
        return result
    def status(self,rid=None):
        with self.s.tx() as c:
            r=self._run(c,rid) if rid else c.execute('SELECT * FROM auto_runs ORDER BY created DESC LIMIT 1').fetchone()
            if not r: return {'run':None,'agents':[{'agent_id':i,'name':n} for i,n in enumerate(NAMES,1)],'paid_api_budget':0}
            run=dict(r); run['qualification']=data(run['qualification']); run['pending']=data(run['pending']); rid=r['id']
            counts=[dict(x) for x in c.execute('SELECT agent,state,COUNT(*) AS tasks FROM auto_tasks WHERE run_id=? GROUP BY agent,state',(rid,))]
            agents=[]
            for i,n in enumerate(NAMES,1):
                row=c.execute('SELECT state,result,error,finished FROM auto_tasks WHERE run_id=? AND agent=? ORDER BY created DESC LIMIT 1',(rid,i)).fetchone()
                agents.append({'agent_id':i,'name':n,'enabled':bool(c.execute('SELECT enabled FROM auto_agent_config WHERE agent=?',(i,)).fetchone()[0]),'latest':dict(row) if row else None})
                if row: agents[-1]['latest']['result']=data(row['result'])
            return {'run':run,'agents':agents,'task_counts':counts,'decisions':[dict(x)|{'payload':data(x['payload'])} for x in c.execute('SELECT * FROM auto_decisions WHERE run_id=? ORDER BY asof DESC LIMIT 50',(rid,))],'learning':[data(x[0]) for x in c.execute('SELECT payload FROM auto_learning WHERE run_id=? ORDER BY asof DESC LIMIT 30',(rid,))],'shadows':[dict(x) for x in c.execute("SELECT s.*,o.pnl AS actual_pnl FROM auto_shadows s LEFT JOIN orders o ON o.position_id=s.position_id AND o.side='SELL' WHERE s.run_id=? ORDER BY s.asof",(rid,))], 'orders':[dict(x) for x in c.execute('SELECT * FROM orders WHERE symbol=? ORDER BY timestamp',(r['symbol'],))],'paid_api_budget':0,'worker_heartbeat':next((x[0] for x in c.execute("SELECT value FROM settings WHERE key='worker_heartbeat'")),None),'source':'SYNTHETIC ONLY','mode_note':'Manual and assisted runs currently observe only; manual trading remains on the existing terminal.'}
