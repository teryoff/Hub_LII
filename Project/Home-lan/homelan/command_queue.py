"""Ограниченная очередь отложенной записи. Журнал принадлежит Common. Отправленные запросы не повторяются."""
from copy import deepcopy
from hashlib import sha256
import json
from threading import Event, Lock, Thread
from time import monotonic

from account_auth import can_access_service
from common_config import load_named_config
from service_permissions.homelan import home_permissions_for, home_control_allowed, home_room_allowed
from account_access_rules import allowed_ids
from .diagnostics import event
from .models import HomeError, find, validate_value


def capability_digest(cap):
    return sha256(json.dumps(cap, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def authorization_digest(actor_id, device=None):
    user = load_named_config('hub_accounts')['users'].get(actor_id)
    if not user or not can_access_service(user, 'homelan') or not home_control_allowed(user):
        return ''
    if device is not None and not home_room_allowed(user, device['room_id']):
        return ''
    generation = load_named_config('hub_sessions')['generation']
    rights = home_permissions_for(user)
    rooms = allowed_ids(user, 'home_rooms')
    if rooms is not None:
        rights['rooms'] = sorted(rooms)
    rights = json.dumps(rights, sort_keys=True)
    return sha256((user['password_hash'] + '\0' + str(generation) + '\0' + rights).encode()).hexdigest()


class CommandQueue:
    def __init__(self, core):
        self.core = core
        self.closed = Event()
        self.signal = Event()
        self.lock = Lock()
        self.awake = {}
        self.worker = None
        self.error = ''

    def wake(self, device_id):
        # Вызывается только для свежего несохранённого MQTT-состояния или доступности. Запросов MQTT здесь нет.
        with self.lock:
            self.awake[device_id] = monotonic()
        self.signal.set()

    def start(self):
        self.core.runtime()  # Ожидающие и отправленные операции предыдущего запуска считаются неуспешными.
        self.worker = Thread(target=self._loop, name='homelan-command-queue', daemon=True)
        self.worker.start()

    def stop(self):
        self.closed.set(); self.signal.set()
        if self.worker:self.worker.join(timeout=6)
        def cancel(doc):
            for item in doc['commands'].values():
                if item['status'] == 'queued':
                    item.update(status='cancelled', error='HomeLAN остановлен; ожидание отменено')
        self.core.store.update_runtime(cancel)

    def _reject(self, identity, reason):
        def change(doc):
            item = doc['commands'].get(identity)
            if item and item['status'] == 'queued':
                item.update(status='cancelled', error=reason)
        self.core.store.update_runtime(change)

    def tick(self):
        if self.closed.is_set() or self.core.stopping:return
        doc = self.core.runtime()
        with self.lock:
            awake = {key: stamp for key, stamp in self.awake.items() if monotonic()-stamp < 3}
            self.awake = {}
        for item in doc['commands'].values():
            if item['status'] != 'queued':continue
            identity = item['id']
            config = self.core.store.config('devices')
            try:
                device = find(config['devices'], item['device_id'])
                digest = authorization_digest(item['actor_id'], device)
                if not digest or digest != item['authorization_digest']:
                    raise HomeError('Право управления отозвано')
                cap = find(device['capabilities'], item['capability_id'])
                if not device['enabled'] or not cap['writable'] or cap['event_only']:
                    raise HomeError('Устройство или возможность отключены')
                if capability_digest(cap) != item['capability_digest']:
                    raise HomeError('Возможности устройства изменились')
                validate_value(cap, item['value'])
            except HomeError as error:
                self._reject(identity, str(error));continue
            adapter = self.core.adapters.get('zigbee')
            if device['id'] not in awake or not adapter or not adapter.ready:continue
            if getattr(getattr(self.core, 'updates', None), 'block_commands', False):continue
            claimed = []
            def claim(runtime):
                self.core._expire(runtime)
                current = runtime['commands'].get(identity)
                if current and current['status'] == 'queued':
                    current.update(status='sent', expires_at=min(self.core.clock()+30, current['queue_deadline']))
                    claimed.append(True)
            self.core.store.update_runtime(claim)
            if not claimed:continue
            self.core.deadlines[identity] = min(self.core.deadlines.get(identity, float('inf')), monotonic()+30)
            try:
                adapter.execute(deepcopy(device), deepcopy(cap), item['value'], identity)
            except Exception as error:
                event('HOME_ADAPTER_ERROR', id=identity, device_id=item['device_id'],
                      capability_id=item['capability_id'], adapter='zigbee',
                      phase='queued_send', exception=type(error).__name__)
                def fail(runtime):
                    current = runtime['commands'].get(identity)
                    if current and current['status'] == 'sent':
                        current.update(status='failed', error='Не удалось отправить; повторной отправки не будет')
                self.core.store.update_runtime(fail)

    def _loop(self):
        while not self.closed.is_set():
            self.signal.wait(1);self.signal.clear()
            try:
                self.tick()
                self.core.diagnostics.recovered('command-queue')
            except Exception as error:
                self.error = 'Ошибка очереди настроек; проверьте конфиги'
                self.core.diagnostics.changed('command-queue','error',type(error).__name__)
