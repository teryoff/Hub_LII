"""Снимки и восстановление данных в только что распакованный офлайн-комплект."""
from copy import deepcopy
import os
from pathlib import Path
import shutil
from threading import Event, Thread
from urllib.parse import urlsplit
from uuid import uuid4

from common_config import CONFIG_DIR, load_named_config, save_json, update_named_config
from home_network_backup import DIRECTORY, refresh, verify, snapshot_lock, validate_data, local, source_slot, digest


def _selected(config):
    return dict(supervisor=deepcopy(config['supervisor']), updates=deepcopy(config['updates']),
                zigbee=deepcopy(config['integrations']['zigbee']))


def _finish_restore(root, marker):
    """Завершаем перенос путей после сбоя с сохранением существующей сети."""
    recovery = marker.get('network_restore')
    if (not isinstance(recovery, dict) or set(recovery) != {'previous', 'wanted'}
            or any(not isinstance(recovery[key], dict)
                   or set(recovery[key]) != {'supervisor', 'updates', 'zigbee'} for key in recovery)):
        raise ValueError('Повреждён журнал восстановления путей HomeLAN; настройки не изменены')
    from . import update_files as files, update_package as package
    from deployment.install_bundle import probe
    slot = files.slot(root, marker['slot'])
    files.no_running_slots(root)
    package.manifest(slot / 'package')
    validate_data(slot / 'data')
    probe(slot)
    def commit(config):
        if _selected(config) not in (recovery['previous'], recovery['wanted']):
            raise ValueError('Настройки изменились во время восстановления сети; данные сохранены')
        wanted = recovery['wanted']
        config['supervisor'], config['updates'] = wanted['supervisor'], wanted['updates']
        config['integrations']['zigbee'] = wanted['zigbee']
        config['installation']['requested'] = False
    update_named_config('homelan', commit)
    if _selected(load_named_config('homelan')) != recovery['wanted']:
        raise ValueError('Не удалось подтвердить сохранение путей HomeLAN; журнал восстановления сохранён')
    complete = {key: value for key, value in marker.items() if key != 'network_restore'}
    complete['complete'] = True
    save_json(root / 'bootstrap.json', complete)


class NetworkBackup:
    def __init__(self):
        from .diagnostics import StateLog
        self.diagnostics = StateLog()
        self.closed = Event()
        self.worker = None
        self.error = ''

    def tick(self):
        try:
            refresh(CONFIG_DIR)
            if self.error:self.diagnostics.changed('network-backup','ready')
            self.error = ''
        except Exception as error:
            if not self.error:
                print('HomeLAN: не удалось обновить резервные данные сети; прежняя копия сохранена.', flush=True)
            self.error = 'Не удалось обновить резервные данные сети'
            self.diagnostics.changed('network-backup','error',type(error).__name__)

    def start(self):
        self.worker = Thread(target=self._loop, name='homelan-network-backup', daemon=True)
        self.worker.start()

    def _loop(self):
        while not self.closed.wait(20):
            self.tick()

    def stop(self):
        self.closed.set()
        if self.worker:
            self.worker.join()  # Завершаем создание снимка до остановки компонентов.


def restore_missing(root, bundle):
    """Восстанавливаем только отсутствующую установку. Существующие слоты сохраняются."""
    root = local(Path(root))
    backup = CONFIG_DIR / DIRECTORY
    marker_path = root / 'bootstrap.json'
    from .restored_slot import read_marker, repair_existing
    if marker_path.exists():
        try:
            marker = read_marker(root)
        except ValueError:
            return repair_existing(root)
        if 'network_restore' in marker:
            _finish_restore(root, marker)
            return True
        config = load_named_config('homelan')
        if marker['complete'] and all(row['mode'] == 'managed' for row in config['supervisor'].values()):
            try:
                configured = source_slot(config)
                usable = configured is not None and configured.is_dir() and all(
                    Path(row['executable']).is_file() and Path(row['cwd']) == configured
                    for row in config['supervisor'].values())
            except ValueError:
                usable = False
            if not usable:
                return repair_existing(root)
        return False
    if not backup.exists():
        return False
    try:
        configured = source_slot(load_named_config('homelan'))
    except ValueError:
        configured = None
    if configured is not None and configured.exists():
        return False  # Рабочая управляемая установка может находиться в другом корне.
    if (root / 'slots').exists():
        return repair_existing(root)
    from . import update_files as files, update_package as package
    from deployment.install_bundle import descriptor, probe

    def restore(config):
        previous = _selected(config)
        with snapshot_lock(CONFIG_DIR):
            manifest = verify(backup)
            metadata, archive = descriptor(bundle)
            if metadata['id'] != manifest['package_id']:
                raise ValueError('Бэкап сети создан другой версией компонентов; нужен соответствующий офлайн-пакет')
            configuration = validate_data(backup)
            mqtt = configuration.get('mqtt', {})
            endpoint = urlsplit(mqtt.get('server', ''))
            if endpoint.scheme != 'mqtt' or endpoint.hostname not in {'127.0.0.1', 'localhost'}:
                raise ValueError('Бэкап сети использует неподдерживаемый MQTT-адрес')
            credentials = load_named_config('homelan_secrets')['mqtt']
            if credentials != dict(username=mqtt.get('user', ''), password=mqtt.get('password', '')):
                raise ValueError('Пароль MQTT в конфиге не соответствует резервной копии сети')
            port = endpoint.port or 1883
            root.mkdir(parents=True, exist_ok=True, mode=0o700)
            files.root_path(root)
            files.no_running_slots(root)
            slot = files.slot(root, 'restored-' + uuid4().hex)
            slot.mkdir(parents=True, mode=0o700)
            try:
                package.unpack(archive, slot / 'package')
                package.manifest(slot / 'package')
                for name, checksum in manifest['files'].items():
                    source = local(backup / name)
                    destination = files.child(slot / 'data', name)
                    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    with source.open('rb') as src, destination.open('xb') as dst:
                        shutil.copyfileobj(src, dst)
                        dst.flush()
                        os.fsync(dst.fileno())
                    destination.chmod(0o600)
                    if digest(destination) != checksum:
                        raise ValueError('Данные резервной копии изменились при восстановлении')
                # На новой системе Linux может не быть прежнего пользователя службы.
                import pwd
                user = pwd.getpwuid(os.geteuid()).pw_name
                broker = slot / 'data/broker/mosquitto.conf'
                lines = broker.read_text(encoding='utf-8').splitlines()
                lines = [line for line in lines if not line.lstrip().startswith('user ')]
                broker.write_text('user ' + user + '\n' + '\n'.join(lines) + '\n', encoding='utf-8')
                probe(slot)  # Проверяем только нативные зависимости, без запуска брокера и радио.
                config['supervisor'] = package.processes(slot)
                config['updates'].update(root=str(root), active_slot=slot.name)
                config['integrations']['zigbee'].update(enabled=True, host='127.0.0.1', port=port,
                    base_topic=mqtt.get('base_topic', 'zigbee2mqtt'), tls=False)
                # Сетевой ключ, PAN ID и пароль MQTT здесь не генерируются.
                marker = dict(id=metadata['id'], slot=slot.name, complete=False,
                    coordinator=urlsplit(configuration['serial']['port']).hostname or '', port=port,
                    network_restore=dict(previous=previous, wanted=_selected(config)))
                save_json(root / 'bootstrap.json', marker)
            except Exception:
                if marker_path.exists():
                    raise  # Этот слот теперь принадлежит опубликованному журналу восстановления.
                # Только созданный этим процессом слот, проверенный в локальном корне компонентов.
                files.tree(slot)
                if slot.parent != root / 'slots' or not slot.name.startswith('restored-'):
                    raise ValueError('Небезопасный путь восстановления HomeLAN')
                shutil.rmtree(slot)
                if not any((root / 'slots').iterdir()):
                    (root / 'slots').rmdir()
                raise
        print('HomeLAN: данные Zigbee-сети и Mosquitto восстановлены из Config.', flush=True)

    previous_mask = os.umask(0o077)
    try:
        update_named_config('homelan', restore)
        _finish_restore(root, read_marker(root))
    finally:
        os.umask(previous_mask)
    return True
