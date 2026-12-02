"""Необязательное подключение темы для отдельного сайта. Зависимостей от Common и Hub нет."""
from pathlib import Path
import re

from flask import abort, request, send_file

ASSETS = frozenset({'christmas.js', 'christmas.css', 'config.js', 'snow.js', 'garland.js', 'tinsel.js'})
PREFIX = '/__hub_theme__/'
HEAD = re.compile(br'</head\s*>', re.IGNORECASE)


def install(app):
    if app.extensions.get('optional_christmas_theme'):
        return
    folder = Path(__file__).resolve().parent

    def available():
        try:
            return not folder.is_symlink() and all(
                (folder / name).is_file() and not (folder / name).is_symlink()
                for name in ASSETS)
        except OSError:
            return False

    # Обработчик регистрируется до авторизации сервиса. Здесь обслуживаются только публичные
    # файлы оформления. Остальные запросы идут через штатные обработчики сайта.
    @app.before_request
    def optional_theme_asset():
        if not request.path.startswith(PREFIX):
            return None
        name = request.path[len(PREFIX):]
        if name not in ASSETS or not available():
            abort(404)
        if request.method not in ('GET', 'HEAD'):
            abort(405)
        try:
            response = send_file(folder / name,
                mimetype='text/css' if name.endswith('.css') else 'text/javascript',
                conditional=True, max_age=0)
        except OSError:
            abort(404)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response

    @app.after_request
    def optional_theme_html(response):
        if (response.mimetype != 'text/html' or response.status_code in (204, 304)
                or 300 <= response.status_code < 400 or response.is_streamed
                or response.direct_passthrough or response.headers.get('Content-Encoding')
                or 'sandbox' in response.headers.get('Content-Security-Policy', '').lower()
                or 'attachment' in response.headers.get('Content-Disposition', '').lower()
                or request.path.startswith(('/api/', '/static/', PREFIX)) or not available()):
            return response
        try:
            body = response.get_data()
            # Обрабатываем только целые страницы. Фрагменты и исходные HTML-файлы оставляем как есть.
            head = HEAD.search(body)
            if head is None or PREFIX.encode() + b'christmas.js' in body:
                return response
            version = max((folder / name).stat().st_mtime_ns for name in ASSETS)
            tag = ('<script src="' + PREFIX + 'christmas.js?v=' + str(version) + '" defer></script>\n').encode()
            response.set_data(body[:head.start()] + tag + body[head.start():])
            for header in ('ETag', 'Content-MD5'):
                response.headers.pop(header, None)
        except OSError:
            # Сбой необязательного оформления не должен мешать открытию страницы.
            return response
        return response

    app.extensions['optional_christmas_theme'] = True
