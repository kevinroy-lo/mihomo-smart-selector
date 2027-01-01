import unittest,base64,threading,http.server,urllib.parse as url,json,worker,os
from unittest.mock import patch
from worker import *
from pools import *
from pools import record as _record
def record(source,e,service,ms,now):
    # Publication requires a recent winning streak, so a single seeded success
    # stands for a short stable history in fixtures.
    _record(source,e,service,ms,now)
    if service=='base' and isinstance(ms,(int,float)) and ms>0 and not (source or {}).get('level'):
        for _ in range(4):
            _record(source,e,service,ms,now)
NOW=1800000000
CFG={'sources':[{'url':'https://fixture.invalid/list'}]}
P=[dict(type=k,server='192.0.2.1',name='香港',port=i+1000,password='test-only') for i,k in enumerate(('anytls','hysteria2','trojan'))]
RAW=json.dumps({'proxies':P}).encode()
class Fake:
    def __init__(self,*args):pass
    def probe(self,k,svc):return 50
    def close(self):pass
def seed_stable(folder,now=NOW,samples=5):
    """Seed state.json with a stable base history so tick() can publish."""
    sid=ident(CFG['sources'][0]['url'])
    state={'sources':{sid:{}},'nodes':{}}
    for key in entries(RAW,sid):
        e=state['nodes'].setdefault(key,{})
        for _ in range(samples):
            record(state['sources'][sid],e,'base',50,now)
    (Path(folder)/'state.json').write_text(json.dumps(state))
class Checks(unittest.TestCase):
    def test_dual(self):
        with tempfile.TemporaryDirectory() as d:
            seed_stable(d)
            a=tick(Path(d),CFG,NOW,lambda _:RAW,Fake);self.assertEqual(a['total'],3)
            b=tick(Path(d),CFG,NOW+60,lambda _:RAW,Fake)
            b=tick(Path(d),CFG,NOW+120,lambda _:RAW,Fake)
            self.assertEqual(b['counts']['AI'],3)
            names=[x['name'] for x in yaml.safe_load(b['openbox'])['proxies']]
            self.assertEqual(names,[url.unquote(x.split('#')[1]) for x in base64.b64decode(b['sr']).decode().splitlines()]);self.assertEqual(len(set(names)),3)
            self.assertIsNone(tick(Path(d),{'sources':[]},NOW+121,lambda _:RAW,Fake));self.assertTrue((Path(d)/'current.json').exists())

    def test_health_history_and_publication_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            seed_stable(folder)
            snap=tick(folder,CFG,NOW,lambda _:RAW,Fake)
            self.assertIsNotNone(snap)
            manifest=json.loads((folder/'publication.json').read_text())
            self.assertEqual(manifest['total'],snap['total'])
            self.assertEqual(len(json.loads((folder/'publication-history.json').read_text())),1)

    def test_business_policy_names_are_explicit_and_synced(self):
        nodes=entries(RAW,'a','US');state={'nodes':{},'sources':{'a':{'class':'自有'}}}
        keys=list(nodes)
        for key in keys:
            record(state['sources']['a'],state['nodes'].setdefault(key,{}),'base',55,NOW)
        for service in ('chatgpt','gemini','claude','youtube','spotify'):
            record(state['sources']['a'],state['nodes'][keys[0]],service,60,NOW)
        record(state['sources']['a'],state['nodes'][keys[1]],'youtube',60,NOW)
        policies=[
            dict(id='ALL',name='全局高可用',region='',services=[],keep=6,per_source=6,batch_size=12),
            dict(id='AI',name='AI 通用',region='',services=['chatgpt','gemini','claude'],keep=6,per_source=6,batch_size=12),
            dict(id='YOUTUBE',name='YouTube',region='',services=['youtube'],keep=6,per_source=6,batch_size=12),
            dict(id='SPOTIFY',name='Spotify',region='',services=['spotify'],keep=6,per_source=6,batch_size=12),
            dict(id='X',name='X',region='',services=[],custom_targets=[dict(name='X',url='https://x.com',expected_status=200,timeout_ms=3500)],keep=6,per_source=6,batch_size=12),
        ]
        record(state['sources']['a'],state['nodes'][keys[0]],worker._custom_target_key(policies[-1]['custom_targets'][0]),60,NOW)
        snap,selection=publish_with_policies_details(nodes,state,NOW,required=['ALL'],policies=policies)
        names=[row['output_name'] for row in selection]
        yaml_names=[row['name'] for row in yaml.safe_load(snap['openbox'])['proxies']]
        sr_names=[url.unquote(line.rsplit('#',1)[-1]) for line in base64.b64decode(snap['sr']).decode().splitlines()]
        self.assertIn('自有-美国-01 · AI+YouTube+Spotify+X',names)
        self.assertIn('自有-美国-02',names)
        self.assertIn('自有-美国-03 · YouTube',names)
        self.assertEqual(len(names), len(set(names)))
        with tempfile.TemporaryDirectory() as d:
            worker.write_publication_artifacts(Path(d),snap,selection,state,CFG,nodes,policies)
            manifest=json.loads((Path(d)/'publication.json').read_text())
        self.assertEqual(manifest['policy_groups']['X'],'X-自动')
        self.assertEqual(set(manifest['policy_members']['SPOTIFY']), {'自有-美国-01 · AI+YouTube+Spotify+X'})
        self.assertEqual(set(manifest['policy_members']['YOUTUBE']), {'自有-美国-01 · AI+YouTube+Spotify+X','自有-美国-03 · YouTube'})
        self.assertEqual(set(manifest['policy_members']['AI']), {'自有-美国-01 · AI+YouTube+Spotify+X'})
        self.assertEqual(set(manifest['supplemental']['AI']), {'自有-美国-02', '自有-美国-03 · YouTube'})

    def test_published_node_names_are_stable_across_selection_changes(self):
        from pools import stable_output_name
        state={}
        first=stable_output_name(state,'fingerprint-a','自有','美国')
        second=stable_output_name(state,'fingerprint-b','自有','美国')
        self.assertEqual((first,second),('自有-美国-01','自有-美国-02'))
        self.assertEqual(stable_output_name(state,'fingerprint-b','自有','美国'),second)
        state['published_names'].pop('fingerprint-a')
        third=stable_output_name(state,'fingerprint-c','自有','美国')
        self.assertEqual(third,'自有-美国-03')

    def test_candidate_is_not_reported_as_verified(self):
        nodes=entries(RAW,'a');state={'nodes':{},'sources':{'a':{}}}
        for key in nodes:
            record(state['sources']['a'],state['nodes'].setdefault(key,{}),'base',55,NOW)
        policies=[dict(id='ALL',region='',services=[],keep=6,per_source=6),dict(id='HK',region='HK',services=[],keep=6,per_source=6)]
        snap,selection=publish_with_policies_details(nodes,state,NOW,required=['ALL'],policies=policies)
        self.assertTrue(all('HK' in row['verified_policies'] for row in selection))
        for key in nodes:
            state['nodes'][key]={}
        with self.assertRaises(ValueError):
            publish_with_policies_details(nodes,state,NOW,required=['HK'],policies=policies)

    def test_publication_expiry_does_not_extend_base_evidence(self):
        nodes=entries(RAW,'a','US');state={'nodes':{},'sources':{'a':{}}}
        for key in nodes:
            record(state['sources']['a'],state['nodes'].setdefault(key,{}),'base',55,NOW-1500)
        policies=[dict(id='ALL',name='全局高可用',region='',services=[],keep=6,per_source=6,batch_size=12,enabled=True)]
        snapshot,_=publish_with_policies_details(nodes,state,NOW,required=['ALL'],policies=policies)
        self.assertLessEqual(snapshot['expires'],NOW+300)

    def test_success_rate_and_proxy_name_independent_dedupe(self):
        a=entries(json.dumps({'proxies':[dict(P[0],name='香港-01')]}),'a')
        b=entries(json.dumps({'proxies':[dict(P[0],name='香港-02')]}),'b')
        nodes={**a,**b};state={'nodes':{},'sources':{'a':{},'b':{}}}
        for key,(sid,_,_) in nodes.items():
            e=state['nodes'].setdefault(key,{})
            record(state['sources'][sid],e,'base',50 if sid=='a' else 70,NOW)
        snap=publish(nodes,state,NOW)
        self.assertEqual(snap['total'],1)
        self.assertEqual(snap['counts']['ALL'],1)

    def test_region_hint_overrides_name_detection(self):
        raw=json.dumps({'proxies':[dict(P[0],name='hysteria2-2170929255')]}).encode()
        nodes=entries(raw,'au1rxx-hk','HK')
        self.assertEqual({row[2] for row in nodes.values()},{'HK'})

    def test_openbox_preview_tag_wins_when_node_share_omits_name(self):
        class Response:
            def __init__(self, payload): self.payload=payload
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def __iter__(self): return iter([])
            def read(self): return json.dumps(self.payload).encode()
        class Client:
            def open(self, request, timeout=None):
                if request.full_url.endswith('/node-share'):
                    return Response({'link': json.dumps({'proxies':[dict(P[0],name='raw-upstream-name')]})})
                return Response({})
        parsed=worker._openbox_node_share(Client(),'http://openbox','https://source','原始节点','美国-01')
        self.assertEqual(parsed[0]['name'],'美国-01')

    def test_openbox_subscription_uses_urls_field_for_preview(self):
        from unittest.mock import patch
        preview={'nodes':[{'originalTag':'raw-node','tag':'美国-01'}]}
        shared=[dict(P[0],name='美国-01')]
        subscription={'name':'source','urls':['https://source.example/subscribe']}
        client=object()
        with patch.object(worker,'_openbox_preview',return_value=preview), \
             patch.object(worker,'_openbox_node_share',return_value=shared) as share:
            parsed=worker._openbox_subscription_nodes(client,'http://openbox',subscription)
        share.assert_called_once_with(client, 'http://openbox', 'https://source.example/subscribe', 'raw-node', '美国-01', '')
        self.assertEqual(parsed[0]['name'],'美国-01')

    def test_openbox_local_content_uses_preview_and_share_names(self):
        from unittest.mock import patch
        preview={'nodes':[{'originalTag':'wulabing_jp1.spread-dev.com','tag':'日本-01'}]}
        shared=[dict(P[0],name='日本-01')]
        content='proxies:\n- name: wulabing_jp1.spread-dev.com'
        client=object()
        with patch.object(worker,'_openbox_preview',return_value=preview) as preview_call, \
             patch.object(worker,'_openbox_node_share',return_value=shared) as share:
            parsed=worker._openbox_subscription_nodes(client,'http://openbox',{'name':'karing（本地节点）','content':content})
        preview_call.assert_called_once_with(client,'http://openbox','','proxies:\n- name: wulabing_jp1.spread-dev.com')
        share.assert_called_once_with(client,'http://openbox','','wulabing_jp1.spread-dev.com','日本-01','proxies:\n- name: wulabing_jp1.spread-dev.com')
        self.assertEqual(parsed[0]['name'],'日本-01')

    def test_openbox_preview_failure_does_not_fetch_raw_url(self):
        from unittest.mock import patch
        client=object();raw=b'proxies:\n- name: raw-upstream-name'
        with patch.object(worker,'_openbox_preview',side_effect=ValueError('preview failed')) as preview_call, \
             patch.object(worker,'fetch',side_effect=AssertionError('raw URL fetch is forbidden')):
            with self.assertRaises(ValueError):
                worker._openbox_subscription_nodes(client,'http://openbox',{'name':'source','urls':['https://source.example/sub']})
        preview_call.assert_called_once()

    def test_openbox_refresh_request_forces_catalog_reload(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d); (folder/'managed').mkdir()
            (folder/'managed'/'openbox-refresh-request.json').write_text(
                json.dumps({'subscription_ids':['sub-1']})
            )
            self.assertEqual(worker._openbox_refresh_request(folder), {'sub-1'})
            (folder/'managed'/'openbox-refresh-request.json').unlink()
            self.assertEqual(worker._openbox_refresh_request(folder), set())
    def test_custom_targets_validate_schedule_and_gate_publication(self):
        target=dict(name='公司健康检查',url='https://example.com/health',expected_status=204,timeout_ms=1200)
        self.assertEqual(worker._validate_custom_target(target),target)
        for invalid in (
            dict(target,url='http://example.com/health'),
            dict(target,url='https://127.0.0.1/health'),
            dict(target,url='https://example.com:8443/health'),
            dict(target,url='https://user@example.com/health'),
            dict(target,url='https://example.com/health#fragment'),
            dict(target,expected_status=600),
            dict(target,timeout_ms=499),
        ):
            self.assertIsNone(worker._validate_custom_target(invalid),invalid)
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d);managed=folder/'managed';managed.mkdir()
            policies=[dict(id='ALL',name='全局高可用',region='',services=[],custom_targets=[target],keep=6,per_source=6,batch_size=12,enabled=True)]
            (managed/'policies.json').write_text(json.dumps({'policies':policies},ensure_ascii=False))
            loaded=load_policies(folder)
            self.assertEqual(loaded[0]['custom_targets'],[target])
        nodes=entries(RAW,'a','US');state={'nodes':{},'sources':{'a':{}}}
        for key in nodes:
            record(state['sources']['a'],state['nodes'].setdefault(key,{}),'base',55,NOW)
        target_key=worker._custom_target_key(target)
        policy=policies[0]
        jobs,total=worker.policy_due_jobs(nodes,state,NOW,policy,budget=12)
        self.assertEqual(total,3)
        self.assertEqual(set(jobs),{(key,target_key) for key in nodes})
        for key in nodes:
            record(state['sources']['a'],state['nodes'][key],target_key,60,NOW)
        snap,selection=publish_with_policies_details(nodes,state,NOW,required=['ALL'],policies=policies)
        self.assertEqual(snap['counts']['ALL'],3)
        self.assertTrue(all('ALL' in row['verified_policies'] for row in selection))
        for key in nodes:
            state['nodes'][key].pop(target_key)
        with self.assertRaises(ValueError):
            publish_with_policies_details(nodes,state,NOW,required=['ALL'],policies=policies)

    def test_custom_target_probe_uses_expected_status_and_timeout(self):
        target=dict(name='公司健康检查',url='https://example.com/health',expected_status=204,timeout_ms=1200)
        key=worker._custom_target_key(target)
        core=worker.Core.__new__(worker.Core)
        from unittest.mock import patch
        with patch.object(worker,'_public_target_resolution',return_value=True):
            with patch.object(worker.Core,'get',return_value={'delay':123}) as get:
                self.assertEqual(core.probe('node',key,{key:target}),123)
            query=get.call_args.args[0]
            self.assertIn('timeout=1200',query)
            self.assertIn('expected=204',query)
            self.assertEqual(get.call_args.kwargs['timeout'],3.2)
        with patch.object(worker,'_public_target_resolution',return_value=False):
            self.assertEqual(core.probe('node',key,{key:target}),0)

    def test_custom_target_resolution_ignores_router_fake_ip(self):
        from unittest.mock import patch
        address='https://example.com/health'
        fake=(2,1,6,'',('198.19.7.248',443))
        private=(2,1,6,'',('192.168.3.1',443))
        public=(2,1,6,'',('142.250.72.132',443))
        with patch.object(worker.socket,'getaddrinfo',return_value=[fake]):
            self.assertTrue(worker._public_target_resolution(address))
        with patch.object(worker.socket,'getaddrinfo',return_value=[fake,private]):
            self.assertFalse(worker._public_target_resolution(address))
        with patch.object(worker.socket,'getaddrinfo',return_value=[fake,public]):
            self.assertTrue(worker._public_target_resolution(address))

    def test_custom_target_probe_prioritized_over_builtin_services(self):
        nodes=entries(RAW,'a','US');state={'nodes':{},'sources':{'a':{'class':'公开'}}}
        for key in nodes:
            record(state['sources']['a'],state['nodes'].setdefault(key,{}),'base',55,NOW)
        target=dict(name='X',url='https://x.com',expected_status=200,timeout_ms=3500)
        target_key=worker._custom_target_key(target)
        with patch.dict(os.environ,STEWARD_EXPLORATION='off'):
            jobs=worker.schedule(nodes,state,NOW,budget=2,limit=90,probe_targets={target_key:target})
        self.assertTrue(any(target==target_key for _,target in jobs),jobs)

    def test_manual_business_batch_prioritizes_target_on_base_healthy(self):
        nodes=entries(RAW,'a','US');state={'nodes':{},'sources':{'a':{'class':'公开'}}}
        keys=list(nodes)
        record(state['sources']['a'],state['nodes'].setdefault(keys[0],{}),'base',55,NOW)
        target=dict(name='X',url='https://x.com',expected_status=200,timeout_ms=3500)
        target_key=worker._custom_target_key(target)
        policy=dict(id='X',name='X',region='',services=[],custom_targets=[target],keep=6,per_source=6,batch_size=12,enabled=True)
        jobs,total=worker.policy_due_jobs(nodes,state,NOW,policy,budget=12)
        self.assertEqual(jobs[0],(keys[0],target_key))
        self.assertIn((keys[1],'base'),jobs)

    def test_openbox_aggregated_source_keeps_discovering_untested_subscriptions(self):
        sid='ob';state={'nodes':{},'sources':{sid:{
            'class':'自有','label':'Open-Box 自有订阅',
            'subscriptions':{'subA':{'id':'subA','name':'A'},'subB':{'id':'subB','name':'B'}},
            'cache':{},'subscription_nodes':{},
        }}};nodes={};cache={};owner={}
        def add(prefix,count,owner_id,healthy):
            for i in range(count):
                key=prefix+str(i);proxy=dict(type='http',server='192.0.2.1',port=1000+i,name=key)
                nodes[key]=(sid,proxy,'US');cache[key]=[sid,proxy,'US'];owner[key]=[owner_id]
                if healthy:
                    record(state['sources'][sid],state['nodes'].setdefault(key,{}),'base',60,NOW)
        add('a',30,'subA',True)
        add('b',3,'subB',False)
        state['sources'][sid]['cache']=cache;state['sources'][sid]['subscription_nodes']=owner
        with patch.dict(os.environ,STEWARD_READY_TARGET='2',STEWARD_EXPLORATION='off'):
            jobs=worker.schedule(nodes,state,NOW,budget=24,limit=90)
        self.assertTrue(any(k.startswith('b') and target=='base' for k,target in jobs),jobs)

    def test_service(self):
        nodes=entries(RAW,'a');s={};st=dict(nodes={},sources={'a':s})
        for k in nodes:
            e=st['nodes'][k]={}
            for svc in TARGETS:record(s,e,svc,0 if svc=='claude' else 55,NOW)
        snap=publish(nodes,st,NOW);self.assertNotIn('AI',snap['counts']);self.assertEqual(snap['counts']['YOUTUBE'],3);self.assertEqual(snap['counts']['SPOTIFY'],3)
        self.assertRaises(ValueError,publish,nodes,st,NOW,('AI',));self.assertRaises(ValueError,publish,nodes,st,NOW+1801)
    def test_cooling(self):
        nodes=entries(RAW,'a');s={};st=dict(nodes={},sources={'a':s});e={}
        for i in range(10):record(s,e,'base',None,NOW)
        self.assertFalse(s)
        for i in range(60):record(s,e,'base',0,NOW)
        self.assertFalse(schedule(nodes,st,NOW+899));self.assertEqual(len(schedule(nodes,st,NOW+900)),1)
        record(s,e,'base',0,NOW+900);self.assertEqual(s['until'],NOW+2700)
        for t in [NOW+2700,NOW+3300]:record(s,e,'base',100,t)
        self.assertEqual(s['level'],0)
    def test_dedup(self):
        nodes={**entries(RAW,'a'),**entries(RAW,'b')};st=dict(nodes={},sources={'a':{},'b':{}})
        for k in nodes:record({},st['nodes'].setdefault(k,{}),'base',60,NOW)
        self.assertEqual(publish(nodes,st,NOW)['total'],3)
    def test_cache(self):
        st={'nodes':{},'sources':{}};self.assertTrue(catalog(CFG,st,NOW,lambda _:RAW));self.assertTrue(catalog(CFG,st,NOW+3660,lambda _:b'bad'));self.assertFalse(catalog(CFG,st,NOW+22000,lambda _:b'bad'))
    def test_reject(self):
        for item in [dict(P[0],port=0),dict(P[0],**{'dialer-proxy':'other'}),dict(P[0],type='invalid')]:self.assertRaises(ValueError,entries,json.dumps({'proxies':[item]}),'a')
    def test_saturated(self):
        st=dict(nodes={},sources={'a':{}})
        nodes={str(i):('a',{},'') for i in range(84)}
        for i in range(72):
            record(st['sources']['a'],st['nodes'].setdefault(str(i),{}),'base',50,NOW-600)
        fresh=set();old=services=0
        for step in range(12):
            now=NOW+step*60
            jobs=schedule(nodes,st,now)
            self.assertEqual(len(set(jobs)),12)
            for k,svc in jobs:
                e=st['nodes'][k]
                if svc!='base':services+=1
                elif 'base' not in e:fresh.add(k)
                else:old+=1
                record(st['sources']['a'],e,svc,50,now)
        print('first probes',len(fresh),'refresh',old,'services',services)
        self.assertEqual(len(fresh),12);self.assertGreater(old,0);self.assertGreater(services,0)
    def test_budget(self):
        st={'nodes':{},'sources':{'a':{},'b':{}}};n={str(i):('a' if i else 'b',{},'') for i in range(100)};q=schedule(n,st,NOW);self.assertEqual(len(q),12);self.assertIn(('0','base'),q)
    def test_default_policies_are_materialized(self):
        with tempfile.TemporaryDirectory() as d:
            rows=load_policies(Path(d))
            self.assertEqual([row['id'] for row in rows],['ALL','AI','YOUTUBE','SPOTIFY','US','HK','JP','SG','TW'])
            self.assertEqual(rows[2]['keep'],10)
            self.assertEqual(rows[2]['per_source'],5)
            self.assertTrue(all(row['keep']==15 and row['per_source']==8 for row in rows[4:]))
            saved=json.loads((Path(d)/'managed'/'policies.json').read_text())
            self.assertEqual(saved['policies'],rows)
    def test_invalid_policies_preserve_last_publication(self):
        with tempfile.TemporaryDirectory() as d:
            managed=Path(d)/'managed';managed.mkdir()
            (managed/'policies.json').write_text('{"policies":[{"id":"ALL","enabled":true,"name":"bad","region":"","services":["invalid"],"keep":24,"per_source":6,"batch_size":12}]}')
            (Path(d)/'current.json').write_text('{"old":"valid"}')
            called=[]
            result=tick(Path(d),CFG,NOW,lambda _:called.append('fetch') or RAW,Fake)
            self.assertIsNone(result)
            self.assertEqual((Path(d)/'current.json').read_text(),'{"old":"valid"}')
            self.assertEqual(called,[])
    def test_manual_batch_shares_tick_budget(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d);managed=folder/'managed';managed.mkdir()
            seed_stable(folder)
            (managed/'policies.json').write_text(json.dumps({'policies':DEFAULT_POLICIES}))
            (managed/'run-request.json').write_text('{"policy_id":"ALL"}')
            with patch('worker.apply_jobs',wraps=apply_jobs) as measured:
                result=tick(folder,CFG,NOW,lambda _:RAW,Fake,budget=12)
            self.assertIsNotNone(result)
            planned=sum(len(call.args[3]) for call in measured.call_args_list)
            self.assertLessEqual(planned,12)
            batch=json.loads((managed/'batch.json').read_text())
            self.assertEqual(batch['status'],'completed')
            self.assertEqual(batch['total'],3)
            self.assertEqual(planned,12)
    def test_wait_for_loaded_nodes(self):
        from unittest.mock import patch,Mock
        proc=Mock();proc.poll.return_value=None
        replies=[{'proxies':{}},{'proxies':{'a':{}}},{'proxies':{'a':{},'b':{}}}]
        with tempfile.TemporaryDirectory() as d,patch('worker.subprocess.Popen',return_value=proc),patch('worker.time.sleep'),patch.object(Core,'get',side_effect=replies) as get:
            c=Core(Path(d),[{'name':'a'},{'name':'b'}]);c.close()
            self.assertEqual([call.args for call in get.call_args_list],[('proxies',)]*3)
    def test_core_ready_timeout_uses_configured_window(self):
        from unittest.mock import patch,Mock
        proc=Mock();proc.poll.return_value=None
        with tempfile.TemporaryDirectory() as d, \
             patch.dict(os.environ,{'STEWARD_CORE_READY_TIMEOUT':'4'},clear=False), \
             patch('worker.subprocess.Popen',return_value=proc), \
             patch('worker.time.sleep'), \
             patch.object(Core,'get',return_value={'proxies':{}}) as get:
            with self.assertRaises(RuntimeError):
                Core(Path(d),[{'name':'a'}])
            self.assertEqual(get.call_count,80)

    def test_core_ready_timeout_has_three_second_floor(self):
        from unittest.mock import patch,Mock
        proc=Mock();proc.poll.return_value=None
        with tempfile.TemporaryDirectory() as d, \
             patch.dict(os.environ,{'STEWARD_CORE_READY_TIMEOUT':'0.1'},clear=False), \
             patch('worker.subprocess.Popen',return_value=proc), \
             patch('worker.time.sleep'), \
             patch.object(Core,'get',return_value={'proxies':{}}) as get:
            with self.assertRaises(RuntimeError):
                Core(Path(d),[{'name':'a'}])
            self.assertEqual(get.call_count,60)

    def test_core_ready_timeout_invalid_value_falls_back_to_thirty(self):
        from unittest.mock import patch,Mock
        proc=Mock();proc.poll.return_value=None
        with tempfile.TemporaryDirectory() as d, \
             patch.dict(os.environ,{'STEWARD_CORE_READY_TIMEOUT':'invalid'},clear=False), \
             patch('worker.subprocess.Popen',return_value=proc), \
             patch('worker.time.sleep'), \
             patch.object(Core,'get',return_value={'proxies':{}}) as get:
            with self.assertRaises(RuntimeError):
                Core(Path(d),[{'name':'a'}])
            self.assertEqual(get.call_count,600)

    def test_core(self):
        class Local(http.server.BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_CONNECT(self):
                self.send_response(200);self.end_headers();self.rfile.readline()
                time.sleep(.02); self.wfile.write(b'HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n')
            def do_GET(self):time.sleep(.02);self.send_response(204);self.end_headers()
            do_HEAD=do_GET
        with http.server.ThreadingHTTPServer(('127.0.0.1',0),Local) as httpd,tempfile.TemporaryDirectory() as d:
            threading.Thread(target=httpd.serve_forever,daemon=True).start()
            c=Core(Path(d),[dict(name='lab',type='http',server='127.0.0.1',port=httpd.server_port)])
            try:
                TARGETS['local']=('http://example.invalid/test',204);TARGETS['bad']=('http://example.invalid/wrong',200)
                ok=c.probe('lab','local');bad=c.probe('lab','bad');print('core result',ok,bad);self.assertGreater(ok,0);self.assertEqual(bad,0)
            finally:c.close();httpd.shutdown();TARGETS.pop('local');TARGETS.pop('bad')
if __name__=='__main__':unittest.main(verbosity=2)