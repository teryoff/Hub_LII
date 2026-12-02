"""Локальная очередь автоматизации с ограничениями. Запуск из предыдущей сессии процесса не продолжается."""
from copy import deepcopy
from datetime import datetime
from hashlib import sha256
from queue import Queue, Empty, Full
from threading import Event, Lock, Thread
from time import monotonic
from uuid import uuid4

from common_config import load_named_config
from account_auth import can_access_service
from service_permissions.homelan import home_settings_allowed, home_scenario_allowed
from account_access_rules import action_allowed
from schemas.home import valid_id
from schemas.home_scenarios import triggers
from .models import HomeError, find, same_value, command_matches
from .scenario_store import version
from .scenario_plugins import Plugins

ACTIVE={'queued','running','waiting'}


def matches(value,operator,expected,capability=None):
    if value is None:return False
    if capability and capability['type']=='color':
        from .colors import valid_hex
        if not valid_hex(value) or not valid_hex(expected):return False
        equal=command_matches(capability,expected,value)
        return equal if operator=='eq' else not equal if operator=='ne' else False
    if operator=='eq':return same_value(value,expected)
    if operator=='ne':return not same_value(value,expected)
    if type(value) not in (int,float) or type(expected) not in (int,float):return False
    return {'gt':lambda:value>expected,'gte':lambda:value>=expected,
            'lt':lambda:value<expected,'lte':lambda:value<=expected}[operator]()


class ScenarioEngine:
    def __init__(self,core,*,timer=monotonic):
        self.core,self.timer=core,timer
        self.plugins=Plugins()
        self.events=Queue(maxsize=256)
        self.api_events=Queue(maxsize=256)
        self.closed=Event()
        self.signal=Event()
        self.worker=None
        self.tick_lock=Lock()
        self.deadlines={}
        self.delays={}
        self.periods={}
        self.refreshes={}
        self.toggle_owners={}
        from .scenario_conditions import Conditions
        self.conditions=Conditions(self)
        self.error='';self.worker_error=''
        from .camera_triggers import CameraTriggers
        self.camera_triggers=CameraTriggers(self)

    def start(self):
        self.recover()
        self.worker=Thread(target=self._loop,name='homelan-scenarios',daemon=True)
        self.worker.start()

    def stop(self):
        self.closed.set()
        self.signal.set()
        self.core.alerts.stop()
        if self.worker:self.worker.join(timeout=2)
        def stop(doc):
            for run in doc['scenario_runs'].values():
                if run['boot_id']==self.core.boot_id and run['status'] in ACTIVE:
                    run.update(status='interrupted',error='HomeLAN остановлен; продолжения не будет',updated_at=self.core.clock())
        self.core.store.update_runtime(stop)

    def recover(self):
        doc=self.core.store.runtime('scenario_runs')
        if any(r['status'] in ACTIVE and r['boot_id']!=self.core.boot_id for r in doc['scenario_runs'].values()):
            def recover(data):
                for run in data['scenario_runs'].values():
                    if run['status'] in ACTIVE and run['boot_id']!=self.core.boot_id:
                        run.update(status='interrupted',error='HomeLAN перезапущен; продолжения не будет',updated_at=self.core.clock())
            self.core.store.update_runtime(recover)

    def observe(self,device_id,state,previous,availability,scenarios):
        if self.closed.is_set() or self.core.stopping:return
        self.conditions.changed(device_id,state,scenarios,availability)
        if availability!='online':return
        versions={s['id']:version(s) for s in scenarios if s['enabled'] and any(t.get('device_id')==device_id for t in triggers(s))}
        if not versions:return
        try:
            self.events.put_nowait((device_id,deepcopy(state),deepcopy(previous),uuid4().hex,versions,self.timer()))
            self.signal.set()
        except Full:self.error='Очередь событий переполнена; часть событий пропущена'

    def _authorized(self,scenario,actor_id,source):
        if source=='auto':return True
        user=load_named_config('hub_accounts')['users'].get(actor_id)
        if not user or not can_access_service(user,'homelan'):return False
        if source == 'external':return action_allowed(user, 'home_edit_scenarios')
        return home_scenario_allowed(user, scenario['id']) and (home_settings_allowed(user) or scenario['allow_manual'])

    def observe_api(self,source_id,value,previous,digest,scenarios):
        if self.closed.is_set() or self.core.stopping:return
        self.conditions.changed_api(source_id,value,scenarios)
        versions={s['id']:version(s) for s in scenarios if s['enabled'] and any(
                  t['type']=='api' and t.get('source_id')==source_id for t in triggers(s))}
        if not versions:return
        try:
            self.api_events.put_nowait((source_id,value,previous,digest,versions,self.timer(),uuid4().hex))
            self.signal.set()
        except Full:self.error='Очередь событий API переполнена; часть событий пропущена'

    def _api_events(self,config):
        for _ in range(32):
            try:identity,value,previous,digest,versions,observed,event_id=self.api_events.get_nowait()
            except Empty:break
            if self.timer()-observed>5:continue
            source=next((s for s in config['api_sources'] if s['id']==identity and s['enabled']),None)
            if not source:continue
            row=self.core.api_sources.observation(source)
            runtime=self.core.store.runtime('api_sources')['api_sources'].get(identity,{})
            if not row['valid'] or runtime.get('version')!=digest or not same_value(row.get('value'),value):continue
            for scenario in config['scenarios']:
                if not scenario['enabled'] or versions.get(scenario['id'])!=version(scenario):continue
                for trigger in triggers(scenario):
                    if trigger['type']!='api' or trigger['source_id']!=identity:continue
                    op=trigger['operator']
                    if not matches(previous,op,trigger['value']) and matches(value,op,trigger['value']):
                        self._automatic(scenario,event_id,trigger);break

    def _reserve(self,doc,scenario,actor_id,request_id,source,trigger=None):
        if self.closed.is_set() or self.core.stopping:raise HomeError('HomeLAN останавливается','STOPPING',503)
        existing=next((r for r in doc['scenario_runs'].values() if r['actor_id']==actor_id and r['request_id']==request_id
                       and r['scenario_id']==scenario['id']),None)
        if existing:return existing['id']
        if not scenario['enabled']:raise HomeError('Сценарий выключен','DISABLED',409)
        active=[r for r in doc['scenario_runs'].values() if r['status'] in ACTIVE and r['boot_id']==self.core.boot_id]
        serial_toggles=all(a['type']=='toggle' for a in [*scenario['actions'],*scenario.get('else_actions',[])])
        if len(active)>=16 or not serial_toggles and any(r['scenario_id']==scenario['id'] for r in active):
            raise HomeError('Сценарий уже выполняется или очередь занята','BUSY',409)
        now,elapsed=self.core.clock(),self.timer()
        slot=doc['scenario_schedule'].setdefault(scenario['id'],dict(boot_id=self.core.boot_id,last_started=0,last_daily=''))
        if slot['boot_id']==self.core.boot_id and slot['last_started'] and elapsed-slot['last_started']<scenario['cooldown_seconds']:
            raise HomeError('Слишком частый запуск сценария','COOLDOWN',429)
        if source!='manual' and sum(r['source']!='manual' and r['boot_id']==self.core.boot_id and now-r['created_at']<60
                                   for r in doc['scenario_runs'].values())>=20:
            raise HomeError('Остановлена цепочка частых автозапусков','RATE_LIMIT',429)
        identity=uuid4().hex
        doc['scenario_runs'][identity]=dict(id=identity,scenario_id=scenario['id'],boot_id=self.core.boot_id,
            actor_id=actor_id,request_id=request_id,source=source,version=version(scenario),status='queued',step=0,
            created_at=now,updated_at=now,deadline=now+scenario['timeout_seconds'],wake_at=0,command_id='',
            reported=False,error='',actions=deepcopy(scenario['actions']),trigger=deepcopy(trigger or scenario['trigger']),branch='')
        slot.update(boot_id=self.core.boot_id,last_started=elapsed)
        finished=sorted((r for r in doc['scenario_runs'].values() if r['status'] not in ACTIVE),key=lambda r:r['created_at'])
        for old in finished[:-240]:doc['scenario_runs'].pop(old['id'])
        return identity

    def enqueue(self,scenario_id,actor_id,request_id,source='manual',*,trigger=None):
        if not isinstance(request_id,str) or not valid_id(request_id):raise HomeError('Некорректный ID запуска')
        scenario=find(self.core.store.config('scenarios')['scenarios'],scenario_id)
        if not self._authorized(scenario,actor_id,source):raise HomeError('Нет права запуска сценария','FORBIDDEN',403)
        result=[]
        self.core.store.update_runtime(lambda doc:result.append(self._reserve(doc,scenario,actor_id,request_id,source,trigger)))
        self.signal.set()
        return self.get_run(result[0],actor_id,True)

    def emit_external(self,name,actor_id,request_id):
        if not self._authorized({},actor_id,'external'):raise HomeError('Требуется администратор','FORBIDDEN',403)
        if not isinstance(name,str) or not name or len(name)>64 or not isinstance(request_id,str) or not valid_id(request_id):
            raise HomeError('Некорректное внешнее событие')
        config=self.core.store.config('scenarios')
        identity=sha256((actor_id+'\0'+request_id).encode()).hexdigest()
        receipt={}
        def change(doc):
            old=doc['scenario_events'].get(identity)
            if old:
                if old['name']!=name:raise HomeError('ID события уже использован','CONFLICT',409)
                receipt.update(old);return
            result=dict(name=name,actor_id=actor_id,request_id=request_id,boot_id=self.core.boot_id,created_at=self.core.clock(),runs=[])
            for scenario in config['scenarios']:
                if scenario['enabled']:
                    trigger=next((t for t in triggers(scenario) if t['type']=='external' and t.get('name')==name),None)
                    if trigger:
                        try:result['runs'].append(self._reserve(doc,scenario,actor_id,identity,'external',trigger))
                        except HomeError:continue
            doc['scenario_events'][identity]=result
            for key in list(doc['scenario_events'])[:-128]:doc['scenario_events'].pop(key)
            receipt.update(result)
        self.core.store.update_runtime(change)
        self.signal.set()
        return receipt

    @staticmethod
    def public(run):
        return {k:run[k] for k in ('id','scenario_id','status','step','source','created_at','updated_at','wake_at','error')}

    def get_run(self,run_id,actor_id,admin=False):
        self.recover()
        run=self.core.store.runtime('scenario_runs')['scenario_runs'].get(run_id)
        if not run or not (admin or run['actor_id']==actor_id):raise HomeError('Запуск не найден','NOT_FOUND',404)
        return self.public(run)

    def cancel(self,run_id,actor_id,admin=False):
        self.get_run(run_id,actor_id,admin)
        self._update(run_id,status='cancelled',error='Запуск отменён; уже выполненные действия не откатываются')

    def _update(self,run_id,**values):
        changed=[]
        def change(doc):
            run=doc['scenario_runs'].get(run_id)
            if run and run['boot_id']==self.core.boot_id and run['status'] in ACTIVE:
                if any(run.get(k)!=v for k,v in values.items()):changed.append(True)
                run.update(values,updated_at=self.core.clock())
        self.core.store.update_runtime(change)
        if changed:self.signal.set()

    def listing(self,account):
        self.recover()
        config=self.core.store.config('scenarios');runs=self.core.store.runtime('scenario_runs')['scenario_runs']
        result=[]
        for scenario in config['scenarios']:
            editor = action_allowed(account, 'home_edit_scenarios')
            permitted = home_scenario_allowed(account, scenario['id'])
            if not editor and not permitted:continue
            row=deepcopy(scenario) if editor else {k:scenario[k] for k in ('id','name','enabled','allow_manual')}
            last=max((r for r in runs.values() if r['scenario_id']==scenario['id']),key=lambda r:r['created_at'],default=None)
            row['can_run']=scenario['enabled'] and permitted and (home_settings_allowed(account) or scenario['allow_manual'])
            row['last_run']=self.public(last) if last else None
            row['can_cancel']=bool(last and last['status'] in ACTIVE and (home_settings_allowed(account) or last['actor_id']==account['user_id']))
            row['action_count']=len(scenario['actions'])
            result.append(row)
        return dict(scenarios=result,error=self.error or self.worker_error or self.camera_triggers.error,worker_running=bool(self.worker and self.worker.is_alive()))

    def _conditions(self,scenario):
        return self.conditions.evaluate(scenario) is True

    def _automatic(self,scenario,request_id,trigger=None):
        try:self.enqueue(scenario['id'],'home_automation',request_id,'auto',trigger=trigger)
        except HomeError as error:
            if error.code=='RATE_LIMIT':self.error=str(error)

    def _events(self,config):
        devices=None
        for _ in range(32):
            try:device_id,state,previous,event_id,versions,observed=self.events.get_nowait()
            except Empty:break
            if self.timer()-observed>5:continue
            if devices is None:devices=self.core.store.config('devices')['devices']
            device=next((d for d in devices if d['id']==device_id),None)
            if not device or not device['enabled']:continue
            for scenario in config['scenarios']:
                if not scenario['enabled'] or versions.get(scenario['id'])!=version(scenario):continue
                for trigger in triggers(scenario):
                    if trigger.get('device_id')!=device_id:continue
                    key=trigger.get('capability_id')
                    if key not in state:continue
                    matched=trigger['type']=='event' and same_value(state[key],trigger['value'])
                    if trigger['type']=='state' and key in previous:
                        cap=next((c for c in device['capabilities'] if c['id']==key),None)
                        if cap and cap['type']=='color':
                            from .colors import valid_hex
                            if not valid_hex(previous[key]):continue
                        matched=not matches(previous[key],trigger['operator'],trigger['value'],cap) and matches(state[key],trigger['operator'],trigger['value'],cap)
                    if matched:self._automatic(scenario,event_id,trigger);break

    def _timers(self,config):
        now=self.timer();local=datetime.fromtimestamp(self.core.clock());minute=local.strftime('%Y-%m-%d %H:%M')
        current_ids={s['id'] if i==0 else s['id']+':'+str(i) for s in config['scenarios'] for i,_ in enumerate(triggers(s))}
        self.periods={key:value for key,value in self.periods.items() if key in current_ids}
        for scenario in config['scenarios']:
            for index,trigger in enumerate(triggers(scenario)):
                kind=trigger['type'];key=scenario['id'] if index==0 else scenario['id']+':'+str(index)
                fingerprint=version(scenario)
                if not scenario['enabled'] or kind not in {'interval','daily'}:
                    self.periods.pop(key,None);continue
                previous=self.periods.get(key)
                if previous is None or previous[0]!=fingerprint:
                    self.periods[key]=(fingerprint,now+trigger['seconds'] if kind=='interval' else minute);continue
                if kind=='interval' and now>=previous[1]:
                    self.periods[key]=(fingerprint,now+trigger['seconds'])
                    self._automatic(scenario,uuid4().hex,trigger)
                if kind=='daily' and minute!=previous[1]:
                    self.periods[key]=(fingerprint,minute)
                    if local.strftime('%H:%M')==trigger['time']:
                        day=local.strftime('%Y-%m-%d')
                        def daily(doc):
                            slot=doc['scenario_schedule'].setdefault(key,dict(boot_id=self.core.boot_id,last_started=0,last_daily=''))
                            if slot.get('last_daily')==day:return
                            try:self._reserve(doc,scenario,'home_automation','daily:'+key+':'+day,'auto',trigger)
                            except HomeError:return
                            doc['scenario_schedule'][key]['last_daily']=day
                        self.core.store.update_runtime(daily)

    def _step(self,run,scenario):
        key=run['id']
        current=self.core.store.runtime('scenario_runs')['scenario_runs'].get(key)
        if not current or current['status'] not in ACTIVE:return
        scenario=next((s for s in self.core.store.config('scenarios')['scenarios'] if s['id']==run['scenario_id']),None)
        if run['boot_id']!=self.core.boot_id:return
        if not scenario or not scenario['enabled'] or version(scenario)!=run['version']:
            self._update(key,status='cancelled',error='Сценарий изменён, выключен или удалён');return
        if not self._authorized(scenario,run['actor_id'],run['source']):
            self._update(key,status='cancelled',error='Право запуска отозвано');return
        limit=self.deadlines.setdefault(key,self.timer()+max(0,run['deadline']-self.core.clock()))
        if self.timer()>=limit:
            self._update(key,status='failed',error='Истекло время выполнения сценария');return
        if run['status']=='queued':
            trigger=run.get('trigger',scenario['trigger'])
            if run['source']=='auto' and trigger['type']=='api' and not matches(self.core.api_sources.value(trigger['source_id']),trigger['operator'],trigger['value']):
                self._update(key,status='skipped',error='Ответ API изменился или устарел');return
            satisfied=self.conditions.evaluate(scenario)
            if satisfied is None:return
            if not satisfied and not scenario.get('else_actions'):
                self._update(key,status='skipped',error='Условия не выполнены или показания устарели');return
            branch='then' if satisfied else 'else'
            self._update(key,status='running',branch=branch,
                         actions=deepcopy(scenario['actions'] if satisfied else scenario['else_actions']));return
        if run['command_id']:
            command=self.core.runtime()['commands'].get(run['command_id'])
            if not command or command['status'] in {'failed','timeout','cancelled'}:
                self._update(key,status='failed',error='Результат отправки WOL неизвестен; повтора не будет' if run['command_id']=='wol-dispatching' else 'Устройство не подтвердило действие');return
            if command['status'] in {'confirmed','reported'}:
                self._update(key,status='running',step=run['step']+1,command_id='',reported=run['reported'] or command['status']=='reported')
            return
        if run['wake_at']:
            due=self.delays.setdefault(key,self.timer()+max(0,run['wake_at']-self.core.clock()))
            if self.timer()>=due:
                self.delays.pop(key,None);self._update(key,status='running',step=run['step']+1,wake_at=0)
            return
        if run['step']>=len(run['actions']):
            self._update(key,status='dispatched' if run.get('wake_sent') or run.get('push_sent') else 'reported' if run['reported'] else 'succeeded');return
        action=run['actions'][run['step']]
        if action['type']=='alerts':
            self.core.alerts.submit(action['level'],action['text'],
                lambda:not self.closed.is_set() and self._authorized(scenario,run['actor_id'],run['source']),
                actor=run['actor_id'],request_id=run['id']+':'+str(run['step']))
            self._update(key,status='running',step=run['step']+1,push_sent=True);return
        if action['type'] in {'wol','toggle'}:
            from .scenario_device_actions import wake, toggle
            (wake if action['type']=='wol' else toggle)(self,run,action);return
        if action['type']=='delay':
            self.delays[key]=self.timer()+action['seconds']
            self._update(key,status='waiting',wake_at=self.core.clock()+action['seconds']);return
        if action['type']=='plugin':
            commands=self.plugins.expand(action,self.core.snapshot(),self.core.store.config())
            actions=run['actions'][:run['step']]+commands+run['actions'][run['step']+1:]
            if len(actions)>64:raise HomeError('Расширение создало слишком много шагов')
            self._update(key,actions=actions);return
        target=find(self.core.store.config('devices')['devices'], action['device_id'])
        if self.core.device_status(target, self.core.runtime()) != 'online':
            raise HomeError('Нет свежих данных цели сценария', 'UNAVAILABLE', 409)
        self._command_action(run,action)

    def _command_action(self,run,action):
        key=run['id']
        # Ручная команда может занимать тот же выход. Перед выполнением этого шага
        # ждём её результата, чтобы не потерять одно из двух нажатий.
        if any(c['device_id']==action['device_id'] and c['capability_id']==action['capability_id']
               and c['status']=='sent' for c in self.core.runtime()['commands'].values()):return
        claimed=[]
        def claim(doc):
            current=doc['scenario_runs'].get(key)
            if current and current['status'] in ACTIVE and current['step']==run['step'] and not current['command_id']:
                current.update(status='waiting',command_id='dispatching',updated_at=self.core.clock())
                claimed.append(True)
        self.core.store.update_runtime(claim)
        if not claimed:return
        try:
            command=self.core.command(action['device_id'],action['capability_id'],action['value'],run['actor_id'],f"scenario:{key}:{run['step']}")
        except HomeError as error:
            if error.code!='BUSY':raise
            self._update(key,status='running',command_id='');return
        self._update(key,status='waiting',command_id=command['id'])

    def tick(self):
        if self.closed.is_set() or self.core.stopping:return
        with self.tick_lock:
            self.recover()
            config=self.core.store.config('scenarios','api_sources')
            self.conditions.prune(config['scenarios'])
            self.conditions.track(config['scenarios'])
            self._events(config);self._api_events(config);self._timers(config)
            self.camera_triggers.tick(config)
            scenarios={s['id']:s for s in config['scenarios']}
            runs=self.core.store.runtime('scenario_runs')['scenario_runs']
            for run in runs.values():
                if self.closed.is_set() or self.core.stopping:break
                if run['status'] not in ACTIVE:continue
                try:self._step(run,scenarios.get(run['scenario_id']))
                except HomeError as error:self._update(run['id'],status='failed',error=str(error))
                except Exception:self._update(run['id'],status='failed',error='Ошибка шага; дальнейшие действия остановлены')
            active={key for key,run in runs.items() if run['status'] in ACTIVE}
            self.toggle_owners={target:owner for target,owner in self.toggle_owners.items()
                if owner[0] in active and runs[owner[0]]['step']==owner[1]}
            self.deadlines={key:value for key,value in self.deadlines.items() if key in active}
            self.delays={key:value for key,value in self.delays.items() if key in active}
            self.refreshes={key:value for key,value in self.refreshes.items() if key[0] in active}

    def _loop(self):
        while not self.closed.is_set():
            self.signal.wait(.1);self.signal.clear()
            if self.closed.is_set():break
            try:
                self.tick()
                self.worker_error=''
                self.core.diagnostics.recovered('scenario-worker')
            except Exception as error:
                self.worker_error='Не удалось обработать сценарии; проверьте конфиги'
                self.core.diagnostics.changed('scenario-worker','error',type(error).__name__)
