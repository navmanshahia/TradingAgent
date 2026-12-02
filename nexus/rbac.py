"""Opt-in local multi-user role sessions. Explicit route policy; deny by default."""
import base64,hashlib,hmac,json,os,re,secrets,time
from pathlib import Path
from .auth import AuthError,AuthConfigError,RateLimit,code,sha
from .store import now
ROLES={'viewer','researcher','operator'}
def enabled():return bool(os.getenv('NEXUS_RBAC_FILE'))
def config():
    try:
        p=Path(os.environ['NEXUS_RBAC_FILE'])
        if p.stat().st_size>131072:raise ValueError()
        raw=json.loads(p.read_text(encoding='utf-8'))
        if not isinstance(raw,list) or not 1<=len(raw)<=50:raise ValueError()
        users={};keys=set();hashes=set()
        for item in raw:
            u=item['username'];role=item['role'];token=item['token_sha256'];seed=item['totp_secret'].strip().upper()
            key=base64.b32decode(seed+'='*((-len(seed))%8),casefold=True)
            if not re.fullmatch(r'[A-Za-z0-9_.-]{1,50}',u) or u in users or role not in ROLES or not re.fullmatch(r'[a-f0-9]{64}',token) or not 20<=len(key)<=64 or key in keys or token in hashes:raise ValueError()
            keys.add(key);hashes.add(token)
            fingerprint=hashlib.sha256((u+'\0'+role+'\0'+token).encode()+b'\0'+key).hexdigest()
            users[u]={'role':role,'token':token,'key':key,'fingerprint':fingerprint}
        if not any(v['role']=='operator' for v in users.values()):raise ValueError()
        return users
    except Exception:raise AuthConfigError('Invalid local RBAC configuration') from None

READ_EXACT={'/api/status','/api/bars','/api/report.csv','/api/tape','/api/research/history','/api/agents/history','/api/predictions','/api/providers','/api/autonomy','/api/paper/pending','/api/historical/strategies','/api/historical/history','/api/historical-paper','/api/reports/portfolio','/api/shadow','/api/learning/reviews','/api/agent-batches','/api/reports/dispatch-history','/api/market-watch/history','/api/ai/cloud/usage','/api/currency-ledger','/api/auth/whoami','/api/evolution','/api/portfolio-replay','/api/risk/global-exposure','/api/research-schedules','/api/forward-paper','/api/watchlists','/api/financial-feeds','/api/online-learning'}
READ_PREFIX=('/api/autonomy/','/api/historical/history/','/api/historical-paper/','/api/shadow/','/api/agent-batches/','/api/currency-ledger/','/api/evolution/','/api/portfolio-replay/','/api/forward-paper/','/api/financial-feeds/','/api/online-learning/')
RESEARCH_POST={'/api/evaluate','/api/backtest','/api/research/holdout','/api/research/tournament','/api/evidence/asof','/api/evidence/strategies','/api/historical/research','/api/scanner/research','/api/risk/scenario','/api/agent-batches/start','/api/learning/review','/api/evolution/start','/api/data-quality/audit','/api/market-analytics/chart','/api/market-analytics/options'}
def allowed(role,method,path):
    if role not in ROLES:return False
    if role=='operator':return True
    if method=='GET':
        return path in READ_EXACT or bool(re.fullmatch(r'/api/research-schedules/[a-f0-9]{32}/events',path)) or any(path.startswith(p) and '/' not in path[len(p):] and path[len(p):] for p in READ_PREFIX)
    if method=='POST' and path=='/api/auth/logout':return True
    if role=='researcher' and method=='POST':
        return path in RESEARCH_POST or bool(re.fullmatch(r'/api/watchlists/[a-f0-9]{32}/screen',path)) or bool(re.fullmatch(r'/api/agent-batches/[A-Za-z0-9_-]+/(drain|graph|dispatch)',path)) or bool(re.fullmatch(r'/api/evolution/[A-Za-z0-9_-]+/(train|evaluate|discard)',path))
    return False

class RoleSessions:
    def __init__(self,store):self.s=store
    def login(self,username,token,otp,*,clock=None):
        users=config();u=users.get(username);t=int(time.time() if clock is None else clock);bucket=t//300;counter=t//30
        # Compute both factors for unknown users as well; no username enumeration in response.
        candidate=u or {'token':'0'*64,'key':b'\0'*20,'role':'viewer','fingerprint':''}
        matches=[n for n in (counter-1,counter,counter+1) if n>=0 and hmac.compare_digest(code(candidate['key'],n),otp)] if re.fullmatch(r'[0-9]{6}',otp) else []
        correct=bool(u and hmac.compare_digest(sha(token),candidate['token']) and matches)
        session=secrets.token_urlsafe(32);reason=None;seed_id=hashlib.sha256(candidate['key']).hexdigest()
        with self.s.tx() as c:
            c.execute('DELETE FROM rbac_sessions WHERE expires<=?',(t,))
            c.execute('DELETE FROM rbac_rate WHERE bucket<?',(bucket-12,))
            # Global limit prevents unbounded guesses using arbitrary usernames.
            n=c.execute('SELECT attempts FROM rbac_rate WHERE bucket=?',(bucket,)).fetchone()
            if n and n[0]>=20:reason='rate'
            else:
                c.execute('INSERT INTO rbac_rate VALUES(?,1) ON CONFLICT(bucket) DO UPDATE SET attempts=attempts+1',(bucket,))
                prior=c.execute('SELECT counter FROM auth_totp WHERE seed_id=?',(seed_id,)).fetchone()
                if not correct or (prior and max(matches)<=prior[0]):reason='invalid'
                else:
                    c.execute('INSERT INTO auth_totp VALUES(?,?) ON CONFLICT(seed_id) DO UPDATE SET counter=excluded.counter',(seed_id,max(matches)))
                    c.execute('INSERT INTO rbac_sessions VALUES(?,?,?,?)',(sha(session),username,t+28800,candidate['fingerprint']))
            self.s.event(c,'rbac_login',{'user':username if u else 'unknown','outcome':reason or 'success'})
        if reason=='rate':raise RateLimit('Too many login attempts; retry after current five-minute window')
        if reason:raise AuthError('Unauthorized')
        return {'access_token':session,'token_type':'Bearer','expires_in':28800,'username':username,'role':candidate['role']}
    def principal(self,token,*,clock=None):
        if not token or len(token)>256:return None
        users=config();t=int(time.time() if clock is None else clock)
        with self.s.tx() as c:r=c.execute('SELECT * FROM rbac_sessions WHERE token_hash=?',(sha(token),)).fetchone()
        if not r or r['expires']<=t:return None
        u=users.get(r['username'])
        if not u or not hmac.compare_digest(u['fingerprint'],r['fingerprint']):return None
        return {'username':r['username'],'role':u['role']}
    def logout(self,token,principal):
        with self.s.tx() as c:
            c.execute('DELETE FROM rbac_sessions WHERE token_hash=?',(sha(token),));self.s.event(c,'rbac_logout',{'user':principal['username'],'outcome':'revoked'})
    def audit(self,principal,method,path,outcome):
        # No request body, query, token or secret. Use registered route template.
        with self.s.tx() as c:self.s.event(c,'rbac_access',{'user':principal['username'],'role':principal['role'],'method':method,'route':path,'outcome':outcome})
