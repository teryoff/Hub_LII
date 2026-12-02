"""Идентификатор камеры без копирования реквизитов подключения в метаданные архива."""
import hashlib
import ipaddress
import json
import re
from urllib.parse import unquote, urlsplit


def normalize_mac(value):
    value = value.strip()
    if not value:
        return ''
    compact = re.sub('[:-]', '', value)
    if not re.fullmatch(r'[0-9a-fA-F]{12}', compact):
        raise ValueError('MAC должен состоять из шести пар: AA:BB:CC:DD:EE:FF')
    return ':'.join(compact[index:index+2] for index in range(0, 12, 2)).upper()


def _connection_fields(camera):
    direct = str(camera.get('stream_url') or '').strip()
    endpoint = urlsplit(direct) if direct else None
    host = (endpoint.hostname if endpoint else camera.get('host', '')).strip().lower()
    try:
        host = str(ipaddress.ip_address(host))
    except ValueError:
        pass
    username = unquote(endpoint.username or '') if endpoint else str(camera.get('username') or '').strip()
    password = unquote(endpoint.password or '') if endpoint else str(camera.get('password') or '')
    return endpoint, [host, username, password, normalize_mac(camera.get('mac', ''))]


def _fingerprint(fields):
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def camera_fingerprint(camera):
    endpoint, fields = _connection_fields(camera)
    protocol = endpoint.scheme.lower() if endpoint else str(camera.get('protocol') or 'rtsp').lower()
    default_port = {'rtsp': 554, 'http': 80, 'https': 443}[protocol]
    if endpoint:
        port = endpoint.port if endpoint.port is not None else default_port
        path, query = endpoint.path or '/', endpoint.query
    else:
        port = int(camera.get('port') or default_port)
        # Как в build_stream_url, строка запроса может быть частью поля пути.
        path_value = '/' + (str(camera.get('path') or '').strip() or 'stream').lstrip('/')
        parsed = urlsplit(path_value)
        path, query = parsed.path, parsed.query
    return _fingerprint(['stream-v2', *fields, protocol, port, path, query])


def bind_archive(camera, bindings):
    fingerprint = camera_fingerprint(camera)
    binding = bindings.get(fingerprint)
    if binding is None:
        candidate = camera.get('archive_id') or camera['id']
        # Другому каналу или изменённому подключению нужен отдельный архив.
        if any(item['id'] == candidate for item in bindings.values()):
            candidate = 'archive-' + fingerprint[:24]
        binding = {'id': candidate, 'name': camera['name']}
        bindings[fingerprint] = binding
    binding['name'] = camera['name']
    camera['archive_id'] = binding['id']
