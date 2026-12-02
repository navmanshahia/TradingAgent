"""Run isolated container smoke and restore checks on disposable CI data."""
import json,os,subprocess,time,urllib.request
def run(*args):return subprocess.check_output(args,text=True)
def api(path,body=None):
    data=None if body is None else json.dumps(body).encode()
    req=urllib.request.Request('http://127.0.0.1:8000'+path,data=data,headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=10) as r:return json.load(r)
def main():
    run('docker','compose','up','-d','--build','nexus')
    try:
        for i in range(90):
            try:
                if api('/healthz')['status']=='ok':break
            except Exception:time.sleep(1)
        else:raise RuntimeError('Container not healthy')
        assert run('docker','compose','exec','-T','nexus','id','-u').strip()!='0'
        account=api('/api/currency-ledger/start',{'name':'Container fixture','initial_cash':{'CAD':8000,'USD':2000},'usd_cad':1.4,'asof':'2025-01-02T14:30:00+00:00','source':'CI fixture'})
        aid=account['id']
        api('/api/currency-ledger/'+aid+'/mark',{'oid':'mark-ci-001','asof':'2025-01-02T14:31:00+00:00','usd_cad':1.4,'source':'CI fixture','marks':[{'symbol':'AAPL','currency':'USD','sector':'Technology','price':100}]})
        api('/api/currency-ledger/'+aid+'/buy',{'oid':'buy-ci-0001','symbol':'AAPL','qty':5,'stop':98,'target':104})
        before=api('/api/currency-ledger/'+aid)
        assert before['reconciles'] and before['lots'][0]['qty']==5
        run('docker','compose','exec','-T','nexus','python','-m','nexus.backup','/data/restore-ci.sqlite3')
        restored=run('docker','compose','exec','-T','nexus','python','-c',"import json; from nexus.store import Store; from nexus.currency_ledger import CurrencyLedger; print(json.dumps(CurrencyLedger(Store('/data/restore-ci.sqlite3')).status("+repr(aid)+")))")
        assert json.loads(restored)==before
        run('docker','compose','restart','nexus')
        for i in range(60):
            try:
                assert api('/api/currency-ledger/'+aid)==before;break
            except (OSError,AssertionError):time.sleep(1)
        else:raise RuntimeError('Persisted account missing after restart')
        print('Container nonroot, loopback smoke, SQLite backup restore and restart persistence passed.')
    finally:
        subprocess.run(['docker','compose','logs','--tail','40'],check=False)
        subprocess.run(['docker','compose','down','-v'],check=False)
if __name__=='__main__':main()
