"""Личные закрепления панели. Общие корни DriveLAN не копируются в профили пользователей."""
from flask import abort, g
from common_config import DRIVELAN_USER_CONFIG_DEFAULT, load_user_config, update_user_config
from drive_core import DriveError, DriveStorage


def account_id():
    account = getattr(g, "account", None)
    if not isinstance(account, dict) or not account.get("user_id"):
        abort(401)
    return account["user_id"]


def personal_pins():
    config = load_user_config(account_id(), "drivelan", DRIVELAN_USER_CONFIG_DEFAULT)
    return DriveStorage.normalize_taskbar_pins(config["taskbar_pins"])


def save_personal_pins(value, allowed_roots):
    pins = DriveStorage.normalize_taskbar_pins(value)
    if any(pin["rootId"] not in allowed_roots for pin in pins):
        raise DriveError("Нет доступа к диску закреплённого объекта", 403)
    if any(":" in pin["path"] or "\x00" in pin["path"] for pin in pins):
        raise DriveError("Некорректный путь закрепления", 400)

    def update(config):
        # Сохранение видимого списка не должно стирать временно недоступные закрепления.
        hidden = [pin for pin in DriveStorage.normalize_taskbar_pins(config["taskbar_pins"])
                  if pin["rootId"] not in allowed_roots]
        if len(hidden) + len(pins) > 100:
            raise DriveError("Допускается не более 100 закреплений", 400)
        config["taskbar_pins"] = hidden + pins

    update_user_config(account_id(), "drivelan", update, DRIVELAN_USER_CONFIG_DEFAULT)
    return pins
