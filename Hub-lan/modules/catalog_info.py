"""Читаем атрибуты файла уже существующей базы каталога."""
from stat import S_ISREG

from common_config import CONFIG_DIR


def catalog_size_bytes(service_id):
    catalog = f'{service_id}_catalog'
    try:
        info = (CONFIG_DIR / catalog / f'{catalog}.sqlite3').stat()
    except OSError:
        return None
    return info.st_size if S_ISREG(info.st_mode) else None
