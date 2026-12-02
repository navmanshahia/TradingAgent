"""Optional single-operator local token + TOTP sessions. Not public-hosting identity."""
import base64,hashlib,hmac,os,secrets,struct,time,re
from .store import now

class AuthError(ValueError):pass
class AuthConfigError(AuthError):pass
class RateLimit(AuthError):pass

def enabled():return os.getenv('NEXUS_SESSION_AUTH')=='1'
def config():
    token=os.getenv('NEXUS_TOKEN','')
    seed=os.getenv('NEXUS_TOTP_SECRET','').strip().upper()
    try:key=base64.b32decode(seed+'='*((-len(seed))%8),casefold=True)
    except Exception:raise AuthConfigError('Invalid local session configuration') from None
    if len(token)<32 or len(token)>256 or len(key)<20 or len(key)>64:raise AuthConfigError('Configure a high-entropy token and at least 20-byte TOTP secret locally')
    return token,key

def code(key,counter):
    digest=hmac.new(key,struct.pack('>Q',counter),hashlib.sha1).digest()
    offset=digest[-1]&15;value=struct.unpack('>I',digest[offset:offset+4])[0]&0x7fffffff
    return f'{value%1000000:06d}'
def sha(value):return hashlib.sha256(value.encode()).hexdigest()
class Sessions:
    def __init__(self,store):self.s=store
    def login(self,token,otp,*,clock=None):
        if not enabled():raise AuthConfigError('Optional session mode is disabled')
        secret,key=config();t=int(time.time() if clock is None else clock);counter=t//30;bucket=t//300
        matches=[n for n in (counter-1,counter,counter+1) if n>=0 and hmac.compare_digest(code(key,n),otp)] if re.fullmatch(r'[0-9]{6}',otp) else []
        correct=hmac.compare_digest(token.encode(),secret.encode()) and bool(re.fullmatch(r'[0-9]{6}',otp)) and bool(matches)
        seed_id=hashlib.sha256(key).hexdigest();session=secrets.token_urlsafe(32);reason=None
        with self.s.tx() as c:
            c.execute('DELETE FROM auth_rate WHERE bucket<?',(bucket-12,))
            c.execute('DELETE FROM auth_sessions WHERE expires<=?',(t,))
            n=c.execute('SELECT attempts FROM auth_rate WHERE bucket=?',(bucket,)).fetchone()
            if n and n[0]>=5:reason='rate'
            else:
                c.execute('INSERT INTO auth_rate VALUES(?,1) ON CONFLICT(bucket) DO UPDATE SET attempts=attempts+1',(bucket,))
                last=c.execute('SELECT counter FROM auth_totp WHERE seed_id=?',(seed_id,)).fetchone()
                if not correct or (last and max(matches)<=last[0]):reason='invalid'
                else:
                    c.execute('INSERT INTO auth_totp VALUES(?,?) ON CONFLICT(seed_id) DO UPDATE SET counter=excluded.counter',(seed_id,max(matches)))
                    config_id=hashlib.sha256(secret.encode()+b'\0'+key).hexdigest()
                    c.execute('INSERT INTO auth_sessions VALUES(?,?,?)',(sha(session),t+28800,config_id))
            self.s.event(c,'auth_login',{'outcome':reason or 'success'})
        if reason=='rate':raise RateLimit('Too many login attempts; retry after current five-minute window')
        if reason:raise AuthError('Unauthorized')
        return {'access_token':session,'token_type':'Bearer','expires_in':28800}
    def valid(self,token,*,clock=None):
        if not enabled() or not token or len(token)>256:return False
        secret,key=config();config_id=hashlib.sha256(secret.encode()+b'\0'+key).hexdigest();t=int(time.time() if clock is None else clock)
        with self.s.tx() as c:
            r=c.execute('SELECT expires,config_id FROM auth_sessions WHERE token_hash=?',(sha(token),)).fetchone()
            return bool(r and r['expires']>t and hmac.compare_digest(r['config_id'],config_id))
    def logout(self,token):
        with self.s.tx() as c:
            c.execute('DELETE FROM auth_sessions WHERE token_hash=?',(sha(token),));self.s.event(c,'auth_logout',{'outcome':'revoked'})
