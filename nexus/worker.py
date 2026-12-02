"""Local background process. Shares the database with the API, no model calls.
Run: python -m nexus.worker --interval 0.5
Use exactly one worker process per database; API step controls are also serialized.
"""
import argparse,time,logging
from .autonomy import Autonomous
from .store import Store,now

def main():
    p=argparse.ArgumentParser(description='QUANT NEXUS synthetic worker'); p.add_argument('--interval',type=float,default=1); p.add_argument('--db'); p.add_argument('--once',action='store_true'); a=p.parse_args()
    if not .05<=a.interval<=60: p.error('interval must be between .05 and 60 seconds')
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s'); store=Store(a.db); auto=Autonomous(store)
    while True:
        try:
            with store.tx() as c:
                c.execute("INSERT INTO settings VALUES('worker_heartbeat',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(now(),))
                r=c.execute("SELECT id FROM auto_runs WHERE state='running' ORDER BY created LIMIT 1").fetchone()
            if r: auto.step(r[0])
        except Exception:
            logging.exception('Worker step failed; pausing synthetic entries')
            with store.tx() as c:
                c.execute("UPDATE auto_runs SET state='paused',pending=NULL,updated=? WHERE state='running'",(now(),))
                store.event(c,'worker_failure',{'reason':'step failed; runs paused'})
        if a.once: return
        time.sleep(a.interval)
if __name__=='__main__': main()
