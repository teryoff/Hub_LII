"""Личная обложка альбома лайков в каталоге аккаунта."""
from io import BytesIO
from pathlib import Path
import stat
from tempfile import NamedTemporaryFile
from threading import BoundedSemaphore

from flask import Response, current_app, jsonify, request, send_file
from PIL import Image, ImageOps
from werkzeug.exceptions import RequestEntityTooLarge

from common_config import get_user_config_file
from music_preferences import account
from user_storage import require_active_user, user_storage_lock


MAX_UPLOAD = 8 * 1024**2
MAX_PIXELS = 24_000_000
FORMATS = ('JPEG', 'PNG', 'WEBP')
FILENAME = 'musiclan-liked-cover.webp'
DECODERS = BoundedSemaphore(2)


def limit_cover_upload():
    if request.endpoint == 'favorite_cover' and request.method == 'PUT':
        request.max_content_length = MAX_UPLOAD


def encode_cover(data):
    with Image.open(BytesIO(data), formats=FORMATS) as source:
        if source.width * source.height > MAX_PIXELS:
            raise ValueError('Cover dimensions exceed limit')
        image = ImageOps.exif_transpose(source).convert('RGBA')
        image.thumbnail((600, 600), Image.Resampling.LANCZOS)
        with BytesIO() as output:
            image.save(output, 'WEBP', quality=88)
            return output.getvalue()


def save_cover(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    file = NamedTemporaryFile(dir=path.parent, prefix=f'.{path.stem}-', suffix='.webp.tmp', delete=False)
    staging = Path(file.name)
    try:
        with file:
            file.write(data)
        staging.replace(path)
    finally:
        staging.unlink(missing_ok=True)


def favorite_cover():
    user_id = account()['user_id']
    if request.method == 'PUT':
        if not DECODERS.acquire(blocking=False):
            return jsonify(error='Обложки уже обрабатываются. Повтори загрузку чуть позже.'), 429
        try:
            data = encode_cover(request.get_data(cache=False))
        except RequestEntityTooLarge:
            return jsonify(error='Размер обложки должен быть до 8 МБ.'), 413
        except (OSError, ValueError, Image.DecompressionBombError):
            return jsonify(error='Выбери корректное изображение JPG, PNG или WebP до 24 мегапикселей.'), 400
        finally:
            DECODERS.release()
        with user_storage_lock(user_id):
            require_active_user(user_id)
            path = get_user_config_file(user_id, 'musiclan').with_name(FILENAME)
            save_cover(path, data)
        return jsonify(ok=True)

    with user_storage_lock(user_id):
        require_active_user(user_id)
        path = get_user_config_file(user_id, 'musiclan').with_name(FILENAME)
        try:
            info = path.lstat()
        except FileNotFoundError:
            info = None
        if (info and stat.S_ISREG(info.st_mode)
                and not getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            response = Response(path.read_bytes(), mimetype='image/webp')
        else:
            default = Path(current_app.static_folder) / 'icons/icon/liked-tracks.png'
            response = send_file(default, mimetype='image/png', conditional=False, etag=False)
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response
