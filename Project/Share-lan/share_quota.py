"""Ограничение загрузок в общую папку по фактическим байтам между потоками и процессами."""
from decimal import Decimal
import os
from pathlib import Path
import shutil
import stat
from tempfile import gettempdir

from common_config import CONFIG_DIR, get_service_config, json_file_lock
from share_storage import is_link, share_path


DISK_RESERVE = 64 * 1024 ** 2
MULTIPART_OVERHEAD = 1024 ** 2


class QuotaExceeded(Exception):
    pass


def storage_lock():
    return json_file_lock(CONFIG_DIR / '.sharelan-upload')


def folder_size(folder, limit):
    total = 0
    pending = [Path(folder).resolve()]
    while pending:
        current = pending.pop()
        if is_link(current):
            continue
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        pending.append(Path(entry.path))
                    elif stat.S_ISREG(info.st_mode):
                        total += info.st_size
                        if total > limit:
                            return total
        except FileNotFoundError:
            # Одновременное удаление только освобождает место.
            continue
    return total


def unique_path(path):
    if not path.exists() and not is_link(path):
        return path
    number = 1
    while True:
        candidate = path.parent / f'{path.stem} {number}{path.suffix}'
        if not candidate.exists() and not is_link(candidate):
            return candidate
        number += 1


class BoundedWriter:
    def __init__(self, output, remaining):
        self.output = output
        self.remaining = remaining

    def write(self, data):
        if len(data) > self.remaining:
            raise QuotaExceeded()
        written = self.output.write(data)
        self.remaining -= written
        return written


def remaining_quota(folder):
    configured = get_service_config('sharelan')['max_total_gb']
    if not configured:
        return None
    limit = int(Decimal(str(configured)) * 1024 ** 3)
    remaining = limit - folder_size(folder, limit)
    if remaining < 0:
        raise QuotaExceeded()
    return remaining


def upload_body_limit(folder):
    with storage_lock():
        remaining = remaining_quota(folder)
    spool = Path(gettempdir())
    temporary_free = shutil.disk_usage(spool).free - DISK_RESERVE
    destination_free = shutil.disk_usage(folder).free - DISK_RESERVE
    if spool.stat().st_dev == folder.stat().st_dev:
        # При приёме и копировании на тот же том одновременно существуют две копии файла.
        temporary_free //= 2
    limit = min(temporary_free, destination_free + MULTIPART_OVERHEAD)
    if remaining is not None:
        limit = min(limit, remaining + MULTIPART_OVERHEAD)
    return max(0, limit)


def save_upload(upload, folder, name):
    # Отдельная блокировка, чтобы длительная запись файла не задерживала настройки.
    # Эту блокировку используют все обработчики загрузок ShareLAN.
    with storage_lock():
        remaining = remaining_quota(folder)
        base = share_path(folder, name)
        while True:
            target = share_path(folder, unique_path(base).name)
            try:
                output = target.open('xb')
                break
            except FileExistsError:
                continue
        try:
            with output:
                upload.save(output if remaining is None else BoundedWriter(output, remaining))
        except BaseException:
            # Удаляем только файл, созданный этой попыткой в режиме без перезаписи.
            target.unlink(missing_ok=True)
            raise
        return target
