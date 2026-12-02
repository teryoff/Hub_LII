"""Копирование локальных файлов с ограничениями только в новые слоты. Удаление, точки повторной обработки и общие диски исключены."""
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import psutil
from common_config import CONFIG_DIR
from .models import HomeError

MAX_TREE=4*1024**3
def failure(message):raise HomeError(message,'UPDATE_INVALID',409)

def local(path):
    path=Path(path)
    if not path.is_absolute() or str(path).startswith(('\\\\','//')):failure('Нужен абсолютный локальный путь обновлений')
    if os.name=='nt':
        for partition in psutil.disk_partitions(all=True):
            if Path(partition.mountpoint).drive.lower()==path.drive.lower() and 'remote' in partition.opts:failure('Сетевые диски не поддерживаются')
    for entry in [*reversed(path.parents),path]:
        if entry.exists() or entry.is_symlink():
            info=entry.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info,'st_file_attributes',0)&0x400:failure('Ссылки и reparse points запрещены')
    return path.resolve()

def root_path(value):
    root=local(value)
    project=Path(__file__).resolve().parents[3]
    if not root.is_dir() or project.is_relative_to(root) or CONFIG_DIR.resolve().is_relative_to(root) or root.is_relative_to(CONFIG_DIR.resolve()):
        failure('Нужна отдельная существующая папка компонентов вне Config')
    return root

def slot(root,name):
    if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}',name):failure('Некорректный слот компонентов')
    return child(root,'slots/'+name)

def child(root,name):
    if not isinstance(name,str) or '\\' in name or ':' in name:failure('Некорректный путь пакета')
    pure=PurePosixPath(name)
    if pure.is_absolute() or not pure.parts or any(part in {'','..','.'} or part.endswith(('.', ' ')) for part in name.split('/')):failure('Небезопасный путь пакета')
    if any(part.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*[f'COM{i}' for i in range(1,10)],*[f'LPT{i}' for i in range(1,10)]} for part in pure.parts):failure('Зарезервированное имя файла')
    result=local(root.joinpath(*pure.parts))
    if not result.is_relative_to(root.resolve()):failure('Путь выходит за папку обновлений')
    return result

def tree(path):
    local(path)
    if not path.is_dir():failure('Нет каталога данных компонентов')
    result=[];total=0
    for directory,dirs,files in os.walk(path,followlinks=False):
        for name in dirs+files:
            entry=local(Path(directory)/name);info=entry.stat()
            if name in files:
                if not stat.S_ISREG(info.st_mode) or info.st_nlink>1:failure('Специальные файлы и hard links запрещены')
                total+=info.st_size;result.append((entry,entry.relative_to(path),info.st_size))
                if total>MAX_TREE or len(result)>100000:failure('Слишком большой каталог компонентов')
    return result,total

def space(root,size):
    if shutil.disk_usage(root).free<size+64*1024**2:failure('Недостаточно места для обновления и отката')

def sha(path):
    digest=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):digest.update(block)
    return digest.hexdigest()

def copy_tree(source,destination,cancel=lambda:False):
    rows,total=tree(source);space(destination.parent if destination.parent.exists() else source,total)
    local(destination)
    if destination.exists():failure('Каталог назначения уже существует')
    destination.mkdir(parents=True)
    # Пустые папки данных тоже нужны для запуска компонентов.
    for directory,dirs,_ in os.walk(source):
        if cancel():failure('Операция остановлена')
        for name in dirs:(destination/(Path(directory)/name).relative_to(source)).mkdir(parents=True,exist_ok=True)
    for path,relative,size in rows:
        if cancel():failure('Операция остановлена')
        local(path);target=child(destination,relative.as_posix());target.parent.mkdir(parents=True,exist_ok=True)
        with path.open('rb') as src,target.open('xb') as dst:
            remaining=size
            while remaining:
                if cancel():failure('Операция остановлена')
                block=src.read(min(1024*1024,remaining))
                if not block:failure('Данные изменились во время снимка')
                dst.write(block);remaining-=len(block)
            if src.read(1):failure('Данные изменились во время снимка')
            dst.flush();os.fsync(dst.fileno())
        if sha(path)!=sha(target):failure('Контрольная сумма копии не совпала')
        shutil.copymode(path,target)

def no_running_slots(root):
    # Процесс, найденный по пути, не завершаем. Неизвестные оставшиеся процессы блокируют запуск и восстановление.
    prefix=root/'slots'
    for process in psutil.process_iter(['pid','cwd','exe']):
        if process.pid==os.getpid():continue
        for value in (process.info.get('cwd'),process.info.get('exe')):
            if value:
                try:inside=Path(value).is_relative_to(prefix)
                except (OSError,ValueError):inside=False
                if inside:failure('Остался процесс из папки компонентов; автоматический запуск заблокирован')
