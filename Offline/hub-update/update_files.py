"""План файлов по дереву Git без распаковки архива в рабочий проект."""

import ast
import hashlib
import os
import re
import shutil
import stat
import subprocess
from contextlib import contextmanager
from pathlib import PurePosixPath
from tempfile import NamedTemporaryFile

from update_state import SHA, VERSION, UpdateError, version


SOURCE_ROOTS = {'Common', 'Hub-lan', 'Project', 'Offline', 'REDME', 'docs', 'tests', '.github'}
TEXT = set('''adoc bat bash c cfg cjs cmake cmd conf cpp css go h hpp htm html ini j2 java jinja jinja2 js json jsonc
jsx kt kts less markdown md mjs nft path properties ps1 py pyi rs rst sass scss service sh sha256 socket sql
sum target timer toml ts tsx txt xml yaml yml'''.split())
MANIFESTS = {'.editorconfig', '.gitattributes', '.gitignore', 'LICENSE', 'NOTICE', 'Makefile', 'Dockerfile',
             'Cargo.lock', 'Gemfile.lock', 'Pipfile', 'Pipfile.lock', 'composer.lock', 'poetry.lock', 'requirements.lock',
             'uv.lock', 'yarn.lock'}
MEDIA = set('apng avif bmp gif ico jpeg jpg png svg webp woff woff2 otf ttf flac mp3 ogg opus wav m4a mp4 webm'.split())
PRIVATE_DIRS = {'.git', '.hub-update', '.venv', 'venv', 'runtime', 'node_modules', 'wheels', '__pycache__',
                '.ssh', 'backups', 'исходные стили', 'models', 'model', 'catalog', 'temp'}
STATIC_MEDIA = {'audio', 'fonts', 'icons', 'images', 'img', 'media', 'video'}
MAX_FILE = 32 * 1024**2
MAX_TOTAL = 512 * 1024**2
MAX_PATHS = 12000
GUARD_PATH = 'Common/config_defaults.py'


PROTECTED_ROOTS = {'config', 'updater', 'modules', 'modules_config'}


def validate_tree_path(path):
    parts = path.split('/')
    if len(parts) > 24 or len(path) > 420 or any(
        not p or p in {'.', '..'} or p.endswith(('.', ' ')) or any(ord(c) < 32 or c in '\\:' for c in p) for p in parts
    ):
        raise UpdateError('Недопустимый путь в дереве Git')
    return parts


def kind(path):
    parts = validate_tree_path(path)
    lower = [p.casefold() for p in parts]
    if any(p in PRIVATE_DIRS for p in lower[:-1]) or lower[0] in PROTECTED_ROOTS:
        return None
    if lower[:2] == ['offline', 'homealerts'] or path == 'Project/Home-lan/deployment/zigbee2mqtt-serial.fragment.yaml':
        return None
    name = parts[-1]
    if name == 'xyz' or lower[-1].startswith(('.env', 'id_rsa', 'id_ed25519', 'id_ecdsa', 'id_dsa')):
        return None
    if len(parts) > 1 and parts[0] not in SOURCE_ROOTS:
        return None
    extension = PurePosixPath(name).suffix.lower().removeprefix('.')
    if extension in MEDIA:
        return 'media'
    if any(parent == 'static' and child in STATIC_MEDIA for parent, child in zip(lower[:-2], lower[1:-1])):
        return None
    if VERSION.fullmatch(path) or name in MANIFESTS or extension in TEXT:
        return 'source'
    return None


def target(root, name):
    if validate_tree_path(name)[0].casefold() in PROTECTED_ROOTS:
        raise UpdateError('Обновление не может менять данные проекта')
    path = root
    for part in name.split('/'):
        path /= part
        if path.is_symlink() or getattr(path, 'is_junction', lambda: False)():
            raise UpdateError(f'Ссылка в пути обновления: {name}')
    return path


def digest(path):
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_size > MAX_FILE:
        raise UpdateError(f'Ожидался обычный файл допустимого размера: {path.name}')
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def git_env():
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith(('GIT_', 'LD_', 'DYLD_'))}
    env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT='0', GIT_NO_REPLACE_OBJECTS='1')
    return env


class Repository:
    def __init__(self, path):
        self.path = path

    def command(self, *args):
        return ['git', '-C', str(self.path), '-c', 'protocol.allow=never', '-c', 'protocol.https.allow=always',
                '-c', 'http.followRedirects=false', '-c', 'core.hooksPath=/dev/null', *args]

    def run(self, *args, timeout=30, optional=False):
        try:
            result = subprocess.run(self.command(*args), env=git_env(), stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=timeout, check=False)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise UpdateError('Git недоступен или не ответил вовремя') from error
        if result.returncode:
            if optional:
                return b''
            raise UpdateError(f'Git не выполнил операцию {args[0]}')
        return result.stdout.strip()

    def fetch(self, url, *, depth=100, ref='HEAD'):
        self.path.mkdir(exist_ok=True)
        if self.path.is_symlink():
            raise UpdateError('Кэш Git должен быть локальным каталогом')
        if not (self.path / 'HEAD').exists():
            self.run('init', '--bare', '--template=')
        self.run('fetch', f'--depth={depth}', '--no-tags', '--no-recurse-submodules', '--no-auto-gc',
                 '--', url, f'+{ref}:refs/update/candidate', timeout=120)
        return self.run('rev-parse', 'refs/update/candidate^{commit}').decode('ascii')

    def tree(self, sha, select=kind):
        if not SHA.fullmatch(sha):
            raise UpdateError('Некорректный SHA')
        raw = self.run('ls-tree', '-r', '-z', '--long', sha).split(b'\0')
        if len(raw) > MAX_PATHS:
            raise UpdateError('Слишком много файлов в дереве обновления')
        entries = {}
        names = set()
        for item in filter(None, raw):
            header, raw_name = item.split(b'\t', 1)
            name = raw_name.decode('utf-8')
            selected = select(name)
            if not selected:
                continue
            mode, object_type, oid, size = header.split()
            if object_type != b'blob' or mode not in {b'100644', b'100755'} or int(size) > MAX_FILE:
                raise UpdateError(f'Неподдерживаемый тип или размер файла: {name}')
            if name.casefold() in names:
                raise UpdateError(f'Дублирующийся путь в дереве Git: {name}')
            names.add(name.casefold())
            entries[name] = (oid, int(size), int(mode, 8), selected)
        return entries

    def baseline(self, candidate, installed, marker):
        if installed and installed.get('version') == marker:
            return installed['sha'], 'installed'
        sha = self.run('log', '-n', '1', '--first-parent', '--diff-filter=AM', '--format=%H', candidate, '--', marker).decode('ascii')
        if SHA.fullmatch(sha) and marker in self.tree(sha):
            return sha, 'version'
        return None, 'unknown'

    @contextmanager
    def blobs(self):
        with subprocess.Popen(self.command('cat-file', '--batch'), env=git_env(), stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as git:
            def read(entry):
                oid, length, _, _ = entry
                git.stdin.write(oid + b'\n')
                git.stdin.flush()
                if git.stdout.readline() != oid + b' blob ' + str(length).encode() + b'\n':
                    raise UpdateError('Git вернул объект другого размера или типа')
                data = git.stdout.read(length)
                if len(data) != length or git.stdout.read(1) != b'\n' or git_hash(data) != oid:
                    raise UpdateError('Объект обновления повреждён')
                return data
            try:
                yield read
            finally:
                git.stdin.close()
                if git.wait(timeout=10):
                    raise UpdateError('Не удалось прочитать объекты Git')


def git_hash(data):
    return hashlib.sha1(f'blob {len(data)}\0'.encode() + data, usedforsecurity=False).hexdigest().encode()


def guard_layout(data):
    settings = next((node.value for node in ast.parse(data).body if isinstance(node, ast.Assign)
                     and any(isinstance(t, ast.Name) and t.id == 'SETTINGS_DEFAULT' for t in node.targets)), None)
    if not isinstance(settings, ast.Dict):
        return None
    guard = next((v for k, v in zip(settings.keys, settings.values) if isinstance(k, ast.Constant)
                  and k.value == 'startup_guard'), None)
    if not isinstance(guard, ast.Dict):
        return None
    return {k.value: v for k, v in zip(guard.keys, guard.values) if isinstance(k, ast.Constant)}


def preserve_guard(root, current, data):
    if not current.is_file() or not (root / 'Config/z.jpg').is_file():
        return data
    current_fields = guard_layout(current.read_bytes())
    new_fields = guard_layout(data)
    if not current_fields or not new_fields:
        return data
    old_size = current_fields.get('size')
    new_size = new_fields.get('size')
    if not isinstance(old_size, ast.Constant) or not isinstance(new_size, ast.Constant):
        return data
    if (getattr(current_fields.get('file'), 'value', None) != 'z.jpg'
            or getattr(new_fields.get('file'), 'value', None) != 'z.jpg'):
        return data
    if type(old_size.value) is not int or old_size.value != (root / 'Config/z.jpg').stat().st_size:
        return data
    lines = data.splitlines(keepends=True)
    offset = sum(map(len, lines[:new_size.lineno - 1]))
    return data[:offset + new_size.col_offset] + str(old_size.value).encode() + data[offset + new_size.end_col_offset:]


def plan(root, repo, candidate, prior, stage):
    current = repo.tree(prior) if prior else {}
    desired = repo.tree(candidate)
    release = version(desired)
    if not {'start.sh', 'Hub-lan/server.py', 'Offline/imports.txt'} <= desired.keys():
        raise UpdateError('В репозитории нет обязательных файлов HUB_LII')
    candidates = current.keys() | desired.keys()
    candidates |= {name.name for name in root.iterdir() if VERSION.fullmatch(name.name)}
    total = 0
    files = []
    with repo.blobs() as read:
        for name in sorted(candidates):
            entry = desired.get(name)
            disk = target(root, name)
            if entry is None and (name == 'README.md' or (not VERSION.fullmatch(name) and current[name][3] == 'media')):
                continue
            if entry and entry[3] == 'media' and disk.exists():
                continue
            before = digest(disk)
            if entry is None and before is None:
                continue
            content = read(entry) if entry else None
            if name == GUARD_PATH and entry:
                content = preserve_guard(root, disk, content)
            if entry and entry[3] == 'source':
                if b'\0' in content:
                    raise UpdateError(f'Бинарное содержимое в исходнике: {name}')
            after = hashlib.sha256(content).hexdigest() if entry else None
            if after == before:
                continue
            files.append({'path': name, 'before': before, 'after': after,
                          'kind': 'add' if before is None else 'delete' if entry is None else 'change'})
            if entry:
                total += len(content)
                if total > MAX_TOTAL:
                    raise UpdateError('Размер обновления превышает 512 МиБ')
                prepared = stage / name
                prepared.parent.mkdir(parents=True, exist_ok=True)
                prepared.write_bytes(content)
                prepared.chmod(stat.S_IMODE(entry[2]))
    return release, files


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_copy(source, destination):
    missing = []
    parent = destination.parent
    while not parent.exists():
        missing.append(parent)
        parent = parent.parent
    for parent in reversed(missing):
        parent.mkdir(exist_ok=True)
        sync_directory(parent.parent)
    with NamedTemporaryFile(dir=destination.parent, prefix='.hub-update-', delete=False) as handle:
        scratch = handle.name
        try:
            with source.open('rb') as stream:
                shutil.copyfileobj(stream, handle)
            os.fchmod(handle.fileno(), stat.S_IMODE(source.stat().st_mode))
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            os.replace(scratch, destination)
            sync_directory(destination.parent)
        finally:
            if os.path.exists(scratch):
                os.unlink(scratch)


def replace_files(root, files, stage):
    for item in sorted(files, key=lambda item: item['after'] is not None):
        name = item['path']
        destination = target(root, name)
        if item['after'] is None:
            destination.unlink(missing_ok=True)
            if destination.parent.is_dir():
                sync_directory(destination.parent)
        else:
            atomic_copy(stage / name, destination)
