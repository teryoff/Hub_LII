"""Filesystem capacity for the administrator's display, without walking files."""
from pathlib import Path
import shutil
from threading import Lock
from time import monotonic
from photo_paths import PhotoError

DISPLAY_CACHE_SECONDS = 40 * 60


def ensure_free(path, config, additional=0):
    reserve=int(float(config.get('min_free_disk_gb',20))*1024**3)
    try:free=shutil.disk_usage(path).free
    except OSError as error:raise PhotoError('Не удалось проверить свободное место на диске',503) from error
    if free<reserve+max(0,int(additional)):
        raise PhotoError(f'Недостаточно свободного места на диске. Резерв PhotoLAN: {config.get("min_free_disk_gb",20):g} ГБ',507)


class DiskSpaceCache:
    def __init__(self):
        self._lock = Lock()
        self._path = None
        self._expires = 0
        self._value = {}

    def snapshot(self, path):
        path = Path(path)
        with self._lock:
            now = monotonic()
            if path != self._path or now >= self._expires:
                try:
                    space = shutil.disk_usage(path)
                    value = {'disk_free_bytes': space.free, 'disk_total_bytes': space.total}
                except OSError:
                    value = {'disk_free_bytes': None, 'disk_total_bytes': None}
                self._path = path
                self._value = value
                self._expires = monotonic() + DISPLAY_CACHE_SECONDS
            return dict(self._value)
