"""Делегированные права на управление. Просмотр определяется доступом к сервису CamLAN."""
ACTIONS=('restart','settings','add','hide')


def normalize_cam_permissions(value):
    value=value if isinstance(value,dict) else {}
    return {key:value.get(key) is True for key in ACTIONS}


def validate_cam_permissions(value):
    if not isinstance(value,dict) or set(value)!=set(ACTIONS) or any(type(value[key]) is not bool for key in ACTIONS):
        raise ValueError('Некорректные права CamLAN')
    return normalize_cam_permissions(value)


def cam_permissions_for(account):
    account=account or {}
    return dict.fromkeys(ACTIONS,True) if account.get('is_admin') is True else normalize_cam_permissions(account.get('cam_permissions'))
