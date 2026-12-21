"""Real Chromium UI test. Run against temporary authenticated local backend."""
import os,sys,tempfile,subprocess,time,socket,json,shutil
from pathlib import Path
from playwright.sync_api import sync_playwright
root=Path(__file__).resolve().parents[1]
with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
with tempfile.TemporaryDirectory() as d:
    token='test-key-'+'x'*40;env={**os.environ,'CODEO_DATA_DIR':d,'PORT':str(port),'CODEO_API_KEYS_JSON':json.dumps({'tester':token,'other':'y'*40})}
    proc=subprocess.Popen([sys.executable,'server/server.py'],cwd=root,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        with sync_playwright() as p:
            executable=os.environ.get('CHROME_EXECUTABLE') or (p.chromium.executable_path if Path(p.chromium.executable_path).is_file() else shutil.which('chromium') or shutil.which('google-chrome'))
            browser=p.chromium.launch(headless=True,executable_path=executable or None,args=['--no-sandbox'])
            page=browser.new_page(accept_downloads=True,viewport={'width':1440,'height':950});errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            for _ in range(40):
                try:page.goto(f'http://127.0.0.1:{port}/studio/');break
                except Exception:time.sleep(.25)
            page.locator('#token').fill(token);page.locator('#connectBtn').click();page.locator('#fixtureBtn').click()
            page.wait_for_function("document.querySelector('#chapters').children.length===12")
            page.locator('#narration').select_option('flite');page.locator('#webm').check();page.locator('#renderBtn').click()
            page.wait_for_function("document.querySelector('#downloads').children.length>=6",timeout=180000)
            with page.expect_download() as dl:page.locator('#downloads').get_by_text('MP4',exact=True).click()
            output=Path(d)/'browser-download.mp4';dl.value.save_as(output);assert output.stat().st_size>10000
            jobs=page.request.get(f'http://127.0.0.1:{port}/api/jobs',headers={'Authorization':'Bearer '+token}).json()['jobs'];job=jobs[0];assert job['status']=='complete';assert job['result']['video_codec']=='h264';assert job['result']['narration_provider']=='flite'
            other=page.request.get(f'http://127.0.0.1:{port}/api/jobs/{job["id"]}',headers={'Authorization':'Bearer '+'y'*40});assert other.status==404
            assert page.request.get(f'http://127.0.0.1:{port}/api/jobs/{job["id"]}').status==401
            receipt=page.request.get(f'http://127.0.0.1:{port}'+job['downloads']['receipt'],headers={'Authorization':'Bearer '+token}).json();assert len(receipt['artifacts'])>=5
            assert not errors,errors
            print('Browser scan → narrated H.264 + VP9 WebM → download → receipt → cross-owner denial PASS',flush=True)
            print(json.dumps(job['result']),flush=True)
            browser.close()
    finally:proc.terminate();proc.wait(timeout=20)
