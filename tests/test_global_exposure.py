import pytest
from nexus.store import Store
from nexus.engine import Engine,Rejected
from nexus.currency_ledger import CurrencyLedger
from nexus.global_exposure import GlobalExposure

def test_cross_ledger_symbol_limit_and_exits(tmp_path):
    s=Store(str(tmp_path/'risk.db'));e=Engine(s);l=CurrencyLedger(s);g=GlobalExposure(s)
    aid=l.create('selected','CAD',{'CAD':10000,'USD':3000},1.4,'2025-01-02T14:30:00+00:00','fixture')['id']
    l.mark(aid,'mark-0001','2025-01-02T14:31:00+00:00',1.4,'fixture',[{'symbol':'AAPL','currency':'USD','sector':'Tech','price':100}])
    g.configure(20000,1.4,[aid],{'AAPL':'tech'})
    order=e.buy('Scalping','AAPL',100,98,104,'legacy-buy-01',quantity=9)
    l.buy(aid,'wallet-buy-01','AAPL',5,98,104)
    with pytest.raises(Rejected,match='Shared symbol'):l.buy(aid,'wallet-buy-02','AAPL',1,98,104)
    assert g.status()['exposure']['symbol_exposure_cad_cents']['AAPL']==196000
    l.sell(aid,'wallet-sell-01','AAPL',2)
    e.sell(order['position_id'],100,'legacy-sell-01')
    assert g.status()['exposure']['symbol_exposure_cad_cents']['AAPL']==42000
    assert l.status(aid)['reconciles']
def test_unknown_classification_blocks_entry_not_exit(tmp_path):
    s=Store(str(tmp_path/'unknown.db'));e=Engine(s);g=GlobalExposure(s)
    a=e.buy('Scalping','AAPL',100,98,104,'legacy-buy-01',quantity=3)
    g.configure(50000,1.4,[],{})
    assert 'Missing sector classification' in g.status()['exposure']['issues']
    with pytest.raises(Rejected,match='Missing sector'):e.buy('Swing Trading','MSFT',100,98,104,'legacy-buy-02',quantity=3)
    e.sell(a['position_id'],100,'legacy-sell-01')
    g.clear()
    e.buy('Swing Trading','MSFT',100,98,104,'legacy-buy-03',quantity=3)
