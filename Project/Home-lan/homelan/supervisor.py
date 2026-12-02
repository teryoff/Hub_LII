"""Управляем брокером и Z2M только после явного включения. У внешних компонентов нет наших дескрипторов процессов."""
from contextlib import nullcontext
from copy import deepcopy
import signal
from threading import Event, Lock, RLock, Thread
from time import monotonic
from .owned_process import OwnedProcess
from .diagnostics import StateLog, event
from .models import HomeError


class Supervisor:
    def __init__(self,core,*,factory=OwnedProcess,timer=monotonic):
        self.core,self.factory,self.timer=core,factory,timer
        self.config=core.store.config('supervisor')['supervisor']
        self.names=('broker','zigbee')
        self.processes={};self.rows={};self.attempts={};self.started={};self.retry={}
        self.unhealthy={};self.healthy_since={}
        self.lock=RLock();self.closed=Event();self.worker=None
        self.error='';self.worker_error=''
        self.maintenance=set()
        self.restart_lock = Lock()
        self.diagnostics=StateLog()

    def health(self,name):
        adapter=self.core.adapters.get('zigbee')
        return bool(adapter and (getattr(adapter,'mqtt',False) if name=='broker' else getattr(adapter,'ready',False)))

    def status(self):
        with self.lock:
            current=self.core.store.config('supervisor')
            changed=self.config!=current['supervisor']
            return dict(components=[dict(id=name,mode=self.config[name]['mode'],
                **deepcopy(self.rows.get(name,{'state':'not_started','ready':False,'error':''})),
                retry_in=max(0,int(self.retry.get(name,0)-self.timer()+.999)),
                restart_allowed=self._restart_available(name)) for name in self.names],
                restart_required=changed,error=self.error or self.worker_error)

    def _restart_available(self, name):
        updates = getattr(self.core, 'updates', None)
        state = self.rows.get(name, {}).get('state')
        now = self.timer()
        just_started = state == 'starting' and now - self.started.get(name, now) < 5
        return (self.config[name]['mode'] == 'managed' and not self.maintenance
                and not self.closed.is_set() and not self.core.stopping
                and not (updates and (updates.operation or updates.block_commands))
                and state != 'waiting' and not just_started)

    def restart(self, name):
        if name not in self.names:
            raise HomeError('Компонент не найден', 'NOT_FOUND', 404)
        if not self.restart_lock.acquire(blocking=False):
            raise HomeError('Дождитесь завершения перезапуска', 'BUSY', 409)
        updates = getattr(self.core, 'updates', None)
        try:
            with (updates.lock if updates else nullcontext()), self.lock:
                if self.config[name]['mode'] != 'managed':
                    raise HomeError('HomeLAN не управляет этим компонентом', 'UNAVAILABLE', 409)
                if not self._restart_available(name):
                    raise HomeError('Компонент занят. Дождитесь завершения операции', 'BUSY', 409)
                adapter = self.core.adapters.get('zigbee')
                if adapter and adapter.ready and adapter.pairing.required():
                    raise HomeError('Дождитесь завершения добавления Zigbee-устройства', 'BUSY', 409)

                # Локальный мост зависит от брокера. Останавливаем мост первым
                # и даём штатному наблюдателю запустить его после готовности MQTT.
                targets = [name]
                if name == 'broker' and self.config['zigbee']['mode'] == 'managed':
                    targets.insert(0, 'zigbee')
                for target in targets:
                    process = self.processes.get(target)
                    if process and process.supports_graceful_stop and process.poll() is None:
                        if not process.stop_gracefully() and process.poll() is None:
                            raise HomeError('Компонент не подтвердил остановку', 'STOP_FAILED', 409)
                    if not self._stop(target):
                        raise HomeError('Компонент не удалось остановить', 'STOP_FAILED', 409)
                    for state in (self.retry, self.attempts, self.started, self.unhealthy, self.healthy_since):
                        state.pop(target, None)
                    self.rows[target] = dict(state='starting', ready=False, error='')

                event('HOME_COMPONENT_RESTART_REQUESTED', component=name)
        finally:
            self.restart_lock.release()

    def start(self):
        self.tick() # Сначала запускаем брокер. Z2M ждёт готовности MQTT.
        self.worker=Thread(target=self._loop,name='homelan-supervisor',daemon=True);self.worker.start()

    def _stop(self,name,*,graceful=False):
        process=self.processes.get(name)
        if process:
            adapter=self.core.adapters.get('zigbee')
            if hasattr(adapter,'owned_component_stopped'):
                try:adapter.owned_component_stopped(name)
                except Exception:
                    # Повреждённое состояние не должно мешать остановке принадлежащего нам процесса ОС.
                    self.error='Не удалось сохранить остановку компонента'
            try:stopped=process.stop_gracefully() if graceful else process.stop()
            except Exception:stopped=False
            if not stopped:
                self.rows[name]=dict(state='stop_failed',ready=False,error='Дочерний процесс не завершён; новый экземпляр заблокирован')
                self._diagnose()
                return False
            self.processes.pop(name,None)
        return True

    def _failure(self,name,message,exit_code=None):
        process=self.processes.get(name)
        if not self._stop(name):return
        if process:
            # Запоминаем исходное состояние до очистки, которая может завершить дочерние процессы.
            fields=dict(component=name,pid=getattr(process,'pid',None),reason=message,
                        returncode=exit_code,status='error',
                        uptime_seconds=round(max(0,self.timer()-self.started.get(name,self.timer())),2))
            if exit_code is not None and exit_code<0:
                try:fields['signal']=signal.Signals(-exit_code).name
                except ValueError:fields['signal']=str(-exit_code)
            event('HOME_COMPONENT_EXIT',**fields)
            if hasattr(process,'stderr_tail'):
                try:
                    lines,truncated=process.stderr_tail()
                    for number,line in enumerate(lines,1):
                        event('HOME_COMPONENT_STDERR_ERROR',component=name,pid=fields['pid'],
                              line=number,detail=line)
                    if truncated:
                        event('HOME_COMPONENT_STDERR_ERROR',component=name,pid=fields['pid'],
                              detail='Показан ограниченный конец аварийного вывода')
                except Exception:
                    event('HOME_COMPONENT_STDERR_ERROR',component=name,detail='Аварийный вывод недоступен')
        settings=self.config[name];count=self.attempts.get(name,0)
        self.retry[name]=self.timer()+min(settings['restart_max'],settings['restart_initial']*2**min(count,10))
        self.attempts[name]=min(count+1,11)
        self.unhealthy.pop(name,None);self.healthy_since.pop(name,None)
        self.rows[name]=dict(state='backoff',ready=False,error=message)

    def _diagnose(self):
        for name, row in self.rows.items():
            self.diagnostics.changed(name,row['state'],row.get('error',''))

    def tick(self):
        if self.closed.is_set() or self.core.stopping:return
        with self.lock:
            now=self.timer()
            for name in self.names:
                settings=self.config[name];healthy=self.health(name)
                if name in self.maintenance:
                    self.rows[name]=dict(state='updating',ready=False,error='Обновление или восстановление компонентов');continue
                if settings['mode']=='disabled':
                    self.rows[name]=dict(state='disabled',ready=False,error='');continue
                if settings['mode']=='external':
                    self.rows[name]=dict(state='external',ready=healthy,error='');continue
                process=self.processes.get(name)
                # Потеря MQTT-подписки HomeLAN не доказывает остановку
                # брокера и Z2M. Даём работающему Z2M тот же ограниченный срок
                # на восстановление, что используется ниже. Первый разрыв соединения не завершает процесс.
                # При первом запуске по-прежнему ждём готовности MQTT.
                broker_missing = self.config['broker']['mode']=='managed' and 'broker' not in self.processes
                if name=='zigbee' and (broker_missing or not process and not self.health('broker')):
                    if self._stop(name):self.rows[name]=dict(state='waiting',ready=False,error='Ожидание MQTT')
                    continue
                if process:
                    exit_code=process.poll()
                    if exit_code is not None:
                        self._failure(name,'Процесс завершился',exit_code);continue
                    if self.rows.get(name,{}).get('state')=='stop_failed':
                        self._stop(name);continue
                    if healthy:
                        self.unhealthy.pop(name,None)
                        stable=self.healthy_since.setdefault(name,now)
                        self.rows[name]=dict(state='ready',ready=True,error='')
                        if now-stable>=settings['stable_seconds']:self.attempts[name]=0
                    else:
                        self.healthy_since.pop(name,None)
                        unhealthy=self.unhealthy.setdefault(name,now)
                        if now-unhealthy>=settings['startup_timeout']:
                            self._failure(name,'Нет готовности компонента');continue
                        self.rows[name]=dict(state='starting',ready=False,error='')
                    continue
                if now<self.retry.get(name,0):continue
                try:
                    self.processes[name]=self.factory(settings)
                    self.started[name]=now
                    self.unhealthy[name]=now
                    self.rows[name]=dict(state='starting',ready=False,error='')
                except Exception as error:
                    event('HOME_COMPONENT_START_FAILED',component=name,exception=type(error).__name__)
                    self._failure(name,'Не удалось запустить компонент; проверьте локальную установку')
            self._diagnose()

    def _loop(self):
        while not self.closed.wait(.5):
            try:
                self.tick()
                self.worker_error=''
                self.diagnostics.recovered('supervisor')
            except Exception as error:
                self.worker_error='Ошибка наблюдения за компонентами'
                self.diagnostics.changed('supervisor','error',type(error).__name__)

    def quiesce(self):
        self.closed.set()
        if self.worker:self.worker.join(timeout=2)
        with self.lock:
            if self._stop('zigbee'):self.rows['zigbee']=dict(state='stopped',ready=False,error='')

    def stop(self):
        self.quiesce()
        with self.lock:
            if self._stop('broker'):self.rows['broker']=dict(state='stopped',ready=False,error='')
