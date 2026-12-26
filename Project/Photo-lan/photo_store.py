"""Каталоги альбомов, права и учёт квоты с межпроцессной синхронизацией.

Строки SQLite сохраняют незавершённые файловые операции, чтобы их можно было закончить после перезапуска.
Проверяем только помеченные каталоги PhotoLAN. Существующие фото непосредственно в корне не учитываем.
"""
from contextlib import contextmanager, ExitStack
import json
import errno
import math
import os
from pathlib import Path
import re
import sqlite3
import time
import uuid
from threading import local

from common_config import (PHOTOLAN_USER_CONFIG_DEFAULT, get_service_config, load_user_config,
                           update_user_config, load_json, update_json, json_file_lock, load_named_config)
from schemas.fields import complete
from schemas.photo import PERSONAL
from account_access_rules import action_allowed
from photo_paths import PhotoError, checked, container, identity, name, plain, storage_root, unique_name
from photo_database import connect, initialize, read
from photo_images import EXTENSIONS, metadata, preview
from photo_formats import BROWSER_IMAGES, IMAGE_EXTENSIONS, VIDEO_EXTENSIONS, AUDIO_EXTENSIONS, is_video, media_type
from photo_audio_store import AudioStore, save_audio
from photo_disk import DiskSpaceCache, ensure_free
from photo_storage import MediaRoot
from photo_search import search_terms, matches_search
from photo_order import order_files
from audit_logging import log_event
from photo_sort import SortStore
from photo_recent import RECENT_SECONDS
from photo_album_trash import AlbumTrash

RIGHTS = ('read','download','upload','modify','delete')


def foreign_album(album, account):
    return album['scope'] != 'all' and album['owner'] != account['user_id']


def shared_settings(value):
    if value is None:value={}
    if not isinstance(value,dict) or set(value)-{'upload','delete'} or any(type(v) is not bool for v in value.values()):
        raise PhotoError('Некорректные общие разрешения альбома')
    return {key:value.get(key,False) for key in ('upload','delete')}


class PhotoStore(AudioStore):
    def __init__(self, config=None):
        self.config_loader = config or (lambda: get_service_config('photolan'))
        self.disk_space = DiskSpaceCache()
        self.media_root = MediaRoot()
        self._root_local = local()
        self.sort = SortStore(self)
        self.album_trash = AlbumTrash(self)

    def config(self):
        return self.config_loader()

    def root(self):
        pinned=getattr(self._root_local,'pinned',None)
        if pinned:
            path,device,inode=pinned;storage_root(str(path));info=path.stat()
            if (info.st_dev,info.st_ino)!=(device,inode):raise PhotoError('Хранилище изменилось во время операции. Повторите запрос',503)
            return path
        return self.media_root.get(self.config()['photo_folder'])

    def ensure_space(self, additional=0):
        ensure_free(self.root(),self.config(),additional)

    def accounts(self):
        return load_named_config('hub_accounts')['users']

    @contextmanager
    def write(self, *, recover=True):
        root = self.root()
        with json_file_lock(root / '.photolan-write'):
            previous=getattr(self._root_local,'pinned',None);info=root.stat()
            self._root_local.pinned=(root,info.st_dev,info.st_ino)
            try:
                if recover:self.recover()
                yield
            finally:self._root_local.pinned=previous

    def containers(self, *, all_users=False, user=None):
        root = self.root()
        owners = [*self.accounts()] if all_users else [identity(user)]
        for owner in [*owners,'all']:
            try:
                folder = container(root,owner)
            except PhotoError:
                # Уже существующая папка сама по себе не запускает импорт.
                continue
            if folder:
                yield owner, folder

    def albums(self, account=None):
        for owner, folder in self.containers(all_users=account is None or account.get('is_admin') is True,
                                             user=account.get('user_id') if account else None):
            if owner == 'all' and account is not None and not action_allowed(account, 'photo_view_shared'):
                continue
            paths=[path for path in folder.iterdir() if not path.name.startswith('.') and path.name!='Корзина' and path.is_dir()]
            paths.extend(path for path,_ in self.album_trash.paths(owner,'ordinary'))
            for path in paths:
                checked(path, self.root())
                database = checked(path/'index.sqlite3', self.root())
                if not database.is_file():
                    continue
                try:
                    info = read(database)
                except sqlite3.DatabaseError as error:
                    raise PhotoError('Повреждён SQL-каталог альбома: '+path.name,503) from error
                if info and re.fullmatch(r'[a-f0-9]{32}',info['id']):
                    deletion=self.album_trash.info(path)
                    if deletion and deletion['id']!=info['id']:raise PhotoError('Повреждён журнал альбома',503)
                    info.update(path=path, database=database, container=folder,deleted_album=bool(deletion),deletion=deletion)
                    yield info

    def permissions(self, album, account):
        # Удалённые аккаунты не могут оставаться владельцами общих альбомов.
        effective_owner = album['owner'] if album['owner'] in self.accounts() else 'admin'
        if album.get('deleted_album'):
            manage=account.get('is_admin') is True or effective_owner==account['user_id']
            return dict(read=manage,download=manage,upload=False,modify=False,delete=False,manage=manage)
        if account.get('is_admin') is True or effective_owner == account['user_id']:
            return dict.fromkeys((*RIGHTS,'manage'),True)
        if album['scope'] != 'all':
            return dict.fromkeys((*RIGHTS,'manage'),False)
        with connect(album['database']) as db:
            row = db.execute('SELECT upload,"delete" FROM sharing WHERE id=1').fetchone()
        return {'read':True,'download':True,'upload':bool(row['upload']),
                'delete':bool(row['delete']),'modify':False,'manage':False}

    def album(self, album_id, account, action='read'):
        if not isinstance(album_id,str) or not re.fullmatch(r'[a-f0-9]{32}',album_id):
            raise PhotoError('Альбом не найден',404)
        for album in self.albums(account):
            if album['id'] == album_id:
                rights = self.permissions(album,account)
                if not rights['read']:
                    break
                if action not in ('read','download'):self.album_trash.active(album['path'])
                if not rights.get(action):
                    raise PhotoError('Действие с этим альбомом запрещено',403)
                return album
        raise PhotoError('Альбом не найден',404)

    def create_album(self, account, label, shared=False, sharing=None):
        if shared and not action_allowed(account, 'photo_view_shared'):
            raise PhotoError('Доступ к общим альбомам запрещён', 403)
        label = name(label,album=True)
        if account.get('is_admin') is True and label.casefold()=='sort':
            if shared or sharing is not None:raise PhotoError('sort — личная папка сортировки администратора')
            return self.sort.create(account)
        settings=shared_settings(sharing)
        if not shared and sharing is not None:raise PhotoError('Общие разрешения доступны только общему альбому')
        with self.write():
            parent = container(self.root(),'all' if shared else account['user_id'],True)
            if any(p.name.casefold()==label.casefold() for p in parent.iterdir()):
                raise PhotoError('Альбом с таким названием уже существует',409)
            folder = checked(parent/label,self.root())
            folder.mkdir()
            for child in ('.incoming','.previews'):
                (folder/child).mkdir()
            album_id = uuid.uuid4().hex
            initialize(folder/'index.sqlite3',(album_id,label,account['user_id'],'all' if shared else 'personal',time.time()),settings)
            self.personal(account,create=True)
        return album_id

    def personal(self, account, callback=None, create=False):
        user_id = account['user_id']
        if account.get('is_admin') is True:
            if callback is None:
                return load_user_config(user_id, 'photolan', PHOTOLAN_USER_CONFIG_DEFAULT)
            return update_user_config(user_id, 'photolan', callback, PHOTOLAN_USER_CONFIG_DEFAULT)
        folder = container(self.root(), user_id, create or callback is not None)
        if folder is None:
            return json.loads(json.dumps(PHOTOLAN_USER_CONFIG_DEFAULT))
        path = checked(folder/'photolan.json', self.root())
        if path.exists():
            plain(path,False)
        if callback is None:
            return complete(load_json(path,PHOTOLAN_USER_CONFIG_DEFAULT),PERSONAL,path)
        def change(data):
            prepared = complete(data,PERSONAL,path)
            callback(prepared)
            data.clear(); data.update(complete(prepared,PERSONAL,path))
        return update_json(path,change,PHOTOLAN_USER_CONFIG_DEFAULT)

    def usage(self, user_id):
        used = 0
        for album in self.albums():
            with connect(album['database']) as db:
                used += db.execute('SELECT COALESCE(SUM(bytes),0) FROM photos WHERE uploader=?',(user_id,)).fetchone()[0]
        user = self.accounts().get(user_id,{})
        from private_store import disk_usage
        used += disk_usage(self,user_id)
        limit = int(float(user.get('photo_quota_gb',0))*1024**3)
        return {'used_bytes':used,'limit_bytes':limit,'remaining_bytes':max(0,limit-used) if limit else None}

    def catalog(self, account, *, view='photos', album_id='', query='', offset=0, limit=120, focus='', all_accessible=False, order=None):
        recent_after = time.time() - RECENT_SECONDS
        preview_size=self.config()['preview_size']
        albums, foreign_albums, trashed_albums, photos, personal_photos, library_photos = [], [], [], [], [], []
        prefs = self.personal(account,create=True)
        ordinary_account = {**account,'is_admin':False} if account.get('is_admin') is True else account
        for album in self.albums(account):
            rights = self.permissions(album,account)
            if not rights['read']:
                continue
            foreign = foreign_album(album,account)
            deleted=album.get('deleted_album',False)
            visible_trash=deleted and (album['deletion']['deleted_by']==account['user_id'] or album['owner']==account['user_id'] or album['scope']=='all' and rights['manage'])
            ordinary_rights = self.permissions(album,ordinary_account) if ordinary_account is not account else rights
            with connect(album['database']) as db:
                rows = [dict(row) for row in db.execute("SELECT * FROM photos WHERE state IN ('active','trash')")]
                audio_rows = {r['photo_id']:json.loads(r['data']) for r in db.execute('SELECT photo_id,data FROM audio_metadata')}
            if deleted and not visible_trash and album_id!=album['id']:continue
            target_albums = trashed_albums if deleted else foreign_albums if foreign else albums
            target_albums.append({key:album[key] for key in ('id','name','owner','scope','created')})
            target_albums[-1].update(permissions=rights,deleted=deleted,photo_count=sum(p['kind']=='photo' and (deleted or p['state']=='active') for p in rows),
                                    cover_url=f"/api/albums/{album['id']}/cover")
            for row in rows:
                if row['kind'] != 'photo' or row['state']=='trash' and not rights['delete'] and not deleted:
                    continue
                item = {key:row[key] for key in ('id','name','uploader','bytes','width','height','mime','taken','added','modified_ns','state','deleted')}
                item.update(album_id=album['id'],album=album['name'],scope=album['scope'],permissions=rights,can_favorite=not foreign and not deleted,album_deleted=deleted,
                    media_type=media_type(row['mime']),audio=audio_rows.get(row['id']),
                    preview_url=f"/api/albums/{album['id']}/photos/{row['id']}/preview?v={row['modified_ns']}-{preview_size}",
                    file_url=f"/api/albums/{album['id']}/photos/{row['id']}/view",
                    download_url=f"/api/albums/{album['id']}/photos/{row['id']}/download")
                ordinary_visible = not deleted and not foreign and ordinary_rights['read'] and (row['state']!='trash' or ordinary_rights['delete'])
                if ordinary_visible:personal_photos.append(item)
                owned=album['owner']==account['user_id']
                if ordinary_visible and owned:library_photos.append(item)
                if album_id == album['id'] or not album_id and (all_accessible or ordinary_visible and (view not in ('photos','recent') or owned)):photos.append(item)
        terms = search_terms(query)
        selected = [p for p in photos if (p.get('album_deleted') and album_id or not p.get('album_deleted') and (p['state']=='trash') == (view=='trash'))
                    and (view!='recent' or p['added']>=recent_after)
                    and (not album_id or p['album_id']==album_id)
                    and (view!='favorites' or p['can_favorite'] and p['id'] in prefs['favorites'])
                    and matches_search(p['name']+' '+p['album']+' '+p['taken']+' '+' '.join(str(v) for v in (p.get('audio') or {}).values()), terms)]
        order_files(selected, order if album_id and view=='albums' else None,
                    lambda p:p['taken'] if view=='trash' else p['added'])
        if focus:
            if not re.fullmatch(r'[a-f0-9]{32}',focus):raise PhotoError('Некорректная ссылка на файл')
            index=next((i for i,p in enumerate(selected) if p['id']==focus),None)
            if index is not None:offset=index//limit*limit
        usage = self.usage(account['user_id'])
        if account.get('is_admin') is True:
            usage.update(self.disk_space.snapshot(self.root()))
        eligible_favorites = {p['id'] for p in personal_photos if p['can_favorite']}
        return {'albums':albums,'foreign_albums':foreign_albums,'trashed_albums':trashed_albums,'album_order':prefs['album_order'],'photos':selected[offset:offset+limit], 'total':len(selected),
                'counts':{'photos':sum(p['state']=='active' for p in library_photos),
                          'recent':sum(p['state']=='active' and p['added']>=recent_after for p in library_photos),
                          'trash':sum(p['state']=='trash' for p in personal_photos)+len(trashed_albums),
                          'favorites':sum(p['state']=='active' and p['id'] in prefs['favorites'] for p in personal_photos),
                          'albums':len(albums),'shared':sum(a['scope']=='all' for a in albums)},
                'offset':offset,'has_more':offset+limit<len(selected),
                'favorites':[id for id in prefs['favorites'] if id in eligible_favorites],'usage':usage}

    def row(self, album, photo_id):
        if not isinstance(photo_id,str) or not re.fullmatch(r'[a-f0-9]{32}',photo_id):
            raise PhotoError('Фотография не найдена',404)
        with connect(album['database']) as db:
            row = db.execute('SELECT * FROM photos WHERE id=?',(photo_id,)).fetchone()
        if not row:
            raise PhotoError('Фотография не найдена',404)
        return dict(row)

    def live_path(self, album, row):
        return checked(album['path']/name(row['name'],album=True),self.root())

    def trash_path(self, album, row):
        if album.get('deleted_album'):return checked(album['path']/'.deleted-files'/row['id']/name(row['name'],album=True),self.root())
        return checked(album['container']/'Корзина'/album['id']/row['id']/name(row['name'],album=True),self.root())

    def photo_path(self, album, row):
        if row['state'] not in ('active','trash'):
            raise PhotoError('Операция с фотографией ещё не завершена',409)
        return plain(self.trash_path(album,row) if row['state']=='trash' else self.live_path(album,row),False)

    def media(self, account, album_id, photo_id, *, thumbnail=False, download=False, playback=False):
        album = self.album(album_id,account,'download' if download else 'read')
        row = self.row(album,photo_id)
        video = is_video(row['mime'])
        audio = row['mime'].startswith('audio/')
        can_download = self.permissions(album,account)['download']
        if not download and not video and not audio and (not can_download or row['mime'] not in BROWSER_IMAGES):thumbnail=True
        if row['state']=='trash' and not self.permissions(album,account)['delete'] and not album.get('deleted_album'):
            raise PhotoError('Фотография не найдена',404)
        source = self.photo_path(album,row)
        if audio and not download:
            if thumbnail:return self.audio_preview(album,row)
            if playback or not can_download:
                from photo_video import request_copy
                cache = checked(album['path']/'.previews',self.root())
                target = request_copy(self,source,cache,row['id'],192 if can_download else 128,audio=True)
                return target,{**row,'mime':'audio/mp4'}
        if video and not download and not thumbnail and (playback or not can_download):
            from photo_video import request_copy
            cache = checked(album['path']/'.previews',self.root())
            target = request_copy(self,source,cache,row['id'],1920 if can_download else self.config()['preview_size'])
            return target,{**row,'mime':'video/mp4'}
        if not thumbnail:
            return source,row
        # Производные файлы создаются атомарно. В сетку не попадают крупные оригиналы.
        stat = source.stat()
        cache = checked(album['path']/'.previews',self.root())
        if not cache.exists():cache.mkdir()
        target = checked(cache/f"{row['id']}-{stat.st_mtime_ns}-{stat.st_size}-{self.config()['preview_size']}.jpg",self.root())
        if not target.exists():
            tmp = checked(cache/(uuid.uuid4().hex+'.part'),self.root())
            try:
                preview(source,tmp,self.config()['preview_size'])
                os.replace(tmp,target)
            finally:
                tmp.unlink(missing_ok=True)
        plain(target,False)
        return target,{**row,'mime':'image/jpeg'}

    def cover(self, account, album_id):
        album = self.album(album_id,account)
        with connect(album['database']) as db:
            rows = db.execute("SELECT id FROM photos WHERE state='active' ORDER BY CASE WHEN kind='cover' THEN 0 ELSE 1 END,added").fetchall()
        for row in rows:
            try:
                info=self.row(album,row['id'])
                # Обложки доступны читателям альбома. Сохраняем анимацию, которую поддерживает браузер.
                if info['kind']=='cover' and info['mime'] in BROWSER_IMAGES:
                    return self.photo_path(album,info),info
                return self.media(account,album_id,row['id'],thumbnail=True)
            except FileNotFoundError:continue
            except PhotoError as error:
                if error.status!=415:raise
        return None

    def upload(self, account, album_id, upload, *, cover=False, modified_at=None, source_photo=None, sort_source=None):
        with self.write(), ExitStack() as source_files:
            album = self.album(album_id,account,'modify' if cover else 'upload')
            if sort_source:self.sort.validate_source(account,sort_source)
            if source_photo is not None:
                if not cover:raise PhotoError('Выберите действие с обложкой')
                row=self.row(album,source_photo)
                if row['kind']!='photo' or row['state']!='active':raise PhotoError('Выберите файл из альбома',409)
                if not row['mime'].startswith('image/'):raise PhotoError('Для обложки выберите изображение',415)
                from werkzeug.datastructures import FileStorage
                source=plain(self.photo_path(album,row),False)
                upload=FileStorage(stream=source_files.enter_context(source.open('rb')),filename=row['name'])
            self.ensure_space()
            self.personal(account,create=True)
            filename = name(upload.filename) if not cover else 'cover'
            original_name = upload.filename or ''
            extension = Path(original_name).suffix.casefold()
            if extension not in EXTENSIONS:raise PhotoError('Расширение файла не поддерживается',415)
            if cover and extension not in IMAGE_EXTENSIONS:raise PhotoError('Для обложки выберите изображение',415)
            config=self.config()
            max_mb=max(config['max_video_upload_mb'] if extension in VIDEO_EXTENSIONS else 0,
                       config['max_audio_upload_mb'] if extension in AUDIO_EXTENSIONS else 0) or config['max_upload_mb']
            if cover:max_mb=config['max_cover_upload_mb']
            incoming = checked(album['path']/'.incoming',self.root())
            incoming.mkdir(exist_ok=True)
            photo_id = uuid.uuid4().hex
            temporary = checked(incoming/(photo_id+'.part'),self.root())
            usage = self.usage(account['user_id'])
            size = 0
            try:
                with temporary.open('xb') as stream:
                    while chunk := upload.stream.read(1024*1024):
                        size += len(chunk)
                        if size > max_mb*1024**2:
                            raise PhotoError(f'Обложка превышает ограничение: {max_mb} МБ' if cover else 'Превышен размер загружаемого файла',413)
                        if usage['limit_bytes'] and usage['used_bytes']+size > usage['limit_bytes']:
                            raise PhotoError('Недостаточно свободного места в PhotoLAN. Корзина также входит в лимит',413)
                        self.ensure_space(len(chunk))
                        stream.write(chunk)
                    stream.flush(); os.fsync(stream.fileno())
                if sort_source:upload.stream.close()
                if modified_at is not None:
                    try:timestamp=float(modified_at)/1000
                    except (TypeError,ValueError):raise PhotoError('Некорректная дата файла')
                    if not math.isfinite(timestamp) or timestamp<0 or timestamp>time.time()+86400:
                        raise PhotoError('Некорректная дата файла')
                    os.utime(temporary,(timestamp,timestamp))
                info = metadata(temporary,original_name,config['preview_size'])
                if info['mime'].startswith('audio/') and size>config['max_audio_upload_mb']*1024**2:
                    raise PhotoError('Превышен размер загружаемого аудиофайла',413)
                if cover:
                    filename = 'icon_oblo4ka'+info['extension']
                elif Path(filename).suffix.casefold() not in EXTENSIONS:
                    raise PhotoError('Расширение файла не поддерживается',415)
                self.stage_audio(album,photo_id,info)
                if sort_source:self.sort.validate_source(account,sort_source)
                with connect(album['database']) as db:
                    existing = [dict(p) for p in db.execute("SELECT * FROM photos WHERE kind='cover' AND state='active'")] if cover else []
                    if not cover:
                        occupied=[row[0] for row in db.execute("SELECT name FROM photos WHERE state!='trash'")]
                        occupied.extend(path.name for path in album['path'].iterdir())
                        filename=unique_name(filename,occupied)
                    db.execute('INSERT INTO photos VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                        (photo_id,filename,account['user_id'],size,info['width'],info['height'],info['mime'],info['taken'],time.time(),temporary.stat().st_mtime_ns,'pending',None,'cover' if cover else 'photo',json.dumps({'replace':[p['id'] for p in existing],**({'sort_source':sort_source} if sort_source else {})})))
                    save_audio(db,photo_id,info)
                self.finish_upload(album,self.row(album,photo_id))
            except BaseException:
                # После фиксации в SQL завершением операции занимается механизм восстановления.
                with connect(album['database']) as db:
                    pending = db.execute('SELECT 1 FROM photos WHERE id=?',(photo_id,)).fetchone()
                if not pending:
                    temporary.unlink(missing_ok=True)
                    self.discard_staged_audio(album,photo_id)
                raise
            return photo_id

    def finish_upload(self, album, row):
        temporary = checked(album['path']/'.incoming'/(row['id']+'.part'),self.root())
        dest = self.live_path(album,row)
        if temporary.exists():
            plain(temporary,False)
            if row['kind']!='cover' and dest.exists():
                raise PhotoError('Конфликт незавершённой загрузки; исходные файлы сохранены',409)
            os.replace(temporary,dest)
        if not dest.is_file():
            raise PhotoError('Незавершённая загрузка недоступна',409)
        plain(dest,False)
        self.publish_audio(album,row)
        payload = json.loads(row['payload'])
        for old_id in payload.get('replace',[]):
            try:old = self.row(album,old_id)
            except PhotoError:continue  # Файл уже был удалён до сбоя.
            if old['name'] != row['name']:
                self.live_path(album,old).unlink(missing_ok=True)
            with connect(album['database']) as db:
                db.execute('DELETE FROM photos WHERE id=?',(old_id,))
            self.clear_previews(album,old_id)
        if payload.get('sort_source'):self.sort.finish_source(payload['sort_source'],row['uploader'])
        with connect(album['database']) as db:
            db.execute("UPDATE photos SET state='active',payload='{}' WHERE id=?",(row['id'],))

    def deletion_policy(self, confirmed=None):
        skip = self.config().get('skip_trash', True)
        if confirmed is not None and confirmed is not skip:
            raise PhotoError('Режим очистки корзины изменился. Подтвердите действие ещё раз', 409)
        return skip

    def purge_plan(self, confirmed=None):
        if self.deletion_policy(confirmed):
            return {}
        from photo_trash import trash_root
        return {'final_trash_root': str(trash_root(self.config()))}

    def change_photo(self, account, album_id, photo_id, action, *, skip_trash=None):
        if action not in ('trash','restore','purge'):
            raise PhotoError('Неизвестное действие')
        with self.write():
            album = self.album(album_id,account,'delete')
            row = self.row(album,photo_id)
            if row['kind']!='photo':raise PhotoError('Обложка изменяется в настройках альбома')
            expected = 'active' if action=='trash' else 'trash'
            if row['state'] != expected:
                raise PhotoError('Состояние фотографии изменилось. Обновите страницу',409)
            if action=='restore' and self.live_path(album,row).exists():
                raise PhotoError('В альбоме уже есть файл с этим именем',409)
            payload = self.purge_plan(skip_trash) if action=='purge' else {}
            with connect(album['database']) as db:
                db.execute('UPDATE photos SET state=?,deleted=?,payload=? WHERE id=?',
                    ({'trash':'trashing','restore':'restoring','purge':'purging'}[action],time.time() if action!='restore' else None,json.dumps(payload),photo_id))
            self.finish_change(album,self.row(album,photo_id))

    def finish_change(self, album, row):
        live, trash = self.live_path(album,row), self.trash_path(album,row)
        if row['state']=='purging':
            final_root = json.loads(row['payload']).get('final_trash_root')
            if final_root:
                from photo_trash import archive
                archive(final_root, album['id'], row['id'], {name(row['name'],album=True): trash},min_free_disk_gb=self.config().get('min_free_disk_gb',20))
            trash.unlink(missing_ok=True)
            with connect(album['database']) as db:
                db.execute('DELETE FROM photos WHERE id=?',(row['id'],))
            self.clear_previews(album,row['id'])
            self.clear_empty_trash(album,trash.parent)
            return
        source,dest = (live,trash) if row['state']=='trashing' else (trash,live)
        if source.exists():
            plain(source,False)
            if dest.exists():
                raise PhotoError('Конфликт восстановления; оба файла сохранены',409)
            checked(dest.parent,self.root()).mkdir(parents=True,exist_ok=True)
            os.replace(source,dest)
        if not dest.exists():
            raise PhotoError('Файл незавершённой операции не найден',409)
        with connect(album['database']) as db:
            db.execute('UPDATE photos SET state=? WHERE id=?',('trash' if row['state']=='trashing' else 'active',row['id']))
        if row['state']=='restoring':self.clear_empty_trash(album,trash.parent)

    def clear_empty_trash(self,album,leaf=None):
        base=checked(album['container']/'Корзина'/album['id'],self.root())
        if not base.exists():return
        plain(base,True)
        candidates=[leaf] if leaf is not None else list(base.iterdir())
        for path in [*candidates,base]:
            if path!=base and (path.parent!=base or not re.fullmatch('[a-f0-9]{24,32}',path.name)):continue
            checked(path,self.root())
            if not path.exists():continue
            if not path.is_dir():continue
            plain(path,True)
            try:path.rmdir()
            except OSError as error:
                if error.errno not in (errno.ENOENT,errno.ENOTEMPTY,errno.EEXIST):raise

    def clear_previews(self, album, photo_id):
        cache = checked(album['path']/'.previews',self.root())
        if cache.is_dir():
            for p in cache.glob(photo_id+'-*'):
                if p.suffix in {'.jpg','.mp4','.m4a'}:
                    checked(p,self.root());plain(p,False)
                    try:p.unlink()
                    except PermissionError:pass  # Клиент Windows может ещё читать этот производный файл.

    def recover(self):
        self.album_trash.recover()
        for album in list(self.albums()):
            if album.get('deleted_album'):continue
            if album['name'] != album['path'].name:
                dest=checked(album['container']/name(album['name'],album=True),self.root())
                if dest.exists():raise PhotoError('Незавершённое переименование альбома: имя занято',409)
                os.rename(album['path'],dest)
                album.update(path=dest,database=dest/'index.sqlite3')
            with connect(album['database']) as db:
                pending = [dict(row) for row in db.execute("SELECT * FROM photos WHERE state NOT IN ('active','trash')")]
                if album['scope']=='all' and album['owner'] not in self.accounts():
                    db.execute("UPDATE album SET owner='admin'")
            for row in pending:
                if row['state']=='pending':self.finish_upload(album,row)
                elif row['state']=='moving_in':self.finish_move(album,row)
                elif row['state'] in ('trashing','restoring','purging'):self.finish_change(album,row)

    def set_access(self, account, album_id, settings):
        settings=shared_settings(settings)
        with self.write():
            album = self.album(album_id,account,'manage')
            if album['scope']!='all':raise PhotoError('Личные альбомы не имеют общего доступа')
            with connect(album['database']) as db:
                db.execute('UPDATE sharing SET upload=?,"delete"=? WHERE id=1',
                           (int(settings['upload']),int(settings['delete'])))

    def access(self, account, album_id):
        album = self.album(album_id,account,'manage')
        if album['scope']!='all':raise PhotoError('Личные альбомы не имеют общего доступа')
        with connect(album['database']) as db:
            row=db.execute('SELECT upload,"delete" FROM sharing WHERE id=1').fetchone()
        return {key:bool(row[key]) for key in ('upload','delete')}

    def favorite(self, account, album_id, photo_id, liked):
        if type(liked) is not bool:raise PhotoError('Некорректная отметка')
        album = self.album(album_id,account)
        self.album_trash.active(album['path'])
        self.row(album,photo_id)
        if liked and foreign_album(album,account):raise PhotoError('Нельзя добавлять в избранное файлы из чужого личного альбома',403)
        def change(data):
            if liked and photo_id not in data['favorites']:data['favorites'].append(photo_id)
            if not liked:data['favorites']=[id for id in data['favorites'] if id!=photo_id]
        return self.personal(account,change)['favorites']

    def maintenance(self, *, scan=True, cleanup=True):
        with self.write():
            albums = [album for album in self.albums() if not album.get('deleted_album')]
            for album in albums:
                self.clear_empty_trash(album)
                incoming=checked(album['path']/'.incoming',self.root())
                if incoming.is_dir():
                    with connect(album['database']) as db:pending_ids={r[0] for r in db.execute("SELECT id FROM photos WHERE state='pending'")}
                    for file in incoming.iterdir():
                        if re.fullmatch(r'[a-f0-9]{32}\.part',file.name) and file.stem not in pending_ids:
                            checked(file,self.root());plain(file,False)
                            if file.stat().st_mtime<time.time()-86400:file.unlink()
                if not cleanup:continue
                with connect(album['database']) as db:
                    rows = [dict(r) for r in db.execute("SELECT * FROM photos WHERE state='trash'")]
                for row in rows:
                    user = self.accounts().get(row['uploader'])
                    if not user:continue
                    prefs = self.personal({**user,'user_id':row['uploader']})['trash']
                    if prefs['auto_cleanup_enabled'] and row['deleted'] and row['deleted'] < time.time()-prefs['retention_days']*86400:
                        with connect(album['database']) as db:
                            db.execute("UPDATE photos SET state='purging',payload=? WHERE id=?",(json.dumps(self.purge_plan()),row['id']))
                        self.finish_change(album,self.row(album,row['id']))
            if cleanup:self.album_trash.cleanup()
        if scan:
            # Ручной и фоновый обходы не должны одновременно декодировать одни и те же файлы.
            with json_file_lock(self.root() / '.photolan-scan'):
                for album in albums:
                    self.scan_album(album)

    def scan_target_active(self, album):
        root = self.root()
        if not album['database'].is_relative_to(root):return False
        database = checked(album['database'], root)
        if not database.is_file() or self.album_trash.info(album['path']):return False
        current = read(database)
        return current is not None and current['id'] == album['id']

    def index_scanned_file(self, album, file, before, info, old):
        # Пока декодер работал, файл могли заменить, переместить или отправить в корзину.
        with self.write(recover=False):
            if not self.scan_target_active(album):return
            try:current = plain(checked(file, self.root()), False).stat()
            except FileNotFoundError:return
            if (current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns, current.st_ctime_ns) != (
                    before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns):
                return
            kind = 'cover' if file.stem.casefold()=='icon_oblo4ka' else 'photo'
            with connect(album['database']) as db:
                if old:
                    row = db.execute("SELECT * FROM photos WHERE id=?", (old['id'],)).fetchone()
                    if not row or dict(row) != old:return
                    current_id = old['id']
                    db.execute('UPDATE photos SET name=?,bytes=?,width=?,height=?,mime=?,taken=?,modified_ns=? WHERE id=?',
                        (file.name,current.st_size,info['width'],info['height'],info['mime'],info['taken'],current.st_mtime_ns,current_id))
                    self.clear_previews(album,current_id)
                else:
                    if db.execute("SELECT 1 FROM photos WHERE name=? COLLATE NOCASE AND state!='trash'", (file.name,)).fetchone():
                        return
                    if kind=='cover' and db.execute("SELECT 1 FROM photos WHERE kind='cover' AND state='active'").fetchone():
                        return
                    current_id=uuid.uuid4().hex
                    db.execute('INSERT INTO photos VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                        (current_id,file.name,album['owner'],current.st_size,info['width'],info['height'],info['mime'],info['taken'],time.time(),current.st_mtime_ns,'active',None,kind,'{}'))
                self.stage_audio(album,current_id,info)
                save_audio(db,current_id,info)
            self.publish_audio(album,self.row(album,current_id))

    def scan_album(self, album):
        with self.write(recover=False):
            if not self.scan_target_active(album):return
            root = self.root()
            with connect(album['database']) as db:
                rows = {r['name'].casefold():dict(r) for r in db.execute("SELECT * FROM photos WHERE state='active'")}
            files = list(album['path'].iterdir())
            preview_size = self.config()['preview_size']
        seen = set()
        for file in files:
            if file.name.startswith('.') or file.suffix.casefold() not in EXTENSIONS or not file.is_file():continue
            try:stat = plain(checked(file,root),False).stat()
            except FileNotFoundError:continue
            key=file.name.casefold(); seen.add(key); old=rows.get(key)
            if old and old['modified_ns']==stat.st_mtime_ns and old['bytes']==stat.st_size:continue
            try:
                info = metadata(file,preview_size=preview_size)
            except PhotoError as error:
                log_event('photolan','PHOTO_INDEX_FILE_REJECTED',file.name+': '+str(error),'LOCAL')
                continue
            self.index_scanned_file(album,file,stat,info,old)
        missing = [row for key,row in rows.items() if key not in seen]
        if not missing:return
        with self.write(recover=False):
            if not self.scan_target_active(album):return
            with connect(album['database']) as db:
                for row in missing:
                    if checked(album['path']/row['name'],self.root()).exists():continue
                    removed = db.execute("DELETE FROM photos WHERE id=? AND name=? AND state='active'",(row['id'],row['name']))
                    if removed.rowcount:self.clear_previews(album,row['id'])

    def rename_album(self, account, album_id, label):
        label=name(label,album=True)
        if account.get('is_admin') is True and label.casefold()=='sort':raise PhotoError('Создайте новый sort как папку сортировки')
        with self.write():
            album=self.album(album_id,account,'manage')
            dest=checked(album['container']/label,self.root())
            if label==album['path'].name:return
            if any(p.name.casefold()==label.casefold() for p in album['container'].iterdir()):
                raise PhotoError('Альбом с таким названием уже существует',409)
            # Целевое имя записывается на диск до переноса каталога.
            with connect(album['database']) as db:db.execute('UPDATE album SET name=?',(label,))
            os.rename(album['path'],dest)

    def move(self, account, album_id, photo_id, target_id):
        with self.write():
            source=self.album(album_id,account,'delete')
            self.album(album_id,account,'download')
            target=self.album(target_id,account,'upload')
            if source['id']==target['id']:return
            row=self.row(source,photo_id)
            if row['state']!='active' or row['kind']!='photo':raise PhotoError('Сначала восстановите фотографию из корзины',409)
            if self.live_path(target,row).exists():raise PhotoError('В выбранном альбоме уже есть файл с таким именем',409)
            payload={'source_owner':source['container'].name,'source_folder':source['path'].name,'source_id':source['id']}
            with connect(target['database']) as db:
                if db.execute("SELECT 1 FROM photos WHERE name=? COLLATE NOCASE AND state!='trash'",(row['name'],)).fetchone():
                    raise PhotoError('В выбранном альбоме уже есть файл с таким именем',409)
                db.execute('INSERT INTO photos VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    tuple(row[k] for k in ('id','name','uploader','bytes','width','height','mime','taken','added','modified_ns'))+
                    ('moving_in',None,'photo',json.dumps(payload)))
                with connect(source['database']) as source_db:
                    audio=source_db.execute('SELECT data,cover_key FROM audio_metadata WHERE photo_id=?',(photo_id,)).fetchone()
                if audio:db.execute('INSERT INTO audio_metadata VALUES(?,?,?)',(photo_id,audio['data'],audio['cover_key']))
            self.finish_move(target,self.row(target,photo_id))

    def finish_move(self, target, row):
        payload=json.loads(row['payload'])
        parent=container(self.root(),payload['source_owner'])
        if parent is None:raise PhotoError('Исходный альбом перемещения недоступен',409)
        folder=checked(parent/name(payload['source_folder'],album=True),self.root())
        database=checked(folder/'index.sqlite3',self.root())
        source=read(database)
        if not source or source['id']!=payload['source_id']:raise PhotoError('Исходный альбом перемещения изменился',409)
        source.update(path=folder,database=database,container=parent)
        original=self.live_path(source,row);dest=self.live_path(target,row)
        if original.exists():
            plain(original,False)
            if dest.exists():raise PhotoError('Конфликт перемещения; оба файла сохранены',409)
            os.replace(original,dest)
        plain(dest,False)
        self.move_audio(source,target,row)
        with connect(database) as db:db.execute('DELETE FROM photos WHERE id=?',(row['id'],))
        with connect(target['database']) as db:db.execute("UPDATE photos SET state='active',payload='{}' WHERE id=?",(row['id'],))
        self.clear_previews(source,row['id'])
