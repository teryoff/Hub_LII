"""Shared Hub login and per-operation ShareLAN permissions."""
from flask import abort, g, request
from service_auth import install_service_auth
from service_permissions.sharelan import share_permissions_for


def install_share_access(app):
    install_service_auth(app, "sharelan", user_endpoints={
        "index", "api_files", "download_file", "api_delete_policy"
    }, user_actions={("api_upload", "POST"), ("api_delete", "POST")})

    @app.context_processor
    def permissions():
        return {"share_permissions": share_permissions_for(getattr(g, "account", None))}

    @app.before_request
    def check_share_action():
        action = {"download_file": "download", "api_upload": "upload", "api_delete": "delete", "api_delete_policy": "delete"}.get(request.endpoint)
        if action and not share_permissions_for(g.account)[action]:
            g.auth_audit = {"action": "ACCESS_DENIED", "reason": "share_permission_required"}
            abort(404)
