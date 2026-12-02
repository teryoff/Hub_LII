"""Управление общими журналами через настройки Hub."""
from flask import abort, g, jsonify, request

from auth_logging import AUTH_LOG_FILE
from common_config import LOG_FILE, json_file_lock
from modules.log_reader import MAX_ENTRIES, read_page

LOG_FILES = {"log": LOG_FILE, "auth": AUTH_LOG_FILE}


def install_journal_routes(app):
    @app.get('/api/logs')
    def api_logs():
        if not g.account['is_admin']:
            abort(404)
        kind = request.args.get('kind', 'log')
        if kind not in LOG_FILES:
            return jsonify(error='Неизвестный журнал'), 400
        try:
            before = int(request.args['before']) if 'before' in request.args else None
            limit = int(request.args.get('limit', 50))
            if (before is not None and before < 0) or not 1 <= limit <= MAX_ENTRIES:
                raise ValueError()
        except ValueError:
            return jsonify(error='Неверные параметры страницы журнала'), 400
        try:
            page = read_page(LOG_FILES[kind], kind, before, limit, request.args.get('identity'))
        except OSError:
            return jsonify(error='Журнал недоступен'), 503
        if before is None and request.args.get('signature') == page['signature']:
            return jsonify(changed=False)
        return jsonify(changed=True, **page)

    @app.post('/api/logs/<kind>/clear')
    def api_clear_journal(kind):
        if not g.account['is_admin'] or kind not in LOG_FILES:
            abort(404)
        path = LOG_FILES[kind]
        try:
            with json_file_lock(path):
                try:
                    with path.open('r+b') as journal:
                        journal.truncate(0)
                except FileNotFoundError:
                    pass
        except OSError:
            return jsonify(error='Не удалось очистить журнал'), 503
        g.auth_audit = {'action': 'JOURNAL_CLEARED', 'target_id': kind}
        return jsonify(success=True)
