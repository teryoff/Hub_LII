"""Запасная папка выбирается во время работы. Заполненный основной диск остаётся основным и отклоняет записи."""
import errno
import os
from pathlib import Path
import tempfile
from threading import Lock
from time import monotonic

from photo_paths import PhotoError, plain, storage_root
from service_folders import configured_path, ensure_fallback, volume_available


def primary_folder(value):
    if not isinstance(value,str) or not value.strip():return None
    if not Path(os.path.expandvars(os.path.expanduser(value))).is_absolute():return None
    path=configured_path(value)
    if path is None:return None
    try:
        for parent in reversed((path,*path.parents)):
            if parent.exists() or parent.is_symlink():plain(parent,True)
        if not volume_available(path):return None
        path.mkdir(parents=True,exist_ok=True)
        storage_root(str(path))
        with os.scandir(path):pass
        try:
            with tempfile.TemporaryFile(dir=path):pass
        except OSError as error:
            # При нехватке места или превышении квоты нельзя переносить загрузку на системный диск.
            if error.errno not in (errno.ENOSPC,errno.EDQUOT):return None
        return path
    except (OSError,ValueError,PhotoError):return None


class MediaRoot:
    def __init__(self):
        self._lock=Lock();self._value=None;self._path=None;self._until=0

    def get(self,value):
        with self._lock:
            if self._path is None or value!=self._value or monotonic()>=self._until:
                path=primary_folder(value)
                if path is None:
                    try:path=ensure_fallback('photolan',writable=True)
                    except OSError as error:raise PhotoError('Основная папка PhotoLAN и резервная папка недоступны',503) from error
                self._path=storage_root(str(path));self._value=value;self._until=monotonic()+1
            return self._path
