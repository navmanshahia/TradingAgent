"""Real Chromium localhost smoke test; no external data or trading."""
import csv
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from dataclasses import asdict
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from nexus.market import fixture

def main():
    with tempfile.TemporaryDirectory() as td:
        path=Path(td); csvpath=path/'historical-fixture.csv'
        rows=[asdict(b) for b in fixture(n=65)]
        with csvpath.open('w',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=rows[0]);writer.writeheader();writer.writerows(rows)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        url=f'http://127.0.0.1:{port}'
        env=dict(os.environ,NEXUS_DB=str(path/'smoke.db'));env.pop('NEXUS_TOKEN',None)
        with (path/'server.log').open('w') as log:
            server=subprocess.Popen([sys.executable,'-m','uvicorn','nexus.api:app','--host','127.0.0.1','--port',str(port)],env=env,stdout=log,stderr=log)
            try:
                for _ in range(100):
                    try:
                        with urllib.request.urlopen(url+'/api/status',timeout=1) as response:
                            if response.status==200:break
                    except Exception:time.sleep(.2)
                else:raise RuntimeError('Local application did not start')
                with sync_playwright() as pw:
                    browser=pw.chromium.launch(headless=True)
                    page=browser.new_page(viewport={'width':1280,'height':900})
                    errors=[];page.on('pageerror',lambda exc:errors.append(str(exc)))
                    page.goto(url,wait_until='networkidle')
                    expect(page.locator('#metrics')).to_contain_text('Cash')
                    def nav(name):page.locator('#nav').get_by_role('button',name=name,exact=True).click()
                    nav('Historical research')
                    expect(page.locator('#histcandidates option')).to_have_count(20)
                    page.locator('#histsymbol').fill('AAPL');page.locator('#histsource').fill('Generated test fixture only')
                    page.locator('#histcsv').set_input_files(csvpath);page.locator('#histmode').select_option('single')
                    page.locator('#histsubmit').click()
                    expect(page.locator('#histmetrics')).to_contain_text('Research only')
                    expect(page.locator('#histhistory')).to_contain_text('AAPL')
                    nav('Historical paper trading')
                    expect(page.locator('#hpstrategy')).to_have_value('Trend continuation')
                    page.locator('#hpsymbol').fill('AAPL');page.locator('#hpsource').fill('Generated test fixture only')
                    page.locator('#hpcsv').set_input_files(csvpath);page.locator('#hpstart').click()
                    expect(page.locator('#hpinfo')).to_contain_text('0/65 bars')
                    page.get_by_role('button',name='Step one bar',exact=True).click()
                    expect(page.locator('#hpinfo')).to_contain_text('1/65 bars')
                    page.locator('#histpaper').get_by_role('button',name='Pause',exact=True).click()
                    expect(page.locator('#hpinfo')).to_contain_text('paused')
                    nav('Research scanner')
                    page.locator('#scansymbols').fill('AAPL');page.locator('#scansource').fill('Generated test fixture only')
                    page.locator('#scanasof').fill(rows[-1]['time']);page.locator('#scanfiles').set_input_files(csvpath)
                    page.locator('#scanstart').click()
                    expect(page.locator('#scanresults')).to_contain_text('AAPL')
                    nav('Risk & reconciliation')
                    expect(page.locator('#riskmetrics')).to_contain_text('PASS')
                    expect(page.locator('#riskhistory')).to_contain_text('AAPL')
                    nav('Shadow portfolios')
                    expect(page.locator('#slstrategies option')).to_have_count(20)
                    page.locator('#slsymbol').fill('AAPL');page.locator('#slsource').fill('Generated test fixture only')
                    page.locator('#slcsv').set_input_files(csvpath);page.locator('#slconsent').check();page.locator('#slstart').click()
                    expect(page.locator('#slinfo')).to_contain_text('0/65 bars')
                    page.get_by_role('button',name='Step all one bar',exact=True).click()
                    expect(page.locator('#slinfo')).to_contain_text('1/65 bars')
                    nav('Agent workers')
                    expect(page.locator('#aqstrategy')).to_have_value('Trend continuation')
                    page.locator('#aqsymbol').fill('AAPL');page.locator('#aqsource').fill('Generated test fixture only')
                    page.locator('#aqcsv').set_input_files(csvpath);page.locator('#aqstart').click()
                    expect(page.locator('#aqinfo')).to_contain_text('0/25 roles')
                    page.locator('#aqdrain').click()
                    expect(page.locator('#aqinfo')).to_contain_text('25/25 roles',timeout=20000)
                    nav('Strategy learning')
                    expect(page.locator('#learnhistory')).to_contain_text('No reviews yet')
                    nav('Portfolio scenarios')
                    expect(page.locator('#dispatchtable')).to_contain_text('No report deliveries recorded')
                    nav('CAD/USD paper ledger')
                    page.locator('#mcname').fill('Browser paper')
                    page.locator('#mccad').fill('8000');page.locator('#mcusd').fill('2000')
                    page.locator('#mcrate').fill('1.4');page.locator('#mctime').fill('2025-01-02T14:30:00+00:00');page.locator('#mcsource').fill('Fixture only')
                    page.locator('#mcstart').click()
                    expect(page.locator('#mcmetrics')).to_contain_text('PASS')
                    page.locator('#mcmarktime').fill('2025-01-02T14:31:00+00:00');page.locator('#mcmarkrate').fill('1.4');page.locator('#mcmarksource').fill('Fixture only')
                    page.locator('#mcmarkform').get_by_role('button',name='Commit marks').click()
                    expect(page.locator('#mcevents')).to_contain_text('MARK')
                    page.locator('#mcbuysymbol').fill('AAPL');page.locator('#mcbuyqty').fill('5');page.locator('#mcbuystop').fill('98');page.locator('#mcbuytarget').fill('104')
                    page.locator('#mcbuyform').get_by_role('button',name='Simulate buy').click()
                    expect(page.locator('#mclots')).to_contain_text('AAPL')
                    page.locator('#mcsellsymbol').fill('AAPL');page.locator('#mcsellqty').fill('2')
                    page.locator('#mcsellform').get_by_role('button',name='Simulate FIFO sell').click()
                    expect(page.locator('#mcevents')).to_contain_text('SELL')
                    expect(page.locator('#mcmetrics')).to_contain_text('PASS')
                    assert not errors,errors
                    browser.close()
                print('Chromium smoke passed: historical research, paper replay, scanner and reconciliation.')
            finally:
                server.terminate()
                try:server.wait(timeout=10)
                except subprocess.TimeoutExpired:server.kill();server.wait()
                if server.returncode not in (0,-15):print((path/'server.log').read_text())
if __name__=='__main__':main()
