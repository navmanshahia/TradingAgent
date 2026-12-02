"""Local background process. Shares the database with the API, no model calls.
Run: python -m nexus.worker --interval 0.5
Use exactly one worker process per database; API step controls are also serialized.
"""
import argparse,time,logging
from .autonomy import Autonomous
from .store import Store,now
from .historical_paper import HistoricalPaper
from .portfolio_replay import PortfolioReplay

def main():
    p=argparse.ArgumentParser(description='QUANT NEXUS synthetic worker'); p.add_argument('--interval',type=float,default=1); p.add_argument('--db'); p.add_argument('--once',action='store_true'); p.add_argument('--historical-run',help='Advance only the selected isolated historical paper run'); p.add_argument('--portfolio-run',help='Advance a selected synchronized managed portfolio replay'); a=p.parse_args()
    if a.portfolio_run and a.historical_run:p.error('Choose one replay mode')
    if not .05<=a.interval<=60: p.error('interval must be between .05 and 60 seconds')
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s'); store=Store(a.db); auto=Autonomous(store)
    while True:
        try:
            with store.tx() as c:
                c.execute("INSERT INTO settings VALUES('worker_heartbeat',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(now(),))
                r=c.execute("SELECT id FROM auto_runs WHERE state='running' ORDER BY created LIMIT 1").fetchone()
            if a.portfolio_run:
                replay=PortfolioReplay(store);state=replay.status(a.portfolio_run)
                if state['state']!='running':return
                replay.step(a.portfolio_run,state['cursor'])
            elif a.historical_run: HistoricalPaper(store).step(a.historical_run)
            elif r: auto.step(r[0])
        except Exception:
            logging.exception('Worker step failed; pausing affected experiment')
            if a.portfolio_run:
                try:PortfolioReplay(store).control(a.portfolio_run,'pause')
                except Exception:logging.exception('Portfolio replay pause failed')
                return
            if a.historical_run:
                try: HistoricalPaper(store).control(a.historical_run,'pause')
                except Exception: logging.exception('Historical pause failed; worker stopping')
                return
            with store.tx() as c:
                if not a.historical_run: c.execute("UPDATE auto_runs SET state='paused',pending=NULL,updated=? WHERE state='running'",(now(),))
                store.event(c,'worker_failure',{'reason':'step failed; runs paused'})
        if a.once or (a.historical_run and HistoricalPaper(store).status(a.historical_run)['state']!='running') or (a.portfolio_run and PortfolioReplay(store).status(a.portfolio_run)['state']!='running'): return
        time.sleep(a.interval)
if __name__=='__main__': main()
