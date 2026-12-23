"""Создание аккаунтов и выдача их публичного списка. Все записи идут через общие транзакции."""
import secrets
import math
import unicodedata

from werkzeug.security import generate_password_hash
from common_config import load_named_config, update_named_config, load_sites
from account_auth import ACCOUNTS_DEFAULT, ADMIN_ONLY_SERVICES, account_time_ms, active_account_ban
from user_storage import user_storage_lock, delete_user_directory
from service_permissions.drivelan import normalize_permissions, validate_permissions
from service_permissions.hub import normalize_hub_permissions, validate_hub_permissions
from service_permissions.infolan import normalize_info_permissions, validate_info_permissions
from service_permissions.sharelan import normalize_share_permissions, validate_share_permissions
from service_permissions.homelan import normalize_home_permissions, validate_home_permissions
from service_permissions.wholan import normalize_who_permissions, validate_who_permissions
from service_permissions.camlan import normalize_cam_permissions, validate_cam_permissions
from account_access_rules import new_access_rules, normalize_access_rules, validate_access_rules
from module_permissions import assigned_permissions, declarations, validate_assignments


def public_accounts():
    data = load_named_config('hub_accounts', ACCOUNTS_DEFAULT)
    declared = declarations(load_sites())
    now_ms = account_time_ms()
    return [dict(user_id=key, username=user.get('username', ''),
                 is_admin=user.get('is_admin') is True,
                 ban=active_account_ban(user, now_ms),
                 logout_disabled=user.get('logout_disabled') is True,
                 photo_quota_gb=user.get('photo_quota_gb', 0),
                 access_rules=normalize_access_rules(user),
                 drive_permissions=normalize_permissions(user.get('drive_permissions')),
                 info_permissions=normalize_info_permissions(user.get('info_permissions')),
                 share_permissions=normalize_share_permissions(user.get('share_permissions')),
                 home_permissions=normalize_home_permissions(user.get('home_permissions')),
                 who_permissions=normalize_who_permissions(user.get('who_permissions')),
                 cam_permissions=normalize_cam_permissions(user.get('cam_permissions')),
                 hub_permissions=normalize_hub_permissions(user.get('hub_permissions')),
                 module_permissions=assigned_permissions(user, declared),
                 allowed_services=user.get('allowed_services', []))
            for key, user in data['users'].items() if isinstance(user, dict)]


def create_account(payload):
    if not isinstance(payload, dict) or set(payload) - {'username', 'password', 'allowed_services'}:
        raise ValueError('Некорректные поля аккаунта')
    username = payload.get('username')
    password = payload.get('password')
    services = payload.get('allowed_services', [])
    if not isinstance(username, str):
        raise ValueError('Укажите логин')
    username = unicodedata.normalize('NFKC', username).strip()
    if not 1 <= len(username) <= 128 or any(unicodedata.category(c).startswith('C') for c in username):
        raise ValueError('Логин должен содержать от 1 до 128 символов без управляющих знаков')
    if username.casefold() == 'admin':
        raise ValueError('Логин admin зарезервирован')
    if not isinstance(password, str) or not password.strip() or len(password) > 1024:
        raise ValueError('Укажите пароль длиной до 1024 символов')
    registered = {s['id'] for s in load_sites()} - ADMIN_ONLY_SERVICES
    if not isinstance(services, list) or any(not isinstance(s, str) or s not in registered for s in services):
        raise ValueError('Список сервисов содержит неизвестные ID')
    user_id = secrets.token_hex(16)
    user = dict(user_id=user_id, username=username, password_hash=generate_password_hash(password),
                access_rules=new_access_rules(),
                drive_permissions=normalize_permissions(None),
                info_permissions=normalize_info_permissions(None),
                share_permissions=normalize_share_permissions(None),
                home_permissions=normalize_home_permissions(None),
                who_permissions=normalize_who_permissions(None),
                cam_permissions=normalize_cam_permissions(None),
                hub_permissions=normalize_hub_permissions(None),
                module_permissions={},
                is_admin=False, logout_disabled=False, photo_quota_gb=0, allowed_services=list(dict.fromkeys(services)))

    def add(data):
        if any(unicodedata.normalize('NFKC', str(u.get('username', ''))).strip().casefold() == username.casefold()
               for u in data['users'].values() if isinstance(u, dict)):
            raise ValueError('Такой логин уже существует')
        if user_id in data['users']:
            raise ValueError('Не удалось создать ID, повторите попытку')
        data['users'][user_id] = user
    update_named_config('hub_accounts', add, ACCOUNTS_DEFAULT)
    return {key: value for key, value in user.items() if key != 'password_hash'}


def update_account_services(user_id, payload):
    if not isinstance(payload, dict) or 'allowed_services' not in payload or payload.keys() - {
            'allowed_services', 'drive_permissions', 'hub_permissions', 'info_permissions', 'share_permissions',
            'home_permissions', 'who_permissions', 'cam_permissions', 'logout_disabled', 'photo_quota_gb', 'access_rules',
            'module_permissions'}:
        raise ValueError('Разрешено изменять только права доступа')
    rules = validate_access_rules(payload['access_rules']) if 'access_rules' in payload else None
    if 'logout_disabled' in payload and type(payload['logout_disabled']) is not bool:
        raise ValueError('Запрет выхода должен быть включён или выключен')
    if 'photo_quota_gb' in payload and (type(payload['photo_quota_gb']) not in (int,float)
            or not math.isfinite(payload['photo_quota_gb']) or payload['photo_quota_gb'] < 0
            or payload['photo_quota_gb'] > 1000000000):
        raise ValueError('Объём PhotoLAN должен быть неотрицательным числом; 0 — без ограничения')
    drive = validate_permissions(payload['drive_permissions']) if 'drive_permissions' in payload else None
    hub = validate_hub_permissions(payload['hub_permissions']) if 'hub_permissions' in payload else None
    info = validate_info_permissions(payload['info_permissions']) if 'info_permissions' in payload else None
    share = validate_share_permissions(payload['share_permissions']) if 'share_permissions' in payload else None
    home = validate_home_permissions(payload['home_permissions']) if 'home_permissions' in payload else None
    who = validate_who_permissions(payload['who_permissions']) if 'who_permissions' in payload else None
    cam = validate_cam_permissions(payload['cam_permissions']) if 'cam_permissions' in payload else None
    services = payload['allowed_services']
    sites = load_sites()
    registered = {s['id'] for s in sites} - ADMIN_ONLY_SERVICES
    modules = validate_assignments(payload['module_permissions'], declarations(sites)) if 'module_permissions' in payload else None
    if not isinstance(services, list) or any(not isinstance(s, str) or s not in registered for s in services):
        raise ValueError('Список сервисов содержит неизвестные ID')
    def update(data):
        user = data['users'].get(user_id)
        if not isinstance(user, dict):
            raise ValueError('Аккаунт не найден')
        if user_id == 'admin' or user.get('is_admin') is True:
            raise ValueError('Права администратора изменять нельзя')
        user['allowed_services'] = list(dict.fromkeys(services))
        if 'photo_quota_gb' in payload:
            user['photo_quota_gb'] = payload['photo_quota_gb']
        if 'logout_disabled' in payload:
            user['logout_disabled'] = payload['logout_disabled']
        if drive is not None:
            user['drive_permissions'] = drive
        if hub is not None:
            user['hub_permissions'] = hub
        if info is not None:
            user['info_permissions'] = info
        if share is not None:
            user['share_permissions'] = share
        if home is not None:
            user['home_permissions'] = home
        if who is not None:
            user['who_permissions'] = normalize_who_permissions(user.get('who_permissions')) | who
        if cam is not None:
            user['cam_permissions'] = cam
        if modules is not None:
            user['module_permissions'] = modules
        if rules is not None:
            user.setdefault('access_rules', {}).update(rules)
    update_named_config('hub_accounts', update, ACCOUNTS_DEFAULT)


def set_account_ban(user_id, payload=None, *, remove=False):
    if not remove:
        if not isinstance(payload, dict) or payload.keys() != {'duration_seconds'}:
            raise ValueError('Укажите срок блокировки')
        duration = payload['duration_seconds']
        if duration is not None and (type(duration) is not int or duration <= 0):
            raise ValueError('Срок должен быть положительным целым числом секунд')

    def update(data):
        user = data['users'].get(user_id)
        if not isinstance(user, dict):
            raise ValueError('Аккаунт не найден')
        if user_id == 'admin' or user.get('is_admin') is True:
            raise ValueError('Администратора заблокировать нельзя')
        if remove:
            user.pop('ban', None)
            return
        started = account_time_ms()
        expires = None if duration is None else started + duration * 1000
        if expires is not None and expires > 253402300799999:
            raise ValueError('Дата окончания блокировки слишком далека')
        user['ban'] = {'started_at_ms':started, 'expires_at_ms':expires}
        # Аннулируем действующие сессии и переходы при входе в той же транзакции, что и бан.
        # Сохраняем поколение сессии после истечения или ручного снятия бана.
        user['session_epoch'] = secrets.token_hex(16)

    data = update_named_config('hub_accounts', update, ACCOUNTS_DEFAULT)
    return data['users'][user_id].get('ban')


def reset_user_password(user_id, payload):
    if not isinstance(payload, dict) or set(payload) != {'password'}:
        raise ValueError('Укажите новый пароль')
    password = payload['password']
    if not isinstance(password, str) or not password.strip() or len(password) > 1024:
        raise ValueError('Укажите пароль длиной до 1024 символов')
    password_hash = generate_password_hash(password)
    def update(data):
        user = data['users'].get(user_id)
        if not isinstance(user, dict):
            raise ValueError('Аккаунт не найден')
        if user_id == 'admin' or user.get('is_admin') is True:
            raise ValueError('Этот сброс доступен только для обычных аккаунтов')
        user['password_hash'] = password_hash
    update_named_config('hub_accounts', update, ACCOUNTS_DEFAULT)


def delete_account(user_id):
    def remove(data):
        user = data['users'].get(user_id)
        if not isinstance(user, dict):
            raise ValueError('Аккаунт не найден')
        if user_id == 'admin' or user.get('is_admin') is True:
            raise ValueError('Удаление администратора запрещено')
        delete_user_directory(user_id)
        del data['users'][user_id]
    # Удаление аккаунта аннулирует его сессии ещё до этой очистки.
    def cleanup(data):
        data['sessions'] = {key: value for key, value in data['sessions'].items()
                            if value.get('user_id') != user_id}
    with user_storage_lock(user_id):
        update_named_config('hub_accounts', remove, ACCOUNTS_DEFAULT)
        update_named_config('hub_sessions', cleanup, {'schema_version':1, 'sessions':{}})
