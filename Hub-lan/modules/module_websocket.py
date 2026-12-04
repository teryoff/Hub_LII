"""Ограниченный прокси WebSocket к локальному процессу модуля."""
from selectors import DefaultSelector, EVENT_READ
from socket import create_connection, SHUT_WR
from time import monotonic
from urllib.parse import quote, urlencode

from flask import abort, request, Response
from wsproto import ConnectionType, WSConnection
from wsproto.events import AcceptConnection, BytesMessage, CloseConnection, Ping, Pong, RejectConnection, Request, TextMessage
from wsproto.utilities import LocalProtocolError, RemoteProtocolError


MAX_MESSAGE = 1024 * 1024
IDLE_TIMEOUT = 90


def bridge(downstream, upstream, browser, module, authorized):
    sizes = {browser: 0, module: 0}
    last_activity = monotonic()
    next_check = last_activity

    def forward(protocol, source, peer_protocol, peer):
        nonlocal last_activity
        for event in protocol.events():
            if isinstance(event, Ping):
                source.sendall(protocol.send(event.response()))
            elif isinstance(event, CloseConnection):
                source.sendall(protocol.send(event.response()))
                peer.sendall(peer_protocol.send(CloseConnection(code=event.code, reason=event.reason)))
                return False
            elif isinstance(event, (TextMessage, BytesMessage)):
                sizes[protocol] += len(event.data.encode() if isinstance(event.data, str) else event.data)
                if sizes[protocol] > MAX_MESSAGE:
                    downstream.sendall(browser.send(CloseConnection(code=1009)))
                    return False
                peer.sendall(peer_protocol.send(type(event)(data=event.data, message_finished=event.message_finished)))
                if event.message_finished:
                    sizes[protocol] = 0
            elif not isinstance(event, Pong):
                return False
            last_activity = monotonic()
        return True

    with DefaultSelector() as selector:
        selector.register(downstream, EVENT_READ, (browser, upstream, module))
        selector.register(upstream, EVENT_READ, (module, downstream, browser))
        while True:
            now = monotonic()
            if now - last_activity >= IDLE_TIMEOUT or now >= next_check and not authorized():
                downstream.sendall(browser.send(CloseConnection(code=1008)))
                return
            if now >= next_check:
                next_check = now + 1
            for protocol, source, other, peer in ((browser, downstream, module, upstream), (module, upstream, browser, downstream)):
                if not forward(protocol, source, other, peer):
                    return
            for key, _ in selector.select(1):
                protocol, _, _ = key.data
                data = key.fileobj.recv(16 * 1024)
                if not data:
                    return
                protocol.receive_data(data)


def relay_websocket(port, headers, authorized, *, path=None):
    downstream = request.environ.get('werkzeug.socket')
    if downstream is None:
        abort(503)
    path = quote(path or request.path, safe='/')
    if request.args:
        path += '?' + urlencode(list(request.args.items(multi=True)))
    browser = WSConnection(ConnectionType.SERVER)
    module = WSConnection(ConnectionType.CLIENT)
    upgraded = False
    try:
        browser.initiate_upgrade_connection([(key.encode('ascii'), value.encode('latin-1'))
                                             for key, value in request.headers], path)
        offered = next(iter(browser.events()))
        with create_connection(('127.0.0.1', port), timeout=3) as upstream:
            upstream.sendall(module.send(Request(host=f'127.0.0.1:{port}', target=path,
                subprotocols=offered.subprotocols,
                extra_headers=[(key.encode('ascii'), value.encode('ascii')) for key, value in headers.items()])))
            handshake_until = monotonic() + 4
            while not upgraded and monotonic() < handshake_until:
                data = upstream.recv(16 * 1024)
                if not data:
                    break
                module.receive_data(data)
                events = module.events()
                event = next(events, None)
                if isinstance(event, RejectConnection):
                    abort(502)
                if isinstance(event, AcceptConnection):
                    if not authorized():
                        abort(403)
                    downstream.settimeout(3)
                    downstream.sendall(browser.send(AcceptConnection(subprotocol=event.subprotocol)))
                    upgraded = True
                    bridge(downstream, upstream, browser, module, authorized)
            if not upgraded:
                abort(502)
    except (OSError, LocalProtocolError, RemoteProtocolError, StopIteration, ValueError):
        if not upgraded:
            abort(502)
    finally:
        if upgraded:
            try:
                downstream.shutdown(SHUT_WR)
            except OSError:
                pass
    return Response(status=204)
