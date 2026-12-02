import pytest,httpx,json
from datetime import datetime,timezone
from concurrent.futures import ThreadPoolExecutor
from nexus.portfolio_risk import portfolio_risk
from nexus.notifications import dispatch_daily,telegram_report
from nexus.store import Store
from test_historical import csv_fixture

AT='2025-01-02T16:00:00+00:00'
def item(sym,currency='USD',sector='Technology'):
    return {'symbol':sym,'source':'test fixture','currency':currency,'sector':sector,'quantity':10,'csv_text':csv_fixture(65)}
def run(**kw):
    return portfolio_risk(**(dict(items=[item('AAPL'),item('MSFT','CAD')],cash={'USD':100,'CAD':200},base_currency='CAD',usd_cad=1.4,fx_asof=AT,asof=AT)|kw))
def test_risk_fx_sector_correlation():
    r=run()
    assert r['cash_base_cents']=={'USD':14000,'CAD':20000}
    assert r['total_base_cents']==sum(x['value_base_cents'] for x in r['positions'])+34000
    assert r['sectors'][0]['cap_exceeded']
    assert r['correlations'][0]['correlation']==pytest.approx(1)
    assert r['correlations'][0]['matched_intervals']==64
    assert not r['authorization']
    with pytest.raises(ValueError):run(fx_asof='2025-01-03T00:00:00+00:00')
    with pytest.raises(ValueError):run(asof='2025-02-01T00:00:00+00:00',fx_asof='2025-02-01T00:00:00+00:00')
def test_daily_dispatch_at_most_once(tmp_path):
    s=Store(str(tmp_path/'x.db'));sent=[];t=datetime(2025,1,2,23,tzinfo=timezone.utc)
    assert dispatch_daily(s,'email',hour=18,clock=t,sender=sent.append)['state']=='not due'
    with ThreadPoolExecutor(max_workers=4) as p:r=list(p.map(lambda _:dispatch_daily(s,'email',hour=12,clock=t,sender=sent.append),range(4)))
    assert len(sent)==1
    assert any(x['state']=='sent' for x in r)
    def fail(x):raise RuntimeError('uncertain')
    assert dispatch_daily(s,'telegram',hour=12,clock=t,sender=fail)['state']=='unconfirmed'
    assert dispatch_daily(s,'telegram',hour=12,clock=t,sender=sent.append)['duplicate_suppressed']
    assert len(sent)==1
def test_telegram_contract(tmp_path,monkeypatch):
    monkeypatch.setenv('NEXUS_TELEGRAM_TOKEN','123456:'+('a'*30));monkeypatch.setenv('NEXUS_TELEGRAM_CHAT','1234')
    from nexus.reporting import portfolio_report
    result=portfolio_report(Store(str(tmp_path/'x.db')))
    def handler(req):
        assert req.url.host=='api.telegram.org'
        body=json.loads(req.content);assert body['chat_id']=='1234' and 'LOCAL PAPER' in body['text']
        return httpx.Response(200,json={'ok':True})
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:assert telegram_report(result,client=c)
    with httpx.Client(transport=httpx.MockTransport(lambda req:httpx.Response(500))) as c:
        with pytest.raises(RuntimeError):telegram_report(result,client=c)
