import pytest
from nexus.evidence import EvidenceStore,analyze,event_signals
from nexus.market import fixture
from nexus.store import Store
from nexus.engine import Rejected
from sqlite3 import IntegrityError

def test_point_in_time_and_research(tmp_path):
    s=Store(str(tmp_path/'e.db')); e=EvidenceStore(s); bars=fixture(); at=bars[-1].time
    p={'revenue':120,'prior_revenue':100,'net_income':12,'free_cash_flow':15,'debt':10,'cash':5,'shares':10,'prior_shares':10,'price':10}
    id=e.add('ABC','fundamentals',bars[0].time,'fixture',p)
    assert id==e.add('ABC','fundamentals',bars[0].time,'fixture',p)
    e.add('ABC','fundamentals','2030-01-01T00:00:00Z','future fixture',p|{'revenue':900})
    rows=e.asof('ABC',at); assert len(rows)==1
    a=analyze(rows); assert a[18]['findings']['revenue_growth']==.2; assert a[14]['findings']['all_pass']; assert a[2]['status']=='blocked'
    signals=event_signals(bars,rows); assert len(signals)==6; assert signals['Growth investing']['signal']; assert not any(x['autonomous_eligible'] for x in signals.values())
    with s.tx() as c:
        with pytest.raises(IntegrityError): c.execute('UPDATE evidence_records SET source=?',('changed',))

def test_disclosure_delay_and_missing(tmp_path):
    e=EvidenceStore(Store(str(tmp_path/'e.db')))
    p={'person':'Example member','transaction_date':'2025-01-01','side':'buy','value_low':1000,'value_high':15000}
    with pytest.raises(Rejected): e.add('ABC','congress','2024-01-01T00:00:00Z','fixture',p)
    e.add('ABC','congress','2025-01-10T00:00:00Z','fixture',p)
    assert analyze(e.asof('ABC','2025-01-09T00:00:00Z'))[11]['status']=='blocked'
    assert analyze(e.asof('ABC','2025-01-10T00:00:00Z'))[11]['findings']['disclosures'][0]['disclosure_delay_days']==9
    with pytest.raises(Rejected): e.add('ABC','earnings','2025-01-10T00:00:00Z','fixture',{'eps':float('nan')})

def test_all_nine_roles(tmp_path):
    e=EvidenceStore(Store(str(tmp_path/'e.db'))); at='2025-01-02T00:00:00Z'
    vals={'news':{'headline':'New contract','text':'Company wins contract'},'earnings':{'eps':2,'expected_eps':1,'revenue':120,'expected_revenue':100},'congress':{'person':'Example','transaction_date':'2025-01-01','side':'buy','value_low':100,'value_high':1000},'institutional':{'holder':'Example fund','period_end':'2024-12-31','form':'13F','shares':100,'previous_shares':80},'fundamentals':{'revenue':120,'prior_revenue':100,'net_income':12,'free_cash_flow':15,'debt':10,'cash':5,'shares':10,'prior_shares':10,'price':10},'sentiment':{'positive':10,'negative':5,'neutral':5},'macro':{'series':'test','units':'percent','value':3,'previous':4},'options':{'call_volume':100,'put_volume':50,'call_open_interest':200,'put_open_interest':100,'implied_volatility':.3}}
    for k,p in vals.items(): e.add('ABC',k,at,'fixture',p)
    a=analyze(e.asof('ABC',at));assert len(a)==9;assert all(x['status']=='research only' and not x['authorization'] for x in a.values());assert a[17]['findings']['put_call_volume']==.5
