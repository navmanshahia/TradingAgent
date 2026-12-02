import pytest, json, importlib
from datetime import datetime,timedelta,timezone
from concurrent.futures import ThreadPoolExecutor
from nexus.store import Store
from nexus.engine import Engine,Rejected,equity_snapshot
from nexus.stream import Tape
from nexus.market import Bar,fixture
from nexus.research import holdout,bootstrap,prediction,evaluate_predictions
from fastapi.testclient import TestClient

@pytest.fixture
def sys(tmp_path):
    s=Store(str(tmp_path/'upgrade.db')); return s,Tape(s)
def bar(i,o=100,h=101,l=99,c=100):
    return Bar((datetime(2025,1,2,14,30,tzinfo=timezone.utc)+timedelta(minutes=i)).isoformat(),o,h,l,c,1000)
def buy(t,**kw):
    t.append('DEMO',bar(0)); return t.buy('Scalping','DEMO',98,105,'managed-001',**kw)
def test_atomic_stop_priority(sys):
    s,t=sys; p=buy(t); b=bar(1,100,106,97,104); r=t.append('DEMO',b)
    assert r['exits'][0]['reason']=='stop (stop-first)'; assert r['exits'][0]['price']==9795
    assert not s.rows('positions'); assert t.append('DEMO',b)['duplicate']; assert len(s.rows('orders'))==2
    with pytest.raises(Rejected): t.append('DEMO',bar(1))
def test_gap_loss_and_halt(sys):
    s,t=sys; buy(t); t.engine.halt(); r=t.append('DEMO',bar(1,90,92,89,91)); assert r['exits'][0]['price']==8996
    with pytest.raises(Rejected): t.buy('Scalping','DEMO',85,110,'managed-002')
def test_target(sys):
    s,t=sys; buy(t); r=t.append('DEMO',bar(1,106,107,105,106)); assert r['exits'][0]['price']==10500
    assert sum(x['pnl'] for x in s.rows('orders'))==sum(x['cash']-x['initial'] for x in s.rows('portfolios'))
def test_trailing_no_same_bar_lookahead(sys):
    s,t=sys; buy(t,trail_bps=100); assert not t.append('DEMO',bar(1,100,104,99,103))['exits']; assert s.rows('positions')[0]['stop']==10296
    assert t.append('DEMO',bar(2,102,104,101,103))['exits'][0]['reason']=='gap stop'
def test_time_exit(sys):
    s,t=sys; buy(t,max_bars=1); assert t.append('DEMO',bar(1))['exits'][0]['reason']=='time exit'
def test_alert_dedup(sys):
    s,t=sys; a=t.alert('DEMO',100,'above'); assert t.append('DEMO',bar(0))['alerts']==[a]; assert not t.append('DEMO',bar(1))['alerts']
def test_out_of_order(sys):
    s,t=sys; t.append('DEMO',bar(1));
    with pytest.raises(Rejected): t.append('DEMO',bar(0))
def test_manual_not_auto_closed(sys):
    s,t=sys; t.engine.buy('Scalping','DEMO',100,98,105,'manual-001'); assert not t.append('DEMO',bar(0,90,92,89,91))['exits']; assert len(s.rows('positions'))==1
    with s.tx() as c: assert not equity_snapshot(c)['Scalping']['fully_marked']
def test_marked_equity(sys):
    s,t=sys; p=buy(t); t.append('DEMO',bar(1,100,104,99,103));
    with s.tx() as c: assert equity_snapshot(c)['Scalping']['equity']==1000000-p['qty']*p['price']-100+p['qty']*10300

def test_concurrent_duplicate(sys):
    s,t=sys; t.append('DEMO',bar(0));
    def f(_): return t.buy('Scalping','DEMO',98,105,'managed-001')
    with ThreadPoolExecutor(max_workers=4) as pool: results=list(pool.map(f,range(4)))
    assert all(x==results[0] for x in results); assert len(s.rows('orders'))==1
    with pytest.raises(Rejected): t.buy('Scalping','DEMO',97,107,'managed-001')
def test_manual_idempotency_bracket(sys):
    s,t=sys; t.engine.buy('Scalping','DEMO',100,98,105,'manual-001')
    with pytest.raises(Rejected): t.engine.buy('Scalping','DEMO',100,97,107,'manual-001')
def test_tape_reject_real_symbols(sys):
    s,t=sys
    with pytest.raises(Rejected): t.append('AAPL',bar(0))
def test_research_split_and_bootstrap():
    bars=fixture(); r=holdout(bars,['EMA crossover','VWAP bounce']); assert r['train_end']<r['test_start']; assert r['selected'] in ('EMA crossover','VWAP bounce'); assert r['status']=='exploratory, not approved'
    assert bootstrap([{'pnl':10}]*5)['status']=='insufficient trades'; assert bootstrap([{'pnl':10}]*10)['pnl_median']==100

def test_prediction_no_hindsight(sys):
    s,t=sys; t.append('DEMO',bar(0)); p=prediction(s,'DEMO',bar(0).time,bar(1).time,'up',100,'SYNTHETIC TAPE'); assert not evaluate_predictions(s)
    t.append('DEMO',bar(1,100,102,99,101)); assert evaluate_predictions(s)[0]['correct']; assert not evaluate_predictions(s)
    with pytest.raises(ValueError): prediction(s,'DEMO',bar(0).time,bar(1).time,'up',100,'SYNTHETIC TAPE')
def test_migration_preserves_ledger(sys):
    s,t=sys; p=buy(t); reopened=Store(s.path); assert reopened.rows('positions')[0]['id']==p['position_id']; assert reopened.rows('schema_version')[0]['version']==2

def test_api_upgrade(tmp_path,monkeypatch):
    monkeypatch.setenv('NEXUS_DB',str(tmp_path/'new.db')); monkeypatch.delenv('NEXUS_TOKEN',raising=False)
    import nexus.api as a; a=importlib.reload(a)
    with TestClient(a.app) as c:
        from dataclasses import asdict
        assert c.post('/api/tape/bar',json={'symbol':'DEMO',**asdict(bar(0))}).status_code==200
        assert c.post('/api/tape/buy',json={'symbol':'DEMO','department':'Scalping','stop':98,'target':105,'order_id':'managed-001'}).status_code==200
        assert c.get('/api/status').json()['positions'][0]['managed']
        assert c.post('/api/tape/bar',json={'symbol':'DEMO',**asdict(bar(1,100,106,97,104))}).json()['exits']
        assert c.post('/api/evaluate',json={}).status_code==200; assert len(c.get('/api/agents/history').json())==25
        assert c.post('/api/research/holdout',json={}).status_code==200; assert len(c.get('/api/research/history').json())==1
        assert c.post('/api/research/tournament',json={}).status_code==200
        assert c.post('/api/live/order',json={}).status_code==404
        assert c.post('/api/halt',json={'enabled':True},headers={'Origin':'https://other.example'}).status_code==403

def test_historical_provider_contract():
    import httpx
    from nexus.providers import AlphaVantageDaily,ProviderUnavailable
    def handler(req):
        assert req.url.host=='www.alphavantage.co'; assert req.url.params['function']=='TIME_SERIES_DAILY'
        return httpx.Response(200,json={'Meta Data':{'2. Symbol':'AAPL','5. Time Zone':'US/Eastern'},'Time Series (Daily)':{'2025-01-02':{'1. open':'100','2. high':'103','3. low':'99','4. close':'101','5. volume':'123'}}})
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        bars=AlphaVantageDaily('test-not-real',c).fetch('AAPL'); assert bars[0].close==101; assert bars[0].time=='2025-01-02T21:00:00+00:00'
        with pytest.raises(ProviderUnavailable): AlphaVantageDaily('test-not-real',c).fetch('MSFT')
    with httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(200,json={'Note':'quota'}))) as c:
        with pytest.raises(ProviderUnavailable): AlphaVantageDaily('test-not-real',c).fetch('AAPL')


def test_provider_timezone_alias_and_unknown():
    import httpx
    from nexus.providers import AlphaVantageDaily,ProviderUnavailable
    def response(zone):
        return httpx.Response(200,json={'Meta Data':{'2. Symbol':'AAPL','5. Time Zone':zone},
           'Time Series (Daily)':{'2025-07-02':{'1. open':'100','2. high':'103','3. low':'99','4. close':'101','5. volume':'123'}}})
    with httpx.Client(transport=httpx.MockTransport(lambda req: response('US/Eastern'))) as client:
        assert AlphaVantageDaily('test-not-real',client).fetch('AAPL')[0].time=='2025-07-02T20:00:00+00:00'
    with httpx.Client(transport=httpx.MockTransport(lambda req: response('Unknown/Zone'))) as client:
        with pytest.raises(ProviderUnavailable,match='ZoneInfoNotFoundError'):
            AlphaVantageDaily('test-not-real',client).fetch('AAPL')
