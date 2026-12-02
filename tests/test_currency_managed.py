from concurrent.futures import ThreadPoolExecutor
import pytest
from nexus.currency_ledger import CurrencyLedger
from nexus.engine import Engine,Rejected
from nexus.store import Store

def setup(tmp_path):
    s=Store(str(tmp_path/'managed.db'));l=CurrencyLedger(s)
    aid=l.create('managed CAD','CAD',{'CAD':8000,'USD':2000},1.4,'2025-01-02T14:30:00+00:00','fixture',execution_mode='managed')['id']
    return s,l,aid
def advance(l,aid,i,o=100,h=101,lo=99,cl=100,v=1000):
    return l.advance(aid,'bar-'+str(i).zfill(5),f'2025-01-02T14:{30+i:02}:00+00:00',1.4,'generated fixture',[{'symbol':'AAPL','currency':'USD','sector':'Technology','open':o,'high':h,'low':lo,'close':cl,'volume':v}])
def test_next_bar_partial_and_stop_first(tmp_path):
    s,l,aid=setup(tmp_path);before=s.rows('portfolios');advance(l,aid,1,v=200)
    l.queue(aid,'order-001','AAPL',5,101,98,107)
    assert not l.status(aid)['lots']
    with pytest.raises(Rejected):l.buy(aid,'direct-01','AAPL',1,98,107)
    with pytest.raises(Rejected):l.exchange(aid,'fx-00001','USD',1600)
    l=CurrencyLedger(Store(s.path))
    with ThreadPoolExecutor(max_workers=3) as p:results=list(p.map(lambda _:advance(l,aid,2,h=108,lo=97,v=1000000),range(3)))
    assert all(r==results[0] for r in results)
    d=results[0]['details']
    assert d['fills'][0]['filled_qty']==2 and d['fills'][0]['state']=='partial_cancelled'
    assert d['exits'][0]['reason']=='stop-first' and d['exits'][0]['price_cents']==9795
    r=l.status(aid);assert r['reconciles'] and not r['lots'] and not r['pending']
    assert s.rows('portfolios')==before
def test_trailing_next_bar_and_halt(tmp_path):
    s,l,aid=setup(tmp_path);advance(l,aid,1)
    l.queue(aid,'order-001','AAPL',3,101,98,110,trail_bps=200,max_bars=10)
    r=advance(l,aid,2,h=105,lo=99,cl=104)
    assert not r['details']['exits'] and l.status(aid)['lots'][0]['stop']==10290
    Engine(s).halt()
    r=advance(l,aid,3,o=100,h=101,lo=99,cl=100)
    assert r['details']['exits'][0]['reason']=='gap stop'
    assert l.status(aid)['reconciles']
def test_expiry_cancel_and_time(tmp_path):
    s,l,aid=setup(tmp_path);advance(l,aid,1)
    l.queue(aid,'order-001','AAPL',3,101,98,107)
    r=advance(l,aid,2,o=104,h=105,lo=103,cl=104)
    assert r['details']['decisions'][0]['state']=='expired'
    l.queue(aid,'order-002','AAPL',3,105,102,111,max_bars=1)
    l.cancel_order(aid,'cancel-01','order-002')
    l.queue(aid,'order-003','AAPL',3,105,102,111,max_bars=1)
    r=advance(l,aid,3,o=104,h=105,lo=103,cl=104)
    assert r['details']['exits'][0]['reason']=='time exit'
    assert l.status(aid)['reconciles']
def test_halt_pending_and_missing_snapshot_atomic(tmp_path):
    s,l,aid=setup(tmp_path);advance(l,aid,1);l.queue(aid,'order-001','AAPL',3,101,98,107)
    before=l.status(aid)
    with pytest.raises(Rejected):l.advance(aid,'missing-1','2025-01-02T14:32:00+00:00',1.4,'fixture',[{'symbol':'MSFT','currency':'USD','sector':'tech','open':100,'high':101,'low':99,'close':100,'volume':1000}])
    assert l.status(aid)==before
    Engine(s).halt()
    r=advance(l,aid,2);assert r['details']['decisions'][0]['state']=='cancelled' and not r['details']['fills']
    assert l.status(aid)['reconciles']
