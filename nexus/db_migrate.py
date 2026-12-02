"""Copy a consistent SQLite snapshot into a fresh dedicated PostgreSQL schema.
Never overwrites a populated target or mutates the original SQLite database.
"""
import argparse,hashlib,json,os,sqlite3,tempfile
from pathlib import Path
from .backup import backup
from .store import Store,DEPARTMENTS

TABLES=('portfolios','positions','orders','events','settings','schema_version','order_intents','marks','managed','market_bars','alerts','agent_runs','experiments','predictions','outcomes','equity_peaks','day_equity','auto_runs','auto_tasks','auto_decisions','auto_learning','auto_agent_config','auto_shadows','pending_orders','evidence_records','historical_paper','pending_fills','shadow_leagues','shadow_members','strategy_reviews','research_agent_batches','research_agent_jobs','report_dispatch','auth_sessions','auth_rate','auth_totp','watch_attempts','watch_snapshots','cloud_usage','mc_accounts','mc_events','rbac_sessions','rbac_rate','evolution_profiles','evolution_versions','evolution_proposals','evolution_evaluations','evolution_events','portfolio_replays','research_schedules','scheduled_batches','research_schedule_events','global_exposure_policy','forward_paper','forward_observations','watchlists','financial_feed_snapshots','online_learning')
RESET={'auth_sessions','auth_rate','rbac_sessions','rbac_rate'}
def canonical(rows):
    return hashlib.sha256('\n'.join(sorted(json.dumps(dict(r),sort_keys=True,allow_nan=False) for r in rows)).encode()).hexdigest()
def copy_sqlite_to_postgres(source,dsn,schema='quant_nexus'):
    if not dsn:raise ValueError('Explicit target PostgreSQL DSN required')
    target=Store(dsn=dsn,schema=schema)
    with tempfile.TemporaryDirectory() as tmp:
        snap=backup(source,Path(tmp)/'snapshot.sqlite3')
        Store(str(snap)) # migrations on the private copy only
        with sqlite3.connect(snap) as src:
            src.row_factory=sqlite3.Row
            rows={name:[] if name in RESET else [dict(r) for r in src.execute(f'SELECT * FROM {name} ORDER BY rowid')] for name in TABLES}
            return restore_rows(target,rows)

def restore_rows(target,rows):
    """Copy data only into a pristine app schema in one transaction."""
    if target.backend!='postgresql' or set(rows)!=set(TABLES):raise ValueError('Invalid PostgreSQL restore target or table manifest')
    from .postgres import ORDERED
    with target.tx() as c:
        for name in TABLES:
            existing=[dict(x) for x in c.execute(f'SELECT * FROM {name}')]
            if name=='portfolios':
                if canonical(existing)!=canonical([{'name':d,'cash':1000000,'initial':1000000,'currency':'USD'} for d in DEPARTMENTS]):raise ValueError('Target portfolios are not pristine')
            elif name=='settings':
                if existing!=[{'key':'halt','value':'false'}]:raise ValueError('Target settings are not pristine')
            elif name=='auto_agent_config':
                if canonical(existing)!=canonical([{'agent':i,'enabled':1} for i in range(1,26)]):raise ValueError('Target agent configuration is not pristine')
            elif name=='schema_version':pass
            elif existing:raise ValueError('Target is not empty: '+name)
            # Column identifiers are obtained from the initialized target, never the backup.
            cols=[r[0] for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() AND table_name=? AND column_name!='rowid' ORDER BY ordinal_position",(name,))]
            if not cols or not isinstance(rows[name],list) or any(not isinstance(r,dict) or set(r)!=set(cols) for r in rows[name]):raise ValueError('Invalid table columns: '+name)
            if name in RESET and rows[name]:raise ValueError('Active sessions cannot be restored')
        c.execute('TRUNCATE '+','.join(TABLES)+' RESTART IDENTITY')
        result={}
        for name in TABLES:
            data=rows[name]
            if data:
                cols=[r[0] for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() AND table_name=? AND column_name!='rowid' ORDER BY ordinal_position",(name,))]
                c.executemany(f"INSERT INTO {name} ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",[tuple(r[k] for k in cols) for r in data])
            actual=[dict(r) for r in c.execute(f'SELECT * FROM {name}'+(' ORDER BY rowid' if name in ORDERED else ''))]
            if canonical(data)!=canonical(actual) or (name in ORDERED and data!=actual):raise RuntimeError('Target verification failed: '+name)
            result[name]={'rows':len(data),'sha256':canonical(data)}
        c.execute("SELECT setval(pg_get_serial_sequence('events','id'),COALESCE((SELECT MAX(id) FROM events),1),EXISTS(SELECT 1 FROM events))")
        return {'status':'verified copy','schema':target.schema,'tables':result,'sessions_reset':sorted(RESET),'source_preserved':True,'warning':'Stop existing application/workers before migration and independently verify balances. No automatic cutover.'}

def main():
    p=argparse.ArgumentParser(description='Copy SQLite to a fresh PostgreSQL schema');p.add_argument('source');p.add_argument('--schema',default=os.getenv('NEXUS_POSTGRES_SCHEMA','quant_nexus'));a=p.parse_args()
    print(json.dumps(copy_sqlite_to_postgres(a.source,os.getenv('NEXUS_POSTGRES_DSN'),a.schema),indent=2))
if __name__=='__main__':main()
