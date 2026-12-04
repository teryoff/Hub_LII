"""Вход через Hub с общими аккаунтами и сохраняемыми непрозрачными идентификаторами сессий."""
from urllib.parse import urlsplit
from werkzeug.exceptions import NotFound

from flask import g, jsonify, redirect, render_template, request, url_for, make_response, abort
from common_config import get_service_title
from service_permissions.hub import ENDPOINT_ACTIONS
from account_auth import login_with_password, resolve_session, revoke_session, can_access_service, revoke_all_sessions, can_logout
from modules.login_throttle import LoginThrottle
from modules.project_version import get_project_version
from modules.login_promo import promo_images
from modules.account_routes import install_account_routes
from account_auth import AccountBanned, account_time_ms, verify_admin_password
from modules.csrf import install_csrf
from modules.module_gateway import ENDPOINT as MODULE_GATEWAY
from service_auth import login_destination, ADMIN_ONLY_SERVICES
from auth_logging import install_auth_logging
from config_http import install_config_errors
from service_handoffs import finish_login
COOKIE_NAME = "lan_hub_auth"
COOKIE_AGE = 365 * 24 * 60 * 60


def next_path(value):
    value = str(value or "/")
    try:
        parsed = urlsplit(value)
    except ValueError:
        return "/"
    if (not value.startswith("/") or value.startswith("//") or parsed.netloc
            or parsed.scheme or "\\" in value or any(ord(c) < 32 for c in value)):
        return "/"
    return value


def install_auth(app):
    install_auth_logging(app, "hub")
    install_config_errors(app)
    throttle = LoginThrottle()
    app.extensions["login_throttle"] = throttle

    def attempt_login(address, username, password, *, admin_only=False):
        try:
            token, wait, blocked = throttle.attempt(address, lambda: login_with_password(
                username, password, request.cookies.get(COOKIE_NAME, ""), admin_only=admin_only))
        except AccountBanned as ban:
            return None, 0, False, ban
        return token, wait, blocked, None

    def current_account():
        token = request.cookies.get(COOKIE_NAME, "")
        account = resolve_session(token)
        if account is None:
            return None
        g.auth_token = token
        g.account = account
        return g.account

    @app.before_request
    def require_login():
        if isinstance(request.routing_exception, NotFound):
            abort(404)
        if request.endpoint == "static":
            return None
        if request.endpoint == "api_update_health":
            # Внутренний пробник сам проверяет loopback и одноразовый секрет.
            return None
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("Origin")
            module_form = request.endpoint == MODULE_GATEWAY and origin == 'null'
            if origin and not module_form and origin.rstrip("/") != request.host_url.rstrip("/"):
                current_account()
                g.auth_audit = {"action": "ORIGIN_REJECTED", "reason": "foreign_origin"}
                return jsonify(error="Запрос с другого сайта запрещён"), 403
        if request.endpoint == MODULE_GATEWAY and request.method == 'POST':
            return None  # Шлюз сам проверяет одноразовое подтверждение формы и сессию.
        if request.endpoint in {"login", "music_client_login"}:
            return None
        if current_account():
            if not g.account["is_admin"]:
                action = ENDPOINT_ACTIONS.get(request.endpoint)
                if request.endpoint not in {"index", "api_sites", "api_status", "logout", MODULE_GATEWAY} and action is None:
                    g.auth_audit = {"action": "ACCESS_DENIED", "reason": "admin_required"}
                    abort(404)
                if action is not None and (not g.account["hub_permissions"].get(action)
                        or not can_access_service(g.account, (request.view_args or {}).get("site_id"))):
                    g.auth_audit = {"action": "ACCESS_DENIED", "reason": "service_not_allowed",
                                    "target_id": (request.view_args or {}).get("site_id", "")}
                    abort(404)
            return None
        g.auth_audit = {"action": "ACCESS_DENIED", "result": "denied",
                        "reason": "invalid_session" if request.cookies.get(COOKIE_NAME) else "login_required"}
        if request.path.startswith("/api/"):
            return jsonify(error="Необходим вход", login_url=url_for("login")), 401
        return redirect(url_for("login", next=next_path(request.full_path.rstrip("?"))))

    client_csrf = install_csrf(app, COOKIE_NAME, exempt_actions={(MODULE_GATEWAY, 'POST')})
    app.extensions['hub_csrf_token'] = client_csrf
    install_account_routes(app)

    @app.before_request
    def confirm_admin_action():
        protected = {'api_save_settings', 'api_backup_create', 'restart_hub', 'music_catalog_admin', 'video_catalog_admin',
                     'reset_all_sessions', 'reset_board', 'reset_share', 'accounts', 'account_delete',
                     'account_update', 'account_password', 'account_ban', 'api_clear_journal', 'api_update_install',
                     'api_modules_install', 'api_modules_remove'}
        if request.method in {'GET', 'HEAD', 'OPTIONS'} or request.endpoint not in protected:
            return None
        if not g.account['is_admin']:
            abort(404)
        password = request.headers.get('X-Admin-Password')
        if password is None:
            g.auth_audit = {"action": "ADMIN_CONFIRMATION", "reason": "password_required"}
            return jsonify(error='Подтвердите пароль администратора', code='admin_password_required'), 403
        valid, wait, blocked = throttle.attempt(request.remote_addr or 'unknown',
            lambda: verify_admin_password(g.account['user_id'], password))
        if not valid:
            g.auth_audit = {"action": "ADMIN_CONFIRMATION",
                            "reason": "cooldown" if blocked else "invalid_password", "retry_after": wait}
            return jsonify(error='Повторите через %s сек.' % wait if wait else 'Неверный пароль администратора',
                           code='admin_password_required', retry_after=wait), 429 if wait else 403
        g.auth_audit = {"action": "ADMIN_ACTION", "reason": "password_confirmed"}

    @app.after_request
    def remember_login(response):
        token = getattr(g, "auth_token", None)
        if token:
            response.set_cookie(COOKIE_NAME, token, max_age=COOKIE_AGE,
                                httponly=True, secure=request.is_secure, samesite="Lax", path="/")
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/login", methods=["GET", "POST"])
    def login():
        next_url = next_path(request.values.get("next"))
        service_id = request.values.get("service", "")
        state = request.values.get('state', '')
        destination = login_destination(service_id, next_url)
        account = current_account()
        if account:
            if request.method == "GET":
                return finish_login(g.auth_token, service_id, next_url, state) or redirect(destination if destination != "/login" else "/")
            if not can_logout(account):
                g.auth_audit = {"action": "ACCESS_DENIED", "reason": "logout_disabled"}
                return jsonify(error="Выход и смена аккаунта запрещены администратором"), 403
        error = ""
        username = ""
        admin_only_login = service_id in ADMIN_ONLY_SERVICES
        address = request.remote_addr or "unknown"
        wait = throttle.remaining(address)
        status = 200
        if request.method == "POST":
            username = str(request.form.get("username", "")).strip()
            password = request.form.get("password", "")
            token, wait, blocked, ban = attempt_login(address, username, password, admin_only=admin_only_login)
            if token:
                g.auth_token = token
                account = resolve_session(token) or {}
                g.auth_audit = {"action": "LOGIN", "mode": "admin" if account.get("is_admin") else "user",
                                "user_id": account.get("user_id", ""), "username": account.get("username", ""),
                                "target_id": service_id}
                return finish_login(token, service_id, next_url, state) or redirect(destination if destination != "/login" else "/")
            g.auth_audit = {"action": "LOGIN", "mode": "admin" if admin_only_login else "user",
                            "username": username,
                            "reason": "account_banned" if ban else "cooldown" if blocked else "invalid_credentials",
                            "retry_after": wait, "target_id": service_id}
            if ban:
                expires_at = ban.ban["expires_at_ms"]
                remaining_ms = None if expires_at is None else max(0, expires_at - account_time_ms())
                return render_template("ban.html", page_title=get_service_title("hub_ban", "Ban page"),
                                       remaining_ms=remaining_ms), 403
            error = "" if blocked else "Неверный логин или пароль"
            status = 429 if blocked else 401
        response = make_response(render_template("login.html", error=error, username=username,
                               cooldown=wait,
                               project_version=get_project_version(),
                               promo_images=[url_for('static', filename=name) for name in promo_images(app.static_folder)],
                               next_url=next_url, return_service=service_id, return_state=state,
                               page_title=get_service_title("login", "HUB LOGIN")), status)
        if wait:
            response.headers["Retry-After"] = str(wait)
        return response

    @app.route("/api/client/music/session", methods=["GET", "POST"])
    def music_client_login():
        if request.method == "GET":
            return jsonify(csrf_token=client_csrf())

        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify(error="Ожидается JSON"), 400
        username, password = data.get("username"), data.get("password")
        state = data.get("state", "")
        if (not isinstance(username, str) or not isinstance(password, str)
                or not 1 <= len(username.strip()) <= 512 or not 1 <= len(password) <= 1024
                or not isinstance(state, str) or len(state) > 64):
            return jsonify(error="Проверь логин и пароль"), 400
        account = current_account()
        if account and not can_logout(account):
            return jsonify(error="Смена этой учётной записи запрещена"), 403
        token, wait, blocked, ban = attempt_login(request.remote_addr or "unknown", username.strip(), password)
        if ban:
            g.auth_audit = {"action": "LOGIN", "mode": "user", "username": username.strip(),
                            "reason": "account_banned", "target_id": "musiclan"}
            return jsonify(error=str(ban), code="account_banned", expires_at_ms=ban.ban['expires_at_ms']), 403
        if not token:
            g.auth_audit = {"action": "LOGIN", "mode": "user", "username": username.strip(),
                            "reason": "cooldown" if blocked else "invalid_credentials",
                            "retry_after": wait, "target_id": "musiclan"}
            response = jsonify(error="Слишком много попыток входа" if blocked else "Неверный логин или пароль",
                               retry_after=wait)
            if wait:
                response.headers["Retry-After"] = str(wait)
            return response, 429 if blocked else 401
        account = resolve_session(token)
        if not can_access_service(account, "musiclan"):
            revoke_session(token)
            g.auth_token = None
            g.auth_audit = {"action": "ACCESS_DENIED", "reason": "service_not_allowed", "target_id": "musiclan"}
            return jsonify(error="Нет доступа к MusicLAN"), 403
        g.auth_token = token
        g.account = account
        g.auth_audit = {"action": "LOGIN", "mode": "admin" if account["is_admin"] else "user",
                        "user_id": account["user_id"], "username": account["username"], "target_id": "musiclan"}
        handoff = finish_login(token, "musiclan", "/", state)
        return jsonify(ok=True, handoff=handoff.location if handoff else None)

    @app.post("/api/sessions/reset")
    def reset_all_sessions():
        if not g.account["is_admin"]:
            abort(404)
        revoke_all_sessions()
        g.auth_audit = {"action": "ALL_SESSIONS_REVOKED"}
        g.auth_token = None
        response = jsonify(success=True, login_url=url_for("login"))
        response.delete_cookie(COOKIE_NAME, path="/", httponly=True,
                               secure=request.is_secure, samesite="Lax")
        return response

    @app.post("/logout")
    def logout():
        if not can_logout(g.account):
            g.auth_audit = {"action": "ACCESS_DENIED", "reason": "logout_disabled"}
            return jsonify(error="Выход запрещён администратором"), 403
        token = request.cookies.get(COOKIE_NAME, "")
        revoke_session(token)
        g.auth_audit = {"action": "LOGOUT"}
        g.auth_token = None
        response = redirect(url_for("login"))
        response.delete_cookie(COOKIE_NAME, path="/", httponly=True,
                               secure=request.is_secure, samesite="Lax")
        return response
