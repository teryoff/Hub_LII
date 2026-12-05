"""Проверка хранилища WhoLAN без запуска сканирования."""
from ipaddress import IPv4Address
from pathlib import Path
import re
from config_errors import JsonStructureError
from .fields import Field, obj, text, boolean, array, complete, integer
from .netlan import MAX_RESOURCES, RESOURCE, check_port

def valid_ip(value):
    try: IPv4Address(value); return True
    except ValueError: return False

def normalize_subnet(value):
    if not isinstance(value, str):
        return ''
    parts = value.strip().strip('.').split('.')
    if len(parts) != 3 or not all(part.isdecimal() for part in parts):
        return ''
    try:
        octets = [int(part) for part in parts]
    except ValueError:
        return ''
    return '.'.join(map(str, octets)) if max(octets) <= 255 else ''


def subnet(value):
    return bool(normalize_subnet(value))

DEVICE = obj({
    'ip':text(required=True, predicate=valid_ip), 'name':text(default=''),
    'mac':text(default='', predicate=lambda s:not s or bool(re.fullmatch(r'(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}',s))),
    'icon':text(default=''), 'online':boolean(default=False), 'was_online':boolean(),
    'last_seen':Field((int,float), minimum=0), 'offline_since':Field((int,float), minimum=0),
    'last_checked':Field((int,float), minimum=0),
    'deleted_at':Field((int,float), minimum=0),
})
DOCUMENT = obj({
    'scan_interval_seconds':integer(default=30, minimum=1),
    'subnets':array(text(predicate=subnet), default=[]),
    'registered_devices':array(DEVICE, default=[]),
    'unregistered_devices':array(DEVICE, default=[]),
    'deleted_devices':array(DEVICE, default=[]),
    'netlan': obj({'resources': array(RESOURCE, default=[], max_items=MAX_RESOURCES,
                                      unique=lambda value: value['id'])}, default={}),
})

def prepare(value, path=Path('wholan.json')):
    data=complete(value,DOCUMENT,path)
    for resource in data['netlan']['resources']:
        try:
            check_port(resource)
        except ValueError as error:
            raise JsonStructureError(f'Invalid config: {path.name} field netlan.resources: {error}') from None
    data['subnets'] = list(dict.fromkeys(map(normalize_subnet, data['subnets'])))
    devices=data['registered_devices']+data['unregistered_devices']
    by_ip={}
    for item in devices:
        if item['ip'] in by_ip:
            if item != by_ip[item['ip']]:
                raise JsonStructureError(f'Invalid config: {path.name} field devices: conflicting duplicate IP')
        else:by_ip[item['ip']]=item
    data['registered_devices']=[];data['unregistered_devices']=[]
    for item in sorted(by_ip.values(),key=lambda item:int(IPv4Address(item['ip']))):
        target='registered_devices' if item['name'].strip() and item['name']!=item['ip'] else 'unregistered_devices'
        data[target].append(item)
    deleted={}
    for item in data['deleted_devices']:
        key=(item['ip'],item['mac'].lower().replace(':','-'))
        if key not in deleted or item.get('deleted_at',0)>=deleted[key].get('deleted_at',0):deleted[key]=item
    data['deleted_devices']=sorted(deleted.values(),key=lambda item:(int(IPv4Address(item['ip'])),item['mac']))
    return data
