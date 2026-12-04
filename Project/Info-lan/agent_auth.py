"""Регистрация отдельных агентов, подписанные запросы и привязка к имени хоста."""
import hmac
import math
import re
import secrets
import threading
import time

from flask import g, jsonify, request
from account_auth import can_access_service
from common_config import load_named_config, update_named_config
from agent_protocol import body_hash, signature, response_signature

AGENT_ACTIONS = frozenset({("api_metrics", "POST"), ("api_get_command", "GET")})
NONCES = {}
NONCE_LOCK = threading.Lock()
WINDOW_SECONDS = 300


def issue_agent(owner_id):
    agent_id, key = secrets.token_hex(16), secrets.token_hex(32)
    def add(config):
        agents = config.setdefault("agents", {})
        if not isinstance(agents, dict) or len(agents) >= 512:
            raise ValueError("Лимит регистраций агентов достигнут")
        agents[agent_id] = {"key": key, "owner_id": owner_id, "hostname": "",
                            "enabled": True, "created_at": int(time.time())}
    update_named_config("infolan", add)
    return agent_id, key


def remove_agent(agent_id):
    def remove(config):
        config.get("agents", {}).pop(agent_id, None)
    update_named_config("infolan", remove)


def agent_mac(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}", value):
        return ""
    compact = value.replace(":", "")
    return value.upper() if compact != "000000000000" and (int(compact[:2], 16) & 1) == 0 else ""


def valid_metrics(data):
    if not isinstance(data, dict) or set(data) - {"hostname", "timestamp", "os", "cpu", "ram", "network", "gpu", "disks", "uptime_seconds", "disk_io", "mac"}:
        return False
    if "mac" in data and not agent_mac(data["mac"]):
        return False
    def scalar(value):
        return value is None or isinstance(value, str) and len(value) <= 256 or (
            type(value) in {int, float} and abs(value) <= 1e18 and math.isfinite(value))
    if not isinstance(data.get("hostname"), str) or not isinstance(data.get("os", ""), str):
        return False
    if len(data.get("os", "")) > 256 or not scalar(data.get("timestamp")):
        return False
    uptime=data.get('uptime_seconds')
    if uptime is not None and (type(uptime) not in {int,float} or not 0<=uptime<=1e12 or not math.isfinite(uptime)):
        return False
    for name in ("cpu", "ram", "network", "disk_io"):
        part = data.get(name, {})
        if not isinstance(part, dict) or len(part) > 32:
            return False
        for key, value in part.items():
            if key == "per_core" and name == "cpu":
                if not isinstance(value, list) or len(value) > 256 or not all(scalar(v) for v in value):
                    return False
            elif not scalar(value):
                return False
    for name, limit in (("gpu", 32), ("disks", 64)):
        rows = data.get(name, [])
        if not isinstance(rows, list) or len(rows) > limit:
            return False
        if any(not isinstance(row, dict) or len(row) > 32 or not all(scalar(v) for v in row.values()) for row in rows):
            return False
    return True


def bind_hostname(agent_id, hostname):
    if (not isinstance(hostname, str) or not hostname.strip() or len(hostname) > 128
            or hostname != hostname.strip() or hostname.casefold() == "server"
            or any(ord(c) < 32 or c in '/\\' for c in hostname)):
        return False
    accepted = False
    def bind(config):
        nonlocal accepted
        agents = config.get("agents", {})
        agent = agents.get(agent_id)
        if not isinstance(agent, dict) or agent.get("enabled") is not True:
            return
        if agent.get("hostname"):
            accepted = agent["hostname"] == hostname
            return
        if any(isinstance(other, dict) and str(other.get("hostname", "")).casefold() == hostname.casefold()
               for other_id, other in agents.items() if other_id != agent_id):
            return
        agent["hostname"] = hostname
        accepted = True
    update_named_config("infolan", bind)
    return accepted


def install_agent_auth(app):
    @app.before_request
    def authenticate_agent():
        if (request.endpoint, request.method) not in AGENT_ACTIONS:
            return None
        request.max_content_length = 65536
        agent_id = request.headers.get("X-Info-Agent", "")
        timestamp = request.headers.get("X-Info-Time", "")
        nonce = request.headers.get("X-Info-Nonce", "")
        supplied = request.headers.get("X-Info-Signature", "")
        if (not re.fullmatch(r"[0-9a-f]{32}", agent_id) or not re.fullmatch(r"[0-9]{1,12}", timestamp)
                or abs(time.time() - int(timestamp)) > WINDOW_SECONDS
                or not re.fullmatch(r"[0-9a-f]{32}", nonce) or not re.fullmatch(r"[0-9a-f]{64}", supplied)):
            return jsonify(error="Agent authentication required"), 401
        agents = load_named_config("infolan").get("agents", {})
        agent = agents.get(agent_id, {}) if isinstance(agents, dict) else {}
        if not isinstance(agent, dict):
            return jsonify(error="Agent access revoked"), 401
        key = agent.get("key", "")
        owner_id = agent.get("owner_id")
        owner = load_named_config("hub_accounts").get("users", {}).get(owner_id, {}) if isinstance(owner_id, str) else {}
        if (agent.get("enabled") is not True or not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{64}", key)
                or not can_access_service(owner, "infolan")):
            return jsonify(error="Agent access revoked"), 401
        expected = signature(key, request.method, request.path, timestamp, nonce, body_hash(request.get_data()))
        if not hmac.compare_digest(expected, supplied):
            return jsonify(error="Invalid agent signature"), 401
        g.info_agent = {"id": agent_id, "hostname": agent.get("hostname", ""), "key": key, "nonce": nonce}
        with NONCE_LOCK:
            now = time.time()
            for previous in list(NONCES):
                if NONCES[previous] < now - WINDOW_SECONDS:
                    del NONCES[previous]
            if (agent_id, nonce) in NONCES:
                return jsonify(error="Repeated agent request"), 409
            if sum(item[0] == agent_id for item in NONCES) >= 256:
                return jsonify(error="Too many agent requests"), 429
            NONCES[agent_id, nonce] = now
        if request.endpoint == "api_get_command" and (
                not agent.get("hostname") or (request.view_args or {}).get("hostname") != agent["hostname"]):
            return jsonify(error="Agent hostname mismatch"), 403

    @app.after_request
    def sign_agent_response(response):
        agent = getattr(g, "info_agent", None)
        if agent:
            response.headers["X-Info-Response"] = response_signature(
                agent["key"], agent["nonce"], response.status_code, response.get_data())
        return response
