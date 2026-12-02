import importlib
from fastapi.testclient import TestClient

def test_end_to_end(tmp_path,monkeypatch):
    monkeypatch.setenv('NEXUS_DB',str(tmp_path/'api.sqlite3'))
    monkeypatch.delenv('NEXUS_TOKEN',raising=False)
    import nexus.api as api
    api=importlib.reload(api)
    with TestClient(api.app) as c:
        assert c.get('/').status_code==200
        assert len(c.get('/api/status').json()['portfolios'])==5
        assert c.get('/api/bars').json()['source']=='SYNTHETIC'
        assert len(c.post('/api/evaluate',json={}).json()['agents'])==25
        assert c.post('/api/backtest',json={}).status_code==200
        payload=dict(department='Scalping',symbol='DEMO',entry=100,stop=98,target=105,order_id='buy-00001')
        buy=c.post('/api/buy',json=payload); assert buy.status_code==200
        assert c.post('/api/halt',json={'enabled':True}).status_code==200
        assert c.post('/api/buy',json={**payload,'symbol':'OTHER','order_id':'buy-00002'}).status_code==409
        assert c.post('/api/sell',json={'position_id':buy.json()['position_id'],'price':105,'order_id':'sell-0001'}).status_code==200
        assert 'SELL' in c.get('/api/report.csv').text
        monkeypatch.setenv('NEXUS_TOKEN','test-token'); assert c.get('/api/status').status_code==401
        assert c.get('/api/status',headers={'Authorization':'Bearer test-token'}).status_code==200
