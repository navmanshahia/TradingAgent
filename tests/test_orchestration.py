import os,uuid,subprocess,sys,json
import pytest
from nexus.store import Store
from nexus.agent_queue import AgentQueue
from nexus.research_graph import run_graph
from nexus.distributed import WakeQueue,DistributedResearch
from test_historical import csv_fixture
from test_postgres import pg

def batch(store):
    return AgentQueue(store).start('AAPL','test fixture','USD',csv_fixture(65))['id']

def test_role_claim_barrier(tmp_path):
    q=AgentQueue(Store(str(tmp_path/'role.db')));bid=batch(q.s)
    assert q.claim(bid,agent=12) is None
    j=q.claim(bid,agent=23);assert j['agent']==23
    assert q.claim(bid,agent=23) is None

def test_langgraph_resume(tmp_path):
    pytest.importorskip('langgraph')
    s=Store(str(tmp_path/'graph.db'));q=AgentQueue(s);bid=batch(s)
    q.work(bid,agent=1)
    r=run_graph(s,bid)
    assert r['validation'] and len(r['groups'])==4
    assert r['batch']['state']=='completed' and not r['authorization']
    assert r['batch']['jobs'][11]['result']['findings']['completed_roles']==24
    assert all(j['attempts']==1 for j in r['batch']['jobs'])
    assert run_graph(s,bid)['batch']['state']=='completed'
    assert not s.rows('orders')

def test_real_redis_workers_and_lost_hint(pg,monkeypatch):
    url=os.getenv('NEXUS_TEST_REDIS_URL')
    if not url:pytest.skip('Real Redis not configured')
    namespace='test-'+uuid.uuid4().hex
    monkeypatch.setenv('NEXUS_REDIS_URL',url);monkeypatch.setenv('NEXUS_REDIS_NAMESPACE',namespace)
    monkeypatch.setenv('NEXUS_POSTGRES_DSN',pg.dsn);monkeypatch.setenv('NEXUS_POSTGRES_SCHEMA',pg.schema)
    wake=WakeQueue.configured();q=AgentQueue(pg);bid=batch(pg)
    try:
        w=DistributedResearch(pg,wake);w.dispatch(bid);w.dispatch(bid)
        wake.take(1)
        env=dict(os.environ)
        ps=[subprocess.Popen([sys.executable,'-m','nexus.distributed','--max-jobs','1','--idle-exit','3'],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,env=env) for _ in range(2)]
        for p in ps:
            out,err=p.communicate(timeout=60);assert p.returncode==0,err;assert json.loads(out)['jobs_processed']==1
        state=q.status(bid);assert sum(j['state']=='done' for j in state['jobs'])==2
        wake.client.delete(wake.key)
        for _ in range(30):
            if q.status(bid)['state']=='completed':break
            w.once()
        r=q.status(bid);assert r['state']=='completed' and all(j['attempts']==1 for j in r['jobs'])
        assert r['jobs'][11]['result']['findings']['completed_roles']==24
        assert not pg.rows('orders')
    finally:wake.client.delete(wake.key)
