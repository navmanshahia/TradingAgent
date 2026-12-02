import json,hashlib,base64,time
import pytest
from nexus.auth import code,AuthError
from nexus.rbac import RoleSessions,allowed
from nexus.store import Store
def configure(tmp_path,monkeypatch):
    users=[]
    for i,role in enumerate(('viewer','researcher','operator')):
        secret=bytes([i+1])*20;token=chr(97+i)*40
        users.append({'username':role,'role':role,'token_sha256':hashlib.sha256(token.encode()).hexdigest(),'totp_secret':base64.b32encode(secret).decode()})
    p=tmp_path/'users.json';p.write_text(json.dumps(users));monkeypatch.setenv('NEXUS_RBAC_FILE',str(p))
    return p,users
def test_roles_rotate_and_revoke(tmp_path,monkeypatch):
    p,users=configure(tmp_path,monkeypatch);a=RoleSessions(Store(str(tmp_path/'x.db')));t=1740000000
    r=a.login('viewer','a'*40,code(bytes([1])*20,t//30),clock=t)
    principal=a.principal(r['access_token'],clock=t)
    assert principal=={'username':'viewer','role':'viewer'}
    assert allowed('viewer','GET','/api/status') and not allowed('viewer','POST','/api/buy')
    assert not allowed('viewer','GET','/api/providers/daily/AAPL')
    assert allowed('researcher','POST','/api/backtest') and not allowed('researcher','POST','/api/ai/cloud/advisory')
    with pytest.raises(AuthError):a.login('viewer','a'*40,code(bytes([1])*20,t//30),clock=t)
    users[0]['role']='researcher';p.write_text(json.dumps(users))
    assert a.principal(r['access_token'],clock=t) is None
def test_api_rbac(tmp_path,monkeypatch):
    import importlib
    from fastapi.testclient import TestClient
    configure(tmp_path,monkeypatch);monkeypatch.setenv('NEXUS_DB',str(tmp_path/'api.db'))
    import nexus.api as a
    a=importlib.reload(a)
    with TestClient(a.app) as c:
        assert c.get('/api/status').status_code==401
        assert c.get('/api/auth/mode').json()['rbac']
        def login(i,name):
            r=c.post('/api/auth/login',json={'username':name,'token':chr(97+i)*40,'otp':code(bytes([i+1])*20,int(time.time())//30)})
            assert r.status_code==200,r.text
            return {'Authorization':'Bearer '+r.json()['access_token']}
        v=login(0,'viewer');q=login(1,'researcher');o=login(2,'operator')
        assert c.get('/api/status',headers=v).status_code==200
        assert c.post('/api/halt',headers=v,json={'enabled':True}).status_code==403
        assert c.post('/api/backtest',headers=q,json={}).status_code==200
        assert c.post('/api/halt',headers=q,json={'enabled':True}).status_code==403
        assert c.post('/api/halt',headers=o,json={'enabled':True}).status_code==200
        assert c.get('/api/auth/audit',headers=v).status_code==403
        assert any('denied' in x['payload'] for x in c.get('/api/auth/audit',headers=o).json())
        assert c.post('/api/auth/logout',headers=v).json()['revoked']
        assert c.get('/api/status',headers=v).status_code==401
