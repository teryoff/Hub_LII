"""Выбор рабочей папки во время запуска. Настроенные пути в JSON не перезаписываются."""
import os
from pathlib import Path
import re
import tempfile
from threading import Lock
from time import monotonic

from common_config import CONFIG_DIR

SERVICES = frozenset({'drivelan', 'sharelan', 'musiclan', 'animelan', 'filmlan',
                      'youtubelan', 'ttlan', 'zimlan', 'camlan', 'photolan'})


def fallback_path(service, *, trash=False):
    if service not in SERVICES or trash and service not in {'drivelan', 'sharelan', 'photolan'}:
        raise ValueError('Unknown service storage folder')
    path = CONFIG_DIR / service
    return path / 'trash' if trash else path


def accessible(path, *, writable=False):
    try:
        if not path.is_dir():
            return False
        # Для проверки доступа открываем каталог без перечисления и сканирования библиотеки.
        with os.scandir(path):
            pass
        if writable:
            with tempfile.TemporaryFile(dir=path):
                pass
        return True
    except (OSError, ValueError):
        return False


def configured_path(value):
    if value is None or not str(value).strip():
        return None
    try:
        return Path(os.path.abspath(os.path.expandvars(os.path.expanduser(str(value).strip()))))
    except (OSError, ValueError):
        return None


def volume_available(path):
    """Не создаём хранилище на отсутствующем диске или объявленном несмонтированном томе."""
    if not Path(path.anchor).is_dir():
        return False
    if os.name != 'posix' or not Path('/proc/self/mountinfo').is_file():
        return True
    path = path.resolve()
    unescape = lambda value: re.sub(r'\\([0-7]{3})', lambda match: chr(int(match[1], 8)), value)
    try:
        declared = []
        table = Path('/etc/fstab')
        for line in (table.read_text() if table.is_file() else '').splitlines():
            fields = line.split('#', 1)[0].split()
            if len(fields) >= 3 and fields[2] != 'swap' and fields[1].startswith('/'):
                declared.append(Path(unescape(fields[1])))
        mounted = {Path(unescape(line.split()[4]))
                   for line in Path('/proc/self/mountinfo').read_text().splitlines()}
    except (OSError, UnicodeError, IndexError):
        return False
    ancestors = [root for root in declared if path.is_relative_to(root)]
    return not ancestors or max(ancestors, key=lambda root: len(root.parts)) in mounted


def prepare_primary(value, *, writable=False):
    path = configured_path(value)
    if path is None:
        return None
    try:
        if not volume_available(path):
            return None
        if not path.exists():
            path.mkdir(parents=True, exist_ok=True)
        return path if accessible(path, writable=writable) else None
    except (OSError, ValueError):
        return None


def ensure_fallback(service, *, trash=False, writable=False):
    path = fallback_path(service, trash=trash)
    # Запасная локальная папка не должна вести в другой каталог через ссылку.
    for item in (path.parent, path):
        if item.is_symlink() or item.exists() and getattr(item.lstat(), 'st_file_attributes', 0) & 0x400:
            raise OSError('Fallback storage must be a plain local folder: ' + service)
    path.mkdir(parents=True, exist_ok=True)
    if not accessible(path, writable=writable):
        raise OSError('Fallback storage is not accessible: ' + service)
    return path


def resolve_folder(service, value, *, writable=False, trash=False):
    path = prepare_primary(value, writable=writable)
    if path is not None:
        return path
    return ensure_fallback(service, trash=trash, writable=writable)


def resolve_folders(service, values):
    result, seen = [], set()
    for value in values:
        path = prepare_primary(value)
        if path is None:
            continue
        key = os.path.normcase(str(path))
        if key not in seen:
            seen.add(key)
            result.append(path)
    return tuple(result) if result else (ensure_fallback(service),)


def plain_media_file(root, relative):
    """Возвращает обычный медиафайл без перехода по ссылкам внутри библиотеки."""
    relative = Path(relative)
    if relative.anchor or not relative.parts or '..' in relative.parts:
        return None
    try:
        root = Path(root).resolve(strict=True)
        candidate = root / relative
        if candidate.is_relative_to(root) and candidate.resolve(strict=True) == candidate and candidate.is_file():
            return candidate
    except (OSError, RuntimeError, ValueError):
        pass
    return None


class LiveFolder(os.PathLike):
    """Объект пути для существующих читателей. Выбор папки проверяется раз в секунду."""
    def __init__(self, service, value):
        self.service, self.value = service, value
        self._lock, self._until, self._path = Lock(), 0, None

    def __fspath__(self):
        with self._lock:
            now = monotonic()
            if self._path is None or now >= self._until:
                self._path = resolve_folder(self.service, self.value)
                self._until = now + 1
            return str(self._path)

    def __str__(self):
        return self.__fspath__()
