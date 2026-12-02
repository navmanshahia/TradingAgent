import pytest
from nexus.market_analytics import chart,chain,european
from nexus.engine import Rejected
from test_historical import csv_fixture

def test_chart_point_in_time_averages():
    a=chart('AAPL','USD','fixture',csv_fixture(65));b=chart('AAPL','USD','fixture',csv_fixture(30))
    assert len(a['candles'])==65
    assert a['candles'][:30]==b['candles']
    assert a['candles'][18]['sma20'] is None and a['candles'][19]['sma20']>0
    assert not a['market_verified']
def data():
    return dict(symbol='AAPL',currency='USD',source='fixture only',asof='2025-01-02T15:00:00+00:00',spot=100,contracts=[{'expiry':'2025-02-02T21:00:00+00:00','quote_asof':'2025-01-02T14:59:00+00:00','side':side,'strike':100,'bid':3.0,'ask':3.2,'volume':v,'open_interest':100,'implied_volatility':.2} for side,v in [('call',20),('put',10)]])
def test_chain_freshness_and_model():
    x=data();out=chain(**x);assert out['expiries'][0]['put_call_volume']==.5
    assert 0<out['contracts'][0]['model']['delta']<1
    assert -1<out['contracts'][1]['model']['delta']<0
    assert out['expiries'][0]['liquid_contracts']==2
    x['contracts'][1]['quote_asof']='2025-01-02T14:00:00+00:00'
    out=chain(**x);assert out['expiries'][0]['put_call_volume']==0 and out['expiries'][0]['stale_contracts']==1
    assert not out['authorization']
    x['contracts'].append(x['contracts'][0])
    with pytest.raises(Rejected,match='Duplicate'):chain(**x)
def test_european_put_call_parity():
    import math
    c=european(100,100,.25,.04,0,.2,'call');p=european(100,100,.25,.04,0,.2,'put')
    assert c['model_price']-p['model_price']==pytest.approx(100-100*math.exp(-.01))
    assert c['delta']-p['delta']==pytest.approx(1)
