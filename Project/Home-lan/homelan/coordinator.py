"""Настройка TCP-координатора с сохранением сети Zigbee и ключей MQTT."""
from copy import deepcopy
import os
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from common_config import update_named_config, save_json
from home_network_backup import source_slot, local
from schemas.home import lan_address
from .models import HomeError


def public_settings(core):
    config = core.store.config()
    result = deepcopy(config['installation'])
    # В старых установках фактический адрес сохранялся только в YAML компонента.
    if not result['coordinator']:
        slot = source_slot(config)
        if slot and (slot / 'data/zigbee/configuration.yaml').is_file():
            settings = yaml.safe_load(local(slot / 'data/zigbee/configuration.yaml').read_text(encoding='utf-8'))
            endpoint = urlsplit(settings.get('serial', {}).get('port', '') if isinstance(settings, dict) else '')
            if endpoint.scheme == 'tcp' and lan_address(endpoint.hostname):
                result.update(coordinator=endpoint.hostname, coordinator_port=endpoint.port or 6638)
    return result


def save_settings(core, data):
    if (not isinstance(data, dict) or set(data) != {'coordinator', 'coordinator_port'}
            or not lan_address(data['coordinator']) or type(data['coordinator_port']) is not int
            or not 1 <= data['coordinator_port'] <= 65535):
        raise HomeError('Укажите локальный IPv4 координатора и порт от 1 до 65535')
    config = core.store.config()
    if source_slot(config) is None and (config['integrations']['zigbee']['host']
            or config['integrations']['zigbee']['enabled']):
        raise HomeError('Для внешнего Zigbee2MQTT координатор настраивается в самом Zigbee2MQTT', 'EXTERNAL', 409)
    if getattr(getattr(core, 'updates', None), 'block_commands', False):
        # После сбоя первой настройки адрес можно изменить. Начатое обновление нужно завершить.
        if getattr(core.updates, 'record', lambda: {})().get('phase') not in (None, 'committed', 'rolled_back'):
            raise HomeError('Дождитесь завершения обновления Zigbee', 'BUSY', 409)
    def change(doc):
        doc['installation'].update(data, requested=True)
    update_named_config('homelan', change)
    return dict(ok=True, restart_required=True)


def _write_endpoint(slot, installation):
    path = local(slot / 'data/zigbee/configuration.yaml')
    settings = yaml.safe_load(path.read_text(encoding='utf-8'))
    if not isinstance(settings, dict) or not isinstance(settings.get('serial'), dict):
        raise ValueError('Некорректная конфигурация Zigbee2MQTT; подключение не изменено')
    settings['serial']['port'] = f"tcp://{installation['coordinator']}:{installation['coordinator_port']}"
    temporary = local(path.with_name('configuration.yaml.tmp'))
    with temporary.open('w', encoding='utf-8') as stream:
        yaml.safe_dump(settings, stream, sort_keys=False)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)


def retarget_preparation(root, record, installation):
    """После прерывания первой установки берём последний адрес, сохранённый в интерфейсе."""
    if not installation['requested'] or (record.get('coordinator'), record.get('coordinator_port', 6638)) == (
            installation['coordinator'], installation['coordinator_port']):
        return record
    from .update_files import no_running_slots, slot
    no_running_slots(root)
    if record.get('phase') == 'prepared':
        _write_endpoint(slot(root, record['slot']), installation)
    elif record.get('phase') != 'assembling':
        raise ValueError('Неизвестный этап подготовки Zigbee; подключение не изменено')
    record = dict(record, coordinator=installation['coordinator'], coordinator_port=installation['coordinator_port'])
    save_json(local(root / 'bootstrap.json'), record)
    return record


def apply_pending(config):
    """Выполняется при запуске до процессов брокера и Z2M. После прерванного сохранения можно повторить."""
    installation = config['installation']
    if not installation['requested']:
        return False
    slot = source_slot(config)
    if slot is None or not slot.is_dir():
        return False
    from .update_files import no_running_slots
    no_running_slots(Path(config['updates']['root']))
    _write_endpoint(slot, installation)
    marker = local(Path(config['updates']['root']) / 'bootstrap.json')
    if marker.is_file():
        from .restored_slot import read_marker
        record = read_marker(marker.parent)
        record.update(coordinator=installation['coordinator'], coordinator_port=installation['coordinator_port'])
        save_json(marker, record)
    def finish(doc):
        if doc['installation'] == installation:
            doc['installation']['requested'] = False
    update_named_config('homelan', finish)
    return True
