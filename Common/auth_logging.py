"""Журнал авторизации с разрешённым набором полей, без учётных данных и тел запросов."""
from collections import OrderedDict
from datetime import datetime
import logging
from threading import Lock
from time import monotonic

from common_config import CONFIG_DIR, json_file_lock
from log_storage import AUTH_START, append_limited_log

AUTH_LOG_FILE = CONFIG_DIR / "auth_log.txt"

FIELD_LABELS = {
    "result": "Результат", "username": "Пользователь", "user_id": "ID пользователя",
    "ip": "IP", "target_username": "Целевая учётка", "target_id": "Целевой ID",
    "endpoint": "Обработчик", "method": "Метод", "status": "HTTP",
    "reason": "Причина", "mode": "Режим входа", "retry_after": "Повтор через, сек",
    "allowed_services": "Доступ к сервисам",
    "repeated": "Повторов",
}


def format_auth_record(record):
    lines = [f'[{record["time"]}] {record["service"].upper()} | {record["action"]}']
    for key, label in FIELD_LABELS.items():
        value = record.get(key)
        if key == "allowed_services" and value is not None:
            value = ", ".join(value) if value else "(нет)"
        if value is None or value == "" or value == 0:
            continue
        if key == "result":
            value = {"success": "Успешно", "denied": "Отказ", "error": "Ошибка"}.get(value, value)
        lines.append(f"  {label:<18}: {value}")
    return "\n".join(lines) + "\n\n"


def write_auth_event(service, action, result, *, ip="local", user_id="",
                     username="", target_id="", target_username="", endpoint="",
                     method="", status=0, reason="", mode="", retry_after=0,
                     allowed_services=None, repeated=0):
    def clean(value):
        return "".join(c if ord(c) >= 32 else " " for c in str(value or ""))[:256]

    record = {"time": datetime.now().astimezone().isoformat(sep=" ", timespec="seconds"),
              "service": clean(service), "action": clean(action), "result": clean(result),
              "ip": clean(ip), "user_id": clean(user_id), "username": clean(username),
              "target_id": clean(target_id), "target_username": clean(target_username),
              "endpoint": clean(endpoint), "method": clean(method), "status": status,
              "reason": clean(reason), "mode": clean(mode), "retry_after": retry_after,
              "repeated": repeated}
    if allowed_services is not None:
        record["allowed_services"] = [clean(value) for value in allowed_services]
    try:
        with json_file_lock(AUTH_LOG_FILE):
            append_limited_log(AUTH_LOG_FILE, format_auth_record(record), record_start=AUTH_START)
    except Exception as error:
        # Недоступный журнал не должен приводить к HTTP 500 после успешно сохранённого изменения аккаунта.
        logging.getLogger(__name__).error("Authentication audit write failed: %s", type(error).__name__)


def install_auth_logging(app, service):
    from flask import g, request

    app.extensions["auth_log_service"] = service
    csrf_rejections = OrderedDict()
    csrf_lock = Lock()
    unchanged_methods = {"GET", "HEAD", "OPTIONS"}

    @app.after_request
    def audit_auth_response(response):
        account = getattr(g, "account", None) or {}
        event = getattr(g, "auth_audit", None)
        operations = {
            ("POST", "accounts"): "ACCOUNT_CREATED",
            ("DELETE", "account_delete"): "ACCOUNT_DELETED",
            ("PATCH", "account_update"): "ACCOUNT_ACCESS_CHANGED",
            ("POST", "account_password"): "ACCOUNT_PASSWORD_CHANGED",
            ("POST", "account_ban"): "ACCOUNT_BANNED",
            ("DELETE", "account_ban"): "ACCOUNT_UNBANNED",
        }
        operation = operations.get((request.method, request.endpoint)) if service == "hub" else None
        if operation and (event is None or event.get("action") == "ADMIN_ACTION"):
            event = {"action": operation, "reason": "" if response.status_code < 400 else "operation_rejected"}
        if account and request.method not in unchanged_methods:
            # Попытки входа, отказы в доступе и запросы с другого источника записываем отдельно.
            key = (account["user_id"], request.remote_addr, request.endpoint, request.method)
            with csrf_lock:
                recorded_at, previous_reason, repeated = csrf_rejections.get(key, (0, "", 0))
                if event and event.get("action") == "CSRF_REJECTED":
                    now = monotonic()
                    reason = event["reason"]
                    if previous_reason == reason and now - recorded_at < 60:
                        csrf_rejections[key] = (recorded_at, reason, repeated + 1)
                        return response
                    event = {**event, "repeated": repeated if previous_reason == reason else 0}
                    csrf_rejections[key] = (now, reason, 0)
                    csrf_rejections.move_to_end(key)
                    if len(csrf_rejections) > 512:
                        csrf_rejections.popitem(last=False)
                elif event is None and response.status_code < 400 and previous_reason:
                    csrf_rejections.pop(key)
                    if repeated:
                        event = {"action": "CSRF_RECOVERED", "reason": previous_reason, "repeated": repeated}
        if event is None:
            return response
        if (not account and "user_id" not in event and request.cookies.get("lan_hub_auth")
                and event.get("reason") not in {"invalid_session", "login_required"}):
            from account_auth import resolve_session
            try:
                account = resolve_session(request.cookies["lan_hub_auth"]) or {}
            except Exception:
                pass  # Ошибка при добавлении подробностей в журнал не должна менять ответ.
        event = dict(event)
        target = getattr(g, "auth_audit_target", None) or {}
        data = response.get_json(silent=True) if response.is_json else {}
        if operation == "ACCOUNT_CREATED" and response.status_code < 400:
            target = (data or {}).get("account") or {}
        if operation and response.status_code < 400:
            if operation == "ACCOUNT_CREATED":
                event["allowed_services"] = target.get("allowed_services", [])
            elif operation == "ACCOUNT_ACCESS_CHANGED":
                event["allowed_services"] = (request.get_json(silent=True) or {}).get("allowed_services", [])
        event.setdefault("target_id", target.get("user_id") or target.get("id") or
                         (request.view_args or {}).get("user_id", ""))
        event.setdefault("target_username", target.get("username", ""))
        event.setdefault("user_id", account.get("user_id", ""))
        event.setdefault("username", account.get("username", ""))
        if response.status_code >= 500:
            outcome = "error"
        elif response.status_code >= 400:
            outcome = "denied"
        else:
            outcome = "success"
        event.setdefault("result", outcome)
        write_auth_event(service, ip=request.remote_addr or "unknown",
                         endpoint=request.endpoint or "", method=request.method,
                         status=response.status_code, **event)
        return response
