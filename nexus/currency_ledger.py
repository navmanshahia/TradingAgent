"""Separate CAD/USD local paper ledger. Explicit dated marks, integer-cent cash,
FIFO lots, explicit FX and atomic journal. Never sends broker orders.
"""
import json,uuid,math,re
from decimal import Decimal,ROUND_HALF_UP
from datetime import datetime,timezone
from .engine import Rejected,exchange_day
from .store import now
from .historical_paper import dump
from .portfolio_risk import corr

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
    def create(self,name,base_currency,initial_cash,usd_cad,asof,source):
        if not name.strip() or len(name)>100 or base_currency not in CCY or set(initial_cash)-set(CCY) or not source.strip() or len(source)>1000:raise Rejected('Invalid account, currency or FX provenance')
        rate=str(number(usd_cad,.1,10));at=timestamp(asof)
        cash={k:amount(initial_cash.get(k,0)) for k in CCY}
        initial=sum(conv(v,k,base_currency,rate) for k,v in cash.items())
        if not initial:raise Rejected('Positive virtual funding required')
        aid=uuid.uuid4().hex
        s={'id':aid,'name':name.strip(),'base_currency':base_currency,'initial_cash':cash.copy(),'initial_base_cents':initial,'cash':cash,'usd_cad':rate,'asof':at,'source':source,'marks':{},'lots':[],'history':[],'day':exchange_day(at),'day_base_cents':initial,'peak_cents':initial,'realized_base_cents':0,'realized_native_cents':dict.fromkeys(CCY,0),'environment':'LOCAL PAPER ONLY'}
        with self.s.tx() as c:c.execute('INSERT INTO mc_accounts VALUES(?,?,?)',(aid,now(),dump(s)))
        return self.status(aid)
    def _load(self,c,aid):
        row=c.execute('SELECT state FROM mc_accounts WHERE id=?',(aid,)).fetchone()
        if not row:raise Rejected('Unknown currency paper account')
        return json.loads(row[0])
    def _value(self,s):
        base=s['base_currency'];rate=s['usd_cad'];sectors={};positions={}
        for lot in s['lots']:
            mark=s['marks'][lot['symbol']];v=conv(mark['price_cents']*lot['qty'],lot['currency'],base,rate)
            sectors[lot['sector']]=sectors.get(lot['sector'],0)+v
            positions[lot['symbol']]=positions.get(lot['symbol'],0)+v
        equity=sum(conv(v,k,base,rate) for k,v in s['cash'].items())+sum(positions.values())
        return equity,sectors,positions
    def _result(self,s):
        eq,sec,pos=self._value(s)
        return {k:v for k,v in s.items() if k!='history'}|{'equity_base_cents':eq,'sector_values_base_cents':sec,'position_values_base_cents':pos,'drawdown':max(0,1-eq/s['peak_cents']),'risk_policy':{'per_trade':.005,'position':.10,'sector':.25,'correlated_pair':.15,'correlation_threshold':.8,'daily_loss':.02,'drawdown':.10,'total_open_risk':.03},'authorization':False}
    def status(self,aid):
        with self.s.tx() as c:
            s=self._load(c,aid);r=self._result(s)
            cash=s['initial_cash'].copy();shares={}
            events=[json.loads(x[0]) for x in c.execute('SELECT result FROM mc_events WHERE account_id=? ORDER BY rowid',(aid,))]
            for e in events:
                for k,v in e['cash_delta'].items():cash[k]+=v
                for k,v in e['share_delta'].items():shares[k]=shares.get(k,0)+v
            held={}
            for lot in s['lots']:held[lot['symbol']]=held.get(lot['symbol'],0)+lot['qty']
            r['reconciles']=cash==s['cash'] and {k:v for k,v in shares.items() if v}==held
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
    def _operation(self,aid,oid,intent,fn):
        key(oid);payload=dump(intent)
        with self.s.tx() as c:
            s=self._load(c,aid)
            old=c.execute('SELECT intent,result FROM mc_events WHERE account_id=? AND id=?',(aid,oid)).fetchone()
            if old:
                if old['intent']!=payload:raise Rejected('Operation ID conflict')
                return json.loads(old['result'])
            before=s['cash'].copy();details,shares=fn(c,s)
            if any(v<0 for v in s['cash'].values()):raise RuntimeError('Negative wallet invariant')
            self._update_peak(s)
            result={'id':oid,'account_id':aid,'asof':s['asof'],'kind':intent['kind'],'cash_delta':{k:s['cash'][k]-before[k] for k in CCY},'share_delta':shares,'details':details,'equity_base_cents':self._value(s)[0]}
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
            if at<=s['asof']:raise Rejected('Marks must advance the simulation clock')
            for lot in s['lots']:
                x=clean.get(lot['symbol'])
                if not x or any(x[k]!=lot[k] for k in ('currency','sector')):raise Rejected('All open positions require consistent marks')
            for sym,x in clean.items():
                old=s['marks'].get(sym)
                if old and any(old[k]!=x[k] for k in ('currency','sector')):raise Rejected('Symbol currency and sector may not change in an account')
            day=exchange_day(at)
            if day!=s['day']:s.update(day=day,day_base_cents=self._value(s)[0])
            s.update(asof=at,usd_cad=rate,source=source,marks=clean)
            s['history'].append({'asof':at,'marks':{k:v['price_cents'] for k,v in clean.items()}})
            s['history']=s['history'][-251:]
            return {'marks':len(clean),'usd_cad':rate,'source':source},{}
        return self._operation(aid,oid,{'kind':'MARK','asof':at,'rate':rate,'source':source,'marks':clean},run)
    def exchange(self,aid,oid,from_currency,value):
        n=amount(value)
        if from_currency not in CCY or n<=0:raise Rejected('Positive conversion amount and currency required')
        to=next(k for k in CCY if k!=from_currency)
        def run(c,s):
            if c.execute("SELECT value FROM settings WHERE key='halt'").fetchone()[0]=='true':raise Rejected('Emergency halt')
            if s['cash'][from_currency]<n:raise Rejected('Insufficient wallet cash')
            gross=conv(n,from_currency,to,s['usd_cad']);net=rnd(Decimal(gross)*Decimal('.999'))
            if net<=0:raise Rejected('Conversion too small')
            s['cash'][from_currency]-=n;s['cash'][to]+=net
            return {'from_currency':from_currency,'to_currency':to,'debited_cents':n,'credited_cents':net,'spread_bps':10,'usd_cad':s['usd_cad']},{}
        return self._operation(aid,oid,{'kind':'FX','from':from_currency,'cents':n},run)
    def buy(self,aid,oid,symbol,qty,stop,target):
        qty=quantity(qty);st=amount(stop);tg=amount(target)
        def run(c,s):
            if c.execute("SELECT value FROM settings WHERE key='halt'").fetchone()[0]=='true':raise Rejected('Emergency halt')
            m=s['marks'].get(symbol)
            if not m:raise Rejected('Explicit current simulation mark required')
            e=m['price_cents'];cur=m['currency'];base=s['base_currency'];rate=s['usd_cad']
            if not 0<st<e<tg or tg-e<2*(e-st):raise Rejected('Invalid protective bracket or reward/risk below 2')
            eq,sec,pos=self._value(s)
            if eq<=s['day_base_cents']*.98 or eq<=s['peak_cents']*.90:raise Rejected('Daily loss or drawdown entry gate')
            cost=e*qty+100;v=conv(e*qty,cur,base,rate);risk=conv((e-st)*qty+200,cur,base,rate)
            if cost>s['cash'][cur]:raise Rejected('Insufficient native-currency cash; convert explicitly')
            if risk>eq*.005:raise Rejected('Per-trade planned risk cap')
            if pos.get(symbol,0)+v>eq*.10:raise Rejected('Position concentration cap')
            if sec.get(m['sector'],0)+v>eq*.25:raise Rejected('Sector concentration cap')
            total_risk=sum(conv(max(0,s['marks'][x['symbol']]['price_cents']-x['stop'])*x['qty']+100,x['currency'],base,rate) for x in s['lots'])
            if total_risk+risk>eq*.03:raise Rejected('Portfolio planned risk cap')
            for sym,exposure in pos.items():
                if sym==symbol:continue
                r,n=self._correlation(s,symbol,sym)
                # Treat missing/constant data as unknown, not diversification.
                if (r is None or r>=.8) and exposure+pos.get(symbol,0)+v>eq*.15:raise Rejected('Correlated or unverified pair concentration cap')
            s['cash'][cur]-=cost
            lot={'id':uuid.uuid4().hex,'symbol':symbol,'currency':cur,'sector':m['sector'],'qty':qty,'entry':e,'stop':st,'target':tg,'native_cost':cost,'base_cost':conv(cost,cur,base,rate),'asof':s['asof']}
            s['lots'].append(lot)
            return {'lot':lot.copy(),'fee_cents':100,'fill':'explicit simulated mark'}, {symbol:qty}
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
            if s['cash'][cur]+proceeds<0:raise Rejected('Insufficient cash for exit commission')
            s['cash'][cur]+=proceeds
            pn=proceeds-native;pb=conv(proceeds,cur,s['base_currency'],s['usd_cad'])-base_cost
            s['realized_native_cents'][cur]+=pn;s['realized_base_cents']+=pb
            return {'price_cents':m['price_cents'],'quantity':qty,'currency':cur,'fee_cents':100,'realized_native_cents':pn,'realized_base_cents':pb,'fill':'explicit simulated mark'}, {symbol:-qty}
        return self._operation(aid,oid,{'kind':'SELL','symbol':symbol,'qty':qty},run)
