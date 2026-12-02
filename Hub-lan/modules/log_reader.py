"""Чтение страниц ограниченного размера по смещению в байтах без загрузки журнала целиком."""
import hashlib
import json
import os
import re

from common_config import json_file_lock
from log_storage import AUTH_START

PAGE_BYTES = 128 * 1024
MAX_ENTRIES = 100


def file_identity(file, stat):
    file.seek(0)
    prefix = file.read(min(64, stat.st_size))
    return f"{stat.st_dev}:{stat.st_ino}:{hashlib.sha256(prefix).hexdigest()[:16]}"


def auth_record(text, partial=False):
    lines = text.strip().splitlines()
    record = {"header": lines[0] if lines else "", "fields": [], "partial": partial}
    if len(lines) == 1 and lines[0].lstrip("\ufeff").startswith("{"):
        try:
            old = json.loads(lines[0].lstrip("\ufeff"))
            if not isinstance(old, dict):
                raise ValueError()
            record["header"] = f'[{old.get("time", "")}] {str(old.get("service", "")).upper()} | {old.get("action", "")}'
            labels = {"result": "Результат", "username": "Пользователь", "user_id": "ID пользователя",
                      "ip": "IP", "target_id": "Целевой ID", "target_username": "Целевая учётка",
                      "endpoint": "Обработчик", "method": "Метод", "status": "HTTP",
                      "reason": "Причина", "mode": "Режим входа", "retry_after": "Повтор через, сек",
                      "allowed_services": "Доступ к сервисам"}
            for key, label in labels.items():
                value = old.get(key)
                if key == "allowed_services" and isinstance(value, list):
                    value = ", ".join(str(item) for item in value) or "(нет)"
                if value is not None and value != "" and value != 0:
                    record["fields"].append([label, str(value)])
            return record
        except (ValueError, TypeError):
            return record
    for line in lines[1:]:
        label, separator, value = line.strip().partition(":")
        if line.strip():
            record["fields"].append([label.strip() if separator else "", value.strip() if separator else line])
    return record


def read_page(path, kind, before=None, limit=50, identity=None):
    limit = max(1, min(int(limit), MAX_ENTRIES))
    with json_file_lock(path):
        try:
            file = path.open("rb")
        except FileNotFoundError:
            return {"entries": [], "before": 0, "has_older": False,
                    "identity": "missing", "signature": "missing", "reset": before is not None}
        with file:
            stat = os.fstat(file.fileno())
            current_id = file_identity(file, stat)
            reset = before is not None and (before > stat.st_size or identity != current_id)
            end = stat.st_size if before is None or reset else before
            start = max(0, end - PAGE_BYTES)
            window_start = start
            file.seek(start)
            data = file.read(end - start)
            # Отбрасываем неполную первую строку, только если дальше есть граница строки.
            if start and b"\n" in data:
                offset = data.index(b"\n") + 1
                if offset < len(data):
                    start += offset
                    data = data[offset:]
            if kind == "auth":
                boundaries = [match.start() for match in AUTH_START.finditer(data)]
            else:
                boundaries = [0] + [m.end() for m in re.finditer(b"\n", data) if m.end() < len(data)]
            partial = not boundaries
            if not boundaries and data:
                boundaries = [0]
            selected = boundaries[-limit:]
            entries = []
            for index, offset in enumerate(selected):
                stop = selected[index + 1] if index + 1 < len(selected) else len(data)
                text = data[offset:stop].decode("utf-8-sig", errors="replace").rstrip()
                if text:
                    entries.append(auth_record(text, partial) if kind == "auth" else text)
            cursor = start + selected[0] if selected else window_start
            return {"entries": list(reversed(entries)), "before": cursor,
                    "has_older": cursor > 0, "identity": current_id,
                    "signature": f"{current_id}:{stat.st_size}:{stat.st_mtime_ns}",
                    "reset": reset}


