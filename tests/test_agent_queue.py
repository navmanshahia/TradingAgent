import pytest
from concurrent.futures import ThreadPoolExecutor
from nexus.agent_queue import AgentQueue
from nexus.store import Store
from test_historical import csv_fixture

def start(q):
    return q.start('AAPL','test fixture','USD',csv_fixture(65))

def test_all_roles_and_independent_leases(tmp_path):
    s=Store(str(tmp_path/'q.db'));q=AgentQueue(s);r=start(q);bid=r['id']
    with ThreadPoolExecutor(max_workers=5) as p:jobs=list(p.map(lambda _:q.claim(bid),range(5)))
    assert len({x['agent'] for x in jobs})==5 and all(x['agent']!=12 for x in jobs)
    with s.tx() as c:c.execute("UPDATE research_agent_jobs SET lease=0 WHERE batch_id=? AND state='running'",(bid,))
    q=AgentQueue(Store(s.path));r=q.drain(bid,4)
    assert r['state']=='completed' and len(r['jobs'])==25
    assert all(x['result']['authorization'] is False for x in r['jobs'])
    assert sum(x['result']['status']=='blocked' for x in r['jobs'])==9
    chief=r['jobs'][11]['result'];assert chief['findings']['completed_roles']==24
    assert not q.finish(jobs[0],{'stale':True})
    assert not s.rows('orders')

def test_retry_dead_and_chief_fail_closed(tmp_path,monkeypatch):
    import nexus.agent_queue as mod
    q=AgentQueue(Store(str(tmp_path/'q.db')));bid=start(q)['id']
    def bad(*a):raise ValueError('test')
    monkeypatch.setattr(mod,'role',bad)
    r=q.drain(bid,1)
    assert r['state']=='failed' and r['jobs'][0]['attempts']==3
    assert r['jobs'][11]['state']=='queued'

def test_agent_batch_api(tmp_path,monkeypatch):
    import importlib
    from fastapi.testclient import TestClient
    monkeypatch.setenv('NEXUS_DB',str(tmp_path/'api.db'));monkeypatch.delenv('NEXUS_TOKEN',raising=False)
    import nexus.api as a
    a=importlib.reload(a)
    with TestClient(a.app) as c:
        body=dict(symbol='MSFT',source='fixture',currency='USD',csv_text=csv_fixture(65))
        r=c.post('/api/agent-batches/start',json=body);assert r.status_code==200,r.text
        bid=r.json()['id'];assert c.post('/api/agent-batches/'+bid+'/drain',json={'workers':4}).json()['state']=='completed'
        assert c.get('/api/agent-batches').json()[0]['id']==bid
