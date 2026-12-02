"""Точные дубликаты изображений кешируются по альбомам. Исходники читаем порциями ограниченного размера."""
from collections import Counter, defaultdict
from contextlib import closing
import hashlib
from itertools import zip_longest
import json
from queue import Queue, Full, Empty
from threading import Lock, Thread, Event
import time
from uuid import uuid4

from photo_database import connect
from photo_paths import PhotoError

SCHEMA='''CREATE TABLE IF NOT EXISTS photo_fingerprints(
 file_id TEXT PRIMARY KEY, version TEXT NOT NULL, signature TEXT NOT NULL,
 digest TEXT NOT NULL, content_group TEXT NOT NULL)'''

def version(row):
    value=row['source'] if 'source' in row else [row['bytes'],row['modified_ns']]
    return json.dumps(value,sort_keys=True,separators=(',',':'))

def candidates(rows):
    images=[r for r in rows if r.get('state')=='active' and r.get('kind','photo')=='photo' and r.get('mime','').startswith('image/')]
    sizes=Counter(r['bytes'] for r in images)
    return [r for r in images if sizes[r['bytes']]>1]

def cache(db):
    db.execute(SCHEMA)
    return {r[0]:dict(zip(('version','signature','digest','content_group'),r[1:]))
            for r in db.execute('SELECT file_id,version,signature,digest,content_group FROM photo_fingerprints')}

def flags(rows,saved,signatures):
    groups=defaultdict(list)
    for row in candidates(rows):
        item=saved.get(row['id'])
        if item and item['version']==version(row) and item['signature']==signatures.get(row['id']):
            groups[(item['digest'],item['content_group'])].append(row['id'])
    return {id for ids in groups.values() if len(ids)>1 for id in ids}

def hash_chunks(chunks):
    digest=hashlib.sha256()
    with closing(chunks):
        for part in chunks:digest.update(part)
    return digest.hexdigest()

def equal_chunks(left,right):
    missing=object()
    with closing(left),closing(right):
        return all(a is not missing and b is not missing and a==b
                   for a,b in zip_longest(left,right,fillvalue=missing))

def index(db,rows,signature,chunks):
    saved=cache(db);selected=candidates(rows);updated={};representatives=defaultdict(dict)
    for row in selected:
        key=row['id'];stamp=signature(row);item=saved.get(key)
        valid=item and item['version']==version(row) and item['signature']==stamp
        if not valid:
            digest=hash_chunks(chunks(row));group=uuid4().hex
            item=dict(version=version(row),signature=stamp,digest=digest,content_group=group)
        else:item=dict(item)
        if item['content_group'] not in representatives[item['digest']]:
            for candidate_group,other in representatives[item['digest']].items():
                # Совпавший хеш даёт кандидата. Совпадение подтверждаем сравнением байтов.
                if equal_chunks(chunks(row),chunks(other)):
                    item['content_group']=candidate_group;break
        updated[key]=item
        representatives[item['digest']].setdefault(item['content_group'],row)
    if any(signature(row)!=updated[row['id']]['signature'] for row in selected):
        raise PhotoError('Файл изменился во время проверки дубликатов',409)
    for id,item in updated.items():
        db.execute('INSERT OR REPLACE INTO photo_fingerprints VALUES(?,?,?,?,?)',
                   (id,item['version'],item['signature'],item['digest'],item['content_group']))
    present={r['id'] for r in rows}
    for id in saved:
        if id not in present:db.execute('DELETE FROM photo_fingerprints WHERE file_id=?',(id,))

class DuplicateChecks:
    def __init__(self,store,vault):
        self.store=store;self.vault=vault;self.queue=Queue(maxsize=64)
        self.lock=Lock();self.pending=set();self.failed={};self.stop=Event();self.thread=None

    def close(self):
        self.stop.set()
        if self.thread:self.thread.join(timeout=2)

    def submit(self,key,work):
        with self.lock:
            if self.stop.is_set():return False
            self.failed={k:v for k,v in self.failed.items() if v>time.monotonic()}
            if self.failed.get(key,0)>time.monotonic():return False
            if key in self.pending:return True
            self.pending.add(key)
            try:self.queue.put_nowait((key,work))
            except Full:self.pending.remove(key);return True
            if self.thread is None:
                self.thread=Thread(target=self.run,daemon=True,name='photo-duplicates');self.thread.start()
            return True

    def run(self):
        while not self.stop.is_set():
            try:key,work=self.queue.get(timeout=.5)
            except Empty:continue
            try:work()
            except Exception as error:
                with self.lock:self.failed[key]=time.monotonic()+10
                try:
                    from audit_logging import log_event
                    log_event('photolan','PHOTO_DUPLICATES_ERROR',type(error).__name__,'LOCAL')
                except Exception:pass
            finally:
                with self.lock:self.pending.discard(key)
                self.queue.task_done()

    def ordinary_sources(self,album):
        def signature(row):
            stat=self.store.photo_path(album,row).stat()
            if stat.st_size!=row['bytes'] or stat.st_mtime_ns!=row['modified_ns']:
                raise PhotoError('Каталог фотографии ожидает обновления',409)
            return json.dumps([stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns])
        def chunks(row):
            with self.store.photo_path(album,row).open('rb') as file:
                while part:=file.read(1024*1024):
                    if self.stop.is_set():raise PhotoError('Проверка дубликатов остановлена',409)
                    yield part
        return signature,chunks

    def ordinary(self,account,album_id):
        album=self.store.album(album_id,account)
        if album.get('deleted_album'):return dict(duplicates=[],pending=False)
        with connect(album['database']) as db:
            rows=[dict(r) for r in db.execute('SELECT * FROM photos')];saved=cache(db)
        signature,_=self.ordinary_sources(album)
        try:signatures={r['id']:signature(r) for r in candidates(rows)}
        except (OSError,PhotoError):return dict(duplicates=[],pending=False)
        needed=any(r['id'] not in saved or saved[r['id']]['version']!=version(r) or
                   saved[r['id']]['signature']!=signatures[r['id']] for r in candidates(rows))
        def work():
            with self.store.write(recover=False):
                current=self.store.album(album_id,account)
                if current.get('deleted_album'):return
                with connect(current['database']) as db:
                    fresh=[dict(r) for r in db.execute('SELECT * FROM photos')]
                    index(db,fresh,*self.ordinary_sources(current))
        key=('ordinary',str(self.store.root()),album_id)
        pending=self.submit(key,work) if needed else False
        return dict(duplicates=sorted(flags(rows,saved,signatures)),pending=pending)

    def private_sources(self,folder,album_id,token,secret):
        def chunks(row):
            from private_crypto import wipe
            desc=row['source']
            for part in range(desc['chunks']):
                if self.stop.is_set() or not self.vault.grants.has(token):raise PhotoError('Закрытый альбом заблокирован',423)
                data=self.vault.read_part(secret,album_id,folder,desc,part)
                try:yield data
                finally:wipe(data)
        return version,chunks

    def private(self,account,session,album_id):
        vault=self.vault;folder=vault.folder(account,album_id);token=vault.token(account,session,album_id)
        with vault.grants.use(token) as secret,vault.database(folder,album_id,secret) as db:
            if self.store.album_trash.deleted(folder):return dict(duplicates=[],pending=False)
            rows=vault.rows(db);saved=cache(db)
        signatures={r['id']:version(r) for r in candidates(rows)}
        needed=any(r['id'] not in saved or saved[r['id']]['version']!=version(r) for r in candidates(rows))
        def work():
            with vault.grants.use(token) as secret,self.store.write(recover=False):
                current=vault.folder(account,album_id)
                if self.store.album_trash.deleted(current):return
                with vault.database(current,album_id,secret) as db:
                    index(db,vault.rows(db),*self.private_sources(current,album_id,token,secret))
                    db.commit();vault.save(current,album_id,secret,db,account)
        key=('private',str(self.store.root()),album_id,token)
        pending=self.submit(key,work) if needed else False
        return dict(duplicates=sorted(flags(rows,saved,signatures)),pending=pending)

def install(app,store,vault):
    from flask import g,jsonify,request
    checks=DuplicateChecks(store,vault);app.extensions['photo_duplicates']=checks
    @app.get('/api/albums/<album_id>/duplicates')
    def photo_duplicates(album_id):
        if album_id=='sort':raise PhotoError('Проверка дубликатов в sort отключена',403)
        return jsonify(checks.ordinary({'user_id':g.account['user_id'],'is_admin':g.account.get('is_admin',False)},album_id))
    @app.get('/api/private/<album_id>/duplicates')
    def private_duplicates(album_id):
        return jsonify(checks.private({'user_id':g.account['user_id'],'is_admin':g.account.get('is_admin',False)},request.cookies.get('lan_hub_auth',''),album_id))
