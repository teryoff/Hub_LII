"""Метаданные аудио в SQLite и восстанавливаемый кеш обложек с относительными путями."""
import json
import os
import hashlib
import re
from pathlib import Path
from photo_database import connect
from photo_paths import checked, plain, PhotoError


def cover_key(photo_id,info):
    return photo_id+'-audio-'+hashlib.sha256(info['cover_bytes']).hexdigest()+'.jpg'


def save_audio(db,photo_id,info):
    data=info.get('audio')
    if data is not None:
        db.execute('INSERT OR REPLACE INTO audio_metadata VALUES(?,?,?)',
                   (photo_id,json.dumps(data,ensure_ascii=False),cover_key(photo_id,info)))
    else:
        db.execute('DELETE FROM audio_metadata WHERE photo_id=?',(photo_id,))


class AudioStore:
    def audio_data(self,album,photo_id):
        with connect(album['database']) as db:
            row=db.execute('SELECT data,cover_key FROM audio_metadata WHERE photo_id=?',(photo_id,)).fetchone()
        return (json.loads(row['data']),row['cover_key']) if row else (None,None)

    def stage_audio(self,album,photo_id,info):
        if 'cover_bytes' not in info:return
        path=checked(album['path']/'.incoming'/(cover_key(photo_id,info)+'.part'),self.root())
        path.parent.mkdir(exist_ok=True)
        with path.open('wb') as stream:
            stream.write(info['cover_bytes']);stream.flush();os.fsync(stream.fileno())

    def audio_target(self,album,photo_id):
        _,key=self.audio_data(album,photo_id)
        if not isinstance(key,str) or not re.fullmatch(re.escape(photo_id)+r'-audio-[a-f0-9]{64}\.jpg',key):
            raise PhotoError('Метаданные аудиофайла недоступны. Выполните рескан',409)
        return checked(album['path']/'.previews'/key,self.root())

    def discard_staged_audio(self,album,photo_id):
        for path in (album['path']/'.incoming').glob(photo_id+'-audio-*.jpg.part'):
            checked(path,self.root());plain(path,False);path.unlink(missing_ok=True)

    def publish_audio(self,album,row):
        if not row['mime'].startswith('audio/'):return
        target=self.audio_target(album,row['id'])
        temporary=checked(album['path']/'.incoming'/(target.name+'.part'),self.root())
        if not target.exists() and not temporary.exists():
            # Пересоздаём только потерянный производный кеш. Чтение каталога ничего не генерирует.
            from photo_audio import inspect
            source=self.trash_path(album,row) if row['state']=='trash' else self.live_path(album,row)
            info=inspect(plain(source,False),source.suffix.casefold(),self.config()['preview_size'])
            self.stage_audio(album,row['id'],info)
            with connect(album['database']) as db:save_audio(db,row['id'],info)
            return self.publish_audio(album,row)
        if temporary.exists():
            plain(temporary,False);target.parent.mkdir(exist_ok=True)
            os.replace(temporary,target)

    def audio_preview(self,album,row):
        info,_=self.audio_data(album,row['id'])
        if info and info.get('has_cover') is False:
            return Path(__file__).parent/'static/icons/icon/audio-placeholder.png',{**row,'mime':'image/png'}
        target=self.audio_target(album,row['id'])
        if not target.exists():
            with self.write():self.publish_audio(album,row)
            target=self.audio_target(album,row['id'])
        plain(target,False)
        return target,{**row,'mime':'image/jpeg'}

    def move_audio(self,source,target,row):
        if not row['mime'].startswith('audio/'):return
        dest=self.audio_target(target,row['id'])
        original=checked(source['path']/'.previews'/dest.name,self.root())
        if original.exists():
            plain(original,False);dest.parent.mkdir(exist_ok=True)
            os.replace(original,dest)
        if not dest.exists():self.publish_audio(target,row)
