"""Синхронизация чтения и удаления личных конфигов в пределах Config/users."""
import os
from pathlib import Path
import re
import shutil
import stat


class UserConfigUnavailable(RuntimeError):
    pass


def user_storage_lock(user_id):
    from common_config import CONFIG_DIR, get_user_config_file, json_file_lock
    try:
        get_user_config_file(user_id, '_storage')
    except (OSError, ValueError) as error:
        raise ValueError('Недопустимая или недоступная личная папка пользователя') from error
    # Храним блокировку процесса за пределами удаляемой папки.
    return json_file_lock(CONFIG_DIR / f'.user-storage-{user_id}')


def require_active_user(user_id):
    from common_config import load_named_config
    user = load_named_config('hub_accounts')['users'].get(user_id)
    if not isinstance(user, dict) or user.get('user_id', user_id) != user_id:
        raise UserConfigUnavailable('Аккаунт удалён или недоступен')


def _plain_directory(path):
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode)
            or getattr(info, 'st_file_attributes', 0) & 0x400):
        raise ValueError('Личная папка должна быть обычной папкой без ссылок')


def _checked_directory(user_id):
    from common_config import CONFIG_DIR, get_user_config_file
    directory = get_user_config_file(user_id, '_storage').parent
    users = CONFIG_DIR / 'users'
    if not users.exists() and not users.is_symlink():
        return None
    _plain_directory(users)
    if not directory.exists() and not directory.is_symlink():
        return None
    _plain_directory(directory)
    expected = CONFIG_DIR.resolve() / 'users'
    if users.resolve() != expected or directory.resolve() != expected / user_id:
        raise ValueError('Личная папка находится за пределами Config/users')
    return directory


def _validate_tree(directory):
    def failed(error):
        raise error
    for root, folders, files in os.walk(directory, followlinks=False, onerror=failed):
        for name in folders + files:
            info = (Path(root) / name).lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                raise ValueError('В личной папке обнаружены ссылки; удаление отменено')


def _module_user_directories(user_id):
    from common_config import PROJECT_ROOT
    root = PROJECT_ROOT / 'Modules_config'
    if not root.exists() and not root.is_symlink():
        return []
    _plain_directory(root)
    matches = []
    for module in sorted(root.iterdir()):
        if not re.fullmatch(r'[a-z][a-z0-9-]{0,62}', module.name):
            continue
        if not module.is_dir() and not module.is_symlink():
            continue
        _plain_directory(module)
        users = module / 'users'
        if not users.exists() and not users.is_symlink():
            continue
        _plain_directory(users)
        directory = users / user_id
        if directory.exists() or directory.is_symlink():
            _plain_directory(directory)
            if directory.resolve() != root.resolve() / module.name / 'users' / user_id:
                raise ValueError('Личная папка выходит за пределы данных модуля')
            matches.append(directory)
    return matches


def delete_user_directory(user_id):
    """Вызывающий код удерживает user_storage_lock и убедился, что аккаунт не принадлежит администратору."""
    try:
        directory = _checked_directory(user_id)
        modules = _module_user_directories(user_id)
        for path in ([directory] if directory else []) + modules:
            _validate_tree(path)
        checked = _checked_directory(user_id)
        checked_modules = _module_user_directories(user_id)
        if directory != checked or modules != checked_modules:
            raise ValueError('Личные папки изменились во время проверки')
        for path in ([checked] if checked else []) + checked_modules:
            shutil.rmtree(path)
    except (OSError, ValueError) as error:
        raise ValueError('Не удалось удалить личную папку. Аккаунт сохранён; проверьте доступ и повторите удаление.') from error
