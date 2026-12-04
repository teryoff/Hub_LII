"""Общий вход и проверка прав каждого действия перед управлением машинами из InfoLAN."""
from flask import abort, g, request

from service_permissions.infolan import command_allowed, info_permissions_for
from account_access_rules import info_client_allowed
from service_auth import install_service_auth
from agent_auth import AGENT_ACTIONS, install_agent_auth


def install_info_access(app):
    @app.before_request
    def protect_agent_sources():
        if request.endpoint == "static":
            filename = str((request.view_args or {}).get("filename", "")).replace("\\", "/").casefold()
            if any(part in {"агент для компов", "агент для компов.zip"} for part in filename.split("/")):
                abort(404)
    install_agent_auth(app)
    install_service_auth(app, "infolan", user_endpoints={
        "index", "api_devices", "api_clients", "api_disk_health", "api_module_processes"
    }, user_actions={("api_wake", "POST"), ("api_wake_client", "POST"), ("api_set_command", "POST"), ("download_client", "POST"),
                     ("api_add_device", "POST"), ("api_delete_device", "DELETE"), ("api_delete_client", "DELETE")},
        public_actions=AGENT_ACTIONS)

    @app.context_processor
    def action_permissions():
        return {"info_permissions": info_permissions_for(getattr(g, "account", None))}

    @app.before_request
    def check_info_action():
        hostname = (request.view_args or {}).get('hostname')
        if (request.endpoint in {'api_set_command', 'api_delete_client', 'api_wake_client'} and isinstance(hostname, str)
                and not info_client_allowed(g.account, hostname)):
            g.auth_audit = {"action": "ACCESS_DENIED", "reason": "info_client_scope"}
            abort(404)
        actions = {('api_wake', 'POST'): 'wake', ('api_wake_client', 'POST'): 'wake', ('api_add_device', 'POST'): 'wake_add',
                   ('api_delete_device', 'DELETE'): 'wake_delete', ('download_client', 'POST'): 'client_add',
                   ('api_delete_client', 'DELETE'): 'client_delete'}
        action = actions.get((request.endpoint, request.method))
        if (request.endpoint, request.method) == ('api_set_command', 'POST'):
            data = request.get_json(silent=True)
            if not isinstance(data, dict) or data.get("command") not in ("restart", "shutdown"):
                return {"ok": False, "error": "bad_command"}, 400
            if not command_allowed(g.account, (request.view_args or {}).get("hostname"), data["command"]):
                g.auth_audit = {"action": "ACCESS_DENIED", "reason": "info_command_forbidden"}
                abort(404)
            return None
        if action is None:
            return None
        if not info_permissions_for(g.account)[action]:
            g.auth_audit = {"action": "ACCESS_DENIED", "reason": "info_permission_required"}
            abort(404)
