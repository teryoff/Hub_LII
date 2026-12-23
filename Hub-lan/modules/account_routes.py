from flask import abort, g, jsonify, request
from account_management import create_account, public_accounts, delete_account, update_account_services
from account_management import reset_user_password, set_account_ban
from service_permissions.drivelan import configured_drive_choices
from account_auth import ADMIN_ONLY_SERVICES, account_time_ms
from common_config import load_named_config
from info_telemetry import snapshot
from modules.start_guard import serialize_lifecycle


def access_choices():
    home = load_named_config('homelan_rooms')
    scenarios = load_named_config('homelan_scenarios')
    camera = load_named_config('camlan')
    info = load_named_config('infolan')
    clients = {host.casefold(): host for host in snapshot().get('hosts', {}) if host.casefold() != 'server'}
    clients.update({host.casefold(): row.get('name') or host for host, row in info['clients'].items()
                    if host.casefold() != 'server'})
    return {
        'home_rooms': [{'id': '__unassigned__', 'name': 'Без комнаты'}, *home['rooms']],
        'home_scenarios': [*({'id': row['id'], 'name': row['name']} for row in scenarios['scenarios']),
                           *({'id': row['id'], 'name': (row['published'] or row['draft'])['name']}
                             for row in scenarios['graphs'])],
        'cam_cameras': [{'id': camera['id'], 'name': camera['name']} for camera in camera['ip_cameras']],
        'info_clients': [{'id': host, 'name': name} for host, name in sorted(clients.items())],
    }


def install_account_routes(app):
    @app.before_request
    def capture_audit_target():
        if request.endpoint not in {"account_password", "account_update", "account_delete", "account_ban"}:
            return
        if not (getattr(g, "account", None) or {}).get("is_admin"):
            return
        target_id = (request.view_args or {}).get("user_id")
        g.auth_audit_target = next(
            (account for account in public_accounts()
             if (account.get("user_id") or account.get("id")) == target_id), {})

    @app.post('/api/accounts/<user_id>/password')
    def account_password(user_id):
        if not g.account['is_admin']:
            abort(404)
        try:
            reset_user_password(user_id, request.get_json(silent=True))
        except ValueError as error:
            return jsonify(error=str(error)), 400
        return jsonify(success=True)

    @app.patch('/api/accounts/<user_id>')
    @serialize_lifecycle
    def account_update(user_id):
        if not g.account['is_admin']:
            abort(404)
        try:
            update_account_services(user_id, request.get_json(silent=True))
        except ValueError as error:
            return jsonify(error=str(error)), 400
        return jsonify(success=True)

    @app.delete('/api/accounts/<user_id>')
    def account_delete(user_id):
        if not g.account['is_admin']:
            abort(404)
        try:
            delete_account(user_id)
        except ValueError as error:
            return jsonify(error=str(error)), 400
        return jsonify(success=True)

    @app.route('/api/accounts/<user_id>/ban', methods=['POST', 'DELETE'])
    def account_ban(user_id):
        if not g.account['is_admin']:
            abort(404)
        try:
            ban = set_account_ban(user_id, request.get_json(silent=True), remove=request.method == 'DELETE')
        except ValueError as error:
            return jsonify(error=str(error)), 400
        return jsonify(success=True, ban=ban, server_time_ms=account_time_ms())

    @app.route('/api/accounts', methods=['GET', 'POST'])
    def accounts():
        if not g.account['is_admin']:
            abort(404)
        if request.method == 'GET':
            return jsonify(accounts=public_accounts(), server_time_ms=account_time_ms(),
                           drive_roots=configured_drive_choices(),
                           access_choices=access_choices(),
                           admin_only_services=sorted(ADMIN_ONLY_SERVICES))
        try:
            account = create_account(request.get_json(silent=True))
        except ValueError as error:
            return jsonify(error=str(error)), 400
        return jsonify(success=True, account=account), 201
