"""Consistent SQLite snapshot; no overwrite, no remote destination."""
import argparse,sqlite3,os
from pathlib import Path

def backup(source,destination):
    src=Path(source).resolve(); dst=Path(destination).resolve()
    if not src.is_file() or src==dst or dst.exists(): raise ValueError('Existing source and new destination required')
    fd=os.open(dst,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600); os.close(fd)
    try:
        with sqlite3.connect(src.as_uri()+'?mode=ro',uri=True) as original,sqlite3.connect(dst) as copy:
            original.backup(copy)
            if copy.execute('PRAGMA integrity_check').fetchone()[0]!='ok': raise ValueError('Backup integrity check failed')
    except Exception:
        dst.unlink(missing_ok=True); raise
    return dst

def main():
    p=argparse.ArgumentParser(); p.add_argument('destination'); p.add_argument('--db',default=os.getenv('NEXUS_DB','nexus.sqlite3')); a=p.parse_args(); print(backup(a.db,a.destination))
if __name__=='__main__': main()
