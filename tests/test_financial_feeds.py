from datetime import datetime,timedelta,timezone
import pytest,httpx
from nexus.store import Store
from nexus.financial_feeds import FinancialFeeds,AlphaFinancial,request_params
from nexus.providers import ProviderUnavailable
from nexus.evidence import EvidenceStore
from nexus.engine import Rejected
from nexus.market_watch import MarketWatch

T=datetime(2025,1,2,16,tzinfo=timezone.utc)
def test_news_receipt_time_atomic_import_and_shared_budget(tmp_path,monkeypatch):
    monkeypatch.setenv('NEXUS_ENABLE_FINANCIAL_FEEDS','1')
    monkeypatch.setenv('NEXUS_AV_DAILY_REQUEST_LIMIT','2')
    monkeypatch.setenv('NEXUS_AV_MIN_GAP_SECONDS','15')
    monkeypatch.setenv('NEXUS_ENABLE_MARKET_WATCH','1')
    monkeypatch.setenv('NEXUS_AV_ENTITLEMENT','delayed')
    s=Store(str(tmp_path/'feed.db'));f=FinancialFeeds(s)
    payload={'feed':[{'title':'Company announces contract','summary':'New agreement','url':'https://example.invalid/article','ticker_sentiment':[{'ticker':'IBM'}],'time_published':'20250101T100000'},{'title':'Other','summary':'Other company','url':'https://example.invalid/other','ticker_sentiment':[{'ticker':'MSFT'}]}]}
    class Provider:
        def fetch(self,p):assert p['function']=='NEWS_SENTIMENT' and p['tickers']=='IBM';return payload
    with pytest.raises(ProviderUnavailable):f.poll('IBM','news',provider=Provider(),clock=lambda:T)
    out=f.poll('IBM','news',True,provider=Provider(),clock=lambda:T)
    assert out['summary']['items']==2 and 'payload' not in out
    r=f.import_news(out['id']);assert len(r['evidence_ids'])==1 and r['skipped']==1
    assert f.import_news(out['id'])==r
    ev=EvidenceStore(s)
    assert not ev.asof('IBM',(T-timedelta(seconds=1)).isoformat())
    assert len(ev.asof('IBM',T.isoformat()))==1
    with pytest.raises(ProviderUnavailable):f.poll('IBM','news',True,provider=Provider(),clock=lambda:T)
    f.poll('IBM','news',True,provider=Provider(),clock=lambda:T+timedelta(seconds=20))
    with pytest.raises(ProviderUnavailable,match='daily request limit'):MarketWatch(s).poll('IBM','5min','delayed',provider=object(),clock=T+timedelta(seconds=40))
    assert len(f.history())==2 and not s.rows('orders')
def test_transport_no_redirect_and_errors():
    secret='test-key-never-store-999'
    def handler(req):
        assert req.url.host=='www.alphavantage.co'
        assert req.url.params['function']=='EARNINGS' and req.url.params['apikey']==secret
        return httpx.Response(200,json={'Information':'Demo key required'})
    with httpx.Client(transport=httpx.MockTransport(handler),follow_redirects=False) as c:
        with pytest.raises(ProviderUnavailable):AlphaFinancial(secret,c).fetch(request_params('IBM','earnings'))
    with pytest.raises(Rejected):request_params('IBM','invalid')
    with pytest.raises(Rejected):request_params('IBM','macro_cpi')
def test_earnings_snapshot_and_reviewed_mapping(tmp_path,monkeypatch):
    monkeypatch.setenv('NEXUS_ENABLE_FINANCIAL_FEEDS','1')
    s=Store(str(tmp_path/'eps.db'));f=FinancialFeeds(s)
    class Provider:
        def fetch(self,p):return {'symbol':'IBM','quarterlyEarnings':[{'reportedEPS':'2','estimatedEPS':'1.5','reportedDate':'2024-10-10','fiscalDateEnding':'2024-09-30'}]}
    out=f.poll('IBM','earnings',True,provider=Provider(),clock=lambda:T)
    assert out['summary']['quarterly_eps'][0]['eps_surprise_fraction']==pytest.approx(1/3)
    with pytest.raises(Rejected):f.import_reviewed(out['id'],[{'category':'earnings','payload':{'eps':2,'expected_eps':1.5}}])
    assert not EvidenceStore(s).asof('IBM',T.isoformat())
    f.import_reviewed(out['id'],[{'category':'earnings','payload':{'eps':2,'expected_eps':1.5,'revenue':100,'expected_revenue':95}}])
    assert len(EvidenceStore(s).asof('IBM',T.isoformat()))==1
    assert f.get(out['id'])['payload']['symbol']=='IBM'
