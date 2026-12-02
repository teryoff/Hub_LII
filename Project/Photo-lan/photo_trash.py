"""Проверенные финальные архивы после очистки внутренней корзины PhotoLAN."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
from uuid import uuid4

from photo_paths import PhotoError, checked, plain, storage_root
from photo_storage import primary_folder
from photo_disk import ensure_free
from service_folders import ensure_fallback
from common_config import read_json_resource


def verify_complete(root,album,file_id):
    """Повторно проверяем опубликованный архив после частичной очистки исходных файлов."""
    if not all(isinstance(v,str) and re.fullmatch('[a-f0-9]{32}',v) for v in (album,file_id)):raise PhotoError('Некорректный архив корзины',409)
    root=storage_root(str(root));destination=checked(root/('photolan-'+album+'-'+file_id),root)
    marker=plain(checked(destination/'.photolan-archive',root),False)
    if marker.read_text(encoding='utf8')!='PhotoLAN-final:1:'+album+':'+file_id:raise PhotoError('Архив корзины изменился. Очистка остановлена',409)
    complete=read_json_resource(plain(checked(destination/'.complete.json',root),False))
    if not isinstance(complete,dict) or not complete:raise PhotoError('Архив корзины не завершён',409)
    for relative,expected in complete.items():
        path=PurePosixPath(relative)
        if path.is_absolute() or path.as_posix()!=relative or '\\' in relative or any(part in ('.','..') for part in path.parts):raise PhotoError('Повреждён путь архива корзины',409)
        if digest(checked(destination.joinpath(*path.parts),root))!=expected:raise PhotoError('Проверка архива корзины не прошла. Очистка остановлена',409)
    return destination


def trash_root(config):
    try:
        path = primary_folder(config.get('trash_folder', ''))
        if path is None:path=ensure_fallback('photolan',writable=True,trash=True)
        for parent in reversed((path, *path.parents)):
            plain(parent, True)
        return path
    except OSError as error:
        raise PhotoError('Папка внешней корзины недоступна. Файлы сохранены', 503) from error


def digest(path):
    with plain(path, False).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def atomic(path, data):
    temporary = path.with_name('.' + uuid4().hex + '.part')
    try:
        with temporary.open('xb') as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)
        if os.name != 'nt':
            fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try: os.fsync(fd)
            finally: os.close(fd)
    finally:
        temporary.unlink(missing_ok=True)


def sync_directories(destination, root):
    if os.name == 'nt':
        return
    directories = [destination]
    for current, children, _ in os.walk(destination, followlinks=False):
        for child in children:
            directories.append(checked(Path(current) / child, root))
    for path in [*reversed(directories), root, *root.parents]:
        plain(path, True)
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try: os.fsync(fd)
        finally: os.close(fd)


def archive(root, album, file_id, sources, *, data=None, directories=(), min_free_disk_gb=20):
    """Копируем или создаём жёсткие ссылки, затем проверяем и публикуем. Оригиналы здесь не удаляются.

    sources сопоставляет относительные имена назначения исходным путям. data содержит только
    публичные заголовки или уже зашифрованные метаданные. Паролей и открытого SQL там нет.
    Постоянная папка сервиса делает повтор после сбоя безопасным.
    """
    if not all(isinstance(v, str) and re.fullmatch('[a-f0-9]{32}', v) for v in (album, file_id)):
        raise PhotoError('Некорректный идентификатор корзины')
    root = storage_root(str(root))
    capacity={'min_free_disk_gb':min_free_disk_gb}
    destination = checked(root / ('photolan-' + album + '-' + file_id), root)
    if not destination.exists():ensure_free(root,capacity,65536)
    destination.mkdir(exist_ok=True)
    marker = checked(destination / '.photolan-archive', root)
    expected = 'PhotoLAN-final:1:' + album + ':' + file_id
    if marker.exists():
        if plain(marker, False).read_text(encoding='utf8') != expected:
            raise PhotoError('Конфликт внешней корзины. Оригиналы сохранены', 409)
    else:
        if any(destination.iterdir()):
            raise PhotoError('Папка внешней корзины уже занята. Оригиналы сохранены', 409)
        with marker.open('x', encoding='utf8') as stream:
            stream.write(expected); stream.flush(); os.fsync(stream.fileno())

    def target(name):
        relative = PurePosixPath(name)
        if relative.is_absolute() or relative.as_posix() != name or '\\' in name or any(p in ('.', '..') for p in relative.parts):
            raise PhotoError('Недопустимый путь архива корзины')
        return checked(destination.joinpath(*relative.parts), root)

    data = data or {}
    complete = checked(destination / '.complete.json', root)
    if complete.exists():
        manifest = json.loads(plain(complete, False).read_text(encoding='utf8'))
        if set(manifest) != set(sources) | set(data):
            raise PhotoError('Конфликт состава архива корзины', 409)
        for name, value in manifest.items():
            if digest(target(name)) != value or name in sources and Path(sources[name]).exists() and digest(sources[name]) != value:
                raise PhotoError('Проверка архива корзины не прошла. Оригиналы сохранены', 409)
        return destination
    manifest = {}
    ensure_free(root,capacity,65536)
    for name in directories:
        target(name).mkdir(parents=True, exist_ok=True)
    for name, source in sources.items():
        source = Path(source); plain(source, False)
        for parent in source.parents: plain(parent, True)
        dest = target(name)
        if source == dest or destination in source.parents:
            raise PhotoError('Нельзя архивировать корзину в саму себя', 409)
        dest.parent.mkdir(parents=True, exist_ok=True); checked(dest.parent, root)
        before = source.stat(); checksum = digest(source)
        if dest.exists():
            if digest(dest) != checksum:
                raise PhotoError('Конфликт копии в корзине. Оригинал сохранён', 409)
        else:
            temporary = dest.with_name('.' + uuid4().hex + '.part')
            try:
                try: os.link(source, temporary)
                except OSError:
                    ensure_free(root,capacity,before.st_size)
                    with source.open('rb') as original, temporary.open('xb') as output:
                        class ReservedOutput:
                            def write(self,content):
                                ensure_free(root,capacity,len(content))
                                return output.write(content)
                        shutil.copyfileobj(original, ReservedOutput(), 1024 * 1024)
                        output.flush(); os.fsync(output.fileno())
                    shutil.copystat(source, temporary)
                if digest(temporary) != checksum:
                    raise PhotoError('Не удалось проверить копию в корзине. Оригинал сохранён', 409)
                os.replace(temporary, dest)
            finally: temporary.unlink(missing_ok=True)
        after = source.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or digest(source) != checksum:
            raise PhotoError('Файл изменился во время переноса. Оригинал сохранён', 409)
        manifest[name] = checksum
    for name, content in data.items():
        dest = target(name); dest.parent.mkdir(parents=True, exist_ok=True); checked(dest.parent, root)
        ensure_free(root,capacity,len(content))
        atomic(dest, content); manifest[name] = digest(dest)
    sync_directories(destination, root)
    ensure_free(root,capacity,65536)
    atomic(complete, json.dumps(manifest, ensure_ascii=False, sort_keys=True).encode('utf8'))
    return destination
