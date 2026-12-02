"""Optional conservative T+1 cash availability model for North American shares.
Currency-to-exchange mapping is an explicit account assumption, not listing metadata.
No broker settlement, tax, clearing, holiday exception or margin model.
"""
from datetime import date,timedelta
from functools import lru_cache
from .engine import Rejected

@lru_cache(maxsize=16)
def calendar(exchange,year):
    try:import exchange_calendars as xc
    except ImportError:raise Rejected('Install requirements-market-quality.txt for T+1 settlement') from None
    return xc.get_calendar(exchange,start=str(date(year,1,1)-timedelta(days=14)),end=str(date(year+1,1,1)+timedelta(days=14)))

def due_date(currency,day):
    d=date.fromisoformat(day);cal=calendar({'CAD':'XTSE','USD':'XNYS'}[currency],d.year)
    try:session=cal.date_to_session(day,direction='none');return cal.next_session(session).date().isoformat()
    except (ValueError,KeyError):raise Rejected('Trade date must be a supported exchange session') from None

def locked(s,currency):
    return sum(x['cents'] for x in s.get('unsettled',[]) if x['currency']==currency)

def available(s,currency):
    return s['cash'][currency]-locked(s,currency)-sum(x['reserved'] for x in s['pending'].values() if x['currency']==currency)

def credit(s,currency,cents):
    if cents>0 and s['settlement_mode']=='t1':
        due=due_date(currency,s['day'])
        s['unsettled'].append({'currency':currency,'cents':cents,'trade_day':s['day'],'due_day':due})
        return due
    return None

def release(s,day):
    matured=[x for x in s['unsettled'] if x['due_day']<=day]
    s['unsettled']=[x for x in s['unsettled'] if x['due_day']>day]
    return matured
