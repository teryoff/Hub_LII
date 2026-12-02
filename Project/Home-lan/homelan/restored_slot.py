"""Проверяем журналы установки и восстанавливаем пути к уже восстановленной сети."""
from copy import deepcopy
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from common_config import CONFIG_DIR, read_json_resource, save_json, update_named_config
from config_errors import ConfigReadError
from home_network_backup import DIRECTORY, validate_data, verify, snapshot_lock


def read_marker(root):
    path = Path(root) / 'bootstrap.json'
    if not path.exists():
        return None
    try:
        value = read_json_resource(path)
    except ConfigReadError as error:
        raise ValueError('Повреждён журнал подготовки HomeLAN; данные сети сохранены') from error
    if (not isinstance(value, dict) or not isinstance(value.get('id'), str) or not value['id']
            or not isinstance(value.get('slot'), str) or not value['slot']
            or type(value.get('complete')) is not bool
            or not isinstance(value.get('coordinator'), str)
            or type(value.get('port')) is not int or not 1 <= value['port'] <= 65535):
        raise ValueError('Неполный журнал подготовки HomeLAN; данные сети сохранены')
    if (not value['complete'] and 'network_restore' not in value
            and value.get('phase') not in ('assembling', 'prepared')):
        raise ValueError('Неизвестный этап подготовки HomeLAN; данные сети сохранены')
    return value


def repair_existing(root):
    """Подхватываем только один подходящий восстановленный слот без распаковки и генерации ключей."""
    from . import update_files as files, update_package as package
    from .network_backup import _selected, _finish_restore
    root = files.local(root)
    files.no_running_slots(root)
    directory = files.local(root / 'slots')
    if not directory.is_dir():
        raise ValueError('Нет существующего слота для восстановления путей HomeLAN')
    slots = list(directory.iterdir())
    if len(slots) != 1 or not slots[0].is_dir() or not slots[0].name.startswith('restored-'):
        raise ValueError('Нужен ровно один восстановленный слот HomeLAN; автоматическое переключение отменено')
    slot = files.slot(root, slots[0].name)
    records = []

    def prepare(config):
        # Соблюдаем порядок блокировок сборщика снимков: сначала документы HomeLAN, затем снимок.
        with snapshot_lock(CONFIG_DIR):
            metadata = package.manifest(slot / 'package')
            vendor = validate_data(slot / 'data')
            backup = CONFIG_DIR / DIRECTORY
            snapshot = verify(backup)
            original = validate_data(backup)
            if metadata['id'] != snapshot['package_id']:
                raise ValueError('Версия компонентов не совпадает с сохранённой сетью HomeLAN')
            for key in ('network_key', 'pan_id', 'ext_pan_id', 'channel'):
                if vendor.get('advanced', {}).get(key) != original.get('advanced', {}).get(key):
                    raise ValueError('Параметры Zigbee-сети отличаются; переключение отменено')
            if vendor.get('serial') != original.get('serial'):
                raise ValueError('Подключение координатора отличается; переключение отменено')
            from common_config import load_named_config
            secret = load_named_config('homelan_secrets')['mqtt']
            mqtt = vendor['mqtt']
            if secret != dict(username=mqtt.get('user', ''), password=mqtt.get('password', '')):
                raise ValueError('Учётные данные MQTT не соответствуют восстановленному слоту')
            endpoint = urlsplit(mqtt['server'])
            if endpoint.scheme != 'mqtt' or endpoint.hostname not in ('127.0.0.1', 'localhost'):
                raise ValueError('Неожиданный MQTT-адрес в восстановленной сети')
            if config['installation']['requested']:
                raise ValueError('Есть незавершённое изменение координатора; переключение отменено')
            for item in config['supervisor'].values():
                current = Path(item['cwd'])
                if item['mode'] != 'managed' or (current.is_dir() and current != slot):
                    raise ValueError('Настроена другая установка HomeLAN; переключение отменено')
            zigbee = config['integrations']['zigbee']
            if (zigbee['host'] not in ('127.0.0.1', 'localhost') or zigbee['tls']
                    or zigbee['port'] != (endpoint.port or 1883)
                    or zigbee['base_topic'] != mqtt.get('base_topic', 'zigbee2mqtt')):
                raise ValueError('Настройки MQTT не соответствуют данным восстановленного слота')
            previous = _selected(config)
            wanted = deepcopy(previous)
            processes = package.processes(slot, metadata)
            for name in ('broker', 'zigbee'):
                for key in ('executable', 'arguments', 'cwd', 'environment'):
                    wanted['supervisor'][name][key] = processes[name][key]
            wanted['updates'].update(root=str(root), active_slot=slot.name)
            marker = dict(id=metadata['id'], slot=slot.name, complete=False,
                          coordinator=urlsplit(vendor['serial']['port']).hostname or '',
                          port=endpoint.port or 1883,
                          network_restore=dict(previous=previous, wanted=wanted))
            try:
                read_marker(root)
            except ValueError:
                path = files.local(root / 'bootstrap.json')
                path.replace(path.with_name('bootstrap.json.broken-' + uuid4().hex))
            save_json(root / 'bootstrap.json', marker)
            records.append(marker)

    update_named_config('homelan', prepare)
    _finish_restore(root, records[0])
    print('HomeLAN: пути существующего слота и журнал восстановления согласованы.', flush=True)
    return True
