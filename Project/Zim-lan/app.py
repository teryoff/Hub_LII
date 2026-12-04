"""Чтение ZIM после входа через openZIM непосредственно в приложении."""
from __future__ import annotations
from io import BytesIO
from pathlib import Path
import sys

from flask import Flask, Response, abort, g, jsonify, redirect, render_template, request, send_file, url_for

sys.path.append(str(Path(__file__).resolve().parents[2] / 'Common'))
from audit_logging import install_flask_action_logging, log_service_started
from common_config import get_service_config, get_service_port, get_service_title, install_flask_error_logging
from service_auth import install_service_auth
from service_links import install_service_links
from service_folders import resolve_folder

sys.path.insert(0, str(Path(__file__).resolve().parent))
from zim_library import ZimLibrary, ReaderUnavailable
from zim_content import rewrite_html, rewrite_css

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
SERVICE_ID = 'zimlan'
install_service_links(app)
install_service_auth(app, SERVICE_ID)
install_flask_error_logging(app, SERVICE_ID)
install_flask_action_logging(app, SERVICE_ID)
library = ZimLibrary()


def configured_folder():
    value = get_service_config(SERVICE_ID).get('zim_folder', '').strip()
    return resolve_folder(SERVICE_ID, value)


def zim_files(folder):
    if folder is None:
        return []
    try:
        return sorted((item for item in folder.iterdir() if item.suffix.casefold() == '.zim' and item.is_file()),
                      key=lambda item: item.name.casefold())
    except OSError:
        return []


def catalog(folder):
    return library.sync(zim_files(folder))


def selected_book(book_id, *, sidebar=False):
    folder = configured_folder()
    try:
        if sidebar:
            g.zim_books = catalog(folder)
        elif not library.contains(book_id, folder):
            catalog(folder)
        book = library.book(book_id)
        if sidebar:
            g.zim_books = [book if item['id'] == book_id else item for item in g.zim_books]
        return book
    except KeyError:
        abort(404)
    except (ValueError, ReaderUnavailable):
        abort(503, description='Не удалось открыть ZIM-файл')


@app.get('/favicon.ico')
def favicon():
    return send_file(Path(app.root_path) / 'static/icons/zim.ico')


@app.get('/api/status')
def api_status():
    folder = configured_folder()
    books = catalog(folder)
    available = any(not book['error'] for book in books)
    return jsonify(ready=available, error='' if available else 'Нет доступных ZIM-файлов',
                   folder_configured=folder is not None, files=books)


@app.get('/')
def index():
    books = catalog(configured_folder())
    return render_template('index.html', page_title=get_service_title(SERVICE_ID, 'БИБЛИОТЕКА ZIM'),
                           books=books)


@app.get('/read/<book_id>')
def read_book(book_id):
    return render_reader(book_id, expanded=False)


@app.get('/read/<book_id>/big')
def read_book_expanded(book_id):
    return render_reader(book_id, expanded=True)


def render_reader(book_id, expanded):
    book = selected_book(book_id, sidebar=True)
    path = request.args.get('path', '')
    article_query = request.args.get('query', '')
    try:
        if not path:
            path = library.main(book_id)
    except (KeyError, ValueError):
        return redirect(url_for('search', book=book_id))
    if len(path) > 4096 or '\x00' in path or len(article_query) > 4096 or '\x00' in article_query:
        abort(400)
    content_url = url_for('content', book_id=book_id, path=path)
    if article_query:
        content_url += '?' + article_query
    return render_template('reader.html', page_title=book['title'], book=book,
                           books=g.zim_books, article_path=path,
                           content_url=content_url, expanded=expanded)


@app.get('/search')
def search():
    book_id = request.args.get('book', '')
    book = selected_book(book_id, sidebar=True)
    query = request.args.get('q', '').strip()
    if len(query) > 256:
        abort(400)
    try:
        page = max(0, min(int(request.args.get('page', '0')), 10000))
    except ValueError:
        abort(400)
    result, error = dict(results=[], total=0, mode='none'), ''
    if query:
        try:
            result = library.search(book_id, query, page * 20)
        except (RuntimeError, ValueError):
            error = 'Поиск в этом архиве недоступен'
    return render_template('search.html', page_title='ПОИСК ZIM', book=book, query=query,
                           books=g.zim_books,
                           page=page, result=result, error=error)


def asset_response(book_id, path='', cover=False):
    selected_book(book_id)
    try:
        asset = library.asset(book_id, path, head=request.method == 'HEAD', cover=cover)
    except KeyError:
        abort(404)
    except (RuntimeError, ValueError, OSError):
        abort(503, description='Не удалось прочитать содержимое ZIM')
    if 'redirect' in asset:
        return redirect(url_for('content', book_id=book_id, path=asset['redirect']))
    mime = asset['mimetype'].split(';', 1)[0].lower()
    transformed = mime in {'text/html', 'application/xhtml+xml', 'text/css'} and not cover
    if request.method == 'HEAD' and not transformed:
        response = Response(mimetype=asset['mimetype'])
        response.content_length = asset['size']
        response.set_etag(asset['etag'])
        response.last_modified = asset['modified']
        response.make_conditional(request)
    else:
        if asset['content'] is None:
            asset = library.asset(book_id, path, cover=cover)
        data = asset['content']
        prefix = url_for('content', book_id=book_id, path='')
        if mime in {'text/html', 'application/xhtml+xml'}:
            data = rewrite_html(data, asset['path'], prefix)
        elif mime == 'text/css':
            data = rewrite_css(data.decode('utf-8', errors='replace'), asset['path'], prefix).encode('utf-8')
        response = send_file(BytesIO(data), mimetype=asset['mimetype'], download_name='content',
                             conditional=True, etag=asset['etag'], last_modified=asset['modified'])
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Content-Security-Policy'] = ("sandbox allow-same-origin; default-src 'self' data: blob:; "
        "script-src 'none'; style-src 'self' 'unsafe-inline'; base-uri 'none'; "
        "form-action 'none'; object-src 'none'; frame-ancestors 'self'")
    return response


@app.route('/content/<book_id>/', defaults={'path': ''}, methods=['GET', 'HEAD'])
@app.route('/content/<book_id>/<path:path>', methods=['GET', 'HEAD'])
def content(book_id, path):
    if not path:
        selected_book(book_id)
        try:
            return redirect(url_for('content', book_id=book_id, path=library.main(book_id)))
        except (KeyError, ValueError):
            abort(404)
    return asset_response(book_id, path)


@app.route('/cover/<book_id>', methods=['GET', 'HEAD'])
def cover(book_id):
    return asset_response(book_id, cover=True)


@app.errorhandler(404)
def page_not_found(error):
    return render_template(
        '404.html',
        page_title=get_service_title(f'{SERVICE_ID}_404', 'PAGE NOT FOUND'),
    ), 404


@app.errorhandler(503)
def reader_unavailable(error):
    message = 'Не удалось прочитать содержимое ZIM' if request.endpoint == 'content' else 'Не удалось открыть ZIM-файл'
    if request.endpoint == 'content':
        return render_template('content-error.html', message=message), 503
    return render_template('index.html', page_title=get_service_title(SERVICE_ID, 'БИБЛИОТЕКА ZIM'),
                           books=getattr(g, 'zim_books', []), error=message), 503


if __name__ == '__main__':
    port = get_service_port(SERVICE_ID)
    log_service_started(SERVICE_ID, '0.0.0.0', port)
    app.run(host='0.0.0.0', port=port, threaded=True)
