"""Хранилище FinanceLAN выбирается по аккаунту, прошедшему авторизацию."""
from copy import deepcopy
from flask import abort, g
from common_config import (
    FINANCELAN_CONFIG_DEFAULT, load_named_config, update_named_config,
    load_user_config, update_user_config,
)


def initial_user_config():
    admin = load_named_config("financelan", FINANCELAN_CONFIG_DEFAULT)
    config = deepcopy(FINANCELAN_CONFIG_DEFAULT)
    for field in ("company_name", "currency"):
        if isinstance(admin.get(field), str):
            config[field] = admin[field]
    categories = admin.get("categories")
    if isinstance(categories, list) and all(isinstance(item, str) for item in categories):
        config["categories"] = deepcopy(categories)
    return config


def current_account():
    account = getattr(g, "account", None)
    if not isinstance(account, dict) or not account.get("user_id"):
        abort(401)
    return account


def load_finance_config():
    account = current_account()
    if account.get("is_admin") is True:
        return load_named_config("financelan", FINANCELAN_CONFIG_DEFAULT)
    return load_user_config(account["user_id"], "financelan", FINANCELAN_CONFIG_DEFAULT,
                            initial_default=initial_user_config,
                            initial_fields=('company_name','currency','categories'))


def update_finance_config(callback):
    account = current_account()
    if account.get("is_admin") is True:
        return update_named_config("financelan", callback, FINANCELAN_CONFIG_DEFAULT)
    return update_user_config(account["user_id"], "financelan", callback, FINANCELAN_CONFIG_DEFAULT,
                              initial_default=initial_user_config,
                              initial_fields=('company_name','currency','categories'))
