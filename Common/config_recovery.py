"""Сохраняем повреждённые рабочие конфиги рядом с их восстановленными версиями."""
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from config_errors import ConfigReadError


def recovery_default(path, fallback):
    import common_config as c
    from schemas.registry import PERSONAL
    path = Path(path).absolute()
    for registered, default in c.JSON_FILE_DEFAULTS.items():
        if path == registered:
            return c.clone_default(default)
    if (path.parent.parent.parent == c.CONFIG_DIR and path.parent.parent.name == 'users'
            and path.suffix == '.json' and path.stem in PERSONAL):
        return c.clone_default(fallback)
    raise ConfigReadError('No recovery defaults for ' + path.name)


def archive_broken(path):
    """Вызывающий код удерживает блокировку документа или всего HomeLAN. Предыдущие копии не перезаписываем."""
    import common_config as c
    path = Path(path).absolute()
    allowed = path.parent == c.CONFIG_DIR or (
        path.parent.parent.parent == c.CONFIG_DIR and path.parent.parent.name == 'users') or (
        path in {c.INFOLAN_DISK_HEALTH_FILE, c.HUB_SESSIONS_FILE, c.HUB_RUNTIME_FILE, c.HOMELAN_RUNTIME_FILE}
        and path.parent.resolve() == path.parent)
    if not allowed or path.is_symlink():
        raise ConfigReadError('Cannot archive config outside its local directory')
    if not path.exists():
        return None
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f')
    target = path.with_name(path.name + '.broken-' + stamp + '-' + uuid4().hex)
    if target.exists():
        raise FileExistsError('Damaged config archive already exists')
    path.rename(target)
    return target


def restore_broken(path, fallback, prepare, *, publish=True):
    # Проверяем встроенные дефолты перед переносом пользовательских данных.
    replacement = prepare(recovery_default(path, fallback))
    archive_broken(path)
    if publish:
        import common_config as c
        c._save_json_unlocked(path, replacement)
    return replacement
