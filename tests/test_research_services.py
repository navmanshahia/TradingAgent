import json
import pytest
import httpx
from nexus.scanner import scan
from nexus.reporting import portfolio_report
from nexus.local_ai import advisory
from nexus.providers import ProviderUnavailable
from nexus.store import Store
from nexus.engine import Engine
from test_historical import csv_fixture

def test_parallel_scan_and_isolation(tmp_path):
    s=Store(str(tmp_path/'scan.db'));before=s.rows('portfolios')
    items=[{'symbol':sym,'source':'fixture','currency':'USD','csv_text':csv_fixture(65)} for sym in ('AAPL','MSFT')]
    r=scan(s,items,'2025-01-02T15:15:00+00:00',2)
    assert r['workers']==2 and len(r['results'])==2
    assert all(len(x['technical_signals'])==14 and len(x['external_roles'])==9 and not x['authorization'] for x in r['results'])
    assert all(x['asof']<='2025-01-02T15:15:00+00:00' for x in r['results'])
    assert s.rows('portfolios')==before and not s.rows('orders')
    with pytest.raises(ValueError):scan(s,[items[0],items[0]],'2025-01-02T15:15:00+00:00')

def test_portfolio_report_reconciliation(tmp_path):
    s=Store(str(tmp_path/'report.db'));e=Engine(s);p=e.buy('Scalping','AAPL',100,98,105,'report-buy-1')
    r=portfolio_report(s);assert r['all_cash_reconciles']
    d=next(x for x in r['portfolios'] if x['department']=='Scalping')
    assert not d['fully_marked'] and d['open_positions']==1
    e.sell(p['position_id'],105,'report-sell-1')
    r=portfolio_report(s);assert r['all_cash_reconciles']
    d=next(x for x in r['portfolios'] if x['department']=='Scalping')
    assert d['closed_trades']==1 and d['win_rate']==1

def test_ollama_opt_in_and_loopback(monkeypatch):
    monkeypatch.delenv('NEXUS_ENABLE_OLLAMA',raising=False)
    with pytest.raises(ProviderUnavailable):advisory('local-model','Explain',{})
    monkeypatch.setenv('NEXUS_ENABLE_OLLAMA','1')
    def handler(req):
        assert str(req.url)=='http://127.0.0.1:11434/api/generate'
        body=json.loads(req.content);assert body['stream'] is False and 'tools' not in body
        return httpx.Response(200,json={'response':'Research only','done':True})
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        r=advisory('local-model','Explain',{'pnl':1},client=c)
        assert not r['authorization'] and r['paid_api_cost_usd']==0
    with httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(500))) as c:
        with pytest.raises(ProviderUnavailable):advisory('local-model','Explain',{},client=c)
