"""Административный интерфейс к очереди обновлений Hub."""

import hmac
import os
import secrets
import sqlite3
import sys
from pathlib import Path

from flask import abort, g, jsonify, request

from modules.config_loader import load_settings

UPDATER = Path(__file__).resolve().parents[2] / 'Offline' / 'hub-update'
sys.path.insert(0, str(UPDATER))
try:
    from update_state import ROOT, State, UpdateError, get, local_version, log, put, repository, worker_ready
finally:
    sys.path.pop(0)


def update_in_progress(root=ROOT, *, consider_queue=False):
    state = State(root)
    if not (state.path / 'state.sqlite3').is_file():
        return False
    with state.transaction() as db:
        return bool(get(db, 'transaction') or consider_queue and (get(db, 'job') or {}).get('type') == 'install')


def install_update_routes(app, root=ROOT):
    state = State(root)

    def secured():
        if not g.account['is_admin']:
            abort(404)

    def queue(db, kind, url, **fields):
        if get(db, 'job') or get(db, 'transaction'):
            raise UpdateError('Выполняется другое обновление или требуется восстановление')
        if not worker_ready(db):
            raise UpdateError('Системный процесс обновления недоступен')
        if kind == 'install' and app.extensions.get('hub_modules_busy', lambda: False)():
            raise UpdateError('Дождитесь завершения операции с модулем')
        job = {'id': secrets.token_hex(16), 'type': kind, 'phase': 'queued', 'repository': url, **fields}
        put(db, 'job', job)
        put(db, 'result', None)
        log(db, 'Проверка поставлена в очередь' if kind == 'check' else 'Администратор подтвердил установку ' + url)
        return job

    @app.get('/api/update')
    def api_update_status():
        secured()
        source_error = None
        try:
            url = repository(root)
        except UpdateError as error:
            url, source_error = None, str(error)
        try:
            with state.transaction() as db:
                installed = get(db, 'installed') or {}
                checked = get(db, 'checked') or {}
                previous = get(db, 'installed_source') or get(db, 'first_source')
                job = get(db, 'job') or {}
                result = get(db, 'result')
                transaction = get(db, 'transaction')
                entries = get(db, 'log', [])
                ready = worker_ready(db)
        except (OSError, sqlite3.Error, UpdateError):
            return jsonify(error='Хранилище обновлений недоступно'), 503
        checked_here = url and url == checked.get('repository')
        candidate = None
        if checked_here:
            candidate = {'version': checked['version'], 'sha': checked['sha'], 'id': checked['id'],
                         'files': [{'path': f['path'], 'kind': f['kind']} for f in checked['files']]}
        elif url and url == installed.get('repository'):
            candidate = {'version': installed['version'], 'sha': installed['sha'], 'id': None, 'files': []}
        # Во время транзакции маркер на диске может меняться.
        try:
            marker = transaction['version'] if transaction else local_version(root)
        except (OSError, UpdateError):
            marker = None
        installed_sha = installed.get('sha') if installed.get('version') == marker else None
        return jsonify(repository=url, previous_repository=previous if url and previous != url else None,
                       source_error=source_error, current_version=marker,
                       current_sha=installed_sha or (checked.get('prior') if checked_here and checked['current_version'] == marker else None),
                       sha_from_version=not installed_sha and checked_here and checked.get('certainty') == 'version',
                       candidate=candidate, busy=bool(job), job=job.get('type'), result=result,
                       can_check=bool(url and ready and not job and not transaction), worker_ready=ready,
                       can_install=bool(checked_here and checked.get('allowed') and ready and not job and not transaction),
                       entries=entries, csrf_token=app.extensions['hub_csrf_token']())

    @app.post('/api/update/check')
    def api_update_check():
        secured()
        try:
            url = repository(root)
            with state.transaction(write=True) as db:
                queue(db, 'check', url)
                if get(db, 'first_source') is None:
                    put(db, 'first_source', url)
                put(db, 'checked', None)
        except UpdateError as error:
            return jsonify(error=str(error)), 409
        except (OSError, sqlite3.Error):
            return jsonify(error='Хранилище обновлений недоступно'), 503
        return jsonify(success=True), 202

    @app.post('/api/update/install')
    def api_update_install():
        secured()
        if not request.is_json or request.content_length is None or request.content_length > 4096:
            return jsonify(error='Некорректное подтверждение обновления'), 400
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify(error='Некорректное подтверждение обновления'), 400
        try:
            url = repository(root)
            with state.transaction(write=True) as db:
                checked = get(db, 'checked') or {}
                if (not checked.get('allowed') or data.get('repository') != url or checked.get('repository') != url
                        or data.get('id') != checked['id'] or data.get('sha') != checked['sha']):
                    raise UpdateError('Подтверждённый адрес или SHA устарел. Проверьте обновления ещё раз')
                previous = get(db, 'installed_source') or get(db, 'first_source')
                if previous and previous != url and data.get('sourceChanged') is not True:
                    raise UpdateError('Подтвердите смену источника обновлений')
                queue(db, 'install', url, plan=checked['id'], port=load_settings()['hub']['port'], python=sys.executable)
        except UpdateError as error:
            return jsonify(error=str(error)), 409
        except (OSError, sqlite3.Error):
            return jsonify(error='Хранилище обновлений недоступно'), 503
        return jsonify(success=True), 202

    @app.get('/api/update/health')
    def api_update_health():
        token = request.headers.get('X-Hub-Update-Probe', '')
        if request.remote_addr not in {'127.0.0.1', '::1'} or len(token) != 64 or not token.isascii():
            abort(404)
        try:
            with state.transaction() as db:
                profile = get(db, 'profile') or {}
                active = get(db, 'transaction')
            if active and hmac.compare_digest(profile.get('token') or '', token):
                return jsonify(pid=os.getpid(), version=local_version(root))
        except (OSError, sqlite3.Error, UpdateError):
            pass
        abort(404)
