import pytest
from nexus.market import fixture,validate,Bar,load_csv
from nexus.engine import Engine,Rejected,size_order
from nexus.store import Store
from nexus.replay import backtest
from nexus.agents import evaluate,NAMES
from nexus.strategies import RULES
@pytest.fixture
def system(tmp_path):
    s=Store(str(tmp_path/'test.db')); return s,Engine(s)
def test_buy_sell_accounting(system):
    s,e=system; b=e.buy('Scalping','DEMO',100,98,105,'buy-00001'); assert b['qty']==10
    assert s.rows('portfolios')[0]['cash']==899900
    x=e.sell(b['position_id'],105,'sell-0001'); assert x['pnl']==4800
    assert s.rows('portfolios')[0]['cash']==1004800
    assert not s.rows('positions')
def test_duplicate_buy(system):
    s,e=system; a=e.buy('Scalping','DEMO',100,98,105,'buy-00001'); b=e.buy('Scalping','DEMO',100,98,105,'buy-00001'); assert a==b; assert len(s.rows('positions'))==1
    with pytest.raises(Rejected): e.buy('Day Trading','DEMO',100,98,105,'buy-00001')
def test_halt(system):
    s,e=system; a=e.buy('Scalping','DEMO',100,98,105,'buy-00001'); e.halt()
    with pytest.raises(Rejected): e.buy('Day Trading','OTHER',100,98,105,'buy-00002')
    assert e.sell(a['position_id'],98,'sell-0001')['pnl']<0
    e.halt(False); assert e.buy('Day Trading','OTHER',100,98,105,'buy-00002')
def test_risk_bracket(system):
    s,e=system
    for a in [(100,101,105),(100,98,101),(0,98,105)]:
        with pytest.raises(Rejected): e.buy('Scalping','DEMO',*a,'buy-00001')
    assert not s.rows('orders')
def test_cross_department_duplicate(system):
    s,e=system; e.buy('Scalping','DEMO',100,98,105,'buy-00001')
    with pytest.raises(Rejected): e.buy('Day Trading','DEMO',100,98,105,'buy-00002')
def test_position_size():
    q=size_order(1000000,1000000,10000,9000); assert q==4; assert q*1000+200<=5000
def test_ohlcv_duplicate():
    b=fixture(n=2)
    with pytest.raises(ValueError): validate([b[0],b[0]])
def test_ohlcv_bad_price():
    with pytest.raises(ValueError): validate([Bar('2025-01-01T12:00:00+00:00',1,0,1,1,100)])
def test_agents_fail_closed(system):
    s,e=system; r=evaluate(fixture(),store=s); assert len(r['agents'])==len(NAMES)==25; assert r['decision']=='NO TRADE'; assert len([x for x in r['agents'] if x['status']=='blocked'])==9; assert not s.rows('orders')
@pytest.mark.parametrize('strategy',list(RULES))
def test_replay_accounting(strategy):
    r=backtest(fixture(),strategy); assert round(sum(x['pnl'] for x in r['trades']),2)==round(r['pnl'],2); assert r['curve'][-1]['value']==r['final']; assert all(x['entry_time']<=x['exit_time'] for x in r['trades']); assert 0<=r['max_drawdown']<=1

def test_csv():
    assert len(load_csv('time,open,high,low,close,volume\n2025-01-01T12:00:00Z,1,2,.5,1.5,100'))==1
