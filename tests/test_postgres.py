import os,uuid,json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta,timezone
import pytest
from nexus.store import Store
from nexus.engine import Engine,Rejected
from nexus.market import Bar
from nexus.stream import Tape
from nexus.pending import PendingBroker
from nexus.currency_ledger import CurrencyLedger
from nexus.agent_queue import AgentQueue
from nexus.shadow_league import ShadowLeague
from nexus.db_migrate import copy_sqlite_to_postgres
from nexus.postgres import dialect,Row
from test_historical import csv_fixture

DSN=os.getenv('NEXUS_TEST_POSTGRES_DSN')
def test_narrow_dialect():
    assert dialect("SELECT id FROM experiments WHERE json_extract(payload,'$.mode') LIKE 'ISOLATED HISTORICAL %' AND id=?",True)=="SELECT id FROM experiments WHERE (payload::jsonb ->> 'mode') LIKE 'ISOLATED HISTORICAL %%' AND id=%s"
    assert dialect("SELECT '?' AS q, ? AS value",True)=="SELECT '?' AS q, %s AS value"
    r=Row([('coalesce',1),('coalesce',2)])
    assert r[0]==1 and r[1]==2 and r['coalesce']==1

@pytest.fixture
def pg():
    if not DSN:pytest.skip('Real PostgreSQL service not configured')
    import psycopg
    from psycopg import sql
    schema='nexus_test_'+uuid.uuid4().hex[:20];store=Store(dsn=DSN,schema=schema)
    try:yield store
    finally:
        with psycopg.connect(DSN,autocommit=True) as c:c.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))

def bar(i,v=200):
    return Bar((datetime(2025,1,2,14,30,tzinfo=timezone.utc)+timedelta(minutes=i)).isoformat(),100,101,99,100,v)
def test_pg_pending_atomic_and_immutable(pg):
    import psycopg
    t=Tape(pg);b=PendingBroker(pg);t.append('DEMO',bar(0))
    args=dict(department='Scalping',symbol='DEMO',kind='limit_gtc',quantity=5,cap=100.5,stop=98,target=106,expires=bar(5).time,order_id='order-0001')
    with ThreadPoolExecutor(max_workers=3) as pool:r=list(pool.map(lambda _:b.submit(**args),range(3)))
    assert r[0]==r[1]==r[2]
    for i in range(1,4):t.append('DEMO',bar(i))
    assert b.status()['orders'][0]['state']=='filled'
    assert [x['quantity'] for x in b.status()['fills']]==[2,2,1]
    from nexus.evidence import EvidenceStore
    EvidenceStore(pg).add('AAPL','earnings',bar(0).time,'test',{'eps':2,'expected_eps':1,'revenue':120,'expected_revenue':100})
    with pytest.raises(psycopg.errors.CheckViolation):
        with pg.tx() as c:c.execute('DELETE FROM evidence_records')
    assert pg.rows('portfolios')
def test_pg_research_and_currency(pg):
    l=CurrencyLedger(pg);aid=l.create('paper','CAD',{'CAD':8000,'USD':2000},1.4,bar(0).time,'fixture')['id']
    l.mark(aid,'mark-0001',bar(1).time,1.4,'fixture',[{'symbol':'AAPL','currency':'USD','sector':'Technology','price':100}])
    l.buy(aid,'buy-00001','AAPL',5,98,104);l.sell(aid,'sell-0001','AAPL',2)
    assert l.status(aid)['reconciles']
    q=AgentQueue(pg);r=q.start('AAPL','fixture','USD',csv_fixture(65));r=q.drain(r['id'],4)
    assert r['state']=='completed' and len(r['jobs'])==25
    league=ShadowLeague(pg);r=league.start('AAPL','fixture','USD',csv_fixture(65),['Trend continuation','EMA crossover'],'Trend continuation',experimental=True)
    assert league.step(r['id'],2)['cursor']==2
    from nexus.historical import historical_research
    r=historical_research(pg,symbol='AAPL',source='fixture',currency='USD',csv_text=csv_fixture(65),candidates=['EMA crossover'],mode='single')
    with pg.tx() as c:assert c.execute("SELECT id FROM experiments WHERE id=? AND json_extract(payload,'$.mode') LIKE 'ISOLATED HISTORICAL %'",(r['id'],)).fetchone()[0]==r['id']
def test_pg_copy_and_refuse_overwrite(pg,tmp_path):
    src=Store(str(tmp_path/'source.db'));e=Engine(src);p=e.buy('Scalping','AAPL',100,98,105,'source-buy-01');e.sell(p['position_id'],105,'source-sell-01')
    before=src.rows('orders')
    out=copy_sqlite_to_postgres(src.path,DSN,pg.schema)
    assert out['status']=='verified copy' and pg.rows('orders')==before and src.rows('orders')==before
    assert pg.rows('portfolios')==src.rows('portfolios')
    assert len(pg.rows('events'))==len(src.rows('events'))
    e=Engine(pg);e.halt();assert len(pg.rows('events'))==len(src.rows('events'))+1
    with pytest.raises(ValueError):copy_sqlite_to_postgres(src.path,DSN,pg.schema)
def test_pg_api(pg,monkeypatch):
    import importlib
    from fastapi.testclient import TestClient
    monkeypatch.setenv('NEXUS_POSTGRES_DSN',DSN);monkeypatch.setenv('NEXUS_POSTGRES_SCHEMA',pg.schema);monkeypatch.delenv('NEXUS_TOKEN',raising=False);monkeypatch.delenv('NEXUS_RBAC_FILE',raising=False);monkeypatch.delenv('NEXUS_SESSION_AUTH',raising=False)
    import nexus.api as a
    a=importlib.reload(a)
    with TestClient(a.app) as c:
        assert c.get('/healthz').json()['status']=='ok'
        assert len(c.get('/api/status').json()['portfolios'])==5
        assert c.get('/api/reports/portfolio').json()['all_cash_reconciles']
    monkeypatch.delenv('NEXUS_POSTGRES_DSN')


def test_pg_evolution_registry(pg):
    from nexus.evolution import EvolutionLab
    l=EvolutionLab(pg);r=l.create('AAPL','CAD','EMA crossover');assert l.status(r['id'])['champion']['parameters']['strategy']=='EMA crossover'
    assert l.control(r['id'],'retire')['state']=='retired'


def test_pg_managed_currency(pg):
    from nexus.currency_ledger import CurrencyLedger
    l=CurrencyLedger(pg);aid=l.create('managed','CAD',{'CAD':8000,'USD':2000},1.4,bar(0).time,'fixture',execution_mode='managed')['id']
    def advance(i,lo):
        return l.advance(aid,'managed-bar-'+str(i),bar(i).time,1.4,'fixture',[{'symbol':'AAPL','currency':'USD','sector':'tech','open':100,'high':108,'low':lo,'close':100,'volume':200}])
    advance(1,99);l.queue(aid,'managed-buy-001','AAPL',5,101,98,107)
    r=advance(2,97);assert r['details']['fills'][0]['filled_qty']==2 and r['details']['exits'][0]['reason']=='stop-first'
    assert l.status(aid)['reconciles']


def test_pg_private_backup_restore(pg,tmp_path):
    import psycopg
    from psycopg import sql
    from nexus.pg_backup import snapshot,restore
    from nexus.portfolio_replay import PortfolioReplay
    from test_portfolio_replay import args
    from pathlib import Path
    r=PortfolioReplay(pg);out=r.start(**args());rid=out['id']
    for i in range(32):r.step(rid,i)
    before=r.status(rid);aid=before['account_id'];account=CurrencyLedger(pg).status(aid)
    dst=tmp_path/'pg.json';snap=snapshot(pg,dst)
    assert snap['bytes']>0
    with pytest.raises(FileExistsError):snapshot(pg,dst)
    tampered=tmp_path/'tampered.json';raw=json.loads(dst.read_text());raw['payload']['tables']['settings'][0]['value']='tampered';tampered.write_text(json.dumps(raw))
    target='nexus_restore_'+uuid.uuid4().hex[:20]
    with pytest.raises(ValueError,match='checksum'):restore(tampered,DSN,target)
    try:
        restored=restore(dst,DSN,target);assert restored['status']=='verified copy'
        new=Store(dsn=DSN,schema=target)
        assert PortfolioReplay(new).status(rid)==before and CurrencyLedger(new).status(aid)==account
        assert PortfolioReplay(new).step(rid,32)['cursor']==33
        assert r.status(rid)==before
        with pytest.raises(ValueError):restore(dst,DSN,target)
    finally:
        with psycopg.connect(DSN,autocommit=True) as c:c.execute(sql.SQL('DROP SCHEMA IF EXISTS {} CASCADE').format(sql.Identifier(target)))
