"""Contracts and bounds for in-process communication between scenario graphs."""
import json
import re

from schemas.home_graphs import check_json, identifier
from ..models import HomeError, same_value

PORTAL_TYPES = ('boolean', 'number', 'string', 'object')
MAX_DEPTH = 8
SIGNAL_TTL = 60
SIGNALS_PER_MINUTE = 32
MAX_RECIPIENTS = 32


def contract(declarations):
    if not isinstance(declarations, list) or len(declarations) > 16:
        raise HomeError('Объявите до 16 параметров в каждой группе')
    result = {}
    for item in declarations:
        if (not isinstance(item, dict) or set(item) != {'name', 'type'}
                or not isinstance(item['name'], str)
                or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,47}', item['name'])
                or item['name'] in result or item['type'] not in PORTAL_TYPES):
            raise HomeError('Имена параметров должны быть уникальными: латинские буквы, цифры и подчёркивание')
        result[item['name']] = item['type']
    return result


def payload(value, kind):
    from .catalog import value_matches
    if kind not in PORTAL_TYPES or not value_matches(kind, value):
        raise HomeError('Тип данных не соответствует объявленному: '+kind)
    try:
        check_json(value, depth=4)
        size = len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode())
    except (ValueError, TypeError, OverflowError) as error:
        raise HomeError('Некорректные данные портала: '+str(error)) from error
    if size > 8192:
        raise HomeError('Данные портала превышают 8 КиБ')
    return value


def parameters(values, declarations):
    types = contract(declarations)
    if not isinstance(values, dict) or values.keys() != types.keys():
        raise HomeError('Набор переданных параметров не соответствует объявлению')
    payload(values, 'object')
    for name, kind in types.items():
        payload(values[name], kind)
    return values


def validate_rules(rules, *, optional=False):
    from .catalog import value_matches
    if not isinstance(rules, list) or not (0 if optional else 1) <= len(rules) <= 16:
        raise HomeError('Проверьте количество условий фильтра событий')
    for rule in rules:
        if (not isinstance(rule, dict) or set(rule) != {'path', 'operator', 'value'}
                or not isinstance(rule['path'], str) or not 1 <= len(rule['path']) <= 128
                or rule['operator'] not in ('eq', 'ne', 'gt', 'gte', 'lt', 'lte')):
            raise HomeError('Проверьте условия фильтра событий')
        if rule['operator'] in ('gt', 'gte', 'lt', 'lte') and not value_matches('number', rule['value']):
            raise HomeError('Сравнение больше/меньше требует числа')


def filter_event(event, rules, mode):
    from ..api_probe import parameter
    from ..scenarios import matches
    from ..scenario_conditions import combine
    results = []
    for rule in rules:
        try:
            actual = parameter(event, rule['path'])
        except (KeyError, IndexError, ValueError, TypeError):
            results.append(None)
            continue
        if rule['operator'] in ('eq', 'ne'):
            equal = same_value(actual, rule['value'])
            results.append(equal if rule['operator'] == 'eq' else not equal)
        else:
            results.append(matches(actual, rule['operator'], rule['value']))
    return combine(results, mode) if results else True


def validate_receiver(params):
    if params['sender'] != '' and not identifier(params['sender']):
        raise HomeError('Некорректный ID отправителя')
    validate_rules(params['rules'], optional=True)


def accepts(node, event):
    params = node['params']
    return (node['type'] == 'trigger.signal' and params['channel'] == event['name']
            and params['value_type'] == event['value_type']
            and params['sender'] in ('', event['sender'])
            and filter_event(event, params['rules'], params['mode']) is True)
