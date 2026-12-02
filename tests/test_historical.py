import csv, io, json
import pytest
from dataclasses import asdict
from nexus.historical import historical_research, STRATEGIES
from nexus.market import fixture
from nexus.store import Store
from nexus.evidence import EvidenceStore

def csv_fixture(n=240):
    out=io.StringIO()
    rows=[asdict(b) for b in fixture(n=n)]
    w=csv.DictWriter(out,fieldnames=rows[0]); w.writeheader(); w.writerows(rows)
    return out.getvalue()

def test_historical_isolated_and_walk_forward(tmp_path):
    s=Store(str(tmp_path/'test.db'))
    before={t:s.rows(t) for t in ('portfolios','positions','orders','marks')}
    r=historical_research(s,symbol='AAPL',source='test fixture only',currency='USD',
                          csv_text=csv_fixture(),candidates=['EMA crossover','Trend continuation'])
    assert len(r['folds'])==2
    assert not r['autonomous_eligible']
    for f in r['folds']:
        assert f['train_end']<f['test_start']
        assert f['test']['assumptions']['replay_risk']
    assert r['folds'][0]['test_end']<r['folds'][1]['test_start']
    assert before=={t:s.rows(t) for t in before}
    assert json.loads(s.rows('experiments')[0]['payload'])['data_sha256']==r['data_sha256']

def test_all_twenty_strategies_and_missing_evidence(tmp_path):
    s=Store(str(tmp_path/'test.db'))
    r=historical_research(s,symbol='AAPL',source='test fixture only',currency='CAD',
                          csv_text=csv_fixture(65),candidates=list(STRATEGIES),mode='single')
    assert len(r['results'])==20
    assert not any(x['trades'] for x in r['results'][-6:])
    assert r['currency']=='CAD'

def test_historical_never_falls_back(tmp_path):
    s=Store(str(tmp_path/'test.db'))
    with pytest.raises(ValueError,match='CSV required'):
        historical_research(s,symbol='AAPL',source='test',currency='USD',
                            csv_text='',candidates=['EMA crossover'])
    assert not s.rows('experiments')

def test_future_evidence_excluded(tmp_path):
    s=Store(str(tmp_path/'test.db'))
    data={'revenue':200,'prior_revenue':100,'net_income':50,'free_cash_flow':50,
          'debt':0,'cash':20,'shares':10,'prior_shares':10,'price':10}
    EvidenceStore(s).add('AAPL','fundamentals','2027-01-01T00:00:00+00:00','test',data)
    r=historical_research(s,symbol='AAPL',source='test fixture only',currency='USD',
                          csv_text=csv_fixture(65),candidates=['Growth investing'],mode='single')
    assert not r['evidence_ids']
    assert not r['results'][0]['trades']

def test_historical_api(tmp_path,monkeypatch):
    import importlib
    from fastapi.testclient import TestClient
    monkeypatch.setenv('NEXUS_DB',str(tmp_path/'api.db'))
    monkeypatch.delenv('NEXUS_TOKEN',raising=False)
    import nexus.api as a
    a=importlib.reload(a)
    with TestClient(a.app) as c:
        assert len(c.get('/api/historical/strategies').json()['strategies'])==20
        body={'symbol':'AAPL','source':'test fixture only','currency':'USD',
              'csv_text':csv_fixture(65),'candidates':['EMA crossover'],'mode':'single'}
        response=c.post('/api/historical/research',json=body)
        assert response.status_code==200,response.text
        assert response.json()['autonomous_eligible'] is False
        assert c.post('/api/historical/research',json=body|{'csv_text':''}).status_code==422


def test_historical_history_and_dashboard(tmp_path,monkeypatch):
    import importlib
    from fastapi.testclient import TestClient
    monkeypatch.setenv('NEXUS_DB',str(tmp_path/'history.db'))
    monkeypatch.delenv('NEXUS_TOKEN',raising=False)
    import nexus.api as a
    a=importlib.reload(a)
    with TestClient(a.app) as c:
        assert 'id="histform"' in c.get('/').text
        assert c.get('/api/historical/history').json()==[]
        body={'symbol':'MSFT','source':'test fixture only','currency':'USD',
              'csv_text':csv_fixture(65),'candidates':['EMA crossover'],'mode':'single'}
        r=c.post('/api/historical/research',json=body).json()
        rows=c.get('/api/historical/history').json()
        assert len(rows)==1 and rows[0]['id']==r['id']
        assert c.get('/api/historical/history/'+r['id']).json()==r
        assert c.get('/api/historical/history/invalid').status_code==404
        monkeypatch.setenv('NEXUS_TOKEN','test-token')
        assert c.get('/api/historical/history').status_code==401
        assert c.get('/api/historical/history',headers={'Authorization':'Bearer test-token'}).status_code==200
