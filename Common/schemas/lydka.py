"""Поддерживается текущий формат колеса. При восстановлении не создаём варианты или случайные идентификаторы."""
from pathlib import Path
import re
from config_defaults import LYDKA_CONFIG_DEFAULT
from config_errors import JsonStructureError
from .fields import Field, obj, text, array, complete, with_defaults

CHOICE=obj({'id':text(required=True,nonempty=True),'label':text(required=True,nonempty=True),
    'color':text(default='#495057',predicate=lambda s:bool(re.fullmatch(r'#[0-9a-fA-F]{6}',s))),
    'weight':Field((int,float,type(None)),default=None,predicate=lambda v:v is None or 0<v<=100)})
WHEEL=obj({'id':text(required=True,nonempty=True),'name':text(default=''),
    'choices':array(CHOICE,default=[],unique=lambda v:v['id'])})
DOCUMENT=with_defaults(obj({'active_wheel_id':text(),
    'wheels':array(WHEEL,unique=lambda v:v['id'])}),LYDKA_CONFIG_DEFAULT)

def prepare(value,path=Path('lydka.json')):
    data=complete(value,DOCUMENT,path)
    wheels=data['wheels']
    if not wheels:raise JsonStructureError(f'Invalid config: {path.name} field wheels: must contain a wheel')
    for wheel in wheels:
        wheel.pop('history', None)
        wheel.pop('spin_count', None)
    if 'active_wheel_id' not in value:data['active_wheel_id']=wheels[0]['id']
    if data['active_wheel_id'] not in {w['id'] for w in wheels}:
        raise JsonStructureError(f'Invalid config: {path.name} field active_wheel_id: unknown wheel')
    return data
