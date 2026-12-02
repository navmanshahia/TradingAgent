"""Explicit local process for saved-watch forward paper runs; no network calls."""
import argparse,json,time,os
from .store import Store
from .forward_paper import ForwardPaper
from .engine import Rejected

def main():
    p=argparse.ArgumentParser();p.add_argument('--db');p.add_argument('--once',action='store_true');p.add_argument('--seconds',type=int,default=5);a=p.parse_args()
    if not 1<=a.seconds<=60:p.error('Seconds must be 1–60')
    if os.getenv('NEXUS_ENABLE_FORWARD_PAPER')!='1':p.error('Explicit forward paper opt-in required')
    s=Store(a.db);f=ForwardPaper(s)
    while True:
        with s.tx() as c:ids=[r[0] for r in c.execute('SELECT id FROM forward_paper')]
        for rid in ids:
            try:out=f.tick(rid);print(json.dumps({'id':rid,**out}),flush=True)
            except (ValueError,KeyError,TypeError,OverflowError):
                # Fail closed and clear pending decision after unexpected data rejection.
                with s.tx() as c:
                    m,state=f._get(c,rid)
                    if state['state']=='active':
                        state.update(state='blocked',reason='Forward snapshot validation failed',proposal=None);f._save(c,rid,state)
                print(json.dumps({'id':rid,'state':'blocked','authorization':False}),flush=True)
        if a.once:return
        time.sleep(a.seconds)
if __name__=='__main__':main()
