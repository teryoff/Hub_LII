"""Регистрация выполняется администратором. До записи идентификатора или ключа проверяем устройство."""
from copy import deepcopy
from contextlib import nullcontext
from hashlib import sha256

from common_config import CONFIG_DIR, json_file_lock, load_named_config, update_named_config
from config_errors import JsonStructureError
from schemas.fields import complete
from schemas.home import DEVICE, lan_address, prepare, valid_id
from home_ports import RETIRED_HTTP_PORTS
from .models import HomeError, find, name
from .adapters.lan_http import LANAdapter
from .adapters.lan_protocol import key_valid
from . import windows_buttons

CAP_FIELDS={'id','name','type','readable','writable','event_only','unit','min','max','step','values'}
CAPABILITIES = DEVICE.children['capabilities']


def adapter(core):
    value=core.adapters.get('lan')
    if not isinstance(value,LANAdapter) or value.stopped.is_set():
        raise HomeError('Для подключения LAN перезапустите HomeLAN','UNAVAILABLE',409)
    return value


def descriptor(data, endpoint):
    if (type(data.get('protocol')) is not int or data['protocol'] != 1
            or not isinstance(data.get('device_id'), str) or not valid_id(data['device_id'])):
        raise HomeError('Устройство не поддерживает HomeLAN HTTP v1','LAN_PROTOCOL',502)
    caps=data.get('capabilities')
    if not isinstance(caps,list) or len(caps)>CAPABILITIES.max_items:
        raise HomeError('Некорректные возможности LAN-устройства','LAN_PROTOCOL',502)
    result=[]
    for cap in caps:
        if (not isinstance(cap,dict) or cap.keys()-CAP_FIELDS
                or cap.get('type') not in ('boolean','number','enum','text','event')
                or type(cap.get('event_only',False)) is not bool):
            raise HomeError('Неизвестная возможность LAN-устройства','LAN_PROTOCOL',502)
        item = dict(deepcopy(cap),property=cap.get('id',''))
        if item['type']=='event':
            item['event_only'] = True
        if item.get('event_only') and item.get('writable',False) is not False:
            raise HomeError('Событие LAN-устройства доступно только для чтения','LAN_PROTOCOL',502)
        result.append(item)
    if data.get('model')=='HomeLAN Windows Buttons v2':
        for cap in caps:
            value=cap.get('id','')
            if not isinstance(value,str):raise HomeError('Некорректный ID кнопки','LAN_PROTOCOL',502)
            try:index=int(value[6:]) if value.startswith('press_') else 0
            except (ValueError,TypeError):index=0
            if (not 1<=index<2147483647 or value!='press_'+str(index)
                    or cap['type']!='boolean' or cap.get('readable',True) is not True
                    or cap.get('writable',False) is not False or cap.get('event_only',False)):
                raise HomeError('Windows-панель может объявлять только кнопки нажатия','LAN_PROTOCOL',502)
    identity=data['device_id']
    return dict(id=sha256(('lan\0'+identity).encode()).hexdigest()[:32],source_id=identity,
        name=name(data.get('name',identity)),adapter='lan',connection_type='lan',lan=endpoint,
        capabilities=result,metadata={k:name(data[k]) for k in ('manufacturer','model') if data.get(k)})


def refresh_capabilities(device, description):
    """Сверяем зарегистрированную плату со свежим подписанным ответом describe."""
    item = descriptor(description, device['lan'])
    if item['id'] != device['id'] or item['source_id'] != device['source_id']:
        raise HomeError('По этому адресу ответило другое устройство','LAN_IDENTITY',409)
    if windows_buttons.is_panel(item):
        raise HomeError('Подключение Windows-панели требует регистрации','LAN_PROTOCOL',502)
    try:
        capabilities = complete(item['capabilities'], CAPABILITIES,
                                CONFIG_DIR/'homelan_devices.json')
        metadata = {**device['metadata'], **item['metadata']}
        if capabilities == device['capabilities'] and metadata == device['metadata']:
            return device

        def change(config):
            current = find(config['devices'], device['id'])
            if (not current['enabled'] or current['adapter'] != 'lan'
                    or current['source_id'] != device['source_id'] or current['lan'] != device['lan']
                    or windows_buttons.is_panel(current)):
                raise HomeError('Подключение устройства изменилось','LAN_REVOKED',409)
            current['capabilities'] = capabilities
            current['metadata'].update(item['metadata'])

        config = update_named_config('homelan', change)
    except JsonStructureError as error:
        raise HomeError('Некорректное описание возможностей устройства','LAN_PROTOCOL',502) from error
    return find(config['devices'], device['id'])


def register(core, data, replace_id=None):
    allowed={'host','port','key','expected_id'}
    if not isinstance(data,dict) or not {'host','port','key'}<=data.keys() or data.keys()-allowed:
        raise HomeError('Укажите IP, порт и ключ устройства')
    if not isinstance(data['host'],str) or not lan_address(data['host']) or type(data['port']) is not int or not 1<=data['port']<=65535:
        raise HomeError('Нужен локальный IPv4-адрес и порт от 1 до 65535')
    if data['port'] in RETIRED_HTTP_PORTS:
        raise HomeError('Прежний порт устройства больше не используется. Обновите прошивку/панель и укажите порт 667.')
    data=deepcopy(data)
    if replace_id and data['key']=='':
        data['key']=load_named_config('homelan_secrets')['device_tokens'].get(replace_id,'')
    if not key_valid(data['key']):raise HomeError('Ключ устройства должен содержать 64 шестнадцатеричных символа')
    if 'expected_id' in data and (not isinstance(data['expected_id'],str) or not valid_id(data['expected_id'])):
        raise HomeError('Некорректный ID устройства')
    lan=adapter(core)
    endpoint={k:data[k] for k in ('host','port')}
    with lan.registration_lock, lan.connection_lock(endpoint), json_file_lock(CONFIG_DIR/'homelan-lan-registration'):
        config=core.store.config()
        previous=find(config['devices'],replace_id) if replace_id else None
        if previous and previous['adapter']!='lan':raise HomeError('Это не LAN-устройство')
        description=lan.transport.exchange(endpoint,data['key'],'describe',timeout=config['integrations']['lan']['timeout'])
        if (previous and windows_buttons.is_panel(previous)
                and description.get('model')==windows_buttons.MODEL
                and description.get('restore_requested') is True):
            # При явной замене администратором разрешаем новому приложению или ключу на другом IP
            # получить сохранённый идентификатор до обязательной проверки совпадения.
            keys=load_named_config('homelan_secrets')['device_tokens']
            if any(other!=previous['id'] and value.lower()==data['key'].lower() for other,value in keys.items()):
                raise HomeError('У каждого LAN-устройства должен быть отдельный ключ')
            restored=lan.transport.exchange(endpoint,data['key'],'state',windows_buttons.payload(previous,full=True),timeout=config['integrations']['lan']['timeout'])
            if restored.get('device_id')!=previous['source_id'] or restored.get('restored_from_server') is not True:
                raise HomeError('Панель не подтвердила восстановление','LAN_PROTOCOL',502)
            description=lan.transport.exchange(endpoint,data['key'],'describe',timeout=config['integrations']['lan']['timeout'])
        item=descriptor(description,endpoint)
        expected=previous['source_id'] if previous else data.get('expected_id',item['source_id'])
        if item['source_id']!=expected:raise HomeError('По этому адресу ответило другое устройство','LAN_IDENTITY',409)
        if not previous and any(d['id']==item['id'] for d in config['devices']):
            raise HomeError('Устройство уже добавлено. Измените его подключение.','CONFLICT',409)
        candidate=deepcopy(config)
        if previous:
            for key in ('name','room_id','state_ttl_seconds','capability_labels','icon'):item[key]=previous[key]
            candidate['devices']=[d for d in candidate['devices'] if d['id']!=replace_id]
        candidate['devices'].append(item)
        try:
            candidate=prepare(candidate,CONFIG_DIR/'homelan.json')
        except JsonStructureError as error:
            raise HomeError('Некорректное описание возможностей устройства','LAN_PROTOCOL',502) from error
        item=find(candidate['devices'],item['id'])
        keys=load_named_config('homelan_secrets')['device_tokens']
        if any(other!=item['id'] and value.lower()==data['key'].lower() for other,value in keys.items()):
            raise HomeError('У каждого LAN-устройства должен быть отдельный ключ')
        # Записываются два документа Common в отдельных транзакциях.
        # После сбоя может остаться неиспользуемый ключ, но активное устройство всегда проходит авторизацию.
        update_named_config('homelan_secrets',lambda doc:doc['device_tokens'].update({item['id']:data['key'].lower()}))
        def save(doc):
            current=next((d for d in doc['devices'] if d['id']==item['id']),None)
            if current:
                for key in ('name','room_id','state_ttl_seconds','capability_labels','icon'):item[key]=current[key]
                current.update(item)
            else:doc['devices'].append(item)
        update_named_config('homelan',save)
        # Поиск устройства не даёт свежего состояния. Ждём подписанного ответа на чтение.
        core.invalidate_adapter('lan',item['id'])
        try:lan.read(item)
        except Exception:lan.offline.add(item['id'])
    return item['id']


def revoke(core, device_id):
    device=find(core.store.config()['devices'],device_id)
    if device['adapter']!='lan':raise HomeError('Это не LAN-устройство')
    lan=core.adapters.get('lan')
    with (lan.connection_lock(device['lan']) if isinstance(lan,LANAdapter) else nullcontext()), json_file_lock(CONFIG_DIR/'homelan-lan-registration'):
        def remove_key(doc):
            doc['device_tokens'].pop(device_id,None)
        update_named_config('homelan_secrets',remove_key)
        core.store.edit_device(device_id,{'enabled':False})
        core.invalidate_adapter('lan',device_id)
    return {'ok':True}


def connections(core):
    config=core.store.config()
    keys=load_named_config('homelan_secrets')['device_tokens']
    return [dict(id=d['id'],source_id=d['source_id'],name=d['name'],
                 host=d['lan']['host'],port=d['lan']['port'],key_set=bool(keys.get(d['id'])))
            for d in config['devices'] if d['adapter']=='lan' and 'lan' in d]
