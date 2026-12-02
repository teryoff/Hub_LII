"""Операции над сценариями и проверка устройств. Схемы и вся запись принадлежат Common."""
from copy import deepcopy
from hashlib import sha256
import json
from uuid import uuid4

from common_config import CONFIG_DIR, update_named_config
from config_errors import JsonStructureError
from schemas.home import prepare
from .models import HomeError, find, validate_value
from .api_source_store import source_value
from schemas.home_scenarios import triggers, leaves


def version(scenario):
    return sha256(json.dumps(scenario,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def device_cap(config,item,*,write=False,event=False):
    device=find(config['devices'],item['device_id'])
    cap=find(device['capabilities'],item['capability_id'])
    if write and (not cap['writable'] or cap['event_only']):raise HomeError('Действие требует управляемую возможность')
    if event and not cap['event_only']:raise HomeError('Триггер события требует кнопку/событие устройства')
    if not write and not event and (not cap['readable'] or cap['event_only']):raise HomeError('Условие требует читаемое состояние')
    if not event:
        # Порог сравнения может не совпадать с доступным шагом записи, например яркость больше 12.
        checked=cap if write else {k:v for k,v in cap.items() if k not in {'min','max','step'}}
        validate_value(checked,item['value'])
    if item.get('operator','eq') not in {'eq','ne'} and cap['type']!='number':raise HomeError('Сравнение больше/меньше доступно только для чисел')
    return cap


def validate_targets(config,scenario,plugins):
    for trigger in triggers(scenario):
        if trigger['type'] in {'state','event'}:device_cap(config,trigger,event=trigger['type']=='event')
        if trigger['type']=='api':source_value(config,trigger)
        if trigger['type']=='camera_motion':
            from camera_motion import camera_sources
            if not any(camera['id']==trigger['camera_id'] for camera in camera_sources()):
                raise HomeError('Выберите доступную камеру CamLAN')
    for condition in leaves(scenario['conditions']):
        if condition.get('type')=='time':continue
        if 'source_id' in condition:source_value(config,condition)
        else:device_cap(config,condition)
    for action in [*scenario['actions'],*scenario.get('else_actions',[])]:
        if action['type']=='command':device_cap(config,action,write=True)
        if action['type']=='toggle':
            cap=device_cap(config,dict(action,value=False),write=True)
            if cap['type']!='boolean' or not cap['readable']:raise HomeError('Переключение доступно только для читаемого ВКЛ/ВЫКЛ')
        if action['type']=='wol':
            from .wake_on_lan import resolve
            resolve(action['wol_target'])
        if action['type']=='alerts':
            from .alerts_config import notification
            notification(action['level'],action['text'])
        if action['type']=='plugin':
            if action['name'] not in plugins:raise HomeError('Расширение сценария не установлено')
            for device_id in action['targets']:find(config['devices'],device_id)
    if max(sum(a.get('seconds',0) for a in branch if a['type']=='delay')
           for branch in (scenario['actions'],scenario.get('else_actions',[])))>=scenario['timeout_seconds']:
        raise HomeError('Лимит выполнения должен быть больше суммы ожиданий')


def save(core,data,scenario_id=None):
    allowed={'name','enabled','allow_manual','trigger','additional_triggers','conditions','conditions_mode',
             'actions','else_actions','cooldown_seconds','timeout_seconds'}
    if not isinstance(data,dict) or not {'name','trigger','actions'}<=data.keys() or data.keys()-allowed:
        raise HomeError('Некорректные поля сценария')
    identity=scenario_id or uuid4().hex
    result={}
    def change(config):
        previous=find(config['scenarios'],identity) if scenario_id else {}
        candidate=dict(deepcopy(previous),**deepcopy(data),id=identity)
        config['scenarios']=[s for s in config['scenarios'] if s['id']!=identity]+[candidate]
        try:normalized=prepare(config,CONFIG_DIR/'homelan.json')
        except JsonStructureError as error:raise HomeError('Проверьте поля, триггер и шаги сценария') from error
        candidate=find(normalized['scenarios'],identity)
        validate_targets(normalized,candidate,core.scenarios.plugins)
        result.update(candidate)
    update_named_config('homelan',change)
    return result


def delete(core,scenario_id):
    def change(config):
        config['scenarios'].remove(find(config['scenarios'],scenario_id))
    update_named_config('homelan',change)
    def forget(runtime):
        runtime['scenario_schedule'].pop(scenario_id,None)
    core.store.update_runtime(forget)
