import sqlite3
import pytest
from nexus.store import Store
from nexus.evolution import EvolutionLab
from nexus.engine import Rejected
from nexus.market import Bar,fixture
from nexus.replay import backtest
from test_historical import csv_fixture

def test_research_evolution_real_backtests_and_holdout(tmp_path):
    s=Store(str(tmp_path/'evo.db'));lab=EvolutionLab(s);r=lab.create('AAPL','CAD','Trend continuation');pid=r['id'];initial=r['active_version']
    train=csv_fixture(120);holdout=train.replace('2025-01-02','2025-01-03')
    p=lab.propose(pid,train,'generated fixture',['Trend continuation'])
    assert len(p['trials'])==5 and p['training']['end']>p['training']['start']
    assert not p['authorization']
    with pytest.raises(Rejected):lab.propose(pid,train,'fixture',['EMA crossover'])
    with pytest.raises(Rejected,match='embargo'):lab.evaluate(pid,p['id'],train,'fixture')
    e=lab.evaluate(pid,p['id'],holdout,'generated fixture',auto_promote=False)
    assert not e['authorization'] and e['promoted_version'] is None
    assert e['holdout']['start']>p['training']['end']
    assert lab.status(pid)['active_version']==initial
    with pytest.raises(Rejected):lab.evaluate(pid,p['id'],holdout,'fixture')
    p2=lab.propose(pid,train,'fixture',['EMA crossover'])
    with pytest.raises(Rejected,match='overlaps'):lab.evaluate(pid,p2['id'],holdout,'fixture')
    lab.discard(pid,p2['id'])
    with pytest.raises(sqlite3.IntegrityError):
        with s.tx() as c:c.execute('DELETE FROM evolution_proposals')
    assert not s.rows('orders')
def test_research_promotion_and_rollback_policy(tmp_path,monkeypatch):
    import nexus.evolution as mod
    s=Store(str(tmp_path/'policy.db'));lab=EvolutionLab(s);r=lab.create('MSFT','USD','Trend continuation');pid=r['id'];old=r['active_version']
    def metrics(bars,params,initial,stress=False):
        base=params==mod.config('Trend continuation');v=.01 if base else .03 if stress else .04
        return {'net_return':v,'net_pnl':v*initial,'max_drawdown':.01,'trades':12,'score':v-.01,'profit_factor':2}
    monkeypatch.setattr(mod,'_run',metrics)
    train=csv_fixture(120);test=train.replace('2025-01-02','2025-01-03')
    p=lab.propose(pid,train,'fixture',['EMA crossover'])
    e=lab.evaluate(pid,p['id'],test,'fixture',auto_promote=True)
    assert e['eligible'] and e['promoted_version'] and not e['authorization']
    r=lab.status(pid);assert r['active_version']==e['promoted_version'] and len(r['versions'])==2
    assert lab.control(pid,'rollback',old)['active_version']==old
    assert lab.control(pid,'retire')['state']=='retired'
    with pytest.raises(Rejected):lab.propose(pid,train,'fixture',['EMA crossover'])
    assert not s.rows('orders')
def test_prior_volume_constraint():
    bars=[Bar(b.time,b.open,b.high,b.low,b.close,0) for b in fixture(n=65)]
    r=backtest(bars,signal_fn=lambda _:True,prior_volume_fraction=.01)
    assert not r['trades']
    assert r['assumptions']['prior_volume_fraction']==.01
def test_evolution_api(tmp_path,monkeypatch):
    import importlib
    from fastapi.testclient import TestClient
    monkeypatch.setenv('NEXUS_DB',str(tmp_path/'api.db'));monkeypatch.delenv('NEXUS_TOKEN',raising=False);monkeypatch.delenv('NEXUS_SESSION_AUTH',raising=False);monkeypatch.delenv('NEXUS_RBAC_FILE',raising=False)
    import nexus.api as a
    a=importlib.reload(a)
    with TestClient(a.app) as c:
        r=c.post('/api/evolution/start',json={'symbol':'AAPL','currency':'CAD','champion':'EMA crossover'})
        assert r.status_code==200,r.text
        assert c.get('/api/evolution').json()[0]['id']==r.json()['id']
