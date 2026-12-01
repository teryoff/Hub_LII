from __future__ import annotations

import os
from pathlib import Path
from threading import Lock
from typing import Any

from common_config import write_log


_START_LOCK = Lock()
_STARTED = set()
_SECRET_PARTS = (
    "authorization",
    "cookie",
    "password",
    "private_key",
    "preshared_key",
    "secret",
    "token",
)


def _choice(source: str, truthy: str, falsy: str) -> dict[str, str]:
    return {"source": source, "truthy": truthy, "falsy": falsy}


SERVICE_ACTION_RULES: dict[str, dict[tuple[str, str], dict[str, Any]]] = {
    "hub": {},
    "infolan": {
        ("POST", "api_add_device"): {
            "action": "WAKE_DEVICE_ADDED",
            "fields": {"result": "response:ok"},
        },
        ("DELETE", "api_delete_client"): {
            "action": "INFO_CLIENT_DELETED",
            "fields": {"target": "path:hostname", "result": "response:ok"},
        },
        ("POST", "api_wake"): {
            "action": "WAKE_REQUEST",
            "failure_action": "WAKE_REQUEST",
            "fields": {"target": "path:device_name", "result": "response:ok"},
        },
    },
    "camlan": {
        ("POST", "camera_mode"): {
            "action": "CAMERA_MODE_CHANGED",
            "fields": {"camera_id": "path:camera_id", "mode": "response:mode"},
        },
        ("POST", "camera_restart"): {
            "action": "CAMERA_RESTART",
            "fields": {"camera_id": "path:camera_id"},
        },
        ("POST", "rescan"): {
            "action": "CAMERA_RESCAN",
            "success_source": "response:started",
        },
        ("PUT", "edit_local_camera"): {
            "action": "LOCAL_CAMERA_UPDATED",
            "fields": {"camera_id": "path:camera_id", "fields": "json_keys"},
        },
        ("PUT", "save_general"): {
            "action": "CAMERA_CONFIG_CHANGED",
            "fields": {"fields": "json_keys"},
        },
        ("POST", "add_ip_camera"): {
            "action": "IP_CAMERA_ADDED",
            "fields": {"camera_id": "response:camera.id"},
        },
        ("PUT", "edit_ip_camera"): {
            "action": "IP_CAMERA_UPDATED",
            "fields": {"camera_id": "path:camera_id", "fields": "json_keys"},
        },
        ("DELETE", "remove_ip_camera"): {
            "action": "IP_CAMERA_DELETED",
            "fields": {"camera_id": "path:camera_id"},
        },
    },
    "logslan": {},
    "musiclan": {
        ("POST", "dislike"): {
            "action": "BLACKLIST_ADDED",
            "fields": {"file": "json:track"},
        },
        ("POST", "like"): {
            "action": "LIKE_SET",
            "fields": {"track_id": "json:track_id", "file": "json:track"},
        },
        ("POST", "unlike"): {
            "action": "LIKE_REMOVED",
            "fields": {"track_id": "json:track_id", "file": "json:track"},
        },
        ("POST", "api_like_shortcuts"): {
            "action": _choice("response:liked", "SHORTCUT_LIKE_SET", "SHORTCUT_LIKE_REMOVED"),
            "fields": {"type": "json:type", "id": "json:id"},
        },
        ("POST", "save_equalizer"): {
            "action": "EQUALIZER_CHANGED",
            "fields": {"fields": "json_keys"},
        },
    },
    "wholan": {
        ("POST", "api_ping"): {
            "action": "PING_STOPPED",
            "failure_action": "PING_FAILED",
            "fields": {
                "ip": "json:ip",
                "status": "response:status",
                "reachable": "response:reachable",
                "duration_ms": "response:duration_ms",
            },
        },
        ("POST", "api_update_device"): {
            "action": "DEVICE_SAVED",
            "fields": {"ip": "json:ip", "name": "json:name"},
        },
        ("DELETE", "api_delete_device"): {
            "action": "UNREGISTERED_DEVICE_DELETED",
            "fields": {"ip": "json:ip", "mac": "json:mac"},
        },
    },
    "sharelan": {
        ("POST", "api_upload"): {
            "action": "FILE_UPLOADED",
            "success_source": "response:success",
            "fields": {"name": "file:file.name", "size": "file:file.size",
                       "storage_code": "response:code"},
        },
        ("POST", "api_delete"): {
            "action": "FILE_DELETED",
            "fields": {"name": "json:name", "disposition": "response:disposition", "actor": "account:user_id"},
        },
        ("GET", "download_file"): {
            "success": False,
            "failure_action": "DOWNLOAD_FAILED",
            "fields": {"name": "path:filename"},
        },
    },
    "notelan": {
        ("POST", "api_create_note"): {
            "action": "CREATE_NOTE",
            "fields": {"note_id": "response:id", "title": "response:title"},
        },
        ("PUT", "api_update_note"): {
            "action": "SAVE_NOTE",
            "fields": {"note_id": "path:note_id", "title": "response:title"},
        },
        ("DELETE", "api_delete_note"): {
            "action": "DELETE_NOTE",
            "fields": {"note_id": "path:note_id"},
        },
    },
    "financelan": {
        ("POST", "api_create_transaction"): {
            "action": "ADD_TRANSACTION",
            "fields": {"type": "json:type", "amount": "json:amount", "category": "json:category"},
        },
        ("PUT", "api_update_transaction"): {
            "action": "UPDATE_TRANSACTION",
            "fields": {"id": "path:transaction_id", "amount": "json:amount", "category": "json:category"},
        },
        ("DELETE", "api_delete_transaction"): {
            "action": "DELETE_TRANSACTION",
            "fields": {"id": "path:transaction_id"},
        },
        ("POST", "api_create_loan"): {
            "action": "ADD_LOAN",
            "fields": {"type": "json:type", "amount": "json:principal"},
        },
        ("PUT", "api_update_loan"): {
            "action": "UPDATE_LOAN",
            "fields": {"id": "path:loan_id", "amount": "json:principal"},
        },
        ("POST", "api_add_loan_payment"): {
            "action": "PAY_LOAN",
            "fields": {"id": "path:loan_id", "amount": "json:amount"},
        },
        ("DELETE", "api_delete_loan"): {
            "action": "DELETE_LOAN",
            "fields": {"id": "path:loan_id"},
        },
        ("POST", "api_import"): {
            "action": "IMPORT_BANK_FILE",
            "fields": {"name": "file:file.name", "imported": "response:imported", "skipped": "response:skipped_duplicates"},
        },
        ("GET", "export_json"): {"action": "EXPORT_JSON"},
        ("GET", "export_csv"): {"action": "EXPORT_CSV"},
    },
    "animelan": {
        ("GET", "api_browse"): {
            "success": False,
            "failure_min_status": 500,
            "failure_action": "BROWSE_FAILED",
            "fields": {"folder": "path:folder"},
        },
    },
    "filmlan": {
        ("GET", "api_browse"): {
            "success": False,
            "failure_min_status": 500,
            "failure_action": "BROWSE_FAILED",
            "fields": {"folder": "path:folder"},
        },
    },
    "youtubelan": {
        ("GET", "api_browse"): {
            "success": False,
            "failure_min_status": 500,
            "failure_action": "BROWSE_FAILED",
            "fields": {"folder": "path:folder"},
        },
    },
    "ttlan": {
        ("POST", "api_blacklist"): {
            "action": "BLACKLIST_ADDED",
            "fields": {"file": "json:file"},
        },
        ("POST", "api_likes"): {
            "action": _choice("json:liked", "LIKE_SET", "LIKE_REMOVED"),
            "fields": {"file": "json:file"},
        },
    },
    "lydkalan": {
        ("POST", "api_add_wheel"): {
            "action": "WHEEL_CREATED",
            "success_source": "response:success",
            "fields": {"name": "json:name"},
        },
        ("PATCH", "api_update_wheel"): {
            "action": "WHEEL_RENAMED",
            "success_source": "response:success",
            "fields": {"wheel_id": "path:wheel_id", "name": "json:name"},
        },
        ("DELETE", "api_delete_wheel"): {
            "action": "WHEEL_DELETED",
            "success_source": "response:success",
            "fields": {"wheel_id": "path:wheel_id"},
        },
        ("POST", "api_activate_wheel"): {
            "action": "WHEEL_SETTINGS_CHANGED",
            "success_source": "response:success",
            "fields": {"wheel_id": "path:wheel_id", "field": "const:active_wheel"},
        },
        ("POST", "api_add_choice"): {
            "action": "CHOICE_ADDED",
            "success_source": "response:success",
            "fields": {"wheel_id": "path:wheel_id", "label": "json:label"},
        },
        ("PATCH", "api_update_choice"): {
            "action": "CHOICE_UPDATED",
            "success_source": "response:success",
            "fields": {"wheel_id": "path:wheel_id", "choice_id": "path:choice_id", "fields": "json_keys"},
        },
        ("DELETE", "api_delete_choice"): {
            "action": "CHOICE_DELETED",
            "success_source": "response:success",
            "fields": {"wheel_id": "path:wheel_id", "choice_id": "path:choice_id"},
        },
        ("POST", "api_add_history"): {
            "action": "SPIN_RESULT",
            "success_source": "response:success",
            "fields": {"wheel_id": "path:wheel_id", "choice": "json:label", "spin": "response:spin_count"},
        },
    },
    "drivelan": {
        ("POST", "update_root_settings"): {
            "action": "ROOT_SETTINGS_CHANGED",
            "fields": {"root": "json:id", "enabled": "json:enabled"},
        },
        ("POST", "mkdir"): {
            "action": "DIRECTORY_CREATED",
            "fields": {"root": "json:root", "path": "json:path", "name": "json:name"},
        },
        ("POST", "create_file"): {
            "action": "FILE_CREATED",
            "fields": {"root": "json:root", "path": "json:path", "name": "json:name"},
        },
        ("POST", "upload"): {
            "action": "FILE_UPLOADED",
            "fields": {"root": "form:root", "path": "form:path", "count": "response_count:entries"},
        },
        ("POST", "rename"): {
            "action": "FILE_RENAMED",
            "fields": {"root": "json:root", "path": "json:path", "name": "json:name"},
        },
        ("POST", "delete"): {
            "action": "FILE_DELETED",
            "fields": {"root": "json:root", "path": "json:path",
                       "disposition": "response:disposition", "actor": "account:user_id"},
        },
        ("POST", "save_text"): {
            "action": "TEXT_FILE_SAVED",
            "fields": {"root": "json:root", "path": "json:path", "encoding": "response:encoding"},
        },
    },
    "homelan": {
        ("POST", "automation.save"): {"action": "HOME_GRAPH_SAVED", "fields": {"id": "response:graph.id"}},
        ("PUT", "automation.save"): {"action": "HOME_GRAPH_SAVED", "fields": {"id": "path:graph_id"}},
        ("DELETE", "automation.remove"): {"action": "HOME_GRAPH_DELETED", "fields": {"id": "path:graph_id"}},
        ("POST", "automation.enabled"): {"action": "HOME_GRAPH_ENABLED_CHANGED", "fields": {"id": "path:graph_id", "enabled": "json:enabled"}},
        ("POST", "automation.launch"): {"action": "HOME_GRAPH_LAUNCH_REQUESTED", "fields": {"id": "path:graph_id", "run": "response:run.id"}},
        ("POST", "automation.dashboard_launch"): {"action": "HOME_GRAPH_LAUNCH_REQUESTED", "fields": {"id": "path:graph_id", "run": "response:run.id"}},
        ("POST", "automation.dashboard_switch"): {"action": "HOME_GRAPH_SWITCH_REQUESTED", "fields": {"id": "path:graph_id", "run": "response:run.id"}},
        ("POST", "automation.control"): {"action": "HOME_GRAPH_CONTROL_REQUESTED", "fields": {"run": "path:run_id", "operation": "json:action"}},
        ("POST", "zigbee_configure"): {"action": "HOME_ZIGBEE_CONFIGURE_REQUESTED", "fields": {"id": "path:device_id", "status": "response:configuration.status"}},
        ("PATCH", "save_coordinator"): {"action": "HOME_COORDINATOR_UPDATED", "fields": {}},
        ("POST", "alerts.add"): {"action": "HOME_ALERT_SERVER_ADDED", "fields": {"id": "response:server.id"}},
        ("PATCH", "alerts.save"): {"action": "HOME_ALERT_SERVER_UPDATED", "fields": {"id": "path:identity"}},
        ("POST", "alerts.install"): {"action": "HOME_ALERT_INSTALL_REQUESTED", "fields": {"id": "path:identity", "job": "response:job.id"}},
        ("DELETE", "alerts.remove"): {"action": "HOME_ALERT_REMOVE_REQUESTED", "fields": {"id": "path:identity"}},
        ("POST", "alerts.discord"): {"action": "HOME_ALERT_DISCORD_SETTINGS_UPDATED", "fields": {"id": "path:identity"}},
        ("POST", "alerts.reader"): {"action": "HOME_ALERT_READER_ISSUED", "fields": {"id": "path:identity"}},
        ("POST", "add_source"): {"action": "HOME_API_CREATED", "fields": {"id": "response:source.id"}},
        ("PUT", "edit_source"): {"action": "HOME_API_UPDATED", "fields": {"id": "path:identity"}},
        ("DELETE", "delete_source"): {"action": "HOME_API_DELETED", "fields": {"id": "path:identity"}},
        ("DELETE", "zigbee_remove"): {"action": "HOME_ZIGBEE_REMOVE_REQUESTED", "fields": {"id": "path:device_id", "force": "json:force", "status": "response:removal.status"}},
        ("POST", "cancel_command"): {"action": "HOME_COMMAND_CANCELLED", "fields": {"id": "path:command_id", "status": "response:command.status"}},
        ("PUT", "update_policy"): {"action": "HOME_UPDATE_POLICY", "fields": {"automatic": "json:automatic", "target": "json:target"}},
        ("POST", "update_action"): {"action": "HOME_UPDATE_REQUEST", "fields": {"operation": "json:operation"}},
        ("POST", "add"): {"action": "HOME_SCENARIO_CREATED", "fields": {"id": "response:scenario.id"}},
        ("PUT", "edit"): {"action": "HOME_SCENARIO_UPDATED", "fields": {"id": "path:scenario_id"}},
        ("DELETE", "delete"): {"action": "HOME_SCENARIO_DELETED", "fields": {"id": "path:scenario_id"}},
        ("POST", "run"): {"action": "HOME_SCENARIO_REQUESTED", "fields": {"id": "path:scenario_id", "run": "response:run.id"}},
        ("POST", "cancel"): {"action": "HOME_SCENARIO_CANCELLED", "fields": {"run": "path:run_id"}},
        ("POST", "external"): {"action": "HOME_SCENARIO_EVENT", "fields": {"count": "response_count:event.runs"}},
        ("POST", "lan_add"): {"action": "HOME_LAN_ADDED", "fields": {"id": "response:device_id"}},
        ("PUT", "lan_update"): {"action": "HOME_LAN_UPDATED", "fields": {"id": "path:device_id"}},
        ("DELETE", "lan_revoke"): {"action": "HOME_LAN_REVOKED", "fields": {"id": "path:device_id"}},
        ("POST", "lan_discover"): {"action": "HOME_LAN_DISCOVERY", "fields": {"count": "response_count:devices"}},
        ("POST", "add_room"): {"action": "HOME_ROOM_CREATED", "fields": {"id": "response:room.id"}},
        ("PATCH", "edit_room"): {"action": "HOME_ROOM_UPDATED", "fields": {"id": "path:room_id"}},
        ("DELETE", "delete_room"): {"action": "HOME_ROOM_DELETED", "fields": {"id": "path:room_id"}},
        ("PATCH", "edit_device"): {"action": "HOME_DEVICE_UPDATED", "fields": {"id": "path:device_id"}},
        ("POST", "command"): {"action": "HOME_COMMAND_REQUESTED", "fields": {"device_id": "path:device_id", "status": "response:command.status"}},
        ("PATCH", "zigbee_save"): {"action": "HOME_MQTT_SETTINGS_UPDATED", "fields": {"fields": "json_keys"}},
        ("POST", "zigbee_join"): {"action": "HOME_PAIRING_REQUESTED", "fields": {"seconds": "json:seconds", "status": "response:pairing.status"}},
        ("POST", "sync"): {
            "action": "DEVICE_SYNC_COMPLETED",
            "failure_action": "DEVICE_SYNC_FAILED",
            "fields": {"devices": "response:devices", "scenarios": "response:scenarios"},
        },
        ("POST", "action"): {
            "action": "DEVICE_ACTION",
            "fields": {"device_id": "path:device_id", "result": "response:ok"},
        },
        ("POST", "run_scenario"): {
            "action": "SCENARIO_STARTED",
            "failure_action": "SCENARIO_FAILED",
            "fields": {"scenario_id": "path:scenario_id"},
        },
    },
}


def _safe_value(label: str, value: Any) -> str:
    if any(part in label.casefold() for part in _SECRET_PARTS):
        return ""
    if value is None:
        return ""
    if isinstance(value, bool):
        text = "true" if value else "false"
    elif isinstance(value, (int, float)):
        text = str(value)
    else:
        text = str(value).replace("\r", " ").replace("\n", " ").strip()
    if "path" in label.casefold() or "file" in label.casefold():
        text = text.replace("\\", "/")
        if Path(text).is_absolute():
            text = Path(text).name
        while "../" in text:
            text = text.replace("../", "")
    return text[:160]


def _lookup(value: Any, dotted_path: str) -> Any:
    current = value
    for part in dotted_path.split("."):
        if not isinstance(current, dict):
            return None
        current = current.get(part)
    return current


def _request_json() -> dict[str, Any]:
    from flask import request

    value = request.get_json(silent=True)
    return value if isinstance(value, dict) else {}


def _source_value(source: str, response_json: Any) -> Any:
    from flask import g, request

    if source == "json_keys":
        return ",".join(
            key for key in sorted(_request_json())
            if not any(part in key.casefold() for part in _SECRET_PARTS)
        )
    kind, _, key = source.partition(":")
    if kind == "const":
        return key
    if kind == "path":
        return (request.view_args or {}).get(key)
    if kind == "json":
        return _lookup(_request_json(), key)
    if kind == "form":
        return request.form.get(key)
    if kind == "response":
        return _lookup(response_json, key)
    if kind == "account":
        return (getattr(g, "account", None) or {}).get(key)
    if kind == "response_count":
        value = _lookup(response_json, key)
        return len(value) if isinstance(value, (list, dict)) else value
    if kind == "response_overall_ok":
        return str(_lookup(response_json, key) or "").casefold() in {"ok", "off"}
    if kind == "file":
        field, _, attribute = key.partition(".")
        upload = request.files.get(field)
        if upload is None:
            return None
        if attribute == "name":
            return Path(upload.filename or "upload").name
        if attribute == "size":
            if upload.content_length is not None:
                return upload.content_length
            try:
                position = upload.stream.tell()
                upload.stream.seek(0, 2)
                size = upload.stream.tell()
                upload.stream.seek(position)
                return size
            except (AttributeError, OSError):
                return None
    return None


def _resolve_action(action: Any, response_json: Any) -> str:
    if isinstance(action, str):
        return action
    if isinstance(action, dict):
        value = _source_value(action["source"], response_json)
        return action["truthy"] if bool(value) else action["falsy"]
    return "ACTION"


def log_event(service_id: str, action: str, text: str = "", ip: Any = "server") -> None:
    try:
        write_log(service_id, ip or "server", action, text)
    except Exception:
        pass


def log_service_started(service_id: str, host: Any, port: Any) -> None:
    key = (os.getpid(), str(service_id).casefold())
    with _START_LOCK:
        if key in _STARTED:
            return
        _STARTED.add(key)
    log_event(service_id, "SERVICE_STARTED", f"host={host} port={port}")


def install_flask_action_logging(app: Any, service_id: str) -> None:
    rules = SERVICE_ACTION_RULES.get(str(service_id).casefold(), {})
    if not rules:
        return

    from flask import g, request

    @app.after_request
    def audit_response(response: Any) -> Any:
        auth_event = getattr(g, "auth_audit", None) or {}
        if auth_event.get("action") in {"ACCESS_DENIED", "CSRF_REJECTED", "ORIGIN_REJECTED", "ADMIN_CONFIRMATION"}:
            return response
        endpoint = request.endpoint or ""
        method = request.method.upper()
        rule = rules.get((method, endpoint)) or rules.get((method, endpoint.rsplit(".", 1)[-1]))
        if rule is None:
            return response

        status = int(response.status_code)
        response_json = response.get_json(silent=True) if response.is_json else None
        success_source = rule.get("success_source")
        response_rejected = bool(success_source) and not bool(
            _source_value(str(success_source), response_json)
        )
        if status >= int(rule.get("failure_min_status", 400)) or response_rejected:
            action = str(rule.get("failure_action") or "ACTION_FAILED")
            operation = _resolve_action(rule.get("action"), response_json)
            parts = [f"operation={operation}", f"status={status}"]
        elif status >= 400 or not rule.get("success", True):
            return response
        else:
            action = _resolve_action(rule.get("action"), response_json)
            parts = []

        for label, source in rule.get("fields", {}).items():
            value = _safe_value(label, _source_value(source, response_json))
            if value:
                parts.append(f"{label}={value}")

        log_event(
            service_id,
            action,
            " ".join(parts),
            request.remote_addr or "unknown",
        )
        return response
