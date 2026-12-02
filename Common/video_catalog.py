"""Просмотр по каталогу и фоновое пересканирование в трёх видеосервисах."""
from pathlib import Path
import re
from threading import Lock, Thread
from time import monotonic

from flask import abort, request, send_file, url_for
from common_config import CONFIG_DIR
from audit_logging import log_event
from video_catalog_store import SERVICES, VideoCatalogStore
from video_catalog_scan import path_key, scan_catalog


class VideoLibrary:
    def __init__(self, service, roots, configuration, tools, sort_names, sort_items):
        if service not in SERVICES:
            raise ValueError('Unknown video service')
        self.service, self.roots, self.configuration = service, roots, configuration
        self.tools, self.sort_names, self.sort_items = tools, sort_names, sort_items
        self.store = VideoCatalogStore(CONFIG_DIR / (service + '_catalog'))
        self.lock, self.thread, self.attempted = Lock(), None, None
        self.state = dict(status='idle', reused=0, elapsed_seconds=0)

    def signature(self):
        roots, hidden = self.configuration()
        return [[str(path) for path in roots], [str(path) for path in hidden]]

    def snapshot(self):
        with self.lock:
            state = dict(self.state)
        counts = self.store.counts()
        return dict(state, videos=counts.get('video', 0), folders=counts.get('folder', 0))

    def start(self):
        with self.lock:
            if self.state['status'] == 'running':
                return False
            signature = self.signature()
            self.attempted = signature
            self.state.update(status='running')
            self.thread = Thread(target=self._scan, args=(signature,), daemon=True,
                                 name=self.service + '-catalog')
            self.thread.start()
            return True

    def _scan(self, signature):
        started = monotonic()
        try:
            entries, reused = scan_catalog(self.store, self.roots(), self.configuration()[1], *self.tools())
            self.store.publish(entries, signature)
            retained = {row['preview'] for row in entries if row['preview']}
            try:
                cached = tuple((self.store.directory / 'previews').iterdir())
            except OSError:
                cached = ()
            for path in cached:
                if re.fullmatch(r'[a-f0-9]{64}\.(jpg|png)', path.name) and path.name not in retained:
                    try:
                        path.unlink()
                    except OSError:
                        pass
            with self.lock:
                self.state.update(status='ready', reused=reused, elapsed_seconds=round(monotonic()-started, 2))
        except Exception as error:
            with self.lock:
                self.state.update(status='error')
            log_event(self.service, 'CATALOG_SCAN_ERROR', f'{type(error).__name__}: {error}', 'local')

    def ensure(self):
        signature = self.signature()
        if self.store.signature() != signature and self.attempted != signature:
            self.start()
        return self.snapshot()

    def preview_url(self, row):
        return url_for('catalog_preview', name=row['preview']) if row['preview'] else ''

    def folder_item(self, row):
        return dict(type='folder', name=row['name'], title=row['name'].replace('_', ' '),
                    path=row['relative'], preview_url=self.preview_url(row))

    def video_item(self, row):
        seconds = row['duration']
        total = round(seconds) if seconds else 0
        duration = (f'{total//3600}:{total//60%60:02d}:{total%60:02d}' if total >= 3600 else
                    f'{total//60}:{total%60:02d}') if total else None
        size = float(row['size'])
        for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
            if size < 1024 or unit == 'TB':
                break
            size /= 1024
        size_label = f'{int(size)} B' if unit == 'B' else f'{size:.1f} {unit}'
        return dict(type='video', name=row['name'], title=Path(row['name']).stem.replace('_', ' '),
            folder=Path(row['relative']).parent.as_posix(), extension=Path(row['name']).suffix.lstrip('.').upper(),
            size_bytes=row['size'], size_label=size_label, modified_ns=row['modified_ns'],
            duration_seconds=seconds, duration_label=duration, duration_available=bool(seconds),
            preview_url=self.preview_url(row), server_preview=True)

    def folders(self):
        state = self.ensure()
        rows = self.store.entries('')
        rows = self.sort_items(rows, lambda row: row['name'])
        return dict(folders=[row['name'] for row in rows], folder_items=[self.folder_item(row) for row in rows],
                    default_preview_url='', catalog=state)

    def browse(self, folder):
        state = self.ensure()
        key = path_key(folder)
        if not self.store.get('folder', key):
            abort(404)
        rows = self.sort_items(self.store.entries(key), lambda row: row['name'])
        folders = [row for row in rows if row['kind'] == 'folder']
        videos = [row for row in rows if row['kind'] == 'video']
        return dict(folders=[row['name'] for row in folders], episodes=[row['name'] for row in videos],
            folder_items=[self.folder_item(row) for row in folders],
            episode_items=[self.video_item(row) for row in videos], catalog=state,
            default_preview_url='')

    def metadata(self, folder, episode):
        self.ensure()
        row = self.store.get('video', path_key(folder + '/' + episode))
        if row is None:
            abort(404)
        return self.video_item(row)

    def search(self):
        query = request.args.get('q', '').strip()
        try:
            offset = int(request.args.get('offset', '0'))
            limit = int(request.args.get('limit', '120'))
        except ValueError:
            return dict(error='Некорректные параметры поиска'), 400
        if len(query) > 200 or not 0 <= offset <= 2**31 - 1 or not 1 <= limit <= 400:
            return dict(error='Некорректные параметры поиска'), 400
        rows, total = self.store.search(query, offset, limit)
        return dict(episode_items=[self.video_item(row) for row in rows], total=total,
                    offset=offset, has_more=offset + len(rows) < total, query=query)

    def folder_preview(self, folder):
        self.ensure()
        row = self.store.get('folder', path_key(folder))
        if row is None or not row['preview']:
            abort(404)
        return self.preview(row['preview'])

    def preview(self, name):
        if Path(name).name != name or len(name) != 68 or not name.endswith(('.png', '.jpg')):
            abort(404)
        path = self.store.directory / 'previews' / name
        if not path.is_file():
            abort(404)
        response = send_file(path, conditional=True, max_age=31536000)
        # Общая авторизация позже добавляет no-store. Метку неизменяемого ресурса ставим только для доступных после входа обложек.
        response._video_catalog_artwork = True
        response.headers['Cache-Control'] = 'private, max-age=31536000, immutable'
        return response

    def install(self, app, csrf_token):
        app.add_url_rule('/catalog-preview/<name>', 'catalog_preview', self.preview)
        app.add_url_rule('/api/search', 'api_video_search', self.search)
        def rescan():
            if request.method == 'POST':
                started = self.start()
                return self.snapshot(), 202 if started else 200
            state = self.snapshot()
            if state['status'] == 'idle' and self.store.signature() is not None:
                state['status'] = 'ready'
            return dict(state, csrf_token=csrf_token())
        app.add_url_rule('/api/library/rescan', 'api_video_library_rescan', rescan, methods=['GET', 'POST'])
