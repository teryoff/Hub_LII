"""Перемещение целых альбомов с возможностью восстановления. Зашифрованные данные остаются закрытыми."""
import math,os,re,time
from common_config import save_json,read_json_resource
from config_errors import ConfigReadError
from photo_paths import PhotoError,checked,plain,container,identity,name,unique_name

MARKER='.album-lifecycle.json'

class AlbumTrash:
    def __init__(self,store):self.store=store
    def root(self,owner,create=False):
        parent=container(self.store.root(),owner)
        if parent is None:return None
        path=checked(parent/'Корзина'/'Альбомы',self.store.root())
        if not path.exists():
            if not create:return None
            path.mkdir(parents=True)
        plain(path,True);marker=checked(path/'.photolan-albums',self.store.root());expected='PhotoLAN-albums:1:'+owner
        if not marker.exists():
            if not create or any(path.iterdir()):raise PhotoError('Папка корзины альбомов уже занята',409)
            with marker.open('x',encoding='utf8') as stream:stream.write(expected);stream.flush();os.fsync(stream.fileno())
        if plain(marker,False).read_text(encoding='utf8')!=expected:raise PhotoError('Неизвестная корзина альбомов',409)
        return path
    def info(self,folder):
        marker=checked(folder/MARKER,self.store.root())
        if not marker.exists():return None
        plain(marker,False)
        if marker.stat().st_size>8192:raise PhotoError('Повреждён журнал альбома',503)
        try:data=read_json_resource(marker)
        except (ConfigReadError,ValueError) as error:raise PhotoError('Повреждён журнал альбома',503) from error
        if not isinstance(data,dict) or data.get('format')!='PhotoLAN-album-trash:1' or not re.fullmatch('[a-f0-9]{32}',str(data.get('id',''))) or data.get('kind') not in ('ordinary','private') or data.get('state') not in ('trashing','trash','restoring','purging'):
            raise PhotoError('Повреждён журнал альбома',503)
        owner=data.get('container');owner=owner if owner=='all' else identity(owner)
        identity(data.get('deleted_by'));name(data.get('name'),album=True)
        if type(data.get('deleted')) not in (int,float) or not math.isfinite(data['deleted']) or data['deleted']<0:raise PhotoError('Повреждена дата удаления альбома',503)
        original=data.get('original')
        if data['kind']=='private':
            if original!='.private-'+data['id'] or owner=='all':raise PhotoError('Повреждён путь закрытого альбома',503)
        else:name(original,album=True)
        parent=container(self.store.root(),owner)
        if parent is None or folder not in (parent/original,parent/'Корзина'/'Альбомы'/data['id'],parent/data.get('restore_name',original)):
            raise PhotoError('Недопустимое расположение альбома',503)
        if data.get('restore_name') and data['kind']=='ordinary':name(data['restore_name'],album=True)
        return data
    def save(self,folder,data):save_json(checked(folder/MARKER,self.store.root()),data)
    def paths(self,owner,kind=None):
        root=self.root(owner)
        if root is None:return
        for folder in root.iterdir():
            if not re.fullmatch('[a-f0-9]{32}',folder.name):continue
            checked(folder,self.store.root());plain(folder,True);record=self.info(folder)
            if record and (kind is None or record['kind']==kind):yield folder,record
    def deleted(self,folder):return self.info(folder) is not None
    def active(self,folder):
        if self.deleted(folder):raise PhotoError('Альбом находится в корзине. Сначала восстановите его',409)
    def destination(self,owner,album,kind=None):
        if not re.fullmatch('[a-f0-9]{32}',str(album)):return None
        root=self.root(owner)
        if root is None:return None
        folder=checked(root/album,self.store.root())
        if not folder.is_dir():return None
        record=self.info(folder)
        return folder if record and record['id']==album and (kind is None or record['kind']==kind) else None
    def trash(self,account,album_id,vault=None):
        if album_id=='sort':raise PhotoError('Папка sort предназначена только для сортировки',403)
        with self.store.write():
            if vault:
                folder=vault.folder(account,album_id);self.active(folder);owner=account['user_id'];label=vault.public_name(folder);kind='private'
                if any(row['album']==album_id for row in vault.uploads.values()):raise PhotoError('Дождитесь завершения загрузки в альбом',409)
            else:
                album=self.store.album(album_id,account,'manage');folder=album['path'];owner='all' if album['scope']=='all' else album['owner'];label=album['name'];kind='ordinary'
            self.root(owner,True)
            if (folder/'.deleted-files').exists():raise PhotoError('Служебное имя в альбоме уже занято',409)
            record=dict(format='PhotoLAN-album-trash:1',id=album_id,kind=kind,container=owner,name=label,original=folder.name,deleted_by=account['user_id'],deleted=time.time(),state='trashing')
            self.save(folder,record);self.finish(folder,record)
    def change(self,account,album_id,action,vault=None,skip_trash=None):
        with self.store.write():
            if vault:folder=vault.folder(account,album_id)
            else:
                album=self.store.album(album_id,account)
                if not self.store.permissions(album,account)['manage']:raise PhotoError('Изменение альбома запрещено',403)
                folder=album['path']
            record=self.info(folder)
            if not record or record['state']!='trash':raise PhotoError('Альбом уже восстановлен или изменился',409)
            if action=='restore':
                parent=container(self.store.root(),record['container']);label=record['original']
                if record['kind']=='ordinary':label=unique_name(label,[p.name for p in parent.iterdir()])
                elif (parent/label).exists():raise PhotoError('Конфликт восстановления закрытого альбома',409)
                record.update(state='restoring',restore_name=label)
            elif action=='purge':record.update(state='purging',**self.store.purge_plan(skip_trash))
            else:raise PhotoError('Неизвестное действие с альбомом')
            self.save(folder,record);self.finish(folder,record)
    def finish(self,folder,record):
        parent=container(self.store.root(),record['container']);root=self.root(record['container'],True)
        if record['state']=='trashing':
            target=checked(root/record['id'],self.store.root())
            if folder!=target:
                if target.exists():raise PhotoError('Корзина альбома уже занята. Файлы сохранены',409)
                os.rename(folder,target);folder=target
            if record['kind']=='ordinary':
                old=checked(parent/'Корзина'/record['id'],self.store.root());new=checked(folder/'.deleted-files',self.store.root())
                if old.exists():
                    if new.exists():raise PhotoError('Конфликт корзины файлов альбома',409)
                    os.rename(old,new)
            record['state']='trash';self.save(folder,record)
        elif record['state']=='restoring':
            target=checked(parent/record['restore_name'],self.store.root())
            if record['kind']=='ordinary':
                old=checked(folder/'.deleted-files',self.store.root());new=checked(parent/'Корзина'/record['id'],self.store.root())
                if old.exists():
                    if new.exists():raise PhotoError('Корзина файлов уже занята. Файлы сохранены',409)
                    new.parent.mkdir(exist_ok=True);os.rename(old,new)
            if folder!=target:
                if target.exists():raise PhotoError('Имя восстановленного альбома уже занято',409)
                os.rename(folder,target);folder=target
            if record['kind']=='ordinary':
                from photo_database import connect
                with connect(folder/'index.sqlite3') as db:db.execute('UPDATE album SET name=?',(record['restore_name'],))
            checked(folder/MARKER,self.store.root()).unlink()
        elif record['state']=='purging':self.purge(folder,record)
    def purge(self,folder,record):
        if folder!=self.destination(record['container'],record['id'],record['kind']):raise PhotoError('Недопустимая папка удаления',409)
        files=[];directories=[]
        for current,children,names in os.walk(folder,followlinks=False):
            current=checked(type(folder)(current),self.store.root());plain(current,True);directories.append(current)
            for child in children:plain(checked(current/child,self.store.root()),True)
            for child in names:files.append(plain(checked(current/child,self.store.root()),False))
        if record.get('final_trash_root'):
            from photo_trash import archive,verify_complete
            if record.get('archived'):verify_complete(record['final_trash_root'],record['id'],record['id'])
            else:
                sources={p.relative_to(folder).as_posix():p for p in files}
                archive(record['final_trash_root'],record['id'],record['id'],sources,directories=[p.relative_to(folder).as_posix() for p in directories if p!=folder],min_free_disk_gb=self.store.config().get('min_free_disk_gb',20))
                record['archived']=True;self.save(folder,record)
        for file in files:
            if file.name!=MARKER:file.unlink(missing_ok=True)
        for directory in reversed(directories):
            if directory!=folder:directory.rmdir()
        (folder/MARKER).unlink();folder.rmdir()
    def recover(self):
        for owner,parent in self.store.containers(all_users=True):
            candidates=[folder for folder in parent.iterdir() if folder.is_dir() and folder.name!='Корзина']
            candidates.extend(folder for folder,_ in self.paths(owner))
            for folder in candidates:
                record=self.info(folder)
                if record and record['state']!='trash':self.finish(folder,record)
    def cleanup(self):
        accounts=self.store.accounts()
        for owner,_ in self.store.containers(all_users=True):
            for folder,record in list(self.paths(owner)):
                user=accounts.get(record['deleted_by'])
                if not user or record['state']!='trash':continue
                prefs=self.store.personal({**user,'user_id':record['deleted_by']})['trash']
                if prefs['auto_cleanup_enabled'] and record['deleted']<time.time()-prefs['retention_days']*86400:
                    record.update(state='purging',**self.store.purge_plan());self.save(folder,record);self.finish(folder,record)
