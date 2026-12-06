"""Архив конфигурации и каталогов сервисов с согласованными снимками SQLite."""
from contextlib import closing
from datetime import datetime
import os
from pathlib import Path
import re
from shutil import copymode
import sqlite3
import stat
import tempfile
from time import monotonic
from uuid import uuid4
import zipfile

from flask import abort, g, jsonify, send_file

from common_config import SETTINGS_DEFAULT, json_file_lock
from audit_logging import log_event
from home_documents import CONFIG_NAMES
from home_network_backup import DIRECTORY, PREVIOUS, refresh, snapshot_lock, verify
from service_folders import SERVICES as STORAGE_FOLDERS
from .catalog_info import DIRECTORY_CATALOGS


BACKUP_CATALOGS = {
    'musiclan_catalog': 'MusicLAN',
    'animelan_catalog': 'AnimeLAN',
    'filmlan_catalog': 'FilmLAN',
    'youtubelan_catalog': 'YouTubeLAN',
    **{folder: title for title, _, folder in DIRECTORY_CATALOGS.values()},
    'homelan_history': 'HomeLAN · история и состояние',
}
HOME_HISTORY = Path('homelan_history')
HOME_STATE = HOME_HISTORY / 'homelan_state.json'
HOME_FILES = {
    *(Path(name + '.json') for name in CONFIG_NAMES),
    HOME_STATE,
    Path('.homelan-transaction.json'),
}
SQLITE_SUFFIXES = {'.sqlite', '.sqlite3', '.db'}
SQLITE_SIDECARS = ('-wal', '-shm', '-journal')
EXCLUDED_FOLDERS = {Path(name) for name in (*STORAGE_FOLDERS, DIRECTORY, PREVIOUS, 'backups')}
EXCLUDED_FOLDERS.add(Path('chatlan_catalog/models'))
BACKUP_STAMP = '%d.%m.%Y-%H.%M.%S'
BACKUP_NAME = re.compile(r'backup-config-(\d{2}\.\d{2}\.\d{4}-\d{2}\.\d{2}\.\d{2})(?:-[a-f0-9]{32})?\.zip')


def is_reparse_point(path):
    attributes = path.lstat()
    return stat.S_ISLNK(attributes.st_mode) or bool(
        getattr(attributes, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def is_sqlite(path):
    if path.suffix.lower() not in SQLITE_SUFFIXES or is_reparse_point(path):
        return False
    if not stat.S_ISREG(path.lstat().st_mode):
        return False
    with path.open('rb') as stream:
        return stream.read(16) == b'SQLite format 3\x00'


def is_sqlite_sidecar(path):
    for suffix in SQLITE_SIDECARS:
        if path.name.endswith(suffix):
            database = path.with_name(path.name.removesuffix(suffix))
            return database.exists() and is_sqlite(database)
    return False


def raise_walk_error(error):
    raise error


def config_entries(config_dir, backup_dir, excluded_catalogs):
    for current, directories, filenames in os.walk(config_dir, followlinks=False, onerror=raise_walk_error):
        current = Path(current)
        at_root = current == config_dir
        directories[:] = [
            name for name in sorted(directories)
            if (current / name).relative_to(config_dir) not in EXCLUDED_FOLDERS
            and not (at_root and name in excluded_catalogs)
            and not (at_root and name.startswith(('.homelan-network-building-', '.log-trim-')))
            and current / name != backup_dir
            and not is_reparse_point(current / name)
        ]
        if not at_root:
            yield current, True
        for name in sorted(filenames):
            path = current / name
            relative = path.relative_to(config_dir)
            if relative in HOME_FILES or is_sqlite_sidecar(path):
                continue
            if relative.parts[0] == 'users' and name.startswith('.musiclan-liked-cover-') and name.endswith('.webp.tmp'):
                continue
            if (at_root or relative.parts[0] in {'users', 'hub_catalog', 'infolan_catalog', 'netlan_catalog', 'homelan_history'}) and (
                name.endswith(('.json.tmp', '.json.lock'))
                or at_root and (name in {'log.txt.lock', 'auth_log.txt.lock'}
                    or name.endswith('.lock') and name.startswith(('homelan-', '.user-storage-', '.sharelan-')))
            ):
                continue
            if not is_reparse_point(path) and stat.S_ISREG(path.lstat().st_mode):
                yield path, False


def snapshot_sqlite(path, destination):
    for suffix in SQLITE_SIDECARS:
        sidecar = path.with_name(path.name + suffix)
        if sidecar.is_symlink() or sidecar.exists() and (
            is_reparse_point(sidecar) or not stat.S_ISREG(sidecar.lstat().st_mode)
        ):
            raise OSError('SQLite sidecar must be a regular file: ' + sidecar.name)

    last_progress = monotonic()
    fewest_remaining = float('inf')

    def check_progress(status, remaining, total):
        nonlocal last_progress, fewest_remaining
        if status == sqlite3.SQLITE_OK and remaining < fewest_remaining:
            last_progress = monotonic()
            fewest_remaining = remaining
        elif status != sqlite3.SQLITE_DONE and monotonic() - last_progress > 15:
            raise TimeoutError('SQLite backup is not making progress: ' + path.name)

    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as source, \
            closing(sqlite3.connect(destination)) as target:
        source.backup(target, pages=128, progress=check_progress, sleep=0.05)
        target.execute('PRAGMA journal_mode=DELETE')
        if target.execute('PRAGMA quick_check').fetchone() != ('ok',):
            raise sqlite3.DatabaseError('SQLite backup integrity check failed: ' + path.name)


def write_group(archive, config_dir, files):
    for relative in sorted(files):
        path = config_dir / relative
        if path.exists() and not is_reparse_point(path) and stat.S_ISREG(path.lstat().st_mode):
            archive.write(path, relative)


def write_config(archive, config_dir, backup_dir, staging, excluded_catalogs):
    # Включаем связанные документы и манифест сети HomeLAN из одного согласованного снимка.
    with json_file_lock(config_dir / 'homelan-documents'), snapshot_lock(config_dir):
        if HOME_HISTORY.name in excluded_catalogs:
            write_group(archive, config_dir, HOME_FILES - {HOME_STATE})
        else:
            history = config_dir / HOME_HISTORY
            if (history.exists() or history.is_symlink()) and is_reparse_point(history):
                raise OSError('HomeLAN history directory must be local')
            write_group(archive, config_dir, HOME_FILES)
        network = config_dir / DIRECTORY
        if network.exists():
            manifest = verify(network)
            paths = [network / name for name in ('manifest.json', *manifest['files'])]
            for directory in sorted({parent for path in paths for parent in path.parents
                                     if parent.is_relative_to(network)}):
                archive.write(directory, directory.relative_to(config_dir))
            for path in paths:
                archive.write(path, path.relative_to(config_dir))

    write_entries(archive, config_dir, config_entries(config_dir, backup_dir, excluded_catalogs), staging)


def module_config_entries(root):
    for current, directories, filenames in os.walk(root, followlinks=False, onerror=raise_walk_error):
        current = Path(current)
        directories[:] = [name for name in sorted(directories)
                          if not name.startswith('.removed-') and not is_reparse_point(current / name)]
        yield current, True
        for name in sorted(filenames):
            path = current / name
            if name.endswith(('.json.tmp', '.json.lock')) or is_sqlite_sidecar(path):
                continue
            if not is_reparse_point(path) and stat.S_ISREG(path.lstat().st_mode):
                yield path, False


def write_entries(archive, config_dir, entries, staging, prefix=Path()):
    database_copy = staging / 'database.sqlite3'
    for path, directory in entries:
        relative = path.relative_to(config_dir)
        archive_name = prefix / relative
        if directory:
            archive.write(path, archive_name)
        elif is_sqlite(path):
            snapshot_sqlite(path, database_copy)
            copymode(path, database_copy)
            archive.write(database_copy, archive_name)
            database_copy.unlink()
        elif path.parent == config_dir and path.name in {'log.txt', 'auth_log.txt'}:
            with json_file_lock(path):
                if is_reparse_point(path):
                    raise OSError('Config file changed to a link during backup: ' + relative.as_posix())
                archive.write(path, archive_name)
        else:
            if is_reparse_point(path):
                raise OSError('Config file changed to a link during backup: ' + relative.as_posix())
            archive.write(path, archive_name)


def backup_file(path):
    match = BACKUP_NAME.fullmatch(path.name)
    if not match:
        return None
    try:
        stamp = datetime.strptime(match[1], BACKUP_STAMP)
        attributes = path.lstat()
    except (FileNotFoundError, ValueError):
        return None
    if stat.S_ISREG(attributes.st_mode) and not getattr(attributes, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return stamp, attributes
    return None


def backup_files(backup_dir):
    try:
        if is_reparse_point(backup_dir):
            raise OSError('Backup directory must be local')
        entries = list(backup_dir.iterdir())
    except FileNotFoundError:
        return []
    files = []
    for path in entries:
        entry = backup_file(path)
        if entry:
            stamp, attributes = entry
            files.append((stamp, attributes.st_mtime_ns, path, attributes.st_size))
    return sorted(files, reverse=True)


def prune_backups(backup_dir, newest, limit):
    previous = [entry for entry in backup_files(backup_dir) if entry[2] != newest]
    for _, _, path, _ in previous[limit - 1:]:
        path.unlink(missing_ok=True)


def install_backup_archive_routes(app, backup_dir):
    def checked_backup(name):
        try:
            if not BACKUP_NAME.fullmatch(name) or is_reparse_point(backup_dir):
                abort(404)
        except FileNotFoundError:
            abort(404)
        path = backup_dir / name
        entry = backup_file(path)
        if entry is None:
            abort(404)
        return path, entry[1]

    @app.get('/api/backups')
    def api_backups():
        files = [dict(name=path.name, date=stamp.isoformat(), size=size)
                 for stamp, _, path, size in backup_files(backup_dir)]
        return jsonify(backups=files)

    @app.get('/api/backups/<name>/download')
    def api_backup_download(name):
        path, expected = checked_backup(name)
        flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
        try:
            stream = os.fdopen(os.open(path, flags), 'rb')
        except FileNotFoundError:
            abort(404)
        try:
            attributes = os.fstat(stream.fileno())
            if not stat.S_ISREG(attributes.st_mode) or not os.path.samestat(attributes, expected):
                abort(404)
            response = send_file(stream, mimetype='application/zip', as_attachment=True,
                                 download_name=name, conditional=False)
            response.content_length = attributes.st_size
            response.headers['X-Content-Type-Options'] = 'nosniff'
            return response
        except Exception:
            stream.close()
            raise

    @app.delete('/api/backups/<name>')
    def api_backup_delete(name):
        checked_backup(name)
        with json_file_lock(backup_dir / 'backup-retention'):
            path, _ = checked_backup(name)
            try:
                path.unlink()
            except FileNotFoundError:
                abort(404)
        g.auth_audit = {'action': 'CONFIG_BACKUP_DELETED', 'target_id': name}
        return jsonify(success=True)


def create_backup(config_dir, backup_dir, *, catalogs=None, modules_config=None, backup_limit=SETTINGS_DEFAULT['backup_limit']):
    if type(backup_limit) is not int or backup_limit < 1:
        raise ValueError('Backup limit must be a positive integer')
    config_dir, backup_dir = Path(config_dir).absolute(), Path(backup_dir).absolute()
    excluded_catalogs = set() if catalogs is None else BACKUP_CATALOGS.keys() - catalogs
    stage = 'prepare_archive'
    try:
        if config_dir == backup_dir:
            raise ValueError('Config backup output must use a separate directory')
        config_dir.mkdir(parents=True, exist_ok=True)
        if is_reparse_point(config_dir) or (
            (backup_dir.exists() or backup_dir.is_symlink()) and is_reparse_point(backup_dir)
        ):
            raise OSError('Config and backup directories must be local')
        backup_dir.mkdir(parents=True, exist_ok=True)
        stage = 'home_network'
        refresh(config_dir, force=True)
        stage = 'write_archive'
        with tempfile.TemporaryDirectory(prefix='.building-', dir=backup_dir) as folder:
            staging = Path(folder)
            temporary = staging / 'config.zip'
            with zipfile.ZipFile(temporary, 'x', compression=zipfile.ZIP_DEFLATED,
                                 compresslevel=1, strict_timestamps=False) as archive:
                temporary.chmod(0o600)
                write_config(archive, config_dir, backup_dir, staging, excluded_catalogs)
                if modules_config is not None:
                    modules = Path(modules_config).absolute()
                    if modules.exists() or modules.is_symlink():
                        if is_reparse_point(modules) or not modules.is_dir():
                            raise OSError('Modules_config должен быть локальным каталогом')
                        write_entries(archive, modules, module_config_entries(modules), staging, Path('Modules_config'))
            stage = 'verify_archive'
            with zipfile.ZipFile(temporary) as archive:
                if archive.testzip() is not None:
                    raise OSError('Config backup verification failed')
            stage = 'publish_archive'
            with json_file_lock(backup_dir / 'backup-retention'):
                stamp = datetime.now().strftime(BACKUP_STAMP) + '-' + uuid4().hex
                target = backup_dir / f'backup-config-{stamp}.zip'
                temporary.rename(target)
                try:
                    prune_backups(backup_dir, target, backup_limit)
                except OSError as error:
                    log_event('hub', 'CONFIG_BACKUP_ROTATION_FAILED',
                              f'exception={type(error).__name__} code={error.errno} level=ERROR')
    except Exception as error:
        if isinstance(error, sqlite3.Error):
            stage = 'sqlite_snapshot'
        code = getattr(error, 'sqlite_errorname', None) or getattr(error, 'errno', None) or '-'
        log_event('hub', 'CONFIG_BACKUP_FAILED', f'stage={stage} exception={type(error).__name__} code={code} level=ERROR')
        error.project_logged = True
        raise
    return target
