import base64, hashlib, json, re, statistics, time, uuid, ipaddress, os
from collections import Counter
from subgate_codec import outbound_to_uri

AI=('chatgpt','gemini','claude')
SERVICES=('youtube','spotify')+AI
REGION_NAMES={'US':'美国','HK':'香港','JP':'日本','SG':'新加坡','TW':'台湾'}
BUSINESS_NAMES={'AI':'AI','YOUTUBE':'YouTube','SPOTIFY':'Spotify'}


def _switch(name):
    """Explicit opt-in rollback switch; unset/unknown values stay legacy."""
    return str(os.getenv(name, '')).strip().lower() in ('1', 'on', 'true', 'yes')


def region_limit():
    """Return the shared per-region publication cap; 0 keeps legacy behavior."""
    raw = str(os.getenv('STEWARD_REGION_LIMIT', '')).strip()
    if not raw:
        return 0
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 0
    return min(64, value) if value > 0 else 0


def _region_label(region):
    return REGION_NAMES.get(str(region or '').upper(), '其他')


def _limited_region_roster(picked, nodes, key_for_fp, coverage_for_fp,
                           score_for_fp, tier_for_fp):
    """Bound the deduplicated union before repicking the existing policy pools."""
    cap = region_limit()
    if not cap:
        return None
    union = {fp for values in picked.values() for fp in values}
    if not union:
        return set()
    by_region = {}
    for fp in union:
        key = key_for_fp(fp)
        by_region.setdefault(_region_label(nodes[key][2]), []).append(fp)
    kept = set()
    for candidates in by_region.values():
        chosen = []
        covered = set()
        remaining = set(candidates)
        while remaining and len(chosen) < cap:
            def sort_key(fp):
                coverage = set(coverage_for_fp(fp))
                return (
                    -int(tier_for_fp(fp)),
                    -len(coverage - covered),
                    -len(coverage),
                    float(score_for_fp(fp)),
                    fp,
                )
            fp = min(remaining, key=sort_key)
            chosen.append(fp)
            covered.update(coverage_for_fp(fp))
            remaining.remove(fp)
        kept.update(chosen)
    return kept


def _business_policy(policy):
    return bool(policy.get('services') or policy.get('custom_targets'))


def _trailing_successes(evidence, key):
    """Count ordered successful samples at the tail of the existing history."""
    values = (evidence.get('recent') or {}).get(key) or []
    count = 0
    for value in reversed(values):
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
            count += 1
        else:
            break
    return count


def _business_min_streak(policy):
    return 2 if _switch('STEWARD_BUSINESS_HYSTERESIS') and _business_policy(policy) else 1


def _business_evidence_ok(evidence, key, now, min_streak=1):
    return (valid(evidence, key, now)
            and _trailing_successes(evidence, key) >= max(1, int(min_streak)))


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

# Client feeds are a stricter contract than the probe scheduler: recent success
# alone is not enough to call a node high availability. Keep this gate separate
# from current_base() so discovery and recovery can still use one successful
# probe while publication requires sustained evidence.
def _env_number(name, default, cast, minimum=None):
    try:
        value = cast(os.getenv(name, default))
    except (TypeError, ValueError):
        value = cast(default)
    if minimum is not None and value < minimum:
        value = cast(default)
    return value


# A node is 'stable' (tier 2) only with enough samples, a recent winning streak
# and a high success rate inside the recent window; 'top-up' (tier 1) nodes may
# only fill a policy up to PUBLISH_MIN_FILL when too few stable nodes exist.
# Anything else stays out of client feeds (tier 0). The recent window matters
# because a client speed test only sees what the node does now: a node that
# failed an hour ago but passed its last five probes is healthy, and a node
# that passed once is not proven at all.
PUBLISH_MIN_ATTEMPTS=_env_number('STEWARD_PUBLISH_MIN_ATTEMPTS',5,int,1)
PUBLISH_MIN_STREAK=_env_number('STEWARD_PUBLISH_MIN_STREAK',3,int,1)
PUBLISH_RECENT_WINDOW=_env_number('STEWARD_PUBLISH_RECENT_WINDOW',5,int,1)
PUBLISH_MIN_RECENT_RATE=_env_number('STEWARD_PUBLISH_MIN_RECENT_RATE',0.8,float)
# A clean recent streak must not launder a chronically flaky node, so the whole
# rolling window keeps a lower floor as well.
PUBLISH_MIN_TOTAL_RATE=_env_number('STEWARD_PUBLISH_MIN_TOTAL_RATE',0.6,float)
PUBLISH_TOPUP_MIN_ATTEMPTS=_env_number('STEWARD_PUBLISH_TOPUP_MIN_ATTEMPTS',3,int,1)
PUBLISH_TOPUP_MIN_STREAK=_env_number('STEWARD_PUBLISH_TOPUP_MIN_STREAK',2,int,1)
PUBLISH_TOPUP_MIN_RECENT_RATE=_env_number('STEWARD_PUBLISH_TOPUP_MIN_RECENT_RATE',0.6,float)
PUBLISH_TOPUP_MIN_TOTAL_RATE=_env_number('STEWARD_PUBLISH_TOPUP_MIN_TOTAL_RATE',0.4,float)
PUBLISH_MAX_DELAY_MS=_env_number('STEWARD_PUBLISH_MAX_DELAY_MS',1500,int,1)
PUBLISH_MIN_FILL=_env_number('STEWARD_PUBLISH_MIN_FILL',2,int,0)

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

def publish_tier(source,e,now):
    """Return 2 for a stable node, 1 for a top-up only node, 0 to exclude.

    Tier 2 requires a fresh successful base probe, no consecutive failures, a
    bounded delay, enough rolling samples, a recent winning streak and a high
    rolling success rate. Tier 1 is a weaker fallback used only to keep a
    policy from going empty. Everything else is not published at all, so a
    single lucky probe can no longer put a node into a client feed.
    """
    if source is not None:
        if source.get('level') or not current_base(source,e,now):
            return 0
    elif not valid(e,'base',now):
        return 0
    samples=e.get('recent',{}).get('base') or e.get('samples',[])
    samples=[value for value in samples
             if isinstance(value,(int,float)) and not isinstance(value,bool)]
    if not samples or samples[-1]<=0:
        return 0
    metric=e.get('metrics',{}).get('base',{}) or {}
    if int(metric.get('consecutive_failures',0) or 0)>0:
        return 0
    if int(metric.get('last_ms',0) or 0)>PUBLISH_MAX_DELAY_MS:
        return 0
    attempts=len(samples)
    recent=samples[-PUBLISH_RECENT_WINDOW:]
    recent_rate=sum(1 for value in recent if value>0)/len(recent)
    total_rate=sum(1 for value in samples if value>0)/attempts
    streak=0
    for value in reversed(samples):
        if value>0:
            streak+=1
        else:
            break
    if (attempts>=PUBLISH_MIN_ATTEMPTS and streak>=PUBLISH_MIN_STREAK
            and recent_rate>=PUBLISH_MIN_RECENT_RATE and total_rate>=PUBLISH_MIN_TOTAL_RATE):
        return 2
    if (attempts>=PUBLISH_TOPUP_MIN_ATTEMPTS and streak>=PUBLISH_TOPUP_MIN_STREAK
            and recent_rate>=PUBLISH_TOPUP_MIN_RECENT_RATE and total_rate>=PUBLISH_TOPUP_MIN_TOTAL_RATE):
        return 1
    return 0


def publishable_base(source,e,now):
    """True when a node is stable enough for an unconditional client feed."""
    return publish_tier(source,e,now)>=2

def record(source,e,service,ms,now,outcome=None):
    # None means probe infrastructure unavailable. Never charge the source.
    if ms is None:return
    if outcome not in (None,'success','failure','timeout'):
        raise ValueError('invalid probe outcome')
    if outcome is None:
        outcome='success' if ms>0 else 'failure'
    if outcome=='success' and ms<=0:
        outcome='failure'
    # A timeout is not an explicit failure and carries no latency evidence.
    # Only the explicit hysteresis switch may retain the previous evidence;
    # it still asks the scheduler to recheck this service first.
    if (outcome=='timeout' and service!='base'
            and _switch('STEWARD_BUSINESS_HYSTERESIS')):
        e.setdefault('recheck',{})[service]=now
        return
    if service!='base' and e.get('recheck',{}).pop(service,None) is not None:
        if not e['recheck']:e.pop('recheck',None)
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
    if (k!='base' and _switch('STEWARD_BUSINESS_HYSTERESIS')
            and (e.get('recheck') or {}).get(k) is not None):
        return True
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


def ha_score(evidence, now=None):
    """Phase 2 score: recent health plus bounded long term evidence.

    Lower is better. This only ranks nodes that already passed the existing
    publication tier gate; it never makes an otherwise ineligible node eligible.
    """
    samples=evidence.get('recent',{}).get('base') or evidence.get('samples',[])
    samples=[v for v in samples if isinstance(v,(int,float)) and not isinstance(v,bool)]
    metric=evidence.get('metrics',{}).get('base',{}) or {}
    attempts=max(len(samples),int(metric.get('attempts',0) or 0))
    successes=sum(v>0 for v in samples) if samples else int(metric.get('successes',0) or 0)
    lifetime_success=int(metric.get('successes',successes) or successes)
    lifetime_rate=(lifetime_success/max(1,attempts))
    recent_rate=(sum(v>0 for v in samples[-5:])/len(samples[-5:])) if samples else 0.0
    good=[v for v in samples if v>0]
    latency=statistics.median(good) if good else 10**6
    p90=sorted(good)[min(len(good)-1,int((len(good)-1)*.9))] if good else 10**6
    # Wilson lower bound gives new evidence a bounded confidence contribution.
    n=max(1,attempts); p=lifetime_rate; z=1.645
    denom=1+z*z/n
    lcb=(p+z*z/(2*n)-z*((p*(1-p)+z*z/(4*n))/n)**.5)/denom
    return (0.35*latency + 0.10*max(0,p90-latency)
            + 500*(1-recent_rate) + 350*(1-lifetime_rate)
            + 250*(1-lcb))


def health_grade(source, evidence, now):
    """Human readable phase 2 grade; publication gates remain authoritative."""
    tier=publish_tier(source,evidence,now)
    if tier<1:return 'D'
    score=ha_score(evidence,now)
    if tier>=2 and score<350:return 'S'
    if tier>=2:return 'A'
    if score<650:return 'B'
    return 'C'


def fault_domain(proxy):
    """Stable conservative failure domain derived from the dial server only."""
    host=str(proxy.get('server') or '').strip().lower().rstrip('.')
    try:
        return 'ip:'+str(ipaddress.ip_address(host))
    except ValueError:
        return 'host:'+host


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
        tier=publish_tier(source,e,now)
        if tier<1:continue
        service_ok=lambda service: _business_evidence_ok(
            e, service, now, 2 if _switch('STEWARD_BUSINESS_HYSTERESIS') else 1)
        labels=['ALL']+([region] if region else [])+[k.upper() for k in SERVICES if service_ok(k)]
        if all(service_ok(k) for k in AI):labels.append('AI')
        rec=records.setdefault(proxy_ident(p),{'rows':[],'tags':set()})
        rec['rows'].append((rank(e),sid,key,e,frozenset(labels),tier))
        rec['tags'].update(labels)
    # Identical node configs from several sources share one output entry and
    # keep every verified label, without combining services across sources.
    pools={}
    for fp,rec in records.items():
        best=min(rec['rows'],key=lambda r:(-r[5],r[0],r[2]))
        for label in rec['tags']:
            pools.setdefault(label,[]).append((best[0],fp,best[1],best[5]))
    picked={}
    for label,rows in pools.items():
        used=Counter();chosen=[]
        def take(candidates,target):
            while candidates and len(chosen)<target:
                row=min(candidates,key=lambda x:(used[x[2]],x[0],x[1]));candidates.remove(row)
                _,fp,sid,_tier=row
                if fp in chosen:continue
                chosen.append(fp);used[sid]+=1
        take([row for row in rows if row[3]>=2],limit)
        take([row for row in rows if row[3]<2],min(limit,PUBLISH_MIN_FILL))
        picked[label]=chosen
    allowed = _limited_region_roster(
        picked, nodes,
        lambda fp: min(records[fp]['rows'], key=lambda row: (row[0], row[2]))[2],
        lambda fp: records[fp]['tags'].intersection({'AI', 'YOUTUBE', 'SPOTIFY'}),
        lambda fp: min(records[fp]['rows'], key=lambda row: (row[0], row[2]))[0],
        lambda fp: max(row[5] for row in records[fp]['rows']),
    )
    if allowed is not None:
        picked = {label: [fp for fp in values if fp in allowed]
                  for label, values in picked.items()}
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
        if _switch('STEWARD_STABLE_NAMES'):
            source=state['sources'].get(best[1], {})
            source_class=str(source.get('class') or ('自有' if 'openbox' in str(source.get('label','')).lower() else '公益'))
            if source_class not in ('公益', '自有'):
                source_class='自有' if source_class.lower() in ('openbox','open-box','custom') else '公益'
            region_name=REGION_NAMES.get(str(nodes[key][2] or '').upper(), '其他')
            proxy['name']=stable_output_name(state, fp, source_class, region_name)
            names.add(proxy['name'])
        else:
            proxy['name']=_output_name(proxy,names,fp)
        sr.append(normalize(proxy))
        clash.append('  - '+json.dumps(proxy,ensure_ascii=False))
    body='proxies:\n'+'\n'.join(clash)+'\n'
    return dict(at=now,expires=expiry,counts=counts,total=len(sr),cooling=sum(bool(s.get('level')) for s in state['sources'].values()),openbox=body,sr=base64.b64encode(('\n'.join(sr)+'\n').encode()).decode())


def policy_matches(policy, region, evidence, now, source=None, stable=True, min_streak=1):
    """Return whether a node has the evidence required by one publish policy."""
    wanted_region = str(policy.get('region') or '').upper()
    if wanted_region and wanted_region != str(region or '').upper():
        return False
    tier = publish_tier(source, evidence, now) if source is not None else publish_tier(None, evidence, now)
    if stable:
        if tier < 2:
            return False
    elif tier < 1:
        return False
    services = tuple(str(item).lower() for item in policy.get('services') or ())
    custom_targets = tuple(
        custom_target_key(target)
        for target in policy.get('custom_targets') or []
        if isinstance(target,dict) and {'url','expected_status','timeout_ms'} <= set(target)
    )
    for key in (*services, *custom_targets):
        if not _business_evidence_ok(evidence, key, now, min_streak):
            return False
    return True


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


# ── 命名 v2：来源-地区序号[-特征] · 业务 ──────────────────────────────────
# STEWARD_NAMING_V2=on 时启用。来源取订阅别名（Open-Box 订阅名 / 公益上游简称），
# 特征从节点原始名识别（专线 / 家宽 / IPv6 / 0.5x / 中转 / TUD / BGP）。
NAMING_V2 = str(os.getenv('STEWARD_NAMING_V2', 'off')).strip().lower() in ('1', 'on', 'true', 'yes')
FEATURE_PATTERNS = (
    ('专线', ('iplc', 'iepl', '专线', '專線')),
    ('家宽', ('家宽', '家寬', '家庭宽带')),
    ('IPv6', ('ipv6',)),
    ('0.5x', ('0.5x', '0.5倍', '0.5×')),
    ('中转', ('中转', '中轉')),
    ('TUD', ('tud',)),
    ('BGP', ('bgp',)),
)


def node_alias(value, limit=12):
    """Short display alias for a subscription name."""
    text = str(value or '').strip()
    text = re.split(r'[（(|\s]', text)[0].strip()
    return text[:limit]


def node_feature(name):
    """Pick one feature keyword from the node's original display name."""
    text = str(name or '').lower()
    for label, words in FEATURE_PATTERNS:
        if any(word in text for word in words):
            return label
    return ''


def naming_prefix(state, nodes, key, source_class):
    """Naming v2 source prefix: subscription alias, else public upstream alias."""
    sid = nodes[key][0] if isinstance(nodes.get(key), (tuple, list)) and nodes.get(key) else None
    source = state.get('sources', {}).get(sid, {}) if sid else {}
    owner = source.get('subscription_nodes') or {}
    subscriptions = source.get('subscriptions') or {}
    raw_owner = owner.get(key)
    owner_ids = raw_owner if isinstance(raw_owner, list) else [raw_owner]
    # A deduplicated node may belong to multiple Open-Box subscriptions.
    # Keep naming deterministic by using the first subscription ID in the
    # catalog's stable order while retaining all owners for metrics.
    sub = subscriptions.get(next((item for item in owner_ids if item), ''))
    if isinstance(sub, dict):
        alias = node_alias(sub.get('name'))
        if alias:
            return alias
    if source_class == '公益':
        raw = str(nodes[key][1].get('name') or '')
        if '|' in raw:
            tail = re.sub(r'-(free-nodes|free|nodes)$', '', raw.rsplit('|', 1)[1].strip())
            upstream = node_alias(tail)
            if upstream:
                return '公益-' + upstream
    return source_class


def stable_output_name_v2(state, fingerprint, prefix, region_name, feature=''):
    """Stable v2 identity: `别名-地区01[-特征]`; registry keeps the base name."""
    registry = state.setdefault('published_names', {})
    base = f'{prefix}-{region_name}'
    existing = registry.get(fingerprint)
    if isinstance(existing, str) and existing.startswith(base) and existing[len(base):].isdigit():
        name = existing
    else:
        next_numbers = state.setdefault('published_name_next', {})
        used = [
            int(value[len(base):])
            for value in registry.values()
            if isinstance(value, str) and value.startswith(base) and value[len(base):].isdigit()
        ]
        number = max(int(next_numbers.get(base, 1)), max(used, default=0) + 1)
        name = f'{base}{number:02d}'
        registry[fingerprint] = name
        next_numbers[base] = number + 1
    if feature and len(name) + 1 + len(feature) <= 40:
        return f'{name}-{feature}'
    return name


OPENBOX_TAG_ORDER = ('AI', 'YOUTUBE', 'SPOTIFY', 'X')
OPENBOX_TAG_CODES = {'AI': 'AI', 'YOUTUBE': 'YT', 'SPOTIFY': 'SP', 'X': 'X'}


def openbox_display_name(identity_name, verified):
    if not _switch('STEWARD_OPENBOX_SHORT_TAGS'):
        return identity_name
    tags = [OPENBOX_TAG_CODES[key] for key in OPENBOX_TAG_ORDER if key in set(verified or [])]
    return identity_name + (' ' + ''.join('【%s】' % tag for tag in tags) if tags else '')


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

    ha_enabled = os.getenv('STEWARD_HA_PHASES','off').strip().lower() in ('on','23','all')
    def node_score(e):
        return ha_score(e,now) if ha_enabled else _rank_for(e)

    records = {}
    for key, (sid, p, region) in sorted(nodes.items()):
        e = state['nodes'].get(key, {})
        source = state['sources'][sid]
        if source.get('level'):
            continue
        # Tier 2 nodes publish unconditionally; tier 1 nodes only top up a
        # policy that would otherwise be short (see PUBLISH_MIN_FILL). A
        # single lucky probe (tier 0) never reaches a client feed.
        tier = publish_tier(source, e, now)
        if tier < 1:
            continue
        service_ok=lambda service: _business_evidence_ok(
            e, service, now, 2 if _switch('STEWARD_BUSINESS_HYSTERESIS') else 1)
        labels = ['ALL'] + ([region] if region else []) + [k.upper() for k in SERVICES if service_ok(k)]
        if all(service_ok(k) for k in AI):
            labels.append('AI')
        rec = records.setdefault(proxy_ident(p), {'rows': [], 'tags': set(), 'policy_tags': set()})
        policy_tags = {item['id'] for item in policy_specs
                       if policy_matches(item, region, e, now, source, stable=False,
                                         min_streak=_business_min_streak(item))}
        all_policy_tags = policy_tags
        rec['rows'].append((node_score(e), sid, key, e, frozenset(labels), frozenset(all_policy_tags), tier))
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
                best = min(rows, key=lambda row: (-row[6], row[0], row[2]))
                pools.setdefault(label, []).append((best[0], fp, best[1], best[2], best[6]))
    else:
        for fp, rec in records.items():
            best = min(rec['rows'], key=lambda row: (-row[6], row[0], row[2]))
            for label in rec['tags']:
                pools.setdefault(label, []).append((best[0], fp, best[1], best[2], best[6]))
                limits.setdefault(label, limit)
                caps.setdefault(label, limit)

    def pick_pools(allowed=None):
        picked = {}
        selected_keys = {}
        for label, source_rows in pools.items():
            rows = [row for row in source_rows if allowed is None or row[1] in allowed]
            used = Counter()
            domains = Counter()
            chosen = []
            limit_for = limits.get(label, limit)
            cap = caps.get(label, 1)

            def take(candidates, target):
                while candidates and len(chosen) < target:
                    index = min(range(len(candidates)), key=lambda i: (
                        used[candidates[i][2]],
                        domains[fault_domain(nodes[candidates[i][3]][1])] if ha_enabled else 0,
                        candidates[i][0], candidates[i][1]))
                    _, fp, sid, key, _tier = candidates.pop(index)
                    if fp in chosen or used[sid] >= cap:
                        continue
                    chosen.append(fp)
                    used[sid] += 1
                    if ha_enabled:
                        domains[fault_domain(nodes[key][1])] += 1
                    selected_keys.setdefault(label, {})[fp] = key

            take([row for row in rows if row[4] >= 2], limit_for)
            # Top-up nodes still only fill the existing minimum, never the cap.
            take([row for row in rows if row[4] < 2], min(limit_for, PUBLISH_MIN_FILL))
            picked[label] = chosen
        return picked, selected_keys

    picked, selected_keys = pick_pools()

    def selected_key(fp):
        key = selected_keys.get('ALL', {}).get(fp)
        if key is not None:
            return key
        candidates = [mapping[fp] for mapping in selected_keys.values() if fp in mapping]
        return min(candidates, key=lambda key: (node_score(state['nodes'][key]), key))

    kept = _limited_region_roster(
        picked, nodes, selected_key,
        lambda fp: records[fp]['policy_tags'] if policy_specs else records[fp]['tags'],
        lambda fp: node_score(state['nodes'][selected_key(fp)]),
        lambda fp: publish_tier(state['sources'][nodes[selected_key(fp)][0]],
                                state['nodes'][selected_key(fp)], now),
    )
    if kept is not None:
        # Repick from original qualified candidates inside the capped roster.
        # This preserves keep/per_source/tier gates and restores ALL membership
        # for business nodes that missed the original per-policy cutoff.
        picked, selected_keys = pick_pools(kept)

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
            key = min(selected_for_node, key=lambda candidate: (node_score(state['nodes'][candidate]), candidate))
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
            if spec and policy_matches(spec,nodes[key][2],selected_evidence,now,selected_source,
                                       min_streak=_business_min_streak(spec)):
                verified.append(tag)
            # Candidate nodes are intentionally omitted from the published
            # high-availability feed; shortages remain visible in policy counts.
        base_health=health_summary(selected_evidence,'base')
        selection.append(dict(
            fingerprint=fp,key=key,policies=sorted(tags),verified_policies=sorted(verified),
            candidate_policies=sorted(candidate),health='verified' if verified else 'candidate',
            score=None if node_score(selected_evidence)>=10**9 else round(float(node_score(selected_evidence)),1),
            grade=health_grade(selected_source,selected_evidence,now) if ha_enabled else None,
            base=base_health,
        ))
        output = dict(proxy)
        source = state['sources'].get(nodes[key][0], {})
        source_class = str(source.get('class') or ('自有' if 'openbox' in str(source.get('label','')).lower() else '公益'))
        if source_class not in ('公益', '自有'):
            source_class = '自有' if source_class.lower() in ('openbox', 'open-box', 'custom') else '公益'
        region_name = REGION_NAMES.get(str(nodes[key][2] or '').upper(), '其他')
        business_tags = [] if _switch('STEWARD_STABLE_NAMES') else _business_policy_names(policy_specs, verified)
        suffix = ' · ' + '+'.join(business_tags) if business_tags else ''
        if NAMING_V2:
            prefix = naming_prefix(state, nodes, key, source_class)
            feature = node_feature(proxy.get('name'))
            identity_name = stable_output_name_v2(state, fp, prefix, region_name, feature)
        else:
            identity_name = stable_output_name(state, fp, source_class, region_name)
        if _switch('STEWARD_STABLE_NAMES'):
            output['name'] = identity_name
            output['openbox_name'] = openbox_display_name(identity_name, verified)
        else:
            output['name'] = identity_name + suffix
            output['openbox_name'] = output['name']
        while output['name'] in names:
            if NAMING_V2:
                identity_name = f'{prefix}-{region_name}{len(names) + 1:02d}' + (f'-{feature}' if feature else '')
            else:
                identity_name = f'{source_class}-{region_name}-{len(names) + 1:02d}'
            output['name'] = identity_name if _switch('STEWARD_STABLE_NAMES') else identity_name + suffix
            output['openbox_name'] = (openbox_display_name(identity_name, verified)
                                      if _switch('STEWARD_STABLE_NAMES') else output['name'])
        names.add(output['name'])
        selection[-1]['output_name'] = output['name']
        selection[-1]['openbox_name'] = output['openbox_name']
        sr_output = {k: v for k, v in output.items() if k != 'openbox_name'}
        sr.append(normalize(sr_output))
        openbox_output = dict(output)
        openbox_output['name'] = output['openbox_name']
        openbox_output.pop('openbox_name', None)
        clash.append('  - ' + json.dumps(openbox_output, ensure_ascii=False))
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
