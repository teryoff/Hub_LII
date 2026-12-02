"""Проверка и распаковка комплектов компонентов HomeLAN."""
from copy import deepcopy
from functools import lru_cache
import json
import os
import platform
import re
import stat
import sys
import zipfile
from common_config import load_json
from config_defaults import HOMELAN_PROCESS_DEFAULT
from .update_files import child, failure, root_path, sha, slot, space, tree
from .models import HomeError

MAX_ARCHIVE=512*1024**2
MAX_PACKAGE=2*1024**3
MAX_MANIFEST=4*1024**2


@lru_cache(maxsize=8)
def _release_from_manifest(path, _signature):
    with path.open('r', encoding='utf-8') as stream:
        data = json.loads(stream.read(MAX_MANIFEST + 1))
    release = data.get('id', '') if isinstance(data, dict) and data.get('schema') == 1 else ''
    if isinstance(release, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}', release):
        return release
    return ''


def installed_release(policy):
    if not policy['root'] or not policy['active_slot']:
        return ''
    try:
        root = root_path(policy['root'])
        active = slot(root, policy['active_slot'])
        path = child(active, 'package/manifest.json')
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or not 1 <= info.st_size <= MAX_MANIFEST:
            return ''
        signature = (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size)
        return _release_from_manifest(path, signature)
    except (HomeError, OSError, ValueError, RecursionError):
        return ''


def unpack(archive,destination,cancel=lambda:False):
    if archive.stat().st_size>MAX_ARCHIVE:failure('Пакет слишком большой')
    if destination.exists():failure('Папка пакета уже существует')
    with zipfile.ZipFile(archive) as zipped:
        entries=zipped.infolist();total=sum(info.file_size for info in entries)
        if len(entries)>50000 or total>MAX_PACKAGE:failure('Пакет превышает лимиты распаковки')
        space(archive.parent,total);seen=set()
        for info in entries:
            name=info.filename.rstrip('/');child(destination,name);mode=info.external_attr>>16
            if stat.S_ISLNK(mode) or stat.S_IFMT(mode) not in {0,stat.S_IFREG,stat.S_IFDIR} or info.flag_bits&1:failure('Ссылки, специальные и шифрованные ZIP entries запрещены')
            if name.casefold() in seen:failure('Повтор имён файлов в пакете')
            seen.add(name.casefold())
        destination.mkdir(parents=True)
        for info in entries:
            if cancel():failure('Распаковка остановлена')
            target=child(destination,info.filename.rstrip('/'))
            if info.is_dir():target.mkdir(parents=True,exist_ok=True);continue
            target.parent.mkdir(parents=True,exist_ok=True)
            with zipped.open(info) as source,target.open('xb') as output:
                remaining=info.file_size
                while remaining:
                    if cancel():failure('Распаковка остановлена')
                    block=source.read(min(1024*1024,remaining))
                    if not block:failure('Неполный ZIP entry')
                    output.write(block);remaining-=len(block)
                output.flush();os.fsync(output.fileno())
            os.chmod(target,0o755 if (info.external_attr>>16)&0o111 else 0o644)

def manifest(package):
    path=child(package,'manifest.json')
    if not path.is_file() or not 1<=path.stat().st_size<=MAX_MANIFEST:failure('Нет манифеста пакета')
    data=load_json(path)
    if not isinstance(data,dict) or data.get('schema')!=1 or data.get('stable') is not True or data.get('platform')!=sys.platform:
        failure('Неподдерживаемая схема, платформа или нестабильный пакет')
    if data.get('architecture') and data['architecture'] != {'amd64':'x86_64','arm64':'aarch64'}.get(platform.machine().lower(),platform.machine().lower()):
        failure('Пакет собран для другой архитектуры процессора')
    if not isinstance(data.get('id'),str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}',data['id']):failure('Некорректная версия пакета')
    if not isinstance(data.get('compatible_from'),list) or len(data['compatible_from'])>32 or any(not isinstance(v,str) for v in data['compatible_from']):failure('Нет списка совместимости пакета')
    if not isinstance(data.get('components'),dict) or set(data['components'])!={'broker','zigbee'}:failure('Пакет должен содержать Mosquitto и Zigbee2MQTT вместе')
    files=data.get('files')
    if not isinstance(files,dict) or not files or len(files)>50000:failure('Нет перечня контрольных сумм')
    actual={relative.as_posix() for _,relative,_ in tree(package)[0]}-{'manifest.json','manifest.json.lock'}
    if set(files)!=actual:failure('Состав файлов не совпадает с манифестом')
    for name,digest in files.items():
        path=child(package,name)
        if not isinstance(digest,str) or not re.fullmatch(r'[0-9a-f]{64}',digest) or sha(path)!=digest:failure('Повреждены файлы пакета')
    for item in data['components'].values():
        if not isinstance(item,dict) or set(item)!={'executable','arguments'} or not isinstance(item['arguments'],list) or len(item['arguments'])>32:failure('Некорректная команда компонента')
        exe=child(package,item['executable'])
        if not exe.is_file() or exe.suffix.lower() in {'.bat','.cmd','.ps1','.sh','.py','.js'}:failure('Требуется native executable внутри пакета')
        if any(not isinstance(arg,str) or len(arg)>2048 or any(c in arg for c in '\0\r\n') for arg in item['arguments']):failure('Некорректные аргументы компонента')
    return data

def processes(directory,data=None):
    package=child(directory,'package');data=data or manifest(package);result={}
    for name,item in data['components'].items():
        replace=lambda value:value.replace('{package}',str(package)).replace('{data}',str(directory/'data'))
        result[name]=dict(deepcopy(HOMELAN_PROCESS_DEFAULT),mode='managed',cwd=str(directory),environment={},
            executable=str(child(package,item['executable'])),arguments=[replace(arg) for arg in item['arguments']])
        if name=='zigbee':result[name]['environment']={'ZIGBEE2MQTT_DATA':str(directory/'data'/'zigbee')}
    return result
