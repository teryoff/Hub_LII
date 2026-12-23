"""Объявленные модулем права и их проекция для сторонних приложений."""
import re
import unicodedata


PERMISSION_ID = re.compile(r'[a-z][a-z0-9_-]{0,62}', re.ASCII)


def validate_declarations(value):
    if not isinstance(value, dict):
        raise ValueError('permissions должен быть объектом с ID и названиями разрешений')
    for key, label in value.items():
        if not isinstance(key, str) or not PERMISSION_ID.fullmatch(key):
            raise ValueError('Некорректный ID разрешения модуля')
        if (not isinstance(label, str) or not label.strip() or len(label) > 128
                or any(unicodedata.category(char).startswith('C') for char in label)):
            raise ValueError('Некорректное название разрешения модуля')
    return {key: label.strip() for key, label in value.items()}


def declarations(sites):
    return {site['id']: site['hub_module'].get('permissions', {})
            for site in sites if 'hub_module' in site}


def validate_assignments(value, declared):
    if not isinstance(value, dict):
        raise ValueError('Некорректные разрешения модулей')
    for module_id, permissions in value.items():
        if (module_id not in declared or not isinstance(permissions, list)
                or any(not isinstance(key, str) or key not in declared[module_id] for key in permissions)):
            raise ValueError('Разрешения содержат неизвестный модуль или право')
    return {module_id: list(dict.fromkeys(keys)) for module_id, keys in value.items() if keys}


def assigned_permissions(user, declared):
    if user.get('is_admin') is True:
        return {module_id: list(keys) for module_id, keys in declared.items() if keys}
    grants = user['module_permissions']
    return {module_id: [key for key in keys if key in declared[module_id]]
            for module_id, keys in grants.items() if module_id in declared}


def module_accounts(accounts, sites):
    declared = declarations(site for site in sites if site.get('enabled', True))
    users = {}
    for user_id, user in accounts['users'].items():
        admin = user.get('is_admin') is True
        grants = assigned_permissions(user, declared)
        users[user_id] = {
            'is_admin': admin,
            'module_permissions': {module_id: keys for module_id, keys in grants.items()
                                   if keys and (admin or module_id in user.get('allowed_services', []))},
        }
    return {'users': users}
