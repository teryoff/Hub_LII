"""Примитивы схем без побочных эффектов. Сохраняют неизвестные поля и отклоняют неверные значения."""
from copy import deepcopy
from dataclasses import dataclass, field, replace
import math
from config_errors import JsonStructureError

MISSING = object()

@dataclass(frozen=True)
class Field:
    types: tuple
    default: object = MISSING
    required: bool = False
    children: dict = field(default_factory=dict)
    item: object = None
    values: object = None
    minimum: object = None
    maximum: object = None
    nonempty: bool = False
    unique: object = None
    max_items: object = None
    predicate: object = None

def text(**kwargs): return Field((str,), **kwargs)
def integer(**kwargs): return Field((int,), **kwargs)
def boolean(**kwargs): return Field((bool,), **kwargs)
def obj(children=None, **kwargs): return Field((dict,), children=children or {}, **kwargs)
def array(item, **kwargs): return Field((list,), item=item, **kwargs)
def mapping(item, **kwargs): return Field((dict,), item=item, **kwargs)

def with_defaults(schema, template):
    """Связываем значения для восстановления с типизированной схемой без дублирования таблицы дефолтов."""
    children=dict(schema.children)
    if isinstance(template,dict):
        for key,value in template.items():
            if key in children:children[key]=with_defaults(children[key],value)
    return replace(schema,children=children,default=deepcopy(template))

def complete(value, schema, path, location='$'):
    def fail(reason):
        raise JsonStructureError(f'Invalid config: {path.name} field {location}: {reason}')
    if type(value) not in schema.types:
        fail('expected ' + '/'.join(t.__name__ for t in schema.types))
    if isinstance(value, float) and not math.isfinite(value): fail('expected finite number')
    if schema.nonempty and not value.strip(): fail('must not be blank')
    if schema.values is not None and value not in schema.values: fail('unsupported value')
    if schema.minimum is not None and value < schema.minimum: fail(f'minimum {schema.minimum}')
    if schema.maximum is not None and value > schema.maximum: fail(f'maximum {schema.maximum}')
    if schema.max_items is not None and len(value) > schema.max_items: fail(f'maximum {schema.max_items} items')
    if schema.predicate is not None and not schema.predicate(value): fail('invalid format')
    result = deepcopy(value)
    if isinstance(value, dict):
        for key, child in schema.children.items():
            if key not in result:
                if child.default is not MISSING: result[key] = deepcopy(child.default)
                elif child.required:
                    raise JsonStructureError(f'Invalid config: {path.name} field {location}.{key}: missing required field')
                else: continue
            result[key] = complete(result[key], child, path, f'{location}.{key}')
        if schema.item is not None:
            for key, item in result.items():
                # Динамические ключи словаря могут содержать токены или личные имена хостов.
                result[key] = complete(item, schema.item, path, f'{location}[*]')
    elif isinstance(value, list) and schema.item is not None:
        result = [complete(item, schema.item, path, f'{location}[{index}]') for index,item in enumerate(value)]
        if schema.unique:
            keys = [schema.unique(item) for item in result]
            if len(set(keys)) != len(keys): fail('duplicate records')
    return result
