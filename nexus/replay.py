from .market import validate,indicators
from .strategies import signal,RULES
from .engine import size_order
from statistics import mean

def backtest(bars,strategy='EMA crossover',initial=10000,slippage_bps=5,fee=1,max_hold=30,*,signal_fn=None,replay_risk=False,atr_multiplier=1.5,reward_risk=2,max_gap_pct=None,prior_volume_fraction=None):
    validate(bars)
    if signal_fn is None and strategy not in RULES: raise ValueError('Strategy not implemented')
    if not 1<=initial<=100_000_000 or not 0<=slippage_bps<=100 or not 0<=fee<=100 or max_hold<1: raise ValueError('Invalid assumptions')
    if not .5<=atr_multiplier<=4 or not 2<=reward_risk<=5 or (max_gap_pct is not None and not 0<max_gap_pct<=.10) or (prior_volume_fraction is not None and not 0<prior_volume_fraction<=.10):raise ValueError('Invalid strategy execution parameters')
    cash=round(initial*100); initial_c=cash; pos=None; pending=None; trades=[]; curve=[]; slip=slippage_bps/10000; f=round(fee*100)
    from .engine import exchange_day
    day=None; day_base=peak=initial_c; daily_blocks=drawdown_blocks=0
    for i,b in enumerate(bars):
        new_day=exchange_day(b.time)
        prior_equity=round(curve[-1]['value']*100) if curve else initial_c
        if day!=new_day: day=new_day; day_base=prior_equity
        peak=max(peak,prior_equity)
        daily_block=replay_risk and prior_equity<=day_base*.98
        drawdown_block=replay_risk and prior_equity<=peak*.90
        if daily_block or drawdown_block:
            pending=None; daily_blocks+=int(daily_block); drawdown_blocks+=int(drawdown_block)
        if pending and not pos:
            e=round(b.open*(1+slip)*100); distance,reference=pending; s=e-distance; t=e+round(reward_risk*distance); q=size_order(cash,cash,e,s,f)
            if max_gap_pct is not None and abs(e-reference)>max(1,round(reference*max_gap_pct)):q=0
            if prior_volume_fraction is not None:q=min(q,int(bars[i-1].volume*prior_volume_fraction)) if i else 0
            if q>0: pos=(e,s,t,q,i); cash-=e*q+f
            pending=None
        if pos:
            e,s,t,q,start=pos; o,h,l=[round(x*100) for x in (b.open,b.high,b.low)]; exitp=None; why=''
            if o<=s: exitp=o; why='gap stop'
            elif l<=s: exitp=s; why='stop (conservative intrabar priority)'
            elif o>=t: exitp=t; why='target'
            elif h>=t: exitp=t; why='target'
            elif i-start>=max_hold or i==len(bars)-1: exitp=round(b.close*100); why='time/end exit'
            if exitp is not None:
                # Sell limit at target does not receive adverse slippage below limit.
                x=exitp if why=='target' else max(1,round(exitp*(1-slip))); pnl=(x-e)*q-2*f; cash+=x*q-f; trades.append(dict(entry_time=bars[start].time,exit_time=b.time,entry=e/100,exit=x/100,quantity=q,pnl=pnl/100,reason=why)); pos=None
        if i>=29 and i<len(bars)-1 and not pos and not daily_block and not drawdown_block and (signal_fn(bars[:i+1]) if signal_fn else signal(strategy,bars[:i+1])): pending=(max(1,round(indicators(bars[:i+1])['atr']*atr_multiplier*100)),round(b.close*100))
        curve.append({'time':b.time,'value':(cash+(pos[3]*round(b.close*100) if pos else 0))/100})
    peak=initial; dd=0
    for x in curve: peak=max(peak,x['value']); dd=max(dd,(peak-x['value'])/peak)
    wins=[x['pnl'] for x in trades if x['pnl']>0]; losses=[-x['pnl'] for x in trades if x['pnl']<0]
    return dict(strategy=strategy,version='0.2',initial=initial,final=cash/100,pnl=(cash-initial_c)/100,trades=trades,curve=curve,win_rate=len(wins)/len(trades) if trades else None,profit_factor=sum(wins)/sum(losses) if losses else None,max_drawdown=dd,expectancy=mean([x['pnl'] for x in trades]) if trades else None,assumptions={'slippage_bps':slippage_bps,'fee':fee,'next_bar_entry':True,'intrabar_stop_first':True,'max_hold_bars':max_hold,'replay_risk':replay_risk,'daily_blocked_bars':daily_blocks,'drawdown_blocked_bars':drawdown_blocks,'atr_multiplier':atr_multiplier,'reward_risk':reward_risk,'max_gap_fraction':max_gap_pct,'prior_volume_fraction':prior_volume_fraction})
