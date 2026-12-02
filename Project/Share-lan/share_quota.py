"""Ограничение загрузок в общую папку по фактическим байтам между потоками и процессами."""
from decimal import Decimal
import os
from pathlib import Path
import stat

from common_config import CONFIG_DIR, get_service_config, json_file_lock
from share_storage import is_link, share_path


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


def save_upload(upload, folder, name):
    # Отдельная блокировка, чтобы длительная запись файла не задерживала настройки.
    # Эту блокировку используют все обработчики загрузок ShareLAN.
    with storage_lock():
        configured = get_service_config('sharelan')['max_total_gb']
        remaining = None
        if configured:
            limit = int(Decimal(str(configured)) * 1024 ** 3)
            remaining = limit - folder_size(folder, limit)
            if remaining < 0:
                raise QuotaExceeded()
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
