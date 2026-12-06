"""Общая доска с авторизацией через действующие аккаунты Hub."""
from pathlib import Path
import sys
from threading import BoundedSemaphore

from flask import Flask, Response, g, jsonify, render_template, request, stream_with_context

sys.path.append(str(Path(__file__).resolve().parents[2] / 'Common'))
from common_config import get_service_port, get_service_title, install_flask_error_logging
from audit_logging import log_service_started
from service_auth import install_service_auth
from account_access_rules import action_allowed
from schemas.board import MAX_STROKE_WIDTH
from service_links import install_service_links
from drawing_store import BoardGenerationChanged, DrawingStore

SERVICE_ID = 'boardlan'


def create_app(store=None):
    app = Flask(__name__)
    # Необязательная тема из Project/!theme. Для её оформления сайт не зависит от Common.
    try:
        from pathlib import Path as _ThemePath
        _theme_file = _ThemePath(__file__).resolve().parents[1] / '!theme' / 'site.py'
        if _theme_file.is_file():
            from runpy import run_path as _theme_run
            _theme_run(str(_theme_file))['install'](app)
    except Exception as _theme_error:
        app.logger.warning('Optional theme unavailable (%s)', type(_theme_error).__name__)
    # Конец подключения необязательной темы.
    app.json.ensure_ascii = False
    app.config['MAX_CONTENT_LENGTH'] = 256 * 1024
    store = store or DrawingStore()
    stream_slots = BoundedSemaphore(32)
    app.extensions['drawing_store'] = store
    install_service_auth(app, SERVICE_ID)
    install_service_links(app)
    install_flask_error_logging(app, SERVICE_ID)

    @app.get('/')
    def index():
        return render_template('index.html', page_title=get_service_title(SERVICE_ID, 'ОБЩАЯ ДОСКА'),
                               can_draw=action_allowed(g.account, 'board_draw'), max_stroke_width=MAX_STROKE_WIDTH)

    @app.get('/api/board')
    def board():
        return jsonify(store.snapshot())

    @app.post('/api/strokes')
    def stroke():
        if not action_allowed(g.account, 'board_draw'):
            g.auth_audit = {'action': 'ACCESS_DENIED', 'reason': 'board_draw_required'}
            return jsonify(error='Нет права рисовать на общей доске'), 403
        try:
            generation = int(request.headers.get('X-Board-Generation', '0'))
            if generation < 0:
                raise ValueError('Некорректная версия доски')
            saved = store.add(request.get_json(), generation=generation)
        except BoardGenerationChanged as error:
            return jsonify(error=str(error), code='board_reset'), 409
        except ValueError as error:
            return jsonify(error=str(error)), 400
        return jsonify(stroke=saved, generation=generation)

    @app.get('/api/events')
    def events():
        try:
            event_id = request.headers.get('Last-Event-ID')
            if event_id and ':' in event_id:
                generation, cursor = map(int, event_id.split(':'))
            else:
                cursor = int(event_id or request.args.get('after', '0'))
                generation = request.args.get('generation')
                generation = None if generation is None else int(generation)
            if cursor < 0 or (generation is not None and generation < 0):
                raise ValueError
        except ValueError:
            return jsonify(error='Некорректная версия доски'), 400
        if not stream_slots.acquire(blocking=False):
            return jsonify(error='Слишком много подключений к доске'), 503
        response = Response(stream_with_context(store.events(cursor, generation=generation)), mimetype='text/event-stream',
                            headers={'Cache-Control': 'private, no-store, no-transform', 'X-Accel-Buffering': 'no'})
        response.call_on_close(stream_slots.release)
        return response

    @app.errorhandler(404)
    def missing(error):
        if request.path.startswith('/api/'):
            return jsonify(error='Не найдено'), 404
        return render_template('404.html', page_title=get_service_title('boardlan_404', 'СТРАНИЦА НЕ НАЙДЕНА')), 404

    return app


app = create_app()

if __name__ == '__main__':
    port = get_service_port(SERVICE_ID)
    log_service_started(SERVICE_ID, '0.0.0.0', port)
    app.run(host='0.0.0.0', port=port, threaded=True, debug=False)
