"""Run a bounded WebSocket on MusicLAN's existing Werkzeug listener."""
from collections import deque
import json
from selectors import DefaultSelector, EVENT_READ
import socket
from threading import Lock
from time import monotonic

from wsproto import ConnectionType, WSConnection
from wsproto.events import AcceptConnection, BytesMessage, CloseConnection, Ping, Pong, TextMessage
from wsproto.utilities import LocalProtocolError, RemoteProtocolError

MAX_MESSAGE = 128 * 1024
MAX_PENDING = 32
PING_INTERVAL = 20


class ConnectSocket:
    def __init__(self, network):
        self.network = network
        self.input, self.signal = socket.socketpair()
        self.input.setblocking(False)
        self.signal.setblocking(False)
        self.protocol = WSConnection(ConnectionType.SERVER)
        self.lock = Lock()
        self.outgoing = deque()
        self.closing = None
        self.fragments = []
        self.size = 0

    def _wake(self):
        try:
            self.signal.send(b"\0")
        except (BlockingIOError, OSError):
            pass

    def push(self, message):
        with self.lock:
            if self.closing is None:
                if len(self.outgoing) < MAX_PENDING:
                    self.outgoing.append(message)
                else:
                    self.closing = 1013
                self._wake()

    def close(self, code):
        with self.lock:
            self.closing = code
            self._wake()

    def _send(self, event):
        self.network.sendall(self.protocol.send(event))

    def _flush(self):
        try:
            self.input.recv(4096)
        except BlockingIOError:
            pass
        with self.lock:
            closing = self.closing
            outgoing = list(self.outgoing)
            self.outgoing.clear()
        if closing is not None:
            self._send(CloseConnection(code=closing))
            return False
        for message in outgoing:
            self._send(TextMessage(data=json.dumps(message, ensure_ascii=True, separators=(",", ":"))))
        return True

    def serve(self, headers, path, on_message, on_tick):
        upgraded = False
        began = monotonic()
        next_ping = began + PING_INTERVAL
        next_tick = began + 1
        last_pong = began
        self.network.settimeout(2)
        self.network.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        selector = DefaultSelector()
        try:
            selector.register(self.network, EVENT_READ)
            selector.register(self.input, EVENT_READ)
            self.protocol.initiate_upgrade_connection(headers, path)
            list(self.protocol.events())
            self._send(AcceptConnection())
            upgraded = True
            while True:
                readable = {key.fileobj for key, _ in selector.select(max(0, next_tick - monotonic()))}
                if self.input in readable and not self._flush():
                    return
                if self.network in readable:
                    data = self.network.recv(16384)
                    if not data:
                        return
                    self.protocol.receive_data(data)
                    for event in self.protocol.events():
                        if isinstance(event, CloseConnection):
                            self._send(event.response())
                            return
                        if isinstance(event, Ping):
                            self._send(event.response())
                        elif isinstance(event, Pong):
                            last_pong = monotonic()
                        elif isinstance(event, BytesMessage):
                            self._send(CloseConnection(code=1003))
                            return
                        elif isinstance(event, TextMessage):
                            self.size += len(event.data.encode("utf-8"))
                            if self.size > MAX_MESSAGE:
                                self._send(CloseConnection(code=1009))
                                return
                            if event.data:
                                self.fragments.append(event.data)
                            if event.message_finished:
                                message = "".join(self.fragments)
                                self.fragments.clear()
                                self.size = 0
                                on_message(message)
                now = monotonic()
                if now >= next_tick:
                    on_tick(now)
                    next_tick = now + 1
                if now >= next_ping:
                    if now - last_pong > 2 * PING_INTERVAL:
                        self._send(CloseConnection(code=1001))
                        return
                    self._send(Ping())
                    next_ping = now + PING_INTERVAL
        except RemoteProtocolError as error:
            if isinstance(error.event_hint, CloseConnection):
                try:
                    self._send(error.event_hint)
                except (OSError, LocalProtocolError):
                    pass
        except (OSError, LocalProtocolError, UnicodeError):
            pass
        finally:
            selector.close()
            if upgraded:
                try:
                    self.network.shutdown(socket.SHUT_WR)
                except OSError:
                    pass
            self.input.close()
            self.signal.close()
