import pytest,sqlite3
from concurrent.futures import ThreadPoolExecutor
from nexus.shadow_league import ShadowLeague
from nexus.historical_paper import HistoricalPaper
from nexus.store import Store
from nexus.engine import Rejected
from test_historical import csv_fixture

def start(l,**kw):
    return l.start(**(dict(symbol='AAPL',source='test fixture',currency='CAD',csv_text=csv_fixture(65),strategies=['Trend continuation','EMA crossover'],champion='Trend continuation',experimental=True)|kw))

def finish(l,r):
    for _ in range(4):r=l.step(r['id'],20)
    return r

def test_shadow_restart_atomic_independent(tmp_path):
    s=Store(str(tmp_path/'x.db'));l=ShadowLeague(s);before=s.rows('portfolios')
    r=start(l);rid=r['id'];assert len(r['portfolios'])==2
    with pytest.raises(Rejected):HistoricalPaper(s).step(r['portfolios'][0]['run_id'])
    l.step(rid,20);l=ShadowLeague(Store(s.path))
    with ThreadPoolExecutor(max_workers=2) as pool:list(pool.map(lambda _:l.step(rid,10),range(2)))
    assert l.status(rid)['cursor']==40
    r=finish(l,r);assert r['state']=='completed' and r['cursor']==65
    assert all(x['reconciles'] for x in r['portfolios'])
    assert before==s.rows('portfolios') and not s.rows('orders')
    assert len({x['run_id'] for x in r['portfolios']})==2
    assert l.step(rid)==r

def test_shadow_controls(tmp_path):
    l=ShadowLeague(Store(str(tmp_path/'x.db')))
    with pytest.raises(Rejected):start(l,experimental=False)
    r=start(l);rid=r['id'];l.step(rid,20)
    assert l.control(rid,'pause')['state']=='paused'
    assert l.step(rid)['cursor']==20
    assert l.control(rid,'resume')['state']=='running'
    assert l.control(rid,'cancel')['state']=='cancelled'

def test_learning_review_chronological_and_immutable(tmp_path):
    s=Store(str(tmp_path/'x.db'));l=ShadowLeague(s)
    train=finish(l,start(l));same=finish(l,start(l))
    with pytest.raises(Rejected):l.propose(train['id'],same['id'])
    holdout=finish(l,start(l,csv_text=csv_fixture(65).replace('2025-01-02','2025-01-03')))
    p=l.propose(train['id'],holdout['id'])
    assert p['candidate']=='EMA crossover' and not p['authorization']
    assert p['holdout']['strategy']==p['candidate']
    with pytest.raises(Rejected):l.propose(train['id'],holdout['id'])
    with pytest.raises(sqlite3.IntegrityError):
        with s.tx() as c:c.execute('DELETE FROM strategy_reviews')
    assert l.reviews()[0]==p

def test_shadow_api(tmp_path,monkeypatch):
    import importlib
    from fastapi.testclient import TestClient
    monkeypatch.setenv('NEXUS_DB',str(tmp_path/'api.db'));monkeypatch.delenv('NEXUS_TOKEN',raising=False)
    import nexus.api as a
    a=importlib.reload(a)
    with TestClient(a.app) as c:
        body=dict(symbol='AAPL',source='fixture',currency='USD',csv_text=csv_fixture(65),strategies=['Trend continuation','EMA crossover'],champion='Trend continuation',experimental=True)
        r=c.post('/api/shadow/start',json=body);assert r.status_code==200,r.text
        rid=r.json()['id']
        assert c.post('/api/shadow/'+rid+'/step',json={'count':3}).json()['cursor']==3
        assert c.get('/api/shadow').json()[0]['id']==rid
