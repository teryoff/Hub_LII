from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime
import errno
import json
import os
import re
import stat
import tempfile
import time
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid4, uuid5
from config_errors import JsonStructureError, ConfigReadError
from log_storage import append_limited_log
from module_permissions import module_accounts, validate_declarations
from schemas.registry import apply_document, apply_section


SOURCE_CONFIG_DIR = Path(__file__).resolve().parent.parent / "Config"
CONFIG_DIR = Path(
    os.environ.get("FURRY_FEMBOY_CONFIG_DIR", SOURCE_CONFIG_DIR)
).expanduser().resolve()
PROJECT_ROOT = SOURCE_CONFIG_DIR.parent

CONFIG_FILE = CONFIG_DIR / "config.json"
SITES_FILE = CONFIG_DIR / "sites.json"
SERVICE_TITLES_FILE = CONFIG_DIR / "service_titles.json"
LOG_FILE = CONFIG_DIR / "log.txt"
SETTINGS_FILE = CONFIG_DIR / "settings.json"
DRIVELAN_CONFIG_FILE = CONFIG_DIR / "drivelan.json"
WHOLAN_CONFIG_FILE = CONFIG_DIR / "wholan.json"
NETLAN_CATALOG_DIR = CONFIG_DIR / "netlan_catalog"
INFOLAN_CONFIG_FILE = CONFIG_DIR / "infolan.json"
INFOLAN_CATALOG_DIR = CONFIG_DIR / "infolan_catalog"
INFOLAN_DISK_HEALTH_FILE = INFOLAN_CATALOG_DIR / "infolan_disk_health.json"
CHATLAN_CONFIG_FILE = CONFIG_DIR / "chatlan.json"
CAMLAN_CONFIG_FILE = CONFIG_DIR / "camlan.json"
HOMELAN_CONFIG_FILE = CONFIG_DIR / "homelan.json"
HOMELAN_HISTORY_DIR = CONFIG_DIR / "homelan_history"
HOMELAN_RUNTIME_FILE = HOMELAN_HISTORY_DIR / "homelan_state.json"
HOMELAN_SECRETS_FILE = CONFIG_DIR / "homelan_secrets.json"
HOMELAN_DEVICES_FILE = CONFIG_DIR / "homelan_devices.json"
HOMELAN_ROOMS_FILE = CONFIG_DIR / "homelan_rooms.json"
HOMELAN_SCENARIOS_FILE = CONFIG_DIR / "homelan_scenarios.json"
HUB_ACCOUNTS_FILE = CONFIG_DIR / "hub_accounts.json"
HUB_CATALOG_DIR = CONFIG_DIR / "hub_catalog"
HUB_SESSIONS_FILE = HUB_CATALOG_DIR / "hub_sessions.json"
HUB_RUNTIME_FILE = HUB_CATALOG_DIR / "hub_runtime.json"
BOARDLAN_DRAWING_FILE = CONFIG_DIR / "boardlan_drawing.json"

JSON_INDENT = 4
JSON_ENCODING_READ = "utf-8-sig"
JSON_ENCODING_WRITE = "utf-8"
JSON_LOCK_TIMEOUT_SECONDS = 15.0
JSON_LOCK_RETRY_SECONDS = 0.05

from config_defaults import (
    SERVICE_DEFAULTS,
    CAMLAN_CONFIG_DEFAULT,
    CHATLAN_CONFIG_DEFAULT,
    CONFIG_DEFAULT,
    SITES_DEFAULT,
    SERVICE_TITLES_DEFAULT,
    SETTINGS_DEFAULT,
    DRIVELAN_CONFIG_DEFAULT,
    NOTELAN_CONFIG_DEFAULT,
    TTLAN_USER_CONFIG_DEFAULT,
    MUSICLAN_USER_CONFIG_DEFAULT,
    DRIVELAN_USER_CONFIG_DEFAULT,
    WHOLAN_CONFIG_DEFAULT,
    INFOLAN_CONFIG_DEFAULT,
    INFOLAN_DISK_HEALTH_DEFAULT,
    HOMELAN_CONFIG_DEFAULT,
    HOMELAN_SETTINGS_DEFAULT,
    HOMELAN_DEVICES_DEFAULT,
    HOMELAN_ROOMS_DEFAULT,
    HOMELAN_SCENARIOS_DEFAULT,
    HOMELAN_RUNTIME_DEFAULT,
    HOMELAN_SECRETS_DEFAULT,
    HUB_ACCOUNTS_DEFAULT,
    HUB_SESSIONS_DEFAULT,
    HUB_RUNTIME_DEFAULT,
    BOARDLAN_DRAWING_DEFAULT,
    PHOTOLAN_USER_CONFIG_DEFAULT,
)

JSON_FILE_DEFAULTS = {
    CONFIG_FILE: CONFIG_DEFAULT,
    SITES_FILE: SITES_DEFAULT,
    SERVICE_TITLES_FILE: SERVICE_TITLES_DEFAULT,
    SETTINGS_FILE: SETTINGS_DEFAULT,
    DRIVELAN_CONFIG_FILE: DRIVELAN_CONFIG_DEFAULT,
    WHOLAN_CONFIG_FILE: WHOLAN_CONFIG_DEFAULT,
    INFOLAN_CONFIG_FILE: INFOLAN_CONFIG_DEFAULT,
    INFOLAN_DISK_HEALTH_FILE: INFOLAN_DISK_HEALTH_DEFAULT,
    CAMLAN_CONFIG_FILE: CAMLAN_CONFIG_DEFAULT,
    CHATLAN_CONFIG_FILE: CHATLAN_CONFIG_DEFAULT,
    HOMELAN_CONFIG_FILE: HOMELAN_SETTINGS_DEFAULT,
    HOMELAN_DEVICES_FILE: HOMELAN_DEVICES_DEFAULT,
    HOMELAN_ROOMS_FILE: HOMELAN_ROOMS_DEFAULT,
    HOMELAN_SCENARIOS_FILE: HOMELAN_SCENARIOS_DEFAULT,
    HOMELAN_RUNTIME_FILE: HOMELAN_RUNTIME_DEFAULT,
    HOMELAN_SECRETS_FILE: HOMELAN_SECRETS_DEFAULT,
    HUB_ACCOUNTS_FILE: HUB_ACCOUNTS_DEFAULT,
    HUB_SESSIONS_FILE: HUB_SESSIONS_DEFAULT,
    HUB_RUNTIME_FILE: HUB_RUNTIME_DEFAULT,
    BOARDLAN_DRAWING_FILE: BOARDLAN_DRAWING_DEFAULT,
}

def normalize_service_id(service_id: Any) -> str:
    return str(service_id or "").strip().lower()


def clone_default(default: Any) -> Any:
    return deepcopy({} if default is None else default)


def _json_type_name(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    if isinstance(value, str):
        return "string"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if value is None:
        return "null"
    return type(value).__name__


def validate_json_structure(
    data: Any,
    template: Any,
    path: str | Path = "JSON",
    field_path: str = "$",
) -> None:
    if isinstance(template, dict):
        expected = "object"
        valid = isinstance(data, dict)
    elif isinstance(template, list):
        expected = "array"
        valid = isinstance(data, list)
    else:
        return

    if not valid:
        raise JsonStructureError(
            f"Invalid JSON shape: {path} field '{field_path}' must be "
            f"{expected}, got {_json_type_name(data)}"
        )

    if isinstance(template, dict):
        for key, child_template in template.items():
            if key in data:
                validate_json_structure(
                    data[key],
                    child_template,
                    path,
                    f"{field_path}.{key}",
                )
    elif isinstance(template, list) and template:
        item_template = template[0]
        for index, item in enumerate(data):
            validate_json_structure(
                item,
                item_template,
                path,
                f"{field_path}[{index}]",
            )


def as_path(path: str | Path) -> Path:
    return path if isinstance(path, Path) else Path(path)


def get_json_default(path: str | Path, default: Any = None) -> Any:
    path = as_path(path).resolve()
    registered_default = next(
        (
            template
            for registered_path, template in JSON_FILE_DEFAULTS.items()
            if registered_path.resolve() == path
        ),
        None,
    )
    if registered_default is None:
        return clone_default(default)

    if default is None:
        return clone_default(registered_default)

    fallback = clone_default(default)
    fallback, _ = merge_missing_structure(
        fallback,
        clone_default(registered_default),
    )
    return fallback


def merge_missing_structure(data: Any, template: Any) -> tuple[Any, bool]:
    if not isinstance(data, dict) or not isinstance(template, dict):
        return data, False

    merged = deepcopy(data)
    changed = False

    for key, template_value in template.items():
        if key not in merged:
            merged[key] = deepcopy(template_value)
            changed = True
            continue

        merged_value, value_changed = merge_missing_structure(
            merged[key],
            template_value,
        )
        if value_changed:
            merged[key] = merged_value
            changed = True

    return merged, changed


@contextmanager
def json_file_lock(path: str | Path):
    import fcntl

    path = as_path(path).resolve()
    lock_path = path.with_name(f"{path.name}.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "a+b") as lock_file:
        deadline = time.monotonic() + JSON_LOCK_TIMEOUT_SECONDS
        while True:
            try:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"Timed out waiting for JSON lock: {path}")
                time.sleep(JSON_LOCK_RETRY_SECONDS)

        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _private_json(path):
    return path in {HUB_ACCOUNTS_FILE, HUB_SESSIONS_FILE, HOMELAN_SECRETS_FILE,
                    INFOLAN_CONFIG_FILE, CAMLAN_CONFIG_FILE, PROJECT_ROOT / 'Modules_config' / 'hub_accounts.json'}


def _save_json_unlocked(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(
        data,
        indent=JSON_INDENT,
        ensure_ascii=False,
        allow_nan=False,
    )

    temp_path = path.with_name(f"{path.name}.tmp")
    if _private_json(path) and os.name == 'posix':
        descriptor, name = tempfile.mkstemp(prefix=f'{path.name}.', suffix='.tmp', dir=path.parent)
        temp_path = Path(name)
        output = os.fdopen(descriptor, 'w', encoding=JSON_ENCODING_WRITE)
    else:
        output = open(temp_path, "w", encoding=JSON_ENCODING_WRITE)
    try:
        with output as file:
            file.write(f"{text}\n")
            file.flush()
            os.fsync(file.fileno())
        # Сканеры Windows могут ненадолго удерживать файл. Повторяем только атомарную замену.
        for attempt in range(6):
            try:
                temp_path.replace(path)
                break
            except PermissionError as error:
                if os.name != "nt" or getattr(error, "winerror", None) not in {5, 32, 33} or attempt == 5:
                    raise
                time.sleep(0.02 * (2 ** attempt))
    finally:
        temp_path.unlink(missing_ok=True)


def _prepare_document(path, data, fallback):
    validate_json_structure(data, fallback, path)
    data, _ = merge_missing_structure(data, fallback)
    return apply_document(path, data, CONFIG_DIR)


def _read_json_unlocked(path: Path, fallback: Any, *, prepare=None) -> tuple[Any, bool]:
    """Подготавливаем значения по умолчанию и сохраняем результат восстановления повреждённого файла перед применением изменения из API."""
    defer_repair = prepare is not None  # HomeLAN сохраняет связанные документы вместе.
    if prepare is None:
        def prepare(data):
            prepared = _prepare_document(path, data, fallback)
            if path == SITES_FILE:
                validation = validate_sites(sites_data=prepared, check_locations=False)
                if not validation['ok']:
                    raise JsonStructureError('Invalid saved sites configuration')
            return prepared
    if not path.exists():
        return prepare(get_json_default(path, fallback)), True

    try:
        if _private_json(path) and os.name == 'posix':
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(descriptor, encoding=JSON_ENCODING_READ) as file:
                mode = os.fstat(file.fileno()).st_mode
                if not stat.S_ISREG(mode):
                    raise OSError('Sensitive configuration must be a regular file')
                if mode & 0o077:
                    try:
                        os.fchmod(file.fileno(), mode & 0o600)
                    except OSError as error:
                        # Восстановленный конфиг может быть доступен для чтения без права менять режим.
                        if error.errno not in {errno.EPERM, errno.EACCES, errno.EROFS, errno.EOPNOTSUPP}:
                            raise
                text = file.read().strip()
        else:
            text = path.read_text(encoding=JSON_ENCODING_READ).strip()
        if not text:
            return prepare(get_json_default(path, fallback)), True
        data = json.loads(text)
        prepared = prepare(data)
    except (json.JSONDecodeError, UnicodeError, JsonStructureError, ConfigReadError):
        from config_recovery import restore_broken
        return restore_broken(path, fallback, prepare, publish=not defer_repair), True
    return prepared, prepared != data


def _load_json_unlocked(path: Path, fallback: Any) -> Any:
    data, recovered = _read_json_unlocked(path, fallback)
    if recovered:
        _save_json_unlocked(path, data)
    return data


def sync_module_accounts():
    """Публикуем только разрешённые поля, удерживая блокировки обоих источников."""
    directory = PROJECT_ROOT / 'Modules_config'
    path = directory / 'hub_accounts.json'
    if directory.is_symlink() or getattr(directory, 'is_junction', lambda: False)():
        raise OSError('Modules_config должен быть локальным каталогом')
    with json_file_lock(HUB_ACCOUNTS_FILE), json_file_lock(SITES_FILE):
        try:
            accounts = _load_json_unlocked(HUB_ACCOUNTS_FILE, HUB_ACCOUNTS_DEFAULT)
            sites = _load_json_unlocked(SITES_FILE, SITES_DEFAULT)['sites']
            _save_json_unlocked(path, module_accounts(accounts, sites))
        except Exception:
            # Устаревший снимок не должен оставлять отозванные права действующими.
            path.unlink(missing_ok=True)
            raise


def read_json_resource(path: str | Path) -> Any:
    """Чтение неизменяемого ресурса пакета без восстановления, записи и создания блокировок."""
    path = as_path(path)
    try:
        with path.open('r', encoding='utf-8-sig') as stream:
            return json.load(stream)
    except (json.JSONDecodeError, UnicodeError) as error:
        raise ConfigReadError('Invalid immutable JSON resource: ' + path.name) from error


def load_json(path: str | Path, default: Any = None) -> Any:
    path = as_path(path)
    from home_documents import handles, operate
    if handles(path):
        return operate(path)
    fallback = get_json_default(path, default)
    with json_file_lock(path):
        data, recovered = _read_json_unlocked(path, fallback)
        if recovered:
            _save_json_unlocked(path, data)
    if recovered and path in {HUB_ACCOUNTS_FILE, SITES_FILE}:
        sync_module_accounts()
    return data


def save_json(path: str | Path, data: Any, default: Any = None) -> Any:
    path = as_path(path)
    from home_documents import handles, operate
    if handles(path):
        return operate(path, replacement=clone_default(data))
    fallback = get_json_default(path, default)
    data = _prepare_document(path, data, fallback)
    with json_file_lock(path):
        from config_recovery import recovery_default
        try:
            recovery_default(path, fallback)
        except ConfigReadError:
            pass
        else:
            _read_json_unlocked(path, fallback)
        _save_json_unlocked(path, data)
    if path in {HUB_ACCOUNTS_FILE, SITES_FILE}:
        sync_module_accounts()
    return clone_default(data)


def update_json(
    path: str | Path,
    callback: Any,
    default: Any = None,
) -> Any:
    if not callable(callback):
        raise TypeError("JSON update callback must be callable")

    path = as_path(path)
    from home_documents import handles, operate
    if handles(path):
        return operate(path, callback)
    fallback = get_json_default(path, default)
    with json_file_lock(path):
        current, recovered = _read_json_unlocked(path, fallback)
        original = clone_default(current)
        result = callback(current)
        updated = current if result is None else result
        updated = _prepare_document(path, updated, fallback)
        if recovered or updated != original:
            _save_json_unlocked(path, updated)
    if path in {HUB_ACCOUNTS_FILE, SITES_FILE}:
        sync_module_accounts()
    return clone_default(updated)


def patch_json(path, changes, default=None):
    """Обновляем только переданные поля и сохраняем остальные в той же транзакции."""
    if not isinstance(changes, dict):
        raise JsonStructureError('Config changes must be an object')
    def merge(current, patch):
        for key, value in patch.items():
            if isinstance(value, dict) and isinstance(current.get(key), dict):
                merge(current[key], value)
            else:
                current[key] = clone_default(value) if value is not None else None
        return current
    return update_json(path, lambda current: merge(current, changes), default)


def ensure_json_structures() -> None:
    errors = {}
    for path, template in JSON_FILE_DEFAULTS.items():
        try:
            load_json(path, template)
        except Exception as error:
            errors[str(path)] = str(error)
    if errors:
        details = "; ".join(
            f"{path}: {error}"
            for path, error in errors.items()
        )
        raise RuntimeError(f"Failed to ensure JSON structures: {details}")


def get_named_config_file(name: str) -> Path:
    name = str(name).strip()

    if name.endswith(".json"):
        name = name[:-5]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError(f"Invalid config name: {name}")

    if name in {'homelan_state', 'homelan_runtime'}:
        return HOMELAN_RUNTIME_FILE
    if name == 'infolan_disk_health':
        return INFOLAN_DISK_HEALTH_FILE
    if name == 'hub_sessions':
        return HUB_SESSIONS_FILE
    if name == 'hub_runtime':
        return HUB_RUNTIME_FILE
    return CONFIG_DIR / f"{name}.json"


def get_user_config_file(user_id: str, name: str) -> Path:
    """Используем идентификатор аккаунта, определённый на сервере. Параметры запроса и логин для этого не подходят."""
    if not isinstance(user_id, str) or not re.fullmatch(r"[a-z0-9_-]{1,128}", user_id):
        raise ValueError("Invalid user config ID")
    if user_id.upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(10)), *(f"LPT{i}" for i in range(10))}:
        raise ValueError("Reserved user config ID")
    filename = get_named_config_file(name).name
    path = CONFIG_DIR / "users" / user_id / filename
    for part in (CONFIG_DIR / "users", path.parent, path, path.with_name(path.name + ".tmp")):
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
            raise ValueError("User config links are not allowed")
    return path


def _user_config_operation(user_id, name, default, callback=None):
    from user_storage import user_storage_lock, require_active_user
    with user_storage_lock(user_id):
        require_active_user(user_id)
        return _active_user_config_operation(user_id, name, default, callback)


def _active_user_config_operation(user_id, name, default, callback):
    path = get_user_config_file(user_id, name)
    with json_file_lock(path):
        get_user_config_file(user_id, name)
        current, recovered = _read_json_unlocked(path, clone_default(default))
        if callback is None:
            if recovered:
                get_user_config_file(user_id, name)
                _save_json_unlocked(path, current)
            return current
        original = clone_default(current)
        result = callback(current)
        updated = current if result is None else result
        updated = _prepare_document(path, updated, default)
        if recovered or updated != original:
            get_user_config_file(user_id, name)
            _save_json_unlocked(path, updated)
        return clone_default(updated)


def load_user_config(user_id, name, default):
    return _user_config_operation(user_id, name, default)


def update_user_config(user_id, name, callback, default):
    if not callable(callback):
        raise TypeError("JSON update callback must be callable")
    return _user_config_operation(user_id, name, default, callback)


def load_named_config(name: str, default: Any = None) -> Any:
    return load_json(
        get_named_config_file(name),
        {} if default is None else default,
    )


def save_named_config(name: str, data: Any) -> None:
    save_json(
        get_named_config_file(name),
        data,
    )


def update_named_config(name: str, callback: Any, default: Any = None) -> Any:
    return update_json(
        get_named_config_file(name),
        callback,
        {} if default is None else default,
    )


def get_service_title(service_id: str, default: str = "SERVICE") -> str:
    service_id = normalize_service_id(service_id)
    fallback = str(default or "SERVICE").strip() or "SERVICE"
    titles = load_json(SERVICE_TITLES_FILE, SERVICE_TITLES_DEFAULT)

    if not isinstance(titles, dict):
        raise RuntimeError(
            f"Invalid JSON shape: {SERVICE_TITLES_FILE} must contain an object"
        )

    title = str(titles.get(service_id, fallback)).strip()
    return title or fallback


def load_sites_data(default: Any = None) -> dict[str, Any]:
    data = load_json(
        SITES_FILE,
        SITES_DEFAULT if default is None else default,
    )
    if not isinstance(data, dict):
        raise RuntimeError(f"Invalid JSON shape: {SITES_FILE} must contain an object")
    data.setdefault("sites", [])
    data.setdefault("categories", [])
    return data


def save_sites_data(
    data: dict[str, Any],
    project_root: str | Path | None = None,
) -> None:
    validation = validate_sites(project_root=project_root, sites_data=data, check_locations=False)
    if not validation["ok"]:
        raise JsonStructureError(
            "Invalid sites.json: " + "; ".join(validation["errors"])
        )
    save_json(SITES_FILE, data)


def update_sites_data(
    callback: Any,
    project_root: str | Path | None = None,
) -> dict[str, Any]:
    def update_and_validate(data: dict[str, Any]) -> dict[str, Any]:
        result = callback(data)
        updated = data if result is None else result
        validation = validate_sites(
            project_root=project_root,
            sites_data=updated,
            check_locations=False,
        )
        if not validation["ok"]:
            raise JsonStructureError(
                "Invalid sites.json: " + "; ".join(validation["errors"])
            )
        return updated

    return update_json(SITES_FILE, update_and_validate, SITES_DEFAULT)


def update_site_card(site_id: str, name: str, description: str) -> dict[str, str]:
    if not isinstance(name, str) or not isinstance(description, str):
        raise ValueError("Название и подпись должны быть текстом")
    name = name.strip()
    description = description.strip()
    for label, value, limit in (("Название", name, 80), ("Подпись", description, 200)):
        if len(value.encode("utf-16-le", errors="surrogatepass")) // 2 > limit:
            raise ValueError(f"{label} — максимум {limit} символов")
        if re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]", value):
            raise ValueError(f"{label} — только одна строка обычного текста")
    if not name:
        raise ValueError("Введите название сервиса")

    card = {"name": name, "description": description}

    def update(data):
        sites = data.get("sites", [])
        if not isinstance(sites, list):
            raise JsonStructureError("Invalid sites.json: 'sites' must be a list")
        for site in sites:
            if isinstance(site, dict) and site.get("id") == site_id and site.get("enabled", True):
                site.update(card)
                return
        raise KeyError(site_id)

    update_sites_data(update)
    return card


def _category_name(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Введите название категории")
    name = value.strip()
    if len(name) > 80:
        raise ValueError("Название категории — максимум 80 символов")
    if re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]", name):
        raise ValueError("Название категории должно быть одной строкой")
    return name


def _site_category(site: dict[str, Any]) -> str:
    return str(site.get("category") or "").strip()


def _initial_category_id(name: str) -> str:
    return uuid5(NAMESPACE_URL, "HUB_LII/category/" + name).hex


def update_site_category(name: str, *, site_id: str | None = None) -> dict[str, Any]:
    if site_id is None or name != "":
        name = _category_name(name)

    def update(data):
        categories = data.setdefault("categories", [])
        sites = data["sites"]
        known = set(categories) | {_site_category(site) for site in sites}
        if site_id is None:
            if name in known:
                raise ValueError("Категория уже существует")
            categories.append(name)
            data.setdefault("category_ids", {})[name] = uuid4().hex
            return
        site = next((site for site in sites if site["id"] == site_id and site.get("enabled", True)), None)
        if site is None:
            raise KeyError(site_id)
        if name not in known:
            raise ValueError("Категория не найдена")
        previous = _site_category(site)
        if previous == name:
            return
        if name:
            site["category"] = name
        else:
            site.pop("category", None)
        if previous and previous not in categories and all(_site_category(item) != previous for item in sites):
            categories.append(previous)

    return update_sites_data(update)


def edit_site_category(previous: str, name: str | None = None) -> dict[str, Any]:
    previous = _category_name(previous)
    if name is not None:
        name = _category_name(name)

    def update(data):
        categories = data.setdefault("categories", [])
        sites = data["sites"]
        members = [site for site in sites if _site_category(site) == previous]
        if previous not in categories and not members:
            raise KeyError(previous)
        if name == previous:
            return
        if name is not None and (name in categories or any(_site_category(site) == name for site in sites)):
            raise ValueError("Категория уже существует")
        ids = data.setdefault("category_ids", {})
        category_id = ids.pop(previous, _initial_category_id(previous))
        if name is not None:
            ids[name] = category_id
        if previous in categories:
            index = categories.index(previous)
            if name is None:
                categories.pop(index)
            else:
                categories[index] = name
        for site in members:
            if name is None:
                site.pop("category", None)
            else:
                site["category"] = name

    return update_sites_data(update)


def load_sites(*, include_category_ids: bool = False) -> list[dict[str, Any]]:
    data = load_sites_data()
    validation = validate_sites(sites_data=data, check_locations=False)
    if not validation["ok"]:
        raise JsonStructureError(
            "Invalid sites.json: " + "; ".join(validation["errors"])
        )
    sites = data["sites"]
    if include_category_ids:
        ids = data.get("category_ids", {})
        for site in sites:
            category = _site_category(site)
            if category:
                site["category_id"] = ids.get(category, _initial_category_id(category))
    return sites


def get_site_project_path(site: dict[str, Any], project_root: str | Path | None = None) -> Path | None:
    if project_root is None:
        project_root = PROJECT_ROOT
    project_root = as_path(project_root)

    script = str(site.get("path") or "").strip()
    if script:
        path = Path(os.path.expandvars(script)).expanduser()
        return path if path.is_absolute() else project_root / path

    folder = str(site.get("folder") or "").strip()
    if folder:
        return project_root / "Project" / folder

    return None


def get_site_startup_files(site: dict[str, Any]) -> list[str]:
    script = str(site.get("path") or "").strip()
    if script:
        return [Path(os.path.expandvars(script)).expanduser().name]

    startup_files = site.get("startup_files")

    if isinstance(startup_files, list) and startup_files:
        return [
            str(file_name)
            for file_name in startup_files
            if str(file_name).strip()
        ]

    entry = str(site.get("entry") or "").strip()
    if entry:
        return [entry]

    return []


def find_site(service_id: str) -> dict[str, Any] | None:
    service_id = normalize_service_id(service_id)
    for site in load_sites():
        if normalize_service_id(site.get("id")) == service_id:
            return site
    return None


def validate_sites(
    project_root: str | Path | None = None,
    sites_data: dict[str, Any] | None = None,
    *, check_locations: bool = True,
) -> dict[str, Any]:
    if project_root is None:
        project_root = PROJECT_ROOT
    project_root = as_path(project_root)

    result = {
        "ok": True,
        "errors": [],
        "warnings": [],
        "sites_count": 0,
    }

    try:
        if sites_data is None:
            sites_data = load_sites_data()
        if not isinstance(sites_data, dict):
            raise RuntimeError("sites.json must contain an object")
        sites = sites_data.get("sites")
        if not isinstance(sites, list):
            raise RuntimeError("sites.json field 'sites' must be a list")
        categories = sites_data.get("categories", [])
        if not isinstance(categories, list):
            raise RuntimeError("sites.json field 'categories' must be a list")
        names = [_category_name(name) for name in categories]
        if names != categories or len(set(names)) != len(names):
            raise RuntimeError("sites.json field 'categories' must contain unique, trimmed names")
        ids = sites_data.get("category_ids", {})
        if (not isinstance(ids, dict)
                or any(not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{32}", value) for value in ids.values())
                or len(set(ids.values())) != len(ids)):
            raise RuntimeError("sites.json field 'category_ids' must contain unique category IDs")
    except Exception as error:
        result["ok"] = False
        result["errors"].append(str(error))
        return result

    result["sites_count"] = len(sites)
    seen_ids = {}
    seen_ports = {}
    seen_locations = {}

    for index, site in enumerate(sites):
        label = f"site[{index}]"

        if not isinstance(site, dict):
            result["ok"] = False
            result["errors"].append(f"{label}: must be an object")
            continue

        service_id = site.get("id")
        service_name = site.get("name") or site.get("title")
        port = site.get("port")
        raw_folder = site.get("folder")
        folder = raw_folder.strip() if isinstance(raw_folder, str) else ""
        raw_path = site.get("path")
        script = raw_path.strip() if isinstance(raw_path, str) else ""
        site_type = str(site.get("type") or "").strip().lower()
        startup_files = get_site_startup_files(site)

        for flag in ('enabled', 'autostart'):
            if flag in site and type(site[flag]) is not bool:
                result['ok'] = False
                result['errors'].append(f'{label}: {flag} must be a boolean')

        if 'hub_module' in site:
            try:
                if not isinstance(site['hub_module'], dict):
                    raise ValueError('Некорректная запись модуля')
                validate_declarations(site['hub_module'].get('permissions', {}))
            except ValueError as error:
                result['ok'] = False
                result['errors'].append(f'{label}: {error}')

        if not isinstance(service_id, str) or not service_id.strip():
            result["ok"] = False
            result["errors"].append(f"{label}: id must be a non-empty string")

        if not isinstance(service_name, str) or not service_name.strip():
            result["ok"] = False
            result["errors"].append(f"{label}: name or title must be a non-empty string")

        if site_type not in ("", "site"):
            result["ok"] = False
            result["errors"].append(f"{label}: only Python sites are supported")

        if raw_folder is not None and not isinstance(raw_folder, str):
            result["ok"] = False
            result["errors"].append(f"{label}: folder must be a string")

        if raw_path is not None and (not script or Path(script).suffix.lower() != ".py"):
            result["ok"] = False
            result["errors"].append(f"{label}: path must name a Python (.py) file")

        if script and (folder or "entry" in site or "startup_files" in site):
            result["ok"] = False
            result["errors"].append(f"{label}: use either path to a script or folder with startup_files/entry")

        if not folder and not script:
            result["ok"] = False
            result["errors"].append(f"{label}: folder or Python file path is required")

        if isinstance(service_id, str) and service_id.strip():
            service_id_lower = normalize_service_id(service_id)
            if service_id_lower in seen_ids:
                result["ok"] = False
                result["errors"].append(f"{label}: duplicate id '{service_id}'")
            seen_ids[service_id_lower] = index

        if not script and port in (None, ""):
            result["ok"] = False
            result["errors"].append(f"{label}: port is required for a site")
        elif port not in (None, ""):
            if script:
                result["ok"] = False
                result["errors"].append(f"{label}: a script has no port")
            if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
                result["ok"] = False
                result["errors"].append(f"{label}: invalid port '{port}'")
            else:
                if port in seen_ports:
                    result["ok"] = False
                    result["errors"].append(f"{label}: duplicate port {port}")
                seen_ports[port] = index

        raw_startup_files = site.get("startup_files")
        if raw_startup_files is not None and not isinstance(raw_startup_files, list):
            result["ok"] = False
            result["errors"].append(f"{label}: startup_files must be a list")
            continue

        if isinstance(raw_startup_files, list):
            invalid_startup_values = [
                value
                for value in raw_startup_files
                if not isinstance(value, str) or not value.strip()
            ]
            if invalid_startup_values:
                result["ok"] = False
                result["errors"].append(
                    f"{label}: startup_files must contain non-empty strings"
                )

        if "entry" in site and (
            not isinstance(site["entry"], str) or not site["entry"].strip()
        ):
            result["ok"] = False
            result["errors"].append(f"{label}: entry must be a non-empty string")

        if not startup_files:
            result["ok"] = False
            result["errors"].append(f"{label}: startup_files or entry is required")
        elif any(Path(file_name).suffix.lower() != ".py" for file_name in startup_files):
            result["ok"] = False
            result["errors"].append(f"{label}: startup files must be Python (.py)")
        if not check_locations:
            continue

        service_path = get_site_project_path(site, project_root)
        if service_path is None:
            continue

        location_key = os.path.normcase(str(service_path.resolve(strict=False)))
        if location_key in seen_locations:
            result["ok"] = False
            result["errors"].append(f"{label}: duplicate location '{service_path}'")
        seen_locations[location_key] = index

        if script:
            if not service_path.is_file():
                result["ok"] = False
                result["errors"].append(f"{label}: Python file not found '{service_path}'")
        elif not service_path.is_dir():
            result["ok"] = False
            result["errors"].append(f"{label}: folder not found '{service_path}'")
        else:
            for file_name in startup_files:
                file_path = service_path / str(file_name)
                if not file_path.is_file():
                    result["ok"] = False
                    result["errors"].append(f"{label}: startup file not found '{file_path}'")

        if not startup_files:
            result["ok"] = False
            result["errors"].append(f"{label}: startup_files or entry is required")

    return result


def _service_config_operation(service_id, default=None, callback=None):
    service_id = normalize_service_id(service_id)
    if service_id == 'camlan':
        if callback is None:
            return load_json(CAMLAN_CONFIG_FILE, default)
        return update_json(CAMLAN_CONFIG_FILE, callback, default)
    fallback = clone_default(SERVICE_DEFAULTS.get(service_id, {}) if default is None else default)
    with json_file_lock(CONFIG_FILE):
        # Проверяем только запрошенный раздел. Данные остальных разделов сохраняем.
        document, recovered = _read_json_unlocked(CONFIG_FILE, {})
        try:
            current = document.get(service_id, fallback)
            validate_json_structure(current, fallback, CONFIG_FILE, f'$.{service_id}')
            current, _ = merge_missing_structure(current, fallback)
            current = apply_section(CONFIG_FILE, service_id, current)
        except JsonStructureError:
            from config_recovery import restore_broken
            document = restore_broken(CONFIG_FILE, CONFIG_DEFAULT,
                lambda data: _prepare_document(CONFIG_FILE, data, CONFIG_DEFAULT))
            current = clone_default(document.get(service_id, fallback))
            recovered = True
        original = clone_default(document)
        if callback is not None:
            result = callback(current)
            current = current if result is None else result
            validate_json_structure(current, fallback, CONFIG_FILE, f'$.{service_id}')
            current, _ = merge_missing_structure(current, fallback)
            current = apply_section(CONFIG_FILE, service_id, current)
        document[service_id] = current
        if recovered or document != original:
            _save_json_unlocked(CONFIG_FILE, document)
        return clone_default(current)

def get_service_config(service_id: str, default: Any = None) -> Any:
    return _service_config_operation(service_id, default)


def set_service_config(service_id: str, value: Any) -> None:
    _service_config_operation(service_id, callback=lambda current: value)


def update_service_config(service_id: str, callback: Any, default: Any = None) -> Any:
    if not callable(callback):
        raise TypeError('JSON update callback must be callable')
    return _service_config_operation(service_id, default, callback)


def get_service_port(service_id: str) -> int:
    site = find_site(service_id)
    if site is None:
        raise ValueError(f"Service not found in sites.json: {service_id}")
    if site.get('path'):
        raise ValueError(f"Python script has no port: {service_id}")
    return int(site.get("port"))


def write_log(service_id: str, ip: Any, action: Any, text: Any = "") -> None:
    def single_line(value: Any) -> str:
        return str(value).replace("\r", " ").replace("\n", " ")

    safe_service_id = normalize_service_id(single_line(service_id)).upper()
    safe_ip = single_line(ip)
    safe_action = single_line(action)
    safe_text = single_line(text)
    line = (
        f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] "
        f"[{safe_service_id}] "
        f"{safe_ip} "
        f"{safe_action} "
        f"{safe_text}\n"
    )

    with json_file_lock(LOG_FILE):
        append_limited_log(LOG_FILE, line)


def install_flask_error_logging(app: Any, service_id: str) -> None:
    """Записываем в общий журнал только необработанные ошибки запросов Flask."""

    try:
        from flask import has_request_context
        from flask import request
    except ImportError:
        return

    @app.teardown_request
    def log_unhandled_request_error(error: BaseException | None) -> None:
        if error is None or getattr(error, "project_logged", False):
            return

        if isinstance(
            error,
            (
                BrokenPipeError,
                ConnectionAbortedError,
                ConnectionResetError,
                GeneratorExit,
            )
        ):
            return

        try:
            client_ip = "unknown"
            endpoint = "-"
            method = "-"

            if has_request_context():
                client_ip = request.remote_addr or "unknown"
                endpoint = request.endpoint or "-"
                method = request.method

            if getattr(error, "sqlite_errorname", None):
                code = error.sqlite_errorname
            elif isinstance(error, OSError) and error.errno is not None:
                code = str(error.errno)
            else:
                code = "-"

            write_log(
                service_id,
                client_ip,
                "ERROR",
                f"exception={type(error).__name__} endpoint={endpoint} method={method} code={code}",
            )
        except Exception:
            # Ошибка записи в журнал не должна приводить к новой ошибке запроса.
            pass
