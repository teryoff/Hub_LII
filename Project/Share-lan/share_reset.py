"""Очистка общей папки под штатной блокировкой хранилища и с учётом правил корзины."""
import os

from common_config import CONFIG_DIR, PROJECT_ROOT, get_service_config
from service_folders import configured_path, fallback_path, resolve_folder
from share_quota import storage_lock
from share_storage import is_link
from share_trash import TrashError, move_to_trash, remove_permanently


class ResetError(TrashError):
    def __init__(self, message, status=409, removed=0):
        super().__init__(message, status)
        self.removed = removed


def reset_files():
    removed = 0
    try:
        with storage_lock():
            config = get_service_config('sharelan')
            root = resolve_folder('sharelan', config.get('share_folder'), writable=True)
            if is_link(root):
                raise ResetError('Папка ShareLAN не должна быть ссылкой')
            root = root.resolve()
            project, configs = PROJECT_ROOT.resolve(), CONFIG_DIR.resolve()
            fallback = fallback_path('sharelan').resolve()
            if (os.path.ismount(root) or root == root.parent or root == project
                    or project.is_relative_to(root) or configs.is_relative_to(root)
                    or root.is_relative_to(project) and root != fallback
                    or root.is_relative_to(configs) and root != fallback):
                raise ResetError('Для очистки нужна отдельная папка ShareLAN, а не диск или папка проекта/конфигов')
            protected = {fallback_path('sharelan', trash=True).resolve()}
            configured_trash = configured_path(config.get('trash_folder'))
            if configured_trash is not None:
                protected.add(configured_trash.resolve())
            if not config['skip_trash']:
                protected.add(resolve_folder('sharelan', config.get('trash_folder'), writable=True, trash=True).resolve())
            if any(root.is_relative_to(path) for path in protected):
                raise ResetError('Папка ShareLAN совпадает с корзиной или находится внутри неё')

            def clear(directory):
                nonlocal removed
                for source in list(directory.iterdir()):
                    if is_link(source) or source in protected:
                        continue
                    # Сохраняем вложенную корзину и очищаем остальные папки рядом с ней.
                    if any(path.is_relative_to(source) for path in protected):
                        if source.is_dir():
                            clear(source)
                        continue
                    if not source.exists():
                        continue
                    if config['skip_trash']:
                        remove_permanently(source)
                    else:
                        move_to_trash(source, config.get('trash_folder', ''))
                    removed += 1

            clear(root)
            return removed
    except ResetError:
        raise
    except (TrashError, OSError, TimeoutError) as error:
        raise ResetError('Очистка ShareLAN не завершена. Удалено объектов: '
                         + str(removed) + '. Проверьте доступ и свободное место перед повтором.',
                         getattr(error, 'status', 503), removed) from error
