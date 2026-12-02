import pytest,httpx
from types import SimpleNamespace
from nexus.providers import SECSubmissions,ProviderUnavailable
from nexus.webull_paper import inspect_sandbox,HOST

def test_webull_readonly_contract():
    calls=[]
    def client(k,s,r):
        assert r=='us';return SimpleNamespace(add_endpoint=lambda region,host:calls.append((region,host)))
    def response(x): return SimpleNamespace(status_code=200,json=lambda:x)
    def trade(c):
        assert calls==[('us',HOST)]
        return SimpleNamespace(account_v2=SimpleNamespace(get_account_list=lambda:response([{'account_id':'test','account_type':'CASH'}]),get_account_balance=lambda id:response({'cash':'10000'}),get_account_position=lambda id:response([])))
    r=inspect_sandbox('fixture','fixture','test',api_factory=client,trade_factory=trade);assert r['order_execution'] is False; assert r['balance']['cash']=='10000'
    calls.clear()
    with pytest.raises(ProviderUnavailable): inspect_sandbox('fixture','fixture','other',api_factory=client,trade_factory=trade)

def test_sec_contract():
    def handler(r):
        assert r.url.host=='data.sec.gov';assert r.url.path=='/submissions/CIK0000000123.json';assert r.headers['User-Agent']=='Research test@example.invalid'
        return httpx.Response(200,json={'cik':'123','name':'Example','filings':{'recent':{'form':['13F-HR'],'accessionNumber':['0000000123-25-000001'],'acceptanceDateTime':['2025-02-10T10:00:00Z'],'reportDate':['2024-12-31']}}})
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        r=SECSubmissions('Research test@example.invalid',c).fetch('123');assert r['filings'][0]['available_at']=='2025-02-10T10:00:00+00:00';assert r['filings'][0]['form']=='13F-HR'
    with pytest.raises(ProviderUnavailable): SECSubmissions('')
