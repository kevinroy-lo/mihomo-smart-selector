import base64,json,unittest,urllib.parse as url
import yaml
from pools import AI,SERVICES,record,publish
from worker import schedule,entries
from test_worker import NOW,RAW,P

from pools import record as _record
def record(source,e,service,ms,now):
    # Publication requires a recent winning streak, so a single seeded success
    # stands for a short stable history in fixtures.
    _record(source,e,service,ms,now)
    if service=='base' and isinstance(ms,(int,float)) and ms>0 and not (source or {}).get('level'):
        for _ in range(4):
            _record(source,e,service,ms,now)

class Recovery(unittest.TestCase):
    def setUp(self):
        self.nodes=entries(RAW,'a')
        self.st={'sources':{'a':{},'b':{}},'nodes':{}}
        self.s=self.st['sources']['a']
        self.other=entries(json.dumps({'proxies':[dict(P[0],port=9001)]}),'b')
        self.nodes.update(self.other)
        for key,(sid,_,_) in self.nodes.items():
            e=self.st['nodes'][key]={}
            for k in ('base',)+SERVICES:record({},e,k,42,NOW)
        self.keys=[k for k in self.nodes if k not in self.other]
        self.e=self.st['nodes'][self.keys[0]]
    def check(self,t,all_count,ai):
        snap=publish(self.nodes,self.st,t)
        names=[v['name'] for v in yaml.safe_load(snap['openbox'])['proxies']]
        phone=[url.unquote(x.split('#')[1]) for x in base64.b64decode(snap['sr']).decode().splitlines()]
        self.assertEqual(names,phone)
        self.assertEqual(len(names),all_count)
        self.assertTrue(all('[AI]' not in name and name.startswith('香港') for name in names))
    def test_outage_then_partial_service(self):
        record(self.s,self.e,'base',0,NOW+1)
        self.check(NOW+1,3,3)
        record(self.s,self.e,'base',45,NOW+601)
        self.check(NOW+601,4,3)
        self.assertTrue(all(k not in self.e for k in SERVICES))
        for svc in AI[:-1]:record(self.s,self.e,svc,30,NOW+602)
        self.check(NOW+602,4,3)
        record(self.s,self.e,AI[-1],30,NOW+603)
        self.check(NOW+603,4,4)
    def test_source_recovery(self):
        for _ in range(60):record(self.s,{},'base',0,NOW+1)
        self.check(NOW+1,1,1)
        record(self.s,self.e,'base',40,NOW+901)
        self.check(NOW+901,1,1)
        persisted=json.loads(json.dumps(self.st))
        self.st=persisted;self.s=persisted['sources']['a'];self.e=persisted['nodes'][self.keys[0]]
        record(self.s,self.e,'base',45,NOW+1501)
        self.check(NOW+1501,2,1)
        jobs=schedule(self.nodes,self.st,NOW+1502)
        for key in self.keys[1:]:
            self.assertIn((key,'base'),jobs)
            self.assertFalse(any((key,k) in jobs for k in SERVICES))
        for svc in AI:record(self.s,self.e,svc,40,NOW+1502)
        self.check(NOW+1502,2,2)
    def test_gap(self):
        record(self.s,self.e,'base',45,NOW+1800)
        self.check(NOW+1800,1,0)

    def test_cooling_recovery_ignores_old_failure_backoff(self):
        source = self.st['sources']['a']
        source.update(level=2, generation=3, until=NOW+60)
        evidence = self.st['nodes'][self.keys[0]]
        evidence['base'] = {'generation': 3, 'at': NOW-3600, 'ms': 0, 'fail': 5}
        evidence['metrics']['base'] = {
            'attempts': 8, 'successes': 6, 'last_at': NOW-3600,
            'last_ms': 0, 'consecutive_failures': 2,
        }
        evidence['recent']['base'] = [42, 55, 0, 0]
        recovery_nodes = {key: row for key, row in self.nodes.items() if row[0] == 'a'}
        jobs = schedule(recovery_nodes, self.st, NOW+61, budget=4)
        first = next((key for key, service in jobs if service == 'base'), None)
        self.assertIsNotNone(first)
        self.assertTrue(self.st['sources']['a'].get('recovery_mode'))
        record(source, self.st['nodes'][first], 'base', 40, NOW+61)
        second_round = schedule(recovery_nodes, self.st, NOW+62, budget=1)
        self.assertIn((first, 'base'), second_round)

    def test_infrastructure_unknown(self):
        record(self.s,self.e,'base',None,NOW+600)
        self.check(NOW+601,4,4);self.assertEqual(self.s,{})
    def test_consistent_refresh(self):
        record(self.s,self.e,'base',45,NOW+600)
        self.check(NOW+600,4,4)
    def test_duplicate_sources_keep_labels(self):
        raw=json.dumps({'proxies':P[:1]})
        nodes={**entries(raw,'a'),**entries(raw,'b')}
        st={'sources':{'a':{},'b':{}},'nodes':{}}
        for key,(sid,_,_) in nodes.items():
            e=st['nodes'][key]={}
            record(st['sources'][sid],e,'base',60 if sid=='a' else 70,NOW)
            if sid=='b':
                for svc in SERVICES:record(st['sources']['b'],e,svc,40,NOW)
        snap=publish(nodes,st,NOW)
        self.assertEqual(snap['total'],1)
        self.assertEqual([snap['counts'].get(k,0) for k in ('AI','YOUTUBE','SPOTIFY')],[1,1,1])
        self.assertNotIn('[AI]',snap['openbox'])
        name=yaml.safe_load(snap['openbox'])['proxies'][0]['name']
        self.assertEqual(name,'香港')
        self.assertEqual(snap['counts'].get('AI'),1)
    def test_duplicate_sources_do_not_mix_ai(self):
        raw=json.dumps({'proxies':P[:1]})
        nodes={**entries(raw,'a'),**entries(raw,'b')}
        st={'sources':{'a':{},'b':{}},'nodes':{}}
        for key,(sid,_,_) in nodes.items():
            e=st['nodes'][key]={}
            record(st['sources'][sid],e,'base',60,NOW)
        a=next(e for k,(sid,_,_) in nodes.items() if sid=='a' for e in [st['nodes'][k]])
        b=next(e for k,(sid,_,_) in nodes.items() if sid=='b' for e in [st['nodes'][k]])
        for svc in AI[:-1]:record(st['sources']['a'],a,svc,40,NOW)
        record(st['sources']['b'],b,AI[-1],40,NOW)
        snap=publish(nodes,st,NOW)
        self.assertEqual(snap['total'],1)
        self.assertNotIn('AI',snap['counts'])
        self.assertEqual(snap['counts'].get('CLAUDE'),1)
        self.assertEqual(snap['counts'].get('CHATGPT'),1)
    def test_shortlist(self):
        nodes={str(i):('a',{},'') for i in range(40)}
        st=dict(nodes={},sources={'a':{}})
        for k in nodes:record({},st['nodes'].setdefault(k,{}),'base',60+int(k),NOW-700)
        jobs=schedule(nodes,st,NOW,budget=12,limit=5)
        svc={k for k,s in jobs if s!='base'}
        self.assertTrue(svc);self.assertLessEqual(len(svc),5)
        self.assertTrue(any(s=='base' for _,s in jobs))
if __name__=='__main__':unittest.main(verbosity=2)
