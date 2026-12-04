"""Общий вход Hub и отдельные права на операции ShareLAN."""
from flask import abort, g, request
from service_auth import install_service_auth
from service_permissions.sharelan import share_permissions_for


def install_share_access(app, prepare_upload):
    @app.context_processor
    def permissions():
        return {"share_permissions": share_permissions_for(getattr(g, "account", None))}

    def check_share_action():
        action = {"download_file": "download", "api_upload": "upload", "api_delete": "delete", "api_delete_policy": "delete"}.get(request.endpoint)
        if action and not share_permissions_for(g.account)[action]:
            g.auth_audit = {"action": "ACCESS_DENIED", "reason": "share_permission_required"}
            abort(404)
        if action == "upload" and request.method == "POST":
            return prepare_upload()

    install_service_auth(app, "sharelan", user_endpoints={
        "index", "api_files", "download_file", "api_delete_policy"
    }, user_actions={("api_upload", "POST"), ("api_delete", "POST")}, before_csrf=check_share_action)
