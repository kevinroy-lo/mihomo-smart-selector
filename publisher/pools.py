import base64, hashlib, json, re, statistics, time, uuid, ipaddress
from collections import Counter
from subgate_codec import outbound_to_uri

AI=('chatgpt','gemini','claude')
SERVICES=('youtube','spotify')+AI

def ident(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def normalize(p):
    kind=p['type']
    host=p['server']
    if not re.fullmatch(r'[a-zA-Z0-9_.:-]{1,253}',host) or type(p['port'])!=int or not 0<p['port']<65536:
        raise ValueError('address')
    if ':' in host: ipaddress.IPv6Address(host)
    for flag in ('tls','udp','skip-cert-verify'):
        if flag in p and type(p[flag]) is not bool:raise ValueError('invalid boolean')
    if 'sni' in p and 'servername' in p and p['sni']!=p['servername']:
        raise ValueError('conflicting server names')
    if 'client-fingerprint' in p and not (p.get('tls') or kind in ('anytls','hysteria2','trojan')):raise ValueError('fingerprint without TLS')
    for field in ('username','password','client-fingerprint','flow','cipher','obfs','obfs-password'):
        if field in p and not isinstance(p[field],str):raise ValueError('invalid text field')
    allowed={'type','server','port','name','udp'}
    ob=dict(type={'ss':'shadowsocks','socks5':'socks'}.get(kind,kind),server=host,server_port=p['port'],tag=p['name'])
    if kind in ('vless','vmess'):
        uuid.UUID(p['uuid']);allowed.update(('uuid','network','tls'));ob['uuid']=p['uuid']
        net=p.get('network','tcp')
        if net=='ws':
            allowed.add('ws-opts');w=p.get('ws-opts',{})
            if set(w)-{'path','headers'} or set(w.get('headers',{}))-{'Host'}:raise ValueError('ws')
            ob['transport']=dict(w,type='ws')
        elif net=='grpc' and kind=='vless':
            allowed.add('grpc-opts');w=p.get('grpc-opts',{})
            if set(w)-{'grpc-service-name'}:raise ValueError('grpc')
            ob['transport']=dict(type='grpc',service_name=w.get('grpc-service-name',''))
        elif net!='tcp':raise ValueError('network')
        if kind=='vmess':
            allowed.update(('alterId','cipher'))
            if p.get('alterId',0)!=0 or p.get('cipher','auto')!='auto':raise ValueError('vmess')
        else:
            allowed.update(('flow','reality-opts','client-fingerprint'));ob['flow']=p.get('flow','')
    elif kind in ('ss','anytls','hysteria2','trojan'):
        allowed.add('password');ob['password']=p['password']
        if not isinstance(p['password'],str) or not p['password']:raise ValueError('missing')
        if kind=='ss':allowed.add('cipher');ob['method']=p['cipher']
        if kind=='hysteria2' and p.get('obfs'):
            allowed.update(('obfs','obfs-password'));ob['obfs']=dict(type=p['obfs'],password=p['obfs-password'])
    elif kind in ('http','socks5'):
        allowed.update(('username','password'));ob.update(username=p.get('username',''),password=p.get('password',''))
    else:raise ValueError('protocol')
    if p.get('tls') is True or kind in ('anytls','hysteria2','trojan'):
        allowed.update(('tls','sni','servername','skip-cert-verify','client-fingerprint'))
        sni=p.get('sni',p.get('servername',host))
        if not re.fullmatch(r'[a-zA-Z0-9_.:-]{1,253}',sni):raise ValueError('tls')
        insecure=p.get('skip-cert-verify') is True or kind in ('anytls','hysteria2','trojan')
        tls=ob['tls']=dict(enabled=True,server_name=sni)
        if insecure:tls['insecure']=True
        if 'reality-opts' in p:
            r=p['reality-opts']
            if set(r)-{'public-key','short-id'}:raise ValueError('reality')
            tls['reality']=dict(enabled=True,public_key=r['public-key'],short_id=r.get('short-id',''))
        if 'client-fingerprint' in p:tls['utls']=dict(fingerprint=p['client-fingerprint'])
    elif p.get('reality-opts') or p.get('flow'):raise ValueError('tls required')
    if set(p)-allowed:raise ValueError('unsupported fields')
    return outbound_to_uri(ob)

def generation(source):
    # Older state files may already be cooling without an epoch.
    return source.get('generation',int(bool(source.get('level'))))

def current_base(source,e,now):
    return e.get('base',{}).get('generation',0)==generation(source) and valid(e,'base',now)

def record(source,e,service,ms,now):
    # None means probe infrastructure unavailable. Never charge the source.
    if ms is None:return
    if service=='base':
        if ms<=0 or not current_base(source,e,now):
            for k in SERVICES:e.pop(k,None)
        source['generation']=generation(source)
        e.setdefault('base',{})['generation']=source['generation']
    elif source.get('level') or not current_base(source,e,now):
        return
    row=e.setdefault(service,{})
    row.update(at=now,ms=ms,fail=0 if ms>0 else row.get('fail',0)+1)
    if service!='base':return
    e['samples']=(e.get('samples',[])+[ms])[-12:]
    window=source['window']=(source.get('window',[])+[int(ms>0)])[-12:]
    if source.get('level',0):
        source['recovered']=source.get('recovered',0)+1 if ms>0 else 0
        if source['recovered']>=2:
            source.update(level=0,until=0,window=[1,1],recovered=0);return
        if ms<=0:
            source['generation']+=1
            source['level']=min(5,source['level']+1)
        source['until']=now+(600 if ms>0 else 900*2**(source['level']-1))
    elif len(window)>=6 and sum(window)/len(window)<.3:
        source['generation']+=1
        source.update(level=1,until=now+900,recovered=0)

def valid(e,k,t):
    r=e.get(k,{})
    return r.get('ms',0)>0 and 0<=t-r['at']<(1800 if k=='base' else 3600)

def due(e,k,t):
    r=e.get(k,{})
    return not r or t-r['at'] >= (600 if not r['fail'] else min(14400,600*2**min(5,r['fail']-1)))

def rank(e):
    a=e['samples'];b=[x for x in a if x>0];m=statistics.median(b)
    return m+statistics.median(abs(x-m) for x in b)+1200*(len(a)-len(b)+1)/(len(a)+2)

def label_expiry(e,label):
    if label=='AI':return min(e[k]['at'] for k in AI)+3600
    if label in [k.upper() for k in SERVICES]:return e[label.lower()]['at']+3600
    return e['base']['at']+1800

def publish(nodes,state,now,required=('ALL',),limit=6):
    records={}
    for key,(sid,p,region) in sorted(nodes.items()):
        e=state['nodes'].get(key,{})
        source=state['sources'][sid]
        if source.get('level') or not current_base(source,e,now):continue
        labels=['ALL']+([region] if region else [])+[k.upper() for k in SERVICES if valid(e,k,now)]
        if all(valid(e,k,now) for k in AI):labels.append('AI')
        rec=records.setdefault(ident(p),{'rows':[],'tags':set()})
        rec['rows'].append((rank(e),sid,key,e,frozenset(labels)))
        rec['tags'].update(labels)
    # Identical node configs from several sources share one output entry and
    # keep every verified label, without combining services across sources.
    pools={}
    for fp,rec in records.items():
        best=min(rec['rows'],key=lambda r:(r[0],r[2]))
        for label in rec['tags']:
            pools.setdefault(label,[]).append((best[0],fp,best[1]))
    picked={}
    for label,rows in pools.items():
        used=Counter();chosen=[]
        while rows and len(chosen)<limit:
            row=min(rows,key=lambda x:(used[x[2]],x[0],x[1]));rows.remove(row)
            _,fp,sid=row
            if fp in chosen:continue
            chosen.append(fp);used[sid]+=1
        picked[label]=chosen
    counts={k:len(v) for k,v in picked.items()}
    if not counts or any(not counts.get(k) for k in required):raise ValueError('incomplete')
    expiry=now+1200
    clash=[];sr=[];names=set()
    for fp,rec in sorted(records.items()):
        tags=[label for label in rec['tags'] if fp in picked.get(label,[])]
        if not tags:continue
        best=min(rec['rows'],key=lambda r:(r[0],r[2]));key=best[2];p=nodes[key][1]
        for tag in tags:
            expiry=min(expiry,max(label_expiry(r[3],tag) for r in rec['rows'] if tag in r[4]))
        name=''.join('['+k+']' for k in sorted(tags))+' '+fp[:12]
        if name in names:raise ValueError('duplicate')
        names.add(name);proxy=dict(p,name=name);sr.append(normalize(proxy));clash.append('  - '+json.dumps(proxy,ensure_ascii=False))
    body='proxies:\n'+'\n'.join(clash)+'\n'
    return dict(at=now,expires=expiry,counts=counts,total=len(sr),cooling=sum(bool(s.get('level')) for s in state['sources'].values()),openbox=body,sr=base64.b64encode(('\n'.join(sr)+'\n').encode()).decode())
