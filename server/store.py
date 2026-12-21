"""Durable single-process jobs; SQLite is the authority for owner and status."""
import sqlite3, json, time, uuid
from pathlib import Path
from contextlib import closing

class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as c:
            c.execute('PRAGMA journal_mode=WAL')
            c.execute('''CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, status TEXT NOT NULL,
                storyboard TEXT NOT NULL, options TEXT NOT NULL, created REAL NOT NULL,
                updated REAL NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                result TEXT, error TEXT)''')
            c.commit()
    def connect(self):
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        return c
    def create(self, owner, storyboard, options):
        jid = uuid.uuid4().hex; now = time.time()
        with closing(self.connect()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute("SELECT count(*) FROM jobs WHERE status IN ('queued','rendering')").fetchone()[0] >= 4:
                raise OverflowError('render queue is full')
            if c.execute('SELECT count(*) FROM jobs WHERE owner=?', (owner,)).fetchone()[0] >= 100:
                raise OverflowError('job history limit reached; delete finished jobs')
            c.execute('INSERT INTO jobs VALUES (?,?,?,?,?,?,?,0,NULL,NULL)', (jid,owner,'queued',json.dumps(storyboard),json.dumps(options),now,now))
        return jid
    def recover(self):
        with closing(self.connect()) as c, c:
            c.execute("UPDATE jobs SET status=CASE WHEN attempts>=2 THEN 'failed' ELSE 'queued' END,error=CASE WHEN attempts>=2 THEN 'worker interrupted twice' ELSE NULL END WHERE status='rendering'")
            return [r[0] for r in c.execute("SELECT id FROM jobs WHERE status='queued' ORDER BY created")]
    def claim(self,jid):
        with closing(self.connect()) as c,c:
            n=c.execute("UPDATE jobs SET status='rendering', attempts=attempts+1,updated=? WHERE id=? AND status='queued'",(time.time(),jid)).rowcount
            return dict(c.execute('SELECT * FROM jobs WHERE id=?',(jid,)).fetchone()) if n else None
    def finish(self,jid,result=None,error=None):
        with closing(self.connect()) as c,c:
            c.execute('UPDATE jobs SET status=?,result=?,error=?,updated=? WHERE id=?',('failed' if error else 'complete',json.dumps(result) if result else None,error,time.time(),jid))
    def get(self,jid,owner):
        with closing(self.connect()) as c:
            r=c.execute('SELECT * FROM jobs WHERE id=? AND owner=?',(jid,owner)).fetchone()
            return dict(r) if r else None
    def list(self,owner):
        with closing(self.connect()) as c:
            return [dict(r) for r in c.execute('SELECT * FROM jobs WHERE owner=? ORDER BY created DESC LIMIT 100',(owner,))]
    def delete(self,jid,owner):
        with closing(self.connect()) as c,c:
            return bool(c.execute("DELETE FROM jobs WHERE id=? AND owner=? AND status IN ('complete','failed')",(jid,owner)).rowcount)
