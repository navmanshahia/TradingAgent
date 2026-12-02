"""Independent, synchronized historical strategy shadow portfolios.
Every member owns equal initial capital. Group steps are atomic and use one frozen dataset.
No result changes the live/synthetic trading strategy.
"""
import json,uuid,hashlib
from pathlib import Path
from .historical_paper import HistoricalPaper,dump
from .historical import STRATEGIES
from .engine import Rejected
from .store import now

def rule_fingerprint():
    h=hashlib.sha256()
    for name in ('strategies.py','evidence.py','market.py','historical_paper.py','engine.py'):
        h.update(name.encode());h.update((Path(__file__).parent/name).read_bytes())
    return h.hexdigest()

def metrics(m,s):
    initial=m['initial_cents'];end=s['equity_cents'];peak=initial;dd=0
    for x in s['curve']:
        peak=max(peak,x['equity_cents']);dd=max(dd,(peak-x['equity_cents'])/peak)
    wins=[t['pnl_cents'] for t in s['trades'] if t['pnl_cents']>0]
    losses=[-t['pnl_cents'] for t in s['trades'] if t['pnl_cents']<0]
    return {'run_id':m['id'],'strategy':m['strategy'],'state':s['state'],'cursor':s['cursor'],'cash_cents':s['cash_cents'],'equity_cents':end,'net_return':(end-initial)/initial,'max_drawdown':dd,'trades':len(s['trades']),'win_rate':len(wins)/len(s['trades']) if s['trades'] else None,'profit_factor':sum(wins)/sum(losses) if losses else None,'score':(end-initial)/initial-dd,'reconciles':s['cash_cents']==initial+sum(t['pnl_cents'] for t in s['trades']) if not s['position'] else None}

class ShadowLeague:
    def __init__(self,store):self.s=store;self.paper=HistoricalPaper(store)
    def start(self,symbol,source,currency,csv_text,strategies,champion,initial=10000,experimental=False):
        if not experimental:raise Rejected('Explicit isolated shadow experiment authorization required')
        if not 2<=len(strategies)<=8 or len(set(strategies))!=len(strategies) or champion not in strategies or any(x not in STRATEGIES for x in strategies):raise Rejected('Choose 2–8 distinct strategies and an included champion')
        m,b,e,s=self.paper._prepare(symbol,source,currency,csv_text,champion,initial,'experiment',True)
        lid=uuid.uuid4().hex
        meta={'id':lid,'symbol':symbol,'source':m['source'],'currency':currency,'initial_per_portfolio_cents':m['initial_cents'],'champion':champion,'strategies':strategies,'data_sha256':m['data_sha256'],'evidence_sha256':m['evidence_sha256'],'rule_sha256':rule_fingerprint(),'start':b[0]['time'],'end':b[-1]['time'],'bars':len(b),'created':now(),'authorization':False}
        with self.s.tx() as c:
            c.execute('INSERT INTO shadow_leagues VALUES(?,?,?)',(lid,meta['created'],dump(meta)))
            for strategy in strategies:
                mm=m|{'id':uuid.uuid4().hex,'strategy':strategy,'shadow_league_id':lid}
                self.paper._insert(c,mm,b,e,s)
                c.execute('INSERT INTO shadow_members VALUES(?,?,?)',(lid,mm['id'],strategy))
            return self._status(c,lid)
    def _meta(self,c,lid):
        row=c.execute('SELECT meta FROM shadow_leagues WHERE id=?',(lid,)).fetchone()
        if not row:raise Rejected('Unknown shadow league')
        return json.loads(row[0])
    def _members(self,c,lid):
        return [r[0] for r in c.execute('SELECT run_id FROM shadow_members WHERE league_id=? ORDER BY strategy',(lid,))]
    def _status(self,c,lid):
        m=self._meta(c,lid);rows=[]
        for rid in self._members(c,lid):
            mm,_,_,s=self.paper._load(c,rid);rows.append(metrics(mm,s))
        if len({(r['cursor'],r['state']) for r in rows})!=1:raise RuntimeError('Shadow members out of sync')
        rows.sort(key=lambda r:(-r['score'],r['strategy']))
        return m|{'state':rows[0]['state'],'cursor':rows[0]['cursor'],'portfolios':rows,'warning':'Same-interval comparison is exploratory. Scores are not a deployment decision.'}
    def status(self,lid):
        with self.s.tx() as c:return self._status(c,lid)
    def history(self):
        with self.s.tx() as c:return [self._status(c,r[0]) for r in c.execute('SELECT id FROM shadow_leagues ORDER BY created DESC LIMIT 30').fetchall()]
    def step(self,lid,count=1):
        if type(count) is not int or not 1<=count<=20:raise Rejected('Step count must be 1–20')
        with self.s.tx() as c:
            meta=self._meta(c,lid)
            if meta['rule_sha256']!=rule_fingerprint():raise Rejected('Strategy implementation changed; create a new league')
            for _ in range(count):
                current=self._status(c,lid)
                if current['state']!='running':break
                for rid in self._members(c,lid):self.paper._advance(c,rid,*self.paper._load(c,rid))
            return self._status(c,lid)
    def control(self,lid,action):
        with self.s.tx() as c:
            self._meta(c,lid)
            for rid in self._members(c,lid):
                m,b,_,s=self.paper._load(c,rid);self.paper._control(c,rid,m,b,s,action)
            return self._status(c,lid)
    def propose(self,training_id,holdout_id):
        """Preselect on training only; holdout must be disjoint and strictly later."""
        with self.s.tx() as c:
            train=self._status(c,training_id);test=self._status(c,holdout_id)
            if train['state']!='completed' or test['state']!='completed':raise Rejected('Both leagues must be completed')
            if any(train[k]!=test[k] for k in ('symbol','currency','champion','initial_per_portfolio_cents','rule_sha256')) or set(train['strategies'])!=set(test['strategies']):raise Rejected('Comparable datasets, rules and strategy sets required')
            if train['end']>=test['start'] or train['data_sha256']==test['data_sha256']:raise Rejected('Holdout must strictly follow training without overlap')
            if c.execute('SELECT 1 FROM strategy_reviews WHERE holdout_id=?',(holdout_id,)).fetchone():raise Rejected('Holdout already consumed for a review')
            champion=train['champion'];candidate=next(r for r in train['portfolios'] if r['strategy']!=champion)
            baseline=next(r for r in test['portfolios'] if r['strategy']==champion)
            observed=next(r for r in test['portfolios'] if r['strategy']==candidate['strategy'])
            train_base=next(r for r in train['portfolios'] if r['strategy']==champion)
            eligible=(candidate['score']>train_base['score'] and observed['score']>baseline['score'] and observed['net_return']>0 and observed['max_drawdown']<=.10 and candidate['trades']>=10 and observed['trades']>=10)
            out={'id':uuid.uuid4().hex,'training_id':training_id,'holdout_id':holdout_id,'candidate':candidate['strategy'],'champion':champion,'training':candidate,'holdout':observed,'holdout_champion':baseline,'research_shortlist_eligible':eligible,'created':now(),'authorization':False,'warning':'Exploratory human-review proposal only. No automatic deployment, no independent market authentication; users may have previously inspected datasets.'}
            c.execute('INSERT INTO strategy_reviews VALUES(?,?,?,?,?)',(out['id'],training_id,holdout_id,out['created'],dump(out)))
            return out
    def reviews(self):
        with self.s.tx() as c:return [json.loads(r[0]) for r in c.execute('SELECT payload FROM strategy_reviews ORDER BY created DESC LIMIT 50')]
