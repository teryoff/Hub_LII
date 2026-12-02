"""Статическая проверка зависимостей ELF без запуска скачанных программ на машине сборки."""
import struct


def needed(data):
    if not data.startswith(b'\x7fELF'):
        return None
    if len(data) < 64 or data[4:6] != b'\x02\x01' or struct.unpack_from('<H', data, 18)[0] != 62:
        raise ValueError('Expected little-endian x86_64 ELF')
    phoff = struct.unpack_from('<Q', data, 32)[0]
    phsize, phcount = struct.unpack_from('<HH', data, 54)
    if not phcount:
        return []  # Вместе с нативным дополнением Node могут поставляться перемещаемые объектные файлы.
    if phsize != 56 or phcount > 1024:
        raise ValueError('Invalid ELF program table')
    headers = [struct.unpack_from('<IIQQQQQQ', data, phoff + i * phsize) for i in range(phcount)]
    dynamic = next((p for p in headers if p[0] == 2), None)
    if dynamic is None:
        return []
    tags = []
    for offset in range(dynamic[2], dynamic[2] + dynamic[5], 16):
        tag, value = struct.unpack_from('<qQ', data, offset)
        if tag == 0:
            break
        tags.append((tag, value))
    strings = next((v for t, v in tags if t == 5), None)
    if strings is None:
        return []
    segment = next(p for p in headers if p[0] == 1 and p[3] <= strings < p[3] + p[5])
    start = segment[2] + strings - segment[3]
    result = []
    for tag, offset in tags:
        if tag == 1:
            begin = start + offset
            end = data.index(b'\0', begin)
            result.append(data[begin:end].decode('ascii'))
    return result


def verify(content):
    count = 0
    for path, entry in content.items():
        deps = needed(entry.data)
        if deps is None:
            continue
        count += 1
        component = path.split('/')[0]
        for dep in deps:
            if '/' in dep or not any(component + '/' + directory + '/' + dep in content for directory in ('lib', 'usr/lib')):
                raise ValueError('Missing shared library for ' + path + ': ' + dep)
    if not count:
        raise ValueError('No native ELF binaries')
    return count
