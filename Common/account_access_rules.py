"""Разрешения аккаунтов, уточняющие права на сервисы и действия."""
PHOTO_RULES = (
    'photo_download', 'photo_upload', 'photo_view_shared',
    'photo_create_album', 'photo_create_shared', 'photo_create_encrypted',
    'photo_delete_file', 'photo_delete_album', 'photo_restore', 'photo_purge',
    'photo_rename_album', 'photo_change_cover',
)
BOOLEAN_RULES = (
    'home_run_scenarios', 'home_edit_scenarios', 'home_components', 'home_relays', 'cam_live', 'cam_archive',
    'note_publish', 'board_draw', 'drive_download', *PHOTO_RULES,
)
LIST_RULES = ('home_rooms', 'home_scenarios', 'cam_cameras', 'info_clients')
HOME_SETTINGS_RULES = ('home_edit_scenarios', 'home_components', 'home_relays')


def new_access_rules():
    defaults = dict.fromkeys(BOOLEAN_RULES, False)
    defaults.update(cam_live=True, drive_download=True)
    defaults.update(dict.fromkeys(PHOTO_RULES, True))
    defaults.update(dict.fromkeys(LIST_RULES))
    return defaults


def normalize_access_rules(account):
    account = account or {}
    stored = account.get('access_rules') or {}
    old_home = account.get('home_permissions') or {}
    old_settings = old_home.get('control') is True
    defaults = dict.fromkeys(HOME_SETTINGS_RULES, old_settings)
    defaults['home_run_scenarios'] = old_settings or old_home.get('dashboard_control') is True
    # Существующий запрет создания действует на все виды до явной настройки каждого из них.
    create_albums = stored.get('photo_create_album', True)
    defaults.update(photo_create_shared=create_albums, photo_create_encrypted=create_albums)
    return {
        **{key: stored.get(key, defaults.get(key, True)) is True
           for key in BOOLEAN_RULES},
        **{key: stored.get(key) for key in LIST_RULES},
    }


def action_allowed(account, key):
    return account.get('is_admin') is True or normalize_access_rules(account)[key]


def allowed_ids(account, key):
    return None if account.get('is_admin') is True else normalize_access_rules(account)[key]


def resource_allowed(account, key, identity):
    allowed = allowed_ids(account, key)
    return allowed is None or identity in allowed


def info_client_allowed(account, hostname):
    hostname = hostname.casefold()
    clients = allowed_ids(account, 'info_clients')
    return hostname == 'server' or clients is None or any(value.casefold() == hostname for value in clients)


def validate_access_rules(value):
    if not isinstance(value, dict) or value.keys() - {*BOOLEAN_RULES, *LIST_RULES}:
        raise ValueError('Неизвестные поля прав доступа')
    result = {}
    for key, item in value.items():
        if key in BOOLEAN_RULES:
            if type(item) is not bool:
                raise ValueError('Для действия укажите разрешение или запрет')
        elif item is not None:
            if (not isinstance(item, list) or len(item) > 4096
                    or any(not isinstance(i, str) or not i.strip() or len(i) > 256
                           or any(ord(c) < 32 for c in i) for i in item)):
                raise ValueError('Некорректный список доступных объектов')
            item = list(dict.fromkeys(i.casefold() if key == 'info_clients' else i for i in item))
        result[key] = item
    return result
