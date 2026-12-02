"""Нормализация возможностей Z2M. Права записи не выводим из кластеров и названий моделей."""
from copy import deepcopy
from hashlib import sha256
import math
import re
from ..colors import color_features, report_hex
from ..models import switch_channel


def safe_topic(value):
    return isinstance(value, str) and 0 < len(value) <= 256 and not any(c in value for c in '+#\x00') and not value.startswith('bridge/') and value != 'bridge'


def capabilities(exposes):
    found = {}
    def walk(items, prefix=(), endpoint='', depth=0):
        if depth > 8 or not isinstance(items, list):
            return
        for item in items[:256]:
            if not isinstance(item, dict): continue
            kind, prop = item.get('type'), item.get('property')
            ep = str(item.get('endpoint', endpoint))[:64]
            features = item.get('features')
            if not prop:
                walk(features, prefix, ep, depth+1); continue
            if not isinstance(prop,str) or not prop or len(prop)>128: continue
            path = prefix + (prop,)
            access = item.get('access',0)
            if type(access) is not int: access = 0
            color_mode = color_features(item) if not prefix and re.fullmatch(r'color(?:_[A-Za-z0-9_]+)?', prop) else None
            if color_mode and 'access' not in item:
                access = 7
                for feature in features:
                    flags = feature.get('access', 0) if isinstance(feature, dict) else 0
                    access &= flags if type(flags) is int else 0
            event = item.get('name') == 'action' or prop == 'action'
            cap_type = 'event' if event else {'binary':'boolean','numeric':'number','enum':'enum','text':'text'}.get(kind,'object')
            if color_mode: cap_type = 'color'
            cid = 'z' + sha256(('/'.join(path)+'\0'+ep).encode()).hexdigest()[:24]
            cap = dict(id=cid, property=prop, endpoint=ep, name=str(item.get('label') or item.get('name') or prop)[:120],
                type=cap_type, readable=bool(access & 1), writable=not prefix and bool(access & 2) and cap_type not in {'event','object'},
                event_only=event, unit=str(item.get('unit',''))[:32], binding={'path':list(path),'access':access})
            if color_mode: cap['binding']['color_mode'] = color_mode
            if color_mode:
                cap['readable'] = cap['readable'] or all(type(f.get('access')) is int and bool(f['access'] & 1) for f in features)
            if kind == 'binary':
                on, off = item.get('value_on'), item.get('value_off')
                if type(on) not in (str,bool,int,float) or type(off) not in (str,bool,int,float) or on == off:
                    cap.update(type='object',writable=False)
                else: cap['binding'].update(value_on=on,value_off=off)
            if kind == 'enum' and not event:
                values = item.get('values',[])
                if not isinstance(values,list) or not values or len(values)>256 or any(type(v) not in (str,bool,int,float) for v in values):
                    cap.update(type='object',writable=False)
                else: cap['values']=deepcopy(values)
            for source,target in [('value_min','min'),('value_max','max'),('value_step','step')]:
                value = item.get(source)
                if type(value) in (int,float):
                    try: valid = math.isfinite(value)
                    except OverflowError: valid = False
                    if valid and (target!='step' or value>=.000001):cap[target]=value
            if cap.get('min',-math.inf)>cap.get('max',math.inf):
                cap.pop('min',None);cap.pop('max',None);cap['writable']=False
            # Вложенные свойства доступны для чтения. Частичная запись могла бы пропустить обязательные соседние поля.
            found.setdefault(cid,cap)
            if kind == 'composite': walk(features,path,ep,depth+1)
    walk(exposes)
    return list(found.values())[:128]


def describe(device):
    ieee = device.get('ieee_address')
    if not isinstance(ieee,str) or not re.fullmatch(r'0x[0-9a-fA-F]{16}',ieee):
        raise ValueError('Invalid IEEE')
    definition = device.get('definition') or {}
    if not isinstance(definition,dict): definition={}
    friendly = device.get('friendly_name',ieee)
    if not safe_topic(friendly): raise ValueError('Invalid device topic')
    metadata = {key:deepcopy(device[key]) for key in ('endpoints','interview_state','supported','power_source','model_id','disabled') if key in device}
    metadata.update(friendly_name=friendly, manufacturer=definition.get('vendor',''), model=definition.get('model',''), definition=deepcopy(definition))
    caps = capabilities(definition.get('exposes',[]))
    if device.get('disabled') is True:
        for cap in caps:cap['writable']=False
    return dict(adapter='zigbee',source_id=ieee.lower(),name=friendly[:120],connection_type='zigbee',
        capabilities=caps,metadata=metadata,state_ttl_seconds=86400 if device.get('power_source')=='Battery' else 300)


def state_values(caps, payload, retained=False):
    result={}
    for cap in caps:
        if not cap['readable'] or retained and cap['event_only']:continue
        value=payload
        for key in cap['binding']['path']:
            if not isinstance(value,dict) or key not in value: break
            value=value[key]
        else:
            if cap['type'] == 'color':
                value = report_hex(value, cap['binding']['color_mode'])
                if value is None:
                    raw = payload
                    for key in cap['binding']['path']:
                        raw = raw.get(key) if isinstance(raw, dict) else None
                    value = report_hex(raw, 'xy' if cap['binding']['color_mode']=='hs' else 'hs')
                if value is None: continue
            if cap['type']=='boolean':
                binding=cap['binding']
                if type(value) is type(binding['value_on']) and value==binding['value_on']:value=True
                elif type(value) is type(binding['value_off']) and value==binding['value_off']:value=False
                else:continue
            result[cap['id']]=value
    return result


def command_payload(cap, value):
    if cap['type'] == 'color': value = {'hex': value}
    if cap['type']=='boolean':value=cap['binding']['value_on' if value else 'value_off']
    for key in reversed(cap['binding']['path']):value={key:value}
    return value


def command_target(source, cap, payload, operation):
    """Явно адресуем объявленную клавишу, в том числе при state без суффикса.

    Входное состояние сохраняет исходное свойство и идентификатор возможности.
    Суффикс убираем только в отправляемом ключе для адресов /device/endpoint/set|get.
    """
    endpoint=cap.get('endpoint','')
    if not endpoint or not switch_channel(cap):return source+'/'+operation,payload
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',endpoint):
        raise ValueError('Invalid Zigbee switch endpoint')
    path=cap['binding']['path']
    if len(path)!=1 or len(payload)!=1 or path[0] not in payload:
        raise ValueError('Invalid Zigbee switch binding')
    key=path[0]
    suffix='_'+endpoint
    wire_key=key[:-len(suffix)] if key.endswith(suffix) else key
    if not wire_key:raise ValueError('Invalid Zigbee switch property')
    return source+'/'+endpoint+'/'+operation,{wire_key:payload[key]}
