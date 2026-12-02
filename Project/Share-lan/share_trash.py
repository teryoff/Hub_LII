"""При удалении переносим файлы ShareLAN в настроенную корзину и проверяем их перед удалением исходников."""
import hashlib
import errno
import os
from pathlib import Path
import shutil
import stat
from threading import Lock
import sys

from service_folders import resolve_folder

TRASH_LOCK = Lock()


class TrashError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def check_plain_path(path):
    for part in (path, *path.parents):
        info = part.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise TrashError("Перенос ссылок и папок через ссылки в корзину запрещён", 400)


def inventory(source):
    check_plain_path(source)
    paths = [source]
    if source.is_dir():
        for current, directories, files in os.walk(source, followlinks=False):
            for name in directories + files:
                path = Path(current) / name
                check_plain_path(path)
                paths.append(path)
    return {path.relative_to(source): (path.is_dir(), path.stat().st_size, path.stat().st_mtime_ns)
            for path in paths}


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").digest()


def same_volume(source, destination):
    return source.stat().st_dev == destination.stat().st_dev


def rename_without_replace(source, target):
    """Быстрый перенос в пределах тома без неявной перезаписи POSIX rename."""
    if os.name == 'nt':
        source.rename(target)
        return True
    if sys.platform != 'linux':
        return False
    import ctypes
    library = ctypes.CDLL(None, use_errno=True)
    rename = getattr(library, 'renameat2', None)
    if rename is None:
        return False
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    # AT_FDCWD и RENAME_NOREPLACE. Абсолютные пути не зависят от рабочей папки.
    if rename(-100, os.fsencode(source), -100, os.fsencode(target), 1) == 0:
        return True
    code = ctypes.get_errno()
    if code in {errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP, errno.EXDEV}:
        return False
    raise OSError(code, os.strerror(code), str(target))


def trash_target(destination, source, number):
    if not number:
        return destination / source.name
    suffix = '' if source.is_dir() else source.suffix
    stem = source.name[:-len(suffix)] if suffix else source.name
    return destination / f'{stem} ({number}){suffix}'


def copy_without_replace(source, target):
    if source.is_dir():
        shutil.copytree(source, target)
    else:
        # Создание без перезаписи защищает от другого процесса, который выбрал то же имя
        # между проверкой папки и началом копирования.
        with target.open('xb') as output, source.open('rb') as original:
            shutil.copyfileobj(original, output)
            output.flush()
            os.fsync(output.fileno())
        shutil.copystat(source, target)


def move_to_trash(source, configured_path):
    with TRASH_LOCK:
        try:
            destination = resolve_folder('sharelan', configured_path, writable=True, trash=True)
            source = Path(source)
            # Сначала создаём настроенную папку. Запасную берём, только если настроенная недоступна.
            check_plain_path(destination)
            if not destination.is_dir():
                raise TrashError("Папка корзины недоступна. Файлы оставлены на месте.", 409)
            check_plain_path(source)
            source, destination = source.resolve(), destination.resolve()
            if source == destination or source in destination.parents or destination in source.parents:
                raise TrashError("Нельзя перемещать корзину или её содержимое в саму себя", 409)
            entries = inventory(source)
            # Учитываем занимаемое файлами место и запас на каждый файл и каталог.
            required = sum(size for is_dir, size, _ in entries.values() if not is_dir) + 65536 * len(entries)
            if shutil.disk_usage(destination).free < required:
                raise TrashError("В корзине недостаточно места. Файлы оставлены на месте.", 507)
            can_rename = same_volume(source, destination)
            number = 0
            while True:
                target = trash_target(destination, source, number)
                number += 1
                if target.exists() or target.is_symlink():
                    continue
                try:
                    if can_rename and rename_without_replace(source, target):
                        return
                    can_rename = False
                    copy_without_replace(source, target)
                    break
                except FileExistsError:
                    continue
            # Между томами сохраняем оригиналы до проверки полной копии.
            if inventory(source) != entries:
                raise TrashError("Исходные файлы изменились во время переноса. Оригиналы оставлены на месте.", 409)
            for relative, (is_dir, _, _) in entries.items():
                if not is_dir and digest(source / relative) != digest(target / relative):
                    raise TrashError("Не удалось проверить копию в корзине. Оригиналы оставлены на месте.", 409)
            if source.is_dir():
                shutil.rmtree(source)
            else:
                source.unlink()
        except OSError as error:
            raise TrashError("Перенос в корзину не завершён. Проверьте доступ и свободное место; созданная копия сохранена.", 409) from error


def remove_permanently(source):
    """Только явное удаление. Проверка квоты и загрузка этот путь не используют."""
    source = Path(source)
    try:
        check_plain_path(source)
        if source.is_dir():
            inventory(source)
            shutil.rmtree(source)
        elif stat.S_ISREG(source.lstat().st_mode):
            source.unlink()
        else:
            raise TrashError("Удалять можно только обычные файлы и папки", 400)
    except OSError as error:
        raise TrashError("Не удалось полностью удалить файл или папку. Проверьте доступ и обновите список.", 409) from error
