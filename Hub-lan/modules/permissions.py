"""Права аккаунта на отдельные карточки Hub. Общие административные действия исключены."""
ACTIONS = ("start", "autostart", "restart", "stop")
ENDPOINT_ACTIONS = {"api_start": "start", "api_toggle_autostart": "autostart",
                    "api_restart": "restart", "api_stop": "stop"}


def normalize_hub_permissions(value):
    if value is None:
        return {key: key == "start" for key in ACTIONS}
    value = value if isinstance(value, dict) else {}
    return {key: value.get(key) is True for key in ACTIONS}


def validate_hub_permissions(value):
    if not isinstance(value, dict) or set(value) != set(ACTIONS) or any(type(value[key]) is not bool for key in ACTIONS):
        raise ValueError("Некорректные права управления карточками Hub")
    return normalize_hub_permissions(value)
