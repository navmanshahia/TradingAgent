import csv,io
from dataclasses import asdict
from concurrent.futures import ThreadPoolExecutor
import pytest
from nexus.store import Store
from nexus.currency_ledger import CurrencyLedger
from nexus.portfolio_replay import PortfolioReplay
from nexus.market import fixture
from nexus.engine import Rejected

def args():
    bars=fixture('DEMOUS',65,42)
    return dict(name='synchronized',base_currency='CAD',initial_cash={'CAD':10000,'USD':5000},assets=[{'symbol':'DEMOUS','currency':'USD','sector':'tech','strategy':'Trend continuation'},{'symbol':'DEMOCAD','currency':'CAD','sector':'finance','strategy':'Trend continuation'}],fx=[{'asof':b.time,'usd_cad':1.4,'source':'synthetic rate'} for b in bars],synthetic=True,bar_count=65,mode='experiment',experimental=True)
def test_replay_atomic_restart_and_reconciliation(tmp_path):
    s=Store(str(tmp_path/'replay.db'));r=PortfolioReplay(s);old=s.rows('portfolios');out=r.start(**args());rid=out['id'];aid=out['account_id']
    with ThreadPoolExecutor(max_workers=3) as p:res=list(p.map(lambda _:r.step(rid,0),range(3)))
    assert all(x['cursor']==1 for x in res)
    with pytest.raises(Rejected,match='owned'):CurrencyLedger(s).exchange(aid,'manual-fx-01','CAD',100)
    with pytest.raises(Rejected):r.step(rid,3)
    assert r.control(rid,'pause')['state']=='paused'
    assert r.step(rid,1)['cursor']==1
    r=PortfolioReplay(Store(s.path));r.control(rid,'resume')
    for i in range(1,65):out=r.step(rid,i)
    assert out['state']=='completed' and len(out['curve'])==65
    acct=CurrencyLedger(s).status(aid)
    assert acct['reconciles'] and not acct['lots'] and not acct['pending']
    assert any(x['reason']=='queued next-opening proposal' for x in out['decisions'])
    assert s.rows('portfolios')==old and not s.rows('orders')
def test_replay_observation_and_fx_validation(tmp_path):
    s=Store(str(tmp_path/'observe.db'));r=PortfolioReplay(s);a=args();a['mode']='observation'
    bad=args();bad['fx'][1]['asof']=bad['fx'][0]['asof']
    with pytest.raises(Rejected):r.start(**bad)
    out=r.start(**a)
    for i in range(65):out=r.step(out['id'],i)
    assert out['account']['equity_base_cents']==out['initial_base_cents']
    assert not out['account']['lots']
def test_historical_synchronized_sources(tmp_path):
    s=Store(str(tmp_path/'history.db'));r=PortfolioReplay(s);a=args();a['synthetic']=False
    for item,sym in zip(a['assets'],('AAPL','SHOP.TO')):
        item['symbol']=sym;item['source']='generated test fixture, not actual market data'
        rows=[asdict(b) for b in fixture(sym,65)];f=io.StringIO();w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows);item['csv_text']=f.getvalue()
    out=r.start(**a);assert not out['synthetic'] and out['assets'][0]['data_sha256']
    assert r.step(out['id'],0)['cursor']==1
    assert r.control(out['id'],'cancel')['state']=='cancelled'
    assert CurrencyLedger(s).status(out['account_id'])['reconciles']


def test_fault_after_bar_rolls_back_cursor_and_ledger(tmp_path,monkeypatch):
    s=Store(str(tmp_path/'fault.db'));r=PortfolioReplay(s);out=r.start(**args());rid=out['id'];aid=out['account_id']
    before=r.status(rid);ledger_before=CurrencyLedger(s).status(aid)
    advance=CurrencyLedger.advance
    def crash(self,*a,**k):
        advance(self,*a,**k)
        raise RuntimeError('injected failure after ledger mutation')
    monkeypatch.setattr(CurrencyLedger,'advance',crash)
    with pytest.raises(RuntimeError,match='injected'):r.step(rid,0)
    assert r.status(rid)==before and CurrencyLedger(s).status(aid)==ledger_before
    monkeypatch.setattr(CurrencyLedger,'advance',advance)
    r=PortfolioReplay(Store(s.path))
    assert r.step(rid,0)['cursor']==1
    assert CurrencyLedger(s).status(aid)['event_count']==1

def test_concurrent_replay_retry_stress(tmp_path):
    s=Store(str(tmp_path/'stress.db'));r=PortfolioReplay(s);out=r.start(**args());rid=out['id']
    # 128 simultaneous/repeated calls in 16 batches. Each batch may advance once.
    with ThreadPoolExecutor(max_workers=8) as pool:
        for i in range(16):
            rs=list(pool.map(lambda _:r.step(rid,i),range(8)))
            assert all(x['cursor']==i+1 for x in rs)
    acct=CurrencyLedger(s).status(out['account_id'])
    assert acct['event_count']==16 and acct['reconciles']


def test_promoted_research_parameters_frozen_for_later_paper_replay(tmp_path,monkeypatch):
    from nexus.evolution import EvolutionLab,config
    import nexus.evolution as evo
    from test_historical import csv_fixture
    s=Store(str(tmp_path/'champion.db'));lab=EvolutionLab(s);p=lab.create('AAPL','USD','Trend continuation');pid=p['id']
    def metrics(bars,params,initial,stress=False):
        v=.01 if params==config('Trend continuation') else .03
        return {'net_return':v,'net_pnl':v*initial,'max_drawdown':.01,'trades':12,'score':v-.01,'profit_factor':2}
    monkeypatch.setattr(evo,'_run',metrics)
    train=csv_fixture(120);test=train.replace('2025-01-02','2025-01-03')
    pr=lab.propose(pid,train,'fixture',['EMA crossover']);ev=lab.evaluate(pid,pr['id'],test,'fixture',auto_promote=True)
    a=args();a['synthetic']=False;a['assets']=a['assets'][:1];a['assets'][0].update(symbol='AAPL',source='later fixture',csv_text=csv_fixture(65),research_profile_id=pid)
    bars=fixture('AAPL',65);a['fx']=[{'asof':b.time,'usd_cad':1.4,'source':'fixture'} for b in bars]
    r=PortfolioReplay(s)
    with pytest.raises(Rejected,match='strictly follow'):r.start(**a)
    a['assets'][0]['csv_text']=a['assets'][0]['csv_text'].replace('2025-01-02','2025-01-06')
    a['fx']=[x|{'asof':x['asof'].replace('2025-01-02','2025-01-06')} for x in a['fx']]
    out=r.start(**a);asset=out['assets'][0]
    assert asset['research_version_id']==ev['promoted_version'] and asset['paper_parameters']==ev['candidate']
    lab.control(pid,'rollback',p['active_version'])
    assert r.status(out['id'])['assets'][0]['research_version_id']==ev['promoted_version']
    assert not out['authorization'] and not s.rows('orders')
