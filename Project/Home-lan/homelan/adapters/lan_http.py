"""Только зарегистрированные устройства HTTP/ESP. Импорт не запускает сканирование, повторы или процессы."""
from threading import Event, RLock, Thread
from time import monotonic

from common_config import load_named_config
from .lan_protocol import LANTransport
from ..models import HomeError, same_value, validate_value
from .. import windows_buttons

CATALOG_INTERVAL = 30
CATALOG_RETRY_INTERVAL = 5


class LANAdapter:
    def __init__(self, core, transport=None):
        self.core=core
        self.transport=transport or LANTransport()
        self.stopped=Event()
        self.lock=RLock()
        self.registration_lock=RLock()
        self.connection_locks={}
        self.catalog_due={}
        self.catalog_clock=monotonic
        self.thread=None
        self.offline=set()
        self.error=''
        from .lan_polling import LANPolling
        self.polling=LANPolling(self)

    def connection_lock(self,endpoint):
        key=(endpoint['host'],endpoint['port'])
        with self.lock:return self.connection_locks.setdefault(key,RLock())

    def start(self):
        self.polling.start()
        self.thread=Thread(target=self._poll,name='homelan-lan',daemon=True)
        self.thread.start()

    def stop(self):
        self.stopped.set()
        if self.thread:self.thread.join(timeout=6)
        self.polling.stop()
        self.core.invalidate_adapter('lan')

    def device_status(self, device_id):
        if self.stopped.is_set():return 'unavailable'
        return 'offline' if device_id in self.offline else None

    def _key(self, device_id):
        key=load_named_config('homelan_secrets')['device_tokens'].get(device_id)
        if not key:raise HomeError('Доступ к LAN-устройству отозван','LAN_REVOKED',409)
        return key

    def _exchange(self, device, action, payload=None):
        if self.stopped.is_set() or self.core.stopping:
            raise HomeError('HomeLAN останавливается','STOPPING',503)
        key=self._key(device['id'])
        config=self.core.store.config('devices','integrations')
        current=next((d for d in config['devices'] if d['id']==device['id']),None)
        if not current or not current['enabled'] or current.get('lan')!=device.get('lan'):
            raise HomeError('Подключение устройства изменилось','LAN_REVOKED',409)
        if action=='command':
            cap=next((cap for cap in current['capabilities'] if cap['id']==payload['capability_id']),None)
            if not cap or not cap['writable'] or cap['event_only']:
                raise HomeError('Возможность устройства больше недоступна для управления','LAN_CAPABILITY',409)
            try:
                validate_value(cap,payload['value'])
            except HomeError as error:
                raise HomeError(str(error),'LAN_CAPABILITY',409) from error
        timeout=config['integrations']['lan']['timeout']
        panel=action=='state' and payload is None and windows_buttons.is_panel(current)
        if panel:payload=windows_buttons.payload(current)
        data=self.transport.exchange(device['lan'],key,action,payload,timeout=timeout)
        if self.stopped.is_set() or self._key(device['id'])!=key:
            raise HomeError('Доступ к устройству изменён','LAN_REVOKED',409)
        if panel and type(data.get('panel_protocol')) is int and data['panel_protocol']==2 and data.get('restore_requested') is True:
            # Явный запрос от приложения после авторизации. До возврата сохранённой копии
            # серверный реестр нельзя заменять пустым или новым локальным состоянием.
            fresh=next((item for item in self.core.store.config('devices')['devices'] if item['id']==device['id']),None)
            if not fresh or not fresh['enabled'] or fresh.get('lan')!=device.get('lan') or fresh['source_id']!=device['source_id'] or not windows_buttons.is_panel(fresh):
                raise HomeError('Подключение панели изменилось','LAN_REVOKED',409)
            data=self.transport.exchange(device['lan'],key,'state',windows_buttons.payload(fresh,full=True),timeout=timeout)
            if self.stopped.is_set() or self._key(device['id'])!=key:
                raise HomeError('Доступ к устройству изменён','LAN_REVOKED',409)
            if data.get('restore_requested') is True or data.get('restored_from_server') is not True:
                raise HomeError('Панель не подтвердила восстановление','LAN_PROTOCOL',502)
        latest=next((item for item in self.core.store.config('devices')['devices'] if item['id']==device['id']),None)
        if not latest or not latest['enabled'] or latest.get('lan')!=device.get('lan') or latest['source_id']!=device['source_id']:
            raise HomeError('Подключение устройства изменилось','LAN_REVOKED',409)
        if data.get('device_id')!=device['source_id'] or (action!='describe' and not isinstance(data.get('state'),dict)):
            raise HomeError('Неверная идентичность или состояние LAN','LAN_PROTOCOL',502)
        if panel and 'panel_protocol' in data:windows_buttons.synchronize(self.core,latest,data)
        return data,latest

    def _refresh_catalog(self, device, state):
        from ..lan_registry import refresh_capabilities

        identity=device['id']
        now=self.catalog_clock()
        unknown=state.keys()-{cap['id'] for cap in device['capabilities']}
        with self.lock:
            periodic,retry=self.catalog_due.get(identity,(now,now))
            if now<periodic and (not unknown or now<retry):
                return device
            self.catalog_due[identity]=(now+CATALOG_INTERVAL,now+CATALOG_RETRY_INTERVAL)
        try:
            description,current=self._exchange(device,'describe')
            updated=refresh_capabilities(current,description)
        except HomeError as error:
            if error.code in {'LAN_REVOKED','STOPPING'}:
                raise
            with self.lock:
                self.catalog_due[identity]=(now+CATALOG_RETRY_INTERVAL,now+CATALOG_RETRY_INTERVAL)
            self.core.diagnostics.changed('lan-catalog-'+identity,'error',error.code)
            return device
        self.core.diagnostics.recovered('lan-catalog-'+identity)
        return updated

    @staticmethod
    def _declared_state(device, state):
        capabilities={cap['id'] for cap in device['capabilities']}
        return {key:value for key,value in state.items() if key in capabilities}

    def read(self, device):
        with self.connection_lock(device['lan']):
            data,current=self._exchange(device,'state')
            state=data['state']
            if not windows_buttons.is_panel(current):
                current=self._refresh_catalog(current,state)
                state=self._declared_state(current,state)
            self.core.report_state('lan',device['id'],state)
            self.offline.discard(device['id'])
            self.core.diagnostics.recovered('lan-device-'+device['id'])

    def execute(self, device, capability, value, command_id):
        with self.connection_lock(device['lan']):
            return self._execute(device,capability,value,command_id)

    def _execute(self, device, capability, value, command_id):
        try:
            data,current=self._exchange(device,'command',dict(command_id=command_id,capability_id=capability['id'],value=value))
            if data.get('command_id')!=command_id or not same_value(data['state'].get(capability['id']),value):
                raise HomeError('Устройство не подтвердило команду','LAN_PROTOCOL',502)
            state=self._declared_state(current,data['state'])
            self.core.report_state('lan',device['id'],state,command_id=command_id)
            self.offline.discard(device['id'])
        except Exception as error:
            if not isinstance(error,HomeError) or error.code!='LAN_CAPABILITY':
                self.offline.add(device['id'])
            raise

    def _poll(self):
        while not self.stopped.is_set():
            try:
                self.polling.tick()
                self.error=''
                self.core.diagnostics.recovered('lan-worker')
            except Exception as error:
                self.error='Не удалось прочитать настройки или состояние LAN'
                self.core.diagnostics.changed('lan-worker','error',type(error).__name__)
            self.stopped.wait(.025)
