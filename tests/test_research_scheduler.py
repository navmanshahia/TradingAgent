from datetime import datetime,timedelta,timezone
from dataclasses import asdict
from concurrent.futures import ThreadPoolExecutor
import pytest
from nexus.store import Store
from nexus.research_scheduler import ResearchScheduler
from nexus.market import fixture
from nexus.historical_paper import utc
from nexus.providers import ProviderUnavailable

def test_durable_scheduling_and_no_duplicate_batches(tmp_path,monkeypatch):
    monkeypatch.setenv('NEXUS_ENABLE_RESEARCH_SCHEDULER','1')
    s=Store(str(tmp_path/'s.db'));q=ResearchScheduler(s)
    clock=[datetime(2025,1,3,tzinfo=timezone.utc)]
    bars=[asdict(b)|{'time':utc(b.time)} for b in fixture('AAPL',65)]
    class Watch:
        def poll(self,*args,**kwargs):
            return {'symbol':'AAPL','interval':'5min','requested_entitlement':'delayed','freshness':'within configured age window','asof':bars[-1]['time'],'source':'mock fixture','bars':[{'bar':b} for b in bars]}
    r=q.create('AAPL','USD','5min','delayed','Trend continuation',60);sid=r['id']
    assert q.tick(clock=lambda:clock[0],watch=Watch())['state']=='idle'
    q.control(sid,'resume')
    with ThreadPoolExecutor(max_workers=4) as pool:
        res=list(pool.map(lambda _:q.tick(clock=lambda:clock[0],watch=Watch()),range(4)))
    assert sum(x['state']=='queued' for x in res)==1
    q=ResearchScheduler(Store(s.path))
    for _ in range(25):assert q.drain_scheduled()
    assert q.status(sid)['batches'][0]['batch_state']=='completed'
    clock[0]+=timedelta(seconds=61)
    assert q.tick(clock=lambda:clock[0],watch=Watch())['state']=='duplicate or older bar'
    assert len(q.status(sid)['batches'])==1
    assert not s.rows('orders')
    q.control(sid,'pause')
    clock[0]+=timedelta(seconds=61)
    assert q.tick(clock=lambda:clock[0],watch=Watch())['state']=='idle'

def test_scheduler_opt_in_and_fenced_pause(tmp_path,monkeypatch):
    s=Store(str(tmp_path/'f.db'));q=ResearchScheduler(s)
    r=q.create('AAPL','USD','5min','delayed','Trend continuation');sid=r['id']
    monkeypatch.delenv('NEXUS_ENABLE_RESEARCH_SCHEDULER',raising=False)
    with pytest.raises(ProviderUnavailable):q.tick()
    q.control(sid,'resume');j=q.claim(1000)
    assert j and q.claim(1001) is None
    q.control(sid,'pause')
    assert q._complete(j,None,1002,'test')['state']=='lease lost'
    assert not q.status(sid)['batches']
