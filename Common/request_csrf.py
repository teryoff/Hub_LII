"""Подписанные CSRF-токены, привязанные к браузеру и текущей сессии входа."""
import hashlib
import hmac
import secrets

from flask import g, jsonify, render_template, request


def install_csrf(app, session_cookie, cookie_name="lan_hub_csrf", error_template="csrf_error.html",
                 *, exempt_actions=(), protected_endpoints=None, retry_actions=()):
    exempt_actions = frozenset(exempt_actions)
    retry_actions = frozenset(retry_actions)
    # Перезапуск процесса аннулирует формы. Сессии авторизации сохраняются.
    secret = secrets.token_bytes(32)

    def seed():
        value = request.cookies.get(cookie_name, "")
        if len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
            value = getattr(g, "csrf_seed", None) or secrets.token_hex(32)
            g.csrf_seed = value
        return value

    def token():
        payload = seed() + ":" + request.cookies.get(session_cookie, "")
        return hmac.new(secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()

    @app.context_processor
    def template_token():
        return {"csrf_token": token}

    @app.before_request
    def protect_changes():
        if protected_endpoints is not None and request.endpoint not in protected_endpoints:
            return None
        if request.method in {"GET", "HEAD", "OPTIONS"}:
            return None
        if (request.endpoint, request.method) in exempt_actions:
            return None
        supplied = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
        if (len(supplied) == 64 and supplied.isascii()
                and hmac.compare_digest(supplied, token())):
            return None
        message = "Форма устарела или запрос не подтверждён. Обновите страницу и повторите действие."
        g.auth_audit = {"action": "CSRF_REJECTED", "reason": "invalid_csrf" if supplied else "missing_csrf"}
        if request.path.startswith("/api/") or error_template is None:
            data = {"error": message, "code": "csrf_failed"}
            if ((request.endpoint, request.method) in retry_actions and getattr(g, "account", None)
                    and request.headers.get("Origin") == request.host_url.rstrip("/")):
                # Отклонённая операция не запускалась. Повтор разрешён только этим фоновым действиям.
                data["csrf_token"] = token()
            return jsonify(data), 403
        return render_template(error_template, message=message), 403

    @app.after_request
    def remember_seed(response):
        value = getattr(g, "csrf_seed", None)
        if value:
            response.set_cookie(cookie_name, value, httponly=True,
                                secure=request.is_secure, samesite="Lax", path="/")
        return response

    return token
