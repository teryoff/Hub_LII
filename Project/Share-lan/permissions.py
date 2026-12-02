"""Права конкретного аккаунта на операции с файлами ShareLAN."""

ACTIONS = ("download", "upload", "delete")


def normalize_share_permissions(value):
    value = value if isinstance(value, dict) else {}
    return {key: value.get(key) is True for key in ACTIONS}


def validate_share_permissions(value):
    if not isinstance(value, dict) or set(value) != set(ACTIONS):
        raise ValueError("Некорректные права ShareLAN")
    if any(type(value[key]) is not bool for key in ACTIONS):
        raise ValueError("Права ShareLAN должны быть переключателями")
    return normalize_share_permissions(value)


def share_permissions_for(account):
    account = account or {}
    if account.get("is_admin") is True:
        return dict.fromkeys(ACTIONS, True)
    return normalize_share_permissions(account.get("share_permissions"))
