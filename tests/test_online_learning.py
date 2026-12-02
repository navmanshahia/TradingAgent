from datetime import datetime,timedelta,timezone
import pytest
from nexus.store import Store
from nexus.currency_ledger import CurrencyLedger
from nexus.evolution import EvolutionLab,config
from nexus.online_learning import OnlineLearning
from nexus.engine import Rejected
from nexus.historical_paper import dump,digest

START=datetime(2025,1,2,14,30,tzinfo=timezone.utc)
def setup(tmp_path,monkeypatch):
    import nexus.online_learning as mod
    monkeypatch.setattr(mod,'now',lambda:START.isoformat())
    monkeypatch.setenv('NEXUS_ENABLE_ONLINE_LEARNING','1')
    s=Store(str(tmp_path/'learn.db'));lab=EvolutionLab(s);profile=lab.create('AAPL','USD','Trend continuation')
    a=CurrencyLedger(s).create('fixture forward','USD',{'USD':10000},1,START.isoformat(),'fixture',execution_mode='managed')
    rid='mock-forward-run'
    with s.tx() as c:c.execute('INSERT INTO forward_paper VALUES(?,?,?,?,?)',(rid,a['id'],START.isoformat(),dump({'id':rid,'symbol':'AAPL','currency':'USD'}),dump({'state':'active'})))
    l=OnlineLearning(s);j=l.create(profile['id'],rid,['EMA crossover'],100,100,auto_promote=True,consent=True)
    return s,lab,profile,l,j['id'],rid
def add(s,rid,first,count):
    with s.tx() as c:
        for i in range(first,first+count):
            o=START+timedelta(minutes=i);end=o+timedelta(minutes=1)
            b={'time':end.isoformat(),'open':100.,'high':101.,'low':99.,'close':100.,'volume':1000}
            obs={'asof':b['time'],'opening':o.isoformat(),'received_at':(end+timedelta(minutes=1)).isoformat(),'bar':b,'bar_hash':digest(b),'source':'mock forward observation'}
            c.execute('INSERT INTO forward_observations VALUES(?,?,?)',(rid,b['time'],dump(obs)))
def test_prospective_retrain_waits_for_later_openings(tmp_path,monkeypatch):
    s,lab,p,l,j,rid=setup(tmp_path,monkeypatch)
    import nexus.online_learning as mod
    def metrics(bars,params,initial,stress=False):
        v=.01 if params==config('Trend continuation') else .03
        return {'net_return':v,'net_pnl':v*initial,'max_drawdown':.01,'trades':12,'score':v-.01,'profit_factor':2}
    monkeypatch.setattr(mod,'_run',metrics)
    add(s,rid,1,100);at=START+timedelta(minutes=104)
    assert l.step(j,clock=lambda:at)['status']=='paused'
    l.control(j,'resume')
    r=l.step(j,clock=lambda:at);assert r['phase']=='holdout' and r['proposal_id']
    assert lab.status(p['id'])['active_version']==p['active_version']
    # The first future bars after selection are still inside the five-bar embargo.
    add(s,rid,101,5)
    assert l.step(j,clock=lambda:START+timedelta(minutes=108))['phase']=='holdout'
    add(s,rid,106,101)
    l=OnlineLearning(Store(s.path))
    r=l.step(j,clock=lambda:START+timedelta(minutes=210))
    assert r['phase']=='train' and r['cycle']==1 and r['last_evaluation']
    ev=lab.status(p['id'])['evaluations'][0]
    assert ev['promoted_version'] and ev['holdout']['start']>at.isoformat() and not ev['authorization']
    assert l.step(j,clock=lambda:START+timedelta(minutes=211))['cycle']==1
    assert not s.rows('orders')
def test_pause_fences_claim_before_registry_write(tmp_path,monkeypatch):
    s,lab,p,l,j,rid=setup(tmp_path,monkeypatch);add(s,rid,1,100);l.control(j,'resume')
    job=l._claim(j,lambda:START+timedelta(minutes=104))
    assert job and l._claim(j,lambda:START+timedelta(minutes=104)) is None
    l.control(j,'pause')
    with pytest.raises(Rejected,match='lease lost'):
        with s.tx() as c:l._fence(c,j,job)
    assert not lab.status(p['id'])['proposals']
