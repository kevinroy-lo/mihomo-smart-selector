import os, time, json, secrets, tempfile, subprocess, fcntl, hashlib, ipaddress, socket, urllib.request as u, urllib.parse as url, yaml
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from pools import BREAKER_WINDOW, SERVICES, normalize, ident, proxy_ident, publish, publish_with_policies_details, current_base, due, record, rank, _rank_for, valid, health_summary, publish_tier, region_limit
import re, http.cookiejar, urllib.error as ue
from formats import parse_payload, singbox_outbound
TARGETS={'base':('https://www.gstatic.com/generate_204',204),'youtube':('https://www.youtube.com/generate_204',204),'spotify':('https://open.spotify.com/',200),'chatgpt':('https://chatgpt.com/',200),'gemini':('https://gemini.google.com/',200),'claude':('https://claude.ai/robots.txt',200)}
CUSTOM_TARGET_LIMIT=8
CUSTOM_TARGET_TIMEOUT=(500,15000)
# The router's transparent DNS may return synthetic benchmark addresses. They
# are not the destination IP and must not make an otherwise public hostname
# fail the SSRF guard before Mihomo resolves it through the proxy path.
SYNTHETIC_DNS_NETWORKS=(ipaddress.ip_network('198.18.0.0/15'),)
DEFAULT_POLICIES=[
    dict(id='ALL',name='全局高可用',region='',services=[],keep=30,per_source=15,batch_size=12,enabled=True),
    dict(id='AI',name='AI 通用',region='',services=['chatgpt','gemini','claude'],keep=15,per_source=8,batch_size=12,enabled=True),
    dict(id='YOUTUBE',name='YouTube',region='',services=['youtube'],keep=10,per_source=5,batch_size=12,enabled=True),
    dict(id='SPOTIFY',name='Spotify',region='',services=['spotify'],keep=15,per_source=8,batch_size=12,enabled=True),
    dict(id='US',name='美国',region='US',services=[],keep=15,per_source=8,batch_size=12,enabled=True),
    dict(id='HK',name='香港',region='HK',services=[],keep=15,per_source=8,batch_size=12,enabled=True),
    dict(id='JP',name='日本',region='JP',services=[],keep=15,per_source=8,batch_size=12,enabled=True),
    dict(id='SG',name='新加坡',region='SG',services=[],keep=15,per_source=8,batch_size=12,enabled=True),
    dict(id='TW',name='台湾',region='TW',services=[],keep=15,per_source=8,batch_size=12,enabled=True),
]
OPENBOX_PUBLIC_SOURCE_NAMES = frozenset({
    'github-pawdroid', 'github-freenodes', 'github-xyfqzy',
    'sunmiao-free-proxy-airport', 'zhuhaiuk-free-nodes',
    'passionsu-free-nodes', 'haiwanai-free-nodes',
})
class NoRedirect(u.HTTPRedirectHandler):
    def redirect_request(self,*args):return None
op=u.build_opener(u.ProxyHandler({}),NoRedirect())


def _feed_owner(file):
    raw=os.getenv('STEWARD_FEED_OWNER','').strip()
    feed_dir=os.getenv('STEWARD_FEED_DIR','').strip()
    if not raw or not feed_dir:
        return None
    try:
        uid,gid=(int(item,0) for item in raw.split(':',1))
        Path(file).resolve().relative_to(Path(feed_dir).resolve())
        return uid,gid
    except (ValueError,TypeError,OSError):
        return None


def atomic(file,obj):
    with tempfile.NamedTemporaryFile('w',dir=file.parent,delete=False,encoding='utf-8') as f:
        json.dump(obj,f,separators=(',',':'),ensure_ascii=False);f.flush();os.fsync(f.fileno())
    os.replace(f.name,file)
    owner=_feed_owner(file)
    if owner is not None:
        os.chown(file,*owner)


def publication_policy_groups(policies):
    """Map policy IDs to the current Open-Box group names."""
    regions = {'US': '美国', 'HK': '香港', 'JP': '日本', 'SG': '新加坡', 'TW': '台湾'}
    builtins = {
        'ALL': '所有-自动', 'AI': 'AI-通用', 'YOUTUBE': 'YouTube-自动',
        'SPOTIFY': 'Spotify-自动', **{key: value + '-自动' for key, value in regions.items()},
    }
    result = {}
    for policy in policies or []:
        policy_id = str(policy.get('id') or '').upper()
        if policy_id in builtins:
            result[policy_id] = builtins[policy_id]
        elif policy_id:
            label = str(policy.get('name') or policy_id).strip().replace(',', '')
            result[policy_id] = label if label.endswith('-自动') else label + '-自动'
    return result


def write_publication_artifacts(folder, snapshot, selection, state, cfg, nodes, policies=None):
    """Persist explainable selection/audit data without proxy credentials."""
    manifest=[]
    for row in selection or []:
        item=dict(row)
        node=nodes.get(row.get('key'),(None,{},''))
        source_meta=state['sources'].get(node[0], {})
        item['source_class']=str(source_meta.get('class') or ('自有' if 'openbox' in str(source_meta.get('label','')).lower() else '公益'))
        item['name']=str(row.get('output_name') or node[1].get('name','节点'))[:160]
        item['openbox_name']=str(row.get('openbox_name') or item['name'])[:160]
        item['region']=str(node[2] or '')
        item.pop('key',None)
        item.pop('fingerprint',None)
        manifest.append(item)
    policy_groups = publication_policy_groups(policies)
    policy_members = {}
    supplemental = {}
    for policy_id in policy_groups:
        members = []
        for row in manifest:
            verified = set(row.get('verified_policies') or [])
            if policy_id in verified:
                members.append(row['name'])
        policy_members[policy_id] = members
        if policy_id == 'AI':
            # Regional backups are an explicit, separate hint. They are not
            # verified AI members and must never pass the AI policy gate.
            supplemental['AI'] = [
                row['name'] for row in manifest
                if 'AI' not in set(row.get('verified_policies') or [])
                and row.get('region') in ('US', 'JP')
            ]
    artifact=dict(
        revision=ident({'at':snapshot.get('at'), 'openbox':snapshot.get('openbox','')}),
        at=snapshot.get('at',0),expires=snapshot.get('expires',0),
        counts=snapshot.get('counts',{}),total=snapshot.get('total',0),
        cooling=snapshot.get('cooling',0),selection=manifest,
        policy_groups=policy_groups,policy_members=policy_members,
        supplemental=supplemental,
        sources={sid:{'level':int(src.get('level',0)),'until':int(src.get('until',0)),
                      'errors':int(src.get('errors',0)),'at':int(src.get('at',0))}
                 for sid,src in state.get('sources',{}).items()},
        source_revision=cfg.get('_revision',''),
    )
    atomic(folder/'publication.json',artifact)
    history_path=folder/'publication-history.json'
    try:
        history=json.loads(history_path.read_text(encoding='utf-8'))
        if not isinstance(history,list): history=[]
    except (FileNotFoundError,json.JSONDecodeError,OSError):
        history=[]
    history.append({key:artifact[key] for key in ('revision','at','expires','counts','total','cooling','source_revision')})
    atomic(history_path,history[-30:])


SUB_HISTORY_DAYS=30


def _subscription_state(candidates,healthy,expire_at,used,total,enabled,now,tested=None):
    if enabled:return 'paused'
    if expire_at and expire_at<now:return 'expired'
    if total and used>=total:return 'expired'
    if candidates and tested == 0:return 'untested'
    if not candidates or not healthy:return 'dead'
    if healthy/max(1,candidates)<0.25:return 'degraded'
    return 'ok'


def write_subscriptions(folder,state,now,selection,cfg,policies):
    """Per-subscription health metrics for the panel, without credentials.

    Reads the source caches/evidence already in state; writes
    subscriptions.json (current) and subscription-history.json (daily rollup
    used for multi-day ratios). Never invents probe results.
    """
    business_ids={str(item.get('id')) for item in (policies or [])
                  if item.get('services') or item.get('custom_targets')}
    by_key={row.get('key'):row for row in (selection or []) if row.get('key')}
    published_fingerprints={str(row.get('fingerprint')) for row in (selection or [])
                            if row.get('fingerprint')}
    published_keys=set(by_key)
    rows=[]
    for spec in cfg.get('sources',[]):
        if spec.get('enabled',True) is not True:continue
        sid=ident(spec['url']);source=state['sources'].get(sid)
        if not source:continue
        cache=source.get('cache') or {}
        evidence=state.get('nodes',{})
        meta=source.get('subscriptions') or {}
        owner=source.get('subscription_nodes') or {}
        label=str(source.get('label') or spec.get('name') or sid)
        src_host=''
        try:src_host=url.urlsplit(str(spec.get('url') or '')).hostname or ''
        except ValueError:src_host=''

        def aggregate(keys):
            tested=healthy=tier2=0;per={}
            for key in keys:
                ev=evidence.get(key) or {}
                if health_summary(ev,'base').get('attempts'):tested+=1
                if not source.get('level') and current_base(source,ev,now):healthy+=1
                if publish_tier(source,ev,now)>=2:tier2+=1
                row=by_key.get(key)
                if row:
                    for pid in (row.get('verified_policies') or []):
                        if pid in business_ids:per[pid]=per.get(pid,0)+1
            return tested,healthy,tier2,per

        if meta:
            keys_by={}
            for key in cache:
                raw=owner.get(key)
                subs=raw if isinstance(raw,list) else [raw]
                for sub in subs:
                    if sub in meta:keys_by.setdefault(sub,[]).append(key)
            for sub,info in meta.items():
                keys=keys_by.get(sub,[])
                tested,healthy,tier2,per=aggregate(keys)
                used=int(info.get('trafficUsed') or 0);total=int(info.get('trafficTotal') or 0)
                expire=int(info.get('expireAt') or 0)
                enabled=bool(info.get('enabled'))
                row=dict(id=str(sub),name=str(info.get('name') or sub),host=str(info.get('host') or ''),
                         kind='openbox',source=sid,enabled=enabled,
                         candidates=len(keys),tested=tested,healthy=healthy,tier2=tier2,
                         business=per,business_total=sum(1 for key in keys if by_key.get(key) and
                             set(by_key[key].get('verified_policies') or []) & business_ids),
                         expire_at=expire,traffic=dict(used=used,total=total),
                         updated_at=int(info.get('updatedAt') or 0),
                         refresh=dict(at=int(source.get('at',0)),ok=not bool(source.get('errors')),
                                      error=str(info.get('error') or '')),
                         state=_subscription_state(len(keys),healthy,expire,used,total,enabled,now,tested))
                rows.append(row)
        else:
            keys=list(cache)
            tested,healthy,tier2,per=aggregate(keys)
            rows.append(dict(id=sid,name=label,host=src_host,kind='public',source=sid,enabled=True,
                             candidates=len(keys),tested=tested,healthy=healthy,tier2=tier2,
                             business=per,business_total=sum(1 for key in keys if by_key.get(key) and
                                 set(by_key[key].get('verified_policies') or []) & business_ids),
                             expire_at=0,traffic=dict(used=0,total=0),updated_at=int(source.get('at',0)),
                             refresh=dict(at=int(source.get('at',0)),ok=not bool(source.get('errors')),
                                          error=''),
                             state=_subscription_state(len(keys),healthy,0,0,0,False,now,tested)))
    history_path=folder/'subscription-history.json'
    try:
        history=json.loads(history_path.read_text(encoding='utf-8'))
        if not isinstance(history,dict):history={}
    except (FileNotFoundError,json.JSONDecodeError,OSError):
        history={}
    day=time.strftime('%Y-%m-%d',time.localtime(now))
    today={}
    for row in rows:
        today[row['id']]=dict(candidates=row['candidates'],healthy=row['healthy'],
                              tier2=row['tier2'],business=row['business_total'])
    history[day]=today
    keep=sorted(history)[-SUB_HISTORY_DAYS:]
    history={k:history[k] for k in keep}
    for row in rows:
        recent=[history[d][row['id']] for d in keep[-7:] if row['id'] in history.get(d,{})]
        if recent:
            n=len(recent)
            row['ratios']=dict(days=n,
                availability=round(sum(x['healthy']/max(1,x['candidates']) for x in recent)/n,3),
                stable=round(sum(x['tier2']/max(1,x['candidates']) for x in recent)/n,3),
                business=round(sum(x['business']/max(1,x['candidates']) for x in recent)/n,3))
        else:
            row['ratios']=dict(days=0,availability=0,stable=0,business=0)
        row['history']=[dict(d=d,**history[d][row['id']]) for d in keep if row['id'] in history.get(d,{})]
    atomic(history_path,history)
    atomic(folder/'subscriptions.json',dict(at=now,window=dict(days=len(keep)),subscriptions=rows))


POLICY_REGIONS={'','US','HK','JP','SG','TW','KR','UK','DE','CN'}


def _default_policies():
    return [dict(item,services=list(item['services']),custom_targets=list(item.get('custom_targets') or [])) for item in DEFAULT_POLICIES]


def _custom_target_key(target):
    """Stable evidence key for one public HTTPS probe target."""
    material=[str(target['url']),int(target['expected_status']),int(target['timeout_ms'])]
    return 'custom:'+hashlib.sha256(json.dumps(material,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()[:24]


def _validate_custom_target(value):
    if not isinstance(value,dict) or set(value)-{'name','url','expected_status','timeout_ms'}:
        return None
    name=str(value.get('name') or '').strip()
    address=str(value.get('url') or '').strip()
    status=value.get('expected_status',200)
    timeout=value.get('timeout_ms',3500)
    if not name or len(name)>48 or any(char in name for char in '\r\n\t'):
        return None
    if not address or len(address)>2048:
        return None
    try:
        parsed=url.urlsplit(address)
        if parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.fragment:
            return None
        if parsed.port not in (None,443):
            return None
        host=parsed.hostname.lower()
        if host in ('localhost',) or any(host.endswith(suffix) for suffix in ('.local','.lan','.internal','.home.arpa')):
            return None
        try:
            ip=ipaddress.ip_address(host)
        except ValueError:
            ip=None
        if ip is not None and (not ip.is_global or ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast):
            return None
    except ValueError:
        return None
    if type(status) is not int or not 100<=status<=599:
        return None
    if type(timeout) is not int or not CUSTOM_TARGET_TIMEOUT[0]<=timeout<=CUSTOM_TARGET_TIMEOUT[1]:
        return None
    return dict(name=name,url=address,expected_status=status,timeout_ms=timeout)


def _custom_target_specs(policies):
    specs={}
    for policy in policies or []:
        for raw in policy.get('custom_targets') or []:
            target=_validate_custom_target(raw)
            if target:
                specs[_custom_target_key(target)]=target
    return specs


def _public_target_resolution(address):
    """Return True for public DNS answers, False for private answers, None when DNS is temporarily unavailable."""
    parsed=url.urlsplit(address)
    host=parsed.hostname
    if not host:
        return False
    try:
        literal=ipaddress.ip_address(host)
    except ValueError:
        literal=None
    if literal is not None:
        return bool(literal.is_global and not literal.is_private and not literal.is_loopback
                    and not literal.is_link_local and not literal.is_unspecified
                    and not literal.is_multicast and not literal.is_reserved)
    try:
        answers=socket.getaddrinfo(host,443,socket.AF_UNSPEC,socket.SOCK_STREAM)
    except socket.gaierror:
        return None
    addresses=[]
    for answer in answers:
        try:
            address=ipaddress.ip_address(str(answer[4][0]).split('%',1)[0])
        except (IndexError,ValueError):
            continue
        if any(address in network for network in SYNTHETIC_DNS_NETWORKS):
            continue
        addresses.append(address)
    if not addresses:
        # Every answer was synthetic fake-IP. Let the proxy core resolve the
        # hostname; a synthetic answer alone is not evidence of a private host.
        return True if answers else None
    return all(address.is_global and not address.is_private and not address.is_loopback
               and not address.is_link_local and not address.is_unspecified
               and not address.is_multicast and not address.is_reserved
               for address in addresses)


def _policy_target_keys(policy):
    targets=[]
    for service in policy.get('services') or []:
        if service not in targets:
            targets.append(service)
    for raw in policy.get('custom_targets') or []:
        target=_validate_custom_target(raw)
        if target:
            key=_custom_target_key(target)
            if key not in targets:
                targets.append(key)
    return targets


def load_policies(folder):
    path=folder/'managed'/'policies.json'
    try:
        raw=json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        defaults=_default_policies()
        try:
            path.parent.mkdir(parents=True,exist_ok=True)
            atomic(path,{'policies':defaults})
        except OSError:
            return None
        return defaults
    except (json.JSONDecodeError,OSError):
        return None
    if not isinstance(raw,dict) or not isinstance(raw.get('policies'),list):
        return None
    items=raw['policies']
    if not 1<=len(items)<=16:
        return None
    allowed={'id','name','region','services','custom_targets','keep','per_source','batch_size','enabled'}
    rows=[];seen=set();has_all=False
    for item in items:
        if not isinstance(item,dict) or set(item)-allowed:
            return None
        pid=str(item.get('id','')).strip().upper()
        if not re.fullmatch(r'[A-Z][A-Z0-9_-]{0,15}',pid) or pid in seen:
            return None
        name=str(item.get('name') or '').strip()
        region=str(item.get('region') or '').strip().upper()
        enabled=item.get('enabled')
        if not name or len(name)>32 or region not in POLICY_REGIONS or type(enabled) is not bool:
            return None
        values={
            'keep':item.get('keep'),
            'per_source':item.get('per_source'),
            'batch_size':item.get('batch_size'),
        }
        if any(type(value) is not int or value<1 or value>maximum
               for (value,maximum) in ((values['keep'],128),(values['per_source'],128),(values['batch_size'],100))):
            return None
        services=item.get('services',[])
        if not isinstance(services,list):
            return None
        clean=[]
        for service in services:
            service=str(service).strip().lower()
            if service not in SERVICES or service in clean:
                return None
            clean.append(service)
        custom_targets=item.get('custom_targets',[])
        if not isinstance(custom_targets,list) or len(custom_targets)>CUSTOM_TARGET_LIMIT:
            return None
        clean_targets=[];target_keys=set();target_names=set()
        for raw_target in custom_targets:
            target=_validate_custom_target(raw_target)
            if target is None:
                return None
            target_key=_custom_target_key(target);name_key=str(target['name']).casefold()
            if target_key in target_keys or name_key in target_names:
                return None
            target_keys.add(target_key);target_names.add(name_key);clean_targets.append(target)
        row=dict(id=pid,name=name,region=region,services=clean,
                 custom_targets=clean_targets,
                 keep=values['keep'],per_source=values['per_source'],
                 batch_size=values['batch_size'],enabled=enabled)
        rows.append(row);seen.add(pid)
        if pid=='ALL':
            if not enabled:
                return None
            has_all=True
    if not has_all:
        return None
    return [row for row in rows if row['enabled']]


def policy_due_jobs(nodes,state,now,policy,budget=None):
    """Build one explicit manual batch under the shared per-tick probe budget."""
    region=policy.get('region','')
    targets=tuple(_policy_target_keys(policy))
    candidates=[]
    for key,(sid,_proxy,node_region) in nodes.items():
        if region and str(node_region or '').upper()!=region: continue
        source=state['sources'].get(sid,{})
        if source.get('level',0)>0: continue
        evidence=state['nodes'].setdefault(key,{})
        base_ok=current_base(source,evidence,now)
        # An explicit regional batch exists to fill an evidence shortage. Put
        # nodes without a fresh successful base result first; the previous
        # ordering put healthy nodes (priority 0) ahead of the shortage and
        # repeatedly spent the batch on the same already-verified entries.
        if not base_ok:
            last_at=int((evidence.get('base',{}) or {}).get('at',0) or 0)
            # An explicit business batch must spend its first probes on the
            # target itself for base-healthy nodes; only fall back to base
            # checks when no base-healthy candidate is available.
            candidates.append((1 if targets else 0,last_at,key,'base'))
            continue
        if targets:
            for target in targets:
                candidates.append((0,evidence.get(target,{}).get('at',0),key,target))
        else:
            candidates.append((1,evidence.get('base',{}).get('at',0),key,'base'))
    candidates.sort(key=lambda row:(row[0],row[1],row[2],row[3]))
    unique=[]
    seen=set()
    for row in candidates:
        marker=(row[2],row[3])
        if marker in seen: continue
        seen.add(marker);unique.append(row[-2:])
    cap=policy['batch_size'] if budget is None else min(policy['batch_size'],max(0,budget))
    return unique[:cap], len({row[2] for row in candidates})


def policy_probe_status(nodes,state,now,policies,jobs=()):
    """Sanitized per-policy evidence counts. Never turns a missing probe into a failure."""
    pending=set()
    for job in jobs or []:
        if isinstance(job,(list,tuple)) and len(job)>=2:
            pending.add((str(job[0]),str(job[1])))
    eligible=[]
    for key,(sid,proxy,region) in nodes.items():
        source=state.get('sources',{}).get(sid,{})
        evidence=state.get('nodes',{}).get(key,{})
        if source.get('level'):continue
        if current_base(source,evidence,now):eligible.append((key,evidence))
    out={}
    for policy in policies or []:
        if not policy.get('enabled',True):continue
        pid=str(policy.get('id') or '').upper()
        keys=_policy_target_keys(policy)
        if not keys:continue
        counts=dict(candidates=len(eligible),base_healthy=len(eligible),unmeasured=0,passed=0,failed=0,stale=0,pending=0)
        for key,evidence in eligible:
            states=[]
            for target in keys:
                row=evidence.get(target) or {}
                attempts=int((evidence.get('metrics',{}).get(target) or {}).get('attempts',0) or 0)
                if (key,target) in pending:states.append('pending')
                elif not row and not attempts:states.append('unmeasured')
                elif row and 0<=now-int(row.get('at',0))<(1800 if target=='base' else 3600):
                    states.append('passed' if row.get('ms',0)>0 else 'failed')
                else:states.append('stale')
            for name in ('passed','pending','failed','stale','unmeasured'):
                if name in states:
                    counts[name]+=1;break
        out[pid]=counts
    return dict(at=now,policies=out)

def _row_sub_ids(source,key):
    raw=(source.get('subscription_nodes') or {}).get(key)
    ids=raw if isinstance(raw,list) else ([raw] if raw else [])
    return [str(item) for item in ids if item][:16]

def pool_view(nodes,state,now,selection,cfg):
    source_names={ident(spec.get('url','')):spec.get('name','未命名来源') for spec in cfg.get('sources',[])}
    active_fingerprints={str(item.get('fingerprint')) for item in selection if item.get('fingerprint')}
    selection_by_key={item.get('key'):item for item in selection if item.get('key')}
    rows=[]
    standby_candidates={}
    for key,(sid,proxy,region) in nodes.items():
        source=state['sources'].get(sid,{})
        evidence=state['nodes'].get(key,{})
        source_class=str(source.get('class') or ('自有' if 'openbox' in str(source.get('label','')).lower() else '公益'))
        selected=selection_by_key.get(key)
        fingerprint=proxy_ident(proxy)
        eligible_for_row=(selected is not None and not source.get('level') and (
            current_base(source,evidence,now) or any(
                policy in {'US','HK','JP','SG','TW','YOUTUBE'} for policy in selected.get('policies',[])
            )))
        if eligible_for_row:
            base_health=health_summary(evidence,'base')
            rows.append(dict(id=key[:16],name=str(selected.get('output_name') or proxy.get('name','节点'))[:160],
                             source=source_names.get(sid,sid[:12]),source_class=source_class,region=region or '未识别',subscription_ids=_row_sub_ids(source,key),
                             protocol=str(proxy.get('type','')),
                             score=round(float(rank(evidence)),1) if _rank_for(evidence)<10**9 else None,
                             delay_ms=base_health['last_ms'],success_rate=base_health['success_rate'],
                             policies=selected['policies'],last_probe=base_health['last_at'],
                             health=selected.get('health','candidate'),role='active',
                             verified_policies=selected.get('verified_policies',[]),
                             candidate_policies=selected.get('candidate_policies',[]),
                             attempts=base_health['attempts'],successes=base_health['successes'],
                             consecutive_failures=base_health['consecutive_failures']))
        if (fingerprint in active_fingerprints or source.get('level')
                or not current_base(source,evidence,now)):
            continue
        candidate=dict(key=key,fingerprint=fingerprint,sid=sid,proxy=proxy,region=region,
                       score=rank(evidence),evidence=evidence,source_class=source_class)
        previous=standby_candidates.get(fingerprint)
        if previous is None or candidate['score']<previous['score']:
            standby_candidates[fingerprint]=candidate

    rows.sort(key=lambda row:(row['score'] is None,row['score'] or 0,row['name']))
    try:per_source=max(0,min(20,int(os.getenv('STEWARD_RESERVE_PER_SOURCE','5'))))
    except (TypeError,ValueError):per_source=5
    try:total_limit=max(0,min(40,int(os.getenv('STEWARD_RESERVE_TOTAL','10'))))
    except (TypeError,ValueError):total_limit=10
    source_counts=Counter()
    standby=[]
    remaining=list(standby_candidates.values())
    while remaining and len(standby)<total_limit and per_source:
        eligible=[item for item in remaining if source_counts[item['sid']]<per_source]
        if not eligible:break
        item=min(eligible,key=lambda value:(source_counts[value['sid']],value['score'],value['fingerprint']))
        remaining.remove(item);source_counts[item['sid']]+=1
        health=health_summary(item['evidence'],'base')
        standby.append(dict(
            id=item['key'][:16],name=str(item['proxy'].get('name','节点'))[:160],
            source=source_names.get(item['sid'],item['sid'][:12]),source_class=item['source_class'],
            subscription_ids=_row_sub_ids(state['sources'].get(item['sid'],{}),item['key']),
            region=item['region'] or '未识别',protocol=str(item['proxy'].get('type','')),
            score=round(float(item['score']),1),delay_ms=health['last_ms'],
            success_rate=health['success_rate'],last_probe=health['last_at'],
            health='verified',role='standby',verified_policies=[],candidate_policies=['ALL'],
            attempts=health['attempts'],successes=health['successes'],
            consecutive_failures=health['consecutive_failures']))
    return dict(at=now,total=len(rows),nodes=rows,standby_total=len(standby),standby=standby,
                standby_limits=dict(per_source=per_source,total=total_limit))

def entries(raw,sid,region_hint=''):
    if len(raw)>4194304:raise ValueError('large source')
    if any(isinstance(t,(yaml.tokens.AliasToken,yaml.tokens.AnchorToken)) for t in yaml.scan(raw)):raise ValueError('yaml references')
    data=parse_payload(raw);out={}
    if not isinstance(data,list) or len(data)>5000:raise ValueError('source size')
    for item in data:
        try:
            p=dict(item);name=str(p.pop('name','')) or 'Node'
            normalize(dict(p,name='Lab'))
            region=region_hint.upper() if str(region_hint or '').upper() in ('HK','JP','US','SG','TW') else next((k for k,pat in [('HK',r'香港|🇭🇰|Hong\s*Kong|(?<![A-Z])HK(?![A-Z])'),('JP',r'日本|🇯🇵|Japan|(?<![A-Z])JP(?![A-Z])'),('US',r'美国|美國|🇺🇸|United\s+States|(?<![A-Z])US(?![A-Z])'),('SG',r'新加坡|🇸🇬|Singapore|(?<![A-Z])SG(?![A-Z])'),('TW',r'台湾|台灣|臺灣|🇹🇼|Taiwan|Taipei|(?<![A-Z])TW(?![A-Z])')] if re.search(pat,name,re.I)),'')
            p['name']=name
            out[ident([sid,p])]=(sid,p,region)
        except (TypeError,ValueError,AttributeError,KeyError):continue
    if not out:raise ValueError('empty source')
    return out

def _read_dns_name(packet, offset):
    labels=[]; jumped=False; resume=offset; seen=set()
    while True:
        if offset>=len(packet): raise ValueError('short DNS name')
        if offset in seen: raise ValueError('DNS name loop')
        seen.add(offset); length=packet[offset]
        if length==0:
            offset+=1
            if not jumped: resume=offset
            return '.'.join(labels),resume
        if length & 0xC0 == 0xC0:
            if offset+1>=len(packet): raise ValueError('short DNS pointer')
            target=((length & 0x3F)<<8)|packet[offset+1]
            name,_=_read_dns_name(packet,target); labels.append(name)
            if not jumped: resume=offset+2; jumped=True
            return '.'.join(labels),resume
        if length>63 or offset+1+length>len(packet): raise ValueError('bad DNS label')
        labels.append(packet[offset+1:offset+1+length].decode('idna'))
        offset+=1+length


def _public_ipv4_answers(host):
    """Resolve source hosts outside Open-Box's synthetic DNS namespace."""
    servers=[item.strip() for item in os.getenv('STEWARD_PROBE_DNS_SERVERS','223.5.5.5,119.29.29.29').split(',') if item.strip()]
    query_id=secrets.randbelow(65536); labels=host.rstrip('.').split('.')
    question=b''.join(bytes([len(label)])+label.encode('idna') for label in labels)+b'\0'+(1).to_bytes(2,'big')+(1).to_bytes(2,'big')
    packet=query_id.to_bytes(2,'big')+b'\x01\x00'+(1).to_bytes(2,'big')+b'\0\0\0\0\0\0'+question
    for server in servers:
        try:
            with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
                sock.settimeout(3);sock.sendto(packet,(server,53)); response,_=sock.recvfrom(4096)
            if len(response)<12 or int.from_bytes(response[:2],'big')!=query_id:continue
            flags=int.from_bytes(response[2:4],'big'); count=int.from_bytes(response[6:8],'big')
            if flags & 0x000F: continue
            offset=12;_,offset=_read_dns_name(response,offset); offset+=4; addresses=[]
            for _ in range(count):
                _,offset=_read_dns_name(response,offset)
                if offset+10>len(response): raise ValueError('short DNS RR')
                rtype=int.from_bytes(response[offset:offset+2],'big'); rdlength=int.from_bytes(response[offset+8:offset+10],'big'); offset+=10
                rdata=response[offset:offset+rdlength]; offset+=rdlength
                if rtype==1 and len(rdata)==4:
                    address=ipaddress.ip_address(rdata)
                    if address.is_global and not address.is_multicast and not address.is_reserved: addresses.append(address)
            if addresses:return addresses
        except (OSError,ValueError,UnicodeError):
            continue
    return []


def fetch(addr):
    if str(addr).startswith('file://'):
        path=url.urlsplit(addr).path
        if not path or not os.path.isfile(path):
            raise ValueError('local source missing')
        return Path(path).read_bytes()
    a=url.urlsplit(addr)
    import ipaddress, socket, http.client, ssl
    trusted_http = (
        a.scheme == 'http' and a.hostname in ('192.168.1.50','192.168.3.1')
        and a.port == 8199 and not a.username and not a.fragment
    )
    if trusted_http:
        conn=http.client.HTTPConnection(a.hostname,a.port,timeout=10)
        try:
            conn.request('GET',url.urlunsplit(('','',a.path or '/',a.query,'')),headers={'User-Agent':'clash.meta'})
            with conn.getresponse() as r:
                if r.status!=200:raise ValueError('bad response')
                return r.read(4194305)
        finally:conn.close()
    if a.scheme!='https' or not a.hostname or a.username or a.fragment:raise ValueError('trusted HTTPS URL required')
    if a.port not in (443,None) or a.username is not None or a.path.startswith('/sub/v1/'):
        raise ValueError('invalid source')
    # Resolve with public DNS so Open-Box Fake-IP cannot trip the SSRF guard.
    try:
        literal=ipaddress.ip_address(a.hostname)
        ips=[literal]
    except ValueError:
        ips=_public_ipv4_answers(a.hostname)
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

def _openbox_headers(base, **extra):
    """Use one same-origin header contract for every Open-Box POST."""
    base = str(base).rstrip('/')
    headers = {'Content-Type': 'application/json', 'Origin': base, 'Referer': base + '/'}
    headers.update(extra)
    return headers


def _openbox_preview(client,base,source_url='',source_content=''):
    payload={'content':source_content} if source_content else {'url':source_url}
    req=u.Request(base+'/api/openbox/subscriptions/preview',data=json.dumps(payload).encode(),headers=_openbox_headers(base, Accept='application/x-ndjson'),method='POST')
    result=None
    with client.open(req,timeout=60) as response:
        for line in response:
            try:
                event=json.loads(line)
            except (TypeError,ValueError):
                continue
            if isinstance(event.get('result'),dict):
                result=event['result']
    if not isinstance(result,dict) or not isinstance(result.get('nodes'),list):
        raise ValueError('Open-Box subscription preview failed')
    return result


def _openbox_node_share(client,base,source_url,original_tag,canonical_name='',source_content=''):
    payload={'content':source_content,'originalTag':original_tag} if source_content else {'url':source_url,'originalTag':original_tag}
    payload=json.dumps(payload).encode()
    req=u.Request(base+'/api/openbox/subscriptions/node-share',data=payload,headers=_openbox_headers(base),method='POST')
    with client.open(req,timeout=20) as response:
        result=json.load(response)
    link=result.get('link') if isinstance(result,dict) else None
    if not isinstance(link,str) or not link:
        raise ValueError('Open-Box node share returned no link')
    parsed=parse_payload(link.encode())
    if not parsed:
        raise ValueError('Open-Box node share returned no proxy')
    # Open-Box preview carries the renamed canonical tag. The share endpoint
    # may omit it, so the preview tag must survive this boundary.
    canonical=str(canonical_name or result.get('name') or '').strip()
    if canonical:
        for proxy in parsed:
            if isinstance(proxy,dict):
                proxy['name']=canonical
    return parsed


def _prefix_openbox_nodes(parsed,source_name):
    out=[]
    for item in parsed:
        if not isinstance(item,dict):
            continue
        proxy=dict(item)
        # Open-Box's tag is the operator's canonical rename. Keep it intact so
        # Shadowrocket and other clients can continue matching region groups.
        proxy['name']=str(proxy.get('name') or '节点').strip()
        out.append(proxy)
    return out


def _subscription_source_url(subscription):
    urls=subscription.get('urls')
    if isinstance(urls,str):
        urls=[urls]
    if isinstance(urls,(list,tuple)):
        for item in urls:
            value=str(item or '').strip()
            if value:
                return value
    return str(subscription.get('url') or '').strip()


def _openbox_share_items(client,base,items,source_url,source_content,source_name):
    """Convert preview items through node-share while preserving canonical tags."""
    nodes=[]
    def share(item):
        original=str(item.get('originalTag') or '').strip()
        canonical=str(item.get('tag') or item.get('name') or '').strip()
        if not original:
            return []
        try:
            return _prefix_openbox_nodes(
                _openbox_node_share(client,base,source_url,original,canonical,source_content),
                source_name,
            )
        except (TypeError,ValueError,KeyError,ue.HTTPError,ue.URLError):
            return []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for parsed in pool.map(share,items):
            nodes.extend(parsed)
    return nodes


def _openbox_subscription_nodes(client,base,subscription):
    """Read one subscription through Open-Box's parsed-node API only.

    Open-Box owns subscription fetching, DNS handling, format parsing and
    canonical node tags.  Steward must not fall back to fetching the raw URL:
    doing so creates a second DNS/parser path and can see Open-Box Fake-IP.
    The subscription's original name remains in the returned source metadata.
    """
    source_name=str(subscription.get('name') or 'Open-Box source').strip()
    source_url=_subscription_source_url(subscription)
    source_content=str(subscription.get('content') or '').strip()
    if not (source_url or source_content):
        raise ValueError('Open-Box subscription has no URL or local content')
    # Preview/share is the single source of truth for parsed node fields and
    # canonical names.  Do not call fetch() here, even when preview fails.
    preview=_openbox_preview(client,base,source_url,source_content)
    items=[item for item in preview['nodes'] if isinstance(item,dict)]
    nodes=_openbox_share_items(client,base,items,source_url,source_content,source_name)
    if not nodes:
        raise ValueError('Open-Box returned no complete renamed nodes')
    return nodes


def openbox_catalog(spec, now):
    base=os.environ.get('OPENBOX_BASE_URL','http://iStoreOS:3036').rstrip('/')
    password=Path(os.environ.get('OPENBOX_PASSWORD_FILE','/run/secrets/openbox_password')).read_text().strip()
    jar=http.cookiejar.CookieJar();client=u.build_opener(u.ProxyHandler({}),u.HTTPCookieProcessor(jar))
    req=u.Request(base+'/api/auth/login',data=json.dumps({'password':password}).encode(),headers=_openbox_headers(base),method='POST')
    with client.open(req,timeout=12) as r:
        auth=json.load(r)
    if auth.get('authenticated') is not True:raise ValueError('Open-Box authentication failed')
    with client.open(u.Request(base+'/api/openbox/subscriptions'),timeout=20) as response:
        subscriptions=json.load(response).get('subscriptions',[])
    subscriptions=[
        item for item in subscriptions
        if isinstance(item,dict)
        and item.get('enabled',True) is False
        and str(item.get('name') or '').strip().lower() not in OPENBOX_PUBLIC_SOURCE_NAMES
        and item.get('name') not in ('NodeSteward高可用','SubsCheckPro精选')
    ]
    # Only Open-Box-disabled records are Steward inputs. Open-Box-enabled
    # subscriptions remain owned by Open-Box's kernel and probe allocation.
    def load(item):
        try:
            return item,_openbox_subscription_nodes(client,base,item),''
        except Exception as exc:
            print('Open-Box subscription refresh failed:',type(exc).__name__,flush=True)
            return item,[],type(exc).__name__
    def describe(item,nodes,error=''):
        key=str(item.get('id') or item.get('name') or '').strip()
        source_url=_subscription_source_url(item)
        host=url.urlsplit(source_url).hostname if source_url else ''
        usage=item.get('usage') if isinstance(item.get('usage'),dict) else {}
        try:
            used=int(usage.get('download') or 0)+int(usage.get('upload') or 0)
        except (TypeError,ValueError):
            used=0
        def _int(value):
            try:
                return int(value or 0)
            except (TypeError,ValueError):
                return 0
        return key,dict(id=key,name=str(item.get('name') or key).strip(),
                        enabled=item.get('enabled',True) is not False,host=host or '本地内容',
                        nodeCount=len(nodes),error=str(error or ''),
                        expireAt=_int(usage.get('expire')),trafficTotal=_int(usage.get('total')),
                        trafficUsed=used,updatedAt=_int(item.get('updatedAt')))
    out={};attribution={};meta={};sid=ident(spec['url'])
    # Source-level concurrency keeps the first post-migration refresh below
    # the worker's tick interval without flooding the low-power router.
    with ThreadPoolExecutor(max_workers=4) as pool:
        for item,parsed,error in pool.map(load,subscriptions):
            key,info=describe(item,parsed,error)
            if not key:continue
            meta[key]=info
            if not parsed:continue
            try:
                sub=entries(yaml.safe_dump({'proxies':parsed},allow_unicode=True,sort_keys=False).encode(),sid)
            except ValueError:
                continue
            # Keep every subscription ownership. A node can be identical
            # across two subscriptions; the catalog key is deduplicated, but
            # the panel must count that node under both original names.
            for node_key in sub:
                owners=attribution.setdefault(node_key,[])
                if key not in owners:owners.append(key)
            out.update(sub)
            meta[key]['nodeCount']=len(sub)
    if not out:raise ValueError('Open-Box produced no convertible subscription nodes')
    return out,attribution,meta

def retain_public_probe_history(sid, source, parsed, evidence, now):
    """Bridge a pure public-feed rename within one fresh source generation.

    Never synthesize a result, extend its lifetime, or merge duplicate rows.
    The scheduler still decides when probes are due and if a node qualifies.
    """
    previous = source.get('cache') or {}
    if (not previous or source.get('level') or source.get('class') != '公益'
            or not 0 <= now - source.get('at', 0) < 21600):
        return 0

    def unique(rows):
        index = {}
        for key, (owner, proxy, region) in rows.items():
            if owner != sid or key != ident([sid, proxy]):
                continue
            fp = proxy_ident(proxy)
            index[fp] = None if fp in index else (key, region)
        return index

    old = unique(previous)
    moved = 0
    for fp, entry in unique(parsed).items():
        if not entry or not old.get(fp):
            continue
        new_key, region = entry
        old_key, old_region = old[fp]
        if new_key in evidence or old_key in parsed or region != old_region:
            continue
        prior = evidence.get(old_key) or {}
        base = prior.get('base') or {}
        if (base.get('generation', 0) != source.get('generation', 0)
                or not 0 <= now - base.get('at', 0) < 1800 or not base.get('at')):
            continue
        # Keep failures too. No timestamp or success counter is changed.
        evidence[new_key] = evidence.pop(old_key)
        moved += 1
    return moved


def _openbox_refresh_request(folder):
    path=folder/'managed'/'openbox-refresh-request.json'
    try:
        request=json.loads(path.read_text(encoding='utf-8'))
    except (FileNotFoundError,json.JSONDecodeError,OSError):
        return set()
    ids=request.get('subscription_ids',[]) if isinstance(request,dict) else []
    return {str(item).strip() for item in ids if str(item).strip()}


def catalog(cfg,state,now,get=fetch,force_openbox_ids=None):
    live={};sources=state['sources'];active=set()
    force_openbox_ids=set(force_openbox_ids or ())
    for spec in cfg['sources']:
        if spec.get('enabled',True) is not True:continue
        sid=ident(spec['url']);active.add(sid);s=sources.setdefault(sid,{})
        s['class']=str(spec.get('source_class') or ('自有' if spec.get('kind') == 'openbox' else '公益'))
        s['label']=str(spec.get('name') or s['class'])
        if spec.get('kind')=='openbox' or str(spec.get('id','')).lower().startswith('openbox') or str(spec.get('name','')).lower().startswith('open-box'):
            known_ids={str(item) for item in (s.get('subscriptions') or {})}
            forced=bool(known_ids & force_openbox_ids)
            if forced or now>=s.get('next',0):
                try:
                    parsed,attribution,subscriptions=openbox_catalog(spec,now)
                    previous=s.get('cache',{})
                    if len(previous)>=40 and len(parsed)<max(10,len(previous)//4):
                        digest=ident(sorted(parsed))
                        if s.get('small_catalog_digest')==digest:
                            s['small_catalog_count']=int(s.get('small_catalog_count',0))+1
                        else:
                            s['small_catalog_digest']=digest;s['small_catalog_count']=1
                        if s['small_catalog_count']<3:
                            raise ValueError('Open-Box refresh returned an unexpectedly small catalog')
                    s.pop('small_catalog_count',None);s.pop('small_catalog_digest',None)
                    s.update(cache=parsed,at=now,next=now+3600,errors=0,
                             subscriptions=subscriptions,subscription_nodes=attribution)
                except Exception as exc:
                    s['errors']=s.get('errors',0)+1
                    s['next']=now+min(3600,60*2**min(5,s['errors']-1))
                    print('Open-Box source refresh failed:',type(exc).__name__,flush=True)
        elif now>=s.get('next',0) or spec.get('refresh',0)!=s.get('refresh',0):
            s['refresh']=spec.get('refresh',0)
            try:
                parsed=entries(get(spec['url']),sid, spec.get('region_hint',''))
                retained=retain_public_probe_history(sid,s,parsed,state['nodes'],now)
                if retained:
                    print('public catalog: retained evidence after rename:',retained,flush=True)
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

def _exploration_swaps(nodes, state, now, jobs, regional_successes):
    """Return (index to defer, new key) pairs. Never mutate the baseline plan."""
    sources, evidence = state['sources'], state['nodes']
    service_count = sum(target != 'base' for _, target in jobs)
    slots = min(2, service_count - 4)
    if slots <= 0:
        return []
    # A first/failed check has no useful evidence to lend. Defer the freshest
    # successes first; an unrefreshed result automatically ages out of lending.
    donors = []
    pending = Counter()
    for index, (key, target) in enumerate(jobs):
        if target == 'base':
            pending[nodes[key][0]] += 1
            continue
        e = evidence[key]
        if valid(e, target, now) and not e[target].get('fail'):
            age = now - e[target]['at']
            if age <= 1800:
                donors.append((age, index))
    if not donors:
        return []

    # Leave breaker headroom even if every planned base check fails. Never
    # borrow a recovery turn or advance a failed candidate's retry deadline.
    room = {}
    for sid, source in sources.items():
        if source.get('level') or source.get('until', 0) > now:
            continue
        failures = 0
        for success in reversed(source.get('window', [])):
            if success:
                break
            failures += 1
        room[sid] = BREAKER_WINDOW - 1 - failures - pending[sid]

    scheduled = {key for key, _ in jobs}
    used, candidates = set(), []
    firsts = Counter()
    for key, (sid, proxy, region) in nodes.items():
        e = evidence[key]
        tested = (e.get('base') or e.get('samples') or e.get('recent', {}).get('base')
                  or e.get('metrics', {}).get('base', {}).get('attempts'))
        if tested or key in scheduled:
            used.add(proxy_ident(proxy))
            if key in scheduled and not tested:
                firsts[sid] += 1
        elif room.get(sid, 0) > 0:
            candidates.append((key, sid, str(region or '').upper(), proxy_ident(proxy)))
    if not candidates:
        return []

    # Rotate ties even when only one service slot can be borrowed. Leave one
    # opportunity every fifth minute for the large unclassified catalog.
    minute = now // 60
    order = sorted(room)
    turn = {sid: (i - minute) % len(order) for i, sid in enumerate(order)}
    coverage = regional_successes.copy()
    swaps = []
    # At equal age preserve the original scheduler's higher-priority checks.
    for _, index in sorted(donors, key=lambda pair: (pair[0], -pair[1]))[:slots]:
        prefer_unknown = not swaps and minute % 5 == 0

        def priority(row):
            key, sid, region, _ = row
            return (firsts[sid], turn[sid], (not region) != prefer_unknown,
                    coverage[region], key)

        pick = min((row for row in candidates if room[row[1]] > 0 and row[3] not in used),
                   key=priority, default=None)
        if pick is None:
            break
        key, sid, region, fp = pick
        swaps.append((index, key))
        used.add(fp)
        room[sid] -= 1
        firsts[sid] += 1
        coverage[region] += 1
    return swaps


def schedule(nodes,state,now,budget=12,limit=30,hard_regions=False,probe_targets=None,target_regions=None):
    # Persist each source's turn so even a single slot per round makes progress.
    # Service probes are expensive; only rank-selected base-healthy nodes get
    # them. Optional exploration runs after the baseline queues are drained.
    refresh,discover,tests={},{},{}
    out=[]
    ready=[]
    regional_ready={region:[] for region in ('US','HK','JP','SG','TW')}
    regional_successes=Counter()
    source_ready=Counter()
    recovery_history=Counter()
    # Maintain enough verified nodes to fill the active per-source publication
    # cap plus a separate measured standby tier.
    try:active_per_source=max(1,min(128,int(os.getenv('STEWARD_ACTIVE_PER_SOURCE','15'))))
    except (TypeError,ValueError):active_per_source=15
    try:reserve_per_source=max(0,min(20,int(os.getenv('STEWARD_RESERVE_PER_SOURCE','5'))))
    except (TypeError,ValueError):reserve_per_source=5
    try:
        source_ready_target=max(1,min(128,int(os.getenv(
            'STEWARD_READY_TARGET', str(active_per_source + reserve_per_source)
        ))))
    except (TypeError,ValueError):
        source_ready_target=active_per_source + reserve_per_source
    for k,(sid,p,region) in nodes.items():
        s=state['sources'][sid];e=state['nodes'].setdefault(k,{})
        if s.get('level'):
            metric=(e.get('metrics') or {}).get('base',{}) or {}
            recent=(e.get('recent') or {}).get('base',[]) or []
            if (int(metric.get('successes',0) or 0)>0
                    or any(isinstance(value,(int,float)) and value>0 for value in recent)):
                recovery_history[sid]=1
        if s.get('until',0)>now:continue
        if current_base(s,e,now):
            row=(rank(e),k)
            source_ready[sid]+=1
            ready.append(row)
            region=str(region or '').upper()
            if region in regional_ready:
                regional_ready[region].append(row)
                regional_successes[region]+=1
    ready.sort();
    for rows in regional_ready.values(): rows.sort()
    # Reserve discovery slots for every requested region. Without this
    # stratification, the first 90 healthy nodes can all be US/unknown and
    # permanently starve HK/JP/SG/TW publication quotas.
    short=[];short_keys=set()
    for region in ('US','HK','JP','SG','TW'):
        for row in regional_ready[region][:15]:
            if row[1] not in short_keys:
                short.append(row);short_keys.add(row[1])
    for row in ready:
        if len(short)>=limit:break
        if row[1] not in short_keys:
            short.append(row);short_keys.add(row[1])
    short_keys={k for _,k in short}
    catalog_regions={str(region or '').upper() for _sid,_proxy,region in nodes.values()}
    regional_contract=hard_regions and set(regional_ready).issubset(catalog_regions)
    need_regions=regional_contract and any(len(regional_ready[region])<15 for region in regional_ready)
    need=len(short)<limit or need_regions
    regional_scheduled=Counter()
    source_discovery_scheduled=Counter()
    discovery_limited={}
    for sid,source in state.get('sources',{}).items():
        # Open-Box aggregates many subscriptions behind one source. Capping
        # discovery after the source has enough healthy nodes leaves whole
        # subscriptions permanently untested, so it must stay discoverable.
        is_openbox=('open-box' in str(source.get('label') or '').lower()
                    or bool(source.get('subscriptions')))
        discovery_limited[sid]=bool(
            (source.get('refresh')
             or str(source.get('class') or '') == '自有'
             or 'Open-Box' in str(source.get('label') or ''))
            and not is_openbox
        )
    # For aggregated Open-Box sources, prefer untested nodes belonging to a
    # subscription that currently has no healthy node at all. This keeps a
    # large source from starving a small subscription behind unrelated nodes.
    subscription_priority={}
    for sid,source in state.get('sources',{}).items():
        owners=source.get('subscription_nodes') or {}
        subs=source.get('subscriptions') or {}
        if not owners or not subs:continue
        healthy_counts=Counter()
        for key,row in (source.get('cache') or {}).items():
            if not current_base(source,state.get('nodes',{}).get(key,{}),now):continue
            own=owners.get(key) or []
            if isinstance(own,str):own=[own]
            for sub in own:healthy_counts[sub]+=1
        # A subscription with no/few healthy nodes is the one the panel will
        # call dead or degraded; keep feeding it untested candidates before
        # unrelated subscriptions that already have a healthy roster.
        low={sub for sub in subs if healthy_counts[sub] < 5}
        if low:
            for key,own in owners.items():
                own=own if isinstance(own,list) else [own]
                subscription_priority[key]=0 if any(sub in low for sub in own) else 1
    for k,(sid,p,region) in nodes.items():
        s=state['sources'][sid];e=state['nodes'][k]
        if s.get('until',0)>now:continue
        recovering = bool(s.get('level')) and now >= int(s.get('until', 0) or 0)
        metric=(e.get('metrics') or {}).get('base',{}) or {}
        recent=(e.get('recent') or {}).get('base',[]) or []
        recovery_candidate = recovering and (
            not e.get('base')
            or int(metric.get('successes', 0) or 0) > 0
            or any(isinstance(value, (int, float)) and value > 0 for value in recent)
        )
        if k in short_keys:
            if recovery_candidate:
                discover.setdefault(sid,[]).append((e.get('base',{}).get('at',0),k,'base'))
            elif due(e,'base',now):refresh.setdefault(sid,[]).append((e.get('base',{}).get('at',0),k,'base'))
            if not s.get('level'):
                for svc in SERVICES:
                    if due(e,svc,now):tests.setdefault(sid,[]).append((e.get(svc,{}).get('at',0),k,svc))
                for target in (probe_targets or {}):
                    allowed_regions=(target_regions or {}).get(target,set())
                    node_region=str(region or '').upper()
                    if allowed_regions and '' not in allowed_regions and node_region not in allowed_regions:
                        continue
                    if due(e,target,now):tests.setdefault(sid,[]).append((e.get(target,{}).get('at',0),k,target))
        else:
            # A cooling source is already past its normal retry gate when it
            # reaches this branch. Its old base row commonly has fail > 0,
            # which makes due() back off for up to four hours and leaves the
            # source with no recovery probe at all. Recovery must be allowed
            # to choose from that historical catalog immediately; the
            # recovery_key below still prefers nodes with prior successes.
            if (recovery_candidate or due(e,'base',now)) and (need or not e.get('base')) and (not discovery_limited[sid] or source_ready[sid] < source_ready_target or recovering):
                discover.setdefault(sid,[]).append((e.get('base',{}).get('at',0),k,'base'))
    for group in (refresh,discover,tests):
        if group is tests:
            # Keep a complete AI evidence set together on scarce probe budgets.
            # This lets a 12-probe round validate all three AI services on all
            # three candidate nodes before spending leftover capacity on media.
            priority={'chatgpt':4,'gemini':3,'claude':2,'youtube':1,'spotify':0}
            hysteresis=os.getenv('STEWARD_BUSINESS_HYSTERESIS','').strip().lower() in ('1','on','true','yes')
            for q in group.values():
                # Queues are consumed from the end; give AI jobs the highest
                # ordering value so the complete AI set is serviced first.
                # A timeout-retained service is rechecked before ordinary work.
                if hysteresis:
                    q.sort(key=lambda row:(1 if (state['nodes'].get(row[1],{}).get('recheck') or {}).get(row[2]) is not None else 0,row[0],priority.get(row[2],0),row[1]))
                else:
                    q.sort(key=lambda row:(row[0],priority.get(row[2],0),row[1]))
                custom=[row for row in q if str(row[2]).startswith('custom:')]
                if custom:
                    # pop() consumes the end of the queue. Alternate custom
                    # business targets with built-in services so a scarce
                    # service budget is shared: custom probes cannot starve
                    # AI/YouTube/Spotify evidence, and vice versa.
                    builtin=[row for row in q if not str(row[2]).startswith('custom:')]
                    custom_pop=sorted(custom,key=lambda row:(-row[0],row[1]))[::-1]
                    builtin_pop=list(reversed(builtin))
                    mixed=[]
                    for index in range(max(len(custom_pop),len(builtin_pop))):
                        if index<len(custom_pop):mixed.append(custom_pop[index])
                        if index<len(builtin_pop):mixed.append(builtin_pop[index])
                    q[:]=mixed[::-1]
        else:
            for q in group.values():
                if group is discover:
                    buckets={region:[] for region in ('US','HK','JP','SG','TW')}
                    unknown=[]
                    for row in q:
                        region=str(nodes[row[1]][2] or '').upper()
                        (buckets[region] if region in buckets else unknown).append(row)
                    for rows in buckets.values(): rows.sort(key=lambda row:(row[0],row[1]))
                    unknown.sort(key=lambda row:(row[0],row[1]))
                    ordered=[]
                    while any(buckets.values()):
                        for region in ('US','HK','JP','SG','TW'):
                            if buckets[region]: ordered.append(buckets[region].pop(0))
                    ordered.extend(unknown)
                    order_index={row[1]:i for i,row in enumerate(ordered)}
                    q.sort(key=lambda row:order_index.get(row[1],len(order_index)),reverse=True)
                else:
                    q.sort(reverse=True)
    order=sorted(set(refresh)|set(discover)|set(tests))
    ix=state.get('turn',0)%max(1,len(order));order=order[ix:]+order[:ix];state['turn']=ix+1
    phase_counts={'active_refresh':0,'discovery':0,'service':0}
    recovery_scheduled=Counter()
    try:recovery_batch=max(2,min(8,int(os.getenv('STEWARD_RECOVERY_BATCH','4'))))
    except (TypeError,ValueError):recovery_batch=4

    def take_job(group,sid,preferred=None):
        """Take one due job while preserving per-source and recovery limits."""
        q=group.get(sid)
        if not q:return None
        source=state['sources'][sid]
        if group is discover and discovery_limited[sid]:
            recovering=bool(source.get('level')) and now>=int(source.get('until',0) or 0)
            remaining=source_ready_target-source_ready[sid]-source_discovery_scheduled[sid]
            if remaining<=0 and not recovering:return None
        if group is tests:
            job=q.pop()
        else:
            if preferred is not None and preferred in q:
                index=q.index(preferred)
            elif source.get('level'):
                def recovery_key(i):
                    row=q[i]
                    evidence=state['nodes'].get(row[1],{}) or {}
                    metric=(evidence.get('metrics') or {}).get('base',{}) or {}
                    recent=(evidence.get('recent') or {}).get('base',[]) or []
                    successes=int(metric.get('successes',0) or 0)
                    attempts=int(metric.get('attempts',0) or 0)
                    has_history=successes>0 or any(isinstance(v,(int,float)) and v>0 for v in recent)
                    return (0 if has_history else 1,-successes/max(1,attempts),
                            -successes,int(metric.get('consecutive_failures',0) or 0),
                            -int(metric.get('last_at',0) or 0),row[0],row[1])
                index=min(range(len(q)),key=recovery_key)
            else:
                index=min(range(len(q)),key=lambda i:(
                    subscription_priority.get(q[i][1],1) if group is discover else 0,
                    (regional_successes.get(str(nodes[q[i][1]][2] or '').upper(),0)
                     +regional_scheduled.get(str(nodes[q[i][1]][2] or '').upper(),0))
                    if str(nodes[q[i][1]][2] or '').upper() in regional_ready else 1_000_000,
                    q[i][0],q[i][1]))
            job=q.pop(index)
            if group is discover:source_discovery_scheduled[sid]+=1
            node_region=str(nodes[job[1]][2] or '').upper()
            if node_region in regional_ready:regional_scheduled[node_region]+=1
        source['service_next']=group is not tests
        if group is not tests:source['base_turn']=(source.get('base_turn',0)+1)%5
        if source.get('level') and group is not tests:
            if recovery_history[sid]:source['recovery_mode']=True
            recovery_scheduled[sid]+=1
            recovery_limit=recovery_batch if recovery_history[sid] else 1
            if recovery_scheduled[sid]>=recovery_limit:
                for base_group in (refresh,discover):base_group.pop(sid,None)
        return job

    def run_phase(group,limit):
        taken=0
        while len(out)<budget and taken<limit:
            progress=False
            for sid in order:
                if taken>=limit or len(out)>=budget:break
                job=take_job(group,sid)
                if job is None:continue
                out.append(job[-2:]);taken+=1;progress=True
                if group is refresh:phase_counts['active_refresh']+=1
                elif group is discover:phase_counts['discovery']+=1
                else:phase_counts['service']+=1
            if not progress:break
        return taken

    # Contractual regional shortages remain the first claim on the budget.
    # Once those are filled, ordinary operation gets explicit service floors.
    while need_regions and len(out)<budget:
        deficient={region for region in regional_ready if regional_successes[region]<15}
        pending=[]
        for queue_name,group in (('discover',discover),('refresh',refresh)):
            for sid,q in group.items():
                for row in q:
                    node_region=str(nodes[row[1]][2] or '').upper()
                    if node_region not in deficient:continue
                    evidence=state['nodes'].get(row[1],{}) or {}
                    metric=(evidence.get('metrics') or {}).get('base',{}) or {}
                    recent=(evidence.get('recent') or {}).get('base',[]) or []
                    has_history=(int(metric.get('successes',0) or 0)>0
                                 or any(isinstance(v,(int,float)) and v>0 for v in recent))
                    source=state['sources'].get(sid,{})
                    pending.append((0 if source.get('level') and has_history else 1,
                                    regional_successes[node_region]+regional_scheduled[node_region],
                                    0 if queue_name=='discover' else 1,row[0],row[1],sid,group,row,node_region))
        if not pending:break
        _recovery,_load,_kind,_at,_key,sid,group,row,node_region=min(pending)
        job=take_job(group,sid,preferred=row)
        if job is None:continue
        out.append(job[-2:])
        phase_counts['discovery' if group is discover else 'active_refresh']+=1
        need_regions=any(regional_successes[r]+regional_scheduled[r]<15 for r in regional_ready)

    if not need_regions and len(out)<budget:
        available=budget-len(out)
        # At 24/min this is 14 active refresh, 6 discovery, 4 service checks;
        # at 12/min it naturally scales to 7/3/2. Empty classes lend capacity.
        active_floor=available*60//100
        discovery_floor=available*25//100
        service_floor=available-active_floor-discovery_floor
        run_phase(refresh,active_floor)
        run_phase(discover,discovery_floor)
        run_phase(tests,service_floor)
        # Borrow unused slots one at a time across the same classes. Rotate the
        # first class so a sparse refresh queue cannot starve discovery.
        borrow_groups=(refresh,discover,tests)
        start=state.get('phase_turn',0)%len(borrow_groups)
        borrowed_any=True
        while len(out)<budget and borrowed_any:
            borrowed_any=False
            for offset in range(len(borrow_groups)):
                group=borrow_groups[(start+offset)%len(borrow_groups)]
                if run_phase(group,1):borrowed_any=True
                if len(out)>=budget:break
            start=(start+1)%len(borrow_groups)
        state['phase_turn']=(state.get('phase_turn',0)+1)%len(borrow_groups)
    state['scheduler']={'at':int(now),'budget':int(budget),**phase_counts}
    mode = os.getenv('STEWARD_EXPLORATION', 'off').strip().lower()
    if mode in ('shadow', 'on'):
        summary = state['scheduler']
        try:
            swaps = _exploration_swaps(nodes, state, now, out, regional_successes + regional_scheduled)
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            # Optional planning must never suppress the original jobs.
            summary['exploration'] = dict(mode=mode, proposed=0, applied=0, error=type(exc).__name__)
            return out
        applied = len(swaps) if mode == 'on' else 0
        summary['exploration'] = dict(mode=mode, proposed=len(swaps), applied=applied)
        if applied:
            deferred = {index for index, _ in swaps}
            out = [job for index, job in enumerate(out) if index not in deferred]
            out.extend((key, 'base') for _, key in swaps)
            for _, key in swaps:
                source = state['sources'][nodes[key][0]]
                source['service_next'] = True
                source['base_turn'] = (source.get('base_turn', 0) + 1) % 5
            summary['discovery'] += applied
            summary['service'] -= applied
    return out

def probe_proxy(p,name):
    out=dict(p,name=name)
    if out.get('skip-cert-verify') is True or out.get('type') in ('anytls','hysteria2','trojan'):
        out['skip-cert-verify']=True
    return out


class ProbeResult(int):
    """Integer delay that may carry an explicit timeout classification."""
    def __new__(cls, value, outcome=None):
        result=int.__new__(cls,int(value))
        result.outcome=outcome
        return result


class Core:
    def __init__(self,folder,proxies):
        self.secret=secrets.token_hex(24);self.base='http://127.0.0.1:19091/'
        core_config={'external-controller':'127.0.0.1:19091','secret':self.secret,'proxies':proxies,'rules':['MATCH,REJECT']}
        routing_mark=os.getenv('STEWARD_PROBE_ROUTING_MARK','').strip()
        if routing_mark:
            try:
                core_config['routing-mark']=int(routing_mark,0)
            except ValueError as exc:
                raise RuntimeError('invalid STEWARD_PROBE_ROUTING_MARK') from exc
        dns_servers=[item.strip() for item in os.getenv('STEWARD_PROBE_DNS_SERVERS','').split(',') if item.strip()]
        if dns_servers:
            core_config['dns']={
                'enable':True,'ipv6':False,'enhanced-mode':'redir-host',
                'nameserver':dns_servers,'proxy-server-nameserver':dns_servers,
            }
        atomic(folder/'config.yaml',core_config)
        self.p=subprocess.Popen([os.getenv('STEWARD_CORE','/lab/mihomo'),'-d',str(folder)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            ready_timeout=max(3.0,float(os.getenv('STEWARD_CORE_READY_TIMEOUT','30')))
        except ValueError:
            ready_timeout=30.0
        attempts=max(60,int(ready_timeout*20))
        for _ in range(attempts):
            if self.p.poll()!=None:break
            try:
                loaded=self.get('proxies')['proxies']
                if all(item['name'] in loaded for item in proxies):return
            except (OSError,KeyError,ValueError):pass
            time.sleep(.05)
        self.close();raise RuntimeError('probe core unavailable')
    def get(self,path,timeout=6.0):
        with op.open(u.Request(self.base+path,headers={'Authorization':'Bearer '+self.secret}),timeout=timeout) as r:return json.load(r)
    def probe(self,k,target,custom_specs=None):
        spec=(custom_specs or {}).get(target)
        if spec is None:
            addr,status=TARGETS[target];timeout=3500
        else:
            addr,status,timeout=spec['url'],spec['expected_status'],spec['timeout_ms']
            public=_public_target_resolution(addr)
            if public is False:
                return 0
            if public is None:
                return None
        qs=url.urlencode(dict(url=addr,timeout=timeout,expected=status,priority='background'))
        request_timeout=6 if spec is None else timeout/1000+2
        try:return int(self.get('proxies/'+k+'/delay?'+qs,timeout=request_timeout)['delay'])
        except u.HTTPError as ex:
            if ex.code==504:return ProbeResult(0,'timeout')
            return 0 if ex.code in (503,) else None
        except ue.URLError as ex:
            if isinstance(getattr(ex,'reason',None),(socket.timeout,TimeoutError)):
                return ProbeResult(0,'timeout')
            return None
        except (socket.timeout,TimeoutError):return ProbeResult(0,'timeout')
        except (OSError,ValueError,KeyError):return None
    def close(self):
        self.p.terminate()
        try:self.p.wait(timeout=3)
        except subprocess.TimeoutExpired:self.p.kill();self.p.wait()

def write_batch(folder, status, policy_id='', total=0, completed=0, jobs=None, started_at=None, finished_at=None, error=''):
    atomic(folder/'managed'/'batch.json', dict(
        status=status, policy_id=policy_id, total=total, completed=completed,
        jobs=jobs or [], started_at=started_at or 0, finished_at=finished_at or 0,
        error=error,
    ))


def run_request_lock(folder):
    path=folder/'managed'/'run.lock'
    path.parent.mkdir(parents=True,exist_ok=True)
    handle=path.open('a+')
    fcntl.flock(handle,fcntl.LOCK_EX)
    return handle


def read_run_request(folder):
    path=folder/'managed'/'run-request.json'
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
    except json.JSONDecodeError:
        path.unlink(missing_ok=True)
        return None
    except OSError:
        return None


def apply_jobs(nodes,state,now,jobs,engine,workers,custom_specs=None):
    if not jobs: return 0
    with tempfile.TemporaryDirectory() as d:
        keys=sorted(set(k for k,_ in jobs if k in nodes))
        if not keys: return 0
        core=engine(Path(d),[probe_proxy(nodes[k][1],k) for k in keys])
        try:
            def probe(job):
                k,target=job
                if custom_specs:
                    return job,core.probe(k,target,custom_specs)
                return job,core.probe(k,target)
            if workers>1:
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    probed=list(pool.map(probe,jobs))
            else:
                probed=[probe(job) for job in jobs]
            completed=0
            for (k,service),ms in probed:
                if k not in nodes: continue
                s=state['sources'][nodes[k][0]];e=state['nodes'][k]
                if s.get('until',0)>now or (service!='base' and not current_base(s,e,now)): continue
                outcome=getattr(ms,'outcome',None)
                record(s,e,service,ms,now,outcome=outcome);completed+=1
            return completed
        finally: core.close()


def refresh_batch(folder, nodes, state, now, policies, engine, workers, budget, custom_specs=None):
    # Keep the handoff lock until the probe core is closed. The API uses the
    # same non-blocking lock, so a stale-looking batch cannot overlap a live
    # batch whose status write has not caught up yet.
    lock=run_request_lock(folder)
    try:
        request=read_run_request(folder)
        if not request:
            return 0
        policy_id=str(request.get('policy_id','')).upper() if isinstance(request,dict) else ''
        policy=next((item for item in policies if item['id']==policy_id),None)
        request_path=folder/'managed'/'run-request.json'
        if not policy:
            write_batch(folder,'failed',policy_id=policy_id,error='策略不存在或未启用')
            request_path.unlink(missing_ok=True)
            return 0
        jobs,total=policy_due_jobs(nodes,state,now,policy,budget=budget)
        started=int(time.time())
        write_batch(folder,'running',policy_id=policy_id,total=len(jobs),completed=0,
                    jobs=jobs,started_at=started,finished_at=0)
        request_path.unlink(missing_ok=True)
        try:
            completed=apply_jobs(nodes,state,now,jobs,engine,workers,custom_specs)
            write_batch(folder,'completed',policy_id=policy_id,total=len(jobs),completed=completed,
                        jobs=jobs,started_at=started,finished_at=int(time.time()))
        except Exception as exc:
            write_batch(folder,'failed',policy_id=policy_id,total=len(jobs),completed=0,
                        jobs=jobs,started_at=started,finished_at=int(time.time()),error=type(exc).__name__)
        # Reserve the planned probes even if some fail: auto scheduling may use
        # only the unused portion of this tick's cap.
        return len(jobs)
    finally:
        lock.close()


def tick(folder,cfg,now,get=fetch,engine=Core,budget=12,workers=1):
    file=folder/'state.json';dest=folder/'current.json'
    state=json.loads(file.read_bytes()) if file.exists() else dict(sources={},nodes={})
    policies=load_policies(folder)
    # An invalid policy document is an operator-visible stop condition. Do not
    # consume requests, probe nodes, or replace the last known-good publication.
    if policies is None:return None
    refresh_ids=_openbox_refresh_request(folder)
    nodes=catalog(cfg,state,now,get,refresh_ids)
    if refresh_ids:
        # Open-Box has already completed the upstream refresh before this
        # marker is written.  The marker only bridges that event to Feed;
        # consume it after catalog() has re-read the parsed node snapshot.
        (folder/'managed'/'openbox-refresh-request.json').unlink(missing_ok=True)
    custom_specs=_custom_target_specs(policies)
    target_regions={}
    for policy in policies:
        scope=str(policy.get('region') or '').upper()
        for target in _policy_target_keys(policy):
            target_regions.setdefault(target,set()).add(scope)
    required_policies = [str(item).upper() for item in cfg.get('required', ['ALL']) if item]
    hard_regions = {"US","HK","JP","SG","TW"}.issubset(set(required_policies))
    used=refresh_batch(folder,nodes,state,now,policies,engine,workers,budget,custom_specs)
    jobs=schedule(nodes,state,now,budget=max(0,budget-used),limit=90,hard_regions=hard_regions,
                  probe_targets=custom_specs,target_regions=target_regions)
    if jobs: apply_jobs(nodes,state,now,jobs,engine,workers,custom_specs)
    atomic(file,state)
    # Evidence status is independent of publication gating: an empty business
    # group must still explain whether nodes were probed, pending, or never tried.
    try:
        atomic(folder/'policy-probe-status.json',policy_probe_status(nodes,state,now,policies,jobs))
    except Exception:
        pass
    if 'exploration' in state.get('scheduler', {}):
        # Log only aggregate scheduling counters, never identities or targets.
        print('scheduler:', json.dumps(state['scheduler'], sort_keys=True), flush=True)
    if cfg.get('_revision'):
        rows={}
        for spec in cfg['sources']:
            if not spec.get('enabled',True):continue
            sid=ident(spec['url']); s=state['sources'][sid]
            selected=[k for k in s.get('cache',{}) if k in nodes]
            healthy=sum(1 for k in selected if not s.get('level') and current_base(s,state['nodes'][k],now))
            row: dict = dict(at=s.get('at',0),next=s.get('next',0),until=s.get('until',0),
                errors=s.get('errors',0),candidates=len(selected),refresh=s.get('refresh',0),
                healthy=healthy)
            subscriptions=s.get('subscriptions') or {}
            if subscriptions:
                # Per Open-Box subscription breakdown: the panel lists the
                # subscriptions that are disabled in Open-Box read-only and
                # flags the ones that yield no usable node.
                owner=s.get('subscription_nodes') or {}
                counts={}
                for k in selected:
                    raw=owner.get(k)
                    keys=raw if isinstance(raw,list) else [raw]
                    evidence=state['nodes'].get(k,{})
                    attempts=health_summary(evidence,'base').get('attempts',0)
                    for key in keys:
                        if not key:continue
                        item=counts.setdefault(key,[0,0,0])
                        item[0]+=1
                        if attempts:item[2]+=1
                        if not s.get('level') and current_base(s,evidence,now):item[1]+=1
                row['subscriptions']=[dict(id=v.get('id'),name=v.get('name'),host=v.get('host',''),
                        enabled=bool(v.get('enabled')),nodeCount=v.get('nodeCount',0),
                        candidates=counts.get(key,[0,0,0])[0],healthy=counts.get(key,[0,0,0])[1],
                        tested=counts.get(key,[0,0,0])[2],
                        failed=max(0,counts.get(key,[0,0,0])[2]-counts.get(key,[0,0,0])[1]))
                    for key,v in subscriptions.items()]
            rows[spec['id']]=row
        atomic(folder/'summary.json',dict(revision=cfg['_revision'],rows=rows))
    try:
        selection=None
        if policies:
            required_policies = [str(item).upper() for item in cfg.get('required', ['ALL']) if item]
            snap,selection=publish_with_policies_details(
                nodes,state,now,
                required=required_policies,
                policies=policies,
            )
            # Keep the previous feed live until the explicitly requested
            # regional contract is complete. The shared region cap is an
            # upper bound, so it overrides per-policy minimums that would make
            # a capped pool impossible to publish. Legacy deployments still
            # retain their original minimums when the cap is unset/0.
            regional_contract={"US","HK","JP","SG","TW"}.issubset(set(required_policies))
            region_cap=region_limit()
            minimums={str(item.get('id')):15 for item in policies
                      if regional_contract and item.get('id') in ('US','HK','JP','SG','TW') and item.get('enabled',True)}
            all_minimum=75
            if region_cap:
                minimums={label:1 for label in minimums}
                all_minimum=1
            if regional_contract and (
                set(minimums) != {'US','HK','JP','SG','TW'} or any(
                    int(str(snap.get('counts',{}).get(label,0))) < limit
                    for label,limit in minimums.items()
                ) or int(str(snap.get('counts',{}).get('ALL',0))) < all_minimum
            ):
                return None
        else:
            snap=publish(nodes,state,now,required=cfg.get('required',['ALL']))
    except ValueError:
        # A partial or empty round must never remove the last known-good feed.
        return None
    atomic(dest,snap)
    if policies:
        atomic(folder/'pool.json',pool_view(nodes,state,now,selection or [],cfg))
        write_publication_artifacts(folder,snap,selection or [],state,cfg,nodes,policies)
        write_subscriptions(folder,state,now,selection or [],cfg,policies)
        atomic(file,state)
    return snap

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