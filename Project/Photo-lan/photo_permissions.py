"""Дополнительные права аккаунта PhotoLAN поверх прав конкретного альбома."""
from account_access_rules import action_allowed
from photo_paths import PhotoError


CREATE_RULES = {
    'personal': 'photo_create_album',
    'shared': 'photo_create_shared',
    'encrypted': 'photo_create_encrypted',
}
DENIED = {
    'photo_create_album': 'Создание личных альбомов запрещено',
    'photo_create_shared': 'Создание общих альбомов запрещено',
    'photo_create_encrypted': 'Создание зашифрованных альбомов запрещено',
    'photo_delete_file': 'Удаление файлов запрещено',
    'photo_delete_album': 'Удаление альбомов запрещено',
    'photo_restore': 'Восстановление из корзины запрещено',
    'photo_purge': 'Очистка корзины запрещена',
    'photo_rename_album': 'Переименование альбомов запрещено',
    'photo_change_cover': 'Смена обложки запрещена',
}


def require_action(account, rule):
    if not action_allowed(account, rule):
        raise PhotoError(DENIED[rule], 403)


def require_trash_action(account, action, *, album=False):
    if action == 'trash':
        require_action(account, 'photo_delete_album' if album else 'photo_delete_file')
    elif action == 'restore':
        require_action(account, 'photo_restore')
    elif action == 'purge':
        require_action(account, 'photo_purge')


def page_rights(account):
    creation = {kind: action_allowed(account, rule) for kind, rule in CREATE_RULES.items()}
    creation['shared'] = creation['shared'] and action_allowed(account, 'photo_view_shared')
    actions = {rule: action_allowed(account, rule) for rule in DENIED if rule not in CREATE_RULES.values()}
    return {'create': creation, **actions}
