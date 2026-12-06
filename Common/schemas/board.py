"""Общая доска хранится в отдельном серверном JSON с поддержкой восстановления."""
from pathlib import Path
import re

from config_errors import JsonStructureError
from .fields import Field, array, complete, integer, obj, text

MAX_STROKE_WIDTH = 516
NUMBER = Field((int, float), minimum=-100000000, maximum=100000000)
POINT = array(NUMBER, max_items=2, predicate=lambda value: len(value) == 2)
STROKE = obj({
    'id': text(required=True, predicate=lambda value: re.fullmatch(r'[0-9a-f]{32}', value) is not None),
    'tool': text(required=True, values={'pen', 'eraser'}),
    'color': text(required=True, predicate=lambda value: re.fullmatch(r'#[0-9a-fA-F]{6}', value) is not None),
    'width': Field((int, float), required=True, minimum=1, maximum=MAX_STROKE_WIDTH),
    'points': array(POINT, required=True, max_items=4096, predicate=lambda value: len(value) > 0),
})
SAVED_STROKE = obj(STROKE.children | {'revision': integer(required=True, minimum=1)})
DOCUMENT = obj({
    'schema_version': integer(default=1, values={1}),
    'generation': integer(default=0, minimum=0),
    'revision': integer(default=0, minimum=0),
    'strokes': array(SAVED_STROKE, default=[], unique=lambda stroke: stroke['id']),
})


def prepare(data, path):
    data = complete(data, DOCUMENT, path)
    previous = 0
    for stroke in data['strokes']:
        if stroke['revision'] != previous + 1:
            raise JsonStructureError('Invalid drawing revision order: ' + path.name)
        previous = stroke['revision']
    if previous != data['revision']:
        raise JsonStructureError('Invalid drawing revision: ' + path.name)
    return data


def incoming(data):
    if not isinstance(data, dict) or set(data) != set(STROKE.children):
        raise ValueError('Некорректный штрих')
    try:
        result = complete(data, STROKE, Path('boardlan_drawing.json'))
    except JsonStructureError as error:
        raise ValueError('Некорректные параметры штриха') from error
    result['color'] = result['color'].upper()
    return result
