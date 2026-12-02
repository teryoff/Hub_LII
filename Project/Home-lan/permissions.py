"""Права аккаунта без побочных эффектов. Импорт не запускает HomeLAN."""
from account_access_rules import HOME_SETTINGS_RULES, action_allowed, resource_allowed

ACTIONS = ('control', 'dashboard_control')
# Сохраняемый флаг control обозначает права на настройки. Они также дают управление на главной.

def normalize_home_permissions(value):
    value = value if isinstance(value, dict) else {}
    settings = value.get('control') is True
    return {'control': settings, 'dashboard_control': settings or value.get('dashboard_control') is True}

def validate_home_permissions(value):
    if (not isinstance(value, dict) or 'control' not in value or set(value) - set(ACTIONS)
            or any(type(flag) is not bool for flag in value.values())):
        raise ValueError('Некорректные права HomeLAN')
    return normalize_home_permissions(value)

def home_permissions_for(account):
    if account.get('is_admin') is True:
        return {key: True for key in ACTIONS}
    return normalize_home_permissions(account.get('home_permissions'))


def home_settings_allowed(account):
    return home_permissions_for(account)['control']


def home_control_allowed(account):
    return any(home_permissions_for(account).values())


def home_can_open_settings(account):
    return home_settings_allowed(account) or any(action_allowed(account, key) for key in HOME_SETTINGS_RULES)


def home_scenario_allowed(account, scenario_id):
    return action_allowed(account, 'home_run_scenarios') and resource_allowed(account, 'home_scenarios', scenario_id)


def home_room_allowed(account, room_id):
    return resource_allowed(account, 'home_rooms', room_id or '__unassigned__')
