"""Явная настройка Zigbee2MQTT с привязкой к запросу без сброса к заводским параметрам."""
from copy import deepcopy
from uuid import uuid4

from .models import HomeError, find
from .diagnostics import event


class ZigbeeConfiguration:
    def __init__(self, adapter):
        self.adapter = adapter
        self.requests = {}

    def request(self, device_id):
        adapter = self.adapter
        with adapter.lock:
            self.tick()
            if getattr(getattr(adapter.core, 'updates', None), 'block_commands', False):
                raise HomeError('Zigbee обновляется или восстанавливается', 'UPDATING', 409)
            device = find(adapter.core.store.config()['devices'], device_id)
            if device['adapter'] != 'zigbee':
                raise HomeError('Это не Zigbee-устройство')
            if not adapter.ready:
                raise HomeError('Zigbee-сеть не готова', 'UNAVAILABLE', 409)
            if device_id not in adapter.devices or device_id in adapter.left:
                raise HomeError('Устройство отсутствует в Zigbee-сети. Требуется сопряжение.', 'UNAVAILABLE', 409)
            if adapter.removals.pending_device(device_id):
                raise HomeError('Устройство удаляется', 'BUSY', 409)
            if adapter.devices[device_id]['metadata'].get('interview_state') not in (None, 'SUCCESSFUL'):
                raise HomeError('Дождитесь окончания опроса устройства', 'BUSY', 409)
            for item in self.requests.values():
                if item['device_id'] == device_id and item['status'] == 'pending':
                    return self.public(item)
            self.requests = {key: item for key, item in self.requests.items()
                             if item['status'] == 'pending' or adapter.clock()-item['created_at'] < 300}
            if len(self.requests) >= 64:
                raise HomeError('Слишком много запросов настройки', 'BUSY', 409)
            identity = uuid4().hex
            item = dict(id=identity, device_id=device_id, status='pending', error='',
                        created_at=adapter.clock(), deadline=adapter.clock()+120)
            self.requests[identity] = item
            try:
                adapter._publish('bridge/request/device/configure',
                                 {'id': device['source_id'], 'transaction': identity})
            except Exception:
                self._finish(item,'error','Не удалось отправить запрос настройки; результат неизвестен.')
            return self.public(item)

    def pending_device(self, device_id):
        self.tick()
        return any(item['device_id'] == device_id and item['status'] == 'pending'
                   for item in self.requests.values())

    def tick(self):
        for item in self.requests.values():
            if item['status'] == 'pending' and self.adapter.clock() >= item['deadline']:
                self._finish(item,'error','Нет подтверждения настройки за 120 секунд. Результат неизвестен; автоматического повтора нет.')

    def disconnected(self):
        for item in self.requests.values():
            if item['status'] == 'pending':
                self._finish(item,'error','Связь потеряна; результат настройки неизвестен. Автоматического повтора нет.')

    def _finish(self,item,status,error=''):
        item.update(status=status,error=error)
        event('HOME_ZIGBEE_CONFIGURE_'+status.upper(),id=item['id'],device_id=item['device_id'],reason=error)

    @staticmethod
    def public(item):
        return {key: deepcopy(item[key]) for key in ('id', 'device_id', 'status', 'error')}

    def status(self, identity):
        with self.adapter.lock:
            self.tick()
            item = self.requests.get(identity)
            if not item:
                raise HomeError('Запрос настройки не найден; после перезапуска результат неизвестен', 'NOT_FOUND', 404)
            return self.public(item)

    def response(self, data, retained):
        if retained or not isinstance(data, dict) or not isinstance(data.get('transaction'), str):
            return
        item = self.requests.get(data.get('transaction'))
        if not item or item['status'] != 'pending':
            return
        self.tick()
        if item['status'] != 'pending':
            return
        if data.get('status') == 'ok':
            self._finish(item,'configured')
        else:
            self._finish(item,'error','Zigbee2MQTT не смог настроить устройство. Разбудите его и проверьте журнал Zigbee2MQTT.')
