from .market import indicators
# All rules are research hypotheses; disabled for external execution.
RULES={
 'VWAP bounce':lambda m,b: b.low<=m['vwap']<b.close and b.close>b.open,
 'VWAP reclaim':lambda m,b: m['previous_close']<m['vwap']<b.close,
 'EMA crossover':lambda m,b: m['prev_ema9']<=m['prev_ema21'] and m['ema9']>m['ema21'],
 'MACD momentum':lambda m,b: m['macd']>m['macd_signal'] and m['macd']>0 and b.close>b.open,
 'RSI reversal':lambda m,b: m['rsi']<35 and b.close>b.open,
 'Relative volume breakout':lambda m,b: m['relative_volume']>1.5 and b.close>m['resistance'],
 'Support resistance breakout':lambda m,b: b.close>m['resistance'],
 'Trend continuation':lambda m,b: m['ema9']>m['ema21'] and b.close>m['ema9'] and b.close>b.open,
 'Mean reversion':lambda m,b: b.low<m['bb_lower']<b.close,
 'Momentum pullback':lambda m,b: m['ema9']>m['ema21'] and b.low<=m['ema9']<b.close,
}
DEFERRED=['Opening range breakout','Bollinger Band squeeze','Gap and go','Gap fill','Earnings breakout','News catalyst trading','Sector rotation','Fundamental value investing','Growth investing','Hidden gem discovery']
def signal(name,bars):
    if name not in RULES or len(bars)<30: return False
    return bool(RULES[name](indicators(bars),bars[-1]))

# Additional technical research rules. Session rules require regular-session intraday bars.
from datetime import datetime,time
from zoneinfo import ZoneInfo
from statistics import mean,pstdev

def _session(bars):
    def local(b): return datetime.fromisoformat(b.time.replace('Z','+00:00')).astimezone(ZoneInfo('America/New_York'))
    t=local(bars[-1]); day=t.date()
    session=[b for b in bars if local(b).date()==day and time(9,30)<=local(b).time()<time(16)]
    prior=[b for b in bars if local(b).date()<day and time(9,30)<=local(b).time()<time(16)]
    if not session or local(session[0]).time()!=time(9,30) or session[-1]!=bars[-1]: return [],[],None
    return session,prior,local

def _opening(bars):
    session,_,local=_session(bars)
    if not session or local(session[-1]).time()<time(9,45): return False
    opening=[b for b in session if local(b).time()<time(9,45)]
    return len(opening)>=2 and session[-1].close>max(b.high for b in opening) and session[-2].close<=max(b.high for b in opening)

def _gap(bars,fill=False):
    session,prior,local=_session(bars)
    if not prior or len(session)<2: return False
    prev=prior[-1].close; gap=session[0].open/prev-1; b=session[-1]
    return (gap<=-.01 and b.close>b.open and b.close<prev) if fill else (gap>=.01 and b.close>session[0].high and b.close>b.open)

def _squeeze(bars):
    c=[b.close for b in bars]; widths=[4*pstdev(c[i-20:i])/mean(c[i-20:i]) for i in range(len(c)-10,len(c))]; prev=c[-21:-1]
    return widths[-1]<mean(widths)*.8 and c[-1]>mean(prev)+2*pstdev(prev)

_EXTRA={'Opening range breakout':_opening,'Bollinger Band squeeze':_squeeze,'Gap and go':_gap,'Gap fill':lambda b:_gap(b,True)}
RULES.update({k:None for k in _EXTRA})
DEFERRED=[x for x in DEFERRED if x not in _EXTRA]
_old_signal=signal
def signal(name,bars):
    if len(bars)<30: return False
    if name in _EXTRA: return bool(_EXTRA[name](bars))
    return _old_signal(name,bars)
