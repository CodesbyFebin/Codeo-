import tempfile, unittest, json, hashlib, wave, array, math, shutil, subprocess
from pathlib import Path
from server.store import Store
from server.security import Auth, AuthenticationError, RateLimiter
from server import app
from audio.narration import narrate
from renderer.render import render_video, probe_duration

class ProductionTests(unittest.TestCase):
    def test_auth_and_owner_isolation(self):
        auth=Auth(json.dumps({'alice':'a'*32,'bob':'b'*32}))
        self.assertEqual(auth.owner('Bearer '+'a'*32,'192.0.2.1'),'alice')
        with self.assertRaises(AuthenticationError): auth.owner('Bearer wrong','127.0.0.1')
        with self.assertRaises(AuthenticationError): Auth('').owner(None,'192.0.2.1')
        with tempfile.TemporaryDirectory() as d:
            store=Store(Path(d)/'jobs.sqlite');jid=store.create('alice',{'repo':{}},{})
            self.assertIsNone(store.get(jid,'bob'));self.assertEqual(store.list('bob'),[])
            self.assertFalse(store.delete(jid,'bob'));self.assertEqual(store.get(jid,'alice')['status'],'queued')
    def test_persistence_and_recovery(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'jobs.sqlite';s=Store(p);jid=s.create('alice',{'repo':{}},{})
            self.assertEqual(s.claim(jid)['attempts'],1)
            s=Store(p);self.assertEqual(s.recover(),[jid]);self.assertEqual(s.claim(jid)['attempts'],2)
            self.assertEqual(s.recover(),[]);self.assertEqual(s.get(jid,'alice')['status'],'failed')
            self.assertTrue(s.delete(jid,'alice'))
    def test_rate_limit(self):
        q=RateLimiter(2,60);self.assertTrue(q.allow('a'));self.assertTrue(q.allow('a'));self.assertFalse(q.allow('a'));self.assertTrue(q.allow('b'))
    def test_narration_alignment_non_silent(self):
        with tempfile.TemporaryDirectory() as d:
            p, texts=narrate([{'title':'Hello CODEO'},{'title':'Video verified'}],5,d)
            self.assertEqual(texts,['Hello CODEO','Video verified']);self.assertAlmostEqual(probe_duration(p),5,delta=.01)
            with wave.open(str(p),'rb') as w:
                frames=array.array('h',w.readframes(w.getnframes()));self.assertGreater(max(abs(n) for n in frames),200)
    def test_optional_provider_explicit_failure(self):
        import unittest.mock as mock
        with mock.patch.dict('os.environ',{},clear=True):
            with self.assertRaises(app.ApiError):app.options({'narration':'sarvam'})
            with self.assertRaises(app.ApiError):app.options({'ai':True})
    def test_strict_validation(self):
        for u in ('https://github.com/x/y?foo=1','https://github.com/x/y#z','https://github.com:abc/x/y','https://github.com/x//y'):
            with self.assertRaises(app.ApiError):app.validate_github_url(u)
        with self.assertRaises(app.ApiError):app.options({'engine':'arbitrary'})
    def test_fade_with_real_narration(self):
        with tempfile.TemporaryDirectory() as d:
            d=Path(d);chs=[{'title':'Hello CODEO','body':'Verified sample','kicker':'TEST'},{'title':'Video verified','body':'Second scene','kicker':'TEST'}]
            p,_=narrate(chs,5,d/'voice');r=render_video({'repo':{'full':'fixture'},'chapters':chs},d/'test.mp4',5,d/'scenes',p,'fade')
            self.assertEqual(r['video_codec'],'h264');self.assertAlmostEqual(r['duration_seconds'],5,delta=.2)
            probe=subprocess.run(['ffprobe','-v','error','-select_streams','a:0','-show_entries','stream=codec_name','-of','csv=p=0',str(d/'test.mp4')],check=True,capture_output=True,text=True)
            self.assertEqual(probe.stdout.strip(),'aac')
