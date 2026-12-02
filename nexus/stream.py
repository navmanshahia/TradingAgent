"""Explicit user-driven synthetic tape, isolated from historical replay and manual fills.
No network broker or actual market data. Each bar, mark, exit and alert is atomic.
"""
import json, re, uuid
from contextlib import nullcontext
from dataclasses import asdict
from datetime import datetime,timezone
from .market import Bar,validate
from .engine import Engine,Rejected,cents,record_equity,exchange_day
from .store import now

def normalize(bar):
    validate([bar]); t=datetime.fromisoformat(bar.time.replace('Z','+00:00')).astimezone(timezone.utc)
    return Bar(t.isoformat(),bar.open,bar.high,bar.low,bar.close,bar.volume)

def check_symbol(symbol):
    if not re.fullmatch(r'DEMO[A-Z0-9.-]{0,11}',symbol): raise Rejected('Synthetic tape symbols must start with DEMO')

class Tape:
    def __init__(self,store): self.s=store; self.engine=Engine(store)
    def append(self,symbol,bar,*,conn=None,run_id=None):
        check_symbol(symbol); b=normalize(bar); o,h,l,close=map(cents,(b.open,b.high,b.low,b.close)); payload=json.dumps(asdict(b),sort_keys=True)
        with (nullcontext(conn) if conn is not None else self.s.tx()) as c:
            owner=c.execute('SELECT id FROM auto_runs WHERE symbol=?',(symbol,)).fetchone()
            if owner and owner[0]!=run_id: raise Rejected('Autonomous tape is worker-owned')
            old=c.execute('SELECT payload FROM market_bars WHERE symbol=? AND asof=?',(symbol,b.time)).fetchone()
            if old:
                if old[0]!=payload: raise Rejected('Bar already committed with different values')
                return {'duplicate':True,'exits':[],'alerts':[],'pending':[]}
            last=c.execute('SELECT * FROM marks WHERE symbol=?',(symbol,)).fetchone()
            if last and b.time<=last['asof']: raise Rejected('Out-of-order bar')
            from .pending import PendingBroker
            pending=[] if run_id else PendingBroker(self.s).on_open(c,symbol,b)
            c.execute('INSERT INTO market_bars VALUES(?,?,?)',(symbol,b.time,payload))
            c.execute('INSERT INTO marks VALUES(?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET price=excluded.price,asof=excluded.asof,source=excluded.source',(symbol,close,b.time,'SYNTHETIC TAPE'))
            exits=[]; alerts=[]
            for p in c.execute('SELECT p.*,m.opened_bar,m.trail_bps,m.high_water,m.max_bars,m.bars_seen FROM positions p JOIN managed m ON p.id=m.position_id WHERE p.symbol=?',(symbol,)).fetchall():
                if b.time<=p['opened_bar']: continue
                s,t=p['stop'],p['target']; why=None; fill=None
                if o<=s: why,fill='gap stop',o
                elif l<=s: why,fill='stop (stop-first)',s
                elif o>=t or h>=t: why,fill='target limit',t
                elif p['bars_seen']+1>=p['max_bars']: why,fill='time exit',close
                if why:
                    if why!='target limit': fill=max(1,round(fill*.9995))
                    exits.append(self.engine.sell(p['id'],fill/100,'auto-'+p['id'],why,conn=c))
                else:
                    # Trailing stop update becomes effective on the NEXT bar only.
                    high=max(h,p['high_water']); stop=max(s,high*(10000-p['trail_bps'])//10000) if p['trail_bps'] else s
                    c.execute('UPDATE positions SET stop=? WHERE id=?',(min(stop,t-1),p['id'])); c.execute('UPDATE managed SET high_water=?,bars_seen=bars_seen+1 WHERE position_id=?',(high,p['id']))
            for a in c.execute('SELECT * FROM alerts WHERE symbol=? AND triggered IS NULL',(symbol,)).fetchall():
                if (a['direction']=='above' and close>=a['threshold']) or (a['direction']=='below' and close<=a['threshold']):
                    c.execute('UPDATE alerts SET triggered=? WHERE id=?',(b.time,a['id'])); alerts.append(a['id']); self.s.event(c,'price_alert',{'id':a['id'],'symbol':symbol,'price':close,'source':'SYNTHETIC TAPE'})
            record_equity(c,exchange_day()); self.s.event(c,'bar',{'symbol':symbol,'asof':b.time,'source':'SYNTHETIC TAPE','exits':len(exits)})
            return {'duplicate':False,'exits':exits,'alerts':alerts,'pending':pending}
    def buy(self,department,symbol,stop,target,order_id,trail_bps=0,max_bars=30):
        check_symbol(symbol)
        if not 0<=trail_bps<=5000 or not 1<=max_bars<=10000: raise Rejected('Invalid exit parameters')
        with self.s.tx() as c:
            if c.execute('SELECT 1 FROM auto_runs WHERE symbol=?',(symbol,)).fetchone(): raise Rejected('Autonomous symbol is worker-owned')
            old=c.execute('SELECT payload FROM order_intents WHERE id=?',(order_id,)).fetchone()
            if old:
                intent=json.loads(old[0]); managed=intent[-1]
                if intent[:3]!=['BUY',department,symbol] or intent[4:6]!=[cents(stop),cents(target)] or not isinstance(managed,dict) or managed['trail_bps']!=trail_bps or managed['max_bars']!=max_bars: raise Rejected('Idempotency key conflict')
                return dict(c.execute('SELECT * FROM orders WHERE id=?',(order_id,)).fetchone())
            mark=c.execute('SELECT * FROM marks WHERE symbol=?',(symbol,)).fetchone()
            if not mark: raise Rejected('No synthetic tape mark')
            # Synthetic scenario only: fill at last known close plus 5 bps, not a real executable quote.
            entry=round(mark['price']*1.0005)/100
            return self.engine.buy(department,symbol,entry,stop,target,order_id,'synthetic managed',conn=c,managed={'asof':mark['asof'],'trail_bps':trail_bps,'max_bars':max_bars})
    def alert(self,symbol,threshold,direction):
        check_symbol(symbol)
        if direction not in ('above','below'): raise Rejected('Invalid direction')
        id=uuid.uuid4().hex
        with self.s.tx() as c: c.execute('INSERT INTO alerts VALUES(?,?,?,?,NULL)',(id,symbol,cents(threshold),direction))
        return id
