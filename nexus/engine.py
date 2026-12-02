"""Local simulation only. One serialized transaction for every fill/risk decision."""
import math, uuid, json, re
from datetime import datetime,timezone
from decimal import Decimal, ROUND_HALF_UP
from contextlib import nullcontext
from zoneinfo import ZoneInfo
from .store import now
class Rejected(ValueError): pass

def cents(x):
    if not math.isfinite(x) or not .01<=x<=10_000_000: raise Rejected('Invalid price')
    return int((Decimal(str(x))*100).quantize(Decimal('1'),rounding=ROUND_HALF_UP))

def size_order(cash,equity,entry,stop,fee=100):
    if not 0<stop<entry: return 0
    return max(0,min((cash-fee)//entry,equity//10//entry,(equity//200-2*fee)//(entry-stop)))

def exchange_day(ts=None):
    return datetime.fromisoformat(ts or now()).astimezone(ZoneInfo('America/New_York')).date().isoformat()

def equity_snapshot(c):
    marks={r['symbol']:r for r in c.execute('SELECT * FROM marks')}
    managed={r['position_id'] for r in c.execute('SELECT * FROM managed')}
    out={}
    for p in c.execute('SELECT * FROM portfolios'):
        pos=list(c.execute('SELECT * FROM positions WHERE department=?',(p['name'],)))
        known=all(x['id'] in managed and x['symbol'] in marks for x in pos)
        eq=p['cash']+sum(x['qty']*(marks[x['symbol']]['price'] if x['id'] in managed and x['symbol'] in marks else x['entry']) for x in pos)
        out[p['name']]={'equity':eq,'fully_marked':known,'cash':p['cash'],'currency':p['currency']}
    return out

def record_equity(c,day):
    snap=equity_snapshot(c)
    for name,v in list(snap.items())+[('__GLOBAL__',{'equity':sum(v['equity'] for v in snap.values()),'fully_marked':all(v['fully_marked'] for v in snap.values())})]:
        if not v['fully_marked']: continue
        eq=v['equity']; c.execute('INSERT OR IGNORE INTO day_equity VALUES(?,?,?)',(name,day,eq))
        c.execute('INSERT INTO equity_peaks VALUES(?,?) ON CONFLICT(department) DO UPDATE SET peak=MAX(peak,excluded.peak)',(name,eq))
    return snap

class Engine:
    def __init__(self,store): self.s=store
    def halt(self,enabled=True):
        with self.s.tx() as c:
            c.execute("UPDATE settings SET value=? WHERE key='halt'",('true' if enabled else 'false',)); self.s.event(c,'halt',{'enabled':enabled})
            if enabled: c.execute("UPDATE pending_orders SET state='cancelled',reserved=0,reserved_risk=0,reason='emergency halt' WHERE state='open'")
    def _prior(self,c,order_id,payload):
        old=c.execute('SELECT * FROM orders WHERE id=?',(order_id,)).fetchone()
        if old:
            saved=c.execute('SELECT payload FROM order_intents WHERE id=?',(order_id,)).fetchone()
            if not saved or json.loads(saved[0])!=payload: raise Rejected('Idempotency key conflict or legacy order')
            return dict(old)
    def check_buy(self,c,department,symbol,e,s,t,quantity=None,*,continuation_id=None):
        fee=100
        if c.execute("SELECT value FROM settings WHERE key='halt'").fetchone()[0]=='true': raise Rejected('Emergency halt active')
        p=c.execute('SELECT * FROM portfolios WHERE name=?',(department,)).fetchone()
        if not p: raise Rejected('Unknown portfolio')
        if p['currency']!='USD': raise Rejected('Only USD ledger supported')
        if not 0<s<e<t or t-e<2*(e-s): raise Rejected('Invalid bracket or reward/risk below 2')
        positions=c.execute('SELECT * FROM positions').fetchall(); day=exchange_day(); snapshot=record_equity(c,day); equity=snapshot[department]['equity']
        if equity<=0: raise Rejected('No equity')
        own=[]
        if continuation_id is not None:
            group=c.execute("SELECT * FROM pending_orders WHERE id=? AND state='executing' AND kind='limit_gtc'",(continuation_id,)).fetchone()
            if not group or group['department']!=department or group['symbol']!=symbol: raise Rejected('Invalid pending continuation')
            ids={r[0] for r in c.execute('SELECT position_id FROM pending_fills WHERE pending_id=?',(continuation_id,))}
            own=[x for x in positions if x['id'] in ids]
        if any(x['symbol']==symbol and x not in own for x in positions): raise Rejected('Duplicate symbol exposure across departments')
        # Use fully marked equity for daily and drawdown checks; also retain realized limits.
        total_eq=sum(v['equity'] for v in snapshot.values())
        for key,eq in [(department,equity),('__GLOBAL__',total_eq)]:
            base=c.execute('SELECT equity FROM day_equity WHERE department=? AND day=?',(key,day)).fetchone(); peak=c.execute('SELECT peak FROM equity_peaks WHERE department=?',(key,)).fetchone()
            if base and eq<=base[0]*.98: raise Rejected('Marked daily loss limit')
            if peak and eq<=peak[0]*.90: raise Rejected('Maximum drawdown limit')
        sells=[x for x in c.execute("SELECT * FROM orders WHERE side='SELL'") if exchange_day(x['timestamp'])==day]
        if sum(x['pnl'] for x in sells if x['department']==department)<=-p['initial']*.02: raise Rejected('Daily realized loss limit reached')
        if sum(x['pnl'] for x in sells)<=-sum(x[0] for x in c.execute('SELECT initial FROM portfolios'))*.02: raise Rejected('Global realized daily loss limit')
        pending=list(c.execute("SELECT * FROM pending_orders WHERE state='open'"))
        if any(x['symbol']==symbol for x in pending): raise Rejected('Symbol has a reserved pending order')
        cash=p['cash']-sum(x['reserved'] for x in pending if x['department']==department)
        qty=size_order(cash,equity,e,s,fee)
        if quantity is not None:
            if type(quantity) is not int or not 1<=quantity<=qty: raise Rejected('Requested quantity exceeds risk or buying power')
            qty=quantity
        if qty<1: raise Rejected('Insufficient buying power or risk budget')
        if own:
            if sum(x['entry']*x['qty'] for x in own)+e*qty>equity//10: raise Rejected('Aggregate pending exposure limit')
            if sum(max(0,x['entry']-x['stop'])*x['qty']+200 for x in own)+(e-s)*qty+200>equity//200: raise Rejected('Aggregate pending risk limit')
        openrisk=sum(max(0,x['entry']-x['stop'])*x['qty']+200 for x in positions)
        if openrisk+sum(x['reserved_risk'] for x in pending)+(e-s)*qty+200>total_eq*.03: raise Rejected('Global open risk limit')
        from .global_exposure import gate
        gate(c,'legacy',symbol,'USD',None,e*qty,(e-s)*qty+200)
        return qty
    def buy(self,department,symbol,entry,stop,target,order_id,strategy='manual simulation',*,conn=None,managed=None,run_id=None,quantity=None,continuation_id=None):
        e,s,t=map(cents,(entry,stop,target)); fee=100
        if not re.fullmatch(r'[A-Z0-9.\-]{1,15}',symbol): raise Rejected('Invalid symbol')
        intent=['BUY',department,symbol,e,s,t,strategy,managed]
        if quantity is not None: intent += [{'quantity':quantity}]
        if continuation_id is not None: intent += [{'continuation_id':continuation_id}]
        with (nullcontext(conn) if conn is not None else self.s.tx()) as c:
            owner=c.execute('SELECT id FROM auto_runs WHERE symbol=?',(symbol,)).fetchone()
            if owner and owner[0]!=run_id: raise Rejected('Autonomous symbol is worker-owned')
            old=self._prior(c,order_id,intent)
            if old: return old
            qty=self.check_buy(c,department,symbol,e,s,t,quantity=quantity,continuation_id=continuation_id)
            pid=uuid.uuid4().hex; ts=now(); c.execute('UPDATE portfolios SET cash=cash-? WHERE name=?',(e*qty+fee,department)); c.execute('INSERT INTO positions VALUES(?,?,?,?,?,?,?,?,?,?)',(pid,department,symbol,qty,e,s,t,ts,fee,strategy)); c.execute('INSERT INTO orders VALUES(?,?,?,?,?,?,?,?,?,?,?)',(order_id,department,symbol,'BUY',qty,e,fee,0,ts,'local simulated fill',pid)); c.execute('INSERT INTO order_intents VALUES(?,?)',(order_id,json.dumps(intent)))
            if managed: c.execute('INSERT INTO managed(position_id,opened_bar,trail_bps,high_water,max_bars) VALUES(?,?,?,?,?)',(pid,managed['asof'],managed['trail_bps'],e,managed['max_bars']))
            self.s.event(c,'buy',{'id':order_id,'position':pid,'quantity':qty,'managed':bool(managed)}); return dict(c.execute('SELECT * FROM orders WHERE id=?',(order_id,)).fetchone())
    def sell(self,pid,price,order_id,reason='manual simulated exit',*,conn=None):
        e=cents(price); fee=100; intent=['SELL',pid,e,reason]
        with (nullcontext(conn) if conn is not None else self.s.tx()) as c:
            old=self._prior(c,order_id,intent)
            if old: return old
            p=c.execute('SELECT * FROM positions WHERE id=?',(pid,)).fetchone()
            if not p: raise Rejected('Position not found')
            if conn is None and c.execute('SELECT 1 FROM auto_runs WHERE symbol=?',(p['symbol'],)).fetchone(): raise Rejected('Use autonomous run cancellation for a simulated liquidation')
            pnl=(e-p['entry'])*p['qty']-fee-p['fee']; c.execute('UPDATE portfolios SET cash=cash+? WHERE name=?',(e*p['qty']-fee,p['department'])); c.execute('DELETE FROM positions WHERE id=?',(pid,)); c.execute("UPDATE pending_orders SET state='partial_cancelled',reserved=0,reserved_risk=0,reason='filled lot exited; remainder cancelled' WHERE state='open' AND id IN (SELECT pending_id FROM pending_fills WHERE position_id=?)",(pid,)); c.execute('INSERT INTO orders VALUES(?,?,?,?,?,?,?,?,?,?,?)',(order_id,p['department'],p['symbol'],'SELL',p['qty'],e,fee,pnl,now(),reason,pid)); c.execute('INSERT INTO order_intents VALUES(?,?)',(order_id,json.dumps(intent))); self.s.event(c,'sell',{'position':pid,'pnl_cents':pnl}); return dict(c.execute('SELECT * FROM orders WHERE id=?',(order_id,)).fetchone())
