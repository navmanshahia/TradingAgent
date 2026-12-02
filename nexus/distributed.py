"""Redis wake hints for independent durable research workers.
SQL job leases are authoritative. Lost/duplicate hints never create jobs.
"""
import argparse,json,os,re,time
from .store import Store
from .agent_queue import AgentQueue
from .providers import ProviderUnavailable

def active_batches(store):
    with store.tx() as c:
        return [r[0] for r in c.execute("SELECT b.id FROM research_agent_batches b WHERE EXISTS(SELECT 1 FROM research_agent_jobs j WHERE j.batch_id=b.id AND j.state IN ('queued','running')) AND NOT EXISTS(SELECT 1 FROM research_agent_jobs j WHERE j.batch_id=b.id AND j.state='dead') ORDER BY b.created LIMIT 100")]

class WakeQueue:
    def __init__(self,client,namespace):
        if not re.fullmatch(r'[A-Za-z0-9_.-]{1,80}',namespace):raise ValueError('Invalid Redis namespace')
        self.client=client;self.key='nexus:research:'+namespace+':wake'
    @classmethod
    def configured(cls):
        url=os.getenv('NEXUS_REDIS_URL','')
        if not url.startswith(('redis://','rediss://')):raise ProviderUnavailable('Configure NEXUS_REDIS_URL locally')
        try:
            import redis
            c=redis.Redis.from_url(url,decode_responses=True,socket_connect_timeout=3,socket_timeout=4)
            return cls(c,os.getenv('NEXUS_REDIS_NAMESPACE','local'))
        except ImportError:raise ProviderUnavailable('Install requirements-orchestration.txt') from None
        except (ValueError,TypeError):raise ProviderUnavailable('Invalid Redis configuration') from None
    def notify(self,bid):
        if not re.fullmatch(r'[a-f0-9]{32}',bid):raise ValueError('Invalid batch ID')
        try:
            with self.client.pipeline(transaction=True) as p:p.lpush(self.key,bid);p.ltrim(self.key,0,4999);p.execute()
        except Exception:raise ProviderUnavailable('Redis wake unavailable; SQL batch remains durable') from None
    def take(self,timeout=1):
        try:
            item=self.client.blpop(self.key,timeout=timeout)
            return item[1] if item else None
        except Exception:return None

class DistributedResearch:
    def __init__(self,store,wake):self.s=store;self.q=AgentQueue(store);self.wake=wake
    def dispatch(self,bid):
        r=self.q.status(bid)
        if r['state']!='running':return {'id':bid,'state':r['state'],'hint_sent':False,'authorization':False}
        self.wake.notify(bid)
        return {'id':bid,'state':'running','hint_sent':True,'authorization':False}
    def once(self,timeout=1):
        hint=self.wake.take(timeout)
        active=active_batches(self.s)
        ids=([hint] if hint in active else [])+[bid for bid in active if bid!=hint]
        for bid in ids:
            if self.q.work(bid):
                if bid in active_batches(self.s):
                    try:self.wake.notify(bid)
                    except ProviderUnavailable:pass
                return bid
        return None

def main():
    p=argparse.ArgumentParser(description='Redis-woken research worker');p.add_argument('--db');p.add_argument('--max-jobs',type=int,default=0);p.add_argument('--idle-exit',type=int,default=0);a=p.parse_args()
    if not 0<=a.max_jobs<=100000 or not 0<=a.idle_exit<=100:p.error('Invalid worker limits')
    worker=DistributedResearch(Store(a.db),WakeQueue.configured());count=idle=0
    while not a.max_jobs or count<a.max_jobs:
        bid=worker.once()
        if bid:count+=1;idle=0
        else:
            idle+=1
            if a.idle_exit and idle>=a.idle_exit:break
            time.sleep(.2)
    print(json.dumps({'jobs_processed':count,'authorization':False}))
if __name__=='__main__':main()
