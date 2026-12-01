"""Short-lived device discovery and control for the authenticated web player."""
from dataclasses import dataclass, field
import json
from math import isfinite
import re
from secrets import compare_digest, token_bytes, token_hex
from hmac import digest
from threading import BoundedSemaphore, Lock
from time import monotonic

from flask import Blueprint, abort, g, request

from account_auth import can_access_service, resolve_session
from connect_socket import ConnectSocket
from playback_session import PlaybackSessionNotFound
from service_auth import SESSION_COOKIE

DEVICE_LEASE = 20
MAX_DEVICES = 16
MAX_ACCOUNTS = 128
MAX_COMMANDS = 16
MAX_QUEUE_TRACKS = 20000
MAX_QUEUE_CHUNK = 48
AUTH_INTERVAL = 10
DEVICE_ID = re.compile(r"[0-9a-f]{32}")


class ConnectError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def valid_id(value):
    return isinstance(value, str) and DEVICE_ID.fullmatch(value) is not None


def seconds(value):
    return type(value) in (int, float) and 0 <= value <= 604800 and isfinite(value)


def track_file(value, *, empty=False):
    return isinstance(value, str) and (empty or value) and len(value) <= 2048 and "\x00" not in value


def validated_volume(value):
    if (not isinstance(value, dict) or value.keys() != {"level", "muted"}
            or type(value["level"]) not in (int, float) or not 0 <= value["level"] <= 1
            or type(value["muted"]) is not bool):
        raise ConnectError("Некорректная громкость")
    return dict(value)


def player_state(value):
    keys = {"file", "playing", "running", "position", "duration"}
    if (not isinstance(value, dict) or value.keys() - {"volume", "repeat"} != keys
            or not track_file(value["file"], empty=True)
            or ("repeat" in value and type(value["repeat"]) is not bool)
            or type(value["playing"]) is not bool or type(value["running"]) is not bool
            or (value["running"] and not value["playing"])
            or not seconds(value["position"]) or not seconds(value["duration"])):
        raise ConnectError("Некорректное состояние плеера")
    state = dict(value)
    if state.get("volume") is not None:
        state["volume"] = validated_volume(state["volume"])
    return state


def player_command(value):
    if not isinstance(value, dict):
        raise ConnectError("Некорректная команда плеера")
    kind = value.get("kind")
    if kind in ("play", "pause", "toggle_repeat") and value.keys() == {"kind"}:
        return dict(value)
    if (kind == "step" and value.keys() == {"kind", "step"}
            and type(value["step"]) is int and value["step"] in (-1, 1)):
        return dict(value)
    if kind == "seek" and value.keys() == {"kind", "position"} and seconds(value["position"]):
        return dict(value)
    if kind == "select" and value.keys() == {"kind", "file"} and track_file(value["file"]):
        return dict(value)
    if (kind == "selection" and value.keys() == {"kind", "file", "folder", "selection"}
            and valid_id(value["selection"]) and track_file(value["file"]) and track_file(value["folder"], empty=True)):
        return dict(value)
    raise ConnectError("Некорректная команда плеера")


def queue_chunk(payload):
    offset, total, tracks = (payload.get(key) for key in ("offset", "total", "tracks"))
    if (type(offset) is not int or type(total) is not int or not 0 <= offset <= total <= MAX_QUEUE_TRACKS
            or not isinstance(tracks, list) or len(tracks) > MAX_QUEUE_CHUNK or offset + len(tracks) > total
            or (not tracks and total) or not all(track_file(file) for file in tracks)):
        raise ConnectError("Некорректная очередь треков")
    return {"offset":offset, "total":total, "tracks":tracks}


@dataclass
class Device:
    name: str
    secret: str
    browser: str
    connection: ConnectSocket | None
    desktop_audio: bool = False
    can_control_volume: bool = False
    offline_at: float = 0
    sampled_at: float = 0
    snapshot: dict | None = None
    playback_session: str = ""
    state: dict = field(default_factory=dict)


@dataclass
class Link:
    controller: str
    output: str
    id: str = field(default_factory=lambda: token_hex(16))
    sequence: int = 0
    commands: list = field(default_factory=list)


@dataclass
class Room:
    devices: dict = field(default_factory=dict)
    links: dict = field(default_factory=dict)

    def link(self, device):
        return next((link for link in self.links.values() if device in (link.controller, link.output)), None)

    def browser_busy(self, browser):
        return any(self.devices[link.controller].browser == browser or self.devices[link.output].browser == browser
                   for link in self.links.values())

    def prune(self, now):
        for identity, device in tuple(self.devices.items()):
            if device.connection is None and now - device.offline_at >= DEVICE_LEASE:
                del self.devices[identity]
        for identity, link in tuple(self.links.items()):
            if link.controller not in self.devices or link.output not in self.devices:
                del self.links[identity]


class MusicConnect:
    def __init__(self, clock=monotonic, *, playback_snapshot=None):
        self.clock = clock
        self.lock = Lock()
        self.rooms = {}
        self.ticket_key = token_bytes(32)
        self.playback_snapshot = playback_snapshot

    def playback_ticket(self, account, session_id):
        return digest(self.ticket_key, (account + "\0" + session_id).encode(), "sha256").hex()

    def playback_changed(self, account, state):
        with self.lock:
            room = self.rooms.get(account)
            if room:
                for link in room.links.values():
                    device = room.devices[link.output]
                    if device.connection is not None and device.playback_session == state["session_id"]:
                        device.connection.push({"event":"playback", "link":link.id, "state":state})

    def likes_changed(self, account):
        with self.lock:
            room = self.rooms.get(account)
            if room:
                for device in room.devices.values():
                    if device.connection is not None:
                        device.connection.push({"event":"likes_changed"})

    def _snapshot(self, room, identity):
        link = room.link(identity)
        info = None
        if link:
            controls = identity == link.controller
            peer = room.devices[link.output if controls else link.controller]
            info = {"id":link.id, "role":"controller" if controls else "output",
                    "peer":peer.name, "online":peer.connection is not None}
        device = room.devices[identity]
        return {
            "event":"snapshot",
            "devices":[{"id":key, "name":item.name, "playing":item.state.get("playing", False),
                        "busy":room.browser_busy(item.browser)}
                       for key, item in room.devices.items()
                       if item.connection is not None and item.browser != device.browser],
            "link":info,
        }

    def _send_state(self, room, link):
        output = room.devices[link.output]
        controller = room.devices[link.controller]
        if controller.connection is None or not output.state:
            return
        state = output.state
        elapsed = self.clock() - output.sampled_at if state["running"] else 0
        position = state["position"] + elapsed
        if state["duration"]:
            position = min(position, state["duration"])
        volume = state.get("volume") if output.desktop_audio and controller.can_control_volume else None
        controller.connection.push({"event":"state", "link":link.id,
                                    "state":{**state, "position":position, "volume":volume}})

    def _publish(self, room):
        for identity, device in room.devices.items():
            if device.connection is None:
                continue
            current = self._snapshot(room, identity)
            previous = device.snapshot
            if current != previous:
                device.snapshot = current
                device.connection.push(current)
                link = current["link"]
                if (link and link["role"] == "controller"
                        and (previous is None or previous["link"] != link)):
                    self._send_state(room, room.links[link["id"]])

    def expire(self, account):
        with self.lock:
            room = self.rooms.get(account)
            if room:
                room.prune(self.clock())
                self._publish(room)

    def attach(self, account, connection, payload):
        identity, secret, name, browser = (payload.get(key) for key in ("device", "key", "name", "browser"))
        if not valid_id(identity) or not valid_id(secret) or not valid_id(browser):
            raise ConnectError("Неизвестное устройство")
        if not isinstance(name, str) or not name.strip() or len(name) > 64 or any(ord(char) < 32 for char in name):
            raise ConnectError("Некорректное имя устройства")
        state = player_state(payload.get("state"))
        desktop_audio = payload.get("desktop_audio", False)
        mobile_volume_control = payload.get("mobile_volume_control", False)
        if type(desktop_audio) is not bool or type(mobile_volume_control) is not bool:
            raise ConnectError("Неизвестный тип устройства")
        can_control_volume = desktop_audio or mobile_volume_control
        with self.lock:
            now = self.clock()
            for account_id, room in tuple(self.rooms.items()):
                room.prune(now)
                if not room.devices:
                    del self.rooms[account_id]
            if account not in self.rooms and len(self.rooms) >= MAX_ACCOUNTS:
                raise ConnectError("Слишком много активных устройств", 503)
            room = self.rooms.setdefault(account, Room())
            device = room.devices.get(identity)
            if device is None:
                if len(room.devices) >= MAX_DEVICES:
                    raise ConnectError("Слишком много устройств в аккаунте", 409)
                device = room.devices[identity] = Device(name, secret, browser, connection,
                    desktop_audio=desktop_audio, can_control_volume=can_control_volume)
            elif (not compare_digest(device.secret, secret) or device.browser != browser
                  or device.desktop_audio != desktop_audio or device.can_control_volume != can_control_volume):
                raise ConnectError("Устройство недоступно", 404)
            if device.connection is not None and device.connection is not connection:
                device.connection.close(1008)
            device.connection = connection
            device.snapshot = None
            device.playback_session = ""
            device.state = state
            device.sampled_at = now
            connection.push({"reply":payload["id"], "ok":True})
            self._publish(room)
            link = room.link(identity)
            if link and link.output == identity:
                self._send_state(room, link)
                for command in link.commands:
                    connection.push({"event":"command", "link":link.id, "command":command})
            return identity

    def detach(self, account, identity, connection, *, forget=False):
        with self.lock:
            room = self.rooms.get(account)
            device = room.devices.get(identity) if room else None
            if device and device.connection is connection:
                device.connection = None
                device.offline_at = self.clock()
                if forget:
                    del room.devices[identity]
                room.prune(self.clock())
                self._publish(room)

    def handle(self, account, identity, connection, payload):
        with self.lock:
            room = self.rooms[account]
            device = room.devices[identity]
            if device.connection is not connection:
                raise ConnectError("Устройство уже переподключилось", 409)
            now = self.clock()
            room.prune(now)
            op = payload.get("op")
            link = room.link(identity)
            publish = True
            if op == "connect":
                self.connect(room, identity, payload.get("target"))
            elif op == "command":
                self.command(room, identity, payload)
                publish = False
            elif op == "select_queue":
                output = self.control_output(room, link, identity, payload)
                selection = payload.get("selection")
                if not valid_id(selection):
                    raise ConnectError("Неизвестная очередь треков")
                output.push({"event":"select_queue", "link":link.id,
                             "selection":selection, **queue_chunk(payload)})
                publish = False
            elif op == "volume":
                if not link or link.controller != identity or payload.get("link") != link.id:
                    raise ConnectError("Подключение завершено", 409)
                output = room.devices[link.output]
                if not device.can_control_volume or not output.desktop_audio or output.state.get("volume") is None:
                    raise ConnectError("Устройство воспроизведения не поддерживает управление громкостью", 409)
                if output.connection is None:
                    raise ConnectError("Устройство переподключается", 409)
                output.connection.push({"event":"volume", "link":link.id,
                                        "volume":validated_volume(payload.get("volume"))})
                publish = False
            elif op == "disconnect":
                if link and payload.get("link") == link.id:
                    del room.links[link.id]
            elif op == "presence" and (not link or link.output == identity):
                device.state = player_state(payload.get("state"))
                device.sampled_at = now
            elif op in ("state", "ack", "queue", "observe"):
                if not link or link.output != identity or payload.get("link") != link.id:
                    raise ConnectError("Подключение завершено", 409)
                publish = self._update_output(account, room, device, link, op, payload, now)
            else:
                raise ConnectError("Неизвестная операция")
            if "id" in payload:
                connection.push({"reply":payload["id"], "ok":True})
            if publish:
                self._publish(room)

    def _update_output(self, account, room, device, link, op, payload, now):
        controller = room.devices[link.controller].connection
        if op == "state":
            state = player_state(payload.get("state"))
            changed = state["playing"] != device.state.get("playing")
            device.state = state
            device.sampled_at = now
            self._send_state(room, link)
            return changed
        if op == "ack":
            seq = payload.get("seq")
            failed = payload.get("failed", False)
            if type(seq) is not int or not 0 < seq <= link.sequence or type(failed) is not bool:
                raise ConnectError("Некорректное подтверждение команды")
            if failed and controller and any(item["seq"] == seq for item in link.commands):
                controller.push({"event":"command_error", "link":link.id})
            link.commands = [item for item in link.commands if item["seq"] > seq]
        elif op == "queue":
            if controller is None:
                raise ConnectError("Устройство переподключается", 409)
            controller.push({"event":"queue", "link":link.id, **queue_chunk(payload)})
        elif op == "observe":
            session_id, ticket = payload.get("session"), payload.get("ticket")
            if (not isinstance(session_id, str) or not 0 < len(session_id) <= 128
                    or not isinstance(ticket, str) or len(ticket) != 64 or not ticket.isascii()
                    or not compare_digest(ticket, self.playback_ticket(account, session_id))):
                raise ConnectError("Неизвестная сессия воспроизведения", 403)
            device.playback_session = session_id
            if self.playback_snapshot:
                try:
                    state = self.playback_snapshot(session_id)
                except PlaybackSessionNotFound:
                    raise ConnectError("Сессия воспроизведения недоступна", 409) from None
                device.connection.push({"event":"playback", "link":link.id, "state":state})
        return False

    def connect(self, room, identity, target):
        if not valid_id(target) or target == identity or target not in room.devices:
            raise ConnectError("Устройство недоступно", 404)
        if room.devices[target].connection is None:
            raise ConnectError("Устройство переподключается", 409)
        sender_browser = room.devices[identity].browser
        target_browser = room.devices[target].browser
        if target_browser == sender_browser:
            raise ConnectError("Выберите другой браузер или устройство", 409)
        if room.browser_busy(sender_browser) or room.browser_busy(target_browser):
            raise ConnectError("Устройство уже подключено", 409)
        link = Link(identity, target)
        room.links[link.id] = link

    @staticmethod
    def control_output(room, link, identity, payload):
        if not link or link.controller != identity or payload.get("link") != link.id:
            raise ConnectError("Подключение завершено", 409)
        output = room.devices[link.output].connection
        if output is None:
            raise ConnectError("Устройство переподключается", 409)
        return output

    def command(self, room, identity, payload):
        command = player_command(payload.get("command"))
        link = room.link(identity)
        output = self.control_output(room, link, identity, payload)
        if len(link.commands) >= MAX_COMMANDS:
            raise ConnectError("Устройство не успевает принимать команды", 429)
        link.sequence += 1
        item = {"seq":link.sequence, **command}
        link.commands.append(item)
        output.push({"event":"command", "link":link.id, "command":item})


def create_music_connect_blueprint(manager):
    blueprint = Blueprint("music_connect", __name__)
    slots = BoundedSemaphore(128)

    @blueprint.get("/api/music-connect", websocket=True)
    def exchange():
        if request.headers.get("Origin") not in ("http://" + request.host, "https://" + request.host):
            abort(403)
        network = request.environ.get("werkzeug.socket")
        if network is None or not slots.acquire(blocking=False):
            abort(503)
        account = g.account["user_id"]
        login = request.cookies.get(SESSION_COOKIE, "")
        deadline = monotonic() + 5
        last_auth = monotonic()
        last_message = monotonic()
        budget = 128
        identity = None
        forget = False
        connection = ConnectSocket(network)

        def check_access(now):
            nonlocal last_auth, forget
            last_auth = now
            current = resolve_session(login)
            if current and current["user_id"] == account and can_access_service(current, "musiclan"):
                return True
            forget = True
            connection.close(1008)
            return False

        def on_message(raw):
            nonlocal identity, forget, budget, last_message
            if forget:
                return
            now = monotonic()
            budget = min(128, budget + (now - last_message) * 80) - 1
            last_message = now
            if budget < 0:
                connection.close(1008)
                return
            payload = None
            try:
                payload = json.loads(raw)
                if not isinstance(payload, dict) or ("id" in payload and (
                        type(payload["id"]) is not int or not 0 < payload["id"] < 2**53)):
                    raise ConnectError("Некорректный запрос")
                if identity is None:
                    if payload.get("op") != "hello" or "id" not in payload:
                        raise ConnectError("Сначала подключите устройство")
                    identity = manager.attach(account, connection, payload)
                elif payload.get("op") == "leave":
                    forget = True
                    connection.close(1000)
                elif (payload.get("op") not in ("connect", "command", "select_queue", "volume", "disconnect")
                      or now - last_auth < 0.25 or check_access(now)):
                    manager.handle(account, identity, connection, payload)
            except ConnectError as error:
                reply = payload.get("id") if isinstance(payload, dict) else None
                connection.push({"reply":reply if type(reply) is int else None, "error":str(error)})
            except (ValueError, RecursionError):
                connection.push({"error":"Некорректный JSON"})

        def on_tick(now):
            if identity is None:
                if now >= deadline:
                    connection.close(1008)
                return
            manager.expire(account)
            if now - last_auth >= AUTH_INTERVAL:
                check_access(now)

        try:
            headers = [(name.encode("ascii"), value.encode("latin1")) for name, value in request.headers]
            connection.serve(headers, request.path, on_message, on_tick)
        finally:
            if identity:
                manager.detach(account, identity, connection, forget=forget)
            slots.release()
        return "", 204

    return blueprint


