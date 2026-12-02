"""Локальная очередь и состояние обновлений Hub."""

import json
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
STATE_NAME = '.hub-update'
REPOSITORY = re.compile(r'https://github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9_.-]{1,100})/?', re.ASCII)
SHA = re.compile(r'[a-f0-9]{40}')
VERSION = re.compile(r'V_(\d{1,2})_(\d{1,2})')


class UpdateError(Exception):
    pass


def repository(root):
    source = root / 'xyz'
    try:
        if source.is_symlink() or not source.is_file():
            raise OSError('xyz')
        with source.open('rb') as stream:
            value = stream.read(513).decode('ascii').strip()
    except (OSError, UnicodeError) as error:
        raise UpdateError('Не удалось прочитать URL из корневого файла xyz') from error
    match = REPOSITORY.fullmatch(value)
    if not match or len(value) > 160:
        raise UpdateError('В xyz нужна HTTPS-ссылка на репозиторий github.com')
    owner, name = match.groups()
    name = name.lower().removesuffix('.git')
    if name in {'', '.', '..', '.git'}:
        raise UpdateError('Некорректное имя репозитория в xyz')
    return f'https://github.com/{owner.lower()}/{name}'


def version(paths):
    matches = [item for item in paths if VERSION.fullmatch(item)]
    if len(matches) != 1:
        raise UpdateError('Нужен один маркер версии в формате V_X_Y')
    return matches[0]


def local_version(root):
    return version(p.name for p in root.iterdir() if p.is_file() and not p.is_symlink())


def version_number(name):
    return tuple(map(int, VERSION.fullmatch(name).groups()))


class State:
    def __init__(self, root):
        self.path = root / STATE_NAME

    @contextmanager
    def transaction(self, *, write=False):
        self.path.mkdir(mode=0o700, exist_ok=True)
        if self.path.is_symlink() or (self.path / 'state.sqlite3').is_symlink():
            raise UpdateError('Хранилище обновлений должно находиться в локальном каталоге проекта')
        db = sqlite3.connect(self.path / 'state.sqlite3', timeout=5)
        try:
            db.execute('CREATE TABLE IF NOT EXISTS update_state (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
            if write:
                db.execute('BEGIN IMMEDIATE')
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise
        finally:
            db.close()


def get(db, key, default=None):
    row = db.execute('SELECT value FROM update_state WHERE key = ?', (key,)).fetchone()
    return json.loads(row[0]) if row else default


def put(db, key, value):
    db.execute('INSERT INTO update_state VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
               (key, json.dumps(value, ensure_ascii=False)))


def log(db, message):
    entries = get(db, 'log', [])
    entries.append({'time': time.time(), 'text': message})
    put(db, 'log', entries[-150:])


def set_worker_ready(db):
    put(db, 'heartbeat', time.time())


def worker_ready(db):
    return time.time() - get(db, 'heartbeat', 0) < 15


def profile_python(root, profile):
    environment = profile.get('environment') if profile else None
    if environment and SHA.fullmatch(environment):
        return root / STATE_NAME / 'environments' / environment / 'bin/python'
    location = Path(os.environ.get('FURRY_FEMBOY_VENV') or '.venv')
    return root / location / 'bin/python'
