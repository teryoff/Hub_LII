"""Check a Zigbee bundle against the original archive or its exact contents."""

from hashlib import file_digest, sha256
import json
import stat
from zipfile import BadZipFile, ZipFile


def canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode('utf-8')


def contents_sha256(archive):
    if archive.stat().st_size > 512 * 1024**2:
        raise ValueError('Архив Zigbee превышает лимит размера')
    contents = {}
    seen = set()
    try:
        with ZipFile(archive) as zipped:
            entries = zipped.infolist()
            if len(entries) > 50000 or sum(entry.file_size for entry in entries) > 2 * 1024**3:
                raise ValueError('Комплект Zigbee превышает лимит распаковки')
            for entry in entries:
                name = entry.filename
                mode = entry.external_attr >> 16
                if name.casefold() in seen or not stat.S_ISREG(mode) or entry.flag_bits & 1:
                    raise ValueError('Недопустимый файл в комплекте Zigbee')
                seen.add(name.casefold())
                with zipped.open(entry) as stream:
                    if name == 'manifest.json':
                        if entry.file_size > 4 * 1024**2:
                            raise ValueError('Манифест Zigbee слишком большой')
                        digest = sha256(canonical_json(json.load(stream)))
                    else:
                        digest = file_digest(stream, 'sha256')
                contents[name] = [mode & 0o777, digest.hexdigest()]
    except BadZipFile as error:
        raise ValueError('Некорректный архив Zigbee') from error
    return sha256(canonical_json(contents)).hexdigest()


def matches(archive, descriptor):
    with archive.open('rb') as stream:
        if file_digest(stream, 'sha256').hexdigest() == descriptor['sha256']:
            return True
    expected = descriptor.get('contents_sha256')
    return bool(expected) and contents_sha256(archive) == expected
