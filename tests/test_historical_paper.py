import pytest
from concurrent.futures import ThreadPoolExecutor
from nexus.historical_paper import HistoricalPaper
from nexus.store import Store
from nexus.engine import Engine,Rejected
from test_historical import csv_fixture

def start(p,**kw):
    return p.start(**(dict(symbol='AAPL',source='test fixture only',currency='CAD',csv_text=csv_fixture(65),strategy='Trend continuation',mode='experiment',experimental=True)|kw))

def test_restart_and_reconcile(tmp_path):
    s=Store(str(tmp_path/'paper.db'));p=HistoricalPaper(s)
    before={t:s.rows(t) for t in ('portfolios','positions','orders','marks')}
    r=start(p);rid=r['id']
    for _ in range(35): p.step(rid)
    p=HistoricalPaper(Store(s.path))
    for _ in range(30): result=p.step(rid)
    assert result['state']=='completed' and result['cursor']==65
    assert result['trades']
    assert result['cash_cents']==result['initial_cents']+sum(t['pnl_cents'] for t in result['trades'])
    assert not result['position'] and not result['pending']
    assert before=={t:s.rows(t) for t in before}
    assert p.step(rid)==result
    assert p.history()[0]['currency']=='CAD'

def test_observation_halt_pause_and_cancel(tmp_path):
    s=Store(str(tmp_path/'paper.db'));p=HistoricalPaper(s)
    with pytest.raises(Rejected): start(p,experimental=False)
    r=start(p,mode='observation',experimental=False);rid=r['id']
    p.step(rid);p.control(rid,'pause');assert p.step(rid)['cursor']==1
    p.control(rid,'resume')
    for _ in range(64): result=p.step(rid)
    assert result['state']=='completed' and not result['trades']
    r=start(p);rid=r['id']
    for _ in range(30):p.step(rid)
    Engine(s).halt()
    for _ in range(5):result=p.step(rid)
    assert not result['position'] and not result['trades']
    assert p.control(rid,'cancel')['state']=='cancelled'

def test_concurrent_steps(tmp_path):
    p=HistoricalPaper(Store(str(tmp_path/'paper.db')));rid=start(p)['id']
    with ThreadPoolExecutor(max_workers=4) as pool:list(pool.map(lambda _:p.step(rid),range(10)))
    assert p.status(rid)['cursor']==10

def test_no_future_or_missing_csv(tmp_path):
    p=HistoricalPaper(Store(str(tmp_path/'paper.db')))
    with pytest.raises(Rejected):start(p,csv_text='')
    with pytest.raises(Rejected):start(p,csv_text=csv_fixture(65).replace('2025-','2099-'))

def test_historical_paper_api(tmp_path,monkeypatch):
    import importlib
    from fastapi.testclient import TestClient
    monkeypatch.setenv('NEXUS_DB',str(tmp_path/'api.db'));monkeypatch.delenv('NEXUS_TOKEN',raising=False)
    import nexus.api as a
    a=importlib.reload(a)
    with TestClient(a.app) as c:
        body=dict(symbol='MSFT',source='fixture',currency='USD',csv_text=csv_fixture(65))
        r=c.post('/api/historical-paper/start',json=body)
        assert r.status_code==200,r.text
        rid=r.json()['id']
        assert c.post('/api/historical-paper/'+rid+'/step',json={}).json()['cursor']==1
        assert c.get('/api/historical-paper').json()[0]['id']==rid
        assert c.post('/api/historical-paper/'+rid+'/control',json={'action':'pause'}).json()['state']=='paused'
