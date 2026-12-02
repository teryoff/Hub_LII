"""Административные запросы к работающим видеокаталогам. Hub не читает медиатеки."""
import requests
from flask import abort, jsonify, request
from common_config import find_site
from modules.catalog_info import catalog_size_bytes
from video_catalog_store import SERVICES


def install_video_catalog_routes(app):
    @app.route('/api/video/<service_id>/catalog', methods=['GET', 'POST'])
    def video_catalog_admin(service_id):
        if service_id not in SERVICES:
            abort(404)
        site = find_site(service_id)
        if not site or site.get('enabled') is False:
            return jsonify(error='Сервис отключён в Hub'), 409
        url = f"http://127.0.0.1:{int(site['port'])}/api/library/rescan"
        try:
            with requests.Session() as client:
                client.trust_env = False
                client.cookies.set('lan_hub_auth', request.cookies.get('lan_hub_auth', ''), domain='127.0.0.1', path='/')
                response = client.get(url, timeout=5, allow_redirects=False)
                if response.status_code != 200:
                    return jsonify(error='Сервис отклонил запрос состояния каталога'), 502
                state = response.json()
                if not isinstance(state, dict):
                    return jsonify(error='Некорректный ответ сервиса'), 502
                if request.method == 'POST':
                    token = state.get('csrf_token')
                    if not isinstance(token, str) or len(token) != 64:
                        return jsonify(error='Перезапустите сервис для обновления управления каталогом'), 502
                    response = client.post(url, headers={'X-CSRF-Token': token}, timeout=5, allow_redirects=False)
                    if response.status_code not in {200, 202}:
                        return jsonify(error='Сервис отклонил пересканирование'), 502
                    state = response.json()
                if not isinstance(state, dict) or state.get('status') not in {'idle','ready','running','error'}:
                    return jsonify(error='Некорректный ответ сервиса'), 502
                result = {key: state[key] for key in ('status','videos','folders','reused','elapsed_seconds') if key in state}
                result['catalog_size_bytes'] = catalog_size_bytes(service_id)
                return jsonify(result)
        except (requests.RequestException, ValueError):
            return jsonify(error='Нет ответа сервиса. Проверьте запуск и обновите состояние.'), 503
