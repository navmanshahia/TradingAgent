"""Regular-session intraday import audit. No data acquisition or invented adjustments."""
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo
from importlib.metadata import version
from dataclasses import asdict
from .market import load_csv
from .historical_paper import digest,utc
from .providers import ProviderUnavailable

EXCHANGES={'XNYS','XTSE'}
INTERVALS={1,5,15,30,60}
def audit(csv_text,source,exchange,interval_minutes,timestamp_label='open',adjustment_policy='unknown',corporate_action_source=''):
    if exchange not in EXCHANGES or type(interval_minutes) is not int or interval_minutes not in INTERVALS or timestamp_label not in ('open','close'):raise ValueError('Choose supported exchange, full-bar interval and timestamp label')
    if not source.strip() or len(source)>1000 or adjustment_policy not in ('unknown','raw','provider_adjusted') or len(corporate_action_source)>1000:raise ValueError('Explicit provenance and adjustment policy required')
    if adjustment_policy=='provider_adjusted' and not corporate_action_source.strip():raise ValueError('Document the claimed provider adjustment source')
    bars=load_csv(csv_text);times=[datetime.fromisoformat(b.time.replace('Z','+00:00')).astimezone(timezone.utc) for b in bars]
    if times[-1]>datetime.now(timezone.utc):raise ValueError('Future bars prohibited')
    tz=ZoneInfo('America/New_York');first=times[0].astimezone(tz).date();last=times[-1].astimezone(tz).date()
    if (last-first).days>366:raise ValueError('Audit at most one calendar year')
    try:import exchange_calendars as xc
    except ImportError:raise ProviderUnavailable('Install requirements-market-quality.txt to enable exchange-session audit') from None
    try:
        calendar=xc.get_calendar(exchange,start=str(first-timedelta(days=7)),end=str(last+timedelta(days=7)))
        sessions=calendar.sessions_in_range(str(first),str(last))
        expected=set();session_count=len(sessions);width=timedelta(minutes=interval_minutes)
        for day in sessions:
            o=calendar.session_open(day).to_pydatetime().astimezone(timezone.utc);c=calendar.session_close(day).to_pydatetime().astimezone(timezone.utc)
            t=o
            # Only complete regular-session bars; a partial final interval is not accepted.
            while t+width<=c:
                label=t if timestamp_label=='open' else t+width
                if times[0]<=label<=times[-1]:expected.add(label)
                t+=width
    except Exception as exc:raise ValueError('Exchange calendar unavailable for requested dates') from None
    actual=set(times);missing=sorted(expected-actual);unexpected=sorted(actual-expected)
    jumps=[{'asof':utc(q.time),'previous_close':p.close,'open':q.open,'absolute_open_gap_fraction':abs(q.open/p.close-1)} for p,q in zip(bars,bars[1:]) if abs(q.open/p.close-1)>=.25]
    issues=[]
    if missing:issues.append('Missing regular-session full bars within observed span')
    if unexpected:issues.append('Out-of-session or misaligned bar timestamps')
    if timestamp_label=='open' and times[-1]+width>datetime.now(timezone.utc):issues.append('Last bar may not yet be complete')
    if any(b.volume==0 for b in bars):issues.append('Zero-volume bars require review')
    if jumps:issues.append('Large price discontinuities; possible corporate actions or errors')
    if adjustment_policy=='unknown':issues.append('Corporate-action adjustment policy unknown')
    return {'source':source,'exchange':exchange,'calendar_library_version':version('exchange-calendars'),'interval_minutes':interval_minutes,'timestamp_label':timestamp_label,'first':times[0].isoformat(),'last':times[-1].isoformat(),'bar_count':len(bars),'sessions':session_count,'expected_full_bars_in_observed_span':len(expected),'missing_count':len(missing),'unexpected_count':len(unexpected),'missing_sample':[t.isoformat() for t in missing[:50]],'unexpected_sample':[t.isoformat() for t in unexpected[:50]],'zero_volume_count':sum(b.volume==0 for b in bars),'large_gap_count':len(jumps),'large_gap_sample':jumps[:50],'data_sha256':digest([asdict(b)|{'time':utc(b.time)} for b in bars]),'adjustment_policy':adjustment_policy,'corporate_action_source':corporate_action_source,'calendar_pass':not missing and not unexpected and bool(expected) and not (timestamp_label=='open' and times[-1]+width>datetime.now(timezone.utc)),'issues':issues,'market_validated':False,'authorization':False,'warning':'Calendar library is a schedule reference, not proof of actual exchange trading or provider entitlement. Only the observed span is checked; no missing leading/trailing data is inferred. No corporate actions independently verified or prices adjusted.'}
