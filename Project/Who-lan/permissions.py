"""Права конкретного аккаунта на поиск и управление устройствами WhoLAN."""
NETLAN_ACTIONS = ('netlan_view', 'netlan_add', 'netlan_edit', 'netlan_delete',
                  'netlan_diagnose', 'netlan_clear', 'netlan_export')
LEGACY_REQUIRED = {'scan', 'register', 'modify', 'delete', 'ping'}
ACTIONS = ('scan', 'network_add', 'register', 'modify', 'delete', 'ping', *NETLAN_ACTIONS)


def normalize_who_permissions(value):
    value = value if isinstance(value, dict) else {}
    return {key: value.get(key) is True for key in ACTIONS}


def validate_who_permissions(value):
    if (not isinstance(value, dict) or not LEGACY_REQUIRED <= value.keys() <= set(ACTIONS)
            or any(type(item) is not bool for item in value.values())):
        raise ValueError('Некорректные права WhoLAN')
    return dict(value)


def who_permissions_for(account):
    account = account or {}
    if account.get('is_admin') is True:
        return dict.fromkeys(ACTIONS, True)
    return normalize_who_permissions(account.get('who_permissions'))
