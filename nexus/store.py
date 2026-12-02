import os, sqlite3, json
from contextlib import contextmanager
from datetime import datetime,timezone
from .migrations import migrate
DEPARTMENTS=['Scalping','Day Trading','Swing Trading','Momentum Trading','Hidden Gem Investing']
def now(): return datetime.now(timezone.utc).isoformat()
class Store:
    def __init__(self,path=None,*,dsn=None,schema=None):
        self.dsn=dsn or (os.getenv('NEXUS_POSTGRES_DSN') if path is None else None)
        self.schema=schema or os.getenv('NEXUS_POSTGRES_SCHEMA','quant_nexus')
        self.path=None if self.dsn else path or os.environ.get('NEXUS_DB','nexus.sqlite3')
        self.backend='postgresql' if self.dsn else 'sqlite'
        self.init()
    @contextmanager
    def tx(self,*,initialize=False):
        if self.dsn:
            from .postgres import transaction
            with transaction(self.dsn,self.schema,initialize=initialize) as c:yield c
            return
        c=sqlite3.connect(self.path,timeout=15); c.row_factory=sqlite3.Row; c.execute('PRAGMA foreign_keys=ON'); c.execute('BEGIN IMMEDIATE')
        try: yield c; c.commit()
        except: c.rollback(); raise
        finally: c.close()
    def init(self):
        with self.tx(initialize=True) as c:
            c.execute('CREATE TABLE IF NOT EXISTS portfolios(name TEXT PRIMARY KEY, cash INTEGER NOT NULL, initial INTEGER NOT NULL, currency TEXT NOT NULL)')
            c.execute('CREATE TABLE IF NOT EXISTS positions(id TEXT PRIMARY KEY, department TEXT REFERENCES portfolios(name), symbol TEXT, qty INTEGER, entry INTEGER, stop INTEGER, target INTEGER, opened TEXT, fee INTEGER, strategy TEXT)')
            c.execute('CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY, department TEXT, symbol TEXT, side TEXT, qty INTEGER, price INTEGER, fee INTEGER, pnl INTEGER, timestamp TEXT, reason TEXT, position_id TEXT)')
            c.execute('CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, timestamp TEXT, kind TEXT, payload TEXT)')
            c.execute('CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT)')
            for d in DEPARTMENTS: c.execute('INSERT OR IGNORE INTO portfolios VALUES(?,?,?,?)',(d,1000000,1000000,'USD'))
            c.execute("INSERT OR IGNORE INTO settings VALUES('halt','false')"); migrate(c)
    def event(self,c,kind,payload): c.execute('INSERT INTO events(timestamp,kind,payload) VALUES(?,?,?)',(now(),kind,json.dumps(payload,allow_nan=False)))
    def rows(self,table):
        assert table in ['portfolios','positions','orders','events','settings','marks','managed','market_bars','alerts','agent_runs','experiments','predictions','outcomes','schema_version']
        with self.tx() as c: return [dict(r) for r in c.execute(f'SELECT * FROM {table}')]
