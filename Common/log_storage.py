"""Дописываем записи под общей блокировкой журнала и сохраняем последние полные записи."""
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory


MAX_LOG_BYTES = 20 * 1024 * 1024
LOG_BYTES_AFTER_TRIM = 19 * 1024 * 1024
AUTH_START = re.compile(rb'(?m)^(?:\xef\xbb\xbf)?(?:\[\d{4}-|\{)')


def retain_records(source, output, size, keep, record_start):
    if keep <= 0:
        return
    offset = max(0, size - keep)
    if offset:
        source.seek(offset - 1)
        if source.read(1) != b'\n':
            source.readline()
    if record_start is not None:
        while True:
            beginning = source.tell()
            line = source.readline()
            if not line:
                return
            if record_start.match(line):
                source.seek(beginning)
                break
    shutil.copyfileobj(source, output, length=128 * 1024)


def append_limited_log(path, text, *, record_start=None):
    """Вызывающий код удерживает штатную блокировку файла, в том числе при его замене."""
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = text.replace('\n', os.linesep).encode('utf-8')
    if len(encoded) > MAX_LOG_BYTES:
        ending = ('…' + os.linesep * (2 if record_start else 1)).encode('utf-8')
        encoded = encoded[:MAX_LOG_BYTES - len(ending)].decode('utf-8', 'ignore').encode('utf-8') + ending

    try:
        size = path.stat().st_size
    except FileNotFoundError:
        size = 0
    if size + len(encoded) <= MAX_LOG_BYTES:
        with path.open('ab') as file:
            file.write(encoded)
        return

    with TemporaryDirectory(prefix='.log-trim-', dir=path.parent) as directory:
        replacement = Path(directory) / 'replacement.tmp'
        with path.open('rb') as source, replacement.open('wb') as output:
            retain_records(source, output, size, LOG_BYTES_AFTER_TRIM - len(encoded), record_start)
            output.write(encoded)
            output.flush()
            os.fsync(output.fileno())
        shutil.copymode(path, replacement)
        replacement.replace(path)
