"""Opt-in report dispatch with persistent daily at-most-once reservation.
Ambiguous transport failures never retry automatically; no network unless CLI invoked.
"""
import argparse,json,os,re
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
import httpx
from .reporting import portfolio_report,email_report
from .store import Store,now
from .historical_paper import dump

def telegram_report(result,*,client=None):
    token=os.getenv('NEXUS_TELEGRAM_TOKEN','');chat=os.getenv('NEXUS_TELEGRAM_CHAT','')
    if not re.fullmatch(r'\d{5,20}:[A-Za-z0-9_-]{20,100}',token) or not re.fullmatch(r'-?\d{1,20}',chat):raise ValueError('Configure Telegram bot token and numeric chat ID locally')
    lines=['QUANT NEXUS • Local paper report','Cash reconciliation: '+('PASS' if result['all_cash_reconciles'] else 'REVIEW'),'Entry gate: '+('HALTED' if result['halted'] else 'LOCAL PAPER')]
    for p in result['portfolios']:
        lines.append(f"{p['department']}: {p['currency']} {p['marked_or_proxy_equity_cents']/100:,.2f} equity / proxy; realized {p['realized_pnl_cents']/100:,.2f}")
    lines.append('Historical runs: '+str(len(result['historical_experiments'])))
    payload={'chat_id':chat,'text':'\n'.join(lines),'disable_web_page_preview':True}
    url='https://api.telegram.org/bot'+token+'/sendMessage'
    try:
        if client is None:
            with httpx.Client(timeout=20,follow_redirects=False,trust_env=False) as c:r=c.post(url,json=payload)
        else:r=client.post(url,json=payload)
        r.raise_for_status()
        if r.json().get('ok') is not True:raise RuntimeError('Telegram rejected report')
    except (httpx.HTTPError,ValueError,TypeError,KeyError):raise RuntimeError('Telegram delivery unconfirmed; inspect local configuration') from None
    return True

def dispatch_daily(store,channel,*,zone='America/Vancouver',hour=18,clock=None,sender=None):
    if channel not in ('email','telegram') or type(hour) is not int or not 0<=hour<=23:raise ValueError('Invalid reporting schedule')
    t=(clock or datetime.now(timezone.utc))
    if t.tzinfo is None:raise ValueError('Timezone-aware clock required')
    local=t.astimezone(ZoneInfo(zone));day=local.date().isoformat()
    if local.hour<hour:return {'state':'not due','channel':channel,'day':day}
    result=portfolio_report(store)
    # Reserve before sending: a crash/timeout leaves an uncertain state rather than resending.
    with store.tx() as c:
        old=c.execute('SELECT state FROM report_dispatch WHERE channel=? AND day=?',(channel,day)).fetchone()
        if old:return {'state':old[0],'channel':channel,'day':day,'duplicate_suppressed':True}
        c.execute('INSERT INTO report_dispatch VALUES(?,?,?,?,?)',(channel,day,'sending',now(),None))
    try:
        if sender is not None:sender(result)
        elif channel=='email':email_report(dump(result))
        else:telegram_report(result)
        state='sent';error=None
    except Exception as e:
        state='unconfirmed';error=type(e).__name__
    with store.tx() as c:c.execute('UPDATE report_dispatch SET state=?,error=? WHERE channel=? AND day=?',(state,error,channel,day))
    return {'state':state,'channel':channel,'day':day,'error':error}

def main():
    p=argparse.ArgumentParser(description='Run daily local report delivery check');p.add_argument('--db');p.add_argument('--channel',choices=['email','telegram'],required=True);p.add_argument('--zone',default='America/Vancouver');p.add_argument('--hour',type=int,default=18);a=p.parse_args()
    print(json.dumps(dispatch_daily(Store(a.db),a.channel,zone=a.zone,hour=a.hour)))
if __name__=='__main__':main()
