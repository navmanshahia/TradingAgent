"""Prospective strategy evolution from persisted forward paper observations.
No backdated holdout, no market-data calls, no changes to open trades.
Research-only registry updates use a fenced SQL commit.
"""
import argparse,csv,io,json,os,time,uuid
from datetime import datetime,timedelta,timezone
from statistics import median
from .store import Store,now
from .engine import Rejected
from .strategies import RULES
from .forward_paper import dt
from .historical_paper import dump,digest
from .evolution import EvolutionLab,PRESETS,config,dataset,gate,_run,fingerprint,uid

class OnlineLearning:
    def __init__(self,store):self.s=store;self.lab=EvolutionLab(store)
    def create(self,profile_id,run_id,strategies,train_bars=200,holdout_bars=100,auto_promote=False,consent=False):
        if consent is not True or type(auto_promote) is not bool:raise Rejected('Explicit online research consent required')
        if not 1<=len(strategies)<=4 or len(set(strategies))!=len(strategies) or any(s not in RULES for s in strategies) or type(train_bars) is not int or type(holdout_bars) is not int or not 100<=train_bars<=500 or not 100<=holdout_bars<=500:raise Rejected('Invalid prospective research window or rules')
        ident=uid();created=now()
        with self.s.tx() as c:
            p=self.lab._active(c,profile_id);r=c.execute('SELECT meta FROM forward_paper WHERE id=?',(run_id,)).fetchone()
            if not r:raise Rejected('Unknown forward experiment')
            m=json.loads(r[0])
            if p['symbol']!=m['symbol'] or p['currency']!=m['currency'] or self.lab._open(c,profile_id):raise Rejected('Compatible profile without outstanding proposal required')
            if c.execute('SELECT 1 FROM online_learning WHERE profile_id=?',(profile_id,)).fetchone():raise Rejected('Profile already has an online research job')
            meta={'id':ident,'profile_id':profile_id,'run_id':run_id,'strategies':strategies,'train_bars':train_bars,'holdout_bars':holdout_bars,'auto_promote':auto_promote,'created':created,'rule_hash':fingerprint(),'authorization':False}
            state={'status':'paused','phase':'train','cutoff':created,'cycle':0,'proposal_id':None,'reason':'Awaiting explicit resume and new observations','last_evaluation':None}
            c.execute('INSERT INTO online_learning VALUES(?,?,?,?,?,?,NULL,NULL)',(ident,profile_id,run_id,created,dump(meta),dump(state)))
        return self.status(ident)
    def _get(self,c,ident):
        r=c.execute('SELECT * FROM online_learning WHERE id=?',(ident,)).fetchone()
        if not r:raise Rejected('Unknown online research job')
        return r,json.loads(r['meta']),json.loads(r['state'])
    def _save(self,c,ident,state):
        c.execute('UPDATE online_learning SET state=?,lease=NULL,token=NULL WHERE id=?',(dump(state),ident))
    def status(self,ident):
        with self.s.tx() as c:
            _,m,s=self._get(c,ident)
            return m|s|{'scope':'prospective research registry only'}
    def history(self):
        with self.s.tx() as c:ids=[r[0] for r in c.execute('SELECT id FROM online_learning ORDER BY created DESC LIMIT 50')]
        return [self.status(x) for x in ids]
    def control(self,ident,action):
        with self.s.tx() as c:
            _,m,s=self._get(c,ident)
            if s['status']=='stopped':raise Rejected('Stopped research job is immutable')
            if action=='pause':s.update(status='paused',reason='Operator paused')
            elif action=='resume' and s['status'] in ('paused','blocked'):s.update(status='active',reason='Awaiting new observations')
            elif action=='stop' and s['phase']=='train':s.update(status='stopped',reason='Operator stopped')
            else:raise Rejected('Invalid transition; resolve outstanding online holdout before stopping')
            self._save(c,ident,s)
        return self.status(ident)
    def _claim(self,ident,clock):
        at=clock();t=time.time()
        if at.tzinfo is None:raise Rejected('Timezone-aware worker clock required')
        with self.s.tx() as c:
            r,m,s=self._get(c,ident)
            if s['status']!='active' or (r['lease'] is not None and r['lease']>t):return None
            if m['rule_hash']!=fingerprint():
                s.update(status='blocked',reason='Research implementation fingerprint changed');self._save(c,ident,s);return None
            p=self.lab._active(c,m['profile_id'])
            cutoff=dt(s['cutoff']);need=m['train_bars'];proposal=None
            if s['phase']=='holdout':
                proposal=self.lab._proposal(c,s['proposal_id'])
                if c.execute('SELECT 1 FROM evolution_evaluations WHERE proposal_id=?',(proposal['id'],)).fetchone() or p['active_version']!=proposal['base_version']:
                    s.update(status='blocked',reason='Proposal externally resolved or champion changed');self._save(c,ident,s);return None
                cutoff=max(cutoff,dt(proposal['created']),dt(proposal['training']['end'])+timedelta(seconds=proposal['embargo_seconds']))
                need=m['holdout_bars']
            elif self.lab._open(c,m['profile_id']):
                s.update(status='blocked',reason='Another research proposal is outstanding');self._save(c,ident,s);return None
            rows=[]
            for row in c.execute('SELECT payload FROM forward_observations WHERE run_id=? AND asof>? ORDER BY asof LIMIT 1000',(m['run_id'],cutoff.isoformat())):
                x=json.loads(row[0])
                if dt(x['opening'])<=cutoff:continue
                if dt(x['received_at'])>at or dt(x['asof'])>at:break
                if not x.get('bar') or digest(x['bar'])!=x['bar_hash']:raise Rejected('Missing or invalid forward observation provenance')
                if dt(x['received_at'])<dt(x['asof']):raise Rejected('Observation received before completion')
                rows.append(x['bar'])
                if len(rows)==need:break
            if len(rows)<need:
                s['reason']='Waiting for '+str(need-len(rows))+' additional observed '+s['phase']+' bars';self._save(c,ident,s);return None
            token=uid();c.execute('UPDATE online_learning SET lease=?,token=? WHERE id=?',(t+600,token,ident))
            return {'meta':m,'state':s,'profile':p,'champion':self.lab._version(c,p['active_version']),'proposal':proposal,'rows':rows,'token':token}
    def _fence(self,c,ident,job):
        r,m,s=self._get(c,ident)
        if r['token']!=job['token'] or r['lease']<=time.time() or s!=job['state'] or s['status']!='active':raise Rejected('Online research lease lost')
        p=self.lab._active(c,m['profile_id'])
        if p['active_version']!=job['profile']['active_version']:raise Rejected('Research champion changed')
        return m,s,p
    def step(self,ident,*,clock=None):
        if os.getenv('NEXUS_ENABLE_ONLINE_LEARNING')!='1':raise Rejected('Online research disabled; opt in locally')
        clock=clock or (lambda:datetime.now(timezone.utc))
        try:job=self._claim(ident,clock)
        except (ValueError,KeyError,TypeError,OverflowError) as e:
            with self.s.tx() as c:
                r,_,s=self._get(c,ident)
                if s['status']=='active' and (r['lease'] is None or r['lease']<=time.time()):s.update(status='blocked',reason=str(e)[:300]);self._save(c,ident,s)
            return self.status(ident)
        if not job:return self.status(ident)
        m=job['meta'];s=job['state'];pid=m['profile_id'];initial=job['profile']['initial_cents']/100
        try:
            buf=io.StringIO();w=csv.DictWriter(buf,fieldnames=['time','open','high','low','close','volume']);w.writeheader();w.writerows(job['rows'])
            bars,provenance=dataset(buf.getvalue(),'Forward observations '+m['run_id']+' cycle '+str(s['cycle']+1)+' '+s['phase'])
            if s['phase']=='train':
                champ=job['champion'];baseline=_run(bars,champ['parameters'],initial)
                variants=[config(name,*v) for name in m['strategies'] for v in PRESETS];variants=[v for v in variants if v!=champ['parameters']]
                trials=[{'parameters':v,'metrics':_run(bars,v,initial)} for v in variants]
                winner=max(trials,key=lambda v:(v['metrics']['score'],dump(v['parameters'])))
                spacing=median((dt(b.time)-dt(a.time)).total_seconds() for a,b in zip(bars,bars[1:]))
                created=clock().astimezone(timezone.utc).isoformat()
                if dt(created)<dt(provenance['end']):raise Rejected('Worker clock precedes training completion')
                proposal={'id':uid(),'profile_id':pid,'base_version':champ['id'],'training':provenance,'champion':champ['parameters'],'candidate':winner['parameters'],'train_champion':baseline,'train_candidate':winner['metrics'],'trials':trials,'embargo_seconds':max(1,round(5*spacing)),'rule_hash':fingerprint(),'created':created,'authorization':False,'online_job':ident}
                with self.s.tx() as c:
                    m,s,p=self._fence(c,ident,job)
                    if self.lab._open(c,pid):raise Rejected('Another research proposal is outstanding')
                    c.execute('INSERT INTO evolution_proposals VALUES(?,?,?,?,?)',(proposal['id'],pid,champ['id'],created,dump(proposal)))
                    self.lab._audit(c,pid,'prospective_training_selected',{'job':ident,'proposal':proposal['id']})
                    s.update(phase='holdout',proposal_id=proposal['id'],cutoff=created,reason='Training frozen; waiting for future holdout openings');self._save(c,ident,s)
            else:
                pr=job['proposal'];test=_run(bars,pr['candidate'],initial);baseline=_run(bars,pr['champion'],initial);stress=_run(bars,pr['candidate'],initial,True)
                eligible=gate(pr['train_candidate'],pr['train_champion'],test,baseline,stress)
                created=clock().astimezone(timezone.utc).isoformat()
                out={'id':uid(),'profile_id':pid,'proposal_id':pr['id'],'holdout':provenance,'candidate':pr['candidate'],'champion':pr['champion'],'test_candidate':test,'test_champion':baseline,'friction_stress':stress,'eligible':eligible,'promoted_version':None,'created':created,'authorization':False,'online_job':ident,'warning':'Prospective local paper research only; data and performance not independently verified'}
                with self.s.tx() as c:
                    m,s,p=self._fence(c,ident,job);self.lab._check_holdout(c,p,pr,provenance)
                    if eligible and m['auto_promote']:
                        vid=uid();out['promoted_version']=vid
                        c.execute('INSERT INTO evolution_versions VALUES(?,?,?,?,?,?,?)',(vid,pid,p['active_version'],created,dump(pr['candidate']),out['id'],fingerprint()))
                        c.execute('UPDATE evolution_profiles SET active_version=? WHERE id=?',(vid,pid))
                        self.lab._audit(c,pid,'prospective_research_champion_promoted',{'job':ident,'version':vid})
                    c.execute('INSERT INTO evolution_evaluations VALUES(?,?,?,?,?,?,?)',(out['id'],pid,pr['id'],provenance['start'],provenance['end'],created,dump(out)))
                    self.lab._audit(c,pid,'prospective_holdout_consumed',{'job':ident,'evaluation':out['id'],'eligible':eligible})
                    s.update(phase='train',cycle=s['cycle']+1,cutoff=created,proposal_id=None,last_evaluation=out['id'],reason='Holdout consumed; waiting for new training observations');self._save(c,ident,s)
        except (ValueError,KeyError,TypeError,OverflowError) as e:
            with self.s.tx() as c:
                row,_,state=self._get(c,ident)
                if row['token']==job['token']:
                    state.update(status='blocked',reason=str(e)[:300]);self._save(c,ident,state)
        return self.status(ident)

def main():
    p=argparse.ArgumentParser(description='Local prospective research worker');p.add_argument('--db');p.add_argument('--once',action='store_true');p.add_argument('--seconds',type=int,default=30);a=p.parse_args()
    if not 5<=a.seconds<=300 or os.getenv('NEXUS_ENABLE_ONLINE_LEARNING')!='1':p.error('Explicit opt-in and 5–300 second cadence required')
    l=OnlineLearning(Store(a.db))
    while True:
        for j in l.history():
            if j['status']!='active':continue
            try:r=l.step(j['id']);print(json.dumps(r),flush=True)
            except (ValueError,TypeError,KeyError,OverflowError):print(json.dumps({'id':j['id'],'state':'blocked','authorization':False}),flush=True)
        if a.once:return
        time.sleep(a.seconds)
if __name__=='__main__':main()
