import pytest
from concurrent.futures import ThreadPoolExecutor
from nexus.pending import PendingBroker
from nexus.store import Store
from nexus.stream import Tape
from nexus.engine import Rejected
from nexus.market import Bar
from datetime import datetime,timedelta,timezone

def bar(i,o=100,h=101,l=99,close=100,v=1000):
    return Bar((datetime(2025,1,2,14,30,tzinfo=timezone.utc)+timedelta(minutes=i)).isoformat(),o,h,l,close,v)
@pytest.fixture
def env(tmp_path):
    s=Store(str(tmp_path/'p.db')); t=Tape(s); t.append('DEMO',bar(0)); return s,t,PendingBroker(s)
def submit(b,**kw):
    return b.submit(**(dict(department='Scalping',symbol='DEMO',kind='limit',quantity=5,cap=100.5,stop=98,target=106,expires=bar(5).time,order_id='order-0001')|kw))
def test_reservation_and_open_only(env):
    s,t,b=env; r=submit(b); assert r['reserved']==50350; assert r['reserved_risk']==1450; assert not s.rows('orders')
    with pytest.raises(Rejected): t.engine.buy('Scalping','DEMO',100,98,106,'direct-001')
    assert t.append('DEMO',bar(1,101,102,99,100))['pending']==[] # low crosses limit but open does not
    out=t.append('DEMO',bar(2))['pending'][0]; assert out['state']=='filled'; assert out['filled_qty']==5; assert not b.status()['reservations']
    assert s.rows('orders')[0]['price']==10005; assert s.rows('orders')[0]['qty']==5
    assert t.append('DEMO',bar(2))['duplicate']; assert len(s.rows('orders'))==1
    t.append('DEMO',bar(3,106,107,105,106)); assert sum(x['pnl'] for x in s.rows('orders'))==sum(x['cash']-x['initial'] for x in s.rows('portfolios'))
def test_partial_uses_prior_volume(tmp_path):
    s=Store(str(tmp_path/'x.db'));t=Tape(s);b=PendingBroker(s);t.append('DEMO',bar(0,v=200));submit(b)
    r=t.append('DEMO',bar(1,v=100000))['pending'][0]; assert r['state']=='partial_cancelled';assert r['filled_qty']==2;assert not b.status()['reservations']
def test_halt_and_cancel(env):
    s,t,b=env;submit(b);t.engine.halt();assert b.status()['orders'][0]['state']=='cancelled';assert not b.status()['reservations'];t.append('DEMO',bar(1));assert not s.rows('orders')
    with pytest.raises(Rejected): submit(b,order_id='order-0002')
def test_replace_atomic_and_expiry(env):
    s,t,b=env;submit(b)
    with pytest.raises(Rejected): b.replace('order-0001','order-0002',quantity=1000)
    assert b.status()['orders'][0]['state']=='open'
    b.replace('order-0001','order-0002',expires=bar(1).time); assert t.append('DEMO',bar(1))['pending'][0]['state']=='expired';assert not b.status()['reservations']
def test_concurrent_and_restart(env):
    s,t,b=env
    with ThreadPoolExecutor(max_workers=4) as pool: rows=list(pool.map(lambda _:submit(b),range(4)))
    assert len(b.status()['orders'])==1; assert all(x==rows[0] for x in rows)
    with pytest.raises(Rejected): submit(b,quantity=4)
    t=Tape(Store(s.path)); t.append('DEMO',bar(1));assert len(s.rows('orders'))==1
    assert submit(b)['state']=='filled'
def test_gap_recheck(env):
    s,t,b=env;submit(b,kind='market');r=t.append('DEMO',bar(1,105,106,104,105))['pending'][0];assert r['state']=='rejected';assert not s.rows('orders')
def test_same_bar_stop(env):
    s,t,b=env;submit(b); r=t.append('DEMO',bar(1,100,107,97,104));assert r['pending'][0]['state']=='filled';assert r['exits'][0]['reason']=='stop (stop-first)'

def test_pending_http_and_reservation(tmp_path,monkeypatch):
    import importlib
    from dataclasses import asdict
    from fastapi.testclient import TestClient
    monkeypatch.setenv('NEXUS_DB',str(tmp_path/'api.db'));monkeypatch.delenv('NEXUS_TOKEN',raising=False)
    import nexus.api as a; a=importlib.reload(a)
    with TestClient(a.app) as c:
        assert c.post('/api/tape/bar',json={'symbol':'DEMO',**asdict(bar(0))}).status_code==200
        body=dict(department='Scalping',symbol='DEMO',kind='limit',quantity=5,cap=100.5,stop=98,target=106,expires=bar(5).time,order_id='order-0001')
        assert c.post('/api/paper/pending',json=body).json()['state']=='open'
        assert c.get('/api/paper/pending').json()['reservations'][0]['cents']==50350
        assert c.post('/api/tape/bar',json={'symbol':'DEMO',**asdict(bar(1))}).json()['pending'][0]['state']=='filled'
        assert c.post('/api/live/order',json={}).status_code==404
        assert c.post('/api/evidence',json={'symbol':'ABC','category':'earnings','available_at':bar(0).time,'source':'fixture','payload':{'eps':2,'expected_eps':1,'revenue':120,'expected_revenue':100}}).status_code==200
        assert c.post('/api/evidence/asof',json={'symbol':'ABC','asof':bar(0).time}).json()['agents']['10']['findings']['eps_surprise_pct']==1

def test_reserved_risk_across_symbols(tmp_path):
    s=Store(str(tmp_path/'risk.db'));t=Tape(s);b=PendingBroker(s)
    # Reserve near per-trade maximum repeatedly; the global cap must reject excess.
    for i in range(40):
        sym=f'DEMO{i}';t.append(sym,bar(0,o=100,h=101,l=99,close=100))
    accepted=0
    for i in range(40):
        try:
            b.submit('Scalping',f'DEMO{i}','limit',9,100,94.7,111,bar(5).time,f'reserve-{i:03d}');accepted+=1
        except Rejected: break
    assert 0<accepted<40
    reserved=b.status()['reservations'][0];assert reserved['cents']<=1000000;assert reserved['risk_cents']<=150000
    assert len(s.rows('orders'))==0


def test_resting_limit_multibar_restart_and_reconciliation(tmp_path):
    s=Store(str(tmp_path/'rest.db'));t=Tape(s);b=PendingBroker(s)
    t.append('DEMO',bar(0,v=200));r=submit(b,kind='limit_gtc')
    assert r['reserved']==50750 and r['reserved_risk']==2250
    out=t.append('DEMO',bar(1,v=200))['pending'][0]
    assert out['state']=='open' and out['filled_qty']==2 and out['reserved']>0
    with pytest.raises(Rejected): b.replace('order-0001','order-0002',quantity=1)
    with pytest.raises(Rejected): t.engine.buy('Scalping','DEMO',100,98,106,'manual-gtc-1')
    s=Store(s.path);t=Tape(s);b=PendingBroker(s)
    out=t.append('DEMO',bar(2,v=200))['pending'][0]
    assert out['state']=='open' and out['filled_qty']==4
    out=t.append('DEMO',bar(3,v=200))['pending'][0]
    assert out['state']=='filled' and out['filled_qty']==5 and out['reserved']==0
    assert [x['quantity'] for x in b.status()['fills']]==[2,2,1]
    assert t.append('DEMO',bar(3,v=200))['duplicate']
    assert len(s.rows('positions'))==3
    t.append('DEMO',bar(4,106,107,105,106))
    assert not s.rows('positions')
    assert sum(x['pnl'] for x in s.rows('orders'))==sum(x['cash']-x['initial'] for x in s.rows('portfolios'))

def test_residual_cancelled_when_first_lot_exits(tmp_path):
    s=Store(str(tmp_path/'exit.db'));t=Tape(s);b=PendingBroker(s)
    t.append('DEMO',bar(0,v=200));submit(b,kind='limit_gtc')
    r=t.append('DEMO',bar(1,100,107,97,104,v=200))
    assert r['exits']
    order=b.status()['orders'][0]
    assert order['state']=='partial_cancelled' and order['filled_qty']==2 and order['reserved']==0
    t.append('DEMO',bar(2,v=100000))
    assert len(s.rows('orders'))==2

def test_residual_expiry_preserves_fills(tmp_path):
    s=Store(str(tmp_path/'expiry.db'));t=Tape(s);b=PendingBroker(s)
    t.append('DEMO',bar(0,v=200));submit(b,kind='limit_gtc',expires=bar(2).time)
    t.append('DEMO',bar(1,v=200));out=t.append('DEMO',bar(2,v=200))['pending'][0]
    assert out['state']=='expired' and out['filled_qty']==2 and out['reserved']==0
    assert len(s.rows('positions'))==1
