"""Браузерный шлюз модуля на отдельном порту того же адреса."""
from collections import OrderedDict
from html import escape
from html.parser import HTMLParser
from http.client import HTTPConnection, HTTPException
from ipaddress import ip_address
import re
import secrets
from threading import BoundedSemaphore, Lock, Thread
from time import monotonic
from urllib.parse import quote, urlencode, urlsplit

from flask import abort, Flask, redirect, request, Response
from werkzeug.serving import make_server, WSGIRequestHandler

from account_auth import can_access_service, resolve_session
from common_config import find_site, load_named_config
from modules.module_gateway import module_gateway_key, profile_header


MAX_BODY = 16 * 1024 * 1024
LIMIT = 16
SESSION_TTL = 12 * 60 * 60
COOKIE = 'lan_hub_auth'
SAFE = {'GET', 'HEAD', 'OPTIONS'}
METHODS = SAFE | {'POST', 'PUT', 'PATCH', 'DELETE'}
ALLOWED_HEADERS = {'content-type', 'accept', 'range', 'content-language', 'x-requested-with'}
RESPONSE_HEADERS = {'content-type', 'content-disposition', 'content-range', 'accept-ranges'}
URL_ATTRS = {'src', 'href', 'action', 'poster', 'formaction', 'data'}
CSS_PATH = re.compile(r'''((?:url\(\s*|@import\s+)["']?)/(?!/)''', re.IGNORECASE)
listeners = {}
listener_lock = Lock()
SCOPED_LOG_PATH = re.compile(r'(/_hub_scope/)[0-9a-f]{64}')


class GatewayRequestHandler(WSGIRequestHandler):
    def log(self, kind, message, *args):
        safe = SCOPED_LOG_PATH.sub(r'\1[скрыто]', message % args)
        super().log(kind, '%s', safe)


def client_address(port):
    try:
        parts = urlsplit('http://' + request.host)
        address = str(ip_address(parts.hostname))
        if (parts.port or 80) != port:
            abort(421)
    except (ValueError, TypeError):
        abort(421)
    return '[' + address + ']' if ':' in address else address


class Grants:
    def __init__(self):
        self.lock = Lock()
        self.rows = OrderedDict()

    def issue(self, session, remote):
        now = monotonic()
        with self.lock:
            while self.rows and (len(self.rows) >= 512 or next(iter(self.rows.values()))[0] <= now):
                self.rows.popitem(last=False)
            token = secrets.token_hex(32)
            self.rows[token] = (now + SESSION_TTL, session, remote)
        return token

    def scope(self, token, remote):
        with self.lock:
            row = self.rows.get(token)
            return row[1] if row and row[0] > monotonic() and row[2] == remote else None


def routed(path, prefix):
    if path.startswith('/') and not path.startswith('//') and not path.startswith(prefix):
        return prefix + path[1:]
    return path


def scoped_css(source, prefix):
    return CSS_PATH.sub(lambda match: match[1] + prefix, source)


def browser_bootstrap(prefix):
    # Приложение остаётся с непрозрачным origin. Браузерный код не видит cookie IP.
    return '''<script>(() => {
const mount = %s;
const local = new URL(mount, location.href);
function throughGateway(value) {
    const url = new URL(value, document.baseURI);
    if (url.host === local.host && ['http:', 'ws:'].includes(url.protocol)
            && !url.pathname.startsWith(mount)) url.pathname = mount + url.pathname.slice(1);
    return url.href;
}
const originalFetch = window.fetch;
window.fetch = (input, options) => {
    const target = input instanceof Request ? new Request(throughGateway(input.url), input) : throughGateway(input);
    return originalFetch(target, {...options, credentials: 'omit'});
};
const open = XMLHttpRequest.prototype.open;
XMLHttpRequest.prototype.open = function(method, url, ...args) {
    return open.call(this, method, throughGateway(url), ...args);
};
const Socket = window.WebSocket;
window.WebSocket = class extends Socket {
    constructor(url, protocols) { super(throughGateway(url).replace(/^http:/, 'ws:'), protocols); }
};
})();</script>''' % repr(prefix)


class ModuleHTML(HTMLParser):
    def __init__(self, prefix):
        super().__init__(convert_charrefs=False)
        self.prefix = prefix
        self.output = []
        self.in_style = False

    def start(self, tag, attrs, close):
        if tag == 'base':
            return
        fields = []
        for key, value in attrs:
            if value is not None:
                if key in URL_ATTRS:
                    value = routed(value, self.prefix)
                elif key == 'style':
                    value = scoped_css(value, self.prefix)
                fields.append(f' {key}="{escape(value, quote=True)}"')
            else:
                fields.append(' ' + key)
        self.output.append('<' + tag + ''.join(fields) + ('/>' if close else '>'))
        if tag == 'style':
            self.in_style = True

    def handle_starttag(self, tag, attrs):
        self.start(tag, attrs, False)

    def handle_startendtag(self, tag, attrs):
        self.start(tag, attrs, True)

    def handle_endtag(self, tag):
        self.output.append('</' + tag + '>')
        if tag == 'style':
            self.in_style = False

    def handle_data(self, data):
        self.output.append(scoped_css(data, self.prefix) if self.in_style else data)

    def handle_entityref(self, name):
        self.output.append('&' + name + ';')

    def handle_charref(self, name):
        self.output.append('&#' + name + ';')

    def handle_decl(self, decl):
        self.output.append('<!' + decl + '>')


def scope_html(source, prefix, path):
    parser = ModuleHTML(prefix)
    parser.feed(source)
    parser.close()
    document = ''.join(parser.output)
    head = re.search(r'<head(?:\s[^>]*)?>', document, re.IGNORECASE)
    if not head:
        head = re.match(r'\s*<!doctype[^>]*>', document, re.IGNORECASE)
    index = head.end() if head else 0
    base = '<base href="' + escape(prefix + quote(path, safe='/'), quote=True) + '">'
    return document[:index] + base + browser_bootstrap(prefix) + document[index:]


def safe_response(response, origin):
    response.headers['Content-Security-Policy'] = (
        f"sandbox allow-scripts allow-forms; default-src 'none'; script-src {origin} 'unsafe-inline'; "
        f"style-src {origin} 'unsafe-inline'; img-src {origin} data:; font-src {origin}; media-src {origin}; "
        f"connect-src {origin} ws:{origin[5:]}; worker-src 'none'; frame-ancestors 'none'; "
        f"base-uri {origin}; form-action {origin}"
    )
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['Referrer-Policy'] = 'no-referrer'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    if request.headers.get('Origin') == 'null':
        response.headers['Access-Control-Allow-Origin'] = 'null'
        response.headers['Access-Control-Allow-Methods'] = ', '.join(sorted(METHODS))
        response.headers['Access-Control-Allow-Headers'] = ', '.join(sorted(ALLOWED_HEADERS))
    return response


def proxy_http(port, path, prefix, headers):
    if request.content_length is not None and request.content_length > MAX_BODY:
        abort(413)
    request.max_content_length = MAX_BODY
    body = request.get_data() if request.method not in SAFE else None
    headers.update({name: value for name, value in request.headers if name.lower() in ALLOWED_HEADERS})
    target = '/' + quote(path, safe='/')
    if request.args:
        target += '?' + urlencode(list(request.args.items(multi=True)))
    connection = HTTPConnection('127.0.0.1', port, timeout=5)
    try:
        connection.request(request.method, target, body=body, headers=headers)
        upstream = connection.getresponse()
        payload = upstream.read(MAX_BODY + 1)
        if len(payload) > MAX_BODY or upstream.status < 200 or upstream.getheader('Content-Encoding') not in (None, '', 'identity'):
            abort(502)
        content = upstream.getheader('Content-Type', '').split(';', 1)[0].strip().lower()
        if request.method != 'HEAD' and content in {'text/html', 'text/css'} and payload:
            markup = payload.decode('utf-8')
            payload = (scope_html(markup, prefix, path) if content == 'text/html' else scoped_css(markup, prefix)).encode()
        response = Response(payload, upstream.status, content_type='application/octet-stream')
        for key, value in upstream.getheaders():
            if key.lower() in RESPONSE_HEADERS:
                response.headers[key] = value
        location = upstream.getheader('Location')
        if location is not None:
            parsed = urlsplit(location)
            if parsed.scheme or parsed.netloc or '\\' in location or location.startswith('//'):
                abort(502)
            response.headers['Location'] = routed(location, prefix)
        return response
    except (OSError, HTTPException, ValueError):
        abort(502)
    finally:
        connection.close()


def create_gateway(site_id, public_port, backend_port):
    app = Flask(__name__, static_folder=None)
    grants = Grants()
    slots = BoundedSemaphore(LIMIT)

    def profile(session):
        account = resolve_session(session or '')
        site = find_site(site_id)
        info = site.get('hub_module', {}) if site else {}
        if (site and site.get('enabled', True) and site.get('port') == public_port
                and info.get('backend_port') == backend_port and can_access_service(account, site_id)):
            return account, info['release']
        return None

    @app.get('/')
    def open_module():
        host = client_address(public_port)
        session = request.cookies.get(COOKIE, '')
        if profile(session):
            token = grants.issue(session, request.remote_addr)
            response = redirect('/_hub_scope/' + token + '/')
        elif resolve_session(session):
            abort(404)
        else:
            hub_port = load_named_config('settings')['hub']['port']
            response = redirect(f'http://{host}:{hub_port}/module/{site_id}/?gateway=1')
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Cache-Control'] = 'no-store'
        return response

    def scoped(token, path, websocket=False):
        origin = f'http://{client_address(public_port)}:{public_port}'
        session = grants.scope(token, request.remote_addr)
        authorization = profile(session)
        if not authorization:
            if request.method == 'GET' and not websocket and request.headers.get('Sec-Fetch-Mode') == 'navigate':
                return redirect('/')
            abort(401)
        browser_origin = request.headers.get('Origin')
        if browser_origin not in (None, 'null') or (websocket or request.method not in SAFE) and browser_origin != 'null':
            abort(403)
        current, _ = authorization
        headers = {'X-Hub-Module-Key': module_gateway_key(site_id),
                   'X-Hub-Module-Account': profile_header(current), 'X-Hub-Module-Mount': '/',
                   'X-Hub-Module-Csrf': '', 'X-Hub-Module-Origin': origin}
        if request.method == 'OPTIONS' and not websocket:
            return safe_response(Response(status=204), origin)
        if not slots.acquire(blocking=False):
            abort(503)
        try:
            if websocket:
                from modules.module_websocket import relay_websocket
                return relay_websocket(backend_port, headers,
                                       lambda: profile(grants.scope(token, request.remote_addr)) == authorization,
                                       path='/' + path)
            return safe_response(proxy_http(backend_port, path, '/_hub_scope/' + token + '/', headers), origin)
        finally:
            slots.release()

    @app.route('/_hub_scope/<token>/', defaults={'path': ''}, methods=sorted(METHODS))
    @app.route('/_hub_scope/<token>/<path:path>', methods=sorted(METHODS))
    def http(token, path):
        return scoped(token, path)

    @app.get('/_hub_scope/<token>/', defaults={'path': ''}, websocket=True)
    @app.get('/_hub_scope/<token>/<path:path>', websocket=True)
    def websocket(token, path):
        return scoped(token, path, websocket=True)

    return app


def start_gateway(site_id, port, backend):
    with listener_lock:
        if site_id in listeners:
            if listeners[site_id][0] == (port, backend):
                return
            raise RuntimeError('Порт шлюза изменился до остановки модуля')
        address = load_named_config('settings')['hub']['host']
        try:
            server = make_server(address, port, create_gateway(site_id, port, backend), threaded=True,
                                 request_handler=GatewayRequestHandler)
        except SystemExit as error:
            raise RuntimeError('Не удалось открыть внешний порт модуля') from error
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': .15}, name='module-web-' + site_id, daemon=True)
        thread.start()
        listeners[site_id] = (port, backend), server


def stop_gateway(site_id):
    with listener_lock:
        record = listeners.pop(site_id, None)
        if record:
            record[1].shutdown()
            record[1].server_close()


def has_gateway(site_id, port):
    with listener_lock:
        return site_id in listeners and listeners[site_id][0][0] == port
