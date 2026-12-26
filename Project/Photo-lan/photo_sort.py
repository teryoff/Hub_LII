"""Входящие изображения без индекса доступны только администратору. SQL альбома и кеш превью не используются."""
from datetime import datetime
import hashlib,math,mimetypes,os,re,stat,time,uuid
from threading import RLock
from werkzeug.datastructures import FileStorage
from photo_paths import PhotoError,checked,container,identity,name,plain,unique_name
from photo_formats import IMAGE_EXTENSIONS
from photo_search import search_terms,matches_search
from photo_order import order_files

ALBUM='sort'


def signature(info):
    return [info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns]


class SortStore:
    def __init__(self,store):self.store=store;self.snapshots={};self.lock=RLock()
    def folder(self,account,create=False):
        if account.get('is_admin') is not True:raise PhotoError('Альбом не найден',404)
        parent=container(self.store.root(),account['user_id'],create)
        if parent is None:return None
        folder=checked(parent/ALBUM,self.store.root())
        if not folder.exists():
            if not create:return None
            if any(item.name.casefold()==ALBUM for item in parent.iterdir()):raise PhotoError('Имя sort уже занято',409)
            folder.mkdir()
        plain(folder,True)
        if any((folder/item).exists() for item in ('index.sqlite3','index.sqlite3.enc','.private-owned')):
            if create:raise PhotoError('Имя sort занято обычным альбомом. Сначала переименуйте его',409)
            return None
        return folder
    def key(self,account):return str(self.store.root()),account['user_id']
    def invalidate(self,account):
        with self.lock:self.snapshots.pop(self.key(account),None)
    def model(self,account):
        if account.get('is_admin') is not True:return None
        folder=self.folder(account)
        if folder is None:return None
        with self.lock:cached=self.snapshots.get(self.key(account))
        return dict(id=ALBUM,name=ALBUM,owner=account['user_id'],scope='personal',raw=True,
                    created=folder.stat().st_ctime,photo_count=len(cached) if cached is not None else None,
                    cover_url='/api/albums/sort/cover',permissions=dict(read=True,download=True,upload=True,move=True,delete=False,modify=False,manage=False))
    def create(self,account):
        with self.store.write(recover=False):self.folder(account,True)
        return ALBUM
    def scan(self,account,refresh=False):
        folder=self.folder(account)
        if folder is None:raise PhotoError('Альбом не найден',404)
        key=self.key(account)
        with self.lock:
            if not refresh and key in self.snapshots:return list(self.snapshots[key].values())
        rows={}
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.name.startswith('.') or os.path.splitext(entry.name)[1].casefold() not in IMAGE_EXTENSIONS:continue
                try:
                    name(entry.name);info=entry.stat(follow_symlinks=False)
                    if not stat.S_ISREG(info.st_mode) or getattr(info,'st_file_attributes',0)&0x400:continue
                except (FileNotFoundError,PhotoError):continue
                item=hashlib.sha256((account['user_id']+'\0sort\0'+entry.name).encode('utf8')).hexdigest()[:32]
                mime=mimetypes.guess_type(entry.name)[0] or 'application/octet-stream'
                stamp=datetime.fromtimestamp(info.st_mtime).isoformat();base=f'/api/albums/sort/photos/{item}'
                rows[item]=dict(id=item,name=entry.name,uploader=account['user_id'],bytes=info.st_size,width=0,height=0,
                    mime=mime,taken=stamp,modified_ns=info.st_mtime_ns,added=info.st_mtime,state='active',deleted=None,album_id=ALBUM,album=ALBUM,scope='personal',
                    raw=True,can_favorite=False,media_type='image',audio=None,
                    permissions=dict(read=True,download=True,upload=True,move=True,delete=False,modify=False,manage=False),
                    preview_url=base+'/view',file_url=base+'/view',download_url=base+'/download')
        with self.lock:self.snapshots[key]=rows
        return list(rows.values())
    def capture_dates(self,account,rows):
        from PIL import Image
        from photo_decode import capture_date
        folder=self.folder(account)
        for row in rows:
            if 'capture_checked' in row:continue
            path=checked(folder/row['name'],self.store.root())
            try:
                plain(path,False)
                with Image.open(path) as source:
                    taken=capture_date(source)
                if taken:
                    row['taken']=datetime.strptime(taken,'%Y:%m:%d %H:%M:%S').isoformat()
            except (OSError,ValueError,TypeError,SyntaxError,Image.DecompressionBombError,PhotoError):
                pass
            row['capture_checked']=True

    def catalog(self,account,offset=0,limit=120,focus='',refresh=False,query='',*,order=None):
        rows=self.scan(account,refresh);terms=search_terms(query)
        rows=[row for row in rows if matches_search(row['name']+' '+ALBUM,terms)]
        if order and order[0]=='taken':self.capture_dates(account,rows)
        order_files(rows,order,lambda row:(row['added'],row['name']))
        if focus:
            index=next((i for i,row in enumerate(rows) if row['id']==focus),None)
            if index is not None:offset=index//limit*limit
        return dict(photos=rows[offset:offset+limit],offset=offset,total=len(rows),has_more=offset+limit<len(rows),sort_album=self.model(account))
    def resolve(self,account,photo_id):
        if not isinstance(photo_id,str) or not re.fullmatch(r'[a-f0-9]{32}',photo_id):raise PhotoError('Файл не найден',404)
        folder=self.folder(account)
        if folder is None:raise PhotoError('Альбом не найден',404)
        for refresh in (False,True):
            with self.lock:exists=self.key(account) in self.snapshots
            if refresh or not exists:self.scan(account,True)
            with self.lock:row=self.snapshots.get(self.key(account),{}).get(photo_id)
            if row:
                path=checked(folder/row['name'],self.store.root())
                if path.exists():plain(path,False);return path,row
        raise PhotoError('Файл не найден',404)
    def upload(self,account,file,modified_at=None):
        filename=name(file.filename or '')
        if os.path.splitext(filename)[1].casefold() not in IMAGE_EXTENSIONS:raise PhotoError('В sort можно загружать только изображения',415)
        with self.store.write(recover=False):
            folder=self.folder(account)
            if folder is None:raise PhotoError('Альбом не найден',404)
            filename=unique_name(filename,[item.name for item in folder.iterdir()])
            temporary=checked(folder/('.'+uuid.uuid4().hex+'.part'),self.store.root());size=0
            maximum=self.store.config()['max_upload_mb']*1024**2
            try:
                with temporary.open('xb') as output:
                    while chunk:=file.stream.read(1024*1024):
                        size+=len(chunk)
                        if size>maximum:raise PhotoError('Превышен размер загружаемого файла',413)
                        self.store.ensure_space(len(chunk));output.write(chunk)
                    output.flush();os.fsync(output.fileno())
                if not size:raise PhotoError('Пустой файл',415)
                if modified_at is not None:
                    try:timestamp=float(modified_at)/1000
                    except (TypeError,ValueError):raise PhotoError('Некорректная дата файла')
                    if not math.isfinite(timestamp) or timestamp<0 or timestamp>time.time()+86400:raise PhotoError('Некорректная дата файла')
                    os.utime(temporary,(timestamp,timestamp))
                os.replace(temporary,checked(folder/filename,self.store.root()))
            finally:temporary.unlink(missing_ok=True)
            self.invalidate(account)
        return hashlib.sha256((account['user_id']+'\0sort\0'+filename).encode('utf8')).hexdigest()[:32]
    def validate_source(self,account,record):
        if account.get('is_admin') is not True or record.get('owner')!=account['user_id']:raise PhotoError('Действие запрещено',403)
        folder=self.folder(account)
        if folder is None:raise PhotoError('Альбом не найден',404)
        path=checked(folder/name(record['name']),self.store.root());plain(path,False)
        if signature(path.stat())!=record['signature']:raise PhotoError('Файл в sort изменился. Обновите альбом',409)
        return path
    def finish_source(self,record,owner):
        if record.get('owner')!=owner:raise PhotoError('Повреждена операция перемещения',409)
        parent=container(self.store.root(),identity(owner));folder=checked(parent/ALBUM,self.store.root()) if parent else None
        if folder is None or not folder.is_dir():return
        if any((folder/item).exists() for item in ('index.sqlite3','index.sqlite3.enc','.private-owned')):return
        plain(folder,True);source=checked(folder/name(record['name']),self.store.root())
        if source.exists():
            plain(source,False)
            # Другой файл, записанный извне под тем же именем, не удаляем.
            if signature(source.stat())==record['signature']:source.unlink()
        photo_id=hashlib.sha256((owner+'\0sort\0'+record['name']).encode('utf8')).hexdigest()[:32]
        with self.lock:self.snapshots.get((str(self.store.root()),owner),{}).pop(photo_id,None)
    def move(self,account,photo_id,target):
        if target==ALBUM:raise PhotoError('Выберите обычный альбом')
        path,row=self.resolve(account,photo_id)
        with path.open('rb') as source:
            record=dict(owner=account['user_id'],name=row['name'],signature=signature(os.fstat(source.fileno())))
            return self.store.upload(account,target,FileStorage(stream=source,filename=row['name']),modified_at=str(record['signature'][3]/1000000),sort_source=record)
