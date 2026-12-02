"""Read-only portfolio and research reporting; no external dispatch by default."""
import json
from .engine import equity_snapshot
from .store import now

def portfolio_report(store):
    with store.tx() as c:
        snap=equity_snapshot(c)
        portfolios=[]
        for p in c.execute('SELECT * FROM portfolios ORDER BY name'):
            name=p['name'];orders=list(c.execute('SELECT * FROM orders WHERE department=?',(name,)))
            sells=[o for o in orders if o['side']=='SELL']
            reserved=c.execute("SELECT COALESCE(SUM(reserved),0),COALESCE(SUM(reserved_risk),0) FROM pending_orders WHERE department=? AND state='open'",(name,)).fetchone()
            positions=list(c.execute('SELECT * FROM positions WHERE department=?',(name,)))
            ledger_cash=p['initial']+sum((o['price']*o['qty']-o['fee']) if o['side']=='SELL' else -(o['price']*o['qty']+o['fee']) for o in orders)
            wins=[o for o in sells if o['pnl']>0];losses=[o for o in sells if o['pnl']<0]
            portfolios.append({'department':name,'currency':p['currency'],'initial_cents':p['initial'],
              'cash_cents':p['cash'],'marked_or_proxy_equity_cents':snap[name]['equity'],
              'fully_marked':snap[name]['fully_marked'],'reserved_cents':reserved[0],
              'reserved_risk_cents':reserved[1],'open_positions':len(positions),
              'planned_open_risk_cents':sum(max(0,x['entry']-x['stop'])*x['qty']+200 for x in positions),
              'realized_pnl_cents':sum(o['pnl'] for o in sells),
              'closed_trades':len(sells),'win_rate':len(wins)/len(sells) if sells else None,
              'profit_factor':sum(o['pnl'] for o in wins)/-sum(o['pnl'] for o in losses) if losses else None,
              'cash_reconciles':ledger_cash==p['cash'],'cash_difference_cents':p['cash']-ledger_cash})
        runs=[]
        for r in c.execute('SELECT meta,state FROM historical_paper ORDER BY created DESC LIMIT 50'):
            m=json.loads(r['meta']);s=json.loads(r['state']);runs.append({'id':m['id'],'symbol':m['symbol'],'currency':m['currency'],'state':s['state'],'cursor':s['cursor'],'bars':m['bars'],'equity_cents':s['equity_cents'],'closed_trades':len(s['trades']),'realized_pnl_cents':sum(t['pnl_cents'] for t in s['trades'])})
        return {'generated_at':now(),'environment':'LOCAL PAPER ONLY','portfolios':portfolios,
                'historical_experiments':runs,'all_cash_reconciles':all(p['cash_reconciles'] for p in portfolios),
                'halted':c.execute("SELECT value FROM settings WHERE key='halt'").fetchone()[0]=='true',
                'warning':'Unmarked equity is a cost-basis proxy. Historical experiments are not aggregated across currencies or combined with the main portfolios.'}

def email_report(result,*,smtp_factory=None):
    """Explicit opt-in CLI delivery; no network in normal reporting."""
    import os,ssl,smtplib
    from email.message import EmailMessage
    host=os.getenv('NEXUS_SMTP_HOST');user=os.getenv('NEXUS_SMTP_USER');password=os.getenv('NEXUS_SMTP_PASSWORD')
    sender=os.getenv('NEXUS_REPORT_FROM');recipient=os.getenv('NEXUS_REPORT_TO')
    if not all((host,user,password,sender,recipient)):raise ValueError('Configure SMTP host, user, password, sender and recipient locally')
    if any('\n' in x or '\r' in x for x in (host,user,sender,recipient)):raise ValueError('Invalid SMTP configuration')
    port=int(os.getenv('NEXUS_SMTP_PORT','465'))
    if not 1<=port<=65535:raise ValueError('Invalid SMTP port')
    message=EmailMessage();message['Subject']='QUANT NEXUS paper portfolio report';message['From']=sender;message['To']=recipient
    message.set_content('Local paper-only report attached. Unmarked equity may be a cost-basis proxy; not a market-performance claim.')
    message.add_attachment(result.encode('utf-8'),maintype='application',subtype='json',filename='nexus-report.json')
    factory=smtp_factory or smtplib.SMTP_SSL
    with factory(host,port,timeout=20,context=ssl.create_default_context()) as server:
        server.login(user,password);server.send_message(message)

def main():
    import argparse
    from pathlib import Path
    from .store import Store
    p=argparse.ArgumentParser(description='Export a local QUANT NEXUS report');p.add_argument('--db');p.add_argument('--output');p.add_argument('--email',action='store_true',help='Send explicitly configured TLS SMTP report');a=p.parse_args()
    result=json.dumps(portfolio_report(Store(a.db)),indent=2,allow_nan=False)
    if a.output:
        path=Path(a.output)
        with path.open('x',encoding='utf-8') as f:f.write(result+'\n')
    elif not a.email:print(result)
    if a.email:email_report(result)
if __name__=='__main__': main()
