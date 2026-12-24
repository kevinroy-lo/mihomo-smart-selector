import base64,json,unittest,urllib.parse as url
import copy
import yaml
from worker import catalog,entries,ident,publish,record,normalize
from formats import parse_payload, singbox_outbound

NOW=1800000000
UID='00000000-0000-4000-8000-000000000001'
PW='fixture:@#%+ /中文'
WS={'path':'/a?x=1&b=2','headers':{'Host':'ws.invalid'}}
V=dict(name='香港',type='vless',server='2001:db8::1',port=443,uuid=UID,tls=True,servername='test.invalid',network='ws',**{'ws-opts':WS})
CASES=[V,dict(V,type='vmess',alterId=0,cipher='auto')]+[dict(type=k,name='日本',server='192.0.2.1',port=443,password=PW,**extra) for k,extra in [('anytls',{}),('hysteria2',{}),('trojan',{}),('ss',dict(cipher='aes-128-gcm')),('http',dict(username='a:b')),('socks5',dict(username='a:b'))]]

def snapshot():
    nodes=entries(json.dumps({'proxies':CASES}),'lab')
    state={'nodes':{},'sources':{'lab':{}}}
    for k in nodes:
        e=state['nodes'].setdefault(k,{})
        for _ in range(5):record({},e,'base',42,NOW)
    return publish(nodes,state,NOW,limit=len(CASES))

class Conversion(unittest.TestCase):
    def test_supported_payload_envelopes(self):
        clash=yaml.safe_dump({'proxies':[copy.deepcopy(item) for item in CASES]},allow_unicode=True)
        singbox={'outbounds':[
            {'type':'selector','tag':'group','outbounds':['node']},
            {'type':'vless','tag':'香港','server':'2001:db8::1','server_port':443,
             'uuid':UID,'tls':{'enabled':True,'server_name':'test.invalid'},
             'transport':{'type':'ws','path':WS['path'],'headers':WS['headers']}},
            {'type':'urltest','tag':'test','outbounds':['node']},
            {'type':'direct','tag':'direct'}]}
        link='vless://'+UID+'@[2001:db8::1]:443?encryption=none&security=tls&type=ws&sni=test.invalid&path=%2Fa%3Fx%3D1%26b%3D2&host=ws.invalid#%E9%A6%99%E6%B8%AF'
        for raw in (clash,json.dumps({'proxies':CASES}),json.dumps(singbox),link,
                    base64.b64encode(link.encode()).decode()):
            nodes=parse_payload(raw)
            parsed=entries(raw,'fixture')
            self.assertEqual(len(nodes),len(parsed))
            self.assertGreaterEqual(len(parsed),1)
        self.assertEqual(len(parse_payload(json.dumps(singbox))),1)

    def test_singbox_rejects_lossy_options(self):
        basic={'type':'vless','tag':'v','server':'proxy.invalid','server_port':443,'uuid':UID}
        samples=[dict(basic,zero_rtt_handshake=True),
                 dict(basic,tls={'enabled':'false'}),
                 dict(basic,tls={'enabled':True,'ech':{'enabled':True}}),
                 dict(basic,transport={'type':'ws','max_early_data':2048}),
                 dict(basic,transport={'type':'quic'}),
                 dict(basic,flow='xtls-rprx-vision')]
        for outbound in samples:
            with self.subTest(keys=tuple(sorted(set(outbound)-{'type','tag','server','server_port','uuid'}))):
                with self.assertRaises(ValueError):singbox_outbound(outbound)

    def test_unsupported_uri_security_is_not_silently_downgraded(self):
        for link in (f'vless://{UID}@proxy.invalid:443?type=grpc&serviceName=svc#v',
                     f'vless://{UID}@proxy.invalid:443?security=xtls&type=tcp#v',
                     'trojan://pw@proxy.invalid:443?type=ws&path=%2Fx#t',
                     'hysteria2://pw@proxy.invalid:443?obfs=salamander&obfs-password=x#h'):
            with self.subTest(scheme=link.partition('://')[0]):
                with self.assertRaises(ValueError):parse_payload(link)

    def test_roundtrip(self):
        snap=snapshot();rows=yaml.safe_load(snap['openbox'])['proxies'];uris=base64.b64decode(snap['sr'],validate=True).decode().splitlines()
        self.assertEqual(len(rows),len(CASES));self.assertEqual(len(uris),len(rows))
        for row,uri in zip(rows,uris):
            kind=row['type'];expected=next(p for p in CASES if p['type']==kind)
            self.assertEqual(row,dict(expected,name=row['name']))
            if kind=='vmess':
                vmess_payload=uri.removeprefix('vmess://').split('#',1)[0]
                v=json.loads(base64.b64decode(vmess_payload,validate=True))
                self.assertEqual([v[k] for k in ('ps','id','add','port','tls','sni','net','path','host')],[row['name'],UID,V['server'],'443','tls','test.invalid','ws',WS['path'],'ws.invalid'])
                self.assertEqual(url.unquote(uri.split('#',1)[1]),row['name']);continue
            u=url.urlsplit(uri);q=url.parse_qs(u.query)
            self.assertEqual((u.scheme,u.hostname,u.port,url.unquote(u.fragment)),(kind,row['server'],row['port'],row['name']))
            if kind=='vless':
                self.assertEqual(u.username,UID);self.assertEqual(q,dict(encryption=['none'],security=['tls'],type=['ws'],sni=['test.invalid'],path=[WS['path']],host=['ws.invalid']))
            elif kind=='ss':self.assertEqual(base64.urlsafe_b64decode(u.username).decode(),'aes-128-gcm:'+PW)
            elif kind in ('http','socks5'):self.assertEqual((url.unquote(u.username),url.unquote(u.password)),('a:b',PW))
            else:self.assertEqual(url.unquote(u.username),PW);self.assertEqual(q['sni'],[row['server']])
    def test_https_proxy_keeps_tls_hints(self):
        ob={'type':'http','server':'192.0.2.1','server_port':443,'tag':'https-node',
            'username':'u','password':'p',
            'tls':{'enabled':True,'server_name':'sni.invalid','insecure':True}}
        u=url.urlsplit(__import__('subgate_codec').outbound_to_uri(ob))
        self.assertEqual((u.scheme,u.hostname,u.port),( 'https','192.0.2.1',443))
        self.assertEqual(url.parse_qs(u.query),{'sni':['sni.invalid'],'peer':['sni.invalid'],'allowInsecure':['1']})
        plain=dict(ob,tls={'enabled':False})
        self.assertEqual(__import__('subgate_codec').outbound_to_uri(plain).split('#')[0],
                         'http://u:p@192.0.2.1:443')
    def test_ambiguous(self):
        for p in [dict(V,tls='true'),dict(V,sni='other.invalid'),dict(V,udp='false'),dict(CASES[-1],password=123),dict(V,tls=False,**{'client-fingerprint':'chrome'})]:
            with self.assertRaises(ValueError):normalize(p)
    def test_old_cache(self):
        cfg={'sources':[{'url':'https://fixture.invalid'}]};s=ident(cfg['sources'][0]['url']);state={'sources':{},'nodes':{}}
        valid=catalog(cfg,state,NOW,lambda _:json.dumps({'proxies':[V]}))
        bad=dict(V,tls='true');bad.pop('name');key=ident([s,bad]);state['sources'][s]['cache'][key]=(s,bad,'HK')
        self.assertEqual(catalog(cfg,state,NOW+1,lambda _:self.fail()),valid)
if __name__=='__main__':unittest.main(verbosity=2)
