import os, time, json, secrets, tempfile, subprocess, fcntl, urllib.request as u, urllib.parse as url, yaml
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from pools import SERVICES,normalize,ident,publish,current_base,due,record,rank
import re, http.cookiejar
from formats import parse_payload, singbox_outbound
TARGETS={'base':('https://www.gstatic.com/generate_204',204),'youtube':('https://www.youtube.com/generate_204',204),'spotify':('https://open.spotify.com/',200),'chatgpt':('https://chatgpt.com/',200),'gemini':('https://gemini.google.com/',200),'claude':('https://claude.ai/robots.txt',200)}
class NoRedirect(u.HTTPRedirectHandler):
    def redirect_request(self,*args):return None
op=u.build_opener(u.ProxyHandler({}),NoRedirect())

def atomic(file,obj):
    with tempfile.NamedTemporaryFile('w',dir=file.parent,delete=False,encoding='utf-8') as f:
        json.dump(obj,f,separators=(',',':'),ensure_ascii=False);f.flush();os.fsync(f.fileno())
    os.replace(f.name,file)

def entries(raw,sid):
    if len(raw)>4194304:raise ValueError('large source')
    if any(isinstance(t,(yaml.tokens.AliasToken,yaml.tokens.AnchorToken)) for t in yaml.scan(raw)):raise ValueError('yaml references')
    data=parse_payload(raw);out={}
    if not isinstance(data,list) or len(data)>5000:raise ValueError('source size')
    for item in data:
        try:
            p=dict(item);name=str(p.pop('name','')) or 'Node'
            normalize(dict(p,name='Lab'))
            region=next((k for k,pat in [('HK','香港|🇭🇰|Hong Kong|\\bHK\\b'),('JP','日本|🇯🇵|Japan|\\bJP\\b'),('US','美国|美國|🇺🇸|United States|\\bUS\\b'),('SG','新加坡|🇸🇬|Singapore|\\bSG\\b')] if re.search(pat,name,re.I)),'')
            p['name']=name
            out[ident([sid,p])]=(sid,p,region)
        except (TypeError,ValueError,AttributeError,KeyError):continue
    if not out:raise ValueError('empty source')
    return out

def fetch(addr):
    a=url.urlsplit(addr)
    if a.scheme!='https' or not a.hostname or a.username or a.fragment:raise ValueError('trusted HTTPS URL required')
    import ipaddress, socket, http.client, ssl
    if a.port not in (443,None) or a.username is not None or a.path.startswith('/sub/v1/'):
        raise ValueError('invalid source')
    # Pin the checked address for the TCP connection; retain TLS host validation.
    ips=[ipaddress.ip_address(x[4][0]) for x in socket.getaddrinfo(a.hostname,443,socket.AF_INET,socket.SOCK_STREAM)]
    if not ips or any(not i.is_global or i.is_multicast or i.is_reserved for i in ips):
        raise ValueError('public host required')
    conn=http.client.HTTPSConnection(a.hostname,443,timeout=10,context=ssl.create_default_context())
    conn._create_connection=lambda address,*args,**kwargs:socket.create_connection((str(ips[0]),443),10)
    try:
        conn.request('GET',url.urlunsplit(('','',a.path or '/',a.query,'')),headers={'User-Agent':'clash.meta'})
        with conn.getresponse() as r:
            if r.status!=200:raise ValueError('bad response')
            return r.read(4194305)
    finally:conn.close()

def openbox_catalog(spec, now):
    base=os.environ.get('OPENBOX_BASE_URL','http://iStoreOS:3036').rstrip('/')
    password=Path(os.environ.get('OPENBOX_PASSWORD_FILE','/run/secrets/openbox_password')).read_text().strip()
    jar=http.cookiejar.CookieJar();client=u.build_opener(u.HTTPCookieProcessor(jar))
    req=u.Request(base+'/api/auth/login',data=json.dumps({'password':password}).encode(),headers={'Content-Type':'application/json'},method='POST')
    with client.open(req,timeout=12) as r:
        auth=json.load(r)
    if auth.get('authenticated') is not True:raise ValueError('Open-Box authentication failed')
    def get(path):
        with client.open(u.Request(base+path),timeout=20) as r:return json.load(r)
    subscriptions=get('/api/openbox/subscriptions').get('subscriptions',[])
    enabled={x['name'] for x in subscriptions if x.get('enabled') is not False and x.get('name')!='NodeSteward高可用'}
    config=get('/api/openbox/config/preview').get('config',{})
    out=[]
    for item in config.get('outbounds',[]):
        tag=item.get('tag',''); source=tag.split(' | ',1)[0]
        if source not in enabled:continue
        try:p=singbox_outbound(item)
        except (TypeError,ValueError,KeyError):continue
        if p:
            # Keep the source identity and exact Open-Box node tag for auditability.
            p['name']=tag
            out.append(p)
    if not out:raise ValueError('Open-Box produced no convertible enabled nodes')
    payload=yaml.safe_dump({'proxies':out},allow_unicode=True,sort_keys=False).encode()
    return entries(payload,ident(spec['url']))

def catalog(cfg,state,now,get=fetch):
    live={};sources=state['sources'];active=set()
    for spec in cfg['sources']:
        if spec.get('enabled',True) is not True:continue
        sid=ident(spec['url']);active.add(sid);s=sources.setdefault(sid,{})
        if spec.get('kind')=='openbox':
            if now>=s.get('next',0):
                try:
                    parsed=openbox_catalog(spec,now)
                    s.update(cache=parsed,at=now,next=now+60,errors=0)
                except Exception as exc:
                    s['errors']=s.get('errors',0)+1;s['next']=now+60
                    print('Open-Box source refresh failed:',type(exc).__name__,flush=True)
        elif now>=s.get('next',0) or spec.get('refresh',0)!=s.get('refresh',0):
            s['refresh']=spec.get('refresh',0)
            try:
                parsed=entries(get(spec['url']),sid)
                s.update(cache=parsed,at=now,next=now+3600,errors=0)
            except Exception:
                s['errors']=s.get('errors',0)+1;s['next']=now+min(3600,300*2**min(4,s['errors']-1))
        if 0<=now-s.get('at',0)<21600:
            for key,row in s.get('cache',{}).items():
                try:
                    owner,item,region=row
                    if owner!=sid or key!=ident([sid,item]):continue
                    normalize(dict(item,name='Lab'))
                except (TypeError,ValueError,AttributeError,KeyError):continue
                live[key]=row
    state['sources']={k:v for k,v in sources.items() if k in active}
    state['nodes']={k:v for k,v in state['nodes'].items() if k in live}
    return live

def schedule(nodes,state,now,budget=12,limit=30):
    # Persist each source's turn so even a single slot per round makes progress.
    # Service probes are expensive; only rank-selected base-healthy nodes get
    # them. Discovery resumes only while the shortlist is not full.
    refresh,discover,tests={},{},{}
    out=[]
    ready=[]
    for k,(sid,p,region) in nodes.items():
        s=state['sources'][sid];e=state['nodes'].setdefault(k,{})
        if s.get('until',0)>now:continue
        if current_base(s,e,now):ready.append((rank(e),k))
    ready.sort();short={k for _,k in ready[:limit]};need=len(short)<limit
    for k,(sid,p,region) in nodes.items():
        s=state['sources'][sid];e=state['nodes'][k]
        if s.get('until',0)>now:continue
        if k in short:
            if due(e,'base',now):refresh.setdefault(sid,[]).append((e.get('base',{}).get('at',0),k,'base'))
            if not s.get('level'):
                for svc in SERVICES:
                    if due(e,svc,now):tests.setdefault(sid,[]).append((e.get(svc,{}).get('at',0),k,svc))
        elif due(e,'base',now) and (need or not e.get('base')):
            discover.setdefault(sid,[]).append((e.get('base',{}).get('at',0),k,'base'))
    for group in (refresh,discover,tests):
        for q in group.values():q.sort(reverse=True)
    order=sorted(set(refresh)|set(discover)|set(tests))
    ix=state.get('turn',0)%max(1,len(order));order=order[ix:]+order[:ix];state['turn']=ix+1
    while len(out)<budget:
        n=len(out)
        for sid in order:
            s=state['sources'][sid]
            turn=s.get('base_turn',0)
            base=(discover,refresh) if turn==4 else (refresh,discover)
            choices=(tests,*base) if s.get('service_next') else (*base,tests)
            group=next((g for g in choices if g.get(sid)),None)
            if group is None:continue
            out.append(group[sid].pop()[-2:])
            s['service_next']=group is not tests
            if group is not tests:s['base_turn']=(turn+1)%5
            if s.get('level'):
                for g in base:g.pop(sid,None)
            if len(out)==budget:break
        if len(out)==n:break
    return out

def probe_proxy(p,name):
    out=dict(p,name=name)
    if out.get('skip-cert-verify') is True or out.get('type') in ('anytls','hysteria2','trojan'):
        out['skip-cert-verify']=True
    return out

class Core:
    def __init__(self,folder,proxies):
        self.secret=secrets.token_hex(24);self.base='http://127.0.0.1:19091/'
        atomic(folder/'config.yaml',{'external-controller':'127.0.0.1:19091','secret':self.secret,'proxies':proxies,'rules':['MATCH,REJECT']})
        self.p=subprocess.Popen([os.getenv('STEWARD_CORE','/lab/mihomo'),'-d',str(folder)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for _ in range(60):
            if self.p.poll()!=None:break
            try:
                loaded=self.get('proxies')['proxies']
                if all(item['name'] in loaded for item in proxies):return
            except (OSError,KeyError,ValueError):pass
            time.sleep(.05)
        self.close();raise RuntimeError('probe core unavailable')
    def get(self,path):
        with op.open(u.Request(self.base+path,headers={'Authorization':'Bearer '+self.secret}),timeout=6) as r:return json.load(r)
    def probe(self,k,service):
        addr,status=TARGETS[service];qs=url.urlencode(dict(url=addr,timeout=3500,expected=status,priority='background'))
        try:return int(self.get('proxies/'+k+'/delay?'+qs)['delay'])
        except u.HTTPError as ex:return 0 if ex.code in (503,504) else None
        except (OSError,ValueError,KeyError):return None
    def close(self):
        self.p.terminate()
        try:self.p.wait(timeout=3)
        except subprocess.TimeoutExpired:self.p.kill();self.p.wait()

def tick(folder,cfg,now,get=fetch,engine=Core,budget=12,workers=1):
    file=folder/'state.json';dest=folder/'current.json'
    state=json.loads(file.read_bytes()) if file.exists() else dict(sources={},nodes={})
    nodes=catalog(cfg,state,now,get);jobs=schedule(nodes,state,now,budget=budget)
    if jobs:
        with tempfile.TemporaryDirectory() as d:
            core=engine(Path(d),[probe_proxy(nodes[k][1],k) for k in sorted(set(k for k,_ in jobs))])
            try:
                def probe(job):
                    k,service=job
                    return job,core.probe(k,service)
                if workers>1:
                    with ThreadPoolExecutor(max_workers=workers) as pool:
                        probed=list(pool.map(probe,jobs))
                else:
                    probed=[probe(job) for job in jobs]
                for (k,service),ms in probed:
                    s=state['sources'][nodes[k][0]];e=state['nodes'][k]
                    if s.get('until',0)>now or (service!='base' and not current_base(s,e,now)):continue
                    record(s,e,service,ms,now)
            finally:core.close()
    atomic(file,state)
    if cfg.get('_revision'):
        rows={}
        for spec in cfg['sources']:
            if not spec.get('enabled',True):continue
            sid=ident(spec['url']); s=state['sources'][sid]
            selected=[k for k in s.get('cache',{}) if k in nodes]
            rows[spec['id']]=dict(at=s.get('at',0),next=s.get('next',0),until=s.get('until',0),
                errors=s.get('errors',0),candidates=len(selected),refresh=s.get('refresh',0),
                healthy=sum(1 for k in selected if not s.get('level') and current_base(s,state['nodes'][k],now)))
        atomic(folder/'summary.json',dict(revision=cfg['_revision'],rows=rows))
    try:snap=publish(nodes,state,now,cfg.get('required',['ALL']))
    except ValueError:
        dest.unlink(missing_ok=True);return None
    atomic(dest,snap);return snap

if __name__=='__main__':
    os.umask(0o077);folder=Path(os.environ['STEWARD_FEED_DIR']);lock=(folder/'writer.lock').open('w');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    budget=int(os.getenv('STEWARD_PROBE_BUDGET','12'));workers=max(1,int(os.getenv('STEWARD_PROBE_WORKERS','1')))
    while True:
        start=time.monotonic()
        try:
            import hashlib
            raw=(folder/'managed'/'sources.json').read_bytes()
            cfg=json.loads(raw);cfg['_revision']=hashlib.sha256(raw).hexdigest()
            tick(folder,cfg,int(time.time()),budget=budget,workers=workers)
        except Exception as exc:print('refresh failed:',type(exc).__name__,flush=True)
        time.sleep(max(1,60-(time.monotonic()-start)))
