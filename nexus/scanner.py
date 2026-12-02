"""Parallel read-only research across an explicitly supplied universe.
No real-time feeds or permission to trade. Independent per-symbol jobs.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from dataclasses import asdict
import hashlib,json,re,uuid
from .market import load_csv,indicators
from .strategies import RULES,signal
from .evidence import EvidenceStore,analyze,event_signals
from .agents import NAMES,EXTERNAL
from .research import save_experiment

def scan(store,items,asof,workers=4):
    at=datetime.fromisoformat(asof.replace('Z','+00:00'))
    if at.tzinfo is None or at>datetime.now(timezone.utc): raise ValueError('A past timezone-aware as-of timestamp is required')
    if not 1<=len(items)<=20 or not 1<=workers<=8: raise ValueError('Universe or worker count exceeds local research limit')
    symbols=set(); snapshots=[]
    # Freeze input evidence and completed bars before concurrent processing.
    for item in items:
        symbol=item['symbol'];source=item['source'];currency=item['currency']
        if not re.fullmatch(r'[A-Z0-9.\-]{1,15}',symbol) or symbol.startswith('DEMO') or symbol in symbols: raise ValueError('Unique actual security symbols required')
        if not source.strip() or currency not in ('USD','CAD'):raise ValueError('Explicit source and currency required')
        symbols.add(symbol)
        bars=[b for b in load_csv(item['csv_text']) if datetime.fromisoformat(b.time.replace('Z','+00:00'))<=at]
        if len(bars)<30: raise ValueError('Insufficient completed as-of bars for '+symbol)
        evidence=EvidenceStore(store).asof(symbol,bars[-1].time)
        snapshots.append((symbol,source,currency,bars,evidence))
    def task(snapshot):
        symbol,source,currency,bars,evidence=snapshot
        m=indicators(bars)
        tech={k:signal(k,bars) for k in RULES}
        events=event_signals(bars,evidence)
        analyses=analyze(evidence)
        score=sum(tech.values())+sum(x['signal'] for x in events.values())
        return {'symbol':symbol,'currency':currency,'source':source,'asof':bars[-1].time,
                'score':score,'score_definition':'Count of matching unvalidated hypotheses; not expected return',
                'technical_signals':tech,'event_signals':events,'indicators':m,
                'external_roles':[{'agent_id':i,'agent':NAMES[i-1]}|analyses[i] for i in sorted(EXTERNAL)],
                'evidence_ids':[r['id'] for r in evidence],
                'data_sha256':hashlib.sha256(json.dumps([asdict(b) for b in bars],sort_keys=True).encode()).hexdigest(),
                'authorization':False}
    with ThreadPoolExecutor(max_workers=min(workers,len(snapshots))) as pool:
        rows=list(pool.map(task,snapshots))
    rows.sort(key=lambda r:(-r['score'],r['symbol']))
    result={'id':uuid.uuid4().hex,'mode':'MULTI-SECURITY RESEARCH SCAN','asof':at.isoformat(),
            'status':'research only','results':rows,'workers':min(workers,len(snapshots)),
            'authorization':False,'warning':'Explicit user data only, no verified market feed. Ranking counts correlated hypotheses; not investment advice or calibrated probability.'}
    save_experiment(store,result);return result
