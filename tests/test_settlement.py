import pytest
from nexus.store import Store
from nexus.currency_ledger import CurrencyLedger
from nexus.engine import Rejected
from nexus.settlement import due_date

def test_t1_holiday_and_weekend():
    pytest.importorskip('exchange_calendars')
    assert due_date('USD','2025-07-03')=='2025-07-07'
    assert due_date('CAD','2025-12-24')=='2025-12-29'
    assert due_date('USD','2025-01-03')=='2025-01-06'
    with pytest.raises(Rejected):due_date('USD','2025-07-04')

def test_t1_cash_lock_and_release(tmp_path):
    pytest.importorskip('exchange_calendars')
    s=Store(str(tmp_path/'t1.db'));l=CurrencyLedger(s)
    aid=l.create('cash settlement','CAD',{'CAD':10000,'USD':500},1.4,'2025-07-03T13:30:00+00:00','fixture',settlement_mode='t1')['id']
    def mark(oid,at):
        l.mark(aid,oid,at,1.4,'fixture',[{'symbol':'AAPL','currency':'USD','sector':'tech','price':100}])
    mark('mark-0001','2025-07-03T13:31:00+00:00')
    l.buy(aid,'buy-00001','AAPL',4,98,104)
    r=l.sell(aid,'sell-0001','AAPL',4)
    assert r['details']['settlement_due']=='2025-07-07'
    r=l.status(aid)
    assert r['cash']['USD']==49800 and r['unsettled_cash']['USD']==39900 and r['available_cash']['USD']==9900
    with pytest.raises(Rejected):l.exchange(aid,'fx-000001','USD',100)
    mark('mark-0002','2025-07-04T13:31:00+00:00')
    assert l.status(aid)['unsettled_cash']['USD']==39900
    mark('mark-0003','2025-07-07T13:31:00+00:00')
    assert l.status(aid)['available_cash']['USD']==49800
    assert l.status(aid)['reconciles'] and l.status(aid)['equity_attribution_reconciles']
