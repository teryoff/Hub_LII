"""Проверенные локальные снимки сети HomeLAN без исполняемых файлов, журналов и вложенных ZIP."""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import time
from uuid import uuid4

DIRECTORY = 'homelan_network_backup'
PREVIOUS = '.homelan-network-previous'
MAX_BYTES = 256 * 1024 ** 2
MAX_FILES = 4096


def local(path):
    path = Path(path)
    if not path.is_absolute() or str(path).startswith(('\\\\', '//')):
        raise ValueError('Резервирование HomeLAN требует локальные абсолютные пути')
    for item in (*reversed(path.parents), path):
        if item.exists() or item.is_symlink():
            info = item.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                raise ValueError('Ссылки в данных HomeLAN не поддерживаются')
    return path


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def read_json(path):
    with local(path).open(encoding='utf-8-sig') as stream:
        return json.load(stream)


def source_slot(config):
    """Только активный управляемый слот. Произвольные адреса отдельных устройств не используем."""
    supervisor = config.get('supervisor', {})
    if any(supervisor.get(name, {}).get('mode') != 'managed' for name in ('broker', 'zigbee')):
        return None
    updates = config.get('updates', {})
    root = local(updates.get('root', ''))
    name = updates.get('active_slot', '')
    import re
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}', name):
        raise ValueError('Не указан активный слот HomeLAN')
    slot = local(root / 'slots' / name)
    expected = slot / 'data' / 'zigbee'
    actual = Path(supervisor['zigbee'].get('environment', {}).get('ZIGBEE2MQTT_DATA', ''))
    if actual != expected or Path(supervisor['broker'].get('cwd', '')) != slot:
        raise ValueError('Пути компонентов HomeLAN не соответствуют активному слоту')
    return slot


def inventory(data):
    result = {}
    total = 0
    for component in ('zigbee', 'broker'):
        base = local(data / component)
        if not base.is_dir():
            raise ValueError('Нет данных ' + component + ' для резервирования HomeLAN')
        for directory, folders, files in os.walk(base, followlinks=False):
            folders[:] = sorted(name for name in folders if name not in {'log', 'logs', '__pycache__'})
            for name in folders:
                local(Path(directory) / name)
            for name in sorted(files):
                if name.endswith(('.log', '.lock', '.tmp', '~')) or name.startswith('.'):
                    continue
                path = local(Path(directory) / name)
                info = path.stat()
                if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
                    raise ValueError('Специальный файл в данных HomeLAN')
                total += info.st_size
                if total > MAX_BYTES or len(result) >= MAX_FILES:
                    raise ValueError('Превышен размер резервных данных HomeLAN')
                result[path.relative_to(data).as_posix()] = (info.st_size, info.st_mtime_ns, digest(path))
    for required in ('zigbee/configuration.yaml', 'broker/mosquitto.conf', 'broker/passwords'):
        if required not in result:
            raise ValueError('Неполные данные сети HomeLAN: ' + required)
    return result


def validate_data(data):
    import yaml
    configuration = yaml.safe_load((data / 'zigbee/configuration.yaml').read_text(encoding='utf-8'))
    if not isinstance(configuration, dict) or not configuration.get('serial', {}).get('port') or not configuration.get('advanced', {}).get('network_key'):
        raise ValueError('Неполные параметры Zigbee-сети')
    database = data / 'zigbee/database.db'
    if database.exists():
        for line in database.read_text(encoding='utf-8').splitlines():
            if line.strip() and not isinstance(json.loads(line), dict):
                raise ValueError('Повреждена база Zigbee-устройств')
    coordinator = data / 'zigbee/coordinator_backup.json'
    if coordinator.exists() and not isinstance(read_json(coordinator), dict):
        raise ValueError('Повреждён бэкап координатора')
    return configuration


def _write_json(path, value):
    import common_config as c
    c._save_json_unlocked(path, value)


def _remove_private(path, config_dir):
    path, config_dir = local(path), local(config_dir)
    if path.parent != config_dir or not (path.name == PREVIOUS or path.name.startswith('.homelan-network-building-')):
        raise ValueError('Небезопасный путь временной копии HomeLAN')
    if path.exists():
        # Перед рекурсивным удалением проверяем все вложенные пути, включая точки повторной обработки.
        for directory, folders, files in os.walk(path, followlinks=False):
            for name in folders + files:
                local(Path(directory) / name)
        shutil.rmtree(path)


def verify(directory):
    directory = local(directory)
    manifest = read_json(directory / 'manifest.json')
    if not isinstance(manifest, dict) or manifest.get('version') != 1 or manifest.get('platform') != 'linux-x64':
        raise ValueError('Неподдерживаемая резервная копия сети HomeLAN')
    expected = manifest.get('files')
    if not isinstance(expected, dict):
        raise ValueError('Нет контрольных сумм сети HomeLAN')
    actual = inventory(directory)
    if {name: value[2] for name, value in actual.items()} != expected:
        raise ValueError('Контрольные суммы сети HomeLAN не совпадают')
    validate_data(directory)
    return manifest


@contextmanager
def snapshot_lock(config_dir):
    from common_config import json_file_lock
    with json_file_lock(Path(config_dir) / 'homelan-network-backup'):
        yield


def _publish(config_dir, config, staging=None, *, recover=False):
    """Под блокировками документа и снимка выполняются только проверки выбранного снимка и переименования."""
    import common_config as c
    target, previous = config_dir / DIRECTORY, config_dir / PREVIOUS
    with c.json_file_lock(config_dir / 'homelan-documents'), snapshot_lock(config_dir):
        if read_json(config_dir / 'homelan.json') != config:
            raise ValueError('Настройки HomeLAN изменились при резервировании; повторим')
        if recover:
            if not target.exists() and previous.exists():
                previous.rename(target)
            return
        if staging is None:
            return
        if previous.exists():
            raise ValueError('Предыдущая резервная копия ещё не освобождена')
        if target.exists():
            target.rename(previous)
        try:
            staging.rename(target)
        except OSError:
            if not target.exists() and previous.exists():
                previous.rename(target)
            raise


def _build_snapshot(config_dir, config, force):
    # Отдельная блокировка сборки синхронизирует запись. Читатели опубликованного снимка
    # берут snapshot_lock. Вычисление хешей выполняется вне этой блокировки, чтобы не задерживать транзакцию документа.
    target, previous = config_dir / DIRECTORY, config_dir / PREVIOUS
    if not target.exists() and previous.exists():
        verify(previous)
        _publish(config_dir, config, recover=True)
    slot = source_slot(config)
    if slot is None:
        return False
    source = slot / 'data'
    before = inventory(source)
    hashes = {name: value[2] for name, value in before.items()}
    if target.exists():
        old = verify(target)
        if 'zigbee/database.db' in old['files'] and 'zigbee/database.db' not in hashes:
            raise ValueError('База Zigbee исчезла; прежняя резервная копия сохранена')
        if old['files'] == hashes and not force:
            _publish(config_dir, config)
            return False
    package = read_json(slot / 'package/manifest.json')
    staging = config_dir / ('.homelan-network-building-' + uuid4().hex)
    staging.mkdir(mode=0o700)
    try:
        for name in hashes:
            destination = staging / name
            destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with (source / name).open('rb') as src, destination.open('xb') as dst:
                shutil.copyfileobj(src, dst)
                dst.flush()
                os.fsync(dst.fileno())
            destination.chmod(0o600)
        if inventory(source) != before:
            raise ValueError('Данные Zigbee менялись при копировании; повторим позже')
        _write_json(staging / 'manifest.json', dict(version=1, platform='linux-x64',
            package_id=package['id'], created_at=datetime.now(timezone.utc).isoformat(), files=hashes))
        verify(staging)
        _remove_private(previous, config_dir)
        _publish(config_dir, config, staging)
        return True
    finally:
        _remove_private(staging, config_dir)


def refresh(config_dir, *, force=False):
    """Обновляем снимок перед сборкой ZIP Hub и каждые 20 секунд. Windows не открывает пути Linux."""
    if sys.platform != 'linux':
        return False
    import common_config as c
    config_dir = local(Path(config_dir))
    with c.json_file_lock(config_dir / 'homelan-network-build'):
        for attempt in range(3):
            try:
                with c.json_file_lock(config_dir / 'homelan-documents'):
                    path = config_dir / 'homelan.json'
                    if not path.exists():
                        return False
                    config = read_json(path)
                return _build_snapshot(config_dir, config, force)
            except (OSError, ValueError):
                if attempt == 2:
                    raise
                time.sleep(0.05)
