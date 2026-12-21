"""Authenticated HTTP smoke test with real rendering, artifact hashes and process restart."""
import hashlib, json, os, socket, subprocess, sys, tempfile, time, urllib.request, urllib.error
from pathlib import Path
from renderer.render import probe_duration

def main():
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    with tempfile.TemporaryDirectory() as d:
        token='test-key-'+'x'*40;other='y'*40;env={**os.environ,'CODEO_DATA_DIR':d,'PORT':str(port),'CODEO_API_KEYS_JSON':json.dumps({'tester':token,'other':other})}
        base=f'http://127.0.0.1:{port}'
        def call(path,method='GET',payload=None,key=token):
            headers={'Authorization':'Bearer '+key} if key else {}
            if payload is not None:headers['Content-Type']='application/json'
            req=urllib.request.Request(base+path,headers=headers,data=json.dumps(payload).encode() if payload is not None else None,method=method)
            try:
                with urllib.request.urlopen(req,timeout=15) as response:return response.status,response.read()
            except urllib.error.HTTPError as e:return e.code,e.read()
        def start():
            p=subprocess.Popen([sys.executable,'server/server.py'],env=env)
            for _ in range(50):
                try:
                    if call('/api/health',key=None)[0]==200:return p
                except OSError:time.sleep(.1)
            p.terminate();raise RuntimeError('startup failed')
        p=start()
        try:
            assert call('/api/jobs',key=None)[0]==401
            assert call('/api/scan','POST',{'url':'https://evil.test/x/y'})[0]==400
            payload={'fixture':True,'duration':30,'narration':'flite','engine':'fade','webm':True}
            status,body=call('/api/render','POST',payload);assert status==202,body;jid=json.loads(body)['id'];path='/api/jobs/'+jid
            assert call(path,key=other)[0]==404
            for _ in range(180):
                job=json.loads(call(path)[1])
                if job['status'] in ('complete','failed'):break
                time.sleep(1)
            assert job['status']=='complete',job;assert job['result']['video_codec']=='h264';print('result',json.dumps(job['result']),flush=True)
            receipt=json.loads(call(job['downloads']['receipt'])[1]);names={'mp4':'codeo.mp4','webm':'codeo.webm','json':'storyboard.json','srt':'captions.srt','png':'poster.png'}
            for kind,name in names.items():
                status,data=call(job['downloads'][kind]);assert status==200;assert hashlib.sha256(data).hexdigest()==receipt['artifacts'][name]['sha256']
                assert call(job['downloads'][kind],key=other)[0]==404
                if kind in ('mp4','webm'):
                    path_out=Path(d)/name;path_out.write_bytes(data);assert abs(probe_duration(path_out)-30)<.75
            p.terminate();p.wait(10);p=start()
            assert json.loads(call(path)[1])['status']=='complete'; assert len(json.loads(call('/api/jobs')[1])['jobs'])==1
            assert json.loads(call('/api/jobs',key=other)[1])['jobs']==[]
            assert call(path,'DELETE',key=other)[0]==404;assert call(path,'DELETE')[0]==200;assert call(path)[0]==404
            print('AUTH + 30s H.264 / VP9 + all artifact hashes + persisted restart + owner isolation + deletion PASS',flush=True)
        finally:p.terminate();p.wait(timeout=15)
if __name__=='__main__':main()
