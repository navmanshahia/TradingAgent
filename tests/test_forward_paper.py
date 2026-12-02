from datetime import datetime,timedelta,timezone
from dataclasses import asdict
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor
import pytest
from nexus.store import Store
from nexus.forward_paper import ForwardPaper,next_open
from nexus.currency_ledger import CurrencyLedger
from nexus.engine import Rejected
from nexus.market import Bar
from nexus.historical_paper import dump

START=datetime(2025,1,2,14,30,tzinfo=timezone.utc)
def snapshot(store,n,received,skip=None):
    rows=[]
    for i in range(n):
        if i==skip:continue
        o=START+timedelta(minutes=i);end=o+timedelta(minutes=1)
        # High and low stay inside the usual stop/target.
        b=Bar(end.isoformat(),100.,100.4,99.6,100.,10000)
        rows.append({'provider_timestamp':o.astimezone(ZoneInfo('America/New_York')).strftime('%Y-%m-%d %H:%M:%S'),'estimated_available_at':(end+timedelta(minutes=1)).isoformat(),'bar':asdict(b)})
    ident='snapshot-'+str(n)+'-'+str(skip)
    p={'id':ident,'symbol':'AAPL','interval':'1min','requested_entitlement':'realtime','source':'mock licensed data','fetched_at':received.isoformat(),'asof':rows[-1]['bar']['time'],'estimated_available_at':rows[-1]['estimated_available_at'],'freshness':'within configured age window','bars':rows}
    with store.tx() as c:
        c.execute('INSERT INTO watch_attempts VALUES(?,?,?,?,?,?,?)',(ident,'2025-01-02',received.timestamp(),'AAPL','1min','realtime','completed'))
        c.execute('INSERT INTO watch_snapshots VALUES(?,?,?,?,?) ON CONFLICT(symbol,interval,entitlement) DO UPDATE SET payload=excluded.payload,fetched=excluded.fetched',('AAPL','1min','realtime',received.timestamp(),dump(p)))
def setup(tmp_path,monkeypatch):
    pytest.importorskip('exchange_calendars')
    import nexus.forward_paper as f
    monkeypatch.setattr(f,'now',lambda:(START+timedelta(minutes=29)).isoformat())
    monkeypatch.setattr(f,'signal',lambda *a:True)
    monkeypatch.setenv('NEXUS_ENABLE_FORWARD_PAPER','1')
    s=Store(str(tmp_path/'forward.db'));r=ForwardPaper(s)
    out=r.create('AAPL','USD','tech','XNYS','1min','realtime','Trend continuation',experimental=True,provider_open_labels=True)
    r.control(out['id'],'resume')
    return s,r,out['id'],out['account_id']
def test_receipt_fence_and_restart(tmp_path,monkeypatch):
    s,r,rid,aid=setup(tmp_path,monkeypatch)
    t=START+timedelta(minutes=31,seconds=30)
    snapshot(s,30,t)
    x=r.tick(rid,clock=t);assert x['proposal']['decision_at']==t.isoformat()
    assert not r.status(rid)['account']['lots']
    with pytest.raises(Rejected,match='owned'):CurrencyLedger(s).exchange(aid,'bad-fx-0001','USD',10)
    t2=START+timedelta(minutes=35,seconds=30)
    snapshot(s,34,t2)
    r=ForwardPaper(Store(s.path))
    with ThreadPoolExecutor(max_workers=3) as pool:rs=list(pool.map(lambda _:r.tick(rid,clock=t2),range(3)))
    assert sum(x['state']=='processed' for x in rs)==1
    st=r.status(rid);filled=[o for o in st['observations'] if o['outcome']['fills']]
    assert len(filled)==1 and datetime.fromisoformat(filled[0]['opening'])>t
    assert st['account']['reconciles'] and not s.rows('orders')
def test_missing_bar_blocks_atomic_and_pause_fences(tmp_path,monkeypatch):
    s,r,rid,aid=setup(tmp_path,monkeypatch)
    t=START+timedelta(minutes=31,seconds=30);snapshot(s,30,t);r.tick(rid,clock=t)
    before=CurrencyLedger(s).status(aid)
    t2=START+timedelta(minutes=35,seconds=30);snapshot(s,34,t2,skip=31)
    assert r.tick(rid,clock=t2)['state']=='blocked'
    assert CurrencyLedger(s).status(aid)==before and r.status(rid)['proposal'] is None
    assert r.tick(rid,clock=t2)['state']=='blocked'
def test_session_successor():
    pytest.importorskip('exchange_calendars')
    o=datetime(2025,7,3,16,59,tzinfo=timezone.utc)
    assert next_open('XNYS',o,timedelta(minutes=1))==datetime(2025,7,7,13,30,tzinfo=timezone.utc)


def test_unpromoted_profile_blocks_new_forward_proposal(tmp_path,monkeypatch):
    s,r,_,_=setup(tmp_path,monkeypatch)
    from nexus.evolution import EvolutionLab
    profile=EvolutionLab(s).create('AAPL','USD','Trend continuation')
    run=r.create('AAPL','USD','tech','XNYS','1min','realtime','Trend continuation',experimental=True,provider_open_labels=True,research_profile_id=profile['id'])
    r.control(run['id'],'resume')
    t=START+timedelta(minutes=31,seconds=30);snapshot(s,30,t)
    assert r.tick(run['id'],clock=t)['proposal'] is None
    assert 'No compatible promoted version' in r.status(run['id'])['reason']
