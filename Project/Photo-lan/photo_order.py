"""Порядок файлов внутри альбома до разбивки на страницы."""
from datetime import datetime
from operator import itemgetter
import re

from photo_paths import PhotoError


def filename(row):
    parts = re.split(r'([0-9]+)', row['name'].casefold())
    return tuple(int(part) if i % 2 else part for i, part in enumerate(parts))


def modified(row):
    if 'modified_ns' in row:
        return row['modified_ns']
    # В закрытых альбомах до появления отдельной даты изменения taken содержал lastModified.
    return int(datetime.fromisoformat(row.get('modified', row['taken'])).timestamp() * 1_000_000_000)


def media_kind(row):
    return {'image': 0, 'video': 1, 'audio': 2}[row['media_type']]


KEYS = {
    'taken': itemgetter('taken'),
    'modified': modified,
    'added': itemgetter('added'),
    'name': filename,
    'bytes': itemgetter('bytes'),
    'type': media_kind,
}


def parse_file_order(params):
    field = params.get('sort')
    direction = params.get('direction', 'desc')
    if field is None:
        return None
    if not isinstance(field, str) or field not in KEYS or direction not in ('asc', 'desc'):
        raise PhotoError('Некорректная сортировка')
    return field, direction


def order_files(rows, order, default_key):
    if not order:
        rows.sort(key=default_key, reverse=True)
        return
    field, direction = order
    key = KEYS[field]
    rows.sort(key=lambda row: (key(row), row['id']), reverse=direction == 'desc')
