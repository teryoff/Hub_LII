"""Общая проверка сессий для самостоятельных веб-сервисов."""
from urllib.parse import quote, urlencode, urlsplit

from flask import abort, g, jsonify, redirect, request
from werkzeug.exceptions import NotFound

from account_auth import can_access_service, resolve_session, ADMIN_ONLY_SERVICES
from request_csrf import install_csrf
from auth_logging import install_auth_logging
from config_http import install_config_errors
from service_addresses import SERVICE_IDS, service_url, uses_domain_login
from service_handoffs import begin_login, install_handoff

SESSION_COOKIE = "lan_hub_auth"
AUTH_SERVICES = SERVICE_IDS
CSRF_RETRY_ACTIONS = {
    'musiclan': {('playback_session_api.playback_session', 'PUT')},
    'boardlan': {('stroke', 'POST')},
    'homelan': {('automation.checking', 'POST')},
}


def local_path(value):
    value = str(value or "/")
    try:
        parsed = urlsplit(value)
    except ValueError:
        return "/"
    if (not value.startswith("/") or value.startswith("//") or parsed.netloc
            or parsed.scheme or "\\" in value or any(ord(c) < 32 for c in value)):
        return "/"
    return value


def login_destination(service_id, path):
    path = local_path(path)
    if service_id not in AUTH_SERVICES:
        return path
    return service_url(service_id, path)


def install_service_auth(app, service_id, *, user_endpoints=None, user_actions=(), public_actions=(),
                         protected_endpoints=None, admin_only=False, admin_endpoints=(), admin_permission=None,
                         endpoint_permission=None, before_csrf=None):
    admin_endpoints = frozenset(admin_endpoints)
    if protected_endpoints is not None:
        protected_endpoints = frozenset(protected_endpoints)
        if not admin_only:
            raise ValueError('Scoped service authentication must be admin-only')
    public_actions = frozenset(public_actions)
    install_handoff(app, service_id, SESSION_COOKIE)
    install_auth_logging(app, service_id)
    if service_id in {'drivelan', 'infolan', 'sharelan', 'zimlan', 'notelan', 'wholan', 'camlan', 'ttlan', 'musiclan', 'homelan', 'boardlan', 'photolan', 'chatlan'}:
        install_config_errors(app)
    if service_id not in AUTH_SERVICES and not (service_id == 'musiclan' and protected_endpoints):
        raise ValueError("Service authentication is not enabled for this service")

    def login_url():
        destination = "/"
        if request.endpoint in {"index", "cameras.index"}:
            # request.path уже декодирован. Буквальные символы #/?/% в именах медиа
            # должны остаться частью пути после перехода через вход Hub.
            destination = quote(request.path, safe="/")
            if request.query_string:
                destination += "?" + request.query_string.decode("latin-1")
        query = urlencode({"service": service_id, "next": local_path(destination)})
        return service_url('hub', '/login?' + query)

    @app.before_request
    def require_service_access():
        if request.endpoint == 'hub_login_callback':return None
        if protected_endpoints is not None and request.endpoint not in protected_endpoints:
            return None
        if isinstance(request.routing_exception, NotFound):
            abort(404)
        if request.endpoint in {"static", "favicon", "media_icon"}:
            return None
        if (request.endpoint, request.method) in public_actions:
            return None
        account = resolve_session(request.cookies.get(SESSION_COOKIE, ""))
        if account is None:
            g.auth_audit = {"action": "ACCESS_DENIED", "result": "denied",
                            "reason": "invalid_session" if request.cookies.get(SESSION_COOKIE) else "login_required"}
            destination = redirect(login_url())
            if uses_domain_login(service_id):
                from urllib.parse import parse_qsl
                query = dict(parse_qsl(urlsplit(destination.location).query))
                destination = begin_login(service_id, query)
            if request.path.startswith("/api/"):
                response = jsonify(error="Необходим вход", login_url=destination.location)
                response.status_code = 401
                for cookie in destination.headers.getlist('Set-Cookie'):
                    response.headers.add('Set-Cookie', cookie)
                return response
            return destination
        g.account = account
        # Дополнительные полномочия действуют только в этом сервисе. Общая запись аккаунта сохраняется.
        service_admin = account["is_admin"] or bool(admin_permission and admin_permission(account))
        if (admin_only or service_id in ADMIN_ONLY_SERVICES or request.endpoint in admin_endpoints) and not service_admin:
            g.auth_audit = {"action": "ACCESS_DENIED", "reason": "admin_required"}
            g.service_access_denied = True
            abort(404)
        if not can_access_service(account, service_id):
            g.auth_audit = {"action": "ACCESS_DENIED", "reason": "service_not_allowed"}
            g.service_access_denied = True
            abort(404)
        permitted = endpoint_permission(account, request.endpoint) if endpoint_permission else None
        if permitted is False:
            g.auth_audit = {'action': 'ACCESS_DENIED', 'reason': 'service_action_forbidden'}
            abort(404)
        if not service_admin and permitted is not True and user_endpoints is not None:
            readable = request.endpoint in user_endpoints and request.method in {"GET", "HEAD", "OPTIONS"}
            if not readable and (request.endpoint, request.method) not in user_actions:
                g.auth_audit = {"action": "ACCESS_DENIED", "reason": "admin_required"}
                abort(404)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("Origin")
            if origin and origin.rstrip("/") != request.host_url.rstrip("/"):
                g.auth_audit = {"action": "ORIGIN_REJECTED", "reason": "foreign_origin"}
                return jsonify(error="Запрос с другого сайта запрещён"), 403

    if before_csrf is not None:
        app.before_request(before_csrf)
    csrf_token = install_csrf(app, SESSION_COOKIE, cookie_name=f"lan_{service_id}_csrf",
                 error_template=None, exempt_actions=public_actions,
                 protected_endpoints=protected_endpoints,
                 retry_actions=CSRF_RETRY_ACTIONS.get(service_id, ()))

    @app.after_request
    def prevent_private_cache(response):
        if protected_endpoints is not None and request.endpoint not in protected_endpoints:
            return response
        if getattr(g, "service_access_denied", False):
            response.headers["X-Service-Access"] = "denied"
        if request.endpoint not in {"static", "favicon", "media_icon"} and not getattr(response, '_video_catalog_artwork', False):
            no_transform = 'no-transform' in response.headers.get('Cache-Control', '')
            response.headers["Cache-Control"] = "private, no-store" + (", no-transform" if no_transform else "")
        return response

    return csrf_token
