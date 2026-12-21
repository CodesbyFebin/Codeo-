"""CODEO validated backend: GitHub scan -> storyboard -> MP4 job.

Stdlib HTTP only. No repository-provided code is ever executed.
Experimental engines in the archive are not exposed by this API.
"""
from __future__ import annotations

import json
import hashlib
import time
import os
import re
import shutil
import sys
import threading
import urllib.error
import urllib.request
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, unquote, quote

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from renderer.render import make_srt, render_video  # noqa: E402

from server.store import Store
from server.security import Auth, RateLimiter, AuthenticationError
from audio.narration import narrate
from models.llm import plan_narration

VERSION = "2.0.0-rc1"
DATA_DIR = Path(os.environ.get("CODEO_DATA_DIR", ROOT / "data"))
MAX_BODY = 16 * 1024
OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
ENTRYPOINTS = ["package.json", "pyproject.toml", "requirements.txt", "Cargo.toml",
               "go.mod", "Dockerfile", "docker-compose.yml", "Makefile",
               "README.md", "LICENSE", "main.py", "index.html"]


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def validate_github_url(url) -> tuple[str, str]:
    if not isinstance(url, str) or len(url) > 300:
        raise ApiError(400, "url must be a GitHub repository URL string")
    try:
        p = urlparse(url.strip()); port = p.port
    except ValueError:
        raise ApiError(400, "malformed repository URL")
    if p.scheme != "https" or p.hostname != "github.com" or p.username or p.password or port or p.query or p.fragment:
        raise ApiError(400, "only https://github.com/owner/repo URLs are accepted")
    parts = [unquote(x) for x in p.path.strip("/").split("/")]
    if len(parts) != 2:
        raise ApiError(400, "URL must contain exactly owner and repository")
    owner, repo = parts[0], parts[1].removesuffix(".git")
    if not OWNER_RE.match(owner) or not REPO_RE.match(repo) or repo in {".", ".."}:
        raise ApiError(400, "invalid owner or repository name")
    return owner, repo


def _fetch(url: str, raw: bool = False):
    req = urllib.request.Request(url, headers={
        "User-Agent": "CODEO/1.1", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = resp.read(2_000_000)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise ApiError(404, "repository or resource not found on GitHub")
        if e.code in (403, 429):
            raise ApiError(429, "GitHub API rate limit or access restriction")
        raise ApiError(502, f"GitHub API returned HTTP {e.code}")
    except (urllib.error.URLError, TimeoutError) as e:
        raise ApiError(502, f"could not reach GitHub API: {e}")
    return data.decode("utf-8", "replace") if raw else json.loads(data)


def scan_repo(owner: str, repo: str) -> dict:
    meta = _fetch(f"https://api.github.com/repos/{owner}/{repo}")
    langs = _fetch(f"https://api.github.com/repos/{owner}/{repo}/languages")
    total = sum(langs.values()) or 1
    languages = {k: round(v / total * 100, 1) for k, v in
                 sorted(langs.items(), key=lambda kv: -kv[1])}
    readme, headings = "", []
    try:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{owner}/{repo}/readme",
            headers={"User-Agent": "CODEO/1.1",
                     "Accept": "application/vnd.github.raw+json"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            readme = resp.read(200_000).decode("utf-8", "replace")
        headings = [ln.lstrip("# ").strip() for ln in readme.splitlines()
                    if ln.startswith("#")][:12]
    except Exception:
        readme = ""
    tree_paths, tree_truncated = [], False
    try:
        branch = meta.get("default_branch") or "main"
        tree = _fetch(f"https://api.github.com/repos/{owner}/{repo}/git/trees/{quote(branch, safe='')}?recursive=1")
        tree_paths = [x["path"] for x in tree.get("tree", []) if x.get("type") == "blob"][:20000]
        tree_truncated = bool(tree.get("truncated"))
    except ApiError:
        pass
    ext = Counter(Path(p).suffix.lower() for p in tree_paths if Path(p).suffix)
    top_dirs = Counter(p.split("/")[0] for p in tree_paths if "/" in p)
    found = [e for e in ENTRYPOINTS
             if e in tree_paths or any(p.endswith("/" + e) for p in tree_paths)]
    return {
        "source": "github-api", "name": meta["name"], "full": meta["full_name"],
        "description": meta.get("description") or "",
        "stars": meta.get("stargazers_count", 0), "forks": meta.get("forks_count", 0),
        "topics": meta.get("topics") or [], "languages": languages,
        "license": (meta.get("license") or {}).get("spdx_id"),
        "default_branch": meta.get("default_branch"),
        "homepage": meta.get("homepage") or "",
        "readme_headings": headings, "readme_chars": len(readme),
        "file_count": len(tree_paths), "tree_truncated": tree_truncated,
        "top_extensions": ext.most_common(8), "top_directories": top_dirs.most_common(8),
        "entrypoints": found,
        "has_tests": any(p.startswith(("tests/", "test/")) or "/test" in p for p in tree_paths),
        "has_ci": any(p.startswith(".github/workflows/") for p in tree_paths),
    }


def fixture_repo() -> dict:
    return {
        "source": "local-fixture", "name": "Codeo-", "full": "CodesbyFebin/Codeo-",
        "description": "CODEO code-to-video engine (local fixture metadata, not a live scan)",
        "stars": 0, "forks": 0, "topics": ["code2video", "ffmpeg", "storyboard"],
        "languages": {"Python": 62.0, "HTML": 28.0, "JavaScript": 10.0},
        "license": "MIT", "default_branch": "main", "homepage": "",
        "readme_headings": ["CODEO", "Run locally", "API", "Validated vs experimental"],
        "readme_chars": 4200, "file_count": 592, "tree_truncated": False,
        "top_extensions": [[".md", 320], [".html", 115], [".py", 48], [".js", 66]],
        "top_directories": [["examples", 300], ["templates", 112], ["scenes", 64], ["server", 3]],
        "entrypoints": ["README.md", "LICENSE", "Dockerfile", "requirements.txt", "index.html"],
        "has_tests": True, "has_ci": True,
    }


def build_storyboard(repo: dict, duration: int = 300) -> dict:
    if type(duration) is not int or not (10 <= duration <= 300):
        raise ApiError(400, "duration must be an integer between 10 and 300")
    langs = repo.get("languages") or {}
    lang_text = ", ".join(f"{k} {v:.0f}%" for k, v in list(langs.items())[:5]) or "not reported by GitHub"
    topics = ", ".join(repo.get("topics") or []) or "no topics declared"
    headings = ", ".join(repo.get("readme_headings") or []) or "no README headings found"
    entries = ", ".join(repo.get("entrypoints") or []) or "no standard entrypoint detected"
    dirs = ", ".join(f"{k} ({v} files)" for k, v in repo.get("top_directories") or []) or "tree unavailable"
    desc = repo.get("description") or "No description provided in repository metadata."
    checks = {
        "description": bool(repo.get("description")), "topics": bool(repo.get("topics")),
        "languages": bool(langs), "license": bool(repo.get("license")),
        "readme": repo.get("readme_chars", 0) > 0, "file_tree": repo.get("file_count", 0) > 0,
        "entrypoints": bool(repo.get("entrypoints")), "tests": bool(repo.get("has_tests")),
        "ci": bool(repo.get("has_ci")),
    }
    present = sum(checks.values())
    chapters = [
        ("HOOK", "What if video was code?", f"{repo['full']}: a {duration}-second evidence-driven showcase. Every scene is generated from repository metadata."),
        ("WHAT IS IT", repo["name"], desc),
        ("EVIDENCE", "What the repository declares", f"Topics: {topics}. Source: {repo.get('source')}."),
        ("MADE OF", "Stack and languages", lang_text),
        ("STRUCTURE", "Inside the tree", f"{repo.get('file_count',0)} files scanned. Largest areas: {dirs}."),
        ("ENTRYPOINTS", "Where it starts", entries),
        ("DOCUMENTATION", "README map", headings),
        ("HOW IT WORKS", "Scan, storyboard, render", "CODEO validates the URL, scans metadata, builds this storyboard deterministically, renders scenes, then encodes a video with FFmpeg."),
        ("QUALITY EVIDENCE", "Measured, not invented", f"{present}/{len(checks)} evidence fields present. Tests detected: {repo.get('has_tests')}. CI detected: {repo.get('has_ci')}."),
        ("INSTALL", "Run it", "Detected manifests: " + entries + ". Follow the repository README for exact commands."),
        ("LICENSE", repo.get("license") or "License not declared", f"Default branch: {repo.get('default_branch')}. Stars and forks are metadata, not quality scores."),
        ("CTA", "Fork it. Ship film.", f"Explore {repo['full']} and render your own repository showcase."),
    ]
    return {
        "repo": repo, "duration_seconds": duration,
        "evidence": {"checks": checks, "present": present, "total": len(checks),
                     "note": "Count of measured metadata fields present; not a quality score."},
        "chapters": [{"kicker": k, "title": t, "body": b,
                      "bars": list(langs.items())[:3] if k == "MADE OF" else []}
                     for k, t, b in chapters],
    }


class Jobs:
    def __init__(self, data_dir=None, recover=True):
        self.root=Path(data_dir or DATA_DIR)
        self.store=Store(self.root/'jobs.sqlite3')
        self.executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='codeo-render')
        if recover:
            for jid in self.store.recover(): self.executor.submit(self._run,jid)

    def create(self, storyboard, duration, owner='local', options=None):
        opts=options or {'engine':'pan','narration':'none','language':'en-IN','ai':False}
        try: jid=self.store.create(owner,storyboard,opts)
        except OverflowError as e: raise ApiError(429,str(e)) from e
        self.executor.submit(self._run,jid)
        return self.view(jid,owner)

    def _run(self, jid):
        row=self.store.claim(jid)
        if not row: return
        folder=self.root/'jobs'/jid
        try:
            shutil.rmtree(folder,ignore_errors=True); folder.mkdir(parents=True,exist_ok=True)
            sb=json.loads(row['storyboard']); opts=json.loads(row['options']); duration=sb['duration_seconds']
            if opts['ai']: sb=plan_narration(sb,opts['language'])
            audio=None
            if opts['narration']!='none':
                audio,texts=narrate(sb['chapters'],duration,folder/'voice',opts['narration'],opts['language'])
                for ch,text in zip(sb['chapters'],texts): ch['narration']=text
            result=render_video(sb,folder/'codeo.mp4',duration,folder/'scenes',audio_path=audio,layout=opts['engine'])
            (folder/'captions.srt').write_text(make_srt(sb['chapters'],duration),encoding='utf-8')
            (folder/'storyboard.json').write_text(json.dumps(sb,indent=2,ensure_ascii=False),encoding='utf-8')
            shutil.copyfile(folder/'scenes'/'scene_00.png',folder/'poster.png')
            if opts.get('webm'):
                import subprocess
                subprocess.run(['ffmpeg','-y','-v','error','-i',str(folder/'codeo.mp4'),'-c:v','libvpx-vp9','-deadline','realtime','-cpu-used','5','-threads','2','-c:a','libopus',str(folder/'codeo.webm')],check=True,timeout=max(180,duration*4),capture_output=True)
            result.pop('path',None);result['narration_provider']=opts['narration'];result['ai_generated']=opts['ai']
            # A receipt hashes every downloadable artifact. This is integrity evidence, not proof of factual accuracy.
            from renderer.render import sha256_file
            manifest={p.name:{'sha256':sha256_file(p),'bytes':p.stat().st_size} for p in folder.iterdir() if p.is_file()}
            (folder/'receipt.json').write_text(json.dumps({'version':VERSION,'artifacts':manifest,'source':sb['repo'].get('source'),'options':opts},indent=2))
            self.store.finish(jid,result=result)
        except Exception as e:
            print('render failed',jid,type(e).__name__,flush=True)
            self.store.finish(jid,error=str(e)[:300] if isinstance(e,(ValueError,RuntimeError)) else 'render failed; inspect server logs')
        finally:
            shutil.rmtree(folder/'scenes',ignore_errors=True);shutil.rmtree(folder/'voice',ignore_errors=True)

    def view(self,jid,owner='local'):
        row=self.store.get(jid,owner)
        if not row: raise ApiError(404,'job not found')
        sb=json.loads(row['storyboard'])
        out={k:row[k] for k in ('id','status','created','updated','attempts','error')}
        out.update(repo=sb['repo']['full'],duration_seconds=sb['duration_seconds'],options=json.loads(row['options']),result=json.loads(row['result']) if row['result'] else None)
        if row['status']=='complete':
            kinds=['mp4','srt','json','png','receipt']+(['webm'] if out['options'].get('webm') else [])
            out['downloads']={k:f'/api/jobs/{jid}/download/{k}' for k in kinds}
        return out

    def list(self,owner): return [self.view(r['id'],owner) for r in self.store.list(owner)]
    def delete(self,jid,owner):
        self.view(jid,owner)
        if not self.store.delete(jid,owner): raise ApiError(409,'only finished jobs can be deleted')
        shutil.rmtree(self.root/'jobs'/jid,ignore_errors=True)
    def artifact(self,jid,kind,owner='local'):
        names={'mp4':'codeo.mp4','srt':'captions.srt','json':'storyboard.json','png':'poster.png','receipt':'receipt.json','webm':'codeo.webm'}
        if kind not in names or not re.fullmatch(r'[0-9a-f]{32}',jid): raise ApiError(404,'artifact not found')
        if self.view(jid,owner)['status']!='complete': raise ApiError(409,'artifact not ready')
        path=self.root/'jobs'/jid/names[kind]
        if not path.is_file(): raise ApiError(404,'artifact not found')
        return path

JOBS = Jobs()
AUTH = Auth()
LIMITER = RateLimiter(12,60)

def options(payload):
    result={'engine':payload.get('engine','pan'),'narration':payload.get('narration','none'),'language':payload.get('language','en-IN'),'ai':payload.get('ai',False),'webm':payload.get('webm',False)}
    if result['engine'] not in ('pan','fade','blender'): raise ApiError(400,'unsupported engine')
    if result['engine']=='blender' and not shutil.which('blender'): raise ApiError(503,'Blender is not installed')
    if result['narration'] not in ('none','flite','sarvam'): raise ApiError(400,'unsupported narration')
    if result['language'] not in ('en-IN','hi-IN','ml-IN','ta-IN','te-IN','kn-IN','bn-IN','mr-IN','gu-IN','pa-IN','od-IN'): raise ApiError(400,'unsupported language')
    if type(result['ai']) is not bool or type(result['webm']) is not bool: raise ApiError(400,'ai and webm must be boolean')
    if result['narration']=='flite' and result['language']!='en-IN': raise ApiError(400,'flite supports English only')
    if result['narration']=='sarvam' and not os.environ.get('SARVAM_API_KEY'): raise ApiError(503,'Sarvam not configured')
    if result['language']!='en-IN' and result['narration']!='none' and not result['ai']: raise ApiError(400,'non-English narration requires configured AI translation')
    if result['ai'] and not (os.environ.get('CODEO_LLM_URL') and os.environ.get('CODEO_LLM_MODEL')): raise ApiError(503,'LLM not configured')
    return result


def resolve_storyboard(payload: dict) -> tuple[dict, int]:
    duration = payload.get("duration", 300)
    if payload.get("fixture") is True:
        repo = fixture_repo()
    else:
        owner, name = validate_github_url(payload.get("url"))
        repo = scan_repo(owner, name)
    return build_storyboard(repo, duration), duration


class Handler(BaseHTTPRequestHandler):
    server_version='CODEO/2.0'
    def setup(self):
        super().setup(); self.connection.settimeout(20)
    def log_message(self,*args): pass
    def _allowed_origin(self):
        origin=self.headers.get('Origin')
        host=self.headers.get('Host','')
        return origin if origin and origin in {f'http://{host}',f'https://{host}',os.environ.get('CODEO_FRONTEND_ORIGIN','')} else None
    def _headers(self,status,ctype,length):
        self.send_response(status);self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(length))
        self.send_header('X-Content-Type-Options','nosniff');self.send_header('Cache-Control','no-store')
        self.send_header('X-Frame-Options','DENY');self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; media-src 'self' blob:; connect-src 'self' https:; frame-ancestors 'none'")
        if self._allowed_origin():
            self.send_header('Access-Control-Allow-Origin',self._allowed_origin());self.send_header('Vary','Origin')
            self.send_header('Access-Control-Allow-Headers','Authorization, Content-Type');self.send_header('Access-Control-Allow-Methods','GET, POST, DELETE, OPTIONS')
        self.end_headers()
    def _send(self,status,body,ctype='application/json'):
        self._headers(status,ctype,len(body));self.wfile.write(body)
    def _json(self,status,obj): self._send(status,json.dumps(obj).encode())
    def _body(self):
        try: length=int(self.headers.get('Content-Length','0'))
        except ValueError: raise ApiError(400,'invalid content length')
        if not 0<length<=MAX_BODY: raise ApiError(400,'JSON body required (max 16 KB)')
        try: data=json.loads(self.rfile.read(length))
        except Exception: raise ApiError(400,'invalid JSON body')
        if not isinstance(data,dict): raise ApiError(400,'JSON object required')
        return data
    def _owner(self):
        if not AUTH.keys and self.headers.get('Host','').split(':')[0] not in ('127.0.0.1','localhost'):
            raise ApiError(403,'local mode accepts localhost hosts only')
        if self.headers.get('Origin') and not self._allowed_origin(): raise ApiError(403,'origin not allowed')
        try: return AUTH.owner(self.headers.get('Authorization'),self.client_address[0])
        except AuthenticationError as e: raise ApiError(401,str(e))
    def do_OPTIONS(self):
        if not self._allowed_origin(): return self._json(403,{'error':'origin not allowed'})
        self._send(204,b'')
    def do_GET(self): self.handle_request('GET')
    def do_POST(self): self.handle_request('POST')
    def do_DELETE(self): self.handle_request('DELETE')
    def handle_request(self,method):
        try:
            path=urlparse(self.path).path
            if method=='GET' and path=='/api/health': return self._json(200,{'status':'ok','version':VERSION,'ffmpeg':bool(shutil.which('ffmpeg')),'blender_installed':bool(shutil.which('blender')),'auth_required':bool(AUTH.keys),'sarvam_configured':bool(os.environ.get('SARVAM_API_KEY')),'llm_configured':bool(os.environ.get('CODEO_LLM_URL') and os.environ.get('CODEO_LLM_MODEL')),'storage':'sqlite'})
            if method=='GET' and path in ('/','/studio','/studio/'):
                return self._send(200,(ROOT/'studio'/'index.html').read_bytes(),'text/html; charset=utf-8')
            if not path.startswith('/api/'): raise ApiError(404,'not found')
            owner=self._owner()
            if method=='POST':
                if not LIMITER.allow(owner): raise ApiError(429,'request limit reached')
                payload=self._body()
                if path in ('/api/scan','/api/render'):
                    opts=options(payload) if path=='/api/render' else None
                    sb,duration=resolve_storyboard(payload)
                    if path=='/api/scan': return self._json(200,sb)
                    return self._json(202,JOBS.create(sb,duration,owner,opts))
            if method=='GET' and path=='/api/jobs': return self._json(200,{'jobs':JOBS.list(owner)})
            match=re.fullmatch(r'/api/jobs/([0-9a-f]{32})',path)
            if match:
                if method=='GET': return self._json(200,JOBS.view(match[1],owner))
                if method=='DELETE': JOBS.delete(match[1],owner);return self._json(200,{'deleted':True})
            match=re.fullmatch(r'/api/jobs/([0-9a-f]{32})/download/(mp4|srt|json|png|receipt|webm)',path)
            if method=='GET' and match:
                file=JOBS.artifact(match[1],match[2],owner)
                ctype={'mp4':'video/mp4','webm':'video/webm','png':'image/png','srt':'text/plain; charset=utf-8','json':'application/json','receipt':'application/json'}[match[2]]
                with file.open('rb') as src:
                    self._headers(200,ctype,os.fstat(src.fileno()).st_size);shutil.copyfileobj(src,self.wfile,1024*1024)
                return
            raise ApiError(404,'not found')
        except ApiError as e: self._json(e.status,{'error':e.message})
        except (BrokenPipeError,ConnectionResetError): pass
        except Exception as e:
            print('API failure:',type(e).__name__,flush=True);self._json(500,{'error':'internal server error'})

def main():
    host=os.environ.get('CODEO_HOST','127.0.0.1');port=int(os.environ.get('PORT','8765'))
    if host not in ('127.0.0.1','::1','localhost') and not AUTH.keys: raise SystemExit('Non-loopback binding requires CODEO_API_KEYS_JSON')
    print(f'CODEO {VERSION} http://{host}:{port}/studio/');ThreadingHTTPServer((host,port),Handler).serve_forever()

if __name__=='__main__': main()
