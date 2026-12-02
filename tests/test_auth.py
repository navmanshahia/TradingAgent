import base64
import pytest
from nexus.auth import Sessions,code,AuthError,RateLimit
from nexus.store import Store

KEY=b'12345678901234567890'
TOKEN='a'*40
def configure(monkeypatch):
    monkeypatch.setenv('NEXUS_SESSION_AUTH','1');monkeypatch.setenv('NEXUS_TOKEN',TOKEN);monkeypatch.setenv('NEXUS_TOTP_SECRET',base64.b32encode(KEY).decode())
def test_totp_sessions_replay_expiry_rotation(tmp_path,monkeypatch):
    configure(monkeypatch);s=Store(str(tmp_path/'x.db'));a=Sessions(s);t=1740000000
    otp=code(KEY,t//30);r=a.login(TOKEN,otp,clock=t);session=r['access_token']
    assert a.valid(session,clock=t+1) and not a.valid(TOKEN,clock=t)
    assert not a.valid(session,clock=t+28801)
    with pytest.raises(AuthError):a.login(TOKEN,otp,clock=t)
    monkeypatch.setenv('NEXUS_TOKEN','b'*40);assert not a.valid(session,clock=t)
    with s.tx() as c:assert session not in str([dict(x) for x in c.execute('SELECT * FROM auth_sessions')])
def test_rate_limit_persisted(tmp_path,monkeypatch):
    configure(monkeypatch);s=Store(str(tmp_path/'x.db'));a=Sessions(s);t=1740000000
    for _ in range(5):
        with pytest.raises(AuthError):a.login('wrong',code(KEY,t//30),clock=t)
    with pytest.raises(RateLimit):Sessions(Store(s.path)).login(TOKEN,code(KEY,t//30),clock=t)
def test_api_session_and_logout(tmp_path,monkeypatch):
    import importlib,time
    from fastapi.testclient import TestClient
    configure(monkeypatch);monkeypatch.setenv('NEXUS_DB',str(tmp_path/'api.db'))
    import nexus.api as a
    a=importlib.reload(a)
    with TestClient(a.app) as c:
        assert c.get('/api/auth/mode').json()['session_auth']
        assert c.get('/api/status',headers={'Authorization':'Bearer '+TOKEN}).status_code==401
        assert c.post('/api/auth/login',json={'token':TOKEN,'otp':code(KEY,int(time.time())//30)},headers={'Origin':'https://wrong.example'}).status_code==403
        r=c.post('/api/auth/login',json={'token':TOKEN,'otp':code(KEY,int(time.time())//30)})
        assert r.status_code==200,r.text
        assert r.headers['cache-control']=='no-store'
        h={'Authorization':'Bearer '+r.json()['access_token']}
        assert c.get('/api/status',headers=h).status_code==200
        assert c.post('/api/auth/logout',headers=h).json()['revoked']
        assert c.get('/api/status',headers=h).status_code==401


def test_nonascii_otp_rejected(tmp_path,monkeypatch):
    configure(monkeypatch);a=Sessions(Store(str(tmp_path/'unicode.db')))
    with pytest.raises(AuthError):a.login(TOKEN,'１２３４５６',clock=1740000000)
