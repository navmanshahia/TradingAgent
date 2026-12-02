"""Isolated, explicit-source historical experiments. Never touches trading ledgers.
No broker access, synthetic fallback, or autonomous promotion.
"""
import hashlib
import json
import re
import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from .market import load_csv
from .strategies import RULES
from .evidence import EVENT_RULES, EvidenceStore, event_signals
from .replay import backtest
from .research import save_experiment

STRATEGIES = tuple(RULES) + EVENT_RULES

def historical_research(store, *, symbol, source, currency, csv_text, candidates,
                        initial=10000, fee=1, slippage_bps=5, max_hold=30,
                        train_bars=100, test_bars=50, embargo=5, mode='walk_forward'):
    if not re.fullmatch(r'[A-Z0-9.\-]{1,15}',symbol) or symbol.startswith('DEMO'):
        raise ValueError('An actual security symbol is required')
    if not isinstance(source,str) or not source.strip() or len(source)>1000:
        raise ValueError('Explicit historical source is required')
    if currency not in ('CAD','USD'):
        raise ValueError('Currency must be CAD or USD; no FX conversion')
    if not csv_text or not csv_text.strip():
        raise ValueError('Historical CSV required; no synthetic fallback')
    if not 1<=len(candidates)<=20 or len(set(candidates))!=len(candidates) or any(x not in STRATEGIES for x in candidates):
        raise ValueError('Invalid strategy candidates')
    if mode not in ('walk_forward','single') or not 30<=train_bars<=1000 or not 31<=test_bars<=1000 or not 1<=embargo<=100:
        raise ValueError('Invalid research configuration')
    bars=load_csv(csv_text)
    if len(bars)<31:
        raise ValueError('At least 31 chronological bars required')
    # Read the point-in-time evidence once, before running any candidates.
    records=EvidenceStore(store).asof(symbol,bars[-1].time)
    records=sorted(records,key=lambda r:(r['available_at'],r['imported_at'],r['id']),reverse=True)
    digest=hashlib.sha256(json.dumps([asdict(b) for b in bars],sort_keys=True).encode()).hexdigest()
    evidence_digest=hashlib.sha256(json.dumps(records,sort_keys=True).encode()).hexdigest()
    def run(bs,name,capital):
        fn=None
        if name in EVENT_RULES:
            def fn(prefix):
                at=datetime.fromisoformat(prefix[-1].time.replace('Z','+00:00')).astimezone(timezone.utc)
                available=[r for r in records if datetime.fromisoformat(r['available_at'])<=at]
                return event_signals(prefix,available)[name]['signal']
        return backtest(bs,name,capital,slippage_bps,fee,max_hold,signal_fn=fn,replay_risk=True)
    result={'id':uuid.uuid4().hex,'mode':'ISOLATED HISTORICAL '+mode.upper(),
            'status':'exploratory, not approved','symbol':symbol,'source':source.strip(),
            'currency':currency,'data_sha256':digest,'evidence_sha256':evidence_digest,
            'evidence_ids':[r['id'] for r in records],'bars':len(bars),'start':bars[0].time,
            'end':bars[-1].time,'initial':initial,'autonomous_eligible':False,
            'warnings':['User-supplied prices and publication dates are not independently authenticated.',
                        'No FX conversion, corporate action adjustment or exchange calendar validation.',
                        'Daily/drawdown gates are replay-local and evaluated at prior marked equity; gap losses can exceed limits.',
                        'Each test fold starts flat; final positions are liquidated. Not a forecast.']}
    if mode=='single':
        result['results']=[run(bars,name,initial) for name in candidates]
    else:
        if len(bars)<train_bars+embargo+test_bars:
            raise ValueError('Insufficient bars for a complete training/embargo/test fold')
        folds=[]; capital=initial; start=0
        while start+train_bars+embargo+test_bars<=len(bars):
            cut=start+train_bars; test_start=cut+embargo
            train=bars[start:cut]; test=bars[test_start:test_start+test_bars]
            trials=[run(train,name,initial) for name in candidates]
            winner=max(trials,key=lambda r:(r['pnl']/initial-r['max_drawdown'],r['strategy']))
            out=run(test,winner['strategy'],capital)
            folds.append({'train_start':train[0].time,'train_end':train[-1].time,
                          'test_start':test[0].time,'test_end':test[-1].time,
                          'selected':winner['strategy'],'training':[{'strategy':r['strategy'],
                          'pnl':r['pnl'],'drawdown':r['max_drawdown']} for r in trials],
                          'test':out})
            capital=out['final']; start+=test_bars
            if capital<1: break
        result.update(folds=folds,final=capital,pnl=round(capital-initial,2),
                      embargo_bars=embargo,selection_metric='training net return minus max drawdown')
    save_experiment(store,result)
    return result
