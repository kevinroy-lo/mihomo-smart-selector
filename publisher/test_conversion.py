import base64,json,unittest,urllib.parse as url
import yaml
from worker import catalog,entries,ident,publish,record,normalize

NOW=1800000000
UID='00000000-0000-4000-8000-000000000001'
PW='fixture:@#%+ /中文'
WS={'path':'/a?x=1&b=2','headers':{'Host':'ws.invalid'}}
V=dict(name='香港',type='vless',server='2001:db8::1',port=443,uuid=UID,tls=True,servername='test.invalid',network='ws',**{'ws-opts':WS})
CASES=[V,dict(V,type='vmess',alterId=0,cipher='auto')]+[dict(type=k,name='日本',server='192.0.2.1',port=443,password=PW,**extra) for k,extra in [('anytls',{}),('hysteria2',{}),('trojan',{}),('ss',dict(cipher='aes-128-gcm')),('http',dict(username='a:b')),('socks5',dict(username='a:b'))]]

def snapshot():
    nodes=entries(json.dumps({'proxies':CASES}),'lab')
    state={'nodes':{},'sources':{'lab':{}}}
    for k in nodes:record({},state['nodes'].setdefault(k,{}),'base',42,NOW)
    return publish(nodes,state,NOW,limit=len(CASES))

class Conversion(unittest.TestCase):
    def test_roundtrip(self):
        snap=snapshot();rows=yaml.safe_load(snap['openbox'])['proxies'];uris=base64.b64decode(snap['sr'],validate=True).decode().splitlines()
        self.assertEqual(len(rows),len(CASES));self.assertEqual(len(uris),len(rows))
        for row,uri in zip(rows,uris):
            kind=row['type'];expected=next(p for p in CASES if p['type']==kind)
            self.assertEqual(row,dict(expected,name=row['name']))
            if kind=='vmess':
                v=json.loads(base64.b64decode(uri.removeprefix('vmess://'),validate=True))
                self.assertEqual([v[k] for k in ('ps','id','add','port','tls','sni','net','path','host')],[row['name'],UID,V['server'],'443','tls','test.invalid','ws',WS['path'],'ws.invalid']);continue
            u=url.urlsplit(uri);q=url.parse_qs(u.query)
            self.assertEqual((u.scheme,u.hostname,u.port,url.unquote(u.fragment)),(kind,row['server'],row['port'],row['name']))
            if kind=='vless':
                self.assertEqual(u.username,UID);self.assertEqual(q,dict(encryption=['none'],security=['tls'],type=['ws'],sni=['test.invalid'],path=[WS['path']],host=['ws.invalid']))
            elif kind=='ss':self.assertEqual(base64.urlsafe_b64decode(u.username).decode(),'aes-128-gcm:'+PW)
            elif kind in ('http','socks5'):self.assertEqual((url.unquote(u.username),url.unquote(u.password)),('a:b',PW))
            else:self.assertEqual(url.unquote(u.username),PW);self.assertEqual(q['sni'],[row['server']])
    def test_ambiguous(self):
        for p in [dict(V,tls='true'),dict(V,sni='other.invalid'),dict(V,udp='false'),dict(CASES[-1],password=123),dict(V,tls=False,**{'client-fingerprint':'chrome'})]:
            with self.assertRaises(ValueError):normalize(p)
    def test_old_cache(self):
        cfg={'sources':[{'url':'https://fixture.invalid'}]};s=ident(cfg['sources'][0]['url']);state={'sources':{},'nodes':{}}
        valid=catalog(cfg,state,NOW,lambda _:json.dumps({'proxies':[V]}))
        bad=dict(V,tls='true');bad.pop('name');key=ident([s,bad]);state['sources'][s]['cache'][key]=(s,bad,'HK')
        self.assertEqual(catalog(cfg,state,NOW+1,lambda _:self.fail()),valid)
if __name__=='__main__':unittest.main(verbosity=2)
