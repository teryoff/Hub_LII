"""Загружаем весь документ колеса по аккаунту, прошедшему авторизацию."""
from flask import abort, g
from common_config import (
    get_lydka_config, update_lydka_config, load_user_config, update_user_config,
)


def current_account():
    account = getattr(g, "account", None)
    if not isinstance(account, dict) or not account.get("user_id"):
        abort(401)
    return account


def history_owner():
    account = current_account()
    return ('admin',) if account.get('is_admin') is True else ('user', account['user_id'])


def load_account_config(default):
    account = current_account()
    if account.get("is_admin") is True:
        return get_lydka_config(default)
    return load_user_config(account["user_id"], "lydka", default)


def update_account_config(callback, default):
    account = current_account()
    if account.get("is_admin") is True:
        return update_lydka_config(callback, default)
    return update_user_config(account["user_id"], "lydka", callback, default)
