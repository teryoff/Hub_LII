"""Схема хранилища HomeLAN. Проверка не обращается к адаптерам, сети, ключам и учётным данным."""
import re
from ipaddress import IPv4Address, IPv4Network
from config_defaults import (HOMELAN_CONFIG_DEFAULT, HOMELAN_RUNTIME_DEFAULT, HOMELAN_SECRETS_DEFAULT,
    HOMELAN_ZIGBEE_DEFAULT, HOMELAN_LAN_DEFAULT, HOMELAN_SETTINGS_DEFAULT, HOMELAN_DEVICES_DEFAULT,
    HOMELAN_ROOMS_DEFAULT, HOMELAN_SCENARIOS_DEFAULT)
from config_errors import JsonStructureError
from .fields import Field, array, boolean, complete, integer, mapping, obj, text, with_defaults
from . import home_scenarios, home_monitoring, home_updates, home_api_sources, home_alerts, home_graphs
from home_ports import RETIRED_HTTP_PORTS

def valid_id(value):
    return bool(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}', value))


def valid_device_icon(value):
    return not value or (value == value.strip() and not value.startswith('.')
        and not any(c in '/\\:' or ord(c) < 32 for c in value)
        and value.rsplit('.', 1)[-1].lower() in {'png','jpg','jpeg','webp','gif','bmp','svg'})


def lan_address(value):
    if not isinstance(value,str):return False
    try:
        address = IPv4Address(value)
        return any(address in IPv4Network(net) for net in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))
    except ValueError:
        return False

ID = text(required=True, predicate=valid_id)
NUMBER = Field((int, float))
SCALAR = Field((str, bool, int, float))
ROOM = obj({'id': ID, 'name': text(required=True, nonempty=True, max_items=120)})
CAPABILITY = obj({
    'id': ID, 'property': text(required=True, nonempty=True, max_items=128),
    'name': text(default='', max_items=120), 'endpoint': text(default='', max_items=64),
    'type': text(required=True, values={'boolean', 'number', 'enum', 'text', 'event', 'object', 'color'}),
    'readable': boolean(default=True), 'writable': boolean(default=False),
    'event_only': boolean(default=False), 'unit': text(default='', max_items=32),
    'min': NUMBER, 'max': NUMBER, 'step': Field((int, float), minimum=0.000001),
    'values': array(SCALAR, default=[], max_items=256),
    'binding': obj(default={}), 'metadata': obj(default={}),
})
DEVICE = obj({
    'id': ID, 'source_id': text(required=True, nonempty=True, max_items=256),
    'name': text(required=True, nonempty=True, max_items=120),
    'connection_type': text(required=True, values={'zigbee', 'lan'}),
    'adapter': ID, 'room_id': text(default='', predicate=lambda v: not v or valid_id(v)),
    'enabled': boolean(default=True),
    'icon': text(default='', max_items=255, predicate=valid_device_icon),
    'state_ttl_seconds': integer(default=300, minimum=1, maximum=604800),
    'capabilities': array(CAPABILITY, default=[], unique=lambda c: c['id'], max_items=128),
    'capability_labels': mapping(text(nonempty=True, max_items=120,
        predicate=lambda v: not any(ord(c) < 32 for c in v)), default={}, max_items=128,
        predicate=lambda v: all(valid_id(k) for k in v)),
    'metadata': obj(default={}),
    'lan': obj({'host':text(required=True, predicate=lan_address),
                'port':integer(required=True, minimum=1, maximum=65535)}),
})
ZIGBEE = with_defaults(obj({
    'enabled': boolean(), 'host': text(max_items=253, predicate=lambda v:not any(c in v for c in '/\\\x00\r\n :')),
    'port': integer(minimum=1, maximum=65535), 'tls': boolean(),
    'base_topic': text(nonempty=True, max_items=128, predicate=lambda v:not any(c in v for c in '+#\x00') and not v.startswith('/') and not v.endswith('/')),
    'health_interval':integer(minimum=5, maximum=300), 'health_timeout':integer(minimum=15, maximum=900),
}), HOMELAN_ZIGBEE_DEFAULT)
DOCUMENT = with_defaults(obj({
    'schema_version': integer(values={1}),
    'installation':obj({'requested':boolean(), 'coordinator':text(predicate=lambda v:not v or lan_address(v)),
                        'coordinator_port':integer(minimum=1,maximum=65535)}),
    'rooms': array(ROOM, unique=lambda r:r['id'], max_items=1024),
    'devices': array(DEVICE, unique=lambda d:d['id'], max_items=4096),
    'integrations': obj({'zigbee':ZIGBEE, 'lan':with_defaults(obj({
        'poll_interval':integer(minimum=2, maximum=300),
        'button_poll_interval':Field((int,float),minimum=0.1,maximum=5),
        'timeout':integer(minimum=1, maximum=5),
        'discovery_port':integer(minimum=1, maximum=65535),
        'device_http_port':integer(minimum=1,maximum=65535,predicate=lambda v:v not in RETIRED_HTTP_PORTS)}), HOMELAN_LAN_DEFAULT)}),
    'profiles': mapping(obj()), 'scenarios': home_scenarios.SCENARIOS, 'graphs': home_graphs.GRAPHS,
    'api_sources': home_api_sources.SOURCES,
    'zigbee_removed': mapping(boolean(), default={}),
    'supervisor':home_monitoring.SUPERVISOR,
    'updates': home_updates.CONFIG,
}), HOMELAN_CONFIG_DEFAULT)
OBSERVATION = obj({
    'boot_id': ID, 'observed_at': Field((int,float), required=True, minimum=0),
    'availability': text(required=True, values={'online', 'offline', 'unknown'}),
    'state': obj(default={}),
    'field_times':mapping(Field((int,float),minimum=0),default={}),
    'field_boots':mapping(text(),default={}),
})
COMMAND = obj({
    'id': ID, 'device_id': ID, 'capability_id': ID, 'actor_id': ID, 'request_id': ID,
    'boot_id': ID, 'status': text(required=True, values={'queued','sent','confirmed','reported','failed','timeout','cancelled'}),
    'created_at': Field((int,float), required=True, minimum=0),
    'expires_at': Field((int,float), required=True, minimum=0),
    'error': text(default=''),
    'queue_deadline': Field((int,float), default=0, minimum=0),
    'capability_digest': text(default=''), 'authorization_digest': text(default=''),
    'value': Field((str, bool, int, float), required=True),
})
LIFECYCLE = obj({'boot_id':ID, 'pid':integer(required=True, minimum=1),
    'create_time':Field((int,float), required=True, minimum=0),
    'stop_requested':boolean(default=False),
    'state':text(required=True, values={'running','stopping','stopped'})})
RUNTIME = with_defaults(obj({'schema_version':integer(values={1}),
    'devices':mapping(OBSERVATION), 'commands':mapping(COMMAND),
    'lifecycle':LIFECYCLE,'scenario_runs':mapping(home_scenarios.RUN),
    'scenario_schedule':mapping(home_scenarios.SCHEDULE),
    'scenario_events':mapping(home_scenarios.RECEIPT),
    'api_sources':mapping(home_api_sources.OBSERVATION, max_items=64),
    'zigbee_pairing':obj({'must_close':boolean(default=False)},default={}),
    'upgrade':home_updates.JOURNAL}), HOMELAN_RUNTIME_DEFAULT)
SECRETS = with_defaults(obj({'schema_version':integer(values={1}),
    'mqtt':obj({'username':text(), 'password':text()}), 'device_tokens':mapping(text()),
    'api_headers':mapping(home_api_sources.HEADERS, max_items=64),
    'alerts':home_alerts.CONFIG}), HOMELAN_SECRETS_DEFAULT)
SETTINGS = with_defaults(obj({**{key:DOCUMENT.children[key] for key in HOMELAN_SETTINGS_DEFAULT
    if key != 'storage_version'}, 'storage_version':integer(values={2})}), HOMELAN_SETTINGS_DEFAULT)
DEVICES = with_defaults(obj({'schema_version':integer(values={1}),
    'devices':array(DEVICE, unique=lambda d:d['id'], max_items=4096),
    'profiles':mapping(obj()), 'zigbee_removed':mapping(boolean())}), HOMELAN_DEVICES_DEFAULT)
ROOMS = with_defaults(obj({'schema_version':integer(values={1}),
    'rooms':array(ROOM, unique=lambda r:r['id'], max_items=1024)}), HOMELAN_ROOMS_DEFAULT)
SCENARIOS_DOCUMENT = with_defaults(obj({'schema_version':integer(values={1}),
    'scenarios':home_scenarios.SCENARIOS, 'graphs':home_graphs.GRAPHS, 'api_sources':home_api_sources.SOURCES}), HOMELAN_SCENARIOS_DEFAULT)

def _retire_fields(value, *keys):
    """Удаляем только поля отключённых интеграций. Остальные данные расширений сохраняем."""
    if not isinstance(value, dict):
        return value
    return {key: item for key, item in value.items() if key not in keys}


def prepare_runtime(value, path):
    return complete(_retire_fields(value, 'alice_requests', 'powerwatch'), RUNTIME, path)


def prepare_secrets(value, path):
    return complete(_retire_fields(value, 'alice', 'firebase'), SECRETS, path)


def prepare(value, path):
    result = complete(_retire_fields(value, 'alice', 'powerwatch', 'firebase'), DOCUMENT, path)
    if result['installation']['requested'] and not result['installation']['coordinator']:
        raise JsonStructureError('Home installation needs a coordinator address')
    home_scenarios.validate(result['scenarios'])
    home_graphs.validate(result['graphs'])
    home_monitoring.validate(result)
    for source in result['api_sources']:
        if source['mode'] == 'json' and not source['parameter'].strip():
            raise JsonStructureError('Home API JSON source needs a parameter path')
    zigbee = result['integrations']['zigbee']
    if zigbee['enabled'] and not zigbee['host'] or zigbee['health_timeout'] <= zigbee['health_interval']:
        raise JsonStructureError('Invalid Home Zigbee MQTT host or health timeouts')
    rooms = {r['id'] for r in result['rooms']}
    identities = set()
    for device in result['devices']:
        key = (device['adapter'], device['source_id'])
        if key in identities or (device['room_id'] and device['room_id'] not in rooms):
            raise JsonStructureError('Invalid Home device identity or room reference')
        identities.add(key)
        for cap in device['capabilities']:
            if ('min' in cap and 'max' in cap and cap['min'] > cap['max']):
                raise JsonStructureError('Invalid Home capability range')
            if cap['type'] == 'enum' and not cap['values']:
                raise JsonStructureError('Home enum needs values')
            if (cap['event_only'] or cap['type'] in {'event','object'}) and cap['writable']:
                raise JsonStructureError('Home event/object capability must be read-only')
    return result


def prepare_settings(value, path):
    # Проверяем полную схему с пустыми реестрами и выделяем из результата настройки.
    result = prepare(complete(value, SETTINGS, path), path)
    for key in ('rooms', 'devices', 'profiles', 'zigbee_removed', 'scenarios', 'graphs', 'api_sources', 'firebase'):
        result.pop(key, None)
    result['storage_version'] = 2
    return result


def prepare_devices(value, path):
    return complete(value, DEVICES, path)


def prepare_rooms(value, path):
    return complete(value, ROOMS, path)


def prepare_scenarios(value, path):
    result = complete(value, SCENARIOS_DOCUMENT, path)
    home_scenarios.validate(result['scenarios'])
    home_graphs.validate(result['graphs'])
    return result
