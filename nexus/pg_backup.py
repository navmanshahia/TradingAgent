"""Private, bounded application-data backup/restore for PostgreSQL.

Not pg_dump, PITR, encryption or server-level disaster recovery. Uses the same
schema transaction fence as the application. Never overwrites a populated schema.
"""
import argparse,hashlib,json,os
from pathlib import Path
from .store import Store,now
from .db_migrate import TABLES,RESET,restore_rows
from .postgres import ORDERED

MAX_BYTES=100*1024*1024
def encode(v):return json.dumps(v,sort_keys=True,allow_nan=False,separators=(',',':')).encode()
def sha(v):return hashlib.sha256(encode(v)).hexdigest()
def snapshot(store,path):
    if store.backend!='postgresql':raise ValueError('PostgreSQL store required')
    with store.tx() as c:
        rows={name:[] if name in RESET else [dict(r) for r in c.execute('SELECT * FROM '+name+(' ORDER BY rowid' if name in ORDERED else ''))] for name in TABLES}
    payload={'format':'quant-nexus-postgres-app-v1','created':now(),'source_schema':store.schema,'tables':rows,'sessions_reset':sorted(RESET)}
    envelope={'payload':payload,'sha256':sha(payload)}
    raw=encode(envelope)
    if len(raw)>MAX_BYTES:raise ValueError('Backup exceeds local 100 MiB limit; use database-native backup')
    dst=Path(path).resolve()
    fd=os.open(dst,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    try:
        with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
    except BaseException:
        dst.unlink(missing_ok=True);raise
    return {'status':'snapshot written','path':str(dst),'sha256':envelope['sha256'],'table_count':len(rows),'bytes':len(raw),'sessions_reset':sorted(RESET)}
def restore(path,dsn,schema):
    if not dsn:raise ValueError('Explicit PostgreSQL DSN required')
    with Path(path).open('rb') as f:raw=f.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:raise ValueError('Backup exceeds local size limit')
    envelope=json.loads(raw)
    if not isinstance(envelope,dict) or set(envelope)!={'payload','sha256'} or sha(envelope['payload'])!=envelope['sha256']:raise ValueError('Backup checksum mismatch')
    payload=envelope['payload']
    if payload.get('format')!='quant-nexus-postgres-app-v1' or set(payload.get('tables',{}))!=set(TABLES):raise ValueError('Incompatible backup format or tables')
    if schema==payload.get('source_schema'):raise ValueError('Restore to a different fresh schema')
    target=Store(dsn=dsn,schema=schema)
    with target.tx() as c:versions=[dict(r) for r in c.execute('SELECT * FROM schema_version ORDER BY version')]
    if sorted(payload['tables']['schema_version'],key=lambda x:x['version'])!=versions:raise ValueError('Backup schema version differs; use matching application version')
    result=restore_rows(target,payload['tables'])
    return result|{'backup_sha256':envelope['sha256'],'scope':'application data only; no automatic cutover'}
def main():
    p=argparse.ArgumentParser(description='Private PostgreSQL app-data snapshot and restore')
    p.add_argument('action',choices=['snapshot','restore']);p.add_argument('path');p.add_argument('--schema',required=True);a=p.parse_args()
    dsn=os.getenv('NEXUS_POSTGRES_DSN')
    if not dsn:p.error('Set NEXUS_POSTGRES_DSN locally')
    if a.action=='snapshot':r=snapshot(Store(dsn=dsn,schema=a.schema),a.path)
    else:r=restore(a.path,dsn,a.schema)
    print(json.dumps(r,indent=2))
if __name__=='__main__':main()
