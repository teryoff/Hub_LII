"""Работа с аккаунтами и сессиями независимо от Flask и процессов сервисов."""
from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from time import time_ns

from werkzeug.security import check_password_hash

from common_config import load_named_config, load_sites, update_named_config
from common_config import HUB_ACCOUNTS_DEFAULT as ACCOUNTS_DEFAULT
from common_config import HUB_SESSIONS_DEFAULT as SESSIONS_DEFAULT
from service_permissions.drivelan import normalize_permissions
from service_permissions.hub import normalize_hub_permissions
from service_permissions.infolan import normalize_info_permissions
from service_permissions.sharelan import normalize_share_permissions
from service_permissions.homelan import normalize_home_permissions
from service_permissions.wholan import normalize_who_permissions
from service_permissions.camlan import normalize_cam_permissions
from account_access_rules import normalize_access_rules

ADMIN_ONLY_SERVICES = frozenset()
SESSION_AGE = 365 * 24 * 60 * 60
MAX_SESSIONS = 4096


class AccountBanned(Exception):
    def __init__(self, user_id, ban):
        self.user_id = user_id
        self.ban = ban
        message = ('Аккаунт заблокирован бессрочно' if ban['expires_at_ms'] is None
                   else 'Аккаунт временно заблокирован')
        super().__init__(message)


def account_time_ms():
    return time_ns() // 1_000_000


def active_account_ban(user, now_ms=None):
    ban = user.get('ban')
    if ban is None:
        return None
    if now_ms is None:
        now_ms = account_time_ms()
    if ban['expires_at_ms'] is None or now_ms < ban['expires_at_ms']:
        return ban
    return None


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _session_stamp(user):
    password_hash = user['password_hash']
    epoch = user.get('session_epoch')
    return digest(password_hash + '\0' + epoch) if epoch else digest(password_hash)


def _users():
    users = load_named_config("hub_accounts", ACCOUNTS_DEFAULT).get("users")
    return users if isinstance(users, dict) else {}


def account_ban_for(user_id):
    user = _users().get(user_id)
    return active_account_ban(user) if isinstance(user, dict) else None


def _account(user_id, user):
    if (not isinstance(user_id, str) or not user_id
            or not isinstance(user, dict)
            or user.get("user_id", user_id) != user_id
            or not isinstance(user.get("username"), str)
            or not user["username"]
            or not isinstance(user.get("password_hash"), str)
            or not user["password_hash"]):
        return None
    services = user.get("allowed_services", [])
    return {
        "id": user_id,
        "user_id": user_id,
        "username": user["username"],
        "is_admin": user.get("is_admin") is True,
        "logout_disabled": user.get("logout_disabled") is True,
        "photo_quota_gb": user.get("photo_quota_gb", 0),
        "access_rules": normalize_access_rules(user),
        "drive_permissions": normalize_permissions(user.get("drive_permissions")),
        "info_permissions": normalize_info_permissions(user.get("info_permissions")),
        "share_permissions": normalize_share_permissions(user.get("share_permissions")),
        "home_permissions": normalize_home_permissions(user.get("home_permissions")),
        "who_permissions": normalize_who_permissions(user.get("who_permissions")),
        "cam_permissions": normalize_cam_permissions(user.get("cam_permissions")),
        "hub_permissions": normalize_hub_permissions(user.get("hub_permissions")),
        "allowed_services": [value for value in services if isinstance(value, str)]
        if isinstance(services, list) else [],
    }


def can_logout(account):
    return bool(account) and (account.get('is_admin') is True
                              or account.get('logout_disabled') is not True)


def can_access_service(account, service_id):
    """Передавайте сюда только аккаунт, определённый сервером. Не используйте JSON запроса."""
    if not account or not isinstance(service_id, str) or active_account_ban(account):
        return False
    if service_id in ADMIN_ONLY_SERVICES and account.get('is_admin') is not True:
        return False
    registered = {site["id"] for site in load_sites()
                  if isinstance(site, dict) and isinstance(site.get("id"), str)}
    return service_id in registered and (
        account.get("is_admin") is True
        or service_id in account.get("allowed_services", [])
    )


def live_session(row, now):
    if not isinstance(row, dict):
        return False
    try:
        created = datetime.fromisoformat(row.get('created_at', ''))
        return now - timedelta(seconds=SESSION_AGE) < created <= now + timedelta(minutes=5)
    except (TypeError, ValueError, OverflowError):
        return False


def prune_sessions(data):
    now = datetime.now(timezone.utc)
    sessions = {key: row for key, row in data['sessions'].items() if live_session(row, now)}
    data['sessions'] = {key: row for key, row in sessions.items()
                        if not row.get('parent') or row['parent'] in sessions}
    data['handoffs'] = {key: row for key, row in data.get('handoffs', {}).items()
                        if row['parent'] in data['sessions'] and row['expires_at'] > now.timestamp()}


def resolve_session(token):
    if (not isinstance(token, str) or len(token) != 64
            or any(c not in "0123456789abcdef" for c in token)):
        return None
    sessions = load_named_config("hub_sessions", SESSIONS_DEFAULT).get("sessions")
    saved = sessions.get(digest(token)) if isinstance(sessions, dict) else None
    now = datetime.now(timezone.utc)
    if not live_session(saved, now) or not isinstance(saved.get("user_id"), str):
        return None
    if saved.get('parent'):
        parent = sessions.get(saved['parent'])
        if (not live_session(parent, now) or parent.get('parent')
                or parent.get('user_id') != saved['user_id']
                or parent.get('password_stamp') != saved.get('password_stamp')):
            return None
    user_id = saved["user_id"]
    user = _users().get(user_id)
    account = _account(user_id, user)
    if not account or active_account_ban(user) or saved.get("password_stamp") != _session_stamp(user):
        return None
    return account


def login_with_password(username, password, previous_token="", *, admin_only=False):
    previous_account = resolve_session(previous_token) if previous_token else None
    if previous_account and not can_logout(previous_account):
        return None
    generation = load_named_config("hub_sessions", SESSIONS_DEFAULT).get("generation", 0)
    if not isinstance(password, str) or len(password) > 1024:
        return None
    matches = [(key, user) for key, user in _users().items()
               if isinstance(user, dict) and user.get("username") == username]
    if len(matches) != 1:
        return None
    user_id, user = matches[0]
    account = _account(user_id, user)
    if not account:
        return None
    if account["is_admin"] and user_id != "admin":
        return None
    if admin_only and not account["is_admin"]:
        return None
    try:
        if not check_password_hash(user["password_hash"], password):
            return None
    except ValueError:
        return None
    ban = active_account_ban(user)
    if ban:
        raise AccountBanned(user_id, ban)
    token = secrets.token_hex(32)
    saved = False

    def save_session(data):
        nonlocal saved
        # Вход, начатый до общего сброса сессий, не должен создавать сессию после сброса.
        if data.get("generation", 0) != generation:
            return
        prune_sessions(data)
        if previous_token:
            _remove_session_family(data, digest(previous_token))
        if len(data['sessions']) >= MAX_SESSIONS:
            return
        data["sessions"][digest(token)] = {
            "user_id": user_id,
            "password_stamp": _session_stamp(user),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        saved = True

    update_named_config("hub_sessions", save_session, SESSIONS_DEFAULT)
    return token if saved and resolve_session(token) else None


def revoke_session(token):
    def remove_session(data):
        _remove_session_family(data, digest(token))
    update_named_config("hub_sessions", remove_session, SESSIONS_DEFAULT)


def _remove_session_family(data, key):
    parent = data['sessions'].get(key, {}).get('parent') or key
    data['sessions'] = {identity:row for identity,row in data['sessions'].items()
                        if identity != parent and row.get('parent') != parent}
    data['handoffs'] = {identity:row for identity,row in data.get('handoffs', {}).items()
                        if row.get('parent') != parent}


def revoke_all_sessions():
    def reset(data):
        data["sessions"] = {}
        data['handoffs'] = {}
        data["generation"] = secrets.token_hex(32)
    update_named_config("hub_sessions", reset, SESSIONS_DEFAULT)


def verify_admin_password(user_id, password):
    user = _users().get(user_id)
    if not _account(user_id, user) or user.get('is_admin') is not True:
        return False
    if not isinstance(password, str) or len(password) > 1024:
        return False
    try:
        return check_password_hash(user['password_hash'], password)
    except ValueError:
        return False
