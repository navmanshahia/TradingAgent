"""Isolated no-credential end-to-end demonstration; never touches existing portfolios."""
import tempfile,json
from pathlib import Path
from .autonomy import Autonomous
from .store import Store

def main():
    with tempfile.TemporaryDirectory() as d:
        s=Store(str(Path(d)/'demo.db')); a=Autonomous(s); r=a.start(mode='autonomous',experimental=True,total=160)['run']
        for i in range(161):
            if i==60: a=Autonomous(Store(s.path)) # persisted restart
            a.step(r['id'])
        result=a.status(r['id']); orders=result['orders']; sells=[x for x in orders if x['side']=='SELL']; cash=next(x['cash'] for x in s.rows('portfolios') if x['name']==r['department'])
        assert result['run']['state']=='completed' and sells and len(result['learning'])>0
        assert cash==1000000+sum(x['pnl'] for x in sells)
        print(json.dumps({'source':'SYNTHETIC ONLY','state':result['run']['state'],'bars':result['run']['cursor'],'agent_roles_executed':len({x['agent'] for x in result['task_counts']}),'task_count':sum(x['tasks'] for x in result['task_counts']),'buys':len(orders)-len(sells),'sells':len(sells),'exit_reasons':[x['reason'] for x in sells],'ledger_cash_usd':cash/100,'realized_pnl_usd':sum(x['pnl'] for x in sells)/100,'shadow_comparisons':len(result['shadows']),'learning_proposals':result['learning'],'paid_ai_cost_usd':0,'market_validated':False},indent=2))
if __name__=='__main__': main()
