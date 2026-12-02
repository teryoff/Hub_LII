"""Сохраняющий состояние движок с ограничениями. Выполняет реальные и тестовые запуски независимо от браузера."""
from copy import deepcopy
from datetime import datetime, timedelta
from hashlib import sha256
import json
from random import SystemRandom
from threading import Event, RLock, Thread
from time import monotonic
from uuid import uuid4

from common_config import load_named_config, update_named_config, CONFIG_DIR
from account_auth import can_access_service
from service_permissions.homelan import home_room_allowed, home_scenario_allowed, home_settings_allowed
from account_access_rules import action_allowed
from schemas.home_graphs import check_json
from ..diagnostics import StateLog
from .catalog import (DASHBOARD_PORTS, DASHBOARD_SCENARIOS, NODES, REPEATER_OUTPUTS, call_interface, dashboard_key_port,
                      dashboard_switches, value_matches, group_devices, scenario_entry)
from .commands import Commands
from .portal import MAX_DEPTH, SIGNALS_PER_MINUTE, contract, filter_event, parameters, payload
from .signals import deliver as deliver_signal, send as send_signal
from .snapshots import step_snapshot
from .storage import Journal, encode
from .validation import validate, set_scenarios_enabled, DEFAULT_POLICY
from .values import Values, known, unknown, valid
from ..models import HomeError, find, same_value, validate_value

ACTIVE={'running','waiting'}
SCENARIO_ACTIONS = {'enable': 'Включить сценарии', 'disable': 'Выключить сценарии', 'toggle': 'Переключить сценарии'}


def token(node,previous=None,port='in'):
    previous=previous or {}
    return dict(id=uuid4().hex,node=node,port=port,values=deepcopy(previous.get('values',{})),
                forks=deepcopy(previous.get('forks',[])),loops=deepcopy(previous.get('loops',{})))


class GraphEngine:
    def __init__(self,core,path=None):
        self.core=core
        self.journal=Journal(path)
        self.commands=Commands(self)
        self.lock=RLock()
        self.closed=Event()
        self.signal=Event()
        self.worker=None
        self.error=''
        self.diagnostics=StateLog()
        self.next_camera=0
        self.next_availability=0
        self.timer=monotonic
        self.rows_stamp=object()
        self.rows_cache=[]
        self.random=SystemRandom()
        self.info_deadline=float('-inf')
        self.info_cache={}

    def info_snapshot(self):
        """Все ноды данных используют одно ограниченное локальное чтение в секунду."""
        now=self.timer()
        if now>=self.info_deadline:
            from info_telemetry import snapshot
            self.info_cache=snapshot();self.info_deadline=now+1
        return self.info_cache

    def authorize(self,actor,source):
        if source=='auto' and actor=='home_automation': return
        account=load_named_config('hub_accounts')['users'].get(actor)
        if not account or not can_access_service(account,'homelan'):
            raise HomeError('Право запуска отозвано','FORBIDDEN',403)
        return account

    def authorize_graph(self,graph,actor,source,graph_id):
        account = self.authorize(actor,source)
        if source=='manual':
            if not home_scenario_allowed(account,graph_id) or not (home_settings_allowed(account) or graph['allow_manual']):
                raise HomeError('Право ручного запуска отозвано','FORBIDDEN',403)
        return account

    def start(self):
        self.closed.clear()
        self.worker=Thread(target=self._loop,name='homelan-graphs',daemon=True)
        self.worker.start()

    def stop(self):
        self.closed.set();self.signal.set()
        if self.worker:self.worker.join(timeout=3)
        self.commands.close()

    def rows(self):
        # Проверкой и записью занимается Common. Кешируем только отдельную копию реестра для чтения
        # до атомарной замены файла, в том числе при ручном изменении JSON.
        path=CONFIG_DIR/'homelan_scenarios.json'
        def stamp():
            try:
                value=path.stat()
                return value.st_ino,value.st_size,value.st_mtime_ns,value.st_ctime_ns
            except FileNotFoundError:return None
        with self.lock:
            current=stamp()
            if current!=self.rows_stamp:
                for _ in range(3):
                    before=stamp()
                    self.rows_cache=self.core.store.config('graphs')['graphs']
                    after=stamp()
                    if before==after:
                        self.rows_stamp=after;break
                else:self.rows_stamp=object()
            return self.rows_cache

    def _admit(self,db,row,entry,event,actor,request,source='auto',debug=False,paused=False,devices=None,activation='manual',
               *, entries=None, internal=False):
        graph=deepcopy(row['draft'] if debug else row['published'])
        if graph is None or not debug and not graph['enabled']: raise HomeError('Сценарий выключен','DISABLED',409)
        if debug:
            account = self.authorize(actor,source)
            if account is not None and not action_allowed(account, 'home_edit_scenarios'):
                raise HomeError('Отладка сценариев запрещена','FORBIDDEN',403)
        else:
            self.authorize_graph(graph,actor,source,row['id'])
        prior=db.execute('SELECT document FROM runs WHERE actor=? AND request=?',(actor,request)).fetchone()
        if prior:
            prior=json.loads(prior['document'])
            if prior['graph_id']!=row['id'] or prior['event']!=event or prior['debug']!=debug:
                raise HomeError('ID запроса уже использован','CONFLICT',409)
            return prior
        config=self.core.store.config()
        graph = validate(graph,config,runtime=not debug)
        now=self.core.clock()
        policy=DEFAULT_POLICY|graph.get('policy',{})
        active_count=db.execute("SELECT count(*) FROM runs WHERE status IN ('running','waiting') AND json_extract(document,'$.debug')=?",(int(debug),)).fetchone()[0]
        if active_count>=(8 if debug else 16):
            raise HomeError('Очередь сценариев занята','BUSY',409)
        if not debug:
            recent=db.execute("""SELECT created FROM runs WHERE graph_id=? AND json_extract(document,'$.debug')=0
                AND json_extract(document,'$.event.switch_id') IS ?
                AND json_extract(document,'$.event.switch_key') IS ?
                ORDER BY created DESC LIMIT 1""",(row['id'],event.get('switch_id'),event.get('switch_key'))).fetchone()
            if recent and now-recent['created']<policy['cooldown']: raise HomeError('Слишком частый запуск','COOLDOWN',429)
            if (source!='manual' or internal) and db.execute("""SELECT count(*) FROM runs WHERE created>?
                AND (json_extract(document,'$.source')!='manual' OR json_extract(document,'$.internal')=1)
                AND json_extract(document,'$.debug')=0""",(now-60,)).fetchone()[0]>=20:
                raise HomeError('Остановлена цепочка частых автозапусков','RATE_LIMIT',429)
        if event.get('depth',0)>MAX_DEPTH: raise HomeError('Превышена глубина цепочки событий','RATE_LIMIT',429)
        run=dict(id=uuid4().hex,graph_id=row['id'],revision=row['revision'],graph=graph,actor=actor,request=request,
                 source=source,status='running',created=now,now=now,deadline=now+policy['timeout'],policy=policy,
                 debug=debug,paused=paused,event=deepcopy(event),variables={},tokens=[],joins={},
                 steps=0,error='',devices=deepcopy(devices or {}),api={},delivery=[])
        run.update(clock_boot=self.core.boot_id,clock_mono=self.timer(),clock_anchor=now,saved_wall=now)
        if internal:
            run['internal'] = True
        trigger_type='trigger.dashboard' if activation=='dashboard' else 'trigger.manual'
        starts=[n for n in graph['nodes'] if NODES[n['type']]['trigger']
                and (n['id'] in entries if entries is not None else n['id']==entry if entry else n['type']==trigger_type)]
        if activation == 'dashboard':
            port = DASHBOARD_PORTS[event.get('gesture', 'single')]
            wired = {edge['from'] for edge in graph['edges'] if edge['kind'] == 'control' and edge['out'] == port}
            starts = [node for node in starts if node['id'] in wired]
            if not starts:
                raise HomeError('Это нажатие не подключено к сценарию')
        if not starts: raise HomeError('Нет подходящей причины запуска')
        for node in starts:
            t=token(node['id']);t['values'][node['id']]={'event':known(event),'value':known(event.get('value'))}
            if node['type'] == 'trigger.call':
                if not (internal or debug):
                    raise HomeError('Эта точка запуска доступна только при вызове сценария')
                arguments = parameters(event.get('arguments', {}), node['params']['arguments'])
                t['values'][node['id']].update({f'arg:{name}': known(value) for name, value in arguments.items()})
                run['function_entry'] = node['id']
            if node['type'] == 'trigger.signal':
                if not (internal or debug):
                    raise HomeError('Эта точка запуска доступна только при получении сигнала')
                payload(event.get('value'), node['params']['value_type'])
            if node['type'] == 'trigger.dashboard_switch':
                key=event.get('switch_key',1)
                state=event.get('value',True)
                if (not (debug or activation=='switch') or type(key) is not int
                        or not 1<=key<=node['params']['count'] or type(state) is not bool):
                    raise HomeError('Некорректная клавиша или состояние выключателя')
                t['values'][node['id']]={'event':known({**event,'switch_key':key,'value':state}),'value':known(state)}
            run['tokens'].append(t)
        db.execute('INSERT INTO runs VALUES(?,?,?,?,?,?,?)',(run['id'],row['id'],actor,request,now,'running',encode(run)))
        self.error=''
        Journal.trace(db,run,'','started',{'revision':row['revision'],'debug':debug})
        return run

    def launch(self,graph_id,actor,request,*,debug=False,paused=False,event=None,entry=None,devices=None,activation='manual',gesture='single'):
        if not isinstance(request,str) or not 1<=len(request)<=128: raise HomeError('Некорректный ID запроса')
        if self.closed.is_set() or self.core.stopping: raise HomeError('HomeLAN останавливается','STOPPING',503)
        if activation not in {'manual','dashboard'}:raise HomeError('Неизвестная причина запуска')
        row=find(self.rows(),graph_id)
        default_event={'name':'dashboard','source':'home'} if activation=='dashboard' else {'name':'manual'}
        if activation == 'dashboard':
            if not isinstance(gesture, str) or gesture not in DASHBOARD_PORTS:
                raise HomeError('Неизвестное нажатие кнопки сценария')
            event = default_event
            if gesture != 'single':
                event['gesture'] = gesture
        with self.lock,self.journal.transaction() as db:
            run=self._admit(db,row,entry,event or default_event,actor,request,'manual',debug,paused,devices,activation)
        self.signal.set()
        return self.public(run)

    @staticmethod
    def public(run):
        return {key:deepcopy(run[key]) for key in ('id','graph_id','revision','status','created','now','debug','paused','steps','error','variables')}

    def dashboard_switch_cards(self, rows, rooms):
        cards={row['id']: dashboard_switches(row['published'],rooms)
               for row in rows if row['published'] and row['published']['enabled']}
        if any(cards.values()):
            with self.journal.transaction() as db:
                for graph_id, switches in cards.items():
                    for switch in switches:
                        if switch['mode'] != 'toggle':
                            continue
                        node={'id':switch['id'],'type':'trigger.dashboard_switch'}
                        state=self._node_state(db,{'graph_id':graph_id,'debug':False},node)
                        for key in switch['keys']:
                            key['value']=state.get(str(key['number']),False)
        return cards

    def launch_dashboard_switch(self, graph_id, node_id, key, actor, request):
        if not isinstance(request,str) or not 1<=len(request)<=128 or type(key) is not int:
            raise HomeError('Некорректный запрос выключателя')
        if self.closed.is_set() or self.core.stopping:
            raise HomeError('HomeLAN останавливается','STOPPING',503)
        with self.lock,self.journal.transaction() as db:
            row=find(self.rows(),graph_id)
            graph=row['published']
            if not graph or not graph['enabled']:
                raise HomeError('Сценарий выключен','DISABLED',409)
            account=self.authorize_graph(graph,actor,'manual',graph_id)
            card=find(dashboard_switches(graph,self.core.store.config('rooms')['rooms']),node_id)
            if card['room_id'] != DASHBOARD_SCENARIOS and not home_room_allowed(account, card['room_id']):
                raise HomeError('Выключатель не найден','NOT_FOUND',404)
            if not any(item['number']==key and item['wired'] for item in card['keys']):
                raise HomeError('Клавиша не подключена к сценарию')
            node={'id':node_id,'type':'trigger.dashboard_switch'}
            record=db.execute('SELECT document FROM runs WHERE actor=? AND request=?',(actor,request)).fetchone()
            state=self._node_state(db,{'graph_id':graph_id,'debug':False},node) if card['mode']=='toggle' else {}
            value=not state.get(str(key),False)
            if record:
                value=json.loads(record['document'])['event'].get('value')
            event=dict(name='dashboard.switch',source='home',switch_id=node_id,switch_key=key,value=value)
            run=self._admit(db,row,node_id,event,actor,request,'manual',activation='switch')
            if not record and card['mode']=='toggle':
                self._node_state(db,run,node,{**state,str(key):value})
        self.signal.set()
        current = state.get(str(key),False) if record and card['mode']=='toggle' else value
        return self.public(run), current

    def emit(self,event,identity=None):
        if self.closed.is_set() or self.core.stopping or not any(r['published'] and r['published']['enabled'] for r in self.rows()): return
        check_json(event)
        event=deepcopy(event);event.setdefault('depth',0);event.setdefault('root',uuid4().hex)
        identity=identity or uuid4().hex
        with self.lock,self.journal.transaction() as db:
            self._enqueue_event(db,event,identity)
        self.signal.set()

    def _enqueue_event(self, db, event, identity):
        old = db.execute('SELECT document FROM events WHERE id=?', (identity,)).fetchone()
        if old:
            before = json.loads(old['document'])
            ignored = {'root', 'occurred_at'} if event.get('kind') == 'signal' else {'root'}
            if {k:v for k,v in before.items() if k not in ignored} != {k:v for k,v in event.items() if k not in ignored}:
                raise HomeError('ID события уже использован','CONFLICT',409)
            return
        if db.execute('SELECT count(*) FROM events WHERE processed=0').fetchone()[0] >= 256:
            self.error = 'Очередь событий переполнена'
            raise HomeError(self.error,'BUSY',429)
        now = self.core.clock()
        if event.get('kind') == 'signal' and db.execute("""SELECT count(*) FROM events
                WHERE created>? AND json_extract(document,'$.kind')='signal'""", (now-60,)).fetchone()[0] >= SIGNALS_PER_MINUTE:
            raise HomeError('Слишком много межсценарных сигналов', 'RATE_LIMIT', 429)
        db.execute('INSERT INTO events(id,created,document) VALUES(?,?,?)', (identity, now, encode(event)))
        db.execute('DELETE FROM events WHERE processed=1 AND rowid < (SELECT max(rowid)-10000 FROM events)')

    def observe(self,device_id,state,previous,availability,command_id=None):
        rows=self.rows()
        if not any(r['published'] and r['published']['enabled'] for r in rows): return
        event=dict(kind='device',name='device:'+device_id,device_id=device_id,state=state,previous=previous,availability=availability)
        if any(n['type']=='trigger.availability' and n['params']['device_id']==device_id for r in rows if r['published'] and r['published']['enabled'] for n in r['published']['nodes']):
            with self.journal.transaction() as db:
                key='watch:'+device_id
                old=db.execute('SELECT document FROM schedule WHERE key=?',(key,)).fetchone()
                event['previous_availability']=json.loads(old['document']) if old else None
                db.execute('INSERT INTO schedule VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET document=excluded.document',(key,1e30,encode(availability)))
        ledger=self.core.store.runtime('commands')['commands']
        origin=ledger.get(command_id) if command_id else None
        if origin is None:
            origin=next((c for c in reversed(list(ledger.values())) if c['device_id']==device_id and c['request_id'].startswith('graph:')
                         and c['capability_id'] in state and same_value(c['value'],state[c['capability_id']])
                         and self.core.clock()-c['created_at']<30),None)
        if origin and origin['request_id'].startswith('graph:'):
            parent=self.journal.get(origin['request_id'].split(':')[1])
            if parent:event.update(root=parent['event'].get('root',parent['id']),depth=parent['event'].get('depth',0)+1)
        self.emit(event)

    def observe_api(self,source,value,previous):
        self.emit(dict(kind='api',name='api:'+source,source_id=source,value=value,previous=previous))

    def variable_event(self,db,run,t,name,value_type,previous,value):
        if db.execute('SELECT count(*) FROM events WHERE processed=0').fetchone()[0]>=256:
            raise HomeError('Очередь событий переполнена','BUSY',429)
        event=dict(kind='variable',name=name,value_type=value_type,previous=previous,value=value,
                   depth=run['event'].get('depth',0)+1,root=run['event'].get('root',run['id']))
        check_json(event)
        identity='variable:'+run['id']+':'+t['id']+':'+name
        db.execute('INSERT OR IGNORE INTO events(id,created,document) VALUES(?,?,?)',
                   (identity,self.core.clock(),encode(event)))
        self.signal.set()

    def _events(self,db,rows):
        for item in db.execute('SELECT rowid,* FROM events WHERE processed=0 ORDER BY rowid LIMIT 32').fetchall():
            event=json.loads(item['document'])
            db.execute('UPDATE events SET processed=1 WHERE id=?',(item['id'],))
            if event.get('kind') == 'signal':
                deliver_signal(self, db, rows, event, item['created'])
                continue
            if self.core.clock()-item['created']>5 and event.get('kind')!='variable': continue
            for row in rows:
                graph=row['published']
                if not graph or not graph['enabled']: continue
                for node in graph['nodes']:
                    kind,p=node['type'],node['params'];match=False;data=deepcopy(event)
                    if kind=='trigger.device' and event.get('kind')=='device' and p['device_id']==event['device_id']:
                        cap=p['capability_id'];state=event['state'];old=event['previous']
                        if cap in state and event['availability']=='online':
                            data['value']=state[cap]
                            if p['mode']=='event':match=True
                            elif cap in old:
                                changed=not same_value(old[cap],state[cap])
                                match=changed and (p['mode']=='change' or same_value(state[cap],p['value']))
                    elif kind=='trigger.availability' and event.get('kind')=='device' and p['device_id']==event['device_id']:
                        status=event['availability']
                        match=event.get('previous_availability') is not None and event['previous_availability']!=status
                        data['value']=status
                    elif kind in {'trigger.external','trigger.timer'}:
                        match=event.get('kind')==kind.split('.')[1] and p['name']==event.get('name')
                        if kind=='trigger.timer':match=match and event.get('graph_id')==row['id']
                    elif kind=='trigger.api':match=event.get('kind')=='api' and event.get('source_id')==p['source_id'] and not same_value(event.get('value'),event.get('previous'))
                    elif kind=='trigger.variable':
                        variable=next(var for var in graph['variables'] if var['name']==p['name'])
                        match=(event.get('kind')=='variable' and event.get('name')==p['name']
                               and event.get('value_type')==variable['type']
                               and not same_value(event.get('value'),event.get('previous')))
                    elif kind=='trigger.camera':match=event.get('kind')=='camera' and event.get('camera_id')==p['camera_id'] and event.get('target_graph')==row['id'] and event.get('target_node')==node['id']
                    if match:
                        request=sha256((item['id']+row['id']+node['id']).encode()).hexdigest()
                        try:self._admit(db,row,node['id'],data,'home_automation',request)
                        except HomeError as error:
                            if error.code!='COOLDOWN':self.error=str(error)

    def _timers(self,db,rows):
        now=self.core.clock()
        for row in rows:
            if not row['published'] or not row['published']['enabled']:continue
            for node in row['published']['nodes']:
                kind,p=node['type'],node['params']
                if kind not in {'trigger.interval','trigger.daily'}:continue
                key='schedule:'+row['id']+':'+node['id']
                prior=db.execute('SELECT * FROM schedule WHERE key=?',(key,)).fetchone()
                fingerprint=sha256(encode(p).encode()).hexdigest()
                previous=json.loads(prior['document']) if prior else {}
                if prior and previous.get('fingerprint')==fingerprint:
                    lateness=(self.timer()-previous['mono_due'] if kind=='trigger.interval' and previous.get('boot')==self.core.boot_id else now-prior['due'])
                    if lateness<0:continue
                    limit=p['seconds'] if kind=='trigger.interval' else 60
                    if lateness<limit:
                        try:self._admit(db,row,node['id'],{'name':kind,'scheduled_at':prior['due']},'home_automation',key+':'+str(prior['due']))
                        except HomeError as error:
                            if error.code!='COOLDOWN':self.error=str(error)
                if kind=='trigger.interval':due=now+p['seconds']
                else:
                    hour,minute=map(int,p['time'].split(':'))
                    target=datetime.fromtimestamp(now).replace(hour=hour,minute=minute,second=0,microsecond=0)
                    if target.timestamp()<=now:target+=timedelta(days=1)
                    due=target.timestamp()
                db.execute('INSERT INTO schedule VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET due=excluded.due,document=excluded.document',
                           (key,due,encode({'fingerprint':fingerprint,'boot':self.core.boot_id,'mono_due':self.timer()+p.get('seconds',0)})))
        for item in db.execute("SELECT * FROM schedule WHERE key LIKE 'timer:%'").fetchall():
            event=json.loads(item['document'])
            not_due=self.timer()<event['mono_due'] if event.get('boot')==self.core.boot_id else now<item['due']
            if not_due:continue
            event={key:value for key,value in event.items() if key not in {'boot','mono_due'}}
            identity='timer:'+uuid4().hex
            db.execute('INSERT INTO events(id,created,document) VALUES(?,?,?)',(identity,now,encode(event)))
            db.execute('DELETE FROM schedule WHERE key=?',(item['key'],))

    def _advance(self,db,run,t,node,port='next',outputs=None):
        t['values'][node['id']]=outputs or {}
        result=(outputs or {}).get('result',{}).get('value')
        if isinstance(result,str) and result in {'reported','accepted','dispatched'}:run['delivery'].append(result)
        ports = (port,) if isinstance(port, str) else port
        edges=[e for e in run['graph']['edges'] if e['from']==node['id'] and e['out'] in ports and e['kind']=='control']
        taken = port if isinstance(port, str) else list(dict.fromkeys(edge['out'] for edge in edges))
        Journal.trace(db,run,node['id'],'completed',{'output':taken,'values':outputs or {}})
        run['tokens'].remove(t)
        if len(edges)>1:
            t['forks'].append(dict(id=uuid4().hex,total=len(edges),branch=0,source=node['id'],ports=list(ports)))
        for index,edge in enumerate(edges):
            child=token(edge['to'],t,edge['in'])
            if len(edges)>1:child['forks'][-1]['branch']=index
            run['tokens'].append(child)
        if len(run['tokens'])>128: raise HomeError('Превышен предел активных веток')

    def _failure(self,db,run,t,node,message,port='error',outputs=None):
        Journal.trace(db,run,node['id'],port,{'message':message})
        if any(e['from']==node['id'] and e['out']==port and e['kind']=='control' for e in run['graph']['edges']):
            self._advance(db,run,t,node,port,outputs or {'result':known(message)});return
        run.update(status='unknown' if port=='unknown' else 'failed',error=message,tokens=[])

    def _node_state(self,db,run,node,value=None):
        key=encode([run['graph_id'],node['id'],node['type']])
        if run['debug']:
            states=run.setdefault('node_state',{})
            if value is not None:states[key]=deepcopy(value)
            return deepcopy(states.get(key,{}))
        if value is not None:
            db.execute('INSERT INTO node_state(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                       (key,encode(value)))
            return value
        row=db.execute('SELECT value FROM node_state WHERE key=?',(key,)).fetchone()
        return json.loads(row['value']) if row else {}

    def _node_deadline(self,run,seconds):
        return dict(due=run['now']+seconds,boot=None if run['debug'] else self.core.boot_id,
                    mono_due=self.timer()+seconds)

    def _node_pending(self,run,state):
        if not state:return False
        if not run['debug'] and state.get('boot')==self.core.boot_id:
            return self.timer()<state['mono_due']
        return run['now']<state['due']

    def _command_outcome(self,db,run,t,node,value=None,suffix=''):
        if 'intent' not in t:
            self.commands.reserve(db,run,t,node,value,suffix)
            return None
        intent=db.execute('SELECT * FROM intents WHERE id=?',(t['intent'],)).fetchone()
        item=json.loads(intent['document'])
        if intent['status']=='done':
            return 'next',item.get('result','confirmed')
        if intent['status'] in {'failed','timeout','cancelled','unknown'}:
            port='unknown' if intent['status']=='unknown' else 'timeout' if intent['status']=='timeout' else 'error'
            return port,item.get('error','Команда не выполнена')
        if run['now']>=t['due']:
            if intent['status']=='prepared':
                db.execute("UPDATE intents SET status='cancelled' WHERE id=?",(t['intent'],))
                return 'error','Устройство недоступно; команду не отправили'
            db.execute("UPDATE intents SET status='unknown' WHERE id=?",(t['intent'],))
            return 'unknown','Истекло ожидание отправки; результат неизвестен'
        return None

    def _group_command(self,db,run,t,node,value,values):
        p=node['params']
        if 'group' not in t:
            devices=group_devices(self.core.store.config(),p)
            for device in devices:
                validate_value(find(device['capabilities'],p['capability_id']),value)
                if run['debug'] and values.device(device['id']) is None:
                    raise HomeError('Для устройства нет тестовых показаний')
            t['group']=dict(devices=[device['id'] for device in devices],index=0,value=value,results=[])
        group=t['group']
        identity=group['devices'][group['index']]
        if run['debug']:
            device=values.device(identity)
            device['state'][p['capability_id']]=deepcopy(group['value'])
            device.setdefault('state_fresh',{})[p['capability_id']]=True
            outcome=('next','simulated')
        else:
            command=dict(type='device.command',params=dict(device_id=identity,capability_id=p['capability_id'],timeout=p['timeout']))
            outcome=self._command_outcome(db,run,t,command,group['value'],':group:'+str(group['index']))
        if outcome is None:return
        port,result=outcome
        group['results'].append(dict(device_id=identity,status=result if port=='next' else port))
        Journal.trace(db,run,node['id'],'simulated' if run['debug'] else 'message',
                      dict(device_id=identity,result=result))
        if port!='next':
            self._failure(db,run,t,node,result,port,{'result':known(group['results'])})
            return
        if result in {'reported','accepted','dispatched'}:run['delivery'].append(result)
        group['index']+=1
        t.pop('intent',None);t.pop('due',None)
        if group['index']==len(group['devices']):
            self._advance(db,run,t,node,outputs={'result':known(group['results'])})

    def _call_scenario(self,db,run,t,node,raw):
        p=node['params']
        if 'child_run' not in t:
            try:
                row,entry=scenario_entry(self.core.store.config(),p)
                if not row['published']['enabled']:
                    raise HomeError('Вызываемый сценарий выключен', 'DISABLED', 409)
                if 'interface' in p and p['interface'] != call_interface(entry):
                    raise HomeError('Параметры вызываемого сценария изменились; опубликуйте вызывающий сценарий заново')
                self.authorize_graph(row['published'],run['actor'],run['source'],row['id'])
            except HomeError as error:
                self._call_unavailable(db, run, t, node, str(error))
                return
            path=run.get('call_path',[run['graph_id']])
            if row['id'] in path:raise HomeError('Обнаружен циклический вызов сценариев')
            is_function = entry['type'] == 'trigger.call'
            value = None if is_function else raw('value')
            event = dict(name='scenario',value=value,depth=run['event'].get('depth',0)+1,
                         root=run['event'].get('root',run['id']),gesture=p['gesture'])
            if event['depth'] > MAX_DEPTH:
                raise HomeError('Превышена глубина вызовов сценариев', 'RATE_LIMIT', 429)
            if is_function:
                declarations = entry['params']['arguments']
                try:
                    arguments = {name: raw(f'arg:{name}') for name in contract(declarations)}
                except HomeError as error:
                    raise HomeError(f'Не удалось получить параметры вызова: {error}') from error
                event.update(arguments=parameters(arguments, declarations), kind='call',
                             id=sha256(f"call:{run['id']}:{t['id']}".encode()).hexdigest(),
                             occurred_at=self.core.clock(), sender=run['graph_id'],
                             sender_node=node['id'], sender_run=run['id'])
            if run['debug']:
                Journal.trace(db,run,node['id'],'simulated',{'scenario_id':row['id'],'entry_id':entry['id'],'wait':p['wait']})
                port = ('next', 'completed') if p['wait'] == 'completed' else 'next'
                self._advance(db,run,t,node,port,outputs={'run_id':known(''),'result':known('simulated')})
                return
            try:
                child=self._admit(db,row,entry['id'],event,run['actor'],'call:'+run['id']+':'+t['id'],
                                  run['source'],activation='dashboard' if entry['type']=='trigger.dashboard' else 'manual',
                                  internal=True)
            except HomeError as error:
                if error.code not in {'DISABLED','NOT_FOUND','FORBIDDEN','INVALID_GRAPH','COOLDOWN','BUSY'}:
                    raise
                self._call_unavailable(db, run, t, node, str(error))
                return
            child['call_path']=[*path,row['id']]
            if p['wait']=='completed':child['parent_run']=run['id']
            Journal.write_run(db,child)
            Journal.trace(db,run,node['id'],'message',{'child_run':child['id'],'scenario_id':row['id'],'entry_id':entry['id']})
            if is_function:
                Journal.trace(db, child, entry['id'], 'message', {'event_id': event['id'],
                              'sender': event['sender'], 'sender_node': event['sender_node'], 'sender_run': event['sender_run']})
            t['child_run']=child['id'];t['due']=run['now']+p['timeout']
            if p['wait']=='started':
                self._advance(db,run,t,node,outputs={'run_id':known(child['id']),'result':known('started')})
            return
        record=db.execute('SELECT document FROM runs WHERE id=?',(t['child_run'],)).fetchone()
        if not record:raise HomeError('Запуск дочернего сценария не найден')
        child=json.loads(record['document'])
        if child['status'] not in ACTIVE:
            if child.get('function_entry') and child['now'] > t['due']:
                self._failure(db,run,t,node,'Истекло ожидание дочернего сценария','timeout')
            elif child['status'] in {'succeeded','reported','dispatched'}:
                run['delivery'].extend(child['delivery'])
                outputs = {'run_id':known(child['id']),'result':known(child['status'])}
                outputs.update({f'ret:{name}': known(value) for name, value in child.get('return_values', {}).items()})
                self._advance(db,run,t,node,('next','completed'),outputs)
            else:
                port = 'unknown' if child['status']=='unknown' and not child.get('function_entry') else 'error'
                self._failure(db,run,t,node,child['error'] or 'Дочерний сценарий остановлен',
                              port)
        elif run['now']>=t['due']:
            child.update(status='cancelled',tokens=[],error='Истекло ожидание родительского сценария')
            Journal.write_run(db,child)
            self._failure(db,run,t,node,'Истекло ожидание дочернего сценария','timeout')

    def _call_unavailable(self, db, run, t, node, message):
        wired = any(edge['from'] == node['id'] and edge['out'] == 'unavailable'
                    for edge in run['graph']['edges'])
        self._failure(db, run, t, node, message, 'unavailable' if wired else 'error')

    def _step(self,db,run,t):
        node=next(n for n in run['graph']['nodes'] if n['id']==t['node'])
        kind,p=node['type'],node['params']
        if not t.get('started'):
            t['started']=True;run['steps']+=1
            Journal.trace(db,run,node['id'],'started')
        if run['steps']>run['policy']['max_steps']: raise HomeError('Превышен предел шагов')
        values=Values(self,db,run,t)
        get=lambda key,default=None:values.input(node,key,p.get(key,default))
        def raw(key,default=None):
            item=get(key,default)
            if not valid(item): raise HomeError(item.get('reason','Данных нет'),'UNKNOWN',409)
            return item['value']
        if NODES[kind]['trigger']:
            gesture = run['event'].get('gesture') if kind == 'trigger.dashboard' else None
            port = DASHBOARD_PORTS.get(gesture, 'next') if isinstance(gesture, str) else 'next'
            outputs=t['values'][node['id']]
            if kind=='trigger.dashboard_switch':
                event=outputs['event']['value']
                port=dashboard_key_port(p['mode'],event['switch_key'],event['value'])
            if kind=='trigger.dashboard':
                outputs={**outputs,'event':known({**run['event'],'gesture':run['event'].get('gesture','single')})}
            if kind=='trigger.variable':
                outputs={**outputs,'value':known(run['event'].get('value')),
                         'previous':known(run['event']['previous']) if 'previous' in run['event'] else unknown()}
            self._advance(db,run,t,node,port,outputs=outputs);return
        if kind=='random.number':
            value=self.random.randint(p['min'],p['max']) if p['mode']=='integer' else self.random.uniform(p['min'],p['max'])
            self._advance(db,run,t,node,outputs={'value':known(value)});return
        if kind=='random.chance':
            value=self.random.random()<p['percent']/100
            self._advance(db,run,t,node,'true' if value else 'false',{'value':known(value)});return
        if kind=='random.choice':
            index=self.random.randint(1,p['count'])
            self._advance(db,run,t,node,'choice'+str(index),{'value':known(index)});return
        if kind=='event.filter':
            event=raw('event')
            result=filter_event(event,p['rules'],p['mode'])
            if result is None:
                self._failure(db,run,t,node,'В событии нет нужных полей','unknown');return
            self._advance(db,run,t,node,'true' if result else 'false',{'event':known(event),'value':known(result)});return
        if kind=='flow.throttle':
            value=get('value')
            if not valid(value):raise HomeError('Для ограничителя нет данных','UNKNOWN',409)
            state=self._node_state(db,run,node)
            if self._node_pending(run,state):
                self._advance(db,run,t,node,'suppressed',{'value':value});return
            self._node_state(db,run,node,self._node_deadline(run,p['seconds']))
            self._advance(db,run,t,node,outputs={'value':value});return
        if kind=='flow.sequence':
            value=raw('value')
            if not value_matches(p['value_type'],value):raise HomeError('Неверный тип события последовательности')
            signature=encode(p)
            state=self._node_state(db,run,node)
            index=state.get('index',0) if state.get('signature')==signature and self._node_pending(run,state) else 0
            observed=p['steps'][:index]+[value]
            matched=next((size for size in range(min(len(p['steps']),len(observed)),0,-1)
                          if all(same_value(left,right) for left,right in zip(observed[-size:],p['steps'][:size]))),0)
            if matched==len(p['steps']):
                self._node_state(db,run,node,{})
                self._advance(db,run,t,node,'matched',{'value':known(matched)});return
            if matched:
                deadline=state if matched==index+1 else self._node_deadline(run,p['seconds'])
                if not index:deadline=self._node_deadline(run,p['seconds'])
                self._node_state(db,run,node,{**deadline,'index':matched,'signature':signature})
            else:self._node_state(db,run,node,{})
            self._advance(db,run,t,node,'pending' if matched else 'reset',{'value':known(matched)});return
        if kind=='data.delta':
            value=raw('value')
            if not value_matches('number',value):raise HomeError('Изменение значения требует числа')
            state=self._node_state(db,run,node)
            if 'value' not in state:
                outputs={'value':known(value),'previous':unknown(),'delta':unknown(),'absolute':unknown(),'changed':unknown()}
                port='initial'
            else:
                delta=value-state['value']
                if not value_matches('number',delta):raise HomeError('Разница вне допустимого диапазона')
                changed=delta!=0 and abs(delta)>=p['threshold']
                outputs={'value':known(value),'previous':known(state['value']),'delta':known(delta),
                         'absolute':known(abs(delta)),'changed':known(changed)}
                port='next' if changed else 'unchanged'
            self._node_state(db,run,node,{'value':value})
            self._advance(db,run,t,node,port,outputs);return
        if kind=='flow.stop':self._advance(db,run,t,node,'stop');return
        if kind == 'flow.repeater':
            self._advance(db,run,t,node,REPEATER_OUTPUTS)
            return
        if kind=='flow.branch':
            value=get('condition')
            if valid(value) and type(value['value']) is not bool:raise HomeError('Развилка требует ВКЛ/ВЫКЛ')
            port=('true' if value['value'] else 'false') if valid(value) else 'unknown'
            if port=='unknown' and not any(e['from']==node['id'] and e['out']==port for e in run['graph']['edges']):
                self._failure(db,run,t,node,'Для развилки нет данных','unknown');return
            self._advance(db,run,t,node,port);return
        if kind=='flow.switch':
            value=raw('value')
            if not value_matches(p['value_type'],value):
                raise HomeError('Значение не соответствует типу выбора ветки')
            port=next((case['id'] for case in p['cases'] if same_value(value,case['value'])),'default')
            self._advance(db,run,t,node,port);return
        if kind=='flow.hysteresis':
            value=raw('value')
            if not value_matches('number',value):raise HomeError('Гистерезис требует числа')
            prior=self._node_state(db,run,node).get('value',p['initial']=='on')
            state=True if value<=p['low'] else False if value>=p['high'] else prior
            self._node_state(db,run,node,{'value':state})
            port=('true' if state else 'false') if state!=prior else 'unchanged'
            self._advance(db,run,t,node,port,{'value':known(state)});return
        if kind=='flow.debounce':
            if 'due' not in t:
                t['debounce_value']=get('value')
                if not valid(t['debounce_value']):
                    raise HomeError('Для антидребезга нет данных','UNKNOWN',409)
                self._node_state(db,run,node,{'token':t['id']})
                t['due']=run['now']+p['seconds']
            if self._node_state(db,run,node).get('token')!=t['id']:
                self._advance(db,run,t,node,'suppressed');return
            if run['now']>=t['due']:
                self._advance(db,run,t,node,outputs={'value':t['debounce_value']})
            return
        if kind=='flow.delay':
            if 'due' not in t:
                seconds=raw('seconds')
                if not value_matches('number',seconds) or not 0<=seconds<=86400:raise HomeError('Недопустимая задержка')
                t['due']=run['now']+seconds
            if run['now']>=t['due']:self._advance(db,run,t,node)
            return
        if kind=='flow.wait':
            value=get('condition')
            t.setdefault('due',run['now']+p['timeout'])
            if not valid(value) and any(e['from']==node['id'] and e['out']=='unknown' for e in run['graph']['edges']):
                self._failure(db,run,t,node,'Нет свежих данных для ожидания','unknown');return
            if valid(value) and type(value['value']) is not bool:raise HomeError('Ожидание требует ВКЛ/ВЫКЛ')
            if valid(value) and value['value']:
                t.setdefault('held_since',run['now'])
                if run['now']-t['held_since']>=p['hold']:self._advance(db,run,t,node);return
            else:t.pop('held_since',None)
            if run['now']>=t['due']:self._failure(db,run,t,node,'Истекло ожидание условия','timeout')
            return
        if kind=='flow.event':
            if run['debug']:
                for index,data in enumerate(run.get('test_events',[])):
                    if data.get('name')==p['name']:
                        run['test_events'].pop(index)
                        self._advance(db,run,t,node,outputs={'event':known(data),'value':known(data.get('value'))});return
            if 'cursor' not in t:
                t['cursor']=db.execute('SELECT coalesce(max(rowid),0) FROM events').fetchone()[0]
                t['due']=run['now']+p['timeout']
            source=[] if run['debug'] else db.execute('SELECT rowid,document FROM events WHERE rowid>? ORDER BY rowid LIMIT 256',(t['cursor'],))
            for event in source:
                t['cursor']=event['rowid'];data=json.loads(event['document'])
                if data.get('name')==p['name']:
                    self._advance(db,run,t,node,outputs={'event':known(data),'value':known(data.get('value'))});return
            if run['now']>=t['due']:self._failure(db,run,t,node,'Истекло ожидание события','timeout')
            return
        if kind in {'variable.set','variable.counter'}:
            if kind=='variable.counter':
                amount=raw('amount')
                if not value_matches('number',amount):raise HomeError('Счётчик требует числа')
                value=values.variable(p['name'])+amount
            else:value=raw('value')
            values.variable(p['name'],value,True)
            self._advance(db,run,t,node,outputs={'value':known(value)});return
        if kind=='flow.repeat':
            if t['port']=='continue' and node['id'] not in t['loops']:raise HomeError('Цикл ещё не начат')
            count=t['loops'].get(node['id'],0)+1 if t['port']=='continue' else 0
            t['loops'][node['id']]=count
            self._advance(db,run,t,node,'body' if count<p['count'] else 'done');return
        if kind=='flow.join':
            if not t['forks']:
                incoming = [edge for edge in run['graph']['edges'] if edge['kind'] == 'control' and edge['to'] == node['id']]
                if len(incoming) == 1:
                    self._advance(db,run,t,node)
                    return
                raise HomeError('Объединение требует разветвления')
            frame=t['forks'][-1];key=frame['id']+':'+node['id']
            waiting=run['joins'].setdefault(key,{})
            waiting[str(frame['branch'])]=deepcopy(t['values'])
            run['tokens'].remove(t)
            if p['mode']=='all':
                total = frame['total']
                if 'source' in frame:
                    upstream = {node['id']}
                    while True:
                        parents = {edge['from'] for edge in run['graph']['edges'] if edge['kind'] == 'control'
                                   and edge['in'] != 'continue' and edge['to'] in upstream} - upstream
                        if not parents:
                            break
                        upstream.update(parents)
                    total = sum(edge['to'] in upstream for edge in run['graph']['edges']
                                if edge['kind'] == 'control' and edge['from'] == frame['source']
                                and edge['out'] in frame['ports'])
                if len(waiting) < total:
                    return
            merged={}
            for branch in waiting.values():
                for identity,outputs in branch.items():
                    if identity in merged and merged[identity]!=outputs:raise HomeError('Ветки вернули разные значения одного узла')
                    merged[identity]=outputs
            run['tokens'].append(t);t['values']=merged;t['forks'].pop()
            run['joins'].pop(key)
            if p['mode'] != 'all':
                run['tokens']=[other for other in run['tokens'] if other is t or not any(f['id']==frame['id'] for f in other['forks'])]
            self._advance(db,run,t,node);return
        if kind in {'timer.set','timer.cancel'}:
            key='timer:'+run['graph_id']+':'+p['name']
            if run['debug']:
                Journal.trace(db,run,node['id'],'simulated',{'timer':p['name']})
                timers=run.setdefault('timers',{})
                if kind=='timer.cancel':timers.pop(p['name'],None)
                else:
                    seconds=raw('seconds')
                    if not value_matches('number',seconds) or not 0<=seconds<=86400:raise HomeError('Недопустимый срок таймера')
                    timers[p['name']]={'due':run['now']+seconds,'value':raw('value')}
            elif kind=='timer.cancel':db.execute('DELETE FROM schedule WHERE key=?',(key,))
            else:
                seconds=raw('seconds')
                if not value_matches('number',seconds) or not 0<=seconds<=86400:raise HomeError('Недопустимый срок таймера')
                data=dict(kind='timer',graph_id=run['graph_id'],name=p['name'],value=raw('value'),
                          depth=run['event'].get('depth',0)+1,root=run['event'].get('root',run['id']),
                          boot=self.core.boot_id,mono_due=self.timer()+seconds)
                db.execute('INSERT INTO schedule VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET due=excluded.due,document=excluded.document',
                           (key,self.core.clock()+seconds,encode(data)))
            self._advance(db,run,t,node);return
        if kind=='scenario.call':
            self._call_scenario(db,run,t,node,raw);return
        if kind == 'scenario.return':
            if run.get('function_entry') != p['entry_id']:
                raise HomeError('Возврат не относится к вызванному входу сценария')
            entry = find(run['graph']['nodes'], p['entry_id'])
            declarations = entry['params']['returns']
            try:
                returned = {name: raw(f'ret:{name}') for name in contract(declarations)}
            except HomeError as error:
                raise HomeError(f'Не удалось получить результат: {error}') from error
            run['return_values'] = parameters(returned, declarations)
            Journal.trace(db, run, node['id'], 'completed', {'return_values': returned})
            run['tokens'].clear()
            run['joins'].clear()
            run.pop('timers', None)
            return
        if kind == 'signal.send':
            value = get('value')
            if not valid(value):
                raise HomeError(value.get('reason', 'Нет данных для сигнала'))
            send_signal(self, db, run, t, node, value['value'])
            self._advance(db, run, t, node)
            return
        if kind=='device.group':
            self._group_command(db,run,t,node,raw('value') if 'group' not in t else t['group']['value'],values);return
        if kind=='device.snapshot':
            step_snapshot(self, db, run, t, node, values)
            return
        if kind=='scenario.set_enabled':
            if p['operation'] == 'toggle' and not run['debug']:
                outcome = self._command_outcome(db, run, t, node)
                if outcome is None:
                    return
                port, result = outcome
                if port != 'next':
                    self._failure(db, run, t, node, result, 'error')
                    return
                changed = result
            elif run['debug']:
                enabled = None if p['operation'] == 'toggle' else p['operation'] == 'enable'
                changed = set_scenarios_enabled(self.core.store.config(),p['scenario_ids'],enabled,
                                                source=run['graph_id'],dry_run=True)
            else:
                enabled = p['operation'] == 'enable'
                changed = []
                def change(config):
                    changed.extend(set_scenarios_enabled(config,p['scenario_ids'],enabled,source=run['graph_id']))
                update_named_config('homelan',change)
                self.signal.set()
            Journal.trace(db,run,node['id'],'simulated' if run['debug'] else 'message',
                          {'text':SCENARIO_ACTIONS[p['operation']],'scenario_ids':changed})
            self._advance(db,run,t,node);return
        if kind in {'device.command','device.toggle','action.wol','action.alerts'}:
            if run['debug']:
                if kind.startswith('action.'):
                    Journal.trace(db,run,node['id'],'simulated',{'operation':kind,'params':p})
                    self._advance(db,run,t,node,outputs={'result':known('simulated')});return
                device,cap=values.device(p['device_id']),p['capability_id']
                if not device:raise HomeError('Для устройства нет тестовых показаний')
                definition=find(device['capabilities'],cap)
                if kind=='device.toggle':
                    if not device.get('state_fresh',{}).get(cap) or type(device['state'].get(cap)) is not bool:raise HomeError('Нет состояния для переключения')
                    value=not device['state'][cap]
                else:value=raw('value')
                validate_value(definition,value)
                device['state'][cap]=deepcopy(value);device.setdefault('state_fresh',{})[cap]=True;device['availability']='online'
                Journal.trace(db,run,node['id'],'simulated',{'device_id':p['device_id'],'capability_id':cap,'value':value})
                self._advance(db,run,t,node,outputs={'result':known('simulated')});return
            value=None
            if 'intent' not in t and kind not in {'device.toggle','action.wol'}:
                value=raw('text') if kind=='action.alerts' else raw('value')
            outcome=self._command_outcome(db,run,t,node,value)
            if outcome:
                port,result=outcome
                if port=='next':self._advance(db,run,t,node,outputs={'result':known(result)})
                else:self._failure(db,run,t,node,result,port)
            return
        if kind=='flow.log':
            Journal.trace(db,run,node['id'],'message',{'text':p['text'],'value':get('value')})
        elif kind!='flow.parallel':raise HomeError('Неизвестный исполнитель узла')
        self._advance(db,run,t,node)

    def tick(self,only=None,force=False):
        if self.closed.is_set():return
        diagnostics=[]
        with self.lock:
            rows=self.rows()
            if not rows and not self.journal.ready:return
            if only is None:self.commands.tick(dispatch=False)
            with self.journal.transaction() as db:
                if only is None:
                    self._timers(db,rows);self._events(db,rows)
                active=db.execute("SELECT id FROM runs WHERE status IN ('running','waiting') ORDER BY created LIMIT 24").fetchall()
                for item in active:
                    current=db.execute("SELECT document FROM runs WHERE id=? AND status IN ('running','waiting')",(item['id'],)).fetchone()
                    if not current:continue
                    run=json.loads(current['document'])
                    if only and run['id']!=only or run['debug'] and run['paused'] and not force:continue
                    if not run['debug']:
                        if run['clock_boot']!=self.core.boot_id:
                            run['clock_anchor']=run['now']+max(0,self.core.clock()-run['saved_wall'])
                            run['clock_mono']=self.timer();run['clock_boot']=self.core.boot_id
                        run['now']=run['clock_anchor']+max(0,self.timer()-run['clock_mono'])
                        run['saved_wall']=self.core.clock()
                    try:
                        if run.get('parent_run'):
                            parent=db.execute('SELECT status FROM runs WHERE id=?',(run['parent_run'],)).fetchone()
                            if not parent or parent['status'] not in ACTIVE:
                                raise HomeError('Родительский сценарий остановлен')
                        if not run['debug']:
                            row=next((r for r in self.rows() if r['id']==run['graph_id']),None)
                            if not row or not row['published'] or not row['published']['enabled']:raise HomeError('Сценарий выключен или удалён')
                            self.authorize_graph(row['published'],run['actor'],run['source'],row['id'])
                        else:
                            account = self.authorize(run['actor'],run['source'])
                            if account is not None and not action_allowed(account, 'home_edit_scenarios'):
                                raise HomeError('Право отладки отозвано','FORBIDDEN',403)
                            for name,timer in list(run.get('timers',{}).items()):
                                if timer['due']>run['now']:continue
                                run['timers'].pop(name)
                                for node in run['graph']['nodes']:
                                    if node['type']=='trigger.timer' and node['params']['name']==name:
                                        child=token(node['id']);child['values'][node['id']]={'event':known({'name':name,'value':timer['value']}),'value':known(timer['value'])}
                                        run['tokens'].append(child)
                        if run['now']>=run['deadline']:raise HomeError('Истекло время выполнения сценария')
                        for t in list(run['tokens'])[:run['policy']['max_parallel']]:
                            if t not in run['tokens']:continue
                            try:self._step(db,run,t)
                            except HomeError as error:
                                node=next(n for n in run['graph']['nodes'] if n['id']==t['node'])
                                self._failure(db,run,t,node,str(error),'unknown' if error.code=='UNKNOWN' else 'error')
                            if run['status'] not in ACTIVE:break
                            if force:break
                        if run['status'] in ACTIVE:
                            if not run['tokens'] and (run['joins'] or run.get('timers')):run['status']='waiting'
                            elif not run['tokens']:
                                if run.get('function_entry') and 'return_values' not in run:
                                    run.update(status='failed',error='Сценарий завершился без возврата результата')
                                else:
                                    run['status']='dispatched' if any(v in {'accepted','dispatched'} for v in run['delivery']) else 'reported' if 'reported' in run['delivery'] else 'succeeded'
                            else:run['status']='running'
                    except Exception as error:
                        if not run['debug'] and not isinstance(error,HomeError):
                            diagnostics.append(('graph:'+run['graph_id'],type(error).__name__))
                        run.update(status='failed',error=str(error) if isinstance(error,HomeError) else 'Ошибка исполнения узла',tokens=[])
                    if not run['debug'] and run['status'] in {'succeeded','reported','dispatched'}:
                        diagnostics.append(('graph:'+run['graph_id'],''))
                    if run['status'] not in ACTIVE:Journal.trace(db,run,'',run['status'],{'message':run['error']})
                    Journal.write_run(db,run)
                old=[r['id'] for r in db.execute("""SELECT r.id FROM runs AS r
                    WHERE r.status NOT IN ('running','waiting')
                    AND NOT EXISTS (SELECT 1 FROM runs AS parent
                        WHERE parent.id=json_extract(r.document,'$.parent_run')
                        AND parent.status IN ('running','waiting'))
                    ORDER BY r.created DESC LIMIT -1 OFFSET 200""")]
                for identity in old:
                    db.execute('DELETE FROM intents WHERE run_id=?',(identity,));db.execute('DELETE FROM trace WHERE run_id=?',(identity,));db.execute('DELETE FROM runs WHERE id=?',(identity,))
            for component,reason in diagnostics:
                if reason:self.diagnostics.changed(component,'error',reason)
                else:self.diagnostics.recovered(component)
            if only is None:self.commands.tick()

    def _camera(self):
        if self.core.clock()<self.next_camera:return
        self.next_camera=self.core.clock()+1
        targets=[(r,n) for r in self.rows() if r['published'] and r['published']['enabled']
                 for n in r['published']['nodes'] if n['type']=='trigger.camera']
        if not targets:return
        from camera_motion import latest_motion
        events=latest_motion()
        for row,node in targets:
            identity=node['params']['camera_id']
            event=events.get(identity)
            if not event or not 0<=self.core.clock()-event['occurred_at']<=5:continue
            with self.journal.transaction() as db:
                key='camera:'+row['id']+':'+node['id']
                prior=db.execute('SELECT document FROM schedule WHERE key=?',(key,)).fetchone()
                seen=dict(version=sha256(encode(row['published']).encode()).hexdigest(),event=event['event_id'])
                db.execute('INSERT INTO schedule VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET document=excluded.document',(key,1e30,encode(seen)))
            old=json.loads(prior['document']) if prior else None
            if old and old['version']==seen['version'] and old['event']!=seen['event']:
                self.emit(dict(kind='camera',name='camera:'+identity,camera_id=identity,target_graph=row['id'],target_node=node['id']),identity=key+':'+event['event_id'])

    def _availability(self):
        if self.timer()<self.next_availability:return
        self.next_availability=self.timer()+1
        targets={n['params']['device_id'] for r in self.rows() if r['published'] and r['published']['enabled']
                 for n in r['published']['nodes'] if n['type']=='trigger.availability'}
        if not targets:return
        for device in self.core.snapshot()['devices']:
            if device['id'] not in targets:continue
            with self.journal.transaction() as db:
                old=db.execute('SELECT document FROM schedule WHERE key=?',('watch:'+device['id'],)).fetchone()
            if not old or json.loads(old['document'])!=device['availability']:
                self.observe(device['id'],{},{},device['availability'])

    def _loop(self):
        while not self.closed.is_set():
            self.signal.wait(.1);self.signal.clear()
            stage='graphs'
            try:
                self.tick()
                stage='camera_events'
                self._camera()
                stage='availability'
                self._availability()
                self.diagnostics.recovered('automation-worker')
                if self.error=='Не удалось обработать графы; проверьте хранилище сценариев':self.error=''
            except Exception as error:
                self.error='Не удалось обработать графы; проверьте хранилище сценариев'
                self.diagnostics.changed('automation-worker','error',f'{stage}:{type(error).__name__}')
