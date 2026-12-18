"""Переходы между сервисами с отдельными локальными DNS-именами."""
import secrets
from urllib.parse import urlencode

from flask import abort, g, redirect, request

from account_auth import can_logout, resolve_session
from account_handoffs import consume, issue, valid_token
from service_addresses import domain_login_origins, domain_mode, request_origin, service_url, uses_domain_login

CALLBACK = '/_hub_auth'
STATE_COOKIE = 'lan_login_state'


def begin_login(query):
    state = request.cookies.get(STATE_COOKIE, '')
    if not valid_token(state):state = secrets.token_hex(32)
    params = {**query, 'state': state, 'return_origin': request_origin()}
    response = redirect(service_url('hub', '/login?' + urlencode(params)))
    response.set_cookie(STATE_COOKIE, state, max_age=300, httponly=True,
                        secure=request.is_secure, samesite='Lax', path='/')
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Referrer-Policy'] = 'no-referrer'
    return response


def finish_login(token, service_id, path, state, return_origin):
    from service_auth import AUTH_SERVICES
    from common_config import load_named_config
    if service_id not in AUTH_SERVICES:
        return None
    settings = load_named_config('settings')
    if not domain_mode(settings) or not settings['domains'].get(service_id):
        return None
    if return_origin:
        if return_origin not in domain_login_origins(service_id, settings) or not valid_token(state):
            abort(400)
        destination = return_origin
    else:
        destination = service_url(service_id)
        if not valid_token(state):
            return redirect(destination + path)
    ticket = issue(token, service_id, destination, path, state)
    if not ticket:abort(403)
    response = redirect(destination + CALLBACK + '?' + urlencode({'ticket':ticket}))
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Referrer-Policy'] = 'no-referrer'
    return response


def install_handoff(app, service_id, session_cookie):
    def denied(reason, status):
        g.auth_audit = {"action": "ACCESS_DENIED", "reason": reason}
        abort(status)

    def callback():
        if not uses_domain_login(service_id):
            denied('handoff_unavailable', 400)
        # Обработчик возврата не должен заменять защищённую киоск-сессию.
        current = resolve_session(request.cookies.get(session_cookie, ''))
        if current and not can_logout(current):
            g.account = current
            denied('logout_disabled', 403)
        result = consume(request.args.get('ticket', ''), service_id,
                         request_origin(), request.cookies.get(STATE_COOKIE, ''))
        if result is None:
            denied('invalid_handoff', 403)
        token, path = result
        try:
            account = resolve_session(token) or {}
        except Exception:
            account = {}  # consume уже проверил сессию и её права.
        g.auth_audit = {"action": "LOGIN_HANDOFF", "user_id": account.get("user_id", ""),
                        "username": account.get("username", "")}
        from service_auth import local_path
        response = redirect(local_path(path))
        response.set_cookie(session_cookie, token, max_age=365*24*60*60, httponly=True,
                            secure=request.is_secure, samesite='Lax', path='/')
        response.delete_cookie(STATE_COOKIE, path='/')
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Referrer-Policy'] = 'no-referrer'
        return response
    app.add_url_rule(CALLBACK, endpoint='hub_login_callback', view_func=callback, methods=['GET'])
