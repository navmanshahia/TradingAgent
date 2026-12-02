"""Bounded automatic parameter evolution for a research-only champion registry.
Training chooses one candidate. A subsequent holdout is consumed once. No order path.
"""
import json,re,uuid,math,hashlib
from dataclasses import asdict
from datetime import datetime,timezone
from statistics import median
from pathlib import Path
from .market import load_csv,Bar
from .strategies import RULES
from .replay import backtest
from .historical_paper import dump,digest,utc
from .engine import Rejected
from .store import now

PRESETS=((1.,2.,15),(1.5,2.,30),(2.,2.,45),(1.5,3.,30),(2.,3.,45),(1.,3.,15))
def uid():return uuid.uuid4().hex
def fingerprint():
    h=hashlib.sha256()
    for name in ('replay.py','strategies.py','market.py','engine.py','evolution.py'):
        h.update(name.encode());h.update((Path(__file__).parent/name).read_bytes())
    return h.hexdigest()
def config(strategy,atr=1.5,reward=2,hold=30):
    if strategy not in RULES or not .5<=atr<=4 or not 2<=reward<=5 or type(hold) is not int or not 5<=hold<=100:raise Rejected('Invalid technical strategy parameters')
    return {'strategy':strategy,'atr_multiplier':atr,'reward_risk':reward,'max_hold':hold}
def dataset(csv_text,source):
    if not source.strip() or len(source)>1000:raise Rejected('Explicit source required')
    bars=[Bar(**(asdict(b)|{'time':utc(b.time)})) for b in load_csv(csv_text)]
    if len(bars)<100 or bars[-1].time>utc(now()):raise Rejected('At least 100 completed historical bars required')
    return bars,{'start':bars[0].time,'end':bars[-1].time,'hash':digest([asdict(b) for b in bars]),'source':source,'bars':len(bars)}
def _run(bars,params,initial,stress=False):
    r=backtest(bars,initial=initial,fee=2 if stress else 1,slippage_bps=10 if stress else 5,replay_risk=True,max_gap_pct=.01,prior_volume_fraction=.01,**params)
    ret=r['pnl']/initial
    return {'net_return':ret,'net_pnl':r['pnl'],'max_drawdown':r['max_drawdown'],'trades':len(r['trades']),'score':ret-r['max_drawdown'],'profit_factor':r['profit_factor']}
def gate(train,train_base,test,test_base,stress):
    return (train['trades']>=10 and test['trades']>=10 and train['score']>train_base['score'] and test['score']>test_base['score'] and test['net_return']>0 and test['max_drawdown']<=.10 and stress['net_return']>0 and stress['max_drawdown']<=.12)

class EvolutionLab:
    def __init__(self,store):self.s=store
    def _profile(self,c,pid):
        row=c.execute('SELECT * FROM evolution_profiles WHERE id=?',(pid,)).fetchone()
        if not row:raise Rejected('Unknown research profile')
        return dict(row)
    def _version(self,c,vid):
        row=c.execute('SELECT * FROM evolution_versions WHERE id=?',(vid,)).fetchone()
        if not row:raise Rejected('Unknown strategy version')
        return dict(row)|{'parameters':json.loads(row['parameters'])}
    def _proposal(self,c,proposal):
        row=c.execute('SELECT * FROM evolution_proposals WHERE id=?',(proposal,)).fetchone()
        if not row:raise Rejected('Unknown learning proposal')
        return json.loads(row['payload'])
    def _audit(self,c,pid,kind,details):
        c.execute('INSERT INTO evolution_events VALUES(?,?,?,?,?)',(uid(),pid,now(),kind,dump(details)))
    def create(self,symbol,currency,champion,initial=10000):
        if not re.fullmatch(r'[A-Z0-9.\-]{1,15}',symbol) or symbol.startswith('DEMO') or currency not in ('CAD','USD') or not 1<=initial<=100000000:raise Rejected('Invalid research profile')
        params=config(champion);pid=uid();vid=uid()
        with self.s.tx() as c:
            if c.execute('SELECT 1 FROM evolution_profiles WHERE symbol=? AND currency=?',(symbol,currency)).fetchone():raise Rejected('Research profile already exists for this symbol and currency')
            c.execute('INSERT INTO evolution_profiles VALUES(?,?,?,?,?,?,?,?)',(pid,symbol,currency,round(initial*100),vid,'active',fingerprint(),now()))
            c.execute('INSERT INTO evolution_versions VALUES(?,?,?,?,?,?,?)',(vid,pid,None,now(),dump(params),None,fingerprint()))
            self._audit(c,pid,'created',{'version':vid})
        return self.status(pid)
    def status(self,pid):
        with self.s.tx() as c:
            p=self._profile(c,pid);versions=[self._version(c,r[0]) for r in c.execute('SELECT id FROM evolution_versions WHERE profile_id=? ORDER BY created',(pid,)).fetchall()]
            proposals=[json.loads(r[0]) for r in c.execute('SELECT payload FROM evolution_proposals WHERE profile_id=? ORDER BY created DESC LIMIT 30',(pid,))]
            evaluations=[json.loads(r[0]) for r in c.execute('SELECT payload FROM evolution_evaluations WHERE profile_id=? ORDER BY created DESC LIMIT 30',(pid,))]
            events=[dict(r)|{'details':json.loads(r['details'])} for r in c.execute('SELECT * FROM evolution_events WHERE profile_id=? ORDER BY created DESC LIMIT 50',(pid,))]
            return p|{'champion':self._version(c,p['active_version']),'versions':versions,'proposals':proposals,'evaluations':evaluations,'events':events,'authorization':False,'scope':'RESEARCH REGISTRY ONLY'}
    def history(self):
        with self.s.tx() as c:ids=[r[0] for r in c.execute('SELECT id FROM evolution_profiles ORDER BY created DESC LIMIT 30')]
        return [self.status(x) for x in ids]
    def _active(self,c,pid):
        p=self._profile(c,pid)
        if p['state']!='active' or p['rule_hash']!=fingerprint():raise Rejected('Profile retired or strategy implementation changed; no promotion under changed rules')
        return p
    def _open(self,c,pid):
        return c.execute('SELECT 1 FROM evolution_proposals p WHERE p.profile_id=? AND NOT EXISTS(SELECT 1 FROM evolution_evaluations e WHERE e.proposal_id=p.id)',(pid,)).fetchone()
    def propose(self,pid,csv_text,source,strategies):
        if not 1<=len(strategies)<=4 or len(set(strategies))!=len(strategies) or any(s not in RULES for s in strategies):raise Rejected('Choose 1–4 distinct technical strategies')
        bars,provenance=dataset(csv_text,source)
        with self.s.tx() as c:
            p=self._active(c,pid)
            if self._open(c,pid):raise Rejected('Resolve the outstanding proposal first')
            champion=self._version(c,p['active_version'])
        initial=p['initial_cents']/100
        baseline=_run(bars,champion['parameters'],initial)
        candidates=[config(name,*v) for name in strategies for v in PRESETS]
        candidates=[v for v in candidates if v!=champion['parameters']]
        trials=[{'parameters':v,'metrics':_run(bars,v,initial)} for v in candidates]
        winner=max(trials,key=lambda v:(v['metrics']['score'],dump(v['parameters'])))
        seconds=median((datetime.fromisoformat(b.time)-datetime.fromisoformat(a.time)).total_seconds() for a,b in zip(bars,bars[1:]))
        out={'id':uid(),'profile_id':pid,'base_version':champion['id'],'training':provenance,'champion':champion['parameters'],'candidate':winner['parameters'],'train_champion':baseline,'train_candidate':winner['metrics'],'trials':trials,'embargo_seconds':max(1,round(5*seconds)),'rule_hash':fingerprint(),'created':now(),'authorization':False}
        with self.s.tx() as c:
            current=self._active(c,pid)
            if current['active_version']!=champion['id'] or self._open(c,pid):raise Rejected('Research profile changed during selection')
            c.execute('INSERT INTO evolution_proposals VALUES(?,?,?,?,?)',(out['id'],pid,champion['id'],out['created'],dump(out)))
            self._audit(c,pid,'training_candidate_selected',{'proposal':out['id']})
        return out
    def _check_holdout(self,c,p,proposal,provenance):
        if c.execute('SELECT 1 FROM evolution_evaluations WHERE proposal_id=?',(proposal['id'],)).fetchone():raise Rejected('Proposal already resolved')
        if p['active_version']!=proposal['base_version'] or p['rule_hash']!=proposal['rule_hash']:raise Rejected('Champion or strategy rules changed; discard stale proposal')
        gap=(datetime.fromisoformat(provenance['start'])-datetime.fromisoformat(proposal['training']['end'])).total_seconds()
        if gap<proposal['embargo_seconds'] or provenance['hash']==proposal['training']['hash']:raise Rejected('Holdout must be later than training plus the embargo')
        last=c.execute('SELECT MAX(test_end) FROM evolution_evaluations WHERE profile_id=?',(p['id'],)).fetchone()[0]
        if last and provenance['start']<=last:raise Rejected('Holdout interval already used or overlaps a previous evaluation')
    def evaluate(self,pid,proposal_id,csv_text,source,auto_promote=False):
        bars,provenance=dataset(csv_text,source)
        with self.s.tx() as c:
            p=self._active(c,pid);proposal=self._proposal(c,proposal_id)
            if proposal['profile_id']!=pid:raise Rejected('Proposal belongs to another profile')
            self._check_holdout(c,p,proposal,provenance)
        initial=p['initial_cents']/100
        test=_run(bars,proposal['candidate'],initial);baseline=_run(bars,proposal['champion'],initial);stress=_run(bars,proposal['candidate'],initial,True)
        eligible=gate(proposal['train_candidate'],proposal['train_champion'],test,baseline,stress)
        out={'id':uid(),'profile_id':pid,'proposal_id':proposal_id,'holdout':provenance,'candidate':proposal['candidate'],'champion':proposal['champion'],'test_candidate':test,'test_champion':baseline,'friction_stress':stress,'eligible':eligible,'promoted_version':None,'created':now(),'authorization':False,'warning':'Research-only version selection on unverified inputs. Not independent market validation or permission to trade.'}
        with self.s.tx() as c:
            current=self._active(c,pid);self._check_holdout(c,current,proposal,provenance)
            if eligible and auto_promote:
                vid=uid();out['promoted_version']=vid
                c.execute('INSERT INTO evolution_versions VALUES(?,?,?,?,?,?,?)',(vid,pid,current['active_version'],out['created'],dump(proposal['candidate']),out['id'],fingerprint()))
                c.execute('UPDATE evolution_profiles SET active_version=? WHERE id=?',(vid,pid))
                self._audit(c,pid,'research_champion_promoted',{'version':vid,'evaluation':out['id']})
            c.execute('INSERT INTO evolution_evaluations VALUES(?,?,?,?,?,?,?)',(out['id'],pid,proposal_id,provenance['start'],provenance['end'],out['created'],dump(out)))
            self._audit(c,pid,'holdout_consumed',{'evaluation':out['id'],'eligible':eligible})
        return out
    def discard(self,pid,proposal_id):
        with self.s.tx() as c:
            self._profile(c,pid);p=self._proposal(c,proposal_id)
            if p['profile_id']!=pid or c.execute('SELECT 1 FROM evolution_evaluations WHERE proposal_id=?',(proposal_id,)).fetchone():raise Rejected('Proposal cannot be discarded')
            out={'id':uid(),'profile_id':pid,'proposal_id':proposal_id,'state':'discarded','authorization':False,'created':now()}
            c.execute('INSERT INTO evolution_evaluations VALUES(?,?,?,?,?,?,?)',(out['id'],pid,proposal_id,None,None,out['created'],dump(out)))
            self._audit(c,pid,'proposal_discarded',{'proposal':proposal_id})
        return out
    def control(self,pid,action,version_id=None):
        with self.s.tx() as c:
            p=self._profile(c,pid)
            if action=='retire' and p['state']=='active':
                c.execute("UPDATE evolution_profiles SET state='retired' WHERE id=?",(pid,))
            elif action=='rollback' and p['state']=='active':
                if self._open(c,pid):raise Rejected('Resolve outstanding proposal before rollback')
                v=self._version(c,version_id)
                if v['profile_id']!=pid or v['rule_hash']!=p['rule_hash']:raise Rejected('Version is not compatible with profile')
                c.execute('UPDATE evolution_profiles SET active_version=? WHERE id=?',(version_id,pid))
            else:raise Rejected('Invalid strategy registry action')
            self._audit(c,pid,action,{'version':version_id})
        return self.status(pid)
