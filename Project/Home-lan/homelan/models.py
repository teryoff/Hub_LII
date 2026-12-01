import math


class HomeError(Exception):
    def __init__(self, message, code='INVALID_REQUEST', status=400):
        super().__init__(message)
        self.code, self.status = code, status


def valid_unicode(value):
    try:value.encode('utf-8')
    except UnicodeEncodeError:return False
    return True


def name(value):
    if (not isinstance(value, str) or not value.strip() or len(value) > 120 or
            any(ord(c) < 32 for c in value) or not valid_unicode(value)):
        raise HomeError('Укажите название от 1 до 120 символов')
    return value.strip()


def switch_channel(capability):
    prop = capability['property']
    return (capability['type'] == 'boolean' and capability['writable']
            and not capability.get('event_only', False)
            and (prop in {'state', 'power'} or prop.startswith('state_')))


def label_channel(capability):
    return switch_channel(capability) or (
        capability['type'] == 'boolean' and capability['readable']
        and not capability['writable'] and capability['property'].startswith('press_'))


def same_value(left, right):
    return type(left) is type(right) and left == right or (
        type(left) in (int, float) and type(right) in (int, float) and left == right)


def validate_value(capability, value):
    kind = capability['type']
    valid = False
    if kind == 'color':
        from .colors import valid_hex
        valid = valid_hex(value)
    elif kind == 'boolean':
        valid = type(value) is bool
    elif kind == 'number' and type(value) in (int, float):
        try:
            valid = math.isfinite(value) and capability.get('min', -math.inf) <= value <= capability.get('max', math.inf)
            if valid and 'step' in capability:
                steps = (value - capability.get('min', 0)) / capability['step']
                valid = math.isfinite(steps) and math.isclose(steps, round(steps), rel_tol=0, abs_tol=1e-7)
        except OverflowError:
            valid = False
    elif kind == 'enum':
        valid = any(same_value(value, item) for item in capability['values'])
    elif kind == 'text':
        valid = isinstance(value, str) and len(value) <= 1024 and valid_unicode(value)
    if not valid:
        raise HomeError('Значение не соответствует возможностям устройства')
    return value


def command_matches(capability, expected, reported):
    if capability['type'] == 'color':
        from .colors import same_color
        return same_color(expected, reported, capability.get('binding',{}).get('color_mode'))
    return same_value(expected, reported)


def find(items, key):
    for item in items:
        if item['id'] == key:
            return item
    raise HomeError('Объект не найден', 'NOT_FOUND', 404)
