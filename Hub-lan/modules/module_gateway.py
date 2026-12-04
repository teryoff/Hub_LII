"""Доступ к веб-модулям по сессии Hub, без передачи её cookie приложению."""
import hmac
import json
import os
import secrets
from base64 import urlsafe_b64encode
from http.client import HTTPConnection, HTTPException
from threading import Lock
from time import monotonic
from urllib.parse import quote, urlencode, urlsplit

from flask import abort, g, request, Response, url_for

from account_auth import can_access_service, resolve_session
from common_config import find_site


ENDPOINT = 'open_hub_module'
RESTART_KEY = 'HUB_LII_GATEWAY_REEXEC'
SECRET = bytes.fromhex(os.environ.pop(RESTART_KEY, '')) or secrets.token_bytes(32)
MAX_FORM = 16 * 1024
MAX_RESPONSE = 1024 * 1024
CONTENT_TYPES = {'text/html', 'text/plain', 'text/css', 'application/json'}
CSP = "sandbox allow-forms; default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
FORM_LIFETIME = 300
FORM_LIMIT = 2048


def module_gateway_key(site_id):
    return hmac.digest(SECRET, ('gateway:' + site_id).encode(), 'sha256').hex()


def profile_header(account):
    profile = {'id': account['user_id'], 'name': account['username'], 'is_admin': account['is_admin']}
    return urlsafe_b64encode(json.dumps(profile, ensure_ascii=False).encode()).decode()


def gateway_restart_environment():
    return {**os.environ, RESTART_KEY: SECRET.hex()}


def install_module_gateway(app, is_running, session_cookie):
    pending = {}
    lock = Lock()

    def issue_form(site_id, session):
        token = secrets.token_hex(32)
        now = monotonic()
        with lock:
            while pending:
                oldest = next(iter(pending))
                if len(pending) < FORM_LIMIT and pending[oldest][3] > now:
                    break
                pending.pop(oldest)
            pending[token] = (site_id, session, request.remote_addr, now + FORM_LIFETIME)
        return token

    def accept_form(site_id, values):
        supplied = values.poplist('module_csrf')
        if len(supplied) != 1 or len(supplied[0]) != 64:
            abort(403)
        token = supplied[0]
        cookie = request.cookies.get(session_cookie)
        with lock:
            grant = pending.get(token)
            if (not grant or grant[0] != site_id or grant[2] != request.remote_addr or grant[3] <= monotonic()
                    or (cookie != grant[1] if cookie else request.headers.get('Origin') != 'null')):
                abort(403)
            pending.pop(token)
        return grant[1]

    @app.route('/module/<site_id>/', defaults={'page': ''}, methods=['GET', 'POST'], endpoint=ENDPOINT)
    @app.route('/module/<site_id>/<path:page>', methods=['GET', 'POST'], endpoint=ENDPOINT)
    def open_module(site_id, page):
        body = None
        if request.method == 'POST':
            if request.content_length is None or request.content_length > MAX_FORM:
                abort(413)
            if request.mimetype != 'application/x-www-form-urlencoded':
                abort(415)
            form = request.form.copy()
            session = accept_form(site_id, form)
            g.account = resolve_session(session)
            body = urlencode(list(form.items(multi=True))).encode()
        else:
            session = g.auth_token
        site = find_site(site_id)
        if (not site or not site.get('hub_module', {}).get('hub_auth') or not site.get('enabled', True)
                or not can_access_service(g.account, site_id)):
            abort(404)
        backend = site['hub_module'].get('backend_port')
        if backend and request.method in {'GET', 'HEAD'} and request.args.get('gateway') == '1':
            address = urlsplit(request.host_url).hostname
            host = '[' + address + ']' if ':' in address else address
            from flask import redirect
            return redirect(f'http://{host}:{site["port"]}/')
        if not is_running(site):
            abort(503)
        headers = {
            'X-Hub-Module-Key': module_gateway_key(site_id),
            'X-Hub-Module-Mount': url_for(ENDPOINT, site_id=site_id),
            'X-Hub-Module-Csrf': issue_form(site_id, session) if request.method != 'HEAD' else '',
            'X-Hub-Module-Account': profile_header(g.account),
        }
        if body is not None:
            headers['Content-Type'] = 'application/x-www-form-urlencoded'
        path = '/' + quote(page, safe='/')
        query = urlencode(list(request.args.items(multi=True)))
        if query:
            path += '?' + query
        connection = HTTPConnection('127.0.0.1', backend or site['port'], timeout=3)
        try:
            connection.request(request.method, path, body=body, headers=headers)
            upstream = connection.getresponse()
            if upstream.status == 303 and request.method == 'POST':
                return Response(status=303, headers={'Location': url_for(ENDPOINT, site_id=site_id)})
            content_type = upstream.getheader('Content-Type', '').split(';', 1)[0].strip().lower()
            if not (200 <= upstream.status <= 599) or 300 <= upstream.status < 400 or content_type not in CONTENT_TYPES:
                abort(502)
            payload = upstream.read(MAX_RESPONSE + 1)
            if len(payload) > MAX_RESPONSE:
                abort(502)
            return Response(payload, upstream.status, content_type=content_type + '; charset=utf-8', headers={
                'Content-Security-Policy': CSP,
                'Referrer-Policy': 'no-referrer',
                'X-Content-Type-Options': 'nosniff',
            })
        except (OSError, HTTPException):
            abort(502)
        finally:
            connection.close()
