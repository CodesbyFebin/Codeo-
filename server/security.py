"""Operator-provisioned bearer keys (minimum 32 chars), owner isolation, request limiting."""
import hashlib, hmac, json, os, threading, time, re
from collections import deque, OrderedDict
class AuthenticationError(Exception): pass
class Auth:
    def __init__(self, raw=None):
        raw = os.environ.get('CODEO_API_KEYS_JSON','') if raw is None else raw
        self.keys = {}
        if raw:
            keys = json.loads(raw)
            if not isinstance(keys,dict) or not keys: raise ValueError('CODEO_API_KEYS_JSON must map owners to tokens')
            for owner, token in keys.items():
                if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',owner) or not isinstance(token,str) or len(token)<32 or token.startswith('REPLACE_WITH_') or list(keys.values()).count(token)>1:
                    raise ValueError('Unique 32+ character keys and simple owner IDs required')
                self.keys[owner]=hashlib.sha256(token.encode()).digest()
    def owner(self,header,remote):
        if not self.keys:
            if remote in ('127.0.0.1','::1'): return 'local'
            raise AuthenticationError('authentication required')
        if not header or not header.startswith('Bearer ') or len(header)>1024: raise AuthenticationError('bearer token required')
        digest=hashlib.sha256(header[7:].encode()).digest()
        for owner, key in self.keys.items():
            if hmac.compare_digest(digest,key): return owner
        raise AuthenticationError('invalid bearer token')
class RateLimiter:
    def __init__(self, limit=20, window=60):
        self.limit,self.window=limit,window; self.buckets=OrderedDict(); self.lock=threading.Lock()
    def allow(self,key):
        with self.lock:
            now=time.monotonic(); q=self.buckets.setdefault(key,deque()); self.buckets.move_to_end(key)
            if len(self.buckets)>1024: self.buckets.popitem(last=False)
            while q and q[0] <= now-self.window: q.popleft()
            if len(q)>=self.limit: return False
            q.append(now); return True
