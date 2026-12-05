"""Размеры локальных баз и каталогов, отображаемых в настройках Hub."""
from stat import FILE_ATTRIBUTE_REPARSE_POINT, S_ISDIR, S_ISREG

from flask import abort, jsonify
from common_config import CONFIG_DIR


DIRECTORY_CATALOGS = {
    'netlan': ('NETLAN', 'who.png', 'netlan_catalog'),
    'infolan': ('INFOLAN', 'info.png', 'infolan_catalog'),
    'chatlan': ('CHATLAN', 'chat.png', 'chatlan_catalog'),
    'hub': ('HUB', 'hub.ico', 'hub_catalog'),
    'homelan': ('HOMELAN', 'home.png', 'homelan_history'),
}


def catalog_size_bytes(service_id):
    catalog = f'{service_id}_catalog'
    try:
        info = (CONFIG_DIR / catalog / f'{catalog}.sqlite3').stat()
    except OSError:
        return None
    return info.st_size if S_ISREG(info.st_mode) else None


def directory_size_bytes(folder):
    size = 0
    pending = [folder]
    while pending:
        path = pending.pop()
        try:
            info = path.lstat()
            if getattr(info, 'st_file_attributes', 0) & FILE_ATTRIBUTE_REPARSE_POINT:
                continue
            if S_ISDIR(info.st_mode):
                pending.extend(path.iterdir())
            elif S_ISREG(info.st_mode):
                size += info.st_size
        except FileNotFoundError:
            # Файл или папка могли исчезнуть во время записи или обслуживания каталога.
            continue
    return size


def install_directory_catalog_routes(app):
    @app.get('/api/catalogs/<service_id>/size')
    def directory_catalog_size(service_id):
        catalog = DIRECTORY_CATALOGS.get(service_id)
        if catalog is None:
            abort(404)
        try:
            return jsonify(catalog_size_bytes=directory_size_bytes(CONFIG_DIR / catalog[2]))
        except OSError:
            return jsonify(error='Не удалось определить размер каталога'), 503
