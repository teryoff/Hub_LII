"""Административные запросы к работающему локальному MusicLAN без импорта сервиса и сканирования медиатеки."""
import requests
from flask import jsonify, request
from common_config import find_site
from modules.catalog_info import catalog_size_bytes


def install_music_catalog_routes(app):
    @app.route('/api/music/catalog', methods=['GET', 'POST'])
    def music_catalog_admin():
        site = find_site('musiclan')
        if not site or site.get('enabled') is False:
            return jsonify(error='MusicLAN отключён в Hub'), 409
        # Игнорируем адреса клиента, заголовок Host, настройки прокси из окружения и перенаправления.
        url = f"http://127.0.0.1:{int(site['port'])}/api/library/rescan"
        try:
            with requests.Session() as client:
                client.trust_env = False
                client.cookies.set('lan_hub_auth', request.cookies.get('lan_hub_auth', ''),
                                   domain='127.0.0.1', path='/')
                response = client.get(url, timeout=5, allow_redirects=False)
                if response.status_code != 200:
                    return jsonify(error='MusicLAN отклонил запрос. Обновите вход или перезапустите MusicLAN.'), 502
                state = response.json()
                if not isinstance(state, dict):
                    return jsonify(error='Некорректный ответ MusicLAN'), 502
                if request.method == 'POST':
                    token = state.get('csrf_token')
                    if not isinstance(token, str) or len(token) != 64:
                        return jsonify(error='Перезапустите MusicLAN для обновления управления каталогом'), 502
                    response = client.post(url, headers={'X-CSRF-Token': token},
                                           timeout=5, allow_redirects=False)
                    if response.status_code not in {200, 202}:
                        return jsonify(error='MusicLAN отклонил пересканирование каталога'), 502
                    state = response.json()
                if not isinstance(state, dict) or state.get('status') not in {'idle', 'running', 'ready', 'error'}:
                    return jsonify(error='Некорректный ответ MusicLAN'), 502
                result = {key: state[key] for key in
                          ('status', 'tracks', 'folders', 'skipped', 'reused', 'elapsed_seconds') if key in state}
                result['catalog_size_bytes'] = catalog_size_bytes('musiclan')
                return jsonify(result)
        except (requests.RequestException, ValueError):
            # POST мог успеть запустить работу до тайм-аута. Интерфейс проверяет состояние перед повтором.
            return jsonify(error='Нет ответа MusicLAN. Проверьте, что сервис запущен, и обновите состояние.'), 503
