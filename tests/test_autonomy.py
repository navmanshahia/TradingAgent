import json, sqlite3, importlib
import pytest
from concurrent.futures import ThreadPoolExecutor
from nexus.autonomy import Autonomous,qualification
from nexus.store import Store
from nexus.engine import Rejected
from nexus.market import fixture
from nexus.research import prediction
from fastapi.testclient import TestClient

@pytest.fixture
def sys(tmp_path):
    s=Store(str(tmp_path/'auto.db')); return s,Autonomous(s)

def setup_auto(a,total=50): return a.start(mode='autonomous',experimental=True,total=total)['run']
def advance(a,r,n):
    for _ in range(n): a.step(r['id'])
def test_observation_and_explicit_authorization(sys):
    s,a=sys
    with pytest.raises(Rejected): a.start(mode='autonomous')
    with pytest.raises(Rejected): a.start(mode='autonomous',experimental=True,strategy='RSI reversal')
    r=a.start(total=35)['run']; advance(a,r,36); st=a.status(r['id'])
    assert st['run']['state']=='completed' and not st['orders']
    assert st['task_counts'] and len(st['agents'])==25
    assert all(x['decision']=='NO TRADE' for x in st['decisions'])

def test_complete_restart_accounting_shadow(sys):
    s,a=sys; r=setup_auto(a,160); advance(a,r,60); a=Autonomous(Store(s.path)); advance(a,r,101); st=a.status(r['id'])
    assert st['run']['state']=='completed' and st['run']['cursor']==160
    assert len({x['agent'] for x in st['task_counts']})==25
    assert any(x['latest']['result']['status']=='blocked' for x in st['agents'] if x['agent_id']==2)
    buys=[x for x in st['orders'] if x['side']=='BUY']; sells=[x for x in st['orders'] if x['side']=='SELL']; assert buys and len(buys)==len(sells)
    assert not s.rows('positions'); assert sum(x['pnl'] for x in sells)+1000000==next(x['cash'] for x in s.rows('portfolios') if x['name']==r['department'])
    assert len(st['shadows'])==len(buys) and all(x['exit_price'] is not None for x in st['shadows'])
    assert any(x['status']=='exploratory prefix holdout' and not x['approved'] for x in st['learning'])
    assert st['paid_api_budget']==0 and not st['run']['qualification']['market_validated']
    with s.tx() as c:
        tasks=c.execute("SELECT * FROM auto_tasks WHERE run_id=? AND kind='adjudicate'",(r['id'],)).fetchall()
        assert tasks and all(x['state']=='done' for x in tasks)
        for x in buys:
            oid=x['id'].removeprefix('auto-entry-'); d=json.loads(c.execute('SELECT payload FROM auto_decisions WHERE id=?',(oid,)).fetchone()[0]); bar=json.loads(c.execute('SELECT payload FROM market_bars WHERE symbol=? AND asof=?',(r['symbol'],d['entry']['expected_bar'])).fetchone()[0]); assert x['price']==round(round(bar['open']*100)*1.0005)

def test_halt_after_proposal_and_tape_ownership(sys):
    s,a=sys; r=setup_auto(a); advance(a,r,30); assert a.status(r['id'])['run']['pending']
    a.engine.halt(); a.step(r['id']); assert not s.rows('orders')
    with pytest.raises(Rejected): a.tape.append(r['symbol'],fixture(n=60)[31])
    with pytest.raises(Rejected): a.engine.buy(r['department'],r['symbol'],100,98,105,'manual-test-001')
    with pytest.raises(Rejected): a.configure(6,False)

def test_pause_cancel_and_no_duplicate(sys):
    s,a=sys; r=setup_auto(a); advance(a,r,31); assert len(s.rows('orders'))==1
    a.control(r['id'],'pause'); a.step(r['id']); assert a.status(r['id'])['run']['cursor']==31
    a.control(r['id'],'resume'); a.control(r['id'],'cancel'); assert not s.rows('positions'); assert len(s.rows('orders'))==2
    assert a.status(r['id'])['run']['state']=='cancelled'; a.step(r['id']); assert len(s.rows('orders'))==2

def test_task_failure_retries_and_fail_closed(sys,monkeypatch):
    s,a=sys; r=setup_auto(a); advance(a,r,29); a.tick(r['id'])
    def fail(*args): raise ValueError('test injected failure')
    monkeypatch.setattr(a,'_role',fail)
    assert [a.work(r['id'])['status'] for _ in range(3)]==['retry','retry','dead']
    assert a.status(r['id'])['run']['state']=='paused'; assert not s.rows('orders')
    with pytest.raises(Rejected): a.control(r['id'],'resume')

def test_concurrent_step_serialized(sys):
    s,a=sys; r=setup_auto(a); advance(a,r,30)
    with ThreadPoolExecutor(max_workers=2) as pool: list(pool.map(lambda _:a.step(r['id']),range(2)))
    assert len([x for x in s.rows('orders') if x['side']=='BUY'])==1
    assert len(s.rows('market_bars'))==a.status(r['id'])['run']['cursor']

def test_stale_proposal_rejected(sys):
    s,a=sys; r=setup_auto(a); advance(a,r,30)
    with s.tx() as c:
        p=json.loads(c.execute('SELECT pending FROM auto_runs WHERE id=?',(r['id'],)).fetchone()[0]); p['expected_bar']='1900-01-01T00:00:00+00:00'; c.execute('UPDATE auto_runs SET pending=? WHERE id=?',(json.dumps(p),r['id']))
    a.step(r['id']); assert not s.rows('orders')

def test_prediction_append_only(sys):
    s,a=sys; b=fixture(n=2); a.tape.append('DEMO',b[0]); p=prediction(s,'DEMO',b[0].time,b[1].time,'up',round(b[0].close,2),'SYNTHETIC TAPE')
    with pytest.raises(sqlite3.IntegrityError):
        with s.tx() as c:c.execute('DELETE FROM predictions WHERE id=?',(p['id'],))

def test_api_new_routes(tmp_path,monkeypatch):
    monkeypatch.setenv('NEXUS_DB',str(tmp_path/'api.db')); monkeypatch.delenv('NEXUS_TOKEN',raising=False)
    import nexus.api as api
    api=importlib.reload(api)
    with TestClient(api.app) as c:
        assert c.get('/api/autonomy').json()['run'] is None
        r=c.post('/api/autonomy/start',json={'total':35}).json()['run']; assert c.post(f"/api/autonomy/{r['id']}/step",json={}).status_code==200
        assert c.get('/api/autonomy').json()['run']['cursor']==1
        assert c.post('/api/autonomy/agents/6/config',json={'enabled':False}).status_code==409
        assert c.post('/api/autonomy/agents/2/config',json={'enabled':False}).status_code==200

def test_unmarked_exposure_blocks_autonomy(sys):
    s,a=sys; a.engine.buy('Scalping','MANUAL',100,98,105,'manual-risk-001'); r=setup_auto(a); advance(a,r,31)
    assert not a.status(r['id'])['orders']
    assert any('Unmarked portfolio exposure' in x['payload'] for x in s.rows('events'))

def test_backup_preserves_data(sys,tmp_path):
    from nexus.backup import backup
    s,a=sys; r=a.start(total=35)['run']; a.step(r['id']); dest=tmp_path/'backup.db'; backup(s.path,dest)
    assert Autonomous(Store(str(dest))).status(r['id'])['run']['cursor']==1
    with pytest.raises(ValueError): backup(s.path,dest)


def test_autonomous_open_uses_pending_fill_records(tmp_path):
    from nexus.autonomy import Autonomous
    from nexus.store import Store
    s=Store(str(tmp_path/'auto-gateway.db'));a=Autonomous(s)
    r=a.start(mode='autonomous',experimental=True,total=80,seed=77)['run'];rid=r['id']
    for _ in range(81):a.step(rid)
    result=a.status(rid)
    buys=[x for x in result['orders'] if x['side']=='BUY']
    assert buys
    with s.tx() as c:
        rows=c.execute('SELECT f.*,p.symbol,p.state,p.reserved FROM pending_fills f JOIN pending_orders p ON p.id=f.pending_id WHERE p.symbol=?',(r['symbol'],)).fetchall()
        assert len(rows)==len(buys)
        assert {x['id'] for x in rows}=={x['id'] for x in buys}
        assert all(x['state'] in ('filled','partial_cancelled') and x['reserved']==0 for x in rows)
