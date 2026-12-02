"""Opt-in read-only sandbox SDK diagnostic, not an execution adapter.
Run only on the account owner's own machine. No credentials accepted over HTTP.
The official SDK defaults to production; override endpoint before creating TradeClient.
No account/order mutation methods are exposed by this module.
"""
import os, json
from .providers import ProviderUnavailable
HOST='api.sandbox.webull.com'

def inspect_sandbox(key,secret,account_id,*,api_factory=None,trade_factory=None):
    if not all((key,secret,account_id)): raise ProviderUnavailable('Set local sandbox credentials and exact sandbox account ID')
    if api_factory is None or trade_factory is None:
        try:
            from webull.core.client import ApiClient
            from webull.trade.trade_client import TradeClient
        except ImportError: raise ProviderUnavailable('Install the official Webull SDK locally first') from None
        api_factory,trade_factory=ApiClient,TradeClient
    try:
        client=api_factory(key,secret,'us'); client.add_endpoint('us',HOST); api=trade_factory(client).account_v2
        def body(response):
            if response.status_code!=200: raise ProviderUnavailable('Sandbox request failed: HTTP '+str(response.status_code))
            return response.json()
        accounts=body(api.get_account_list())
        if not isinstance(accounts,list): raise ProviderUnavailable('Unexpected sandbox account response')
        matches=[a for a in accounts if isinstance(a,dict) and a.get('account_id')==account_id]
        if len(matches)!=1 or matches[0].get('account_type')!='CASH': raise ProviderUnavailable('Exact sandbox CASH account not confirmed')
        balance=body(api.get_account_balance(account_id)); positions=body(api.get_account_position(account_id))
        return {'environment':'US SANDBOX READ ONLY','host':HOST,'account_type':'CASH','account_match':True,'balance':balance,'positions':positions,'order_execution':False}
    except ProviderUnavailable: raise
    except Exception: raise ProviderUnavailable('Sandbox SDK diagnostic failed; no fallback') from None

if __name__=='__main__':
    try:
        result=inspect_sandbox(os.getenv('WEBULL_SANDBOX_APP_KEY'),os.getenv('WEBULL_SANDBOX_APP_SECRET'),os.getenv('WEBULL_SANDBOX_ACCOUNT_ID'))
        print(json.dumps(result,indent=2))
    except ProviderUnavailable as e: raise SystemExit(str(e))
