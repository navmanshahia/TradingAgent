"""Browser smoke of native Next routes against the actual local FastAPI server."""
import os,sys,tempfile,subprocess,time,socket,json,urllib.request,urllib.error,csv
from pathlib import Path
from dataclasses import asdict
from playwright.sync_api import sync_playwright,expect
from nexus.market import fixture
from contextlib import ExitStack

ROOT=Path(__file__).resolve().parents[1]
def port():
    with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]
def wait(url):
    for _ in range(120):
        try:
            with urllib.request.urlopen(url,timeout=2) as r:
                if r.status==200:return
        except OSError:time.sleep(.5)
    raise RuntimeError('Server not ready: '+url)
def stop(p):
    p.terminate()
    try:p.wait(timeout=10)
    except subprocess.TimeoutExpired:p.kill();p.wait()
def main():
    with tempfile.TemporaryDirectory() as d,ExitStack() as stack:
        d=Path(d);bp=port();fp=port()
        backend=f'http://127.0.0.1:{bp}';frontend=f'http://127.0.0.1:{fp}'
        env=dict(os.environ,NEXUS_DB=str(d/'next-smoke.sqlite3'),NEXUS_TOKEN='local-fixture-token')
        env.pop('NEXUS_RBAC_FILE',None);env.pop('NEXUS_SESSION_AUTH',None)
        b=stack.enter_context((d/'backend.log').open('w'));f=stack.enter_context((d/'frontend.log').open('w'))
        p=subprocess.Popen([sys.executable,'-m','uvicorn','nexus.api:app','--host','127.0.0.1','--port',str(bp)],cwd=ROOT,env=env,stdout=b,stderr=b)
        stack.callback(stop,p)
        n=subprocess.Popen(['npm','run','start','--','--port',str(fp)],cwd=ROOT/'next-ui',env=dict(os.environ,NEXUS_API_ORIGIN=backend),stdout=f,stderr=f)
        stack.callback(stop,n)
        try:
            wait(backend+'/healthz');wait(frontend+'/overview')
            for path in ('/backend/api/status','/backend/api/auth/mode'):
                req=urllib.request.Request(frontend+path,headers={'Origin':'https://foreign.invalid'})
                try:urllib.request.urlopen(req,timeout=5);raise AssertionError('Foreign origin allowed')
                except urllib.error.HTTPError as e:assert e.code==403
            with sync_playwright() as pw:
                browser=pw.chromium.launch(headless=True)
                page=browser.new_page(viewport={'width':1440,'height':1000})
                errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                page.goto(frontend+'/overview',wait_until='networkidle')
                expect(page.get_by_role('heading',name='Command center')).to_be_visible()
                page.locator('.auth summary').click()
                page.locator('input[name="token"]').fill('local-fixture-token')
                page.get_by_role('button',name='Authenticate',exact=True).click()
                expect(page.get_by_text('operator',exact=True)).to_be_visible()
                expect(page.get_by_text('Scalping',exact=True).first).to_be_visible()
                page.get_by_role('link',name='CAD / USD ledger',exact=True).click()
                expect(page.get_by_role('heading',name='CAD / USD ledger')).to_be_visible()
                section=page.locator('section.action').filter(has=page.get_by_role('heading',name='Create currency account',exact=True))
                section.get_by_label('Name',exact=False).fill('Native frontend test')
                section.get_by_label('Initial Cash',exact=False).fill('{"CAD":8000,"USD":2000}')
                section.get_by_label('Usd Cad',exact=False).fill('1.4')
                section.get_by_label('Asof',exact=False).fill('2025-01-02T14:30:00+00:00')
                section.get_by_label('Source',exact=False).fill('Fixture only')
                section.get_by_role('button',name='Run create currency account',exact=True).click()
                expect(section.locator('.output')).to_contain_text('Native frontend test',timeout=20000)
                expect(section.locator('.output')).to_contain_text('Reconciles')
                page.get_by_role('link',name='Strategy lab',exact=True).click()
                section=page.locator('section.action').filter(has=page.get_by_role('heading',name='Backtest',exact=True))
                section.get_by_role('button',name='Run backtest',exact=True).click()
                expect(section.locator('.output')).to_contain_text('Pnl',timeout=20000)
                expect(section.get_by_role('img',name='Research equity curve')).to_be_visible()
                page.get_by_role('link',name='Paper terminal',exact=True).click()
                section=page.locator('section.action').filter(has=page.get_by_role('heading',name='Chart imported OHLCV',exact=True))
                section.get_by_label('Symbol',exact=False).fill('AAPL')
                section.get_by_label('Source',exact=False).fill('Generated chart fixture')
                rows=[asdict(b) for b in fixture('AAPL',65)]
                import io
                buf=io.StringIO();w=csv.DictWriter(buf,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
                section.locator('textarea').fill(buf.getvalue())
                section.get_by_role('button',name='Run chart imported ohlcv',exact=True).click()
                expect(section.get_by_role('img',name='OHLCV candlestick chart')).to_be_visible(timeout=20000)
                section.get_by_label('Bars displayed').select_option('30')
                expect(section.locator('figcaption')).to_contain_text('36–65 of 65')
                assert page.locator('.nav-group a').count()==21
                assert not errors,errors
                browser.close()
            print('Native Next.js authentication, navigation, currency account and backtest verified.')
        except Exception:
            print((d/'frontend.log').read_text());print((d/'backend.log').read_text());raise
if __name__=='__main__':main()
