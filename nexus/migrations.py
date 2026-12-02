"""Idempotent additive migrations preserving v0.1 ledgers."""
def migrate(c):
    c.execute('CREATE TABLE IF NOT EXISTS schema_version(version INTEGER PRIMARY KEY)')
    c.execute('CREATE TABLE IF NOT EXISTS order_intents(id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS marks(symbol TEXT PRIMARY KEY, price INTEGER NOT NULL, asof TEXT NOT NULL, source TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS managed(position_id TEXT PRIMARY KEY, opened_bar TEXT NOT NULL, trail_bps INTEGER NOT NULL, high_water INTEGER NOT NULL, max_bars INTEGER NOT NULL, bars_seen INTEGER NOT NULL DEFAULT 0, FOREIGN KEY(position_id) REFERENCES positions(id) ON DELETE CASCADE)')
    c.execute('CREATE TABLE IF NOT EXISTS market_bars(symbol TEXT NOT NULL, asof TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(symbol,asof))')
    c.execute('CREATE TABLE IF NOT EXISTS alerts(id TEXT PRIMARY KEY,symbol TEXT NOT NULL,threshold INTEGER NOT NULL,direction TEXT NOT NULL,triggered TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS agent_runs(id TEXT PRIMARY KEY, agent_id INTEGER NOT NULL, opportunity_id TEXT NOT NULL, timestamp TEXT NOT NULL, payload TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS experiments(id TEXT PRIMARY KEY,timestamp TEXT NOT NULL,payload TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS predictions(id TEXT PRIMARY KEY, timestamp TEXT NOT NULL,payload TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS outcomes(id TEXT PRIMARY KEY, timestamp TEXT NOT NULL,payload TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS equity_peaks(department TEXT PRIMARY KEY, peak INTEGER NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS day_equity(department TEXT NOT NULL, day TEXT NOT NULL, equity INTEGER NOT NULL, PRIMARY KEY(department,day))')
    c.execute('INSERT OR IGNORE INTO schema_version VALUES(2)')
    c.execute('CREATE TABLE IF NOT EXISTS auto_runs(id TEXT PRIMARY KEY, symbol TEXT UNIQUE NOT NULL, department TEXT NOT NULL, mode TEXT NOT NULL, state TEXT NOT NULL, cursor INTEGER NOT NULL, total INTEGER NOT NULL, seed INTEGER NOT NULL, strategy TEXT NOT NULL, qualification TEXT NOT NULL, pending TEXT, created TEXT NOT NULL, updated TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS auto_tasks(id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES auto_runs(id), opportunity TEXT NOT NULL, agent INTEGER NOT NULL, kind TEXT NOT NULL, priority INTEGER NOT NULL, asof TEXT NOT NULL, payload TEXT NOT NULL, state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, result TEXT, error TEXT, created TEXT NOT NULL, finished TEXT)')
    c.execute('CREATE INDEX IF NOT EXISTS auto_tasks_queue ON auto_tasks(run_id,state,priority,created)')
    c.execute('CREATE TABLE IF NOT EXISTS auto_decisions(id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES auto_runs(id), asof TEXT NOT NULL, decision TEXT NOT NULL, payload TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS auto_learning(id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES auto_runs(id), asof TEXT NOT NULL, payload TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS auto_agent_config(agent INTEGER PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 1)')
    c.executemany('INSERT OR IGNORE INTO auto_agent_config(agent,enabled) VALUES(?,1)',[(i,) for i in range(1,26)])
    c.execute('INSERT OR IGNORE INTO schema_version VALUES(3)')
    c.execute('CREATE TABLE IF NOT EXISTS auto_shadows(id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES auto_runs(id), position_id TEXT NOT NULL, asof TEXT NOT NULL, entry INTEGER NOT NULL, stop INTEGER NOT NULL, target INTEGER NOT NULL, qty INTEGER NOT NULL, bars_seen INTEGER NOT NULL DEFAULT 0, exit_price INTEGER, exit_asof TEXT, pnl INTEGER, reason TEXT)')
    for table in ('predictions','outcomes'):
        for op in ('UPDATE','DELETE'):
            c.execute(f"CREATE TRIGGER IF NOT EXISTS immutable_{table}_{op.lower()} BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT,'Journal append-only'); END")

    c.execute("""CREATE TABLE IF NOT EXISTS pending_orders(
        id TEXT PRIMARY KEY, department TEXT NOT NULL REFERENCES portfolios(name), symbol TEXT NOT NULL,
        kind TEXT NOT NULL, qty INTEGER NOT NULL, cap INTEGER NOT NULL, stop INTEGER NOT NULL,
        target INTEGER NOT NULL, submitted TEXT NOT NULL, expires TEXT NOT NULL,
        state TEXT NOT NULL, reserved INTEGER NOT NULL, reserved_risk INTEGER NOT NULL,
        filled_qty INTEGER NOT NULL DEFAULT 0, fill_id TEXT, reason TEXT, intent TEXT NOT NULL)""")
    c.execute("CREATE UNIQUE INDEX IF NOT EXISTS pending_symbol ON pending_orders(symbol) WHERE state='open'")
    c.execute('INSERT OR IGNORE INTO schema_version VALUES(4)')
    c.execute('''CREATE TABLE IF NOT EXISTS evidence_records(
        id TEXT PRIMARY KEY, symbol TEXT NOT NULL, category TEXT NOT NULL,
        available_at TEXT NOT NULL, source TEXT NOT NULL, payload TEXT NOT NULL, imported_at TEXT NOT NULL)''')
    c.execute('CREATE INDEX IF NOT EXISTS evidence_asof ON evidence_records(symbol,category,available_at)')
    for op in ('UPDATE','DELETE'):
        c.execute(f"CREATE TRIGGER IF NOT EXISTS evidence_immutable_{op.lower()} BEFORE {op} ON evidence_records BEGIN SELECT RAISE(ABORT,'Evidence append-only'); END")

    c.execute('CREATE TABLE IF NOT EXISTS historical_paper(id TEXT PRIMARY KEY,created TEXT NOT NULL,meta TEXT NOT NULL,bars TEXT NOT NULL,evidence TEXT NOT NULL,state TEXT NOT NULL)')
    c.execute('INSERT OR IGNORE INTO schema_version VALUES(5)')

    c.execute('CREATE TABLE IF NOT EXISTS pending_fills(id TEXT PRIMARY KEY,pending_id TEXT NOT NULL REFERENCES pending_orders(id),position_id TEXT NOT NULL,quantity INTEGER NOT NULL,price INTEGER NOT NULL,asof TEXT NOT NULL,fee INTEGER NOT NULL)')
    c.execute('CREATE INDEX IF NOT EXISTS pending_fills_group ON pending_fills(pending_id)')
    c.execute('INSERT OR IGNORE INTO schema_version VALUES(6)')

    c.execute('CREATE TABLE IF NOT EXISTS shadow_leagues(id TEXT PRIMARY KEY,created TEXT NOT NULL,meta TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS shadow_members(league_id TEXT NOT NULL REFERENCES shadow_leagues(id),run_id TEXT UNIQUE NOT NULL REFERENCES historical_paper(id),strategy TEXT NOT NULL,PRIMARY KEY(league_id,strategy))')
    c.execute('CREATE TABLE IF NOT EXISTS strategy_reviews(id TEXT PRIMARY KEY,training_id TEXT NOT NULL REFERENCES shadow_leagues(id),holdout_id TEXT UNIQUE NOT NULL REFERENCES shadow_leagues(id),created TEXT NOT NULL,payload TEXT NOT NULL)')
    for op in ('UPDATE','DELETE'):
        c.execute(f"CREATE TRIGGER IF NOT EXISTS strategy_reviews_immutable_{op.lower()} BEFORE {op} ON strategy_reviews BEGIN SELECT RAISE(ABORT,'Review append-only'); END")
    c.execute('INSERT OR IGNORE INTO schema_version VALUES(7)')

    c.execute('CREATE TABLE IF NOT EXISTS research_agent_batches(id TEXT PRIMARY KEY,created TEXT NOT NULL,meta TEXT NOT NULL,bars TEXT NOT NULL,evidence TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS research_agent_jobs(batch_id TEXT NOT NULL REFERENCES research_agent_batches(id),agent INTEGER NOT NULL,state TEXT NOT NULL,attempts INTEGER NOT NULL,lease REAL,token TEXT,result TEXT,error TEXT,PRIMARY KEY(batch_id,agent))')
    c.execute('INSERT OR IGNORE INTO schema_version VALUES(8)')

    c.execute('CREATE TABLE IF NOT EXISTS report_dispatch(channel TEXT NOT NULL,day TEXT NOT NULL,state TEXT NOT NULL,created TEXT NOT NULL,error TEXT,PRIMARY KEY(channel,day))')
    c.execute('INSERT OR IGNORE INTO schema_version VALUES(9)')

    c.execute('CREATE TABLE IF NOT EXISTS auth_sessions(token_hash TEXT PRIMARY KEY,expires INTEGER NOT NULL,config_id TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS auth_rate(bucket INTEGER PRIMARY KEY,attempts INTEGER NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS auth_totp(seed_id TEXT PRIMARY KEY,counter INTEGER NOT NULL)')
    c.execute('INSERT OR IGNORE INTO schema_version VALUES(10)')

    c.execute('CREATE TABLE IF NOT EXISTS watch_attempts(id TEXT PRIMARY KEY,day TEXT NOT NULL,requested REAL NOT NULL,symbol TEXT NOT NULL,interval TEXT NOT NULL,entitlement TEXT NOT NULL,state TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS watch_snapshots(symbol TEXT NOT NULL,interval TEXT NOT NULL,entitlement TEXT NOT NULL,fetched REAL NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(symbol,interval,entitlement))')
    c.execute('CREATE TABLE IF NOT EXISTS cloud_usage(id TEXT PRIMARY KEY,month TEXT NOT NULL,created TEXT NOT NULL,model TEXT NOT NULL,state TEXT NOT NULL,charged_cents INTEGER NOT NULL,input_tokens INTEGER,output_tokens INTEGER)')
    c.execute('INSERT OR IGNORE INTO schema_version VALUES(11)')

    c.execute('CREATE TABLE IF NOT EXISTS mc_accounts(id TEXT PRIMARY KEY,created TEXT NOT NULL,state TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS mc_events(account_id TEXT NOT NULL REFERENCES mc_accounts(id),id TEXT NOT NULL,created TEXT NOT NULL,intent TEXT NOT NULL,result TEXT NOT NULL,PRIMARY KEY(account_id,id))')
    for op in ('UPDATE','DELETE'):
        c.execute(f"CREATE TRIGGER IF NOT EXISTS mc_events_immutable_{op.lower()} BEFORE {op} ON mc_events BEGIN SELECT RAISE(ABORT,'Paper journal append-only'); END")
    c.execute('INSERT OR IGNORE INTO schema_version VALUES(12)')

    c.execute('CREATE TABLE IF NOT EXISTS rbac_sessions(token_hash TEXT PRIMARY KEY,username TEXT NOT NULL,expires INTEGER NOT NULL,fingerprint TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS rbac_rate(bucket INTEGER PRIMARY KEY,attempts INTEGER NOT NULL)')
    c.execute('INSERT OR IGNORE INTO schema_version VALUES(13)')

    c.execute('CREATE TABLE IF NOT EXISTS evolution_profiles(id TEXT PRIMARY KEY,symbol TEXT NOT NULL,currency TEXT NOT NULL,initial_cents INTEGER NOT NULL,active_version TEXT NOT NULL,state TEXT NOT NULL,rule_hash TEXT NOT NULL,created TEXT NOT NULL,UNIQUE(symbol,currency))')
    c.execute('CREATE TABLE IF NOT EXISTS evolution_versions(id TEXT PRIMARY KEY,profile_id TEXT NOT NULL REFERENCES evolution_profiles(id),parent_id TEXT REFERENCES evolution_versions(id),created TEXT NOT NULL,parameters TEXT NOT NULL,evaluation_id TEXT UNIQUE,rule_hash TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS evolution_proposals(id TEXT PRIMARY KEY,profile_id TEXT NOT NULL REFERENCES evolution_profiles(id),base_version TEXT NOT NULL REFERENCES evolution_versions(id),created TEXT NOT NULL,payload TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS evolution_evaluations(id TEXT PRIMARY KEY,profile_id TEXT NOT NULL REFERENCES evolution_profiles(id),proposal_id TEXT UNIQUE NOT NULL REFERENCES evolution_proposals(id),test_start TEXT,test_end TEXT,created TEXT NOT NULL,payload TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS evolution_events(id TEXT PRIMARY KEY,profile_id TEXT NOT NULL REFERENCES evolution_profiles(id),created TEXT NOT NULL,kind TEXT NOT NULL,details TEXT NOT NULL)')
    for table in ('evolution_versions','evolution_proposals','evolution_evaluations','evolution_events'):
        for op in ('UPDATE','DELETE'):
            c.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_immutable_{op.lower()} BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT,'Research registry append-only'); END")
    c.execute('INSERT OR IGNORE INTO schema_version VALUES(14)')

    c.execute('CREATE TABLE IF NOT EXISTS portfolio_replays(id TEXT PRIMARY KEY,account_id TEXT UNIQUE NOT NULL REFERENCES mc_accounts(id),created TEXT NOT NULL,meta TEXT NOT NULL,bars TEXT NOT NULL,state TEXT NOT NULL)')
    c.execute('INSERT OR IGNORE INTO schema_version VALUES(15)')

    c.execute('CREATE TABLE IF NOT EXISTS research_schedules(id TEXT PRIMARY KEY,symbol TEXT NOT NULL,interval TEXT NOT NULL,entitlement TEXT NOT NULL,meta TEXT NOT NULL,state TEXT NOT NULL,next_due REAL NOT NULL,lease REAL,token TEXT,created TEXT NOT NULL,UNIQUE(symbol,interval,entitlement))')
    c.execute('CREATE TABLE IF NOT EXISTS scheduled_batches(schedule_id TEXT NOT NULL REFERENCES research_schedules(id),asof TEXT NOT NULL,batch_id TEXT UNIQUE NOT NULL REFERENCES research_agent_batches(id),created TEXT NOT NULL,PRIMARY KEY(schedule_id,asof))')
    c.execute('CREATE TABLE IF NOT EXISTS research_schedule_events(id TEXT PRIMARY KEY,schedule_id TEXT NOT NULL REFERENCES research_schedules(id),created TEXT NOT NULL,state TEXT NOT NULL,error TEXT)')
    c.execute('INSERT OR IGNORE INTO schema_version VALUES(16)')

    c.execute('CREATE TABLE IF NOT EXISTS global_exposure_policy(id TEXT PRIMARY KEY,payload TEXT NOT NULL)')
    c.execute('INSERT OR IGNORE INTO schema_version VALUES(17)')

    c.execute('CREATE TABLE IF NOT EXISTS forward_paper(id TEXT PRIMARY KEY,account_id TEXT UNIQUE NOT NULL REFERENCES mc_accounts(id),created TEXT NOT NULL,meta TEXT NOT NULL,state TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS forward_observations(run_id TEXT NOT NULL REFERENCES forward_paper(id),asof TEXT NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(run_id,asof))')
    c.execute('INSERT OR IGNORE INTO schema_version VALUES(18)')

    c.execute('CREATE TABLE IF NOT EXISTS watchlists(id TEXT PRIMARY KEY,updated TEXT NOT NULL,payload TEXT NOT NULL)')
    c.execute('INSERT OR IGNORE INTO schema_version VALUES(19)')

    c.execute('CREATE TABLE IF NOT EXISTS financial_feed_snapshots(id TEXT PRIMARY KEY,symbol TEXT NOT NULL,kind TEXT NOT NULL,received TEXT NOT NULL,payload TEXT NOT NULL)')
    c.execute('INSERT OR IGNORE INTO schema_version VALUES(20)')

    c.execute('CREATE TABLE IF NOT EXISTS online_learning(id TEXT PRIMARY KEY,profile_id TEXT UNIQUE NOT NULL REFERENCES evolution_profiles(id),run_id TEXT NOT NULL REFERENCES forward_paper(id),created TEXT NOT NULL,meta TEXT NOT NULL,state TEXT NOT NULL,lease REAL,token TEXT)')
    c.execute('INSERT OR IGNORE INTO schema_version VALUES(21)')
