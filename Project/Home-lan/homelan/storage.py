"""Всё сохранение и блокировки чтения, изменения и записи выполняет Common."""
from copy import deepcopy
from hashlib import sha256
from uuid import uuid4

from common_config import update_named_config
from home_documents import read
from .models import HomeError, find, name, label_channel


class HomeStore:
    def config(self, *sections):
        return read('homelan', *sections)

    def runtime(self, *sections):
        return read('homelan_runtime', *sections)

    def update_runtime(self, change):
        from .diagnostics import event, runtime_statuses, runtime_events
        previous = {}
        def update(document):
            previous.update(runtime_statuses(document))
            return change(document)
        result = update_named_config('homelan_runtime', update)
        # Публикуем результат после фиксации состояния Common. Опросы для чтения и неудачные транзакции
        # не могут повторить или создать результат команды либо сценария.
        for action, fields in runtime_events(result, previous):
            event(action, **fields)
        return result

    def room(self, room_id=None, *, title=None, delete=False):
        result = {}
        def change(config):
            if room_id is None:
                item = {'id': uuid4().hex, 'name': name(title)}
                config['rooms'].append(item)
            else:
                item = find(config['rooms'], room_id)
                if delete:
                    config['rooms'].remove(item)
                    for device in config['devices']:
                        if device['room_id'] == room_id:
                            device['room_id'] = ''
                else:
                    item['name'] = name(title)
            result.update(item)
        update_named_config('homelan', change)
        return result

    def edit_device(self, device_id, changes):
        if not isinstance(changes, dict) or not changes or set(changes) - {'name', 'room_id', 'enabled', 'capability_labels', 'icon'}:
            raise HomeError('Разрешены название, комната, включение устройства, иконка и подписи клавиш')
        result = {}
        def change(config):
            item = find(config['devices'], device_id)
            if 'icon' in changes:
                from .device_icons import validate_selection
                item['icon'] = validate_selection(changes['icon'], item['icon'])
            if 'capability_labels' in changes:
                labels = changes['capability_labels']
                if not isinstance(labels, dict) or len(labels) > 128:
                    raise HomeError('Некорректные подписи клавиш')
                updated = dict(item['capability_labels'])
                for cap_id, label in labels.items():
                    cap = find(item['capabilities'], cap_id)
                    if not label_channel(cap) or not isinstance(label, str):
                        raise HomeError('Подписать можно только клавиши управления')
                    if label == '' or label.isspace():
                        updated.pop(cap_id, None)
                    else:
                        updated[cap_id] = name(label)
                if len(updated) > 128:
                    raise HomeError('Слишком много подписей клавиш')
                item['capability_labels'] = updated
            if 'name' in changes:
                item['name'] = name(changes['name'])
            if 'enabled' in changes:
                if type(changes['enabled']) is not bool:
                    raise HomeError('Некорректное значение включения')
                item['enabled'] = changes['enabled']
            if 'room_id' in changes:
                if changes['room_id']:
                    find(config['rooms'], changes['room_id'])
                elif changes['room_id'] != '':
                    raise HomeError('Некорректная комната')
                item['room_id'] = changes['room_id']
            result.update(deepcopy(item))
        update_named_config('homelan', change)
        return result

    def discover(self, descriptor):
        """Только доверенные адаптеры. Публичные маршруты не принимают описания устройств."""
        return self.discover_many([descriptor])[0]

    def discover_many(self, descriptors):
        """Публикуем пакет обновления реестра Z2M в одной транзакции Common."""
        items=deepcopy(descriptors)
        for item in items:
            item['id']=sha256((item['adapter']+'\0'+item['source_id']).encode()).hexdigest()[:32]
        def change(config):
            existing={d['id']:d for d in config['devices']}
            for item in items:
                previous=existing.get(item['id'])
                if previous:
                    for key in ('name','room_id','enabled','state_ttl_seconds','capability_labels','icon'):item[key]=previous[key]
                    previous.update(item)
                else:
                    config['devices'].append(item);existing[item['id']]=item
        if items:update_named_config('homelan',change)
        return [item['id'] for item in items]
