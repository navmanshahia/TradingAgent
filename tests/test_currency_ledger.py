import pytest
from concurrent.futures import ThreadPoolExecutor
from nexus.currency_ledger import CurrencyLedger
from nexus.store import Store
from nexus.engine import Engine,Rejected

def setup(tmp_path):
    s=Store(str(tmp_path/'mc.db'));l=CurrencyLedger(s)
    r=l.create('CAD paper','CAD',{'CAD':8000,'USD':2000},1.4,'2025-01-02T14:30:00+00:00','fixture')
    return s,l,r['id']
def mark(l,aid,oid='mark-0001',at='2025-01-02T14:31:00+00:00',rate=1.4,price=100):
    return l.mark(aid,oid,at,rate,'fixture',[{'symbol':'AAPL','currency':'USD','sector':'Tech','price':price}])
def test_fx_partial_fifo_and_reconciliation(tmp_path):
    s,l,aid=setup(tmp_path);before=s.rows('portfolios')
    mark(l,aid)
    r=l.exchange(aid,'fx-000001','CAD',140)
    assert r['cash_delta']=={'CAD':-14000,'USD':9990}
    assert l.exchange(aid,'fx-000001','CAD',140)==r
    with pytest.raises(Rejected):l.exchange(aid,'fx-000001','CAD',141)
    buy=l.buy(aid,'buy-00001','AAPL',5,98,104)
    assert buy['cash_delta']['USD']==-50100
    l=CurrencyLedger(Store(s.path))
    mark(l,aid,'mark-0002','2025-01-02T14:32:00+00:00',1.5,105)
    r=l.sell(aid,'sell-0001','AAPL',2)
    assert r['details']['realized_native_cents']==860
    assert r['details']['realized_base_cents']==3294
    assert l.status(aid)['lots'][0]['qty']==3
    l.sell(aid,'sell-0002','AAPL',3)
    result=l.status(aid)
    assert result['reconciles'] and not result['lots']
    assert result['realized_native_cents']['USD']==2200
    assert s.rows('portfolios')==before and not s.rows('orders')
def test_limits_and_idempotent_concurrency(tmp_path):
    s,l,aid=setup(tmp_path);mark(l,aid)
    with pytest.raises(Rejected):l.buy(aid,'buy-00001','AAPL',100,98,104)
    with ThreadPoolExecutor(max_workers=4) as p:rows=list(p.map(lambda _:l.buy(aid,'buy-00002','AAPL',5,98,104),range(4)))
    assert all(x==rows[0] for x in rows) and len(l.status(aid)['lots'])==1
    with pytest.raises(Rejected):l.mark(aid,'mark-0003','2025-01-02T14:32:00+00:00',1.4,'fixture',[])
    Engine(s).halt()
    with pytest.raises(Rejected):l.buy(aid,'buy-00003','AAPL',1,98,104)
    l.sell(aid,'sell-0001','AAPL',5)
    assert l.status(aid)['reconciles']
def test_pair_gate_and_monotonic_marks(tmp_path):
    s,l,aid=setup(tmp_path)
    l.mark(aid,'mark-0001','2025-01-02T14:31:00+00:00',1.4,'fixture',[{'symbol':x,'currency':'CAD','sector':x,'price':100} for x in ('AAA','BBB')])
    l.buy(aid,'buy-00001','AAA',10,99,103)
    with pytest.raises(Rejected,match='pair concentration'):l.buy(aid,'buy-00002','BBB',10,99,103)
    with pytest.raises(Rejected):mark(l,aid)
def test_currency_api(tmp_path,monkeypatch):
    import importlib
    from fastapi.testclient import TestClient
    monkeypatch.setenv('NEXUS_DB',str(tmp_path/'api.db'));monkeypatch.delenv('NEXUS_TOKEN',raising=False);monkeypatch.delenv('NEXUS_SESSION_AUTH',raising=False)
    import nexus.api as a
    a=importlib.reload(a)
    with TestClient(a.app) as c:
        r=c.post('/api/currency-ledger/start',json={'name':'paper','initial_cash':{'CAD':5000},'usd_cad':1.4,'asof':'2025-01-02T14:30:00+00:00','source':'fixture'})
        assert r.status_code==200,r.text
        aid=r.json()['id']
        assert c.get('/api/currency-ledger/'+aid).json()['reconciles']


def test_equity_fx_attribution(tmp_path):
    s,l,aid=setup(tmp_path)
    mark(l,aid);l.buy(aid,'buy-00001','AAPL',5,98,104)
    r=mark(l,aid,'mark-0002','2025-01-02T14:32:00+00:00',1.5,105)
    # Prior USD cash + marked lots total 1999 USD after the entry fee.
    assert r['attribution_base_cents']['fx_revaluation']==19990
    assert r['attribution_base_cents']['security_mark_and_execution']==3750
    l.exchange(aid,'fx-000001','CAD',150)
    l.sell(aid,'sell-0001','AAPL',2)
    out=l.status(aid)
    assert out['equity_attribution_reconciles']
    assert out['equity_attribution_base_cents']['fx_conversion_friction']==-15
    assert sum(out['equity_attribution_base_cents'].values())==out['equity_base_cents']-out['initial_base_cents']
    assert out['reconciles']
