import base64, hashlib, json, re, statistics, time, uuid, ipaddress, os
from collections import Counter
from subgate_codec import outbound_to_uri

AI=('chatgpt','gemini','claude')
SERVICES=('youtube','spotify')+AI
REGION_NAMES={'US':'美国','HK':'香港','JP':'日本','SG':'新加坡','TW':'台湾'}
BUSINESS_NAMES={'AI':'AI','YOUTUBE':'YouTube','SPOTIFY':'Spotify'}


def _business_policy_names(policy_specs, verified):
    """Return display names for verified business policies in policy order.

    Region-only policies and ALL describe pool scope, so they are intentionally
    excluded from node names. Keep the legacy labels for the built-in policies;
    newly created policies use their editable display name automatically.
    """
    names = {
        item['id']: BUSINESS_NAMES.get(item['id'], str(item.get('name') or item['id']))
        for item in policy_specs
        if item.get('services') or item.get('custom_targets')
    }
    return [names[tag] for tag in verified if tag in names]


# Consecutive-failure window for the source circuit breaker. Discovery probes
# many dead candidates, so a 30-probe all-fail streak is not evidence of a
# source outage; 60 keeps a real outage (every node dead) detectable within a
# few minutes without tripping on an unlucky run of dead candidates.
BREAKER_WINDOW=max(30,int(os.getenv('STEWARD_BREAKER_WINDOW','60')))

def ident(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def proxy_ident(proxy):
    """Identify a proxy by connection material, never by its display name."""
    value=dict(proxy)
    value.pop('name',None)
    return ident(value)


def custom_target_key(target):
    """Keep custom target evidence keys identical to the worker scheduler."""
    material=[str(target['url']),int(target['expected_status']),int(target['timeout_ms'])]
    return 'custom:'+hashlib.sha256(json.dumps(material,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()[:24]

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
    recent=e.setdefault('recent',{})
    samples=recent.setdefault(service,[])
    samples=(samples+[ms])[-12:]
    recent[service]=samples
    metric=e.setdefault('metrics',{}).setdefault(service,{})
    metric['attempts']=int(metric.get('attempts',0))+1
    metric['last_at']=now
    metric['last_ms']=ms
    if ms>0:
        metric['successes']=int(metric.get('successes',0))+1
        metric['consecutive_failures']=0
    else:
        metric['consecutive_failures']=int(metric.get('consecutive_failures',0))+1
    if service=='base':
        if ms<=0 or not current_base(source,e,now):
            for k in list(e):
                if k in SERVICES or str(k).startswith('custom:'):
                    e.pop(k,None)
        source['generation']=generation(source)
        e.setdefault('base',{})['generation']=source['generation']
    elif source.get('level') or not current_base(source,e,now):
        return
    row=e.setdefault(service,{})
    row.update(at=now,ms=ms,fail=0 if ms>0 else row.get('fail',0)+1)
    if service!='base':return
    e['samples']=(e.get('samples',[])+[ms])[-12:]
    window=source['window']=(source.get('window',[])+[int(ms>0)])[-BREAKER_WINDOW:]
    if source.get('level',0):
        source['recovered']=source.get('recovered',0)+1 if ms>0 else 0
        if source['recovered']>=2:
            source.update(level=0,until=0,window=[1,1],recovered=0,recovery_mode=False);return
        if ms<=0:
            if source.get('recovery_mode'):
                # During an operator initiated recovery, one bad candidate
                # must not deepen the breaker before another candidate gets a
                # chance. Keep the current level and back off one interval.
                source['recovered']=0
                source['until']=now+60
            else:
                source['generation']+=1
                source['level']=min(5,source['level']+1)
                source['until']=now+(900*2**(source['level']-1))
        else:
            source['until']=now
    elif len(window)>=BREAKER_WINDOW and sum(window)==0:
        source['generation']+=1
        source.update(level=1,until=now+900,recovered=0)

def valid(e,k,t):
    r=e.get(k,{})
    return r.get('ms',0)>0 and 0<=t-r['at']<(1800 if k=='base' else 3600)

def due(e,k,t):
    r=e.get(k,{})
    return not r or t-r['at'] >= (600 if not r['fail'] else min(14400,600*2**min(5,r['fail']-1)))

def rank(e):
    """Rank with recent reliability evidence, so old failures decay out.

    ``recent.base`` is an ordered, rolling window maintained by ``record``.
    Use a light recency weight inside that window and a smoothed failure rate;
    lifetime counters remain useful for display but must not pin a recovered
    node to a poor score forever.
    """
    samples=e.get('recent',{}).get('base') or e.get('samples',[])
    samples=[x for x in samples[-12:] if isinstance(x,(int,float))]
    good=[x for x in samples if x>0]
    if not good:return 10**9
    # Exponentially weight recent observations more heavily. ``recent`` is in
    # chronological order, so the newest result has age zero.
    weights=[0.78**(len(samples)-1-index) for index in range(len(samples))]
    weight_total=sum(weights) or 1.0
    weighted_latency=sum(value*weight for value,weight in zip(samples,weights) if value>0)/sum(
        weight for value,weight in zip(samples,weights) if value>0
    )
    recent_success=(sum(weight for value,weight in zip(samples,weights) if value>0)+1.0)/(weight_total+2.0)
    good=[value for value in samples if value>0]
    median=statistics.median(good)
    p90=sorted(good)[min(len(good)-1,int((len(good)-1)*0.9))]
    deviation=statistics.median(abs(value-median) for value in good)
    return weighted_latency+0.35*deviation+0.20*max(0,p90-median)+700*(1-recent_success)

def _rank_for(evidence):
    samples=evidence.get('recent',{}).get('base') or evidence.get('samples',[])
    if not any(isinstance(value,(int,float)) and value > 0 for value in samples):
        return 10**9
    return rank(evidence)


def label_expiry(e,label):
    if label=='AI':return min(e[k]['at'] for k in AI if e.get(k,{}).get('at'))+3600
    if label in [k.upper() for k in SERVICES]:return e.get(label.lower(),{}).get('at',0)+3600
    if str(label).startswith('custom:'):return e.get(label,{}).get('at',0)+3600
    return e.get('base',{}).get('at',0)+1800


def policy_expiry(e, policy):
    """Use the least fresh evidence required by a policy as its expiry."""
    expiries=[e.get('base',{}).get('at',0)+1800]
    for service in policy.get('services') or []:
        at=e.get(str(service).lower(),{}).get('at',0)
        if at:expiries.append(at+3600)
    for target in policy.get('custom_targets') or []:
        if not isinstance(target,dict) or not {'url','expected_status','timeout_ms'} <= set(target):
            continue
        at=e.get(custom_target_key(target),{}).get('at',0)
        if at:expiries.append(at+3600)
    return min(expiries)


def health_summary(e,service='base'):
    metric=e.get('metrics',{}).get(service,{})
    recent=e.get('recent',{}).get(service,[])
    if service=='base' and not recent:
        recent=e.get('samples',[])
    attempts=len(recent) or int(metric.get('attempts',0))
    successes=sum(1 for value in recent if value>0) if recent else int(metric.get('successes',0))
    return dict(
        attempts=attempts,
        successes=successes,
        success_rate=round(successes/attempts,3) if attempts else None,
        consecutive_failures=int(metric.get('consecutive_failures',0)),
        last_at=int(metric.get('last_at',e.get(service,{}).get('at',0) or 0)),
        last_ms=int(metric.get('last_ms',e.get(service,{}).get('ms',0) or 0)),
    )

def _output_name(proxy,names,fingerprint):
    base=str(proxy.get('name') or fingerprint[:12]).strip() or fingerprint[:12]
    name=base
    if name in names:
        name=f'{base} · {fingerprint[:6]}'
    names.add(name)
    return name


def publish(nodes,state,now,required=('ALL',),limit=6):
    records={}
    for key,(sid,p,region) in sorted(nodes.items()):
        e=state['nodes'].get(key,{})
        source=state['sources'][sid]
        if source.get('level') or not current_base(source,e,now):continue
        labels=['ALL']+([region] if region else [])+[k.upper() for k in SERVICES if valid(e,k,now)]
        if all(valid(e,k,now) for k in AI):labels.append('AI')
        rec=records.setdefault(proxy_ident(p),{'rows':[],'tags':set()})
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
        proxy=dict(p)
        proxy['name']=_output_name(proxy,names,fp)
        sr.append(normalize(proxy))
        clash.append('  - '+json.dumps(proxy,ensure_ascii=False))
    body='proxies:\n'+'\n'.join(clash)+'\n'
    return dict(at=now,expires=expiry,counts=counts,total=len(sr),cooling=sum(bool(s.get('level')) for s in state['sources'].values()),openbox=body,sr=base64.b64encode(('\n'.join(sr)+'\n').encode()).decode())


def policy_matches(policy, region, evidence, now, source=None):
    """Return whether a node has the evidence required by one publish policy."""
    wanted_region = str(policy.get('region') or '').upper()
    if wanted_region and wanted_region != str(region or '').upper():
        return False
    if source is not None:
        if not current_base(source,evidence,now):
            return False
    elif not valid(evidence,'base',now):
        return False
    services = tuple(str(item).lower() for item in policy.get('services') or ())
    custom_targets = tuple(
        custom_target_key(target)
        for target in policy.get('custom_targets') or []
        if isinstance(target,dict) and {'url','expected_status','timeout_ms'} <= set(target)
    )
    return all(valid(evidence, service, now) for service in (*services,*custom_targets))


def stable_output_name(state, fingerprint, source_class, region_name):
    """Keep a node's client identity stable as pool membership changes."""
    registry = state.setdefault('published_names', {})
    existing = registry.get(fingerprint)
    prefix = f'{source_class}-{region_name}-'
    if isinstance(existing, str) and existing.startswith(prefix):
        return existing
    next_numbers = state.setdefault('published_name_next', {})
    counter_key = prefix
    used = [
        int(value[len(prefix):])
        for value in registry.values()
        if isinstance(value, str) and value.startswith(prefix)
        and value[len(prefix):].isdigit()
    ]
    number = max(int(next_numbers.get(counter_key, 1)), max(used, default=0) + 1)
    name = f'{prefix}{number:02d}'
    registry[fingerprint] = name
    next_numbers[counter_key] = number + 1
    return name


def publish_with_policies_details(nodes, state, now, required=('ALL',), limit=6, policies=None):
    # A policy document is deliberately an optional overlay. Existing source
    # configurations keep their legacy labels until the operator saves the new
    # policy page, which makes the rollout backwards compatible.
    policy_specs = []
    if policies:
        for item in policies:
            if not item.get('enabled', True):
                continue
            policy_id = str(item.get('id') or '').upper()
            if not policy_id:
                continue
            policy_specs.append({
                'id': policy_id,
                'name': str(item.get('name') or policy_id),
                'keep': max(1, int(item.get('keep') or limit)),
                'per_source': max(1, int(item.get('per_source') or 1)),
                'region': str(item.get('region') or '').upper(),
                'services': [str(service).lower() for service in item.get('services') or []],
                'custom_targets': [dict(target) for target in item.get('custom_targets') or []],
            })
        required_labels = tuple(str(item).upper() for item in required if item)
        if not required_labels:
            required_labels = tuple(item['id'] for item in policy_specs)
    else:
        required_labels = tuple(required)

    records = {}
    for key, (sid, p, region) in sorted(nodes.items()):
        e = state['nodes'].get(key, {})
        source = state['sources'][sid]
        if source.get('level'):
            continue
        # Publish only nodes with fresh successful base evidence. Regional
        # groups are high-availability pools, not candidate queues. ALL also
        # accepts an unknown region; region-specific policies stay strict.
        if not current_base(source, e, now):
            continue
        labels = ['ALL'] + ([region] if region else []) + [k.upper() for k in SERVICES if valid(e, k, now)]
        if all(valid(e, k, now) for k in AI):
            labels.append('AI')
        rec = records.setdefault(proxy_ident(p), {'rows': [], 'tags': set(), 'policy_tags': set()})
        policy_tags = {item['id'] for item in policy_specs if policy_matches(item, region, e, now, source)}
        all_policy_tags = policy_tags
        rec['rows'].append((_rank_for(e), sid, key, e, frozenset(labels), frozenset(all_policy_tags)))
        rec['tags'].update(labels)
        rec['policy_tags'].update(all_policy_tags)

    pools = {}
    limits = {}
    caps = {}
    if policy_specs:
        for item in policy_specs:
            label = item['id']
            limits[label] = item['keep']
            caps[label] = item['per_source']
        for fp, rec in records.items():
            for label in rec['policy_tags']:
                rows = [row for row in rec['rows'] if label in row[5]]
                if not rows:
                    continue
                best = min(rows, key=lambda row: (row[0], row[2]))
                pools.setdefault(label, []).append((best[0], fp, best[1], best[2]))
    else:
        for fp, rec in records.items():
            best = min(rec['rows'], key=lambda row: (row[0], row[2]))
            for label in rec['tags']:
                pools.setdefault(label, []).append((best[0], fp, best[1], best[2]))
                limits.setdefault(label, limit)
                caps.setdefault(label, limit)

    picked = {}
    selected_keys = {}
    for label, source_rows in pools.items():
        rows = list(source_rows)
        used = Counter()
        chosen = []
        while rows and len(chosen) < limits.get(label, limit):
            index = min(range(len(rows)), key=lambda i: (used[rows[i][2]], rows[i][0], rows[i][1]))
            _, fp, sid, key = rows.pop(index)
            if fp in chosen or used[sid] >= caps.get(label, 1):
                continue
            chosen.append(fp)
            used[sid] += 1
            selected_keys.setdefault(label, {})[fp] = key
        picked[label] = chosen

    counts = {key: len(value) for key, value in picked.items()}
    if not counts or any(not counts.get(key) for key in required_labels):
        raise ValueError('incomplete')
    expiry = now + 1200
    clash = []
    sr = []
    names = set()
    sequence = Counter()
    selection = []
    for fp, rec in sorted(records.items()):
        tags = [label for label in (limits if policy_specs else rec['tags']) if fp in picked.get(label, [])]
        if not tags:
            continue
        selected_for_node = [selected_keys[label][fp] for label in tags]
        key = selected_keys.get('ALL', {}).get(fp)
        if key is None:
            key = min(selected_for_node, key=lambda candidate: (_rank_for(state['nodes'][candidate]), candidate))
        proxy = nodes[key][1]
        for tag in tags:
            eligible = [row for row in rec['rows'] if (tag in row[5] if policy_specs else tag in row[4])]
            if eligible:
                policy_spec = next((item for item in policy_specs if item['id']==tag),None)
                observed_expiry = max(
                    policy_expiry(row[3], policy_spec) if policy_spec else label_expiry(row[3], tag)
                    for row in eligible
                )
                # Never keep a publication alive beyond the evidence that
                # qualified the selected node.
                expiry = min(expiry, observed_expiry)
        verified=[];candidate=[]
        selected_evidence=state['nodes'].get(key,{})
        selected_source=state['sources'].get(nodes[key][0],{})
        for tag in tags:
            spec=next((item for item in policy_specs if item['id']==tag),None)
            if spec and policy_matches(spec,nodes[key][2],selected_evidence,now,selected_source):
                verified.append(tag)
            # Candidate nodes are intentionally omitted from the published
            # high-availability feed; shortages remain visible in policy counts.
        base_health=health_summary(selected_evidence,'base')
        selection.append(dict(
            fingerprint=fp,key=key,policies=sorted(tags),verified_policies=sorted(verified),
            candidate_policies=sorted(candidate),health='verified' if verified else 'candidate',
            score=None if _rank_for(selected_evidence)>=10**9 else round(float(_rank_for(selected_evidence)),1),
            base=base_health,
        ))
        output = dict(proxy)
        source = state['sources'].get(nodes[key][0], {})
        source_class = str(source.get('class') or ('自有' if 'openbox' in str(source.get('label','')).lower() else '公益'))
        if source_class not in ('公益', '自有'):
            source_class = '自有' if source_class.lower() in ('openbox', 'open-box', 'custom') else '公益'
        region_name = REGION_NAMES.get(str(nodes[key][2] or '').upper(), '其他')
        identity_name = stable_output_name(state, fp, source_class, region_name)
        business_tags = _business_policy_names(policy_specs, verified)
        suffix = ' · ' + '+'.join(business_tags) if business_tags else ''
        output['name'] = identity_name + suffix
        while output['name'] in names:
            identity_name = f'{source_class}-{region_name}-{len(names) + 1:02d}'
            output['name'] = identity_name + suffix
        names.add(output['name'])
        selection[-1]['output_name'] = output['name']
        sr.append(normalize(output))
        clash.append('  - ' + json.dumps(output, ensure_ascii=False))
    body = 'proxies:\n' + '\n'.join(clash) + '\n'
    snapshot = dict(
        at=now,
        expires=expiry,
        counts=counts,
        total=len(sr),
        cooling=sum(bool(item.get('level')) for item in state['sources'].values()),
        openbox=body,
        sr=base64.b64encode(('\n'.join(sr) + '\n').encode()).decode(),
    )
    return snapshot, selection


def publish_with_policies(nodes, state, now, required=('ALL',), limit=6, policies=None):
    snapshot, _selection = publish_with_policies_details(
        nodes, state, now, required=required, limit=limit, policies=policies
    )
    return snapshot
