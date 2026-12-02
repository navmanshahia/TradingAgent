"""Synchronized multi-asset paper replay using the managed currency ledger itself.

No external broker, no cross-run contamination, no execution on uncommitted closes.
Every step and its orders share one database transaction. Source/FX claims are user-supplied.
"""
import re,json,uuid
from datetime import datetime,timedelta,timezone
from dataclasses import asdict
from .currency_ledger import CurrencyLedger,amount,conv,timestamp
from .engine import Rejected
from .market import Bar,load_csv,fixture,indicators
from .strategies import RULES,signal
from .historical_paper import digest,dump,utc
from .store import now

class PortfolioReplay:
    def __init__(self,store):self.s=store;self.ledger=CurrencyLedger(store)
    def start(self,name,base_currency,initial_cash,assets,fx,mode='observation',experimental=False,synthetic=False,seed=42,bar_count=120):
        if mode not in ('observation','experiment') or (mode=='experiment' and not experimental):raise Rejected('Explicit paper experiment consent required')
        if not 1<=len(assets)<=8 or not 31<=bar_count<=1000 or not 0<=seed<=1000000:raise Rejected('Invalid replay bounds')
        rows={};meta=[];clock=None;seen=set();profiles={}
        for item in assets:
            sym=item['symbol'];cur=item['currency'];sector=item['sector'].strip().casefold();strategy=item['strategy']
            if not re.fullmatch(r'[A-Z0-9.\-]{1,15}',sym) or sym in seen or cur not in ('CAD','USD') or not sector or len(sector)>100 or strategy not in RULES:raise Rejected('Invalid unique asset metadata or technical strategy')
            seen.add(sym);audit_result=None
            if item.get('research_profile_id'):
                if synthetic or mode!='experiment' or not experimental:raise Rejected('Research champion use requires an explicit historical paper experiment')
                profiles[sym]=item['research_profile_id']
            if synthetic:
                if not sym.startswith('DEMO'):raise Rejected('Synthetic symbols must start with DEMO')
                if item.get('csv_text'):raise Rejected('Synthetic experiments do not accept historical data')
                bars=fixture(sym,bar_count,seed);source='SYNTHETIC FIXTURE'
            else:
                if sym.startswith('DEMO') or not item.get('source','').strip() or not item.get('csv_text','').strip():raise Rejected('Explicit historical symbol, source and CSV required')
                bars=load_csv(item['csv_text']);source=item['source'].strip()
                if item.get('exchange'):
                    from .data_quality import audit
                    audit_result=audit(item['csv_text'],source,item['exchange'],item.get('interval_minutes',1),item.get('timestamp_label','open'),item.get('adjustment_policy','unknown'),item.get('corporate_action_source',''))
                    if not audit_result['calendar_pass']:raise Rejected('Calendar audit failed for '+sym)
            if len(source)>1000 or not 31<=len(bars)<=1000:raise Rejected('31–1000 bars per asset required')
            raw=[asdict(b)|{'time':utc(b.time)} for b in bars];times=[b['time'] for b in raw]
            if times[-1]>utc(now()):raise Rejected('Future bars prohibited')
            if clock is None:clock=times
            elif clock!=times:raise Rejected('Assets require exactly synchronized timestamps; no forward fill')
            rows[sym]=raw;meta.append({'symbol':sym,'currency':cur,'sector':sector,'strategy':strategy,'source':source,'data_sha256':digest(raw),'calendar_audit':audit_result})
        # Each bar must have a point-in-time FX observation, even for single-currency assets.
        if len(fx)!=len(clock):raise Rejected('One explicit FX rate per synchronized bar required')
        rates=[]
        for at,x in zip(clock,fx):
            if timestamp(x['asof'])!=at or not .1<=x['usd_cad']<=10 or not x['source'].strip() or len(x['source'])>1000:raise Rejected('FX timestamps/source/rates must match bars')
            rates.append({'asof':at,'usd_cad':x['usd_cad'],'source':x['source'].strip()})
        rid=uuid.uuid4().hex;state={'cursor':0,'state':'running','curve':[],'decisions':[]}
        before=(datetime.fromisoformat(clock[0])-timedelta(microseconds=1)).isoformat()
        with self.s.tx() as c:
            # Freeze a qualifying promoted research version before creating the paper account.
            from .evolution import EvolutionLab,fingerprint
            lab=EvolutionLab(self.s)
            for a in meta:
                if a['symbol'] not in profiles:continue
                profile=lab._active(c,profiles[a['symbol']]);v=lab._version(c,profile['active_version'])
                if profile['symbol']!=a['symbol'] or profile['currency']!=a['currency'] or not v['evaluation_id'] or v['rule_hash']!=fingerprint():raise Rejected('Compatible, currently promoted research version required')
                e=c.execute('SELECT payload,test_end FROM evolution_evaluations WHERE id=?',(v['evaluation_id'],)).fetchone()
                if not e:raise Rejected('Missing qualifying research evaluation')
                result=json.loads(e['payload'])
                if not result.get('eligible') or result.get('promoted_version')!=v['id'] or not e['test_end'] or clock[0]<=e['test_end']:raise Rejected('Paper evaluation must strictly follow the promoted version holdout')
                a['strategy']=v['parameters']['strategy'];a['paper_parameters']=v['parameters'];a['research_version_id']=v['id'];a['research_holdout_end']=e['test_end']
            # Initial valuation uses the first supplied scenario FX rate, never a later rate.
            account=self.ledger.create(name,base_currency,initial_cash,rates[0]['usd_cad'],before,'initial scenario FX: '+rates[0]['source'][:970],execution_mode='managed',conn=c)
            m={'id':rid,'account_id':account['id'],'name':name,'mode':mode,'synthetic':synthetic,'assets':meta,'bars':len(clock),'start':clock[0],'end':clock[-1],'fx_sha256':digest(rates),'initial_base_cents':account['initial_base_cents'],'base_currency':base_currency,'authorization':False,'warning':'Local scenario only; FX and prices unverified. Exact synchronized bars required; supplied FX is assumed available at bar opening and held constant until close. No settlement, exchange-calendar verification or broker orders.'}
            c.execute('INSERT INTO portfolio_replays VALUES(?,?,?,?,?,?)',(rid,account['id'],now(),dump(m),dump({'rows':rows,'fx':rates}),dump(state)))
        return self.status(rid)
    def _load(self,c,rid):
        row=c.execute('SELECT * FROM portfolio_replays WHERE id=?',(rid,)).fetchone()
        if not row:raise Rejected('Unknown portfolio replay')
        return json.loads(row['meta']),json.loads(row['bars']),json.loads(row['state'])
    def status(self,rid):
        with self.s.tx() as c:
            m,_,s=self._load(c,rid);account=self.ledger._result(self.ledger._load(c,m['account_id']))
            return m|s|{'account':account}
    def history(self):
        with self.s.tx() as c:return [json.loads(r['meta'])|{k:v for k,v in json.loads(r['state']).items() if k in ('state','cursor')} for r in c.execute('SELECT meta,state FROM portfolio_replays ORDER BY created DESC LIMIT 50')]
    def control(self,rid,action):
        with self.s.tx() as c:
            m,_,s=self._load(c,rid)
            if action=='pause' and s['state']=='running':s['state']='paused'
            elif action=='resume' and s['state']=='paused':s['state']='running'
            elif action=='cancel' and s['state'] in ('running','paused'):
                self.ledger.finish_replay(m['account_id'],'cancel-'+rid,conn=c,run_id=rid);s['state']='cancelled'
            else:raise Rejected('Invalid replay transition')
            c.execute('UPDATE portfolio_replays SET state=? WHERE id=?',(dump(s),rid))
        return self.status(rid)
    def step(self,rid,expected_cursor):
        # Compare-and-step prevents duplicate HTTP retries from advancing another bar.
        if type(expected_cursor) is not int or expected_cursor<0:raise Rejected('Explicit expected cursor required')
        with self.s.tx() as c:
            m,data,s=self._load(c,rid);i=s['cursor'];aid=m['account_id']
            if expected_cursor<i:return m|s|{'account':self.ledger._result(self.ledger._load(c,aid)),'duplicate':True}
            if expected_cursor!=i:raise Rejected('Unexpected replay cursor')
            if s['state']!='running':return m|s|{'account':self.ledger._result(self.ledger._load(c,aid))}
            fx=data['fx'][i];bars=[]
            for a in m['assets']:
                b=data['rows'][a['symbol']][i]
                bars.append({k:b[k] for k in ('open','high','low','close','volume')}|{k:a[k] for k in ('symbol','currency','sector')})
            outcome=self.ledger.advance(aid,'advance-'+str(i).zfill(6),fx['asof'],fx['usd_cad'],fx['source'],bars,conn=c,run_id=rid)
            halted=c.execute("SELECT value FROM settings WHERE key='halt'").fetchone()[0]=='true'
            if i==m['bars']-1:
                self.ledger.finish_replay(aid,'finish-'+rid,conn=c,run_id=rid);s['state']='completed'
            elif i>=29:
                for a in m['assets']:
                    sym=a['symbol'];prefix=[Bar(**b) for b in data['rows'][sym][:i+1]]
                    if not signal(a['strategy'],prefix):continue
                    acct=self.ledger._load(c,aid);eq=self.ledger._value(acct)[0];cur=a['currency'];base=acct['base_currency'];rate=acct['usd_cad']
                    params=a.get('paper_parameters',{});atr=params.get('atr_multiplier',1.5);rr=params.get('reward_risk',2);hold=params.get('max_hold',30)
                    close=amount(prefix[-1].close);cap=max(close+1,round(close*1.01));distance=max(1,round(indicators(prefix)['atr']*atr*100));stop=close-distance
                    target=cap+round(rr*(cap-stop))
                    reserved=sum(x['reserved'] for x in acct['pending'].values() if x['currency']==cur)
                    native_eq=conv(eq,base,cur,rate)
                    qty=max(0,min((acct['cash'][cur]-reserved-100)//cap,native_eq//10//cap,(native_eq//200-200)//max(1,cap-stop),prefix[-1].volume//100))
                    reason='observed only'
                    if m['mode']=='experiment' and not halted and qty>0 and stop>0:
                        try:
                            self.ledger.queue(aid,'entry-'+str(i).zfill(6)+'-'+sym,sym,qty,cap/100,stop/100,target/100,max_bars=hold,conn=c,run_id=rid)
                            reason='queued next-opening proposal'
                        except Rejected as exc:reason=str(exc)
                    s['decisions'].append({'asof':fx['asof'],'symbol':sym,'reason':reason})
            account=self.ledger._result(self.ledger._load(c,aid))
            s['curve'].append({'time':fx['asof'],'value':account['equity_base_cents']/100})
            s['cursor']=i+1
            c.execute('UPDATE portfolio_replays SET state=? WHERE id=?',(dump(s),rid))
            return m|s|{'account':account,'last_advance':outcome['details']}
