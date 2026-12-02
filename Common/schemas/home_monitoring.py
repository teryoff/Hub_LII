"""Переносимые правила управления процессами без побочных эффектов."""
from config_defaults import HOMELAN_PROCESS_DEFAULT
from config_errors import JsonStructureError
from .fields import array, integer, obj, text, with_defaults

PROCESS=with_defaults(obj({
    'mode':text(values={'external','managed'}),
    'executable':text(max_items=2048,predicate=lambda v:not any(c in v for c in '\x00\r\n')),
    'arguments':array(text(max_items=2048,predicate=lambda v:'\x00' not in v),max_items=32),
    'cwd':text(max_items=2048,predicate=lambda v:not any(c in v for c in '\x00\r\n')),
    'startup_timeout':integer(minimum=10,maximum=600),
    'restart_initial':integer(minimum=1,maximum=60),
    'restart_max':integer(minimum=1,maximum=600),
    'stable_seconds':integer(minimum=10,maximum=3600),
    'environment':obj({'ZIGBEE2MQTT_DATA':text(max_items=2048)}),
}),HOMELAN_PROCESS_DEFAULT)
SUPERVISOR=obj({'broker':PROCESS,'zigbee':PROCESS})


def validate(config):
    for name in ('broker','zigbee'):
        item=config['supervisor'][name]
        if item['restart_max']<item['restart_initial']:
            raise JsonStructureError('Invalid Home process restart bounds')
        if item['mode']=='managed' and (not item['executable'].strip() or not item['cwd'].strip()):
            raise JsonStructureError('Managed Home process needs executable and cwd')
    if any(config['supervisor'][name]['mode']=='managed' for name in ('broker','zigbee')):
        if not config['integrations']['zigbee']['enabled']:
            raise JsonStructureError('Managed Home MQTT/Zigbee needs enabled integration')
        if config['integrations']['zigbee']['host'] not in {'127.0.0.1','localhost'}:
            raise JsonStructureError('Managed Home processes need a loopback MQTT broker')
