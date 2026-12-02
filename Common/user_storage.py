"""Синхронизация чтения и удаления личных конфигов в пределах Config/users."""
import os
from pathlib import Path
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


def delete_user_directory(user_id):
    """Вызывающий код удерживает user_storage_lock и убедился, что аккаунт не принадлежит администратору."""
    try:
        directory = _checked_directory(user_id)
        if directory is None:
            return
        def failed(error):
            raise error
        # Перед удалением проверяем, что внутри нет ссылок и точек повторной обработки.
        for root, folders, files in os.walk(directory, followlinks=False, onerror=failed):
            for name in folders + files:
                info = (Path(root) / name).lstat()
                if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                    raise ValueError('В личной папке обнаружены ссылки; удаление отменено')
        # Непосредственно перед рекурсивным удалением проверяем точный разрешённый путь.
        directory = _checked_directory(user_id)
        if directory is not None:
            shutil.rmtree(directory)
    except (OSError, ValueError) as error:
        raise ValueError('Не удалось удалить личную папку. Аккаунт сохранён; проверьте доступ и повторите удаление.') from error
