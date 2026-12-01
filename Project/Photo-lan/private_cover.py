"""Album covers are intentionally open; file previews and the catalog stay encrypted."""
import json
from contextlib import closing
import os
from pathlib import Path
import re
from uuid import uuid4

from photo_formats import IMAGE_EXTENSIONS, BROWSER_IMAGES
from photo_images import metadata, preview
from photo_paths import checked, plain, name, PhotoError
from photo_trash import atomic

MARKER='.public-cover.json'
PLACEHOLDER='<svg xmlns="http://www.w3.org/2000/svg" width="360" height="280" viewBox="0 0 360 280"><rect width="360" height="280" fill="#282828"/><g stroke="#888" stroke-width="5" fill="none"><rect x="140" y="100" width="80" height="70" rx="8"/><path d="m140 155 25-25 25 25 15-15 15 15"/><circle cx="165" cy="118" r="5"/></g></svg>'


def _info(vault,folder):
    marker=checked(folder/MARKER,vault.store.root())
    if not marker.exists():return None
    plain(marker,False)
    if marker.stat().st_size>4096:raise PhotoError('Повреждены настройки обложки',422)
    data=json.loads(marker.read_text(encoding='utf8'))
    if not isinstance(data,dict) or not re.fullmatch(r'\.cover-[a-f0-9]{32}',data.get('generation','')):
        raise PhotoError('Повреждены настройки обложки',422)
    directory=checked(folder/data['generation'],vault.store.root());plain(directory,True)
    filename=data.get('file','')
    if not filename.startswith('icon_oblo4ka.') or Path(filename).name!=filename or Path(filename).suffix not in IMAGE_EXTENSIONS:
        raise PhotoError('Повреждены настройки обложки',422)
    display=data.get('display')
    if display not in (filename,'display.jpg') or data.get('mime') not in BROWSER_IMAGES:
        raise PhotoError('Повреждены настройки обложки',422)
    path=checked(directory/display,vault.store.root());plain(path,False)
    return {'path':path,'mime':data['mime'],'version':data['generation'][7:]}


def info(vault,folder):
    try:return _info(vault,folder)
    except (OSError,PhotoError,ValueError,TypeError,AttributeError):return None


def url(vault,folder,album):
    cover=info(vault,folder)
    return f'/api/private/{album}/cover'+('?v='+cover['version'] if cover else '')


def discard(vault,folder,directory):
    if directory.parent!=folder or not re.fullmatch(r'\.cover-[a-f0-9]{32}',directory.name):
        raise PhotoError('Недопустимая папка обложки',409)
    checked(directory,vault.store.root())
    for child in directory.iterdir():
        checked(child,vault.store.root());plain(child,False)
        if child.name!='display.jpg' and not re.fullmatch(r'icon_oblo4ka\.[a-z0-9]+',child.name):
            raise PhotoError('Посторонний файл в папке обложки',409)
    for child in directory.iterdir():child.unlink()
    directory.rmdir()


def publish(vault,account,folder,filename,chunks):
    filename=name(filename,album=True);extension=Path(filename).suffix.casefold()
    if extension not in IMAGE_EXTENSIONS:raise PhotoError('Для обложки выберите изображение',415)
    config=vault.store.config();maximum=config['max_cover_upload_mb']*1024**2
    vault.store.ensure_space()
    usage=vault.store.usage(account['user_id'])
    def quota(additional):
        if usage['limit_bytes'] and usage['used_bytes']+additional>usage['limit_bytes']:
            raise PhotoError('Недостаточно места. Корзина также входит в квоту',413)
    directory=checked(folder/('.cover-'+uuid4().hex),vault.store.root());directory.mkdir()
    path=checked(directory/('icon_oblo4ka'+extension),vault.store.root());size=0;published=False
    try:
        with path.open('xb') as stream:
            for chunk in chunks:
                size+=len(chunk)
                if size>maximum:raise PhotoError(f'Обложка превышает ограничение: {config["max_cover_upload_mb"]} МБ',413)
                vault.store.ensure_space(len(chunk));quota(size);stream.write(chunk)
            stream.flush();os.fsync(stream.fileno())
        if not size:raise PhotoError('Пустой файл обложки',415)
        details=metadata(path,filename,config['preview_size'])
        if not details['mime'].startswith('image/'):raise PhotoError('Для обложки выберите изображение',415)
        display=path;mime=details['mime']
        if mime not in BROWSER_IMAGES:
            vault.store.ensure_space(4*1024**2);display=checked(directory/'display.jpg',vault.store.root())
            preview(path,display,config['preview_size']);quota(size+display.stat().st_size)
            with display.open('rb') as stream:os.fsync(stream.fileno())
            mime='image/jpeg'
        document=json.dumps({'generation':directory.name,'file':path.name,'display':display.name,'mime':mime},ensure_ascii=False).encode('utf8')
        vault.store.ensure_space(len(document));quota(size+(display.stat().st_size if display!=path else 0)+len(document))
        if os.name!='nt':
            fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(fd)
            finally:os.close(fd)
        atomic(checked(folder/MARKER,vault.store.root()),document);published=True
    finally:
        if not published and directory.exists():discard(vault,folder,directory)
    for previous in folder.iterdir():
        if previous!=directory and re.fullmatch(r'\.cover-[a-f0-9]{32}',previous.name):
            try:discard(vault,folder,previous)
            except PermissionError:pass  # A browser may still be reading the old public cover.


def upload(vault,account,session,album,file):
    folder=vault.folder(account,album);token=vault.token(account,session,album)
    vault.store.album_trash.active(folder)
    with vault.grants.use(token) as secret,vault.store.write():
        def chunks():
            while chunk:=file.stream.read(1024*1024):
                if not vault.grants.touch(token):raise PhotoError('Альбом заблокирован',423)
                yield chunk
        publish(vault,account,folder,file.filename or '',chunks())
        # Clear a legacy encrypted cover only after the new open cover is durable.
        with vault.database(folder,album,secret) as db:
            if db.execute('SELECT cover FROM album').fetchone()[0]:
                db.execute('UPDATE album SET cover=NULL');db.commit();vault.save(folder,album,secret,db)
            vault.collect_objects(folder,db)


def from_file(vault,account,session,album,file_id):
    from private_crypto import wipe
    with vault.store.write():
        token,folder,desc,row=vault.media(account,session,album,file_id)
        vault.store.album_trash.active(folder)
        if row.get('state')!='active':raise PhotoError('Выберите файл из альбома',409)
        if row.get('media_type')!='image':raise PhotoError('Для обложки выберите изображение',415)
        if desc['size']>vault.store.config()['max_cover_upload_mb']*1024**2:raise PhotoError('Превышен размер обложки',413)
        with vault.grants.use(token) as secret:
            def chunks():
                for index in range(desc['chunks']):
                    if not vault.grants.touch(token):raise PhotoError('Альбом заблокирован',423)
                    buffer=vault.read_part(secret,album,folder,desc,index)
                    try:yield buffer
                    finally:wipe(buffer)
            with closing(chunks()) as source_chunks:
                publish(vault,account,folder,row['name'],source_chunks)
            with vault.database(folder,album,secret) as db:
                if db.execute('SELECT cover FROM album').fetchone()[0]:
                    db.execute('UPDATE album SET cover=NULL');db.commit();vault.save(folder,album,secret,db)
                vault.collect_objects(folder,db)
