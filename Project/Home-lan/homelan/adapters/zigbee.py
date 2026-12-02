"""Адаптер MQTT для Z2M. Сокеты координатора принадлежат только Zigbee2MQTT."""
from copy import deepcopy
import json
from threading import Event, RLock, Thread
from time import monotonic
from uuid import uuid4

from ..models import HomeError, validate_value, command_matches
from .zigbee_exposes import describe, state_values, command_payload, command_target
from ..diagnostics import StateLog


class ZigbeeAdapter:
    def __init__(self, core, config, credentials=None, transport_factory=None, clock=monotonic):
        self.core, self.config, self.clock = core, deepcopy(config), clock
        self.lock=RLock();self.stop_event=Event();self.thread=None;self.transport=None
        self.mqtt=False;self.bridge=False;self.healthy_at=None;self.next_probe=0;self.probes={}
        self.registry=False;self.devices={};self.topics={};self.live=set();self.offline=set();self.left=set();self.pending={}
        from ..zigbee_pairing import ZigbeePairing
        self.pairing=ZigbeePairing(self)
        self.error='';self.epoch=0
        from ..zigbee_removal import ZigbeeRemoval
        self.removals = ZigbeeRemoval(self)
        from ..zigbee_configuration import ZigbeeConfiguration
        self.configuration = ZigbeeConfiguration(self)
        self.credentials=credentials or {};self.transport_factory=transport_factory
        self.diagnostics=StateLog()

    def _diagnose(self):
        self.diagnostics.changed('mqtt','stopped' if self.stop_event.is_set() else 'connected' if self.mqtt else 'offline')
        self.diagnostics.changed('zigbee-network','stopped' if self.stop_event.is_set() else 'ready' if self.ready else 'unavailable',self.error)

    def start(self):
        if not self.config['enabled']:return
        try:
            if self.transport_factory is None:
                from .mqtt_transport import MQTTTransport
                factory=MQTTTransport
            else:factory=self.transport_factory
            self.transport=factory(self.config,self.credentials,self)
            self.transport.start()
            self.thread=Thread(target=self._monitor,name='homelan-zigbee-health',daemon=True)
            self.thread.start()
        except Exception:
            self.error='Не удалось запустить MQTT. Проверьте зависимость paho-mqtt и настройки.'
            if self.transport:
                try:self.transport.stop()
                except Exception:pass
            self.transport=None
            self._diagnose()

    def stop(self):
        self.stop_event.set()
        if self.transport:self.transport.stop()
        if self.thread:self.thread.join(timeout=6)
        self.disconnected()

    def _monitor(self):
        while not self.stop_event.wait(1):
            try:
                self.tick()
                self.diagnostics.recovered('zigbee-worker')
            except Exception as error:
                self.error='Ошибка обработки Zigbee; проверьте конфигурацию'
                self.diagnostics.changed('zigbee-worker','error',type(error).__name__)

    @property
    def ready(self):
        return self.mqtt and self.bridge and self.registry and self.healthy_at is not None and self.clock()-self.healthy_at<=self.config['health_timeout']

    def device_status(self, device_id):
        # Снимок только для чтения. Не берём эту блокировку, пока Common держит блокировку JSON.
        if not self.ready:return 'unavailable'
        if device_id not in self.devices or device_id in self.left:return 'offline'
        if device_id in self.offline:return 'offline'
        return None if device_id in self.live else 'unknown'

    def health(self):
        now=self.clock()
        healthy=self.mqtt and self.bridge and self.healthy_at is not None and now-self.healthy_at<=self.config['health_timeout']
        join=self.pairing.public()
        return dict(id='zigbee',connected=bool(self.mqtt),enabled=self.config['enabled'],
            coordinator_state='coordinator_connected' if healthy else 'coordinator_disconnected',
            network_state='zigbee_network_ready' if self.ready else 'zigbee_network_error',
            state='ready' if self.ready else 'degraded' if self.mqtt else 'offline' if self.config['enabled'] else 'disabled',
            error=self.error,pairing=join)

    def _invalidate(self):
        self.epoch+=1;self.healthy_at=None;self.live=set();self.offline=set();self.left=set()
        self.pending.clear();self.probes.clear()
        self.removals.disconnected()
        self.configuration.disconnected()
        self.pairing.disconnected()
        self.core.invalidate_adapter('zigbee')

    def owned_component_stopped(self,name):
        """Наблюдатель обнаружил остановку процесса. Старое состояние моста больше не подтверждает связь."""
        with self.lock:
            if name=='broker':self.mqtt=False
            self.bridge=False;self.registry=False
            self._invalidate()
            self._diagnose()

    def connected(self):
        with self.lock:
            # SUBACK при обновлении реестра не должен сбрасывать существующее соединение.
            if self.mqtt:return
            self.mqtt=True;self.bridge=False;self.registry=False;self._invalidate();self.next_probe=0
            self._diagnose()

    def disconnected(self):
        with self.lock:
            if self.mqtt or self.healthy_at is not None:self._invalidate()
            self.mqtt=False;self.bridge=False;self.registry=False
            self._diagnose()

    def _publish(self, suffix, payload):
        if not self.mqtt or not self.transport:raise HomeError('MQTT не подключён','UNAVAILABLE',409)
        self.transport.publish(self.config['base_topic']+'/'+suffix,payload)

    def tick(self):
        with self.lock:
            now=self.clock()
            self.removals.tick()
            self.configuration.tick()
            if self.healthy_at is not None and now-self.healthy_at>self.config['health_timeout']:
                self._invalidate();self.error='Zigbee2MQTT не подтверждает готовность'
            self.pairing.tick()
            self.pending={k:v for k,v in self.pending.items() if now<v['deadline']}
            self.probes={key:sent for key,sent in self.probes.items() if now-sent<self.config['health_timeout']}
            if self.mqtt and now>=self.next_probe:
                probe=uuid4().hex;self.probes[probe]=now
                self.next_probe=now+self.config['health_interval']
                try:self._publish('bridge/request/health_check',{'transaction':probe})
                except Exception:self.disconnected()
            self._diagnose()

    def message(self, topic, payload, retained=False):
        if len(payload)>2*1024*1024:return
        prefix=self.config['base_topic']+'/'
        if not topic.startswith(prefix):return
        suffix=topic[len(prefix):]
        # Эхо команд, запросов и журналов не учитываем как состояние устройства или диагностику.
        if suffix.startswith(('bridge/request/','bridge/logging')):return
        if suffix.endswith(('/set','/get')):
            with self.lock:
                if suffix not in self.topics:return
        try:
            data=json.loads(payload,parse_constant=lambda v:(_ for _ in ()).throw(ValueError('Non-finite JSON')))
            with self.lock:self._message(suffix,data,retained)
        except Exception:
            # Некорректный MQTT не должен останавливать поток обработчика Paho или работу LAN.
            self.error='Некорректное сообщение Zigbee2MQTT; проверьте совместимость/конфиг'
        finally:
            self._diagnose()

    def _message(self, suffix, data, retained):
        if suffix == 'bridge/response/device/configure':
            self.configuration.response(data, retained);return
        if suffix == 'bridge/response/device/remove':
            self.removals.response(data, retained);return
        if suffix == 'bridge/event':
            self.pairing.joined(data,retained)
            self.removals.joined(data, retained)
            if not retained and isinstance(data,dict) and data.get('type') in {'device_joined','device_leave'}:
                payload=data.get('data')
                source=payload.get('ieee_address') if isinstance(payload,dict) else None
                device_id=self.topics.get(source.lower()) if isinstance(source,str) else None
                if device_id:
                    if data['type']=='device_leave':self._device_left(device_id)
                    else:self.left.discard(device_id)
            return
        if suffix=='bridge/state':
            online=isinstance(data,dict) and data.get('state')=='online'
            if not online:
                self._invalidate();self.bridge=False;self.registry=False
            else:
                was=self.bridge;self.bridge=True
                if not was:
                    self.next_probe=0
                    if self.transport:self.transport.refresh()
            return
        if suffix=='bridge/response/health_check':
            if retained or not isinstance(data,dict):return
            transaction=data.get('transaction')
            sent=self.probes.get(transaction) if isinstance(transaction,str) else None
            if sent is None or self.clock()-sent>=self.config['health_timeout']:return
            # Новый ответ заменяет результаты старых проверок. Запоздалые сбои
            # не должны затирать свежее состояние. Каждую транзакцию обрабатываем один раз.
            self.probes={key:stamp for key,stamp in self.probes.items() if stamp>sent}
            if data.get('status')=='ok' and isinstance(data.get('data'),dict) and data['data'].get('healthy') is True:
                first=self.healthy_at is None;self.healthy_at=self.clock();self.bridge=True;self.error=''
                if first and self.transport:self.transport.refresh()
            else:
                self._invalidate();self.error='Zigbee2MQTT сообщает об ошибке сети'
            return
        if suffix=='bridge/devices':
            if not isinstance(data,list) or len(data)>4096:raise ValueError('Invalid registry')
            devices={};topics={};descriptors=[]
            forgotten = self.core.store.config()['zigbee_removed']
            for raw in data:
                if not isinstance(raw,dict):continue
                if raw.get('type')=='Coordinator':continue
                try:
                    descriptor=describe(raw)
                except (ValueError,TypeError,KeyError):
                    self.error='Часть записей Zigbee2MQTT имеет неподдерживаемый формат'
                    continue
                if descriptor['source_id'] not in forgotten:descriptors.append(descriptor)
            ids=self.core.store.discover_many(descriptors)
            self.pairing.registry(descriptors,retained)
            for device_id,descriptor in zip(ids,descriptors):
                descriptor['id']=device_id
                devices[device_id]=descriptor
                topics[descriptor['metadata']['friendly_name']]=device_id
                topics[descriptor['source_id']]=device_id
            for device_id in self.devices.keys()-devices.keys():self._device_left(device_id)
            self.devices=devices;self.topics=topics;self.registry=True
            self.live &= devices.keys();self.offline &= devices.keys()
            self.left &= devices.keys()
            if self.ready:self._read_devices()
            return
        if suffix=='bridge/info':
            if not isinstance(data,dict) or retained:return
            self.pairing.info(data,retained)
            # Не сохраняем весь bridge/info, поскольку он содержит конфигурацию установки и учётные данные.
            return
        if suffix=='bridge/response/permit_join':
            self.pairing.response(data,retained);return
        device_id=self.topics.get(suffix)
        availability=device_id is None and suffix.endswith('/availability')
        if availability:device_id=self.topics.get(suffix[:-13])
        if not device_id:return
        device=self.devices[device_id]
        if availability:
            value=data.get('state') if isinstance(data,dict) else data
            if value=='offline':
                self.offline=self.offline|{device_id};self.live=self.live-{device_id}
                self.core.invalidate_adapter('zigbee',device_id)
            elif value=='online':
                self.offline=self.offline-{device_id}
                if not retained and self.ready:self.core.queue.wake(device_id)
            return
        if not isinstance(data,dict):return
        # Кешированные и сохранённые MQTT-сообщения не подтверждают связь или исполнение операции.
        if retained:
            self.core.cache_state('zigbee',device_id,state_values(device['capabilities'],data,retained=True));return
        if not self.ready:return
        if not device['capabilities']:
            # На неизвестное устройство сохраняем один ограниченный снимок диагностики без секретов bridge/info.
            if len(json.dumps(data,ensure_ascii=False))<=16384:
                def diagnostic(runtime):
                    snapshots=runtime.setdefault('zigbee_unknown',{})
                    snapshots[device_id]={'observed_at':self.core.clock(),'state':deepcopy(data)}
                    for key in list(snapshots)[:-32]:snapshots.pop(key)
                self.core.store.update_runtime(diagnostic)
        caps=device['capabilities'];values=state_values(caps,data)
        valid={}
        for cap in caps:
            if cap['id'] not in values:continue
            value=values[cap['id']]
            try:
                if cap['type'] not in {'event','object'}:validate_value(cap,value)
                valid[cap['id']]=value
            except HomeError:continue
        self.live=self.live|{device_id};self.offline=self.offline-{device_id};self.left.discard(device_id)
        self.core.report_state('zigbee',device_id,valid)
        for command_id,pending in list(self.pending.items()):
            if pending['device_id']==device_id and pending['capability_id'] in valid and self.clock()<pending['deadline']:
                cap=next(c for c in caps if c['id']==pending['capability_id'])
                if command_matches(cap,pending['value'],valid[pending['capability_id']]):
                    self.core.report_command_state(command_id,device_id,pending['capability_id'],pending['value'])
                    self.pending.pop(command_id,None)

    def _device_left(self, device_id):
        self.live.discard(device_id);self.offline.add(device_id);self.left.add(device_id)
        self.pending={key:item for key,item in self.pending.items() if item['device_id']!=device_id}
        self.core.invalidate_adapter('zigbee',device_id,
            reason='Устройство вышло из Zigbee-сети. Требуется повторное сопряжение.')

    def _read_devices(self):
        for device in self.devices.values():
            if device['metadata'].get('interview_state') not in (None,'SUCCESSFUL'):continue
            read={}
            for cap in device['capabilities']:
                if cap['binding']['access'] & 4 and len(cap['binding']['path'])==1:
                    if cap['type']=='color':
                        keys=('hue','saturation') if cap['binding']['color_mode']=='hs' else ('x','y')
                        value={key:'' for key in keys}
                    else:value=''
                    topic,payload=command_target(device['source_id'],cap,{cap['property']:value},'get')
                    read.setdefault(topic,{}).update(payload)
            for topic,payload in read.items():self._publish(topic,payload)

    def execute(self, device, capability, value, command_id):
        with self.lock:
            if not self.ready:
                raise HomeError('Нет готовности Zigbee2MQTT. Проверьте состояние Zigbee-сети.','ZIGBEE_NETWORK_UNAVAILABLE',409)
            # Одно предупреждение о доступности не должно блокировать принудительную команду.
            if device['id'] not in self.devices or device['id'] in self.left:
                raise HomeError('Устройство вышло из Zigbee-сети. Требуется повторное сопряжение.','ZIGBEE_DEVICE_MISSING',409)
            if self.removals.pending_device(device['id']):raise HomeError('Устройство удаляется','BUSY',409)
            topic,payload=command_target(device['source_id'],capability,command_payload(capability,value),'set')
            self.pending[command_id]=dict(device_id=device['id'],capability_id=capability['id'],value=value,deadline=self.clock()+30)
            try:self._publish(topic,payload)
            except Exception:
                self.pending.pop(command_id,None);raise

    def request_state(self, device, capability):
        with self.lock:
            if not self.ready or not capability['binding']['access'] & 4:
                raise HomeError('Zigbee-устройство не поддерживает чтение состояния для переключения')
            topic,payload=command_target(device['source_id'],capability,{capability['property']:''},'get')
            self._publish(topic,payload)

    def permit_join(self, seconds):
        if getattr(getattr(self.core,'updates',None),'block_commands',False):
            raise HomeError('Zigbee обновляется или восстанавливается','UPDATING',409)
        with self.lock:
            return self.pairing.request(seconds)

    def remove(self, device_id, force=False):
        return self.removals.request(device_id, force)

    def removal_status(self, request_id):
        return self.removals.status(request_id)

    def configure_device(self, device_id):
        return self.configuration.request(device_id)

    def configuration_status(self, request_id):
        return self.configuration.status(request_id)

