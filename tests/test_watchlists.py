from datetime import datetime,timezone,timedelta
import pytest
from nexus.store import Store
from nexus.watchlists import Watchlists
from nexus.historical_paper import dump
from nexus.engine import Rejected

def test_cache_screen_missing_and_stale(tmp_path):
    s=Store(str(tmp_path/'watch.db'));w=Watchlists(s);r=w.save('US research',['MSFT','AAPL'],'5min','delayed')
    t=datetime(2025,1,2,16,0,tzinfo=timezone.utc)
    p={'id':'a','asof':t.isoformat(),'estimated_available_at':t.isoformat(),'fetched_at':t.isoformat(),'source':'fixture','freshness':'within configured age window','technical_signals':{'a':True,'b':False},'indicators':{'relative_volume':2,'close':100}}
    with s.tx() as c:
        c.execute('INSERT INTO watch_attempts VALUES(?,?,?,?,?,?,?)',('a','2025-01-02',t.timestamp(),'AAPL','5min','delayed','completed'))
        c.execute('INSERT INTO watch_snapshots VALUES(?,?,?,?,?)',('AAPL','5min','delayed',t.timestamp(),dump(p)))
    out=w.screen(r['id'],1,1.5,clock=t);assert out['passed']==1 and out['rows'][0]['symbol']=='AAPL'
    assert out['rows'][1]['status']=='missing'
    assert w.screen(r['id'],clock=t+timedelta(hours=1))['passed']==0
    with s.tx() as c:c.execute('INSERT INTO watch_attempts VALUES(?,?,?,?,?,?,?)',('b','2025-01-02',t.timestamp()+1,'AAPL','5min','delayed','failed'))
    assert w.screen(r['id'],clock=t+timedelta(seconds=1))['passed']==0
    w=Watchlists(Store(s.path));assert w.history()[0]['id']==r['id']
    w.remove(r['id']);assert not w.history()
    with pytest.raises(Rejected):w.screen(r['id'])
