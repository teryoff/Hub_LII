"""Пример авторизации, настроек и журнала входов модуля."""
import hmac
import json
import os
import re
from base64 import urlsafe_b64decode
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from flask import abort, Flask, redirect, render_template, request


def create_app(gateway_key, config_dir):
    if not re.fullmatch(r'[0-9a-f]{64}', gateway_key):
        raise ValueError('Запустите TestModule через Hub с поддержкой site.hub_auth')
    app = Flask(__name__, static_folder=None)
    config_dir = Path(config_dir)
    config_file = config_dir / 'config.json'
    accounts_file = config_dir.parent / 'hub_accounts.json'
    log_file = config_dir / 'access.log'
    lock = Lock()

    def save_state(enabled):
        config_dir.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=config_dir) as temporary_dir:
            temporary = Path(temporary_dir) / config_file.name
            temporary.write_text(json.dumps({'enabled': enabled}) + '\n', encoding='utf-8')
            temporary.replace(config_file)

    @app.route('/', methods=['GET', 'POST'])
    def index():
        supplied = request.headers.get('X-Hub-Module-Key', '')
        if not supplied.isascii() or not hmac.compare_digest(supplied, gateway_key):
            abort(401)
        try:
            profile = json.loads(urlsafe_b64decode(request.headers['X-Hub-Module-Account']))
            name, user_id = profile['name'], profile['id']
        except (KeyError, TypeError, ValueError):
            abort(403)
        if not isinstance(name, str) or not 1 <= len(name) <= 128 or not isinstance(user_id, str) or not user_id:
            abort(403)

        try:
            account = json.loads(accounts_file.read_text(encoding='utf-8'))['users'][user_id]
            permissions = account['module_permissions'].get('testmodule', [])
            can_edit = isinstance(permissions, list) and 'edit' in permissions
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            can_edit = False

        with lock:
            if request.method == 'POST':
                if not can_edit:
                    abort(403)
                value = request.form.get('enabled')
                if value not in ('0', '1'):
                    abort(400)
                save_state(int(value))
                return redirect('/', code=303)
            try:
                enabled = json.loads(config_file.read_text(encoding='utf-8'))['enabled']
            except FileNotFoundError:
                enabled = 0
                if request.method == 'GET':
                    save_state(enabled)
            if type(enabled) is not int or enabled not in (0, 1):
                abort(500, 'В config.json поле enabled должно быть числом 0 или 1')
            if request.method == 'GET':
                record = {'time': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                          'user_id': user_id, 'username': name}
                with log_file.open('a', encoding='utf-8') as stream:
                    stream.write(json.dumps(record, ensure_ascii=False) + '\n')
        return render_template('index.html', name=name, enabled=enabled, can_edit=can_edit,
                               csrf=request.headers.get('X-Hub-Module-Csrf'))

    return app


def main():
    app = create_app(os.environ['HUB_LII_MODULE_GATEWAY_KEY'], os.environ['HUB_LII_MODULE_CONFIG_DIR'])
    app.run(host='127.0.0.1', port=int(os.environ['HUB_LII_MODULE_PORT']), debug=False)
