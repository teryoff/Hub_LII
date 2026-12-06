"""Права конкретного аккаунта на действия InfoLAN."""

ACTIONS = ("wake", "restart", "shutdown", "server_restart", "wake_add", "wake_delete", "client_add", "client_delete")


def normalize_info_permissions(value):
    value = value if isinstance(value, dict) else {}
    return {key: value.get(key) is True for key in ACTIONS}


def validate_info_permissions(value):
    if not isinstance(value, dict) or set(value) != set(ACTIONS):
        raise ValueError("Некорректные права InfoLAN")
    if any(type(value[key]) is not bool for key in ACTIONS):
        raise ValueError("Права InfoLAN должны быть переключателями")
    return normalize_info_permissions(value)


def info_permissions_for(account):
    account = account or {}
    if account.get("is_admin") is True:
        return dict.fromkeys(ACTIONS, True)
    return normalize_info_permissions(account.get("info_permissions"))


def command_allowed(account, hostname, command):
    if command not in ("restart", "shutdown"):
        return False
    permissions = info_permissions_for(account)
    if str(hostname).casefold() == "server":
        return command == "restart" and permissions["server_restart"]
    return permissions[command]
