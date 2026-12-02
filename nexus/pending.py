"""Paper-only capped market/limit entry lifecycle. All writes share the existing ledger.
Opening-only fills; prior bar volume determines a conservative liquidity proxy.
A partial fill cancels the remaining quantity (IOC at first executable opening).
No network, no production order transport, no claim of realistic execution quality.
"""
import hashlib, json, re
from datetime import datetime, timezone
from contextlib import nullcontext
from .engine import Engine, Rejected, cents, equity_snapshot
from .store import now


def utc(ts):
    try:
        t=datetime.fromisoformat(ts.replace('Z','+00:00'))
        if t.tzinfo is None: raise ValueError()
        return t.astimezone(timezone.utc).isoformat()
    except (ValueError,AttributeError,TypeError,OverflowError): raise Rejected('Timezone-aware timestamp required') from None

class PendingBroker:
    environment='LOCAL SYNTHETIC PAPER'
    def __init__(self,store): self.s=store; self.engine=Engine(store)
    def _get(self,c,id):
        r=c.execute('SELECT * FROM pending_orders WHERE id=?',(id,)).fetchone()
        if not r: raise Rejected('Unknown pending order')
        return dict(r)
    def submit(self,department,symbol,kind,quantity,cap,stop,target,expires,order_id,*,conn=None):
        from .stream import check_symbol
        check_symbol(symbol)
        if kind not in ('market','limit') or type(quantity) is not int or not 1<=quantity<=100000 or not re.fullmatch(r'[A-Za-z0-9_.-]{8,100}',order_id): raise Rejected('Invalid paper order')
        cap,stop,target=map(cents,(cap,stop,target)); expires=utc(expires)
        intent=json.dumps([department,symbol,kind,quantity,cap,stop,target,expires],separators=(',',':'))
        with (nullcontext(conn) if conn is not None else self.s.tx()) as c:
            old=c.execute('SELECT * FROM pending_orders WHERE id=?',(order_id,)).fetchone()
            if old:
                if old['intent']!=intent: raise Rejected('Pending idempotency key conflict')
                return dict(old)
            if c.execute('SELECT 1 FROM auto_runs WHERE symbol=?',(symbol,)).fetchone(): raise Rejected('Worker-owned symbol')
            mark=c.execute('SELECT * FROM marks WHERE symbol=?',(symbol,)).fetchone()
            if not mark or mark['source']!='SYNTHETIC TAPE': raise Rejected('A committed synthetic mark is required')
            if expires<=mark['asof']: raise Rejected('Expiry must follow the committed mark')
            if not all(v['fully_marked'] for v in equity_snapshot(c).values()): raise Rejected('Unmarked exposure blocks pending orders')
            self.engine.check_buy(c,department,symbol,cap,stop,target,quantity)
            c.execute('INSERT INTO pending_orders(id,department,symbol,kind,qty,cap,stop,target,submitted,expires,state,reserved,reserved_risk,intent) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(order_id,department,symbol,kind,quantity,cap,stop,target,mark['asof'],expires,'open',quantity*cap+100,quantity*(cap-stop)+200,intent))
            self.s.event(c,'paper_order_submitted',{'id':order_id,'source':self.environment}); return self._get(c,order_id)
    def _close(self,c,id,state,reason,filled=0,fill_id=None):
        c.execute('UPDATE pending_orders SET state=?,reserved=0,reserved_risk=0,reason=?,filled_qty=?,fill_id=? WHERE id=?',(state,reason,filled,fill_id,id))
        self.s.event(c,'paper_order_transition',{'id':id,'state':state,'reason':reason,'filled_qty':filled})
        return self._get(c,id)
    def cancel(self,id,*,conn=None):
        with (nullcontext(conn) if conn is not None else self.s.tx()) as c:
            r=self._get(c,id)
            if r['state']=='cancelled': return r
            if r['state']!='open': raise Rejected('Only open orders can be cancelled')
            return self._close(c,id,'cancelled','user cancellation')
    def replace(self,id,new_id,**changes):
        with self.s.tx() as c:
            r=self._get(c,id)
            if id==new_id or r['state']!='open': raise Rejected('Replacement needs an open order and a new ID')
            if c.execute('SELECT 1 FROM pending_orders WHERE id=?',(new_id,)).fetchone(): raise Rejected('Replacement ID already used')
            self.cancel(id,conn=c)
            values=dict(department=r['department'],symbol=r['symbol'],kind=r['kind'],quantity=r['qty'],cap=r['cap']/100,stop=r['stop']/100,target=r['target']/100,expires=r['expires'])
            if set(changes)-{'kind','quantity','cap','stop','target','expires'}: raise Rejected('Invalid replacement fields')
            return self.submit(**(values|changes),order_id=new_id,conn=c)
    def status(self):
        with self.s.tx() as c:
            return {'environment':self.environment,'orders':[dict(x) for x in c.execute('SELECT * FROM pending_orders ORDER BY rowid DESC')], 'reservations':[dict(x) for x in c.execute("SELECT department,SUM(reserved) AS cents,SUM(reserved_risk) AS risk_cents FROM pending_orders WHERE state='open' GROUP BY department")]}
    def on_open(self,c,symbol,b):
        """Called before committing current mark; no current high/low/close/volume used."""
        rows=list(c.execute("SELECT * FROM pending_orders WHERE symbol=? AND state='open' ORDER BY rowid",(symbol,)))
        results=[]
        for r in rows:
            if b.time<=r['submitted']: continue
            if b.time>=r['expires']:
                results.append(self._close(c,r['id'],'expired','simulation timestamp reached expiry')); continue
            fill=round(cents(b.open)*1.0005)
            if fill>r['cap']:
                if r['kind']=='market': results.append(self._close(c,r['id'],'rejected','opening price exceeds market protection cap'))
                continue
            prior=c.execute('SELECT payload FROM market_bars WHERE symbol=? AND asof<? ORDER BY asof DESC LIMIT 1',(symbol,b.time)).fetchone()
            available=int(json.loads(prior[0])['volume'])//100 if prior else 0
            qty=min(r['qty'],available)
            if qty<1:
                if r['kind']=='market': results.append(self._close(c,r['id'],'rejected','no prior volume capacity'))
                continue
            c.execute('SAVEPOINT pending_fill')
            try:
                # Release own reservation within same atomic transaction, then recheck actual fill.
                c.execute("UPDATE pending_orders SET state='executing',reserved=0,reserved_risk=0 WHERE id=?",(r['id'],))
                if not all(v['fully_marked'] for v in equity_snapshot(c).values()): raise Rejected('Unmarked exposure')
                fid='pending-fill-'+hashlib.sha256(r['id'].encode()).hexdigest()
                # Refuse externally preempted internal fill IDs.
                if c.execute('SELECT 1 FROM orders WHERE id=?',(fid,)).fetchone(): raise Rejected('Internal fill ID already used')
                out=self.engine.buy(r['department'],symbol,fill/100,r['stop']/100,r['target']/100,fid,'synthetic pending '+r['kind'],conn=c,managed={'asof':r['submitted'],'trail_bps':0,'max_bars':30},quantity=qty)
                results.append(self._close(c,r['id'],'filled' if qty==r['qty'] else 'partial_cancelled','opening fill' if qty==r['qty'] else 'opening partial fill; remainder cancelled',qty,out['id']))
                c.execute('RELEASE pending_fill')
            except Rejected as e:
                c.execute('ROLLBACK TO pending_fill'); c.execute('RELEASE pending_fill')
                results.append(self._close(c,r['id'],'rejected',str(e)))
        return results
