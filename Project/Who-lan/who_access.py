"""Проверяем сессию и право каждого действия. При обновлении устройства проверяем действующую регистрацию."""
from flask import abort, g, request

from service_auth import install_service_auth
from service_permissions.wholan import who_permissions_for


NETLAN_READ = {
    'netlan.list_resources': 'netlan_view', 'netlan.details': 'netlan_view',
    'netlan.incidents': 'netlan_view', 'netlan.export': 'netlan_export',
}
NETLAN_WRITE = {
    ('netlan.create', 'POST'): 'netlan_add', ('netlan.edit', 'PUT'): 'netlan_edit',
    ('netlan.remove', 'DELETE'): 'netlan_delete', ('netlan.trace', 'POST'): 'netlan_diagnose',
    ('netlan.clear', 'DELETE'): 'netlan_clear',
}


def require_who_action(action):
    if not who_permissions_for(getattr(g, 'account', None))[action]:
        g.auth_audit = {'action': 'ACCESS_DENIED', 'reason': 'who_permission_required'}
        abort(403)


def install_who_access(app):
    install_service_auth(app, 'wholan', user_endpoints={
        'index', 'api_devices', 'api_device_icons', *NETLAN_READ
    }, user_actions={('api_scan', 'POST'), ('api_ping', 'POST'),
                     ('api_add_subnet', 'POST'),
                     ('api_update_device', 'POST'), ('api_delete_device', 'DELETE'),
                     ('api_restore_device','POST'), ('api_purge_device','DELETE'), *NETLAN_WRITE})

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
        action = action or NETLAN_READ.get(request.endpoint) or NETLAN_WRITE.get((request.endpoint, request.method))
        if action:
            require_who_action(action)
