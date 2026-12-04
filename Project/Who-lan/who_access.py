"""Проверяем сессию и право каждого действия. При обновлении устройства проверяем действующую регистрацию."""
from flask import abort, g, request

from service_auth import install_service_auth
from service_permissions.wholan import who_permissions_for


def require_who_action(action):
    if not who_permissions_for(getattr(g, 'account', None))[action]:
        g.auth_audit = {'action': 'ACCESS_DENIED', 'reason': 'who_permission_required'}
        abort(403)


def install_who_access(app):
    install_service_auth(app, 'wholan', user_endpoints={
        'index', 'api_devices', 'api_device_icons'
    }, user_actions={('api_scan', 'POST'), ('api_ping', 'POST'),
                     ('api_add_subnet', 'POST'),
                     ('api_update_device', 'POST'), ('api_delete_device', 'DELETE'),
                     ('api_restore_device','POST'), ('api_purge_device','DELETE')})

    @app.context_processor
    def action_permissions():
        return {'who_permissions': who_permissions_for(getattr(g, 'account', None))}

    @app.before_request
    def check_who_action():
        action = {('api_scan', 'POST'): 'scan', ('api_ping', 'POST'): 'ping',
                  ('api_add_subnet', 'POST'): 'network_add',
                  ('api_delete_device', 'DELETE'): 'delete',
                  ('api_restore_device','POST'):'register',
                  ('api_purge_device','DELETE'):'delete'}.get((request.endpoint, request.method))
        if action:
            require_who_action(action)
