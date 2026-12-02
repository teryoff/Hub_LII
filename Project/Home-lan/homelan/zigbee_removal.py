"""Удаление Z2M с привязкой к запросам и сохраняемыми отметками удаления из локального реестра."""
from copy import deepcopy
from uuid import uuid4
from common_config import update_named_config
from .models import HomeError, find


class ZigbeeRemoval:
    def __init__(self, adapter):
        self.adapter = adapter
        self.requests = {}

    def request(self, device_id, force):
        adapter = self.adapter
        if type(force) is not bool:raise HomeError('Некорректный режим удаления')
        if not force and getattr(getattr(adapter.core, 'updates', None), 'block_commands', False):
            raise HomeError('Zigbee обновляется', 'UPDATING', 409)
        with adapter.lock:
            if not force and not adapter.ready:raise HomeError('Zigbee-сеть не готова', 'UNAVAILABLE', 409)
            device = find(adapter.core.store.config()['devices'], device_id)
            if device['adapter'] != 'zigbee':raise HomeError('Это не Zigbee-устройство')
            if self.adapter.configuration.pending_device(device_id):
                raise HomeError('Дождитесь окончания настройки устройства', 'BUSY', 409)
            for item in self.requests.values():
                if item['device_id'] == device_id and item['status'] == 'pending':
                    if not force:raise HomeError('Удаление уже выполняется', 'BUSY', 409)
                    item.update(status='error', error='Заменено принудительным забыванием')
            self.requests = {key: item for key, item in self.requests.items()
                             if item['status'] == 'pending' or adapter.clock()-item['created_at'] < 300}
            if len(self.requests) >= 64:raise HomeError('Слишком много запросов удаления', 'BUSY', 409)
            identity = uuid4().hex
            record = dict(id=identity, device_id=device_id, source_id=device['source_id'],
                          status='pending', error='', force=force, network_confirmed=False,
                          created_at=adapter.clock(), deadline=adapter.clock()+30)
            self.requests[identity] = record
            try:
                adapter._publish('bridge/request/device/remove',
                    {'id': device['source_id'], 'force': force, 'block': False, 'transaction': identity})
            except Exception:
                record.update(status='error', error='Не удалось отправить запрос удаления')
            if force and (not adapter.ready or record['status'] == 'error'):
                self._local_forget(record)
            return self.public(record)

    def _local_forget(self, item):
        try:
            self.forget(item['device_id'], item['source_id'])
        except Exception:
            item.update(status='error', error='Не удалось сохранить удаление в HomeLAN. Проверьте конфиги.')
            return
        item.update(status='removed', network_confirmed=False,
            error='Устройство забыто в HomeLAN. Удаление из Zigbee2MQTT не подтверждено; перед сопряжением может потребоваться сброс устройства.')

    def pending_device(self, device_id):
        return any(r['device_id'] == device_id and r['status'] == 'pending' for r in self.requests.values())

    def tick(self):
        for item in self.requests.values():
            if item['status'] == 'pending' and self.adapter.clock() >= item['deadline']:
                if item['force']:self._local_forget(item)
                else:item.update(status='error', error='Нет подтверждения удаления. Проверьте список и повторите явно.')

    def disconnected(self):
        for item in self.requests.values():
            if item['status'] == 'pending':
                if item['force']:self._local_forget(item)
                else:item.update(status='error', error='Связь потеряна; удаление не подтверждено')

    @staticmethod
    def public(item):
        return {key: deepcopy(item[key]) for key in ('id','device_id','status','error','network_confirmed')}

    def status(self, identity):
        with self.adapter.lock:
            self.tick()
            item = self.requests.get(identity)
            if not item:raise HomeError('Запрос удаления не найден; после перезапуска результат неизвестен', 'NOT_FOUND', 404)
            return self.public(item)

    def response(self, data, retained):
        if retained or not isinstance(data, dict):return
        item = self.requests.get(data.get('transaction'))
        if not item or item['status'] != 'pending':return
        self.tick()
        if item['status'] != 'pending':return
        if data.get('status') != 'ok':
            if item['force']:
                self._local_forget(item)
                return
            item.update(status='error', error='Zigbee2MQTT не удалил устройство. Разбудите его или выберите принудительное забывание.')
            return
        try:
            self.forget(item['device_id'], item['source_id'])
        except Exception:
            item.update(status='error', error='Zigbee2MQTT подтвердил удаление, но HomeLAN не сохранил очистку. Проверьте конфиги.')
            return
        item.update(status='removed', error='', network_confirmed=True)

    def forget(self, device_id, source_id):
        def change(config):
            config['zigbee_removed'][source_id] = True
            config['devices'] = [d for d in config['devices'] if d['id'] != device_id]
            for scenario in config['scenarios']:
                from schemas.home_scenarios import references
                targets = references(scenario)
                if any(t.get('device_id') == device_id or device_id in t.get('targets', []) for t in targets):
                    scenario['enabled'] = False
        update_named_config('homelan', change)
        adapter = self.adapter
        adapter.devices.pop(device_id, None)
        adapter.topics = {topic: key for topic, key in adapter.topics.items() if key != device_id}
        adapter.live.discard(device_id);adapter.offline.discard(device_id)
        adapter.pending = {key: value for key, value in adapter.pending.items() if value['device_id'] != device_id}
        def cleanup(doc):
            doc['devices'].pop(device_id, None)
            doc.get('zigbee_unknown', {}).pop(device_id, None)
            for command in doc['commands'].values():
                if command['device_id'] == device_id and command['status'] in {'queued','sent'}:
                    command.update(status='cancelled', error='Устройство удалено')
        adapter.core.store.update_runtime(cleanup)

    def joined(self, data, retained):
        if retained or not isinstance(data, dict) or data.get('type') not in {'device_joined','device_interview'}:return
        payload = data.get('data')
        source_id = payload.get('ieee_address') if isinstance(payload, dict) else None
        if not isinstance(source_id, str):return
        source_id = source_id.lower()
        if source_id not in self.adapter.core.store.config()['zigbee_removed']:return
        def allow(config):
            config['zigbee_removed'].pop(source_id, None)
        update_named_config('homelan', allow)
        if self.adapter.transport:self.adapter.transport.refresh()
