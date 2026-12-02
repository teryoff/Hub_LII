"""Версионированные документы графов. Проверяем JSON и его пределы без исполнения."""
import json
import math
import re
from config_errors import JsonStructureError
from .fields import Field, array

GRAPHS = array(Field((dict,)), default=[], max_items=128)
MAX_GRAPH_COORDINATE = 10**12


def identifier(value):
    return isinstance(value, str) and bool(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}', value))


def check_json(value, depth=0):
    if depth > 16:
        raise ValueError('Слишком большая вложенность данных')
    if value is None or type(value) in (str, bool, int):
        if isinstance(value, str) and len(value) > 8192:
            raise ValueError('Слишком длинное значение')
        if type(value) is int and abs(value) > 2**53:
            raise ValueError('Слишком большое число')
        return
    if type(value) is float and math.isfinite(value):
        return
    if isinstance(value, list) and len(value) <= 512:
        for item in value:
            check_json(item, depth+1)
        return
    if isinstance(value, dict) and len(value) <= 512:
        for key, item in value.items():
            if not isinstance(key, str) or len(key) > 128 or key.startswith('__'):
                raise ValueError('Некорректное имя поля')
            check_json(item, depth+1)
        return
    raise ValueError('Некорректные данные графа')


def graph_shape(graph):
    if not isinstance(graph, dict) or set(graph) - {'schema_version', 'name', 'enabled', 'allow_manual', 'nodes', 'edges', 'variables', 'policy', 'layout'}:
        raise ValueError('Некорректные поля графа')
    if graph.get('schema_version') != 2:
        raise ValueError('Неподдерживаемая версия графа')
    if not isinstance(graph.get('name'), str) or not 1 <= len(graph['name'].strip()) <= 120:
        raise ValueError('Введите название сценария')
    if any(type(graph.get(key)) is not bool for key in ('enabled', 'allow_manual')):
        raise ValueError('Некорректные разрешения сценария')
    for key, limit in [('nodes', 256), ('edges', 512), ('variables', 64)]:
        if not isinstance(graph.get(key), list) or len(graph[key]) > limit:
            raise ValueError('Превышен размер графа')
    if not isinstance(graph.get('policy',{}),dict) or not isinstance(graph.get('layout',{}),dict):
        raise ValueError('Некорректные настройки графа')
    for variable in graph['variables']:
        if (not isinstance(variable,dict) or set(variable)!={'name','type','scope','initial'}
                or any(not isinstance(variable[key],str) for key in ('name','type','scope'))):
            raise ValueError('Некорректное объявление переменной')
    identities = set()
    for node in graph['nodes']:
        required = {'id', 'type', 'params', 'x', 'y'}
        if not isinstance(node, dict) or not required <= node.keys() or node.keys() - required - {'muted'}:
            raise ValueError('Некорректный узел')
        if 'muted' in node and type(node['muted']) is not bool:
            raise ValueError('Некорректное состояние узла')
        if not identifier(node['id']) or node['id'] in identities or not isinstance(node['type'], str) or not isinstance(node['params'], dict):
            raise ValueError('Некорректный ID или тип узла')
        identities.add(node['id'])
        if any(type(node[key]) not in (int, float) or not -MAX_GRAPH_COORDINATE <= node[key] <= MAX_GRAPH_COORDINATE for key in ('x', 'y')):
            raise ValueError('Некорректные координаты')
    for edge in graph['edges']:
        if not isinstance(edge, dict) or set(edge) != {'from', 'out', 'to', 'in', 'kind'}:
            raise ValueError('Некорректное соединение')
        if edge['from'] not in identities or edge['to'] not in identities or edge['kind'] not in {'control', 'event', 'data'}:
            raise ValueError('Соединение ссылается на отсутствующий узел')
        if not identifier(edge['out']) or not identifier(edge['in']):
            raise ValueError('Некорректный порт')
    check_json(graph)
    if len(json.dumps(graph, ensure_ascii=False).encode()) > 240000:
        raise ValueError('Граф слишком большой')


def validate(rows):
    seen = set()
    try:
        for row in rows:
            if set(row) != {'id', 'revision', 'draft', 'published'} or not identifier(row['id']) or row['id'] in seen:
                raise ValueError('Некорректный документ сценария')
            seen.add(row['id'])
            if type(row['revision']) is not int or row['revision'] < 1:
                raise ValueError('Некорректная ревизия')
            graph_shape(row['draft'])
            if row['published'] is not None:
                graph_shape(row['published'])
    except (ValueError, TypeError, KeyError) as error:
        raise JsonStructureError(str(error)) from error
