"""Зашифрованный SQL и неизменяемые зашифрованные части файлов. Открытые данные на диск не выгружаются."""
from contextlib import contextmanager
from datetime import datetime
import hmac
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
import time
import uuid
from photo_paths import PhotoError,container,checked,plain,name,unique_name
from private_crypto import (CHUNK,PROFILE,MAX_SQL,derive,descriptor,crypt_part,part_length,
                            seal_sql,open_sql,encode,b64,unb64,wipe)
from private_sessions import Grants
from photo_search import search_terms, matches_search
from photo_order import order_files
from photo_recent import RECENT_SECONDS

def identity(value):
    if not isinstance(value,str) or not re.fullmatch('[a-f0-9]{32}',value):raise PhotoError('Альбом или файл не найден',404)
    return value

SCHEMA='''PRAGMA temp_store=MEMORY; PRAGMA journal_mode=MEMORY;
CREATE TABLE album(id TEXT PRIMARY KEY,name TEXT NOT NULL,created REAL NOT NULL,cover TEXT);
CREATE TABLE files(id TEXT PRIMARY KEY,data TEXT NOT NULL);
PRAGMA user_version=2;'''


def disk_usage(store,user):
    parent=container(store.root(),user)
    if parent is None:return 0
    total=0
    folders=[folder for folder in parent.iterdir() if re.fullmatch(r'\.private-[a-f0-9]{32}',folder.name)]
    folders.extend(folder for folder,_ in store.album_trash.paths(user,'private'))
    for folder in folders:
        checked(folder,store.root());marker=checked(folder/'.private-owned',store.root())
        deleted=store.album_trash.info(folder);album=deleted['id'] if deleted else folder.name[9:]
        if not marker.is_file() or plain(marker,False).read_text()!='PhotoLAN-private:2:'+user+':'+album:continue
        for path in folder.rglob('*'):
            checked(path,store.root())
            if path.is_file():plain(path,False);total+=path.stat().st_size
    return total


class PrivateStore:
    def __init__(self,store):
        self.store=store;self.grants=Grants();self.uploads={};self.upload_lock=threading.RLock();self.kdf_slots=threading.BoundedSemaphore(2)

    def folder(self,account,album):
        identity(album);parent=container(self.store.root(),account['user_id'])
        if parent is None:raise PhotoError('Закрытый альбом не найден',404)
        folder=checked(parent/('.private-'+album),self.store.root())
        if not folder.is_dir():folder=self.store.album_trash.destination(account['user_id'],album,'private') or folder
        marker=checked(folder/'.private-owned',self.store.root())
        if not folder.is_dir() or not marker.is_file() or plain(marker,False).read_text()!='PhotoLAN-private:2:'+account['user_id']+':'+album:
            raise PhotoError('Закрытый альбом не найден',404)
        return folder

    def token(self,account,session,album):return self.grants.token(account,session,album)

    def folders(self,account):
        parent=container(self.store.root(),account['user_id'])
        if parent is None:return
        for path in parent.iterdir():
            if re.fullmatch(r'\.private-[a-f0-9]{32}',path.name):yield path.name[9:],self.folder(account,path.name[9:])
        for path,record in self.store.album_trash.paths(account['user_id'],'private'):yield record['id'],self.folder(account,record['id'])

    def usage(self,user):
        return disk_usage(self.store,user)

    def quota(self,account,additional):
        usage=self.store.usage(account['user_id'])
        if usage['limit_bytes'] and usage['used_bytes']+additional>usage['limit_bytes']:raise PhotoError('Недостаточно места. Закрытая корзина также входит в квоту',413)

    def atom(self,path,data):
        checked(path,self.store.root());temporary=path.with_name('.'+uuid.uuid4().hex+'.part')
        try:
            with temporary.open('xb') as stream:stream.write(data);stream.flush();os.fsync(stream.fileno())
            os.replace(temporary,path)
            if os.name!='nt':
                fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
                try:os.fsync(fd)
                finally:os.close(fd)
        finally:temporary.unlink(missing_ok=True)

    def public_name(self,folder):
        try:
            path=checked(folder/'header.json',self.store.root());plain(path,False)
            if path.stat().st_size>16384:return 'Закрытый альбом'
            return name(json.loads(path.read_text(encoding='utf8')).get('name'),album=True)
        except (PhotoError,OSError,ValueError,TypeError,AttributeError):return 'Закрытый альбом'

    def sync_public_name(self,folder,label):
        label=name(label,album=True);path=checked(folder/'header.json',self.store.root());plain(path,False)
        if path.stat().st_size>16384:raise PhotoError('Повреждён заголовок альбома',422)
        data=json.loads(path.read_text(encoding='utf8'))
        if data.get('format')!='PhotoLAN-private' or data.get('version')!=2 or data.get('kdf')!=PROFILE:
            raise PhotoError('Неподдерживаемый формат закрытого альбома',422)
        if data.get('name')!=label:
            data['name']=label;self.atom(path,encode(data))

    def save(self,folder,album,secret,db,account=None):
        # serialize() работает с SQLite в памяти. Базу на диске не открываем.
        serialized=bytearray(db.serialize())
        try:cipher=seal_sql(secret,album,serialized)
        finally:wipe(serialized)
        path=folder/'index.sqlite3.enc'
        if account:self.quota(account,max(0,len(cipher)-(path.stat().st_size if path.exists() else 0)))
        self.atom(path,cipher)
        self.sync_public_name(folder,db.execute('SELECT name FROM album').fetchone()[0])

    @contextmanager
    def database(self,folder,album,secret):
        path=checked(folder/'index.sqlite3.enc',self.store.root());plain(path,False)
        if path.stat().st_size>MAX_SQL+28:raise PhotoError('Повреждён закрытый каталог',422)
        serialized=open_sql(secret,album,path.read_bytes());db=sqlite3.connect(':memory:');db.row_factory=sqlite3.Row
        try:
            db.execute('PRAGMA temp_store=MEMORY');db.execute('PRAGMA journal_mode=MEMORY');db.deserialize(serialized);wipe(serialized)
            db.execute('PRAGMA trusted_schema=OFF');db.execute('PRAGMA temp_store=MEMORY');db.execute('PRAGMA secure_delete=ON')
            if db.execute('PRAGMA user_version').fetchone()[0]!=2 or db.execute('SELECT id FROM album').fetchone()[0]!=album or db.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise PhotoError('Повреждён закрытый каталог',422)
            yield db
        finally:wipe(serialized);db.close()

    def create(self,account,session,label,phrase):
        label=name(label,album=True);album=uuid.uuid4().hex;salt=os.urandom(16);secret=None;folder=None
        if not self.kdf_slots.acquire(blocking=False):raise PhotoError('Шифрование занято. Повторите через несколько секунд',429)
        try:secret=derive(phrase,salt)
        finally:wipe(phrase);self.kdf_slots.release()
        try:
            with self.store.write():
                self.store.ensure_space(65536)
                self.quota(account,65536)
                parent=container(self.store.root(),account['user_id'],True);folder=checked(parent/('.private-incoming-'+album),self.store.root());folder.mkdir()
                (folder/'objects').mkdir();(folder/'.incoming').mkdir()
                (folder/'.private-owned').write_text('PhotoLAN-private:2:'+account['user_id']+':'+album)
                self.atom(folder/'header.json',encode({'format':'PhotoLAN-private','version':2,'salt':b64(salt),'kdf':PROFILE,'name':label}))
                db=sqlite3.connect(':memory:')
                try:
                    db.executescript(SCHEMA);db.execute('INSERT INTO album VALUES(?,?,?,NULL)',(album,label,time.time()));db.commit();self.save(folder,album,secret,db)
                finally:db.close()
                os.replace(folder,parent/('.private-'+album));folder=None
            self.grants.put(self.token(account,session,album),secret);secret=None
            return album
        finally:
            if secret:secret.close()
            if folder and folder.exists():self.remove_staging(folder,creation=True)

    def unlock(self,account,session,album,phrase):
        token=self.token(account,session,album);epoch=self.grants.epoch(token);self.grants.throttle(token);folder=self.folder(account,album);secret=None
        header=checked(folder/'header.json',self.store.root());plain(header,False)
        data=json.loads(header.read_text())
        if data.get('format')!='PhotoLAN-private' or data.get('version')!=2 or data.get('kdf')!=PROFILE:raise PhotoError('Неподдерживаемый формат закрытого альбома',422)
        if not self.kdf_slots.acquire(blocking=False):raise PhotoError('Шифрование занято. Повторите через несколько секунд',429)
        try:secret=derive(phrase,unb64(data['salt'],16))
        finally:wipe(phrase);self.kdf_slots.release()
        try:
            with self.store.write(),self.database(folder,album,secret) as db:
                self.sync_public_name(folder,db.execute('SELECT name FROM album').fetchone()[0])
                self.collect_objects(folder,db)
            self.grants.put(token,secret,epoch);secret=None
        except PhotoError:self.grants.throttle(token,failed=True);raise
        finally:
            if secret:secret.close()

    def lock(self,account,session,album):
        self.folder(account,album)
        token=self.token(account,session,album);self.grants.revoke(token)
        with self.upload_lock:
            for upload,row in list(self.uploads.items()):
                if row['token']==token:
                    with self.store.write():self.remove_staging(row['folder'])
                    self.uploads.pop(upload,None)

    def list(self,account,session):
        result=[]
        for album,folder in self.folders(account):
            from private_cover import url
            token=self.token(account,session,album);opened=self.grants.has(token);label=self.public_name(folder);count=0;cover=url(self,folder,album)
            if opened:
                with self.grants.use(token) as secret,self.database(folder,album,secret) as db:
                    row=dict(db.execute('SELECT * FROM album').fetchone());label=row['name'];items=self.rows(db);count=sum(p['state']=='active' for p in items)
            deleted=self.store.album_trash.deleted(folder)
            rights={key:opened and (not deleted or key in ('read','download')) for key in ('read','download','upload','modify','delete','manage')}
            result.append({'id':album,'owner':account['user_id'],'name':label,'encrypted':True,'unlocked':opened,'deleted':deleted,'can_delete_album':True,'scope':'personal','photo_count':count,'cover_url':cover,'permissions':rights})
        return result

    @staticmethod
    def rows(db):return [json.loads(row[0]) for row in db.execute('SELECT data FROM files')]

    def catalog(self,account,session,album,view='photos',query='',offset=0,focus='',*,limit=120,order=None):
        recent_after=time.time()-RECENT_SECONDS
        folder=self.folder(account,album);token=self.token(account,session,album)
        with self.grants.use(token) as secret,self.database(folder,album,secret) as db:
            label=db.execute('SELECT name FROM album').fetchone()[0]
            deleted=self.store.album_trash.deleted(folder)
            all_rows=self.rows(db);terms=search_terms(query);rows=[p for p in all_rows if (deleted or (p['state']=='trash')==(view=='trash')) and (view!='recent' or p['added']>=recent_after) and (view!='favorites' or p['liked']) and matches_search(p['name']+' '+label+' '+json.dumps(p.get('audio') or {},ensure_ascii=False),terms)]
            order_files(rows,order if view=='albums' else None,lambda p:p['taken'] if view=='trash' else p['added'])
            target=next((i for i,p in enumerate(rows) if p['id']==focus),None)
            if target is not None:offset=target//limit*limit
            public=[self.public(album,label,p) for p in rows[offset:offset+limit]]
            if deleted:
                for row in public:row.update(album_deleted=True,can_favorite=False,permissions=dict(read=True,download=True,upload=False,modify=False,delete=False,manage=False))
            return {'photos':public,'favorites':[p['id'] for p in all_rows if p['liked'] and not deleted],
                    'counts':{'photos':sum(p['state']=='active' for p in all_rows),'recent':sum(p['state']=='active' and p['added']>=recent_after for p in all_rows),'favorites':sum(p['state']=='active' and p['liked'] for p in all_rows),'trash':sum(p['state']=='trash' for p in all_rows)},'total':len(rows),'offset':offset,'has_more':offset+limit<len(rows)}

    def public(self,album,label,row):
        result={k:v for k,v in row.items() if k not in {'source','preview','liked'}};base=f'/api/private/{album}/files/{row["id"]}'
        result.update(encrypted=True,album_id=album,album=label,scope='personal',permissions=dict.fromkeys(('read','download','upload','modify','delete','manage'),True),preview_url=base+'/preview',file_url=base+'/view',download_url=base+'/download')
        return result

    def begin(self,account,session,album,data):
        folder=self.folder(account,album);token=self.token(account,session,album)
        self.store.album_trash.active(folder)
        with self.grants.use(token):pass
        size=data.get('bytes');kind=data.get('media_type');mime=data.get('mime','');cover=data.get('cover',False)
        if cover:raise PhotoError('Обложка загружается отдельным открытым запросом',400)
        filename=name(data.get('name'),album=cover is True)
        if kind not in ('image','audio','video') or not re.fullmatch(r'(?:image|audio|video)/[a-zA-Z0-9.+-]{1,70}',str(mime)):raise PhotoError('Неподдерживаемый тип файла',415)
        if type(cover) is not bool or cover and kind!='image':raise PhotoError('Обложкой может быть только изображение')
        from photo_formats import IMAGE_EXTENSIONS,VIDEO_EXTENSIONS,AUDIO_EXTENSIONS
        extension=Path(filename).suffix.casefold()
        if extension not in IMAGE_EXTENSIONS|VIDEO_EXTENSIONS|AUDIO_EXTENSIONS or cover and extension not in IMAGE_EXTENSIONS:raise PhotoError('Формат файла не поддерживается',415)
        config=self.store.config()
        limit=config['max_cover_upload_mb' if cover else 'max_video_upload_mb' if kind=='video' else 'max_audio_upload_mb' if kind=='audio' else 'max_upload_mb']*1024**2
        if type(size) is not int or not 0<=size<=limit:raise PhotoError('Превышен размер загружаемого файла',413)
        preview_size=data.get('preview_bytes')
        width=data.get('width',config['preview_size']);height=data.get('height',config['preview_size'])
        if type(preview_size) is not int or not 1<=preview_size<=20*1024**2 or any(type(v) is not int or not 1<=v<=100000 for v in (width,height)):raise PhotoError('Некорректное превью')
        audio=data.get('audio');taken=data.get('taken')
        if audio is not None and (not isinstance(audio,dict) or len(encode(audio))>65536):raise PhotoError('Некорректные метаданные аудио')
        try:taken=datetime.fromisoformat(taken).isoformat()
        except (ValueError,TypeError):taken=datetime.now().isoformat()
        try:modified=datetime.fromisoformat(data.get('modified',taken)).isoformat()
        except (ValueError,TypeError):raise PhotoError('Некорректная дата изменения файла')
        source=descriptor(uuid.uuid4().hex,size,'file');preview=descriptor(uuid.uuid4().hex,preview_size,'preview');upload=uuid.uuid4().hex
        row={'id':uuid.uuid4().hex,'name':filename,'bytes':size,'mime':mime,'media_type':kind,'audio':audio,
             'taken':taken,'modified':modified,'added':time.time(),'width':width,'height':height,
             'state':'active','deleted':None,'liked':False,'source':source,'preview':preview}
        with self.upload_lock,self.store.write():
            if sum(p['token']==token for p in self.uploads.values())>=4:raise PhotoError('Слишком много незавершённых загрузок',429)
            self.store.ensure_space(size+preview_size+(source['chunks']+preview['chunks'])*16+65536)
            self.quota(account,min(size,CHUNK)+preview_size+65536)
            incoming=checked(folder/'.incoming'/upload,self.store.root());incoming.mkdir()
            for desc in (source,preview):(incoming/desc['id']).mkdir()
            self.uploads[upload]={'token':token,'album':album,'folder':incoming,'row':row,'parts':set(),'seen':time.monotonic()}
        return upload

    def uploaded(self,account,session,album,upload):
        identity(upload);token=self.token(account,session,album);row=self.uploads.get(upload)
        if not row or row['token']!=token:raise PhotoError('Загрузка закрытого альбома недоступна',404)
        return row

    def put(self,account,session,album,upload,kind,index,data):
        if kind not in ('source','preview'):raise PhotoError('Часть не найдена',404)
        with self.upload_lock:
            row=self.uploaded(account,session,album,upload);desc=row['row'][kind]
            if len(data)!=part_length(desc,index):raise PhotoError('Неполная часть файла',422)
            with self.grants.use(row['token']) as secret,self.store.write():
                target=checked(row['folder']/desc['id']/(str(index)+'.bin'),self.store.root())
                if target.exists():
                    # Распознаём повтор до шифрования, чтобы не использовать тот же nonce GCM для изменившихся данных.
                    previous=crypt_part(secret,album,desc,index,plain(target,False).read_bytes(),opening=True)
                    try:
                        if not hmac.compare_digest(previous,data):raise PhotoError('Часть уже загружена. Начните загрузку заново',409)
                    finally:wipe(previous)
                else:
                    cipher=crypt_part(secret,album,desc,index,data)
                    try:self.store.ensure_space(len(cipher));self.quota(account,len(cipher));self.atom(target,cipher)
                    finally:wipe(cipher)
                row['parts'].add((kind,index));row['seen']=time.monotonic()

    def finish(self,account,session,album,upload):
        with self.upload_lock:
            pending=self.uploaded(account,session,album,upload);row=pending['row'];folder=self.folder(account,album)
            needed={(kind,i) for kind in ('source','preview') for i in range(row[kind]['chunks'])}
            if not needed<=pending['parts']:raise PhotoError('Загружены не все части файла',409)
            with self.grants.use(pending['token']) as secret,self.store.write(),self.database(folder,album,secret) as db:
                committed=db.execute('SELECT data FROM files WHERE id=?',(row['id'],)).fetchone()
                if committed:
                    row=json.loads(committed[0]);pending['row']=row
                else:
                    row['name']=unique_name(row['name'],[p['name'] for p in self.rows(db) if p['state']=='active'])
                    db.execute('INSERT INTO files VALUES(?,?)',(row['id'],json.dumps(row,ensure_ascii=False)))
                for kind in ('source','preview'):
                    desc=row[kind];source=pending['folder']/desc['id'];target=folder/'objects'/desc['id']
                    # При повторе зашифрованные данные могут уже лежать на диске после прерванной записи SQL.
                    if source.exists():os.replace(source,target)
                    elif not target.is_dir():raise PhotoError('Загрузка прервана. Добавьте файл заново',409)
                db.commit();self.save(folder,album,secret,db,account)
                pending['folder'].rmdir();self.uploads.pop(upload,None);self.collect_objects(folder,db)
            return row['id']

    def abort(self,account,session,album,upload):
        with self.upload_lock,self.store.write():
            row=self.uploaded(account,session,album,upload);self.remove_staging(row['folder']);self.uploads.pop(upload,None)
            if self.grants.has(row['token']):
                with self.grants.use(row['token']) as secret,self.database(self.folder(account,album),album,secret) as db:self.collect_objects(self.folder(account,album),db)

    def mutate(self,account,session,album,data):
        folder=self.folder(account,album);token=self.token(account,session,album);action=data.get('action')
        self.store.album_trash.active(folder)
        with self.grants.use(token) as secret,self.store.write(),self.database(folder,album,secret) as db:
            plan=self.store.purge_plan(data.get('skip_trash')) if action=='purge' else {}
            if action=='rename':db.execute('UPDATE album SET name=?',(name(data.get('name'),album=True),))
            else:
                ids=data.get('ids');rows=self.rows(db)
                if not isinstance(ids,list) or not ids or len(ids)>100000:raise PhotoError('Выберите файлы')
                for id in ids:
                    identity(id);row=next((p for p in rows if p['id']==id),None)
                    if row is None:raise PhotoError('Файл не найден',404)
                    if action=='like':
                        if type(data.get('liked')) is not bool:raise PhotoError('Некорректное состояние избранного')
                        row['liked']=data['liked']
                    elif action=='trash':row.update(state='trash',deleted=time.time())
                    elif action=='restore':
                        if any(p['id']!=id and p['state']=='active' and p['name'].casefold()==row['name'].casefold() for p in rows):raise PhotoError('Файл с таким именем уже существует',409)
                        row.update(state='active',deleted=None)
                    elif action=='purge':
                        if row['state']!='trash':raise PhotoError('Сначала переместите файл в корзину')
                        if plan.get('final_trash_root'):
                            self.archive_purged(folder,album,secret,db,row,plan['final_trash_root'])
                        db.execute('DELETE FROM files WHERE id=?',(id,));continue
                    else:raise PhotoError('Неизвестное действие')
                    db.execute('UPDATE files SET data=? WHERE id=?',(json.dumps(row,ensure_ascii=False),id))
            db.commit();self.save(folder,album,secret,db,account);self.collect_objects(folder,db)

    def archive_purged(self,folder,album,secret,db,row,root):
        from photo_trash import archive
        prefix='.private-'+album+'/'
        sources={}
        for kind in ('source','preview'):
            desc=row[kind]
            for index in range(desc['chunks']):
                relative='objects/'+identity(desc['id'])+'/'+str(index)+'.bin'
                sources[prefix+relative]=checked(folder/relative,self.store.root())
        export=sqlite3.connect(':memory:')
        try:
            export.executescript(SCHEMA)
            info=db.execute('SELECT id,name,created FROM album').fetchone()
            export.execute('INSERT INTO album VALUES(?,?,?,NULL)',tuple(info))
            export.execute('INSERT INTO files VALUES(?,?)',(row['id'],json.dumps({**row,'state':'active','deleted':None},ensure_ascii=False)))
            export.commit();serialized=bytearray(export.serialize())
            try:cipher=seal_sql(secret,album,serialized)
            finally:wipe(serialized)
        finally:export.close()
        archive(root,album,row['id'],sources,data={
            prefix+'index.sqlite3.enc':cipher,
            prefix+'header.json':plain(checked(folder/'header.json',self.store.root()),False).read_bytes(),
            prefix+'.private-owned':plain(checked(folder/'.private-owned',self.store.root()),False).read_bytes(),
        },directories=(prefix+'.incoming',),min_free_disk_gb=self.store.config().get('min_free_disk_gb',20))

    def media(self,account,session,album,file_id=None,mode='view'):
        folder=self.folder(account,album);token=self.token(account,session,album)
        with self.grants.use(token) as secret,self.database(folder,album,secret) as db:
            if file_id is None:
                found=db.execute('SELECT cover FROM album').fetchone()[0]
                if not found:raise PhotoError('Обложка не задана',404)
                row=json.loads(found)
            else:
                identity(file_id);found=db.execute('SELECT data FROM files WHERE id=?',(file_id,)).fetchone()
                if not found:raise PhotoError('Файл не найден',404)
                row=json.loads(found[0])
        desc=row['preview'] if mode=='preview' else row['source']
        return token,folder,desc,row

    def read_part(self,secret,album,folder,desc,index):
        path=checked(folder/'objects'/identity(desc['id'])/(str(index)+'.bin'),self.store.root());plain(path,False)
        if path.stat().st_size!=part_length(desc,index)+16:raise PhotoError('Повреждён зашифрованный файл',422)
        return crypt_part(secret,album,desc,index,path.read_bytes(),opening=True)

    def collect_objects(self,folder,db):
        rows=self.rows(db);cover=db.execute('SELECT cover FROM album').fetchone()[0]
        if cover:rows.append(json.loads(cover))
        keep={p[k]['id'] for p in rows for k in ('source','preview')}
        for pending in list(self.uploads.values()):
            if pending['album']==folder.name[9:]:keep.update(pending['row'][k]['id'] for k in ('source','preview'))
        for path in (folder/'objects').iterdir():
            identity(path.name)
            if path.name not in keep:self.remove_staging(path)

    def remove_staging(self,path,creation=False):
        checked(path,self.store.root())
        for child in path.iterdir():
            checked(child,self.store.root())
            if child.is_dir():
                if creation and child.name not in ('objects','.incoming'):raise PhotoError('Недопустимое хранилище',409)
                self.remove_staging(child)
            else:
                if not (re.fullmatch(r'(?:\d+\.bin|\.[a-f0-9]{32}\.part)',child.name) or creation and child.name in ('.private-owned','header.json','index.sqlite3.enc')):raise PhotoError('Недопустимый служебный файл',409)
                plain(child,False);child.unlink()
        path.rmdir()

    def maintenance(self):
        # Без открытого ключа можно проверить только зашифрованные промежуточные данные.
        with self.upload_lock,self.store.write():
            now=time.monotonic()
            for upload,row in list(self.uploads.items()):
                if now-row['seen']>900 or not self.grants.has(row['token']):self.remove_staging(row['folder']);self.uploads.pop(upload,None)
            for user in self.store.accounts():
                for _,folder in self.folders({'user_id':user}):
                    for path in (folder/'.incoming').iterdir():
                        if path.name not in self.uploads and time.time()-path.stat().st_mtime>86400:identity(path.name);self.remove_staging(path)
                parent=container(self.store.root(),user)
                if parent is None:continue
                for path in parent.iterdir():
                    if not re.fullmatch(r'\.private-incoming-[a-f0-9]{32}',path.name) or time.time()-path.stat().st_mtime<86400:continue
                    marker=checked(path/'.private-owned',self.store.root())
                    if marker.is_file() and plain(marker,False).read_text()=='PhotoLAN-private:2:'+user+':'+path.name[18:]:self.remove_staging(path,creation=True)

    def close(self):self.grants.close()
