"""Readable player URLs; media identity and playback storage stay unchanged."""
from pathlib import PurePosixPath

from flask import abort, request
from werkzeug.routing import PathConverter

from video_catalog_scan import path_key


class MediaPageConverter(PathConverter):
    # Do not turn missing API/static/stream endpoints into HTML player pages.
    regex = r'(?!api(?:/|$)|static(?:/|$)|video(?:/|$)|media-icon(?:/|$)|folder-preview(?:/|$)|catalog-preview(?:/|$)|favicon\.ico$)[^/].*?'


def relative_page_path(value):
    if not isinstance(value, str) or not value or value.startswith('/') or '\\' in value:
        abort(404)
    parts = value.split('/')
    if any(part in {'', '.', '..'} or any(ord(c) < 32 for c in part) for part in parts):
        abort(404)
    return '/'.join(parts)


def video_page(library, page_path):
    path = relative_page_path(page_path)
    state = library.ensure()
    row = library.store.get('folder', path_key(path))
    if row:
        return dict(path=row['relative'], folder=row['relative'], file='', mode='list')
    row = library.store.get('video', path_key(path))
    if row:
        folder = str(PurePosixPath(row['relative']).parent)
        return dict(path=row['relative'], folder='' if folder == '.' else folder,
                    file=row['name'], mode='watch')
    if state['status'] == 'running':
        return dict(path=path, pending=True)
    abort(404)


def feed_page(page_path, visible):
    name = relative_page_path(page_path)
    if '/' in name or name not in visible():
        abort(404)
    return dict(path=name, file=name)


def install_media_pages(app, resolver):
    app.url_map.converters['media_page'] = MediaPageConverter
    # Keep endpoint=index so the existing login redirect preserves the complete URL.
    app.add_url_rule('/<media_page:page_path>', endpoint='index', view_func=app.view_functions['index'])

    def resolve_page():
        return resolver(request.args.get('path', ''))
    app.add_url_rule('/api/media-page', endpoint='api_media_page', view_func=resolve_page)
