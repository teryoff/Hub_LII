"""Ключ не попадает в cookie, JSON или SQL. Разрешение привязано к действующей сессии Hub."""
import atexit
from contextlib import contextmanager
import hashlib
import threading
import time
from photo_paths import PhotoError

IDLE=15*60


class Grants:
    def __init__(self):
        self.items={};self.failures={};self.epochs={};self.lock=threading.RLock();self.stop=threading.Event()
        self.thread=threading.Thread(target=self._clean,name='PhotoLAN-key-cleaner',daemon=True);self.thread.start();atexit.register(self.close)

    def token(self,account,session,album):
        if not session:raise PhotoError('Необходим вход',401)
        return (account['user_id'],hashlib.sha256(session.encode()).digest(),album)

    def put(self,token,secret,epoch=None):
        with self.lock:
            if epoch is not None and epoch!=self.epochs.get(token,0):raise PhotoError('Открытие альбома отменено',423)
            self._drop(token);self.items[token]={'secret':secret,'seen':time.monotonic(),'users':0,'revoked':False}

    def epoch(self,token):
        with self.lock:return self.epochs.setdefault(token,0)

    def _drop(self,token):
        entry=self.items.pop(token,None)
        if entry:
            entry['revoked']=True
            if not entry['users']:entry['secret'].close()

    def has(self,token):
        with self.lock:
            entry=self.items.get(token)
            if entry and time.monotonic()-entry['seen']>=IDLE:self._drop(token);return False
            return bool(entry)

    def touch(self,token):
        with self.lock:
            if not self.has(token):return False
            self.items[token]['seen']=time.monotonic();return True

    @contextmanager
    def use(self,token):
        with self.lock:
            if not self.has(token):raise PhotoError('Введите секретную фразу альбома',423)
            entry=self.items[token];entry['users']+=1;entry['seen']=time.monotonic()
        try:yield entry['secret']
        finally:
            with self.lock:
                entry['users']-=1
                if entry['revoked'] and not entry['users']:entry['secret'].close()

    def revoke(self,token):
        with self.lock:self.epochs[token]=self.epochs.get(token,0)+1;self._drop(token)

    def revoke_session(self,session):
        digest=hashlib.sha256(session.encode()).digest()
        with self.lock:
            for token in set(self.items)|set(self.epochs):
                if token[1]==digest:self.revoke(token)

    def revoke_album(self,owner,album):
        with self.lock:
            for token in set(self.items)|set(self.epochs):
                if token[0]==owner and token[2]==album:self.revoke(token)

    def throttle(self,token,failed=False):
        with self.lock:
            now=time.monotonic();row=self.failures.get(token,{'count':0,'until':0})
            if not failed and now<row['until']:raise PhotoError('Слишком много попыток. Повторите через минуту',429)
            if failed:
                row['count']+=1;row['until']=now+(60 if row['count']>=5 else 0);self.failures[token]=row
            else:
                if row['until'] and now-row['until']>600:self.failures.pop(token,None)

    def _clean(self):
        while not self.stop.wait(5):
            with self.lock:
                for token in list(self.items):self.has(token)
                now=time.monotonic()
                for token,row in list(self.failures.items()):
                    if now-row['until']>600:self.failures.pop(token,None)

    def close(self):
        self.stop.set()
        with self.lock:
            for token in list(self.items):self._drop(token)
