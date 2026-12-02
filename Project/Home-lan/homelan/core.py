"""Состояние устройств и журнал команд. Импорт не обращается к сети и не запускает процессы."""
from copy import deepcopy
from time import time, monotonic
from uuid import uuid4

from schemas.home import valid_id
from .models import HomeError, find, same_value, validate_value, command_matches
from .storage import HomeStore
from .diagnostics import StateLog, event

PUBLIC_CAP_FIELDS = ('id', 'property', 'name', 'type', 'readable', 'writable', 'event_only', 'unit', 'min', 'max', 'step', 'values')


class HomeCore:
    def __init__(self, *, store=None, adapters=None, clock=time):
        self.store = store or HomeStore()
        self.adapters = dict(adapters or {})
        self.clock, self.boot_id = clock, uuid4().hex
        self.stopping = False
        self.deadlines = {}
        self.diagnostics = StateLog()
        from .scenarios import ScenarioEngine
        self.scenarios = ScenarioEngine(self)
        from .automation.engine import GraphEngine
        self.automation = GraphEngine(self)
        from .command_queue import CommandQueue
        self.queue = CommandQueue(self)
        from .api_sources import APISources
        self.api_sources = APISources(self)
        from .alerts import Alerts
        self.alerts = Alerts(self)
        from .device_history import DeviceHistory
        self.history = DeviceHistory(self)

    def _expire(self, runtime):
        now = self.clock()
        for command in runtime['commands'].values():
            if command['status'] not in {'sent', 'queued'}:
                continue
            if command['boot_id'] != self.boot_id:
                command.update(status='failed', error='Сервис перезапущен; результат неизвестен')
            elif now >= command['expires_at'] or monotonic() >= self.deadlines.get(command['id'], float('inf')):
                command.update(status='timeout', error='Срок ожидания устройства истёк' if command['status']=='queued'
                               else 'Состояние не подтверждено')

    def runtime(self):
        data = self.store.runtime()
        if any(c['status'] in {'sent', 'queued'} and (c['boot_id'] != self.boot_id or self.clock() >= c['expires_at']
               or monotonic() >= self.deadlines.get(c['id'], float('inf')))
               for c in data['commands'].values()):
            self.store.update_runtime(self._expire)
            data = self.store.runtime()
        return data

    def device_status(self, device, runtime):
        observation = runtime['devices'].get(device['id'])
        if not device['enabled']:
            return 'disabled'
        if device['adapter'] not in self.adapters:
            return 'unavailable'
        adapter=self.adapters[device['adapter']]
        if hasattr(adapter,'device_status'):
            status=adapter.device_status(device['id'])
            if status:return status
        if not observation or observation['boot_id'] != self.boot_id:
            return 'unknown'
        if not 0 <= self.clock() - observation['observed_at'] <= device['state_ttl_seconds']:
            return 'stale'
        return observation['availability']

    def snapshot(self):
        config, runtime = self.store.config('rooms', 'devices'), self.runtime()
        devices = []
        for device in config['devices']:
            state = runtime['devices'].get(device['id'], {})
            caps = [{k: deepcopy(c[k]) for k in PUBLIC_CAP_FIELDS if k in c} for c in device['capabilities']]
            public = {k: device[k] for k in ('id', 'name', 'room_id', 'enabled', 'connection_type')}
            public['icon'] = device.get('icon', '')
            public['metadata']={k:device.get('metadata',{}).get(k,'') for k in ('manufacturer','model','interview_state')}
            public.update(capabilities=caps, availability=self.device_status(device, runtime),
                          observed_at=state.get('observed_at'),
                          state={c['id']:deepcopy(state.get('state', {}).get(c['id'])) for c in caps if c['readable']},
                          state_fresh={c['id']: self.field_fresh(device,state,c['id']) for c in caps if c['readable']},
                          field_times={c['id']:state.get('field_times',{}).get(c['id'],state.get('observed_at')) for c in caps if c['readable']},
                          pending=[c['capability_id'] for c in runtime['commands'].values()
                                   if c['device_id'] == device['id'] and c['status'] == 'sent'],
                          queued=[self.public_command(c) for c in runtime['commands'].values()
                                  if c['device_id'] == device['id'] and c['status'] == 'queued'],
                          commands=[self.public_command(c) for c in sorted(runtime['commands'].values(), key=lambda c:c['created_at'])
                                    if c['device_id'] == device['id']][-20:])
            devices.append(public)
        from .presentation import localize_device
        return {'rooms': config['rooms'], 'devices': [localize_device(d, config['devices']) for d in devices]}

    def field_fresh(self, device, observation, key):
        return (key in observation.get('state',{}) and
                observation.get('field_boots',{}).get(key,observation.get('boot_id'))==self.boot_id and
                0<=self.clock()-observation.get('field_times',{}).get(key,observation.get('observed_at',0))<=device['state_ttl_seconds'])

    def report_state(self, adapter_id, device_id, state, *, availability='online', command_id=None):
        """Доверенный вызов адаптера. Ключи состояния — нормализованные идентификаторы возможностей."""
        config = self.store.config('devices', 'scenarios')
        device = find(config['devices'], device_id)
        if device['adapter'] != adapter_id or adapter_id not in self.adapters:
            raise HomeError('Источник не соответствует устройству')
        if not isinstance(state, dict) or availability not in {'online', 'offline', 'unknown'}:
            raise HomeError('Некорректное состояние')
        for key, value in state.items():
            cap = find(device['capabilities'], key)
            if cap['type'] not in {'event', 'object'}:
                validate_value(cap, value)
        scenario_previous = {}
        history_previous = {}
        def change(runtime):
            self._expire(runtime)
            old = runtime['devices'].get(device_id, {})
            history_previous.update(deepcopy(old.get('state', {})))
            if old.get('boot_id') == self.boot_id and old.get('availability') == 'online':
                for key in state:
                    if self.field_fresh(device,old,key):
                        scenario_previous[key]=deepcopy(old['state'][key])
            # Новый запуск не делает свежими старые значения, которые устройство ещё не сообщало.
            allowed={c['id'] for c in device['capabilities']}
            previous = {key:value for key,value in old.get('state',{}).items() if key in allowed}
            times={key:old.get('field_times',{}).get(key,old.get('observed_at',0)) for key in previous}
            boots={key:old.get('field_boots',{}).get(key,old.get('boot_id','')) for key in previous}
            times.update({key:self.clock() for key in state})
            boots.update({key:self.boot_id for key in state})
            runtime['devices'][device_id] = dict(boot_id=self.boot_id, observed_at=self.clock(),
                availability=availability, state={**previous, **deepcopy(state)},field_times=times,field_boots=boots)
            command = runtime['commands'].get(command_id)
            if (command and command['status'] == 'sent' and command['device_id'] == device_id
                    and availability == 'online' and command['capability_id'] in state
                    and command_matches(find(device['capabilities'], command['capability_id']), command['value'], state[command['capability_id']])):
                command['status'] = 'confirmed'
        self.store.update_runtime(change)
        self.history.report(device, state, history_previous)
        self.history.availability(device, self.device_status(device, self.runtime()))
        if not (adapter_id=='zigbee' and getattr(getattr(self,'updates',None),'block_commands',False)):
            self.scenarios.observe(device_id,state,scenario_previous,availability,config['scenarios'])
            try:self.automation.observe(device_id,state,scenario_previous,availability,command_id)
            except Exception as error:self.diagnostics.changed('graph-events','error',type(error).__name__)
        if availability == 'online':
            self.queue.wake(device_id)

    def cache_state(self, adapter_id, device_id, state):
        """Сохранённые MQTT-данные могут заполнить отсутствующие значения на экране. Свежесть и действия от них не зависят."""
        device=find(self.store.config()['devices'],device_id)
        if device['adapter']!=adapter_id or adapter_id not in self.adapters:return
        valid={}
        for key,value in state.items():
            cap=find(device['capabilities'],key)
            if not cap['readable'] or cap['event_only']:continue
            try:
                if cap['type']!='object':validate_value(cap,value)
            except HomeError:continue
            valid[key]=value
        if not valid:return
        def cache(doc):
            row=doc['devices'].setdefault(device_id,dict(boot_id=self.boot_id,observed_at=0,availability='unknown',state={},field_times={},field_boots={}))
            for key,value in valid.items():
                if key in row['state']:continue # Повтор из кеша не может заменить уже известное показание старым.
                row['state'][key]=deepcopy(value);row.setdefault('field_times',{})[key]=0;row.setdefault('field_boots',{})[key]=''
        self.store.update_runtime(cache)

    def command(self, device_id, capability_id, value, actor_id, request_id, *, wait_for_device=False, ttl_seconds=900,
                confirmation_timeout_seconds=30):
        started_at = monotonic()
        if self.stopping:
            raise HomeError('HomeLAN останавливается', 'STOPPING', 503)
        if not isinstance(request_id, str) or not valid_id(request_id):
            raise HomeError('Некорректный идентификатор запроса')
        if type(wait_for_device) is not bool or type(ttl_seconds) is not int or not 30 <= ttl_seconds <= 3600:
            raise HomeError('Ожидание: от 30 до 3600 секунд')
        if type(confirmation_timeout_seconds) is not int or not 3 <= confirmation_timeout_seconds <= 30:
            raise HomeError('Подтверждение: от 3 до 30 секунд')
        device = find(self.store.config()['devices'], device_id)
        if device['adapter']=='zigbee' and getattr(getattr(self,'updates',None),'block_commands',False):
            raise HomeError('Zigbee обновляется или восстанавливается','UPDATING',409)
        cap = find(device['capabilities'], capability_id)
        if not cap['writable'] or cap['event_only']:
            raise HomeError('Эта возможность доступна только для чтения', 'READ_ONLY', 403)
        validate_value(cap, value)
        if cap['type'] == 'color': value = value.lower()
        if not device['enabled'] or device['adapter'] not in self.adapters:
            raise HomeError('Устройство или интеграция отключены', 'UNAVAILABLE', 409)
        queued = wait_for_device and device['adapter'] == 'zigbee' and self.device_status(device, self.runtime()) != 'online'
        from .command_queue import capability_digest, authorization_digest
        result, dispatch = {}, []
        def reserve(runtime):
            self._expire(runtime)
            for old in runtime['commands'].values():
                if old['actor_id'] == actor_id and old['request_id'] == request_id:
                    if (old['device_id'], old['capability_id']) != (device_id, capability_id) or not same_value(old['value'], value):
                        raise HomeError('Идентификатор запроса уже использован', 'CONFLICT', 409)
                    result.update(old)
                    return
            if any(c['device_id'] == device_id and c['capability_id'] == capability_id and c['status'] == 'sent'
                   for c in runtime['commands'].values()):
                raise HomeError('Предыдущая команда ещё ожидает подтверждения', 'BUSY', 409)
            for old in runtime['commands'].values():
                if old['device_id'] == device_id and old['capability_id'] == capability_id and old['status'] == 'queued':
                    old.update(status='cancelled', error='Заменена новой настройкой')
            if sum(c['status'] in {'sent','queued'} for c in runtime['commands'].values()) >= 128:
                raise HomeError('Очередь команд заполнена', 'BUSY', 409)
            # Ограниченный журнал работы устройств. Общий журнал действий и ошибок ведётся отдельно.
            finished = sorted((c for c in runtime['commands'].values() if c['status'] not in {'sent','queued'}), key=lambda c:c['created_at'])
            for old in finished[:-255]:
                runtime['commands'].pop(old['id'])
                self.deadlines.pop(old['id'], None)
            record = dict(id=uuid4().hex, device_id=device_id, capability_id=capability_id,
                actor_id=actor_id, request_id=request_id, boot_id=self.boot_id, status='queued' if queued else 'sent',
                created_at=self.clock(), expires_at=self.clock()+(ttl_seconds if queued else confirmation_timeout_seconds), value=value, error='',
                queue_deadline=self.clock()+ttl_seconds if queued else 0,
                capability_digest=capability_digest(cap), authorization_digest=authorization_digest(actor_id, device) if queued else '')
            runtime['commands'][record['id']] = record
            # Обновление сроков и очистка выполняются в той же транзакции Common.
            self.deadlines[record['id']] = monotonic()+(ttl_seconds if queued else confirmation_timeout_seconds)
            result.update(record)
            if not queued:dispatch.append(True)
        prepared_at = monotonic()
        self.store.update_runtime(reserve)
        reserved_at = monotonic()
        if dispatch:
            try:
                self.adapters[device['adapter']].execute(deepcopy(device), deepcopy(cap), value, result['id'])
            except Exception as error:
                event('HOME_ADAPTER_ERROR',id=result['id'],device_id=device_id,capability_id=capability_id,
                      adapter=device['adapter'],exception=type(error).__name__)
                reason = str(error) if isinstance(error, HomeError) and error.code in {
                    'ZIGBEE_NETWORK_UNAVAILABLE', 'ZIGBEE_DEVICE_MISSING'
                } else 'Адаптер не смог отправить команду'
                def fail(runtime):
                    command = runtime['commands'][result['id']]
                    if command['status'] == 'sent':
                        command.update(status='failed', error=reason)
                self.store.update_runtime(fail)
            dispatched_at = monotonic()
            if dispatched_at-started_at >= .5:
                event('HOME_COMMAND_SLOW', id=result['id'], device_id=device_id,
                      prepare_ms=round((prepared_at-started_at)*1000),
                      reserve_ms=round((reserved_at-prepared_at)*1000),
                      dispatch_ms=round((dispatched_at-reserved_at)*1000))
            result = self.runtime()['commands'][result['id']]
        return self.public_command(result)

    def invalidate_adapter(self, adapter_id, device_id=None, *, reason=None):
        ids={d['id'] for d in self.store.config()['devices'] if d['adapter']==adapter_id and (device_id is None or d['id']==device_id)}
        def change(runtime):
            for key in ids:
                if key in runtime['devices']:runtime['devices'][key]['availability']='unknown'
            for command in runtime['commands'].values():
                if command['device_id'] in ids and command['status']=='sent':
                    command.update(status='failed',error=reason or 'Связь с устройством потеряна; результат неизвестен')
        if ids:
            self.store.update_runtime(change)
            self.scenarios.conditions.invalidate(ids)
            for identity in ids:
                try:self.automation.observe(identity,{}, {},'unknown')
                except Exception as error:self.diagnostics.changed('graph-events','error',type(error).__name__)
            self.history.tick()

    def report_command_state(self, command_id, device_id, capability_id, value):
        """Свежее совпадающее показание Z2M подтверждает состояние. Привязанного к команде аппаратного ACK оно не даёт."""
        def change(runtime):
            self._expire(runtime)
            command=runtime['commands'].get(command_id)
            if (command and command['status']=='sent' and command['device_id']==device_id
                    and command['capability_id']==capability_id and same_value(command['value'],value)):
                command['status']='reported'
        self.store.update_runtime(change)

    @staticmethod
    def public_command(command):
        return {key: command[key] for key in ('id', 'device_id', 'capability_id', 'status', 'created_at', 'expires_at', 'error', 'value')}

    def get_command(self, command_id, actor_id, admin=False):
        command = self.runtime()['commands'].get(command_id)
        if not command or not (admin or command['actor_id'] == actor_id):
            raise HomeError('Команда не найдена', 'NOT_FOUND', 404)
        return self.public_command(command)

    def cancel_command(self, command_id, actor_id, admin=False):
        self.get_command(command_id, actor_id, admin)
        def cancel(runtime):
            command = runtime['commands'].get(command_id)
            if command and command['status'] == 'queued':
                command.update(status='cancelled', error='Ожидание отменено')
            elif command and command['status'] == 'sent':
                raise HomeError('Команда уже отправлена', 'BUSY', 409)
        self.store.update_runtime(cancel)
        return self.get_command(command_id, actor_id, admin)

