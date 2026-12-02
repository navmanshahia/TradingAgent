"""Paper-only capped market/limit entry lifecycle. All writes share the existing ledger.
Opening-only fills; prior bar volume determines a conservative liquidity proxy.
Default partial fills cancel residual quantity; limit_gtc can retain residual across bars.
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
    def submit(self,department,symbol,kind,quantity,cap,stop,target,expires,order_id,*,conn=None,run_id=None):
        from .stream import check_symbol
        check_symbol(symbol)
        if kind not in ('market','limit','limit_gtc') or type(quantity) is not int or not 1<=quantity<=100000 or not re.fullmatch(r'[A-Za-z0-9_.-]{8,100}',order_id): raise Rejected('Invalid paper order')
        cap,stop,target=map(cents,(cap,stop,target)); expires=utc(expires)
        intent=json.dumps([department,symbol,kind,quantity,cap,stop,target,expires],separators=(',',':'))
        with (nullcontext(conn) if conn is not None else self.s.tx()) as c:
            old=c.execute('SELECT * FROM pending_orders WHERE id=?',(order_id,)).fetchone()
            if old:
                if old['intent']!=intent: raise Rejected('Pending idempotency key conflict')
                return dict(old)
            owner=c.execute('SELECT id FROM auto_runs WHERE symbol=?',(symbol,)).fetchone()
            if owner and owner[0]!=run_id: raise Rejected('Worker-owned symbol')
            if run_id and (not owner or owner[0]!=run_id):raise Rejected('Invalid internal run ownership')
            mark=c.execute('SELECT * FROM marks WHERE symbol=?',(symbol,)).fetchone()
            if not mark or mark['source']!='SYNTHETIC TAPE': raise Rejected('A committed synthetic mark is required')
            if expires<=mark['asof']: raise Rejected('Expiry must follow the committed mark')
            if not all(v['fully_marked'] for v in equity_snapshot(c).values()): raise Rejected('Unmarked exposure blocks pending orders')
            self.engine.check_buy(c,department,symbol,cap,stop,target,quantity)
            reserved=quantity*cap+100; risk=quantity*(cap-stop)+200
            if kind=='limit_gtc':
                reserved=quantity*(cap+100); risk=quantity*(cap-stop+200)
                if not self._can_reserve(c,department,symbol,quantity,cap,stop,reserved,risk): raise Rejected('Residual order exceeds conservative cash or risk reserve')
            c.execute('INSERT INTO pending_orders(id,department,symbol,kind,qty,cap,stop,target,submitted,expires,state,reserved,reserved_risk,intent) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(order_id,department,symbol,kind,quantity,cap,stop,target,mark['asof'],expires,'open',reserved,risk,intent))
            self.s.event(c,'paper_order_submitted',{'id':order_id,'source':self.environment}); return self._get(c,order_id)
    def _can_reserve(self,c,department,symbol,qty,cap,stop,reserved,risk,own_ids=()):
        from .global_exposure import gate
        try:gate(c,'legacy',symbol,'USD',None,qty*cap,risk)
        except Rejected:return False
        snap=equity_snapshot(c); eq=snap[department]['equity']; cash=snap[department]['cash']
        others=list(c.execute("SELECT * FROM pending_orders WHERE state='open'"))
        positions=list(c.execute('SELECT * FROM positions'))
        own=[x for x in positions if x['id'] in own_ids]
        own_risk=sum(max(0,x['entry']-x['stop'])*x['qty']+200 for x in own)
        total_risk=sum(max(0,x['entry']-x['stop'])*x['qty']+200 for x in positions)+sum(x['reserved_risk'] for x in others)
        return (reserved<=cash-sum(x['reserved'] for x in others if x['department']==department)
                and own_risk+risk<=eq//200
                and sum(x['entry']*x['qty'] for x in own)+qty*cap<=eq//10
                and total_risk+risk<=sum(v['equity'] for v in snap.values())*.03)
    def _close(self,c,id,state,reason,filled=None,fill_id=None):
        old=self._get(c,id)
        if filled is None: filled=old['filled_qty']
        if fill_id is None: fill_id=old['fill_id']
        c.execute('UPDATE pending_orders SET state=?,reserved=0,reserved_risk=0,reason=?,filled_qty=?,fill_id=? WHERE id=?',(state,reason,filled,fill_id,id))
        self.s.event(c,'paper_order_transition',{'id':id,'state':state,'reason':reason,'filled_qty':filled})
        return self._get(c,id)
    def cancel(self,id,*,conn=None):
        with (nullcontext(conn) if conn is not None else self.s.tx()) as c:
            r=self._get(c,id)
            if c.execute('SELECT 1 FROM auto_runs WHERE symbol=?',(r['symbol'],)).fetchone():raise Rejected('Worker-owned order')
            if r['state']=='cancelled': return r
            if r['state']!='open': raise Rejected('Only open orders can be cancelled')
            return self._close(c,id,'cancelled','user cancellation')
    def replace(self,id,new_id,**changes):
        with self.s.tx() as c:
            r=self._get(c,id)
            if id==new_id or r['state']!='open' or r['filled_qty']: raise Rejected('Replacement needs an open order and a new ID')
            if c.execute('SELECT 1 FROM pending_orders WHERE id=?',(new_id,)).fetchone(): raise Rejected('Replacement ID already used')
            self.cancel(id,conn=c)
            values=dict(department=r['department'],symbol=r['symbol'],kind=r['kind'],quantity=r['qty'],cap=r['cap']/100,stop=r['stop']/100,target=r['target']/100,expires=r['expires'])
            if set(changes)-{'kind','quantity','cap','stop','target','expires'}: raise Rejected('Invalid replacement fields')
            return self.submit(**(values|changes),order_id=new_id,conn=c)
    def status(self):
        with self.s.tx() as c:
            return {'environment':self.environment,'orders':[dict(x) for x in c.execute('SELECT * FROM pending_orders ORDER BY rowid DESC')], 'fills':[dict(x) for x in c.execute('SELECT * FROM pending_fills ORDER BY rowid')], 'reservations':[dict(x) for x in c.execute("SELECT department,SUM(reserved) AS cents,SUM(reserved_risk) AS risk_cents FROM pending_orders WHERE state='open' GROUP BY department")]}
    def on_open(self,c,symbol,b,*,run_id=None,auto_fill_id=None,max_bars=30,strategy=None):
        """Called before committing current mark; no current high/low/close/volume used."""
        owner=c.execute('SELECT id FROM auto_runs WHERE symbol=?',(symbol,)).fetchone()
        if owner and owner[0]!=run_id:raise Rejected('Worker-owned opening')
        if run_id and (not owner or owner[0]!=run_id or not auto_fill_id):raise Rejected('Invalid internal opening ownership')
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
            remaining=r['qty']-r['filled_qty']; qty=min(remaining,available)
            if qty<1:
                if r['kind']=='market': results.append(self._close(c,r['id'],'rejected','no prior volume capacity'))
                continue
            c.execute('SAVEPOINT pending_fill')
            try:
                # Release own reservation within same atomic transaction, then recheck actual fill.
                c.execute("UPDATE pending_orders SET state='executing',reserved=0,reserved_risk=0 WHERE id=?",(r['id'],))
                if not all(v['fully_marked'] for v in equity_snapshot(c).values()): raise Rejected('Unmarked exposure')
                fid=auto_fill_id or 'pending-fill-'+hashlib.sha256((r['id'] if r['kind']!='limit_gtc' else r['id']+':'+str(r['filled_qty'])).encode()).hexdigest()
                # Refuse externally preempted internal fill IDs.
                if c.execute('SELECT 1 FROM orders WHERE id=?',(fid,)).fetchone(): raise Rejected('Internal fill ID already used')
                out=self.engine.buy(r['department'],symbol,fill/100,r['stop']/100,r['target']/100,fid,strategy or 'synthetic pending '+r['kind'],conn=c,managed={'asof':r['submitted'],'trail_bps':0,'max_bars':max_bars},quantity=qty,continuation_id=r['id'] if r['kind']=='limit_gtc' else None,run_id=run_id)
                c.execute('INSERT INTO pending_fills VALUES(?,?,?,?,?,?,?)',(fid,r['id'],out['position_id'],qty,fill,b.time,out['fee']))
                cumulative=r['filled_qty']+qty
                if r['kind']=='limit_gtc' and cumulative<r['qty']:
                    left=r['qty']-cumulative; reserved=left*(r['cap']+100); risk=left*(r['cap']-r['stop']+200)
                    own_ids={x[0] for x in c.execute('SELECT position_id FROM pending_fills WHERE pending_id=?',(r['id'],))}
                    if self._can_reserve(c,r['department'],symbol,left,r['cap'],r['stop'],reserved,risk,own_ids):
                        c.execute("UPDATE pending_orders SET state='open',filled_qty=?,fill_id=?,reserved=?,reserved_risk=?,reason='partial fill; residual resting' WHERE id=?",(cumulative,out['id'],reserved,risk,r['id']))
                        self.s.event(c,'paper_order_transition',{'id':r['id'],'state':'open','filled_qty':cumulative,'reason':'partial fill; residual resting'})
                        results.append(self._get(c,r['id']))
                    else: results.append(self._close(c,r['id'],'partial_cancelled','residual no longer fits conservative risk budget',cumulative,out['id']))
                else:
                    results.append(self._close(c,r['id'],'filled' if cumulative==r['qty'] else 'partial_cancelled','opening fill' if cumulative==r['qty'] else 'opening partial fill; remainder cancelled',cumulative,out['id']))
                c.execute('RELEASE pending_fill')
            except Rejected as e:
                c.execute('ROLLBACK TO pending_fill'); c.execute('RELEASE pending_fill')
                results.append(self._close(c,r['id'],'partial_cancelled' if r['filled_qty'] else 'rejected',str(e)))
        return results

    def execute_autonomous_open(self,c,r,b,proposal,entry,stop,target):
        # Entry/stop/target are fixed by the deterministic opening-price rule, not close/high/low.
        snap=equity_snapshot(c)[r['department']]
        from .engine import size_order
        from datetime import timedelta
        cash=snap['cash']-sum(x[0] for x in c.execute("SELECT reserved FROM pending_orders WHERE department=? AND state='open'",(r['department'],)))
        qty=size_order(cash,snap['equity'],entry,stop)
        if qty<1:raise Rejected('Insufficient buying power or risk budget')
        oid=proposal['opportunity'];pid='auto-pending-'+oid
        self.submit(r['department'],r['symbol'],'market',qty,entry/100,stop/100,target/100,(datetime.fromisoformat(b.time)+timedelta(seconds=1)).isoformat(),pid,conn=c,run_id=r['id'])
        result=self.on_open(c,r['symbol'],b,run_id=r['id'],auto_fill_id='auto-entry-'+oid,max_bars=20,strategy='experimental '+r['strategy'])
        fill=next((x for x in result if x['id']==pid),None)
        if not fill or not fill['fill_id']:raise Rejected(fill['reason'] if fill else 'No eligible opening fill')
        return dict(c.execute('SELECT * FROM orders WHERE id=?',(fill['fill_id'],)).fetchone())
