import os, uuid, csv, io, json, secrets
from pathlib import Path
from dataclasses import asdict
from fastapi import FastAPI, HTTPException, Request, Depends, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from .store import Store,DEPARTMENTS
from .engine import Engine,Rejected,equity_snapshot
from .market import fixture,load_csv,indicators,Bar
from .strategies import RULES,DEFERRED
from .agents import evaluate,NAMES
from .replay import backtest
from .stream import Tape
from .research import holdout,tournament,save_experiment,save_agents,prediction,evaluate_predictions
app=FastAPI(title='QUANT NEXUS',version='0.12.0'); store=Store(); engine=Engine(store); tape=Tape(store)
ROOT=Path(__file__).resolve().parents[1]
# Local-only by default; optional single-operator session authentication.
from .auth import Sessions,enabled as session_enabled,AuthError,AuthConfigError,RateLimit
from .rbac import RoleSessions,enabled as rbac_enabled,allowed as role_allowed
def origin_guard(request:Request):
    origin=request.headers.get('origin')
    if origin and origin.rstrip('/')!=str(request.base_url).rstrip('/'): raise HTTPException(403,'Cross-origin request rejected')
def bearer(request:Request):
    value=request.headers.get('Authorization','')
    return value[7:] if value.startswith('Bearer ') else ''
def guard(request:Request):
    origin_guard(request)
    if rbac_enabled():
        try: principal=RoleSessions(store).principal(bearer(request))
        except AuthConfigError:raise HTTPException(503,'Local RBAC configuration invalid')
        if not principal:raise HTTPException(401,'Role session required')
        request.state.principal=principal
        permitted=role_allowed(principal['role'],request.method,request.url.path)
        if request.method!='GET' or not permitted:
            template=getattr(request.scope.get('route'),'path','unknown')
            RoleSessions(store).audit(principal,request.method,template,'allowed' if permitted else 'denied')
        if not permitted:raise HTTPException(403,'Role does not permit this action')
    elif session_enabled():
        try:
            if not Sessions(store).valid(bearer(request)):raise HTTPException(401,'Session required')
        except AuthConfigError:raise HTTPException(503,'Local session configuration invalid')
    else:
        token=os.getenv('NEXUS_TOKEN')
        if token and not secrets.compare_digest(bearer(request).encode(),token.encode()):raise HTTPException(401,'Unauthorized')
@app.middleware('http')
async def security_headers(request:Request,call_next):
    response=await call_next(request)
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['X-Frame-Options']='DENY'
    response.headers['Referrer-Policy']='no-referrer'
    response.headers['Cache-Control']='no-store'
    return response
class LocalLogin(BaseModel):
    token:str=Field(min_length=1,max_length=256)
    otp:str=Field(min_length=6,max_length=6)
    username:str=Field(default='',max_length=50)
@app.get('/api/auth/mode',dependencies=[Depends(origin_guard)])
def auth_mode():return {'session_auth':session_enabled() or rbac_enabled(),'rbac':rbac_enabled()}
@app.post('/api/auth/login',dependencies=[Depends(origin_guard)])
def auth_login(r:LocalLogin):
    try:
        if rbac_enabled():return RoleSessions(store).login(r.username,r.token,r.otp)
        return Sessions(store).login(r.token,r.otp)
    except RateLimit as e:raise HTTPException(429,str(e))
    except AuthConfigError as e:raise HTTPException(503,str(e))
    except AuthError:raise HTTPException(401,'Unauthorized')
@app.post('/api/auth/logout',dependencies=[Depends(guard)])
def auth_logout(request:Request):
    if rbac_enabled():RoleSessions(store).logout(bearer(request),request.state.principal);return {'revoked':True}
    if not session_enabled():raise HTTPException(409,'Session mode disabled')
    Sessions(store).logout(bearer(request));return {'revoked':True}
@app.get('/api/auth/whoami',dependencies=[Depends(guard)])
def whoami(request:Request):return getattr(request.state,'principal',{'username':'local','role':'operator'})
@app.get('/api/auth/audit',dependencies=[Depends(guard)])
def auth_audit():
    with store.tx() as c:return [dict(r) for r in c.execute("SELECT * FROM events WHERE kind LIKE 'rbac_%' OR kind LIKE 'auth_%' ORDER BY id DESC LIMIT 100")]
@app.get('/')
def home(): return FileResponse(ROOT/'frontend'/'index.html')
class ReplayRequest(BaseModel):
    strategy:str='EMA crossover'; csv_text:str|None=Field(default=None,max_length=2000000); slippage_bps:float=Field(default=5,ge=0,le=100); max_hold:int=Field(default=30,ge=1,le=500); fee:float=Field(default=1,ge=0,le=100)
class Buy(BaseModel):
    department:str; symbol:str=Field(pattern=r'^[A-Z0-9.\-]{1,15}$'); entry:float; stop:float; target:float; order_id:str=Field(min_length=8,max_length=100)
class Sell(BaseModel):
    position_id:str; price:float; order_id:str=Field(min_length=8,max_length=100)
class Halt(BaseModel): enabled:bool
@app.get('/api/status',dependencies=[Depends(guard)])
def status():
    with store.tx() as c:
        p=[dict(x) for x in c.execute('SELECT * FROM portfolios')]; pos=[dict(x) for x in c.execute('SELECT * FROM positions')]; orders=[dict(x) for x in c.execute('SELECT * FROM orders')]; events=[dict(x) for x in c.execute('SELECT * FROM events ORDER BY id DESC LIMIT 100')][::-1]; settings=[dict(x) for x in c.execute('SELECT * FROM settings')]; snap=equity_snapshot(c); reservations={x['department']:x['reserved'] for x in c.execute("SELECT department,SUM(reserved) AS reserved FROM pending_orders WHERE state='open' GROUP BY department")}; managed=[x[0] for x in c.execute('SELECT position_id FROM managed')]
    portfolios=[dict(name=x['name'],currency=x['currency'],cash=x['cash']/100,reserved_cash=reservations.get(x['name'],0)/100,buying_power=(x['cash']-reservations.get(x['name'],0))/100,cost_basis_equity=(x['cash']+sum(y['qty']*y['entry'] for y in pos if y['department']==x['name']))/100,marked_equity=snap[x['name']]['equity']/100,fully_marked=snap[x['name']]['fully_marked'],initial=x['initial']/100) for x in p]
    for item in pos: item['managed']=item['id'] in managed
    return dict(mode='LOCAL PAPER ONLY',portfolios=portfolios,positions=pos,orders=orders,events=events[-100:],halt=next(x['value']=='true' for x in settings if x['key']=='halt'),agents=NAMES,strategies=list(RULES),deferred_strategies=DEFERRED,realized_pnl=sum(x['pnl'] for x in orders if x['side']=='SELL')/100)
@app.get('/api/bars',dependencies=[Depends(guard)])
def bars(): return {'source':'SYNTHETIC','bars':[asdict(x) for x in fixture()]}
@app.post('/api/evaluate',dependencies=[Depends(guard)])
def eval_(r:ReplayRequest):
    try:
        result=evaluate(load_csv(r.csv_text) if r.csv_text else fixture(),strategy=r.strategy,source='USER CSV' if r.csv_text else 'SYNTHETIC',store=store)
        save_agents(store,result)
        with store.tx() as c: store.event(c,'evaluation',{'opportunity_id':result['opportunity_id'],'decision':result['decision']})
        return result
    except (ValueError,KeyError,TypeError) as e: raise HTTPException(400,str(e))
@app.post('/api/backtest',dependencies=[Depends(guard)])
def test_(r:ReplayRequest):
    try:
        b=load_csv(r.csv_text) if r.csv_text else fixture(); result=backtest(b,r.strategy,slippage_bps=r.slippage_bps,fee=r.fee,max_hold=r.max_hold); result['source']='USER CSV' if r.csv_text else 'SYNTHETIC'; return result
    except (ValueError,KeyError,TypeError) as e: raise HTTPException(400,str(e))
@app.post('/api/buy',dependencies=[Depends(guard)])
def buy(r:Buy):
    try: return engine.buy(**r.model_dump())
    except Rejected as e: raise HTTPException(409,str(e))
@app.post('/api/sell',dependencies=[Depends(guard)])
def sell(r:Sell):
    try: return engine.sell(r.position_id,r.price,r.order_id)
    except Rejected as e: raise HTTPException(409,str(e))
@app.post('/api/halt',dependencies=[Depends(guard)])
def halt(r:Halt): engine.halt(r.enabled); return {'halt':r.enabled}
@app.get('/api/report.csv',dependencies=[Depends(guard)])
def report():
    o=io.StringIO(); w=csv.writer(o); w.writerow(['id','department','symbol','side','qty','price_cents','fee_cents','pnl_cents','timestamp','reason','position_id']);
    for r in store.rows('orders'): w.writerow([csv_safe(r[k]) for k in ('id','department','symbol','side','qty','price','fee','pnl','timestamp','reason','position_id')])
    return StreamingResponse(iter([o.getvalue()]),media_type='text/csv',headers={'Content-Disposition':'attachment; filename=trades.csv'})


def csv_safe(value):
    return "'"+value if isinstance(value,str) and value.lstrip().startswith(('=','+','-','@','\t','\r')) else value

class TapeBar(BaseModel):
    symbol:str=Field(pattern=r'^DEMO[A-Z0-9.\-]{0,11}$'); time:str=Field(max_length=64); open:float; high:float; low:float; close:float; volume:int=Field(ge=0,le=1000000000000)
class TapeBuy(BaseModel):
    department:str; symbol:str=Field(pattern=r'^DEMO[A-Z0-9.\-]{0,11}$'); stop:float; target:float; order_id:str=Field(min_length=8,max_length=100); trail_bps:int=Field(default=0,ge=0,le=5000); max_bars:int=Field(default=30,ge=1,le=10000)
class Alert(BaseModel):
    symbol:str; threshold:float; direction:str
class Research(ReplayRequest):
    candidates:list[str]=Field(default_factory=lambda:['EMA crossover','VWAP bounce','Trend continuation'],min_length=1,max_length=20)
class Prediction(BaseModel):
    symbol:str; asof:str; expires:str; direction:str; reference:float; source:str='SYNTHETIC TAPE'
@app.post('/api/tape/bar',dependencies=[Depends(guard)])
def append_bar(r:TapeBar):
    try: return tape.append(r.symbol,Bar(**r.model_dump(exclude={'symbol'})))
    except (ValueError,OverflowError) as e: raise HTTPException(409,str(e))
@app.post('/api/tape/buy',dependencies=[Depends(guard)])
def tape_buy(r:TapeBuy):
    try: return tape.buy(**r.model_dump())
    except Rejected as e: raise HTTPException(409,str(e))
@app.post('/api/tape/alert',dependencies=[Depends(guard)])
def tape_alert(r:Alert):
    try: return {'id':tape.alert(**r.model_dump())}
    except Rejected as e: raise HTTPException(409,str(e))
@app.get('/api/tape',dependencies=[Depends(guard)])
def tape_status(): return {'source':'SYNTHETIC TAPE','marks':store.rows('marks'),'alerts':store.rows('alerts'),'managed':store.rows('managed')}
@app.post('/api/research/holdout',dependencies=[Depends(guard)])
def research_holdout(r:Research):
    try:
        result=holdout(load_csv(r.csv_text) if r.csv_text else fixture(),r.candidates,slippage_bps=r.slippage_bps,fee=r.fee,max_hold=r.max_hold); result['source']='USER CSV' if r.csv_text else 'SYNTHETIC'; save_experiment(store,result); return result
    except (ValueError,KeyError,TypeError) as e: raise HTTPException(400,str(e))
@app.post('/api/research/tournament',dependencies=[Depends(guard)])
def research_tournament(r:Research):
    try:
        result=tournament(load_csv(r.csv_text) if r.csv_text else fixture(),r.candidates,slippage_bps=r.slippage_bps,fee=r.fee,max_hold=r.max_hold); result['source']='USER CSV' if r.csv_text else 'SYNTHETIC'; save_experiment(store,result); return result
    except (ValueError,KeyError,TypeError) as e: raise HTTPException(400,str(e))
@app.get('/api/research/history',dependencies=[Depends(guard)])
def research_history():
    with store.tx() as c: return [{'id':r['id'],'timestamp':r['timestamp'],'summary':{k:v for k,v in json.loads(r['payload']).items() if k in ('status','selected','mode','source','train_end','test_start')}} for r in c.execute('SELECT * FROM experiments ORDER BY timestamp DESC LIMIT 50')]
@app.get('/api/agents/history',dependencies=[Depends(guard)])
def agent_history():
    with store.tx() as c: return [json.loads(r[0]) for r in c.execute('SELECT payload FROM agent_runs ORDER BY timestamp DESC LIMIT 100')]
@app.post('/api/predictions',dependencies=[Depends(guard)])
def add_prediction(r:Prediction):
    try: return prediction(store,**r.model_dump())
    except (ValueError,OverflowError) as e: raise HTTPException(409,str(e))
@app.post('/api/predictions/evaluate',dependencies=[Depends(guard)])
def predictions_eval(): return evaluate_predictions(store)
@app.get('/api/predictions',dependencies=[Depends(guard)])
def predictions_list(): return {'predictions':[json.loads(r['payload']) for r in store.rows('predictions')],'outcomes':[json.loads(r['payload']) for r in store.rows('outcomes')]}

@app.get('/api/providers',dependencies=[Depends(guard)])
def provider_status():
    from .providers import status
    return status()
@app.get('/api/providers/daily/{symbol}',dependencies=[Depends(guard)])
def provider_daily(symbol:str):
    from .providers import AlphaVantageDaily,ProviderUnavailable
    try:
        bars=AlphaVantageDaily(os.getenv('ALPHA_VANTAGE_API_KEY')).fetch(symbol)
        return {'source':'ALPHA VANTAGE HISTORICAL DAILY','symbol':symbol,'warning':'Unadjusted historical bars, nominal close timestamps; verify calendar, licensing and corporate actions. Not live data.','bars':[asdict(x) for x in bars]}
    except ProviderUnavailable as e: raise HTTPException(503,str(e))


# Local synthetic workflow; never connects to a broker or paid AI provider.
from .autonomy import Autonomous
class AutoStart(BaseModel):
    department:str='Day Trading'; strategy:str='Trend continuation'; mode:str='observation'; total:int=Field(default=120,ge=35,le=600); seed:int=Field(default=77,ge=0,le=1000000); experimental:bool=False
class AutoControl(BaseModel): action:str
class AgentConfig(BaseModel): enabled:bool
@app.get('/api/autonomy',dependencies=[Depends(guard)])
def auto_status(): return Autonomous(store).status()
@app.get('/api/autonomy/{rid}',dependencies=[Depends(guard)])
def auto_one(rid:str):
    try: return Autonomous(store).status(rid)
    except Rejected as e: raise HTTPException(404,str(e))
@app.post('/api/autonomy/start',dependencies=[Depends(guard)])
def auto_start(r:AutoStart):
    try: return Autonomous(store).start(**r.model_dump())
    except Rejected as e: raise HTTPException(409,str(e))
@app.post('/api/autonomy/{rid}/step',dependencies=[Depends(guard)])
def auto_step(rid:str):
    try: return Autonomous(store).step(rid)
    except Rejected as e: raise HTTPException(409,str(e))
@app.post('/api/autonomy/{rid}/control',dependencies=[Depends(guard)])
def auto_control(rid:str,r:AutoControl):
    try: return Autonomous(store).control(rid,r.action)
    except Rejected as e: raise HTTPException(409,str(e))
@app.post('/api/autonomy/agents/{agent}/config',dependencies=[Depends(guard)])
def auto_config(agent:int,r:AgentConfig):
    try: Autonomous(store).configure(agent,r.enabled); return {'agent':agent,'enabled':r.enabled}
    except Rejected as e: raise HTTPException(409,str(e))


from .pending import PendingBroker
class PendingSubmit(BaseModel):
    department:str; symbol:str; kind:str; quantity:int=Field(ge=1,le=100000); cap:float; stop:float; target:float; expires:str; order_id:str
class PendingReplace(BaseModel):
    new_id:str; kind:str|None=None; quantity:int|None=Field(default=None,ge=1,le=100000); cap:float|None=None; stop:float|None=None; target:float|None=None; expires:str|None=None
@app.get('/api/paper/pending',dependencies=[Depends(guard)])
def paper_pending(): return PendingBroker(store).status()
@app.post('/api/paper/pending',dependencies=[Depends(guard)])
def paper_submit(r:PendingSubmit):
    try: return PendingBroker(store).submit(**r.model_dump())
    except Rejected as e: raise HTTPException(409,str(e))
@app.post('/api/paper/pending/{id}/cancel',dependencies=[Depends(guard)])
def paper_cancel(id:str):
    try: return PendingBroker(store).cancel(id)
    except Rejected as e: raise HTTPException(409,str(e))
@app.post('/api/paper/pending/{id}/replace',dependencies=[Depends(guard)])
def paper_replace(id:str,r:PendingReplace):
    try: return PendingBroker(store).replace(id,**r.model_dump(exclude_none=True))
    except Rejected as e: raise HTTPException(409,str(e))

from .evidence import EvidenceStore, analyze, event_signals
class EvidenceInput(BaseModel):
    symbol:str; category:str; available_at:str; source:str; payload:dict
class EvidenceQuery(BaseModel):
    symbol:str; asof:str
@app.post('/api/evidence',dependencies=[Depends(guard)])
def evidence_add(r:EvidenceInput):
    try: return {'id':EvidenceStore(store).add(**r.model_dump())}
    except (Rejected,ValueError,OverflowError) as e: raise HTTPException(400,str(e))
@app.post('/api/evidence/asof',dependencies=[Depends(guard)])
def evidence_asof(r:EvidenceQuery):
    try:
        rows=EvidenceStore(store).asof(r.symbol,r.asof)
        return {'records':rows,'agents':analyze(rows),'warning':'User-supplied research only; no execution authorization'}
    except (Rejected,ValueError) as e: raise HTTPException(400,str(e))
class EvidenceResearch(ReplayRequest):
    symbol:str
@app.post('/api/evidence/strategies',dependencies=[Depends(guard)])
def evidence_strategies(r:EvidenceResearch):
    if not r.csv_text: raise HTTPException(400,'Supply a matching historical OHLCV CSV; synthetic fallback prohibited')
    try:
        bars=load_csv(r.csv_text); rows=EvidenceStore(store).asof(r.symbol,bars[-1].time)
        return {'asof':bars[-1].time,'strategies':event_signals(bars,rows),'source':'User supplied CSV and evidence; research only'}
    except (ValueError,KeyError,TypeError,OverflowError) as e: raise HTTPException(400,str(e))

@app.get('/api/providers/sec/{cik}',dependencies=[Depends(guard)])
def sec_submissions(cik:str):
    from .providers import SECSubmissions,ProviderUnavailable
    try: return SECSubmissions(os.getenv('SEC_USER_AGENT')).fetch(cik)
    except ProviderUnavailable as e: raise HTTPException(503,str(e))


# Historical research is deliberately isolated from synthetic and broker ledgers.
from .historical import historical_research, STRATEGIES as HISTORICAL_STRATEGIES
class HistoricalResearch(BaseModel):
    symbol:str=Field(pattern=r'^[A-Z0-9.\-]{1,15}$')
    source:str=Field(min_length=1,max_length=1000)
    currency:str
    csv_text:str=Field(min_length=1,max_length=2000000)
    candidates:list[str]=Field(min_length=1,max_length=20)
    initial:float=Field(default=10000,ge=1,le=100000000)
    fee:float=Field(default=1,ge=0,le=100)
    slippage_bps:float=Field(default=5,ge=0,le=100)
    max_hold:int=Field(default=30,ge=1,le=500)
    train_bars:int=Field(default=100,ge=30,le=1000)
    test_bars:int=Field(default=50,ge=31,le=1000)
    embargo:int=Field(default=5,ge=1,le=100)
    mode:str='walk_forward'
@app.get('/api/historical/strategies',dependencies=[Depends(guard)])
def historical_strategies():
    return {'strategies':HISTORICAL_STRATEGIES,'autonomous_eligible':False}
@app.post('/api/historical/research',dependencies=[Depends(guard)])
def historical_run(r:HistoricalResearch):
    try: return historical_research(store,**r.model_dump())
    except (ValueError,KeyError,TypeError,OverflowError) as e: raise HTTPException(400,str(e))


@app.get('/api/historical/history',dependencies=[Depends(guard)])
def historical_history():
    with store.tx() as c:
        rows=c.execute("SELECT id,timestamp,payload FROM experiments WHERE json_extract(payload,'$.mode') LIKE 'ISOLATED HISTORICAL %' ORDER BY timestamp DESC LIMIT 50").fetchall()
        keys=('mode','symbol','source','currency','start','end','bars','initial','final','pnl','status','data_sha256')
        return [{'id':row['id'],'timestamp':row['timestamp'],'summary':{k:p[k] for k in keys if k in p}} for row in rows for p in [json.loads(row['payload'])]]

@app.get('/api/historical/history/{run_id}',dependencies=[Depends(guard)])
def historical_detail(run_id:str):
    with store.tx() as c:
        row=c.execute("SELECT payload FROM experiments WHERE id=? AND json_extract(payload,'$.mode') LIKE 'ISOLATED HISTORICAL %'",(run_id,)).fetchone()
    if row is None: raise HTTPException(404,'Historical research run not found')
    return json.loads(row['payload'])


from .historical_paper import HistoricalPaper
class HistoricalPaperStart(BaseModel):
    symbol:str=Field(pattern=r'^[A-Z0-9.\-]{1,15}$')
    source:str=Field(min_length=1,max_length=1000)
    currency:str
    csv_text:str=Field(min_length=1,max_length=2000000)
    strategy:str='Trend continuation'
    initial:float=Field(default=10000,ge=1,le=100000000)
    mode:str='observation'
    experimental:bool=False

@app.get('/api/historical-paper',dependencies=[Depends(guard)])
def historical_paper_history(): return HistoricalPaper(store).history()
@app.post('/api/historical-paper/start',dependencies=[Depends(guard)])
def historical_paper_start(r:HistoricalPaperStart):
    try: return HistoricalPaper(store).start(**r.model_dump())
    except (ValueError,KeyError,TypeError,OverflowError) as e: raise HTTPException(400,str(e))
@app.get('/api/historical-paper/{rid}',dependencies=[Depends(guard)])
def historical_paper_status(rid:str):
    try: return HistoricalPaper(store).status(rid)
    except Rejected as e: raise HTTPException(404,str(e))
@app.post('/api/historical-paper/{rid}/step',dependencies=[Depends(guard)])
def historical_paper_step(rid:str):
    try: return HistoricalPaper(store).step(rid)
    except Rejected as e: raise HTTPException(409,str(e))
@app.post('/api/historical-paper/{rid}/control',dependencies=[Depends(guard)])
def historical_paper_control(rid:str,r:AutoControl):
    try: return HistoricalPaper(store).control(rid,r.action)
    except Rejected as e: raise HTTPException(409,str(e))


from .scanner import scan
from .reporting import portfolio_report
from .local_ai import advisory
class ScanInput(BaseModel):
    symbol:str=Field(pattern=r'^[A-Z0-9.\-]{1,15}$')
    source:str=Field(min_length=1,max_length=1000)
    currency:str
    csv_text:str=Field(min_length=1,max_length=250000)
class ScanRequest(BaseModel):
    items:list[ScanInput]=Field(min_length=1,max_length=20)
    asof:str
    workers:int=Field(default=4,ge=1,le=8)
@app.post('/api/scanner/research',dependencies=[Depends(guard)])
def scanner_run(r:ScanRequest):
    try: return scan(store,**r.model_dump())
    except (ValueError,KeyError,TypeError,OverflowError) as e:raise HTTPException(400,str(e))
@app.get('/api/reports/portfolio',dependencies=[Depends(guard)])
def report_portfolios():return portfolio_report(store)
class AdvisoryRequest(BaseModel):
    model:str=Field(min_length=1,max_length=80)
    question:str=Field(min_length=1,max_length=2000)
    context:dict
@app.post('/api/ai/local/advisory',dependencies=[Depends(guard)])
def local_advisory(r:AdvisoryRequest):
    from .providers import ProviderUnavailable
    try:return advisory(**r.model_dump())
    except ProviderUnavailable as e:raise HTTPException(503,str(e))
    except (ValueError,TypeError,OverflowError) as e:raise HTTPException(400,str(e))


from .shadow_league import ShadowLeague
class ShadowStart(BaseModel):
    symbol:str=Field(pattern=r'^[A-Z0-9.\-]{1,15}$')
    source:str=Field(min_length=1,max_length=1000)
    currency:str
    csv_text:str=Field(min_length=1,max_length=2000000)
    strategies:list[str]=Field(min_length=2,max_length=8)
    champion:str
    initial:float=Field(default=10000,ge=1,le=100000000)
    experimental:bool=False
class ShadowStep(BaseModel):
    count:int=Field(default=1,ge=1,le=20)
class StrategyReview(BaseModel):
    training_id:str
    holdout_id:str
@app.get('/api/shadow',dependencies=[Depends(guard)])
def shadow_history():return ShadowLeague(store).history()
@app.post('/api/shadow/start',dependencies=[Depends(guard)])
def shadow_start(r:ShadowStart):
    try:return ShadowLeague(store).start(**r.model_dump())
    except (ValueError,KeyError,TypeError,OverflowError) as e:raise HTTPException(400,str(e))
@app.get('/api/shadow/{lid}',dependencies=[Depends(guard)])
def shadow_status(lid:str):
    try:return ShadowLeague(store).status(lid)
    except Rejected as e:raise HTTPException(404,str(e))
@app.post('/api/shadow/{lid}/step',dependencies=[Depends(guard)])
def shadow_step(lid:str,r:ShadowStep):
    try:return ShadowLeague(store).step(lid,r.count)
    except Rejected as e:raise HTTPException(409,str(e))
@app.post('/api/shadow/{lid}/control',dependencies=[Depends(guard)])
def shadow_control(lid:str,r:AutoControl):
    try:return ShadowLeague(store).control(lid,r.action)
    except Rejected as e:raise HTTPException(409,str(e))
@app.post('/api/learning/review',dependencies=[Depends(guard)])
def learning_review(r:StrategyReview):
    try:return ShadowLeague(store).propose(**r.model_dump())
    except Rejected as e:raise HTTPException(409,str(e))
@app.get('/api/learning/reviews',dependencies=[Depends(guard)])
def learning_reviews():return ShadowLeague(store).reviews()


from .agent_queue import AgentQueue
class AgentBatchStart(BaseModel):
    symbol:str=Field(pattern=r'^[A-Z0-9.\-]{1,15}$')
    source:str=Field(min_length=1,max_length=1000)
    currency:str
    csv_text:str=Field(min_length=1,max_length=2000000)
    strategy:str='Trend continuation'
    initial:float=Field(default=10000,ge=1,le=100000000)
class AgentDrain(BaseModel):
    workers:int=Field(default=4,ge=1,le=8)
@app.get('/api/agent-batches',dependencies=[Depends(guard)])
def agent_batches():return AgentQueue(store).history()
@app.post('/api/agent-batches/start',dependencies=[Depends(guard)])
def agent_batch_start(r:AgentBatchStart):
    try:return AgentQueue(store).start(**r.model_dump())
    except (ValueError,KeyError,TypeError,OverflowError) as e:raise HTTPException(400,str(e))
@app.get('/api/agent-batches/{bid}',dependencies=[Depends(guard)])
def agent_batch_status(bid:str):
    try:return AgentQueue(store).status(bid)
    except Rejected as e:raise HTTPException(404,str(e))
@app.post('/api/agent-batches/{bid}/drain',dependencies=[Depends(guard)])
def agent_batch_drain(bid:str,r:AgentDrain):
    try:return AgentQueue(store).drain(bid,r.workers)
    except Rejected as e:raise HTTPException(409,str(e))


from .portfolio_risk import portfolio_risk
class RiskItem(BaseModel):
    symbol:str=Field(pattern=r'^[A-Z0-9.\-]{1,15}$')
    sector:str=Field(min_length=1,max_length=100)
    source:str=Field(min_length=1,max_length=1000)
    currency:str
    quantity:float=Field(gt=0,le=1000000)
    csv_text:str=Field(min_length=1,max_length=250000)
class RiskScenario(BaseModel):
    items:list[RiskItem]=Field(min_length=1,max_length=20)
    cash:dict[str,float]=Field(default_factory=dict)
    base_currency:str='CAD'
    usd_cad:float=Field(ge=.1,le=10)
    fx_asof:str
    asof:str
    sector_cap:float=Field(default=.25,ge=.05,le=1)
    correlation_threshold:float=Field(default=.8,ge=0,le=1)
    max_age_hours:int=Field(default=168,ge=1,le=720)
@app.post('/api/risk/scenario',dependencies=[Depends(guard)])
def risk_scenario(r:RiskScenario):
    try:return portfolio_risk(**r.model_dump())
    except (ValueError,KeyError,TypeError,OverflowError) as e:raise HTTPException(400,str(e))
@app.get('/api/reports/dispatch-history',dependencies=[Depends(guard)])
def dispatch_history():
    with store.tx() as c:return [dict(r) for r in c.execute('SELECT * FROM report_dispatch ORDER BY created DESC LIMIT 100')]


from .market_watch import MarketWatch
from .cloud_ai import advisory as cloud_advisory,history as cloud_history
from .providers import ProviderUnavailable
class MarketWatchRequest(BaseModel):
    symbol:str=Field(pattern=r'^[A-Z0-9.\-]{1,15}$')
    interval:str='5min'
    entitlement:str='delayed'
@app.post('/api/market-watch/poll',dependencies=[Depends(guard)])
def market_watch_poll(r:MarketWatchRequest):
    try:return MarketWatch(store).poll(**r.model_dump())
    except ProviderUnavailable as e:raise HTTPException(503,str(e))
    except (ValueError,TypeError,OverflowError) as e:raise HTTPException(400,str(e))
@app.get('/api/market-watch/history',dependencies=[Depends(guard)])
def market_watch_history():return MarketWatch(store).history()
class CloudAdvisory(BaseModel):
    question:str=Field(min_length=1,max_length=2000)
    context:dict
    consent:bool=False
@app.post('/api/ai/cloud/advisory',dependencies=[Depends(guard)])
def paid_advisory(r:CloudAdvisory):
    try:return cloud_advisory(store,**r.model_dump())
    except ProviderUnavailable as e:raise HTTPException(503,str(e))
    except (ValueError,TypeError,OverflowError) as e:raise HTTPException(400,str(e))
@app.get('/api/ai/cloud/usage',dependencies=[Depends(guard)])
def paid_usage():return cloud_history(store)


from .currency_ledger import CurrencyLedger
class CurrencyAccount(BaseModel):
    name:str=Field(min_length=1,max_length=100)
    base_currency:str='CAD'
    initial_cash:dict[str,float]
    usd_cad:float
    asof:str
    source:str=Field(min_length=1,max_length=1000)
    execution_mode:str='manual'
    settlement_mode:str='instant'
class CurrencyMark(BaseModel):
    symbol:str
    currency:str
    sector:str
    price:float
class CurrencyMarks(BaseModel):
    oid:str
    asof:str
    usd_cad:float
    source:str=Field(min_length=1,max_length=1000)
    marks:list[CurrencyMark]=Field(max_length=100)
class CurrencyFX(BaseModel):
    oid:str
    from_currency:str
    value:float
class CurrencyBuy(BaseModel):
    oid:str
    symbol:str
    qty:int=Field(ge=1,le=1000000)
    stop:float
    target:float
class CurrencySell(BaseModel):
    oid:str
    symbol:str
    qty:int=Field(ge=1,le=1000000)
@app.get('/api/currency-ledger',dependencies=[Depends(guard)])
def currency_accounts():return CurrencyLedger(store).history()
@app.post('/api/currency-ledger/start',dependencies=[Depends(guard)])
def currency_start(r:CurrencyAccount):
    try:return CurrencyLedger(store).create(**r.model_dump())
    except (ValueError,TypeError,OverflowError,KeyError) as e:raise HTTPException(400,str(e))
@app.get('/api/currency-ledger/{aid}',dependencies=[Depends(guard)])
def currency_status(aid:str):
    try:return CurrencyLedger(store).status(aid)
    except Rejected as e:raise HTTPException(404,str(e))
@app.post('/api/currency-ledger/{aid}/mark',dependencies=[Depends(guard)])
def currency_mark(aid:str,r:CurrencyMarks):
    try:return CurrencyLedger(store).mark(aid,**r.model_dump())
    except (ValueError,TypeError,OverflowError,KeyError) as e:raise HTTPException(409,str(e))
@app.post('/api/currency-ledger/{aid}/exchange',dependencies=[Depends(guard)])
def currency_exchange(aid:str,r:CurrencyFX):
    try:return CurrencyLedger(store).exchange(aid,**r.model_dump())
    except (ValueError,TypeError,OverflowError,KeyError) as e:raise HTTPException(409,str(e))
@app.post('/api/currency-ledger/{aid}/buy',dependencies=[Depends(guard)])
def currency_buy(aid:str,r:CurrencyBuy):
    try:return CurrencyLedger(store).buy(aid,**r.model_dump())
    except (ValueError,TypeError,OverflowError,KeyError) as e:raise HTTPException(409,str(e))
@app.post('/api/currency-ledger/{aid}/sell',dependencies=[Depends(guard)])
def currency_sell(aid:str,r:CurrencySell):
    try:return CurrencyLedger(store).sell(aid,**r.model_dump())
    except (ValueError,TypeError,OverflowError,KeyError) as e:raise HTTPException(409,str(e))


@app.get('/healthz')
def health():
    # No financial data or secrets exposed. Database connectivity only.
    try:
        with store.tx() as c:c.execute('SELECT 1').fetchone()
    except Exception:raise HTTPException(503,'Local database unavailable')
    return {'status':'ok','environment':'LOCAL PAPER ONLY'}


from .distributed import DistributedResearch,WakeQueue
from .research_graph import run_graph
@app.post('/api/agent-batches/{bid}/dispatch',dependencies=[Depends(guard)])
def agent_dispatch(bid:str):
    try:return DistributedResearch(store,WakeQueue.configured()).dispatch(bid)
    except ProviderUnavailable as e:raise HTTPException(503,str(e))
    except (Rejected,ValueError) as e:raise HTTPException(409,str(e))
@app.post('/api/agent-batches/{bid}/graph',dependencies=[Depends(guard)])
def agent_graph(bid:str):
    try:return run_graph(store,bid)
    except ProviderUnavailable as e:raise HTTPException(503,str(e))
    except Rejected as e:raise HTTPException(409,str(e))


from .evolution import EvolutionLab
class EvolutionProfile(BaseModel):
    symbol:str=Field(pattern=r'^[A-Z0-9.\-]{1,15}$')
    currency:str='CAD'
    champion:str='Trend continuation'
    initial:float=Field(default=10000,ge=1,le=100000000)
class EvolutionTrain(BaseModel):
    csv_text:str=Field(min_length=1,max_length=2000000)
    source:str=Field(min_length=1,max_length=1000)
    strategies:list[str]=Field(min_length=1,max_length=4)
class EvolutionTest(BaseModel):
    proposal_id:str
    csv_text:str=Field(min_length=1,max_length=2000000)
    source:str=Field(min_length=1,max_length=1000)
    auto_promote:bool=False
class EvolutionDiscard(BaseModel):
    proposal_id:str
class EvolutionControl(BaseModel):
    action:str
    version_id:str|None=None
@app.get('/api/evolution',dependencies=[Depends(guard)])
def evolution_history():return EvolutionLab(store).history()
@app.post('/api/evolution/start',dependencies=[Depends(guard)])
def evolution_start(r:EvolutionProfile):
    try:return EvolutionLab(store).create(**r.model_dump())
    except (ValueError,TypeError,OverflowError) as e:raise HTTPException(400,str(e))
@app.get('/api/evolution/{pid}',dependencies=[Depends(guard)])
def evolution_status(pid:str):
    try:return EvolutionLab(store).status(pid)
    except Rejected as e:raise HTTPException(404,str(e))
@app.post('/api/evolution/{pid}/train',dependencies=[Depends(guard)])
def evolution_train(pid:str,r:EvolutionTrain):
    try:return EvolutionLab(store).propose(pid,**r.model_dump())
    except (ValueError,TypeError,OverflowError,KeyError) as e:raise HTTPException(409,str(e))
@app.post('/api/evolution/{pid}/evaluate',dependencies=[Depends(guard)])
def evolution_test(pid:str,r:EvolutionTest):
    try:return EvolutionLab(store).evaluate(pid,**r.model_dump())
    except (ValueError,TypeError,OverflowError,KeyError) as e:raise HTTPException(409,str(e))
@app.post('/api/evolution/{pid}/discard',dependencies=[Depends(guard)])
def evolution_discard(pid:str,r:EvolutionDiscard):
    try:return EvolutionLab(store).discard(pid,r.proposal_id)
    except Rejected as e:raise HTTPException(409,str(e))
@app.post('/api/evolution/{pid}/control',dependencies=[Depends(guard)])
def evolution_control(pid:str,r:EvolutionControl):
    try:return EvolutionLab(store).control(pid,**r.model_dump())
    except Rejected as e:raise HTTPException(409,str(e))


class ManagedCurrencyOrder(BaseModel):
    oid:str
    symbol:str
    qty:int=Field(ge=1,le=1000000)
    cap:float
    stop:float
    target:float
    trail_bps:int=Field(default=0,ge=0,le=5000)
    max_bars:int=Field(default=30,ge=1,le=10000)
    expires_bars:int=Field(default=1,ge=1,le=100)
class ManagedCurrencyBar(BaseModel):
    symbol:str
    currency:str
    sector:str
    open:float
    high:float
    low:float
    close:float
    volume:int=Field(ge=0,le=1000000000000)
class ManagedCurrencyAdvance(BaseModel):
    oid:str
    asof:str
    usd_cad:float
    source:str=Field(min_length=1,max_length=1000)
    bars:list[ManagedCurrencyBar]=Field(min_length=1,max_length=100)
class ManagedCurrencyCancel(BaseModel):
    oid:str
    order_id:str
@app.post('/api/currency-ledger/{aid}/queue',dependencies=[Depends(guard)])
def currency_queue(aid:str,r:ManagedCurrencyOrder):
    try:return CurrencyLedger(store).queue(aid,**r.model_dump())
    except (ValueError,TypeError,OverflowError,KeyError) as e:raise HTTPException(409,str(e))
@app.post('/api/currency-ledger/{aid}/advance',dependencies=[Depends(guard)])
def currency_advance(aid:str,r:ManagedCurrencyAdvance):
    try:return CurrencyLedger(store).advance(aid,**r.model_dump())
    except (ValueError,TypeError,OverflowError,KeyError) as e:raise HTTPException(409,str(e))
@app.post('/api/currency-ledger/{aid}/cancel-order',dependencies=[Depends(guard)])
def currency_cancel_order(aid:str,r:ManagedCurrencyCancel):
    try:return CurrencyLedger(store).cancel_order(aid,**r.model_dump())
    except (ValueError,TypeError,OverflowError,KeyError) as e:raise HTTPException(409,str(e))


from .portfolio_replay import PortfolioReplay
class ReplayAsset(BaseModel):
    symbol:str
    currency:str
    sector:str
    strategy:str='Trend continuation'
    source:str=''
    csv_text:str=Field(default='',max_length=500000)
    exchange:str|None=None
    interval_minutes:int=1
    timestamp_label:str='open'
    adjustment_policy:str='unknown'
    corporate_action_source:str=''
    research_profile_id:str|None=None
class ReplayFX(BaseModel):
    asof:str
    usd_cad:float=Field(ge=.1,le=10)
    source:str=Field(min_length=1,max_length=1000)
class PortfolioReplayStart(BaseModel):
    name:str=Field(min_length=1,max_length=100)
    base_currency:str='CAD'
    initial_cash:dict[str,float]
    assets:list[ReplayAsset]=Field(min_length=1,max_length=8)
    fx:list[ReplayFX]=Field(min_length=31,max_length=1000)
    mode:str='observation'
    experimental:bool=False
    synthetic:bool=False
    seed:int=Field(default=42,ge=0,le=1000000)
    bar_count:int=Field(default=120,ge=31,le=1000)
class PortfolioReplayStep(BaseModel):
    expected_cursor:int=Field(ge=0)
class PortfolioReplayControl(BaseModel):
    action:str
@app.get('/api/portfolio-replay',dependencies=[Depends(guard)])
def portfolio_replay_history():return PortfolioReplay(store).history()
@app.post('/api/portfolio-replay/start',dependencies=[Depends(guard)])
def portfolio_replay_start(r:PortfolioReplayStart):
    try:return PortfolioReplay(store).start(**r.model_dump())
    except ProviderUnavailable as e:raise HTTPException(503,str(e))
    except (ValueError,TypeError,OverflowError,KeyError) as e:raise HTTPException(409,str(e))
@app.get('/api/portfolio-replay/{rid}',dependencies=[Depends(guard)])
def portfolio_replay_status(rid:str):
    try:return PortfolioReplay(store).status(rid)
    except Rejected as e:raise HTTPException(404,str(e))
@app.post('/api/portfolio-replay/{rid}/step',dependencies=[Depends(guard)])
def portfolio_replay_step(rid:str,r:PortfolioReplayStep):
    try:return PortfolioReplay(store).step(rid,r.expected_cursor)
    except Rejected as e:raise HTTPException(409,str(e))
@app.post('/api/portfolio-replay/{rid}/control',dependencies=[Depends(guard)])
def portfolio_replay_control(rid:str,r:PortfolioReplayControl):
    try:return PortfolioReplay(store).control(rid,r.action)
    except Rejected as e:raise HTTPException(409,str(e))


from .data_quality import audit as audit_market_data
class MarketDataAudit(BaseModel):
    csv_text:str=Field(min_length=1,max_length=2000000)
    source:str=Field(min_length=1,max_length=1000)
    exchange:str
    interval_minutes:int
    timestamp_label:str='open'
    adjustment_policy:str='unknown'
    corporate_action_source:str=''
@app.post('/api/data-quality/audit',dependencies=[Depends(guard)])
def data_quality_audit(r:MarketDataAudit):
    try:return audit_market_data(**r.model_dump())
    except ProviderUnavailable as e:raise HTTPException(503,str(e))
    except (ValueError,TypeError,OverflowError,KeyError) as e:raise HTTPException(400,str(e))


from .research_scheduler import ResearchScheduler
class ResearchScheduleStart(BaseModel):
    symbol:str
    currency:str='USD'
    interval:str='5min'
    entitlement:str='delayed'
    strategy:str='Trend continuation'
    seconds:int=Field(default=900,ge=60,le=86400)
@app.get('/api/research-schedules',dependencies=[Depends(guard)])
def research_schedule_history():return ResearchScheduler(store).history()
@app.post('/api/research-schedules/start',dependencies=[Depends(guard)])
def research_schedule_start(r:ResearchScheduleStart):
    try:return ResearchScheduler(store).create(**r.model_dump())
    except Rejected as e:raise HTTPException(409,str(e))
@app.post('/api/research-schedules/{sid}/control',dependencies=[Depends(guard)])
def research_schedule_control(sid:str,r:PortfolioReplayControl):
    try:return ResearchScheduler(store).control(sid,r.action)
    except Rejected as e:raise HTTPException(409,str(e))
@app.get('/api/research-schedules/{sid}/events',dependencies=[Depends(guard)])
def research_schedule_events(sid:str):
    try:return ResearchScheduler(store).events(sid)
    except Rejected as e:raise HTTPException(404,str(e))


from .global_exposure import GlobalExposure
class GlobalExposureConfig(BaseModel):
    capital_cad:float
    usd_cad:float
    accounts:list[str]=Field(default_factory=list,max_length=50)
    legacy_sectors:dict[str,str]=Field(default_factory=dict)
    include_legacy:bool=True
    symbol_limit:float=.10
    sector_limit:float=.25
    risk_limit:float=.03
@app.get('/api/risk/global-exposure',dependencies=[Depends(guard)])
def global_exposure():return GlobalExposure(store).status()
@app.post('/api/risk/global-exposure/configure',dependencies=[Depends(guard)])
def global_exposure_config(r:GlobalExposureConfig):
    try:return GlobalExposure(store).configure(**r.model_dump())
    except (ValueError,TypeError,KeyError) as e:raise HTTPException(409,str(e))
@app.post('/api/risk/global-exposure/clear',dependencies=[Depends(guard)])
def global_exposure_clear():return GlobalExposure(store).clear()


from .market_analytics import chart as research_chart,chain as research_chain
class ResearchChart(BaseModel):
    symbol:str
    currency:str='USD'
    source:str=Field(min_length=1,max_length=1000)
    csv_text:str=Field(min_length=1,max_length=2000000)
class OptionContract(BaseModel):
    expiry:str
    quote_asof:str
    side:str
    strike:float
    bid:float
    ask:float
    volume:int=Field(ge=0,le=1000000000)
    open_interest:int=Field(ge=0,le=1000000000)
    implied_volatility:float|None=None
class OptionChain(BaseModel):
    symbol:str
    currency:str='USD'
    source:str=Field(min_length=1,max_length=1000)
    asof:str
    spot:float
    contracts:list[OptionContract]=Field(min_length=1,max_length=1000)
    risk_free_rate:float=.04
    dividend_yield:float=0
    max_quote_age_seconds:int=Field(default=900,ge=1,le=86400)
    max_spread_fraction:float=.20
    min_open_interest:int=Field(default=0,ge=0)
@app.post('/api/market-analytics/chart',dependencies=[Depends(guard)])
def market_chart(r:ResearchChart):
    try:return research_chart(**r.model_dump())
    except (ValueError,KeyError,TypeError,OverflowError) as e:raise HTTPException(400,str(e))
@app.post('/api/market-analytics/options',dependencies=[Depends(guard)])
def market_options(r:OptionChain):
    try:return research_chain(**r.model_dump())
    except (ValueError,KeyError,TypeError,OverflowError) as e:raise HTTPException(400,str(e))


from .forward_paper import ForwardPaper
class ForwardPaperStart(BaseModel):
    symbol:str
    currency:str='USD'
    sector:str
    exchange:str='XNYS'
    interval:str='5min'
    entitlement:str='delayed'
    strategy:str='Trend continuation'
    initial:float=Field(default=10000,ge=1,le=100000000)
    experimental:bool=False
    provider_open_labels:bool=False
    research_profile_id:str|None=None
@app.get('/api/forward-paper',dependencies=[Depends(guard)])
def forward_history():return ForwardPaper(store).history()
@app.post('/api/forward-paper/start',dependencies=[Depends(guard)])
def forward_start(r:ForwardPaperStart):
    try:return ForwardPaper(store).create(**r.model_dump())
    except (ValueError,TypeError,KeyError,OverflowError) as e:raise HTTPException(409,str(e))
@app.get('/api/forward-paper/{rid}',dependencies=[Depends(guard)])
def forward_status(rid:str):
    try:return ForwardPaper(store).status(rid)
    except Rejected as e:raise HTTPException(404,str(e))
@app.post('/api/forward-paper/{rid}/control',dependencies=[Depends(guard)])
def forward_control(rid:str,r:PortfolioReplayControl):
    try:return ForwardPaper(store).control(rid,r.action)
    except Rejected as e:raise HTTPException(409,str(e))
@app.post('/api/forward-paper/{rid}/tick',dependencies=[Depends(guard)])
def forward_tick(rid:str):
    try:return ForwardPaper(store).tick(rid)
    except (ValueError,TypeError,KeyError,OverflowError) as e:raise HTTPException(409,str(e))


from .watchlists import Watchlists
class WatchlistSave(BaseModel):
    name:str
    symbols:list[str]=Field(min_length=1,max_length=50)
    interval:str='5min'
    entitlement:str='delayed'
    wid:str|None=None
class WatchlistScreen(BaseModel):
    min_matches:int=Field(default=0,ge=0,le=20)
    min_relative_volume:float=Field(default=0,ge=0)
    sort_by:str='matches'
@app.get('/api/watchlists',dependencies=[Depends(guard)])
def watchlist_history():return Watchlists(store).history()
@app.post('/api/watchlists/save',dependencies=[Depends(guard)])
def watchlist_save(r:WatchlistSave):
    try:return Watchlists(store).save(**r.model_dump())
    except (ValueError,TypeError,KeyError) as e:raise HTTPException(409,str(e))
@app.post('/api/watchlists/{wid}/screen',dependencies=[Depends(guard)])
def watchlist_screen(wid:str,r:WatchlistScreen):
    try:return Watchlists(store).screen(wid,**r.model_dump())
    except (ValueError,TypeError,KeyError) as e:raise HTTPException(409,str(e))
@app.post('/api/watchlists/{wid}/remove',dependencies=[Depends(guard)])
def watchlist_remove(wid:str):
    try:return Watchlists(store).remove(wid)
    except Rejected as e:raise HTTPException(409,str(e))


from .financial_feeds import FinancialFeeds
class FinancialFeedPoll(BaseModel):
    symbol:str
    kind:str
    consent:bool=False
class ReviewedEvidence(BaseModel):
    symbol:str|None=None
    category:str
    payload:dict
class ReviewedFeedImport(BaseModel):
    records:list[ReviewedEvidence]=Field(min_length=1,max_length=100)
@app.get('/api/financial-feeds',dependencies=[Depends(guard)])
def financial_history():return FinancialFeeds(store).history()
@app.post('/api/financial-feeds/poll',dependencies=[Depends(guard)])
def financial_poll(r:FinancialFeedPoll):
    try:return FinancialFeeds(store).poll(**r.model_dump())
    except ProviderUnavailable as e:raise HTTPException(503,str(e))
    except (ValueError,TypeError,KeyError) as e:raise HTTPException(409,str(e))
@app.get('/api/financial-feeds/{rid}',dependencies=[Depends(guard)])
def financial_detail(rid:str):
    try:return FinancialFeeds(store).get(rid)
    except Rejected as e:raise HTTPException(404,str(e))
@app.post('/api/financial-feeds/{rid}/import-news',dependencies=[Depends(guard)])
def financial_import_news(rid:str):
    try:return FinancialFeeds(store).import_news(rid)
    except (ValueError,TypeError,KeyError) as e:raise HTTPException(409,str(e))
@app.post('/api/financial-feeds/{rid}/import-reviewed',dependencies=[Depends(guard)])
def financial_import_reviewed(rid:str,r:ReviewedFeedImport):
    try:return FinancialFeeds(store).import_reviewed(rid,[x.model_dump(exclude_none=True) for x in r.records])
    except (ValueError,TypeError,KeyError) as e:raise HTTPException(409,str(e))


from .online_learning import OnlineLearning
class OnlineLearningStart(BaseModel):
    profile_id:str
    run_id:str
    strategies:list[str]=Field(min_length=1,max_length=4)
    train_bars:int=Field(default=200,ge=100,le=500)
    holdout_bars:int=Field(default=100,ge=100,le=500)
    auto_promote:bool=False
    consent:bool=False
@app.get('/api/online-learning',dependencies=[Depends(guard)])
def online_learning_history():return OnlineLearning(store).history()
@app.post('/api/online-learning/start',dependencies=[Depends(guard)])
def online_learning_start(r:OnlineLearningStart):
    try:return OnlineLearning(store).create(**r.model_dump())
    except (ValueError,TypeError,KeyError) as e:raise HTTPException(409,str(e))
@app.get('/api/online-learning/{jid}',dependencies=[Depends(guard)])
def online_learning_status(jid:str):
    try:return OnlineLearning(store).status(jid)
    except Rejected as e:raise HTTPException(404,str(e))
@app.post('/api/online-learning/{jid}/control',dependencies=[Depends(guard)])
def online_learning_control(jid:str,r:PortfolioReplayControl):
    try:return OnlineLearning(store).control(jid,r.action)
    except Rejected as e:raise HTTPException(409,str(e))
@app.post('/api/online-learning/{jid}/step',dependencies=[Depends(guard)])
def online_learning_step(jid:str):
    try:return OnlineLearning(store).step(jid)
    except (ValueError,TypeError,KeyError) as e:raise HTTPException(409,str(e))
