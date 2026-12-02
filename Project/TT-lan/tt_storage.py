"""Личные настройки ленты аккаунта."""
from flask import abort, g

from common_config import (
    TTLAN_USER_CONFIG_DEFAULT, update_user_config,
)


def current_account():
    account = getattr(g, "account", None)
    if not isinstance(account, dict) or not account.get("user_id"):
        abort(401)
    return account


def read_preferences():
    account = current_account()
    def normalize(data):
        data['blacklist'] = [file for file in data['blacklist'] if file not in data['likes']]
    return update_user_config(account["user_id"], "ttlan", normalize, TTLAN_USER_CONFIG_DEFAULT)


def set_liked(filename, liked):
    account = current_account()

    def change(data):
        likes = data['likes']
        if liked and filename not in likes:
            likes.append(filename)
        elif not liked and filename in likes:
            likes.remove(filename)
        if liked and filename in data['blacklist']:
            data['blacklist'].remove(filename)

    return update_user_config(account["user_id"], "ttlan", change,
                              TTLAN_USER_CONFIG_DEFAULT)["likes"]


def dislike_video(filename):
    account = current_account()

    def hide(blacklist):
        if filename not in blacklist:
            blacklist.append(filename)

    def unlike(likes):
        if filename in likes:
            likes.remove(filename)

    def update(data):
        hide(data["blacklist"])
        unlike(data["likes"])

    update_user_config(account["user_id"], "ttlan", update, TTLAN_USER_CONFIG_DEFAULT)


def browser_storage_prefix():
    account = current_account()
    # Сохраняем существующие предпочтения браузера администратора. Другим пользователям они не копируются.
    return "ttlan" if account.get("is_admin") is True else f'ttlan-{account["user_id"]}'
