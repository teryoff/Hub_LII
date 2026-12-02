"""Читаем закреплённые публичные образы OCI как данные, без Docker, распаковки на диск и запуска образов."""
from dataclasses import dataclass
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
import tarfile
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

ACCEPT = ', '.join(('application/vnd.oci.image.manifest.v1+json',
                   'application/vnd.docker.distribution.manifest.v2+json'))
INDEX_ACCEPT = ACCEPT + ', application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json'


class RegistryRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        url = urlsplit(newurl)
        if url.scheme != 'https' or url.username or url.password or url.port not in (None, 443):
            return None
        redirected = super().redirect_request(request, fp, code, msg, headers, newurl)
        if redirected and url.netloc != urlsplit(request.full_url).netloc:
            redirected.remove_header('Authorization')
        return redirected


@dataclass
class Entry:
    kind: str
    data: bytes = b''
    target: str = ''
    mode: int = 0o644


def digest(data):
    return hashlib.sha256(data).hexdigest()


def image_path(value):
    value = value.removeprefix('./').rstrip('/')
    if value in ('', '.'):
        return ''
    if value.startswith('/') or '\\' in value or any(p in ('', '.', '..') for p in value.split('/')):
        raise ValueError('Unsafe image entry')
    return value


class Image:
    def __init__(self):
        self.entries = {'': Entry('dir')}

    def resolve(self, value):
        value = value.strip('/')
        for _ in range(100):
            parts = value.split('/') if value else []
            for index in range(len(parts)):
                prefix = '/'.join(parts[:index + 1])
                item = self.entries.get(prefix)
                if item and item.kind == 'link':
                    target = item.target
                    base = target.lstrip('/') if target.startswith('/') else posixpath.join(posixpath.dirname(prefix), target)
                    value = posixpath.normpath(posixpath.join(base, *parts[index + 1:]))
                    if value == '..' or value.startswith('../'):
                        raise ValueError('Image link escapes its root')
                    break
            else:
                if value not in self.entries:
                    raise FileNotFoundError(value)
                return value
        raise ValueError('Image link cycle')

    def read(self, value):
        item = self.entries[self.resolve(value)]
        if item.kind != 'file':
            raise ValueError('Expected image file')
        return item.data

    def children(self, value):
        prefix = value + '/' if value else ''
        return sorted({p[len(prefix):].split('/')[0] for p in self.entries if p.startswith(prefix) and p != value})

    def add_layer(self, data):
        pending = []
        with tarfile.open(fileobj=io.BytesIO(data), mode='r:*') as archive:
            entries = archive.getmembers()
            if len(entries) > 150000 or sum(m.size for m in entries) > 1024**3:
                raise ValueError('Image layer too large')
            # Метки удаления действуют на предыдущие слои. Файлы текущего слоя сохраняются.
            for member in entries:
                name = image_path(member.name)
                base = posixpath.basename(name)
                if base.startswith('.wh.'):
                    parent = posixpath.dirname(name)
                    target = parent if base == '.wh..wh..opq' else posixpath.join(parent, base[4:])
                    for old in list(self.entries):
                        if old and (not target or old == target and base != '.wh..wh..opq' or old.startswith(target + '/')):
                            del self.entries[old]
                else:
                    pending.append((member, name))
            for member, name in pending:
                if not name:
                    continue
                for parent in PurePosixPath(name).parents:
                    key = '' if str(parent) == '.' else str(parent)
                    self.entries.setdefault(key, Entry('dir'))
                if member.isdir():
                    item = Entry('dir', mode=member.mode)
                elif member.isfile():
                    item = Entry('file', archive.extractfile(member).read(), mode=member.mode)
                elif member.issym():
                    item = Entry('link', target=member.linkname)
                elif member.islnk():
                    item = Entry('link', target='/' + image_path(member.linkname))
                else:
                    # Файлы устройств не включаются в комплект.
                    continue
                self.entries[name] = item
        if sum(len(e.data) for e in self.entries.values()) > 1024**3:
            raise ValueError('Image filesystem too large')


def load_image(registry, repository, identity, cache, *, tags=()):
    if registry == 'ghcr.io':
        token_url = 'https://ghcr.io/token?scope=repository:' + repository + ':pull'
    elif registry == 'registry-1.docker.io':
        token_url = 'https://auth.docker.io/token?service=registry.docker.io&scope=repository:' + repository + ':pull'
    else:
        raise ValueError('Unsupported registry')
    open_url = build_opener(RegistryRedirect()).open
    with open_url(token_url, timeout=15) as response:
        token = json.loads(response.read(1024**2))['token']
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)

    def request(kind, reference, accept, limit):
        req = Request(f'https://{registry}/v2/{repository}/{kind}/{reference}',
                      headers={'Authorization': 'Bearer ' + token, 'Accept': accept})
        with open_url(req, timeout=30) as response:
            data = response.read(limit + 1)
            if len(data) > limit:
                raise ValueError('Image response exceeds size limit')
            return data, response.headers.get('Docker-Content-Digest')

    if tags:
        for tag in tags:
            if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:-alpine)?', tag):
                raise ValueError('An exact stable version is required')
            try:
                raw, expected = request('manifests', tag, INDEX_ACCEPT, 4 * 1024**2)
            except HTTPError as error:
                if error.code == 404:
                    continue
                raise
            if expected != 'sha256:' + digest(raw):
                raise ValueError('Image tag manifest digest mismatch')
            index = json.loads(raw)
            if 'manifests' in index:
                entries = [entry['digest'] for entry in index['manifests']
                           if entry.get('platform', {}).get('os') == 'linux'
                           and entry.get('platform', {}).get('architecture') == 'amd64']
                if len(entries) != 1:
                    raise ValueError('Expected exactly one linux/amd64 image')
                identity = entries[0]
            else:
                identity = expected
            break
        else:
            raise ValueError('The exact version is not available in the official registry')
    if not isinstance(identity, str) or not re.fullmatch(r'sha256:[a-f0-9]{64}', identity):
        raise ValueError('An exact image digest is required')

    def fetch(kind, reference, limit):
        expected = reference.removeprefix('sha256:')
        if not re.fullmatch(r'[a-f0-9]{64}', expected):
            raise ValueError('Invalid blob digest')
        destination = cache / expected
        if destination.exists():
            data = destination.read_bytes()
        else:
            data, _ = request(kind, reference, ACCEPT, limit)
            if len(data) > limit or digest(data) != expected:
                raise ValueError('Image download digest/size mismatch')
            destination.write_bytes(data)
        if len(data) > limit or digest(data) != expected:
            raise ValueError('Image cache digest/size mismatch')
        return data

    manifest = json.loads(fetch('manifests', identity, 4 * 1024**2))
    config = json.loads(fetch('blobs', manifest['config']['digest'], 4 * 1024**2))
    if config.get('architecture') != 'amd64' or config.get('os') != 'linux':
        raise ValueError('Expected linux/amd64 image')
    image = Image()
    for layer in manifest['layers']:
        image.add_layer(fetch('blobs', layer['digest'], 256 * 1024**2))
    return image, identity
