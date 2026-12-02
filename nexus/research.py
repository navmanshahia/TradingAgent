"""Offline, isolated research; no persistent trading permissions or broker access."""
import math, random, statistics, uuid, json
from datetime import datetime, timezone
from .market import validate
from .replay import backtest
from .strategies import RULES
from .store import now

def bootstrap(trades,initial=10000,paths=300,seed=42,block=5):
    if not 1<=paths<=2000 or not 1<=block<=100: raise ValueError('Invalid bootstrap settings')
    xs=[t['pnl'] for t in trades]
    if len(xs)<10: return {'status':'insufficient trades','sample_size':len(xs)}
    rng=random.Random(seed); ends=[]; dds=[]
    for _ in range(paths):
        sample=[]
        while len(sample)<len(xs):
            start=rng.randrange(len(xs)); sample.extend(xs[(start+i)%len(xs)] for i in range(block))
        eq=peak=initial; dd=0
        for pnl in sample[:len(xs)]:
            eq+=pnl; peak=max(peak,eq); dd=max(dd,(peak-eq)/peak)
        ends.append(eq-initial); dds.append(dd)
    def quant(a,p): return sorted(a)[round((len(a)-1)*p)]
    return {'status':'exploratory','sample_size':len(xs),'paths':paths,'block':block,'pnl_p05':quant(ends,.05),'pnl_median':quant(ends,.5),'pnl_p95':quant(ends,.95),'drawdown_p95':quant(dds,.95),'negative_path_fraction':sum(x<0 for x in ends)/paths,'warning':'Conditional on observed trades; not a forecast or validation.'}

def holdout(bars,candidates,initial=10000,slippage_bps=5,fee=1,max_hold=30,split=.6,embargo=5):
    validate(bars)
    if len(bars)<100 or not .5<=split<=.8 or not 1<=embargo<=100 or not 1<=len(candidates)<=20 or len(set(candidates))!=len(candidates) or any(x not in RULES for x in candidates): raise ValueError('Insufficient data or invalid candidates/settings')
    cut=int(len(bars)*split); train=bars[:cut]; test=bars[cut+embargo:]
    if len(test)<31: raise ValueError('Holdout too short')
    def run(bs,s): return backtest(bs,s,initial,slippage_bps,fee,max_hold)
    # Only training results choose a candidate; no selection on test outcomes.
    trials=[run(train,s) for s in candidates]
    winner=max(trials,key=lambda r:(r['pnl']/initial-r['max_drawdown'],r['strategy']))
    result=run(test,winner['strategy']); benchmark=(test[-1].close/test[0].open-1)*initial
    return {'id':uuid.uuid4().hex,'status':'exploratory, not approved','train_start':train[0].time,'train_end':train[-1].time,'test_start':test[0].time,'test_end':test[-1].time,'embargo_bars':embargo,'selection_metric':'training net return minus maximum drawdown','training':[{'strategy':r['strategy'],'pnl':r['pnl'],'drawdown':r['max_drawdown'],'trades':len(r['trades'])} for r in trials],'selected':winner['strategy'],'holdout':result,'buy_hold_gross_pnl':benchmark,'bootstrap':bootstrap(result['trades'],initial),'warning':'Single chronological split, not independent validation; repeated use contaminates holdout. Benchmark excludes costs.'}

def tournament(bars,candidates,**kwargs):
    validate(bars)
    if not 1<=len(candidates)<=20 or len(set(candidates))!=len(candidates): raise ValueError('Invalid candidates')
    return {'id':uuid.uuid4().hex,'mode':'ISOLATED RESEARCH','results':[backtest(bars,s,**kwargs) for s in candidates],'warning':'Same interval comparisons are exploratory, not out-of-sample selection.'}

def save_experiment(store,result):
    with store.tx() as c: c.execute('INSERT INTO experiments VALUES(?,?,?)',(result['id'],now(),json.dumps(result,allow_nan=False)))

def save_agents(store,result):
    with store.tx() as c:
        for a in result['agents']: c.execute('INSERT INTO agent_runs VALUES(?,?,?,?,?)',(a['task_id'],a['agent_id'],a['opportunity_id'],a['timestamp'],json.dumps(a,allow_nan=False)))

def prediction(store,symbol,asof,expires,direction,reference,source):
    from .engine import cents
    if direction not in ('up','down','flat') or source!='SYNTHETIC TAPE': raise ValueError('Only explicitly simulated predictions supported')
    start=datetime.fromisoformat(asof); end=datetime.fromisoformat(expires)
    if not start.tzinfo or not end.tzinfo or end<=start: raise ValueError('Invalid prediction horizon')
    p={'id':uuid.uuid4().hex,'symbol':symbol,'asof':start.astimezone(timezone.utc).isoformat(),'expires':end.astimezone(timezone.utc).isoformat(),'direction':direction,'reference_cents':cents(reference),'source':source,'model':'user supplied','probability':None}
    with store.tx() as c:
        mark=c.execute('SELECT * FROM marks WHERE symbol=?',(symbol,)).fetchone()
        if not mark or mark['asof']!=p['asof'] or mark['price']!=p['reference_cents']: raise ValueError('Prediction must use latest committed tape mark')
        c.execute('INSERT INTO predictions VALUES(?,?,?)',(p['id'],now(),json.dumps(p)))
    return p

def evaluate_predictions(store):
    results=[]
    with store.tx() as c:
        for row in c.execute('SELECT * FROM predictions WHERE id NOT IN (SELECT id FROM outcomes)').fetchall():
            p=json.loads(row['payload']); bar=c.execute('SELECT * FROM market_bars WHERE symbol=? AND asof>=? ORDER BY asof LIMIT 1',(p['symbol'],p['expires'])).fetchone()
            if not bar: continue
            from .engine import cents
            price=cents(json.loads(bar['payload'])['close']); delta=price-p['reference_cents']; actual='up' if delta>0 else 'down' if delta<0 else 'flat'; r={'id':p['id'],'observed_at':bar['asof'],'price_cents':price,'actual':actual,'correct':actual==p['direction']}
            c.execute('INSERT INTO outcomes VALUES(?,?,?)',(p['id'],now(),json.dumps(r))); results.append(r)
    return results
