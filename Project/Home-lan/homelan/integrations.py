"""Редактирование настроек и явная инициализация служб. Импорт ничего не запускает."""
from copy import deepcopy
from contextlib import contextmanager

from common_config import CONFIG_DIR, json_file_lock, load_named_config, update_named_config
from config_errors import JsonStructureError, ConfigReadError
from schemas.home import prepare
from .models import HomeError
from .adapters.zigbee import ZigbeeAdapter
from .adapters.lan_http import LANAdapter
from .supervisor import Supervisor
from .updates import Updates
from .bootstrap import prepare_on_start
from .network_backup import NetworkBackup
from .diagnostics import event


def status(core):
    zigbee=core.adapters.get('zigbee')
    settings=core.store.config()['integrations']['zigbee']
    if zigbee and hasattr(zigbee,'health'):
        row=zigbee.health()
        row['restart_required']=zigbee.config!=settings
    else:
        row=dict(id='zigbee',enabled=settings['enabled'],connected=False,state='not_started' if settings['enabled'] else 'disabled',
            coordinator_state='coordinator_disconnected',network_state='zigbee_network_error',
            pairing={'status':'unknown','remaining':0},restart_required=settings['enabled'],error='')
    row['restart_required'] = row.get('restart_required', False) or core.store.config()['installation']['requested']
    lan=core.adapters.get('lan')
    return [row,dict(id='lan',connected=lan is not None,state='registered' if lan is not None else 'not_started',
                    error=getattr(lan,'error',''))]


def public_settings(core):
    data=deepcopy(core.store.config()['integrations']['zigbee'])
    secret=load_named_config('homelan_secrets')['mqtt']
    data.update(username=secret['username'],password_set=bool(secret['password']))
    return data


def save_settings(core, data):
    allowed={'enabled','host','port','base_topic','tls','username','password','clear_password'}
    if not isinstance(data,dict) or not data or data.keys()-allowed:
        raise HomeError('Некорректные настройки MQTT')
    for key in ('username','password'):
        if key in data and (not isinstance(data[key],str) or len(data[key])>1024 or '\x00' in data[key]):
            raise HomeError('Некорректные учётные данные MQTT')
    if 'clear_password' in data and type(data['clear_password']) is not bool:raise HomeError('Некорректный сброс пароля')
    changes={k:v for k,v in data.items() if k not in {'username','password','clear_password'}}
    candidate=core.store.config();candidate['integrations']['zigbee'].update(changes)
    try:prepare(candidate,CONFIG_DIR/'homelan.json')
    except JsonStructureError as error:raise HomeError('Проверьте адрес брокера, порт и MQTT-топик') from error
    # Учётные данные не возвращаются клиенту. Пустой пароль сохраняет прежний, очистка задаётся явно.
    def secrets(doc):
        if 'username' in data:doc['mqtt']['username']=data['username']
        if data.get('clear_password'):doc['mqtt']['password']=''
        elif data.get('password'):doc['mqtt']['password']=data['password']
    update_named_config('homelan_secrets',secrets)
    def apply(doc):doc['integrations']['zigbee'].update(changes)
    update_named_config('homelan',apply)
    return dict(ok=True,restart_required=True)


@contextmanager
def running(core):
    # Используем существующую межпроцессную блокировку владельца в Common.
    with json_file_lock(CONFIG_DIR/'homelan-runtime-owner'):
        adapter=None
        lan=None
        supervisor=None
        updates=None
        network_backup=None
        try:
            try:
                bootstrap_error=prepare_on_start()
                config=core.store.config()['integrations']['zigbee']
                supervisor=Supervisor(core);core.supervisor=supervisor
                updates=Updates(core,supervisor);core.updates=updates
                if bootstrap_error:
                    event('HOME_STARTUP_FAILED',component='zigbee-bootstrap',reason=bootstrap_error)
                    supervisor.maintenance.update(('broker','zigbee'))
                    supervisor.error=bootstrap_error
                    updates.block_commands=True
                supervisor.start()
                core.scenarios.start()
                core.api_sources.start()
                core.queue.start()
                core.history.start()
                core.alerts.start()
                lan=LANAdapter(core)
                core.adapters['lan']=lan
                lan.start()
                if config['enabled'] and not bootstrap_error:
                    credentials=load_named_config('homelan_secrets')['mqtt']
                    adapter=ZigbeeAdapter(core,config,credentials)
                    core.adapters['zigbee']=adapter
                    adapter.start()
                core.automation.start()
                if not bootstrap_error:updates.start()
                if not bootstrap_error:
                    network_backup=NetworkBackup()
                    network_backup.start()
            except (JsonStructureError,ConfigReadError) as error:
                # Восстановление и изоляцию повреждённых файлов выполняет Common. Ошибки ввода-вывода не мешают остановке LAN.
                event('HOME_STARTUP_FAILED',exception=type(error).__name__)
            yield
        finally:
            try:
                for component in (network_backup,updates,core.queue,core.api_sources,core.automation,core.scenarios,core.alerts):
                    if component:
                        try:component.stop()
                        except (JsonStructureError,ConfigReadError):
                            pass  # Повреждённые настройки не должны оставлять другие обработчики запущенными.
            finally:
                try:
                    if supervisor:supervisor.quiesce()
                finally:
                    try:
                        if lan:lan.stop()
                    finally:
                        core.adapters.pop('lan',None)
                        try:
                            if adapter:adapter.stop()
                        finally:
                            core.adapters.pop('zigbee',None)
                            try:
                                if supervisor:supervisor.stop()
                            finally:
                                try:
                                    # Сохраняем остаток истории после последних сообщений адаптеров,
                                    # когда MQTT и LAN уже не могут добавить новые записи.
                                    core.history.stop()
                                finally:
                                    if network_backup:network_backup.tick()
