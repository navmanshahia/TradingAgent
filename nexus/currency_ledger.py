"""Separate CAD/USD local paper ledger. Explicit dated marks, integer-cent cash,
FIFO lots, explicit FX and atomic journal. Never sends broker orders.
"""
import json,uuid,math,re
from contextlib import nullcontext
from decimal import Decimal,ROUND_HALF_UP
from datetime import datetime,timezone
from .engine import Rejected,exchange_day
from .store import now
from .historical_paper import dump
from .portfolio_risk import corr
from .settlement import available,locked,credit,release,due_date,calendar

CCY=('CAD','USD')
def number(x,lo,hi):
    if type(x) not in (int,float) or not math.isfinite(x) or not lo<=x<=hi:raise Rejected('Numeric input outside allowed range')
    return Decimal(str(x))
def rnd(x):return int(Decimal(x).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
def amount(x):return rnd(number(x,0,100000000)*100)
def timestamp(x):
    try:
        d=datetime.fromisoformat(x.replace('Z','+00:00'))
        if d.tzinfo is None:raise ValueError()
        d=d.astimezone(timezone.utc)
        if d>datetime.now(timezone.utc):raise ValueError()
        return d.isoformat()
    except (ValueError,AttributeError,TypeError):raise Rejected('Past or current timezone-aware timestamp required') from None
def conv(n,currency,base,rate):
    if currency==base:return n
    return rnd(Decimal(n)*Decimal(rate) if currency=='USD' else Decimal(n)/Decimal(rate))
def quantity(x):
    if type(x) is not int or not 1<=x<=1000000:raise Rejected('Whole-share quantity required')
    return x
def key(x):
    if not isinstance(x,str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{8,100}',x):raise Rejected('Unique operation ID required (8–100 safe characters)')
    return x

class CurrencyLedger:
    def __init__(self,store):self.s=store
    def create(self,name,base_currency,initial_cash,usd_cad,asof,source,execution_mode='manual',settlement_mode='instant',*,conn=None):
        if settlement_mode not in ('instant','t1'):raise Rejected('Invalid settlement mode')
        if settlement_mode=='t1':
            year=datetime.fromisoformat(timestamp(asof)).year
            calendar('XNYS',year);calendar('XTSE',year)
        if execution_mode not in ('manual','managed'):raise Rejected('Invalid paper execution mode')
        if not name.strip() or len(name)>100 or base_currency not in CCY or set(initial_cash)-set(CCY) or not source.strip() or len(source)>1000:raise Rejected('Invalid account, currency or FX provenance')
        rate=str(number(usd_cad,.1,10));at=timestamp(asof)
        cash={k:amount(initial_cash.get(k,0)) for k in CCY}
        initial=sum(conv(v,k,base_currency,rate) for k,v in cash.items())
        if not initial:raise Rejected('Positive virtual funding required')
        aid=uuid.uuid4().hex
        s={'id':aid,'name':name.strip(),'base_currency':base_currency,'initial_cash':cash.copy(),'initial_base_cents':initial,'cash':cash,'usd_cad':rate,'asof':at,'source':source,'marks':{},'lots':[],'history':[],'day':exchange_day(at),'day_base_cents':initial,'peak_cents':initial,'realized_base_cents':0,'realized_native_cents':dict.fromkeys(CCY,0),'environment':'LOCAL PAPER ONLY','execution_mode':execution_mode,'pending':{},'prior_volume':{},'asset_metadata':{},'bar_index':0,'settlement_mode':settlement_mode,'unsettled':[]}
        with (nullcontext(conn) if conn is not None else self.s.tx()) as c:c.execute('INSERT INTO mc_accounts VALUES(?,?,?)',(aid,now(),dump(s)))
        return self._result(s) if conn is not None else self.status(aid)
    def _load(self,c,aid):
        row=c.execute('SELECT state FROM mc_accounts WHERE id=?',(aid,)).fetchone()
        if not row:raise Rejected('Unknown currency paper account')
        s=json.loads(row[0]);s.setdefault('execution_mode','manual');s.setdefault('pending',{});s.setdefault('prior_volume',{});s.setdefault('asset_metadata',{});s.setdefault('bar_index',0);s.setdefault('settlement_mode','instant');s.setdefault('unsettled',[]);return s
    def _value(self,s):
        base=s['base_currency'];rate=s['usd_cad'];sectors={};positions={}
        for lot in s['lots']:
            mark=s['marks'][lot['symbol']];v=conv(mark['price_cents']*lot['qty'],lot['currency'],base,rate)
            sectors[lot['sector']]=sectors.get(lot['sector'],0)+v
            positions[lot['symbol']]=positions.get(lot['symbol'],0)+v
        equity=sum(conv(v,k,base,rate) for k,v in s['cash'].items())+sum(positions.values())
        return equity,sectors,positions
    def _native_exposure(self,s):
        # Preserve each rounded valuation component, not just currency totals.
        return list(s['cash'].items())+[(x['currency'],s['marks'][x['symbol']]['price_cents']*x['qty']) for x in s['lots']]
    def _result(self,s):
        eq,sec,pos=self._value(s)
        return {k:v for k,v in s.items() if k!='history'}|{'equity_base_cents':eq,'sector_values_base_cents':sec,'position_values_base_cents':pos,'available_cash':{k:available(s,k) for k in CCY},'unsettled_cash':{k:locked(s,k) for k in CCY},'drawdown':max(0,1-eq/s['peak_cents']),'risk_policy':{'per_trade':.005,'position':.10,'sector':.25,'correlated_pair':.15,'correlation_threshold':.8,'daily_loss':.02,'drawdown':.10,'total_open_risk':.03},'authorization':False}
    def status(self,aid):
        with self.s.tx() as c:
            s=self._load(c,aid);r=self._result(s)
            cash=s['initial_cash'].copy();shares={};prior=s['initial_base_cents'];attribution={'fx_revaluation':0,'fx_conversion_friction':0,'security_mark_and_execution':0,'legacy_unclassified':0};attribution_valid=True
            events=[json.loads(x[0]) for x in c.execute('SELECT result FROM mc_events WHERE account_id=? ORDER BY rowid',(aid,))]
            for e in events:
                for k,v in e['cash_delta'].items():cash[k]+=v
                for k,v in e['share_delta'].items():shares[k]=shares.get(k,0)+v
                change=e['equity_base_cents']-prior;parts=e.get('attribution_base_cents')
                if parts:
                    if sum(parts.values())!=change or set(parts)-set(attribution):attribution_valid=False
                    for k,v in parts.items():
                        if k in attribution:attribution[k]+=v
                else:attribution['legacy_unclassified']+=change
                prior=e['equity_base_cents']
            held={}
            for lot in s['lots']:held[lot['symbol']]=held.get(lot['symbol'],0)+lot['qty']
            r['reconciles']=cash==s['cash'] and {k:v for k,v in shares.items() if v}==held
            r['equity_attribution_base_cents']=attribution
            r['equity_attribution_reconciles']=attribution_valid and prior==r['equity_base_cents'] and sum(attribution.values())==r['equity_base_cents']-s['initial_base_cents']
            r['event_count']=len(events);r['recent_events']=events[-50:]
            return r
    def history(self):
        with self.s.tx() as c:ids=[r[0] for r in c.execute('SELECT id FROM mc_accounts ORDER BY created DESC LIMIT 50')]
        return [self.status(x) for x in ids]
    def _correlation(self,s,a,b):
        rows=s['history']
        def series(sym):
            return {(p['asof'],q['asof']):q['marks'][sym]/p['marks'][sym]-1 for p,q in zip(rows,rows[1:]) if sym in p['marks'] and sym in q['marks']}
        return corr(series(a),series(b))
    def _update_peak(self,s):
        eq,_,_=self._value(s);s['peak_cents']=max(eq,s['peak_cents'])
    def _operation(self,aid,oid,intent,fn,*,conn=None,run_id=None):
        key(oid);payload=dump(intent)
        with (nullcontext(conn) if conn is not None else self.s.tx()) as c:
            owner=c.execute('SELECT id FROM portfolio_replays WHERE account_id=?',(aid,)).fetchone()
            forward=c.execute('SELECT id FROM forward_paper WHERE account_id=?',(aid,)).fetchone()
            owner=owner or forward
            if owner and owner[0]!=run_id:raise Rejected('Replay-owned or forward-owned paper account')
            if run_id and (not owner or owner[0]!=run_id):raise Rejected('Invalid paper run ownership')
            s=self._load(c,aid)
            old=c.execute('SELECT intent,result FROM mc_events WHERE account_id=? AND id=?',(aid,oid)).fetchone()
            if old:
                if old['intent']!=payload:raise Rejected('Operation ID conflict')
                return json.loads(old['result'])
            before=s['cash'].copy();before_equity=self._value(s)[0];exposure=self._native_exposure(s)
            details,shares=fn(c,s)
            if any(v<0 for v in s['cash'].values()) or any(available(s,k)<0 for k in CCY):raise RuntimeError('Negative available wallet invariant')
            self._update_peak(s)
            eq=self._value(s)[0];fx_revalue=sum(conv(v,k,s['base_currency'],s['usd_cad']) for k,v in exposure)-before_equity
            remaining=eq-before_equity-fx_revalue
            attribution={'fx_revaluation':fx_revalue,'fx_conversion_friction':remaining if intent['kind']=='FX' else 0,'security_mark_and_execution':0 if intent['kind']=='FX' else remaining}
            result={'id':oid,'account_id':aid,'asof':s['asof'],'kind':intent['kind'],'cash_delta':{k:s['cash'][k]-before[k] for k in CCY},'share_delta':shares,'details':details,'equity_base_cents':eq,'attribution_base_cents':attribution}
            c.execute('UPDATE mc_accounts SET state=? WHERE id=?',(dump(s),aid))
            c.execute('INSERT INTO mc_events VALUES(?,?,?,?,?)',(aid,oid,now(),payload,dump(result)))
            return result
    def mark(self,aid,oid,asof,usd_cad,source,marks):
        at=timestamp(asof);rate=str(number(usd_cad,.1,10))
        if not source.strip() or len(source)>1000 or len(marks)>100:raise Rejected('Explicit source and bounded marks required')
        clean={}
        for x in marks:
            sym=x['symbol'];cur=x['currency'];sector=x['sector'].strip().casefold()
            if not re.fullmatch(r'[A-Z0-9.\-]{1,15}',sym) or sym in clean or cur not in CCY or not sector or len(sector)>100:raise Rejected('Invalid unique symbol, sector or currency')
            p=amount(x['price'])
            if p<1:raise Rejected('Positive mark required')
            clean[sym]={'price_cents':p,'currency':cur,'sector':sector}
        def run(c,s):
            if s['execution_mode']!='manual':raise Rejected('Managed accounts require OHLCV advance')
            if at<=s['asof']:raise Rejected('Marks must advance the simulation clock')
            for lot in s['lots']:
                x=clean.get(lot['symbol'])
                if not x or any(x[k]!=lot[k] for k in ('currency','sector')):raise Rejected('All open positions require consistent marks')
            for sym,x in clean.items():
                old=s['marks'].get(sym)
                if old and any(old[k]!=x[k] for k in ('currency','sector')):raise Rejected('Symbol currency and sector may not change in an account')
            day=exchange_day(at)
            if day!=s['day']:s.update(day=day,day_base_cents=self._value(s)[0])
            matured=release(s,day)
            s.update(asof=at,usd_cad=rate,source=source,marks=clean)
            s['history'].append({'asof':at,'marks':{k:v['price_cents'] for k,v in clean.items()}})
            s['history']=s['history'][-251:]
            return {'marks':len(clean),'usd_cad':rate,'source':source,'settled':matured},{}
        return self._operation(aid,oid,{'kind':'MARK','asof':at,'rate':rate,'source':source,'marks':clean},run)
    def exchange(self,aid,oid,from_currency,value):
        n=amount(value)
        if from_currency not in CCY or n<=0:raise Rejected('Positive conversion amount and currency required')
        to=next(k for k in CCY if k!=from_currency)
        def run(c,s):
            if c.execute("SELECT value FROM settings WHERE key='halt'").fetchone()[0]=='true':raise Rejected('Emergency halt')
            if available(s,from_currency)<n:raise Rejected('Insufficient unreserved wallet cash')
            gross=conv(n,from_currency,to,s['usd_cad']);net=rnd(Decimal(gross)*Decimal('.999'))
            if net<=0:raise Rejected('Conversion too small')
            s['cash'][from_currency]-=n;s['cash'][to]+=net
            return {'from_currency':from_currency,'to_currency':to,'debited_cents':n,'credited_cents':net,'spread_bps':10,'usd_cad':s['usd_cad']},{}
        return self._operation(aid,oid,{'kind':'FX','from':from_currency,'cents':n},run)
    def _buy_fill(self,c,s,symbol,qty,st,tg,fill=None,managed=None):
        if c.execute("SELECT value FROM settings WHERE key='halt'").fetchone()[0]=='true':raise Rejected('Emergency halt')
        m=s['marks'].get(symbol)
        if not m:raise Rejected('Explicit current simulation mark required')
        e=m['price_cents'] if fill is None else fill;cur=m['currency'];base=s['base_currency'];rate=s['usd_cad']
        if not 0<st<e<tg or tg-e<2*(e-st):raise Rejected('Invalid protective bracket or reward/risk below 2')
        eq,sec,pos=self._value(s)
        if eq<=s['day_base_cents']*.98 or eq<=s['peak_cents']*.90:raise Rejected('Daily loss or drawdown entry gate')
        cost=e*qty+100;v=conv(e*qty,cur,base,rate);risk=conv((e-st)*qty+200,cur,base,rate)
        if s['settlement_mode']=='t1':due_date(cur,s['day'])
        if cost>available(s,cur):raise Rejected('Insufficient native-currency cash; convert explicitly')
        if risk>eq*.005:raise Rejected('Per-trade planned risk cap')
        if pos.get(symbol,0)+v>eq*.10:raise Rejected('Position concentration cap')
        if sec.get(m['sector'],0)+v>eq*.25:raise Rejected('Sector concentration cap')
        total_risk=sum(conv(max(0,s['marks'][x['symbol']]['price_cents']-x['stop'])*x['qty']+100,x['currency'],base,rate) for x in s['lots'])
        if total_risk+risk+sum(conv(x['risk'],x['currency'],base,rate) for x in s['pending'].values())>eq*.03:raise Rejected('Portfolio planned risk cap')
        for sym,exposure in pos.items():
            if sym==symbol:continue
            r,n=self._correlation(s,symbol,sym)
            # Treat missing/constant data as unknown, not diversification.
            if (r is None or r>=.8) and exposure+pos.get(symbol,0)+v>eq*.15:raise Rejected('Correlated or unverified pair concentration cap')
        from .global_exposure import gate
        gate(c,s['id'],symbol,cur,m['sector'],e*qty,(e-st)*qty+200,state_override=s)
        s['cash'][cur]-=cost
        lot={'id':uuid.uuid4().hex,'symbol':symbol,'currency':cur,'sector':m['sector'],'qty':qty,'entry':e,'stop':st,'target':tg,'native_cost':cost,'base_cost':conv(cost,cur,base,rate),'asof':s['asof']}
        if managed:lot.update(managed)
        s['lots'].append(lot)
        return {'lot':lot.copy(),'fee_cents':100,'fill':'explicit simulated mark'}, {symbol:qty}
    def buy(self,aid,oid,symbol,qty,stop,target):
        qty=quantity(qty);st=amount(stop);tg=amount(target)
        def run(c,s):
            if s['execution_mode']!='manual':raise Rejected('Managed accounts require next-bar entry orders')
            return self._buy_fill(c,s,symbol,qty,st,tg)
        return self._operation(aid,oid,{'kind':'BUY','symbol':symbol,'qty':qty,'stop':st,'target':tg},run)
    def sell(self,aid,oid,symbol,qty):
        qty=quantity(qty)
        def run(c,s):
            lots=[x for x in s['lots'] if x['symbol']==symbol]
            if sum(x['qty'] for x in lots)<qty:raise Rejected('Insufficient shares')
            m=s['marks'].get(symbol)
            if not m:raise Rejected('Explicit current simulation mark required')
            cur=m['currency'];left=qty;native=base_cost=0
            for lot in lots:
                take=min(left,lot['qty'])
                if not take:break
                a=rnd(Decimal(lot['native_cost'])*take/lot['qty']);b=rnd(Decimal(lot['base_cost'])*take/lot['qty'])
                lot['qty']-=take;lot['native_cost']-=a;lot['base_cost']-=b;native+=a;base_cost+=b;left-=take
            s['lots']=[x for x in s['lots'] if x['qty']]
            proceeds=m['price_cents']*qty-100
            if available(s,cur)+proceeds<0:raise Rejected('Insufficient cash for exit commission')
            if s['settlement_mode']=='t1':due_date(cur,s['day'])
            due=credit(s,cur,proceeds)
            s['cash'][cur]+=proceeds
            pn=proceeds-native;pb=conv(proceeds,cur,s['base_currency'],s['usd_cad'])-base_cost
            s['realized_native_cents'][cur]+=pn;s['realized_base_cents']+=pb
            return {'price_cents':m['price_cents'],'quantity':qty,'currency':cur,'fee_cents':100,'realized_native_cents':pn,'realized_base_cents':pb,'fill':'explicit simulated mark','settlement_due':due}, {symbol:-qty}
        return self._operation(aid,oid,{'kind':'SELL','symbol':symbol,'qty':qty},run)

    def queue(self,aid,oid,symbol,qty,cap,stop,target,trail_bps=0,max_bars=30,expires_bars=1,*,conn=None,run_id=None):
        qty=quantity(qty);cap,st,tg=map(amount,(cap,stop,target))
        if type(trail_bps) is not int or not 0<=trail_bps<=5000 or type(max_bars) is not int or not 1<=max_bars<=10000 or type(expires_bars) is not int or not 1<=expires_bars<=100:raise Rejected('Invalid managed order limits')
        if not 0<st<cap<tg or tg-cap<2*(cap-st):raise Rejected('Invalid bracket at price cap')
        def run(c,s):
            if s['execution_mode']!='managed':raise Rejected('Managed account required')
            if c.execute("SELECT value FROM settings WHERE key='halt'").fetchone()[0]=='true':raise Rejected('Emergency halt')
            m=s['marks'].get(symbol)
            if not m or symbol not in s['prior_volume']:raise Rejected('A prior OHLCV snapshot is required')
            if any(x['symbol']==symbol for x in s['pending'].values()) or any(x['symbol']==symbol for x in s['lots']):raise Rejected('One managed order or lot per symbol')
            cur=m['currency'];base=s['base_currency'];rate=s['usd_cad'];reserved=cap*qty+100;risk=(cap-st)*qty+200
            eq,sec,pos=self._value(s)
            if eq<=s['day_base_cents']*.98 or eq<=s['peak_cents']*.90:raise Rejected('Daily loss or drawdown entry gate')
            if reserved>available(s,cur):raise Rejected('Insufficient native-currency reservation')
            if conv(risk,cur,base,rate)>eq*.005 or conv(cap*qty,cur,base,rate)>eq*.10:raise Rejected('Order exceeds planned risk or position cap')
            from .global_exposure import gate
            gate(c,s['id'],symbol,cur,m['sector'],cap*qty,risk,state_override=s)
            s['pending'][oid]={'id':oid,'symbol':symbol,'currency':cur,'qty':qty,'cap':cap,'stop':st,'target':tg,'trail_bps':trail_bps,'max_bars':max_bars,'expires_bars':expires_bars,'submitted_index':s['bar_index'],'reserved':reserved,'risk':risk}
            return {'order':s['pending'][oid].copy()},{}
        return self._operation(aid,oid,{'kind':'QUEUE','symbol':symbol,'qty':qty,'cap':cap,'stop':st,'target':tg,'trail_bps':trail_bps,'max_bars':max_bars,'expires_bars':expires_bars},run,conn=conn,run_id=run_id)
    def cancel_order(self,aid,oid,order_id):
        def run(c,s):
            if order_id not in s['pending']:raise Rejected('Unknown open managed order')
            return {'order':s['pending'].pop(order_id),'state':'cancelled'},{}
        return self._operation(aid,oid,{'kind':'CANCEL','order_id':order_id},run)
    def _protective_exit(self,s,lot,price,reason):
        # A protective exit is a simulated full liquidation, not an assertion
        # of market liquidity. Cap the exit fee at proceeds to avoid negative cash.
        cur=lot['currency'];qty=lot['qty'];fee=min(100,price*qty)
        proceeds=price*qty-fee
        pn=proceeds-lot['native_cost'];pb=conv(proceeds,cur,s['base_currency'],s['usd_cad'])-lot['base_cost']
        due=credit(s,cur,proceeds)
        s['cash'][cur]+=proceeds;s['realized_native_cents'][cur]+=pn;s['realized_base_cents']+=pb
        s['lots'].remove(lot)
        return {'lot_id':lot['id'],'symbol':lot['symbol'],'currency':cur,'qty':qty,'price_cents':price,'fee_cents':fee,'reason':reason,'settlement_due':due,'realized_native_cents':pn,'realized_base_cents':pb}
    def advance(self,aid,oid,asof,usd_cad,source,bars,*,conn=None,run_id=None):
        from .market import Bar,validate
        at=timestamp(asof);rate=str(number(usd_cad,.1,10))
        if not source.strip() or len(source)>1000 or not 1<=len(bars)<=100:raise Rejected('Explicit bounded OHLCV and source required')
        clean={}
        for x in bars:
            sym=x['symbol'];cur=x['currency'];sector=x['sector'].strip().casefold()
            if not re.fullmatch(r'[A-Z0-9.\-]{1,15}',sym) or sym in clean or cur not in CCY or not sector or len(sector)>100:raise Rejected('Invalid asset metadata')
            if type(x['volume']) is not int or not 0<=x['volume']<=1000000000000:raise Rejected('Invalid volume')
            validate([Bar(at,x['open'],x['high'],x['low'],x['close'],x['volume'])])
            clean[sym]={'currency':cur,'sector':sector,'open':amount(x['open']),'high':amount(x['high']),'low':amount(x['low']),'close':amount(x['close']),'volume':x['volume']}
        def run(c,s):
            if s['execution_mode']!='managed':raise Rejected('Managed account required')
            if at<=s['asof']:raise Rejected('Bars must advance the simulation clock')
            required={x['symbol'] for x in s['lots']}|{x['symbol'] for x in s['pending'].values()}
            if not required<=set(clean):raise Rejected('Every held or reserved symbol requires a synchronized bar')
            for sym,x in clean.items():
                meta={k:x[k] for k in ('currency','sector')}
                if sym in s['asset_metadata'] and s['asset_metadata'][sym]!=meta:raise Rejected('Asset metadata changed')
                s['asset_metadata'][sym]=meta
            day=exchange_day(at)
            if day!=s['day']:s.update(day=day,day_base_cents=self._value(s)[0])
            if s['settlement_mode']=='t1':
                for sym in required:due_date(clean[sym]['currency'],day)
            matured=release(s,day)
            s.update(asof=at,usd_cad=rate,source=source,bar_index=s['bar_index']+1)
            # Opening valuation and liquidity use only the opening price and previous bar volume.
            s['marks']={sym:{'currency':x['currency'],'sector':x['sector'],'price_cents':x['open']} for sym,x in clean.items()}
            fills=[];decisions=[];exits=[];shares={}
            def delta(sym,n):shares[sym]=shares.get(sym,0)+n
            halted=c.execute("SELECT value FROM settings WHERE key='halt'").fetchone()[0]=='true'
            # Halt is latched by the normal engine setting; process exits regardless.
            for pid,p in list(s['pending'].items()):
                x=clean[p['symbol']];age=s['bar_index']-p['submitted_index']
                e=max(1,rnd(Decimal(x['open'])*Decimal('1.0005')))
                if halted or age>p['expires_bars']:
                    s['pending'].pop(pid);decisions.append({'id':pid,'state':'cancelled' if halted else 'expired'});continue
                if e>p['cap']:
                    if age>=p['expires_bars']:s['pending'].pop(pid);decisions.append({'id':pid,'state':'expired','reason':'price cap'})
                    continue
                # Release own reserve, then risk-check actual fill. Residual is cancelled.
                s['pending'].pop(pid);qty=min(p['qty'],s['prior_volume'].get(p['symbol'],0)//100)
                if qty<1:decisions.append({'id':pid,'state':'rejected','reason':'prior-volume cap'});continue
                try:
                    result,_=self._buy_fill(c,s,p['symbol'],qty,p['stop'],p['target'],fill=e,managed={'trail_bps':p['trail_bps'],'max_bars':p['max_bars'],'opened_index':s['bar_index'],'high_water':e})
                    fills.append({'order_id':pid,'requested_qty':p['qty'],'filled_qty':qty,'lot':result['lot'],'state':'filled' if qty==p['qty'] else 'partial_cancelled'})
                    delta(p['symbol'],qty)
                except Rejected as exc:decisions.append({'id':pid,'state':'rejected','reason':str(exc)})
            for lot in list(s['lots']):
                x=clean[lot['symbol']];o,h,l,cl=(x[k] for k in ('open','high','low','close'));stop,target=lot['stop'],lot['target']
                price=reason=None
                if o<=stop:price,reason=o,'gap stop'
                elif l<=stop:price,reason=stop,'stop-first'
                elif o>=target or h>=target:price,reason=target,'target'
                elif s['bar_index']-lot['opened_index']+1>=lot['max_bars']:price,reason=cl,'time exit'
                if price is not None:
                    if reason!='target':price=max(1,rnd(Decimal(price)*Decimal('.9995')))
                    delta(lot['symbol'],-lot['qty']);exits.append(self._protective_exit(s,lot,price,reason))
                else:
                    high=max(h,lot['high_water']);lot['high_water']=high
                    if lot['trail_bps']:lot['stop']=min(target-1,max(stop,high*(10000-lot['trail_bps'])//10000))
            s['marks']={sym:{'currency':x['currency'],'sector':x['sector'],'price_cents':x['close']} for sym,x in clean.items()}
            s['prior_volume']={sym:x['volume'] for sym,x in clean.items()}
            s['history'].append({'asof':at,'marks':{sym:x['close'] for sym,x in clean.items()}});s['history']=s['history'][-251:]
            return {'fills':fills,'exits':exits,'decisions':decisions,'settled':matured,'source':source,'liquidity_model':'entry prior-volume 1%; protective exits full simulated liquidation; stop-first; trailing changes next bar'},shares
        return self._operation(aid,oid,{'kind':'ADVANCE','asof':at,'rate':rate,'source':source,'bars':clean},run,conn=conn,run_id=run_id)

    def finish_replay(self,aid,oid,*,conn,run_id):
        def run(c,s):
            cancelled=list(s['pending']);s['pending']={};shares={};exits=[]
            for lot in list(s['lots']):
                sym=lot['symbol'];shares[sym]=shares.get(sym,0)-lot['qty']
                price=max(1,rnd(Decimal(s['marks'][sym]['price_cents'])*Decimal('.9995')))
                exits.append(self._protective_exit(s,lot,price,'replay end liquidation'))
            return {'cancelled':cancelled,'exits':exits},shares
        return self._operation(aid,oid,{'kind':'FINISH_REPLAY'},run,conn=conn,run_id=run_id)
