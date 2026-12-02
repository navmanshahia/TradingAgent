import json
import pytest,httpx
from datetime import datetime,timedelta,timezone
from nexus.market_watch import IntradayProvider,MarketWatch
from nexus.cloud_ai import advisory,history
from nexus.providers import ProviderUnavailable
from nexus.store import Store

AT=datetime(2025,1,2,16,10,tzinfo=timezone.utc)
def response(req):
    assert req.url.host=='www.alphavantage.co' and req.url.params['entitlement']=='realtime'
    start=datetime(2025,1,2,9,30)
    series={(start+timedelta(minutes=i)).strftime('%Y-%m-%d %H:%M:%S'):{'1. open':'100','2. high':'101','3. low':'99','4. close':'100','5. volume':'1000'} for i in range(40)}
    return httpx.Response(200,json={'Meta Data':{'2. Symbol':'AAPL','4. Interval':'1min','6. Time Zone':'US/Eastern'},'Time Series (1min)':series})
def test_watch_optin_quota_and_stale(tmp_path,monkeypatch):
    s=Store(str(tmp_path/'watch.db'));w=MarketWatch(s)
    monkeypatch.delenv('NEXUS_ENABLE_MARKET_WATCH',raising=False)
    with pytest.raises(ProviderUnavailable):w.poll('AAPL')
    monkeypatch.setenv('NEXUS_ENABLE_MARKET_WATCH','1');monkeypatch.setenv('NEXUS_AV_ENTITLEMENT','realtime')
    monkeypatch.setenv('NEXUS_AV_DAILY_REQUEST_LIMIT','1')
    with httpx.Client(transport=httpx.MockTransport(response)) as c:
        p=IntradayProvider('fake',c);r=w.poll('AAPL','1min','realtime',provider=p,clock=AT)
        assert r['bar_count']==39 and r['freshness']=='within configured age window'
        assert not r['authorization'] and len(r['technical_signals'])==14
        assert w.history(clock=AT)[0]['freshness']=='within configured age window'
        assert not w.history(clock=AT+timedelta(hours=1))[0]['technical_signals']
        with pytest.raises(ProviderUnavailable,match='daily request'):w.poll('AAPL','1min','realtime',provider=p,clock=AT+timedelta(minutes=2))
    assert not s.rows('orders')
def test_watch_provider_wrong_symbol_rejected():
    with httpx.Client(transport=httpx.MockTransport(response)) as c:
        with pytest.raises(ProviderUnavailable):IntradayProvider('fake',c).fetch('MSFT','1min','realtime',clock=AT)
def setup_cloud(monkeypatch):
    for k,v in {'NEXUS_ENABLE_OPENAI':'1','OPENAI_API_KEY':'fake','NEXUS_OPENAI_MODEL':'test-model','NEXUS_OPENAI_MONTHLY_CENTS':'2','NEXUS_OPENAI_INPUT_USD_PER_MILLION':'1','NEXUS_OPENAI_OUTPUT_USD_PER_MILLION':'1'}.items():monkeypatch.setenv(k,v)
def test_paid_advisory_budget_and_consent(tmp_path,monkeypatch):
    s=Store(str(tmp_path/'cloud.db'));monkeypatch.delenv('NEXUS_ENABLE_OPENAI',raising=False)
    with pytest.raises(ProviderUnavailable):advisory(s,'Explain',{},True)
    setup_cloud(monkeypatch)
    with pytest.raises(ValueError):advisory(s,'Explain',{})
    calls=[]
    def handler(req):
        calls.append(1);assert req.url.host=='api.openai.com' and req.headers['Authorization']=='Bearer fake'
        body=json.loads(req.content);assert body['store'] is False and body['tools']==[] and body['max_output_tokens']==512
        return httpx.Response(200,json={'status':'completed','output':[{'type':'message','role':'assistant','content':[{'type':'output_text','text':'Research only'}]}],'usage':{'input_tokens':100,'output_tokens':20}})
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        for _ in range(2):
            r=advisory(s,'Explain',{},True,client=c);assert r['estimated_cost_cents']==1 and not r['authorization']
        with pytest.raises(ProviderUnavailable,match='reservation limit'):advisory(s,'Explain',{},True,client=c)
    assert len(calls)==2 and len(history(s))==2
def test_paid_failure_keeps_reservation(tmp_path,monkeypatch):
    setup_cloud(monkeypatch);s=Store(str(tmp_path/'cloud.db'))
    with httpx.Client(transport=httpx.MockTransport(lambda req:httpx.Response(500))) as c:
        with pytest.raises(ProviderUnavailable):advisory(s,'Explain',{},True,client=c)
    assert history(s)[0]['state']=='unconfirmed' and history(s)[0]['charged_cents']>=1
