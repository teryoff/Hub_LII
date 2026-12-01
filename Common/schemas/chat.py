from config_defaults import CHATLAN_CONFIG_DEFAULT
from config_errors import JsonStructureError
from .fields import array, boolean, complete, integer, obj, text, with_defaults


def no_control_chars(value):
    return not any(ord(char) < 32 for char in value)


DOCUMENT = with_defaults(obj({
    'models_folder': text(max_items=4096, predicate=no_control_chars),
    'default_model': text(max_items=255, predicate=lambda value: no_control_chars(value) and not set(value) & {'/', '\\'}),
    'llama_server': text(nonempty=True, max_items=4096, predicate=no_control_chars),
    'context_tokens': integer(minimum=4096, maximum=32768),
    'response_tokens': integer(minimum=128, maximum=4096),
    'gpu_layers': integer(minimum=0, maximum=999),
    'devices': array(text(nonempty=True, max_items=64, predicate=lambda value: no_control_chars(value) and ',' not in value), max_items=3),
    'gpu_split': array(integer(minimum=1, maximum=100), max_items=3),
    'web_search': boolean(),
}), CHATLAN_CONFIG_DEFAULT)


def prepare(value, path):
    config = complete(value, DOCUMENT, path)
    if config['response_tokens'] * 2 > config['context_tokens']:
        raise JsonStructureError('ChatLAN: response_tokens must fit in half of context_tokens')
    devices, split = config['devices'], config['gpu_split']
    if len(set(devices)) != len(devices) or split and devices and len(split) != len(devices):
        raise JsonStructureError('ChatLAN: GPU devices and split do not match')
    return config
