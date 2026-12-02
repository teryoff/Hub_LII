"""Описание сценариев и записей об их выполнении без исполнения кода и обращения к устройствам."""
import re
from config_errors import JsonStructureError
from .fields import Field, array, boolean, integer, mapping, obj, text

ID=text(required=True,predicate=lambda v:bool(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}',v)))
REF=text(predicate=ID.predicate)
TIME=text(predicate=lambda v:bool(re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]',v)))
def condition_schema(depth):
    fields={'type':text(values={'device','api','time','group'}),
        'device_id':REF,'capability_id':REF,'source_id':REF,
        'operator':text(default='eq',values={'eq','ne','gt','gte','lt','lte'}),
        'value':Field((str,bool,int,float)),
        'for_seconds':integer(default=0,minimum=0,maximum=86400),
        'days':array(integer(minimum=0,maximum=6),max_items=7,unique=lambda v:v),
        'start':TIME,'end':TIME,'mode':text(default='all',values={'all','any'})}
    if depth:fields['conditions']=array(condition_schema(depth-1),max_items=8)
    return obj(fields)
PREDICATE=condition_schema(3)
TRIGGER=obj({'type':text(required=True,values={'manual','state','event','interval','daily','external','api','camera_motion'}),
    'camera_id':REF,
    'source_id':REF,
    'device_id':text(),'capability_id':text(),'operator':text(values={'eq','ne','gt','gte','lt','lte'}),
    'value':Field((str,bool,int,float)), 'seconds':integer(minimum=10,maximum=86400),
    'time':text(predicate=lambda v:bool(re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]',v))),
    'name':text(nonempty=True,max_items=64)})
ACTION=obj({'type':text(required=True,values={'command','delay','plugin','toggle','wol','alerts'}),
    'level':text(values={'info','warning','danger','critical'}),
    'text':text(nonempty=True,max_items=1000,predicate=lambda v:'\x00' not in v),
    'wol_target':REF,
    'device_id':text(),'capability_id':text(),'value':Field((str,bool,int,float)),
    'seconds':integer(minimum=1,maximum=3600),'name':text(nonempty=True,max_items=64),
    'arguments':mapping(Field((str,bool,int,float)),max_items=32),
    'targets':array(ID,max_items=32)})
SCENARIO=obj({'id':ID,'name':text(required=True,nonempty=True,max_items=120),
    'enabled':boolean(default=False),'allow_manual':boolean(default=False),
    'trigger':TRIGGER,'additional_triggers':array(TRIGGER,default=[],max_items=7),
    'conditions':array(PREDICATE,default=[],max_items=8),
    'conditions_mode':text(default='all',values={'all','any'}),
    'actions':array(ACTION,required=True,max_items=16),
    'else_actions':array(ACTION,default=[],max_items=16),
    'cooldown_seconds':integer(default=2,minimum=0,maximum=3600),
    'timeout_seconds':integer(default=300,minimum=1,maximum=86400)})
SCENARIOS=array(SCENARIO,unique=lambda row:row['id'],max_items=128)
RUN=obj({'id':ID,'scenario_id':ID,'boot_id':ID,'actor_id':ID,'request_id':ID,
    'version':text(required=True),'source':text(required=True,values={'manual','auto','external'}),
    'status':text(required=True,values={'queued','running','waiting','succeeded','reported','dispatched','failed','cancelled','interrupted','skipped'}),
    'step':integer(default=0,minimum=0),'created_at':Field((int,float),required=True,minimum=0),
    'deadline':Field((int,float),required=True,minimum=0),'updated_at':Field((int,float),required=True,minimum=0),
    'wake_at':Field((int,float),default=0,minimum=0),'command_id':text(default=''),
    'reported':boolean(default=False),'error':text(default=''),
    'wake_sent':boolean(default=False),
    'push_sent':boolean(default=False),
    'trigger':TRIGGER,'branch':text(default='',values={'','then','else'}),
    'actions':array(ACTION,required=True,max_items=64)})
SCHEDULE=obj({'boot_id':ID,'last_started':Field((int,float),default=0,minimum=0),
    'last_daily':text(default='')})
RECEIPT=obj({'name':text(required=True),'actor_id':ID,'request_id':ID,'boot_id':ID,
    'created_at':Field((int,float),required=True,minimum=0),'runs':array(ID,required=True,max_items=128)})


def triggers(scenario):
    return [scenario['trigger'], *scenario.get('additional_triggers',[])]


def leaves(conditions):
    for condition in conditions:
        if condition.get('type')=='group':yield from leaves(condition['conditions'])
        else:yield condition


def references(scenario):
    return [*triggers(scenario),*leaves(scenario['conditions']),
            *scenario['actions'],*scenario.get('else_actions',[])]


def validate(scenarios):
    def require(item,keys):
        if not set(keys)<=item.keys():raise JsonStructureError('Home scenario is missing required fields')
    for scenario in scenarios:
        require(scenario,('trigger',))
        required={'manual':(), 'state':('device_id','capability_id','operator','value'),
            'event':('device_id','capability_id','value'),'interval':('seconds',),'daily':('time',),'external':('name',),
            'api':('source_id','operator','value'),'camera_motion':('camera_id',)}
        for trigger in triggers(scenario):require(trigger,required[trigger['type']])
        total=[0]
        def conditions(items,depth=0):
            for condition in items:
                total[0]+=1
                if depth>3 or total[0]>48:raise JsonStructureError('Too many Home condition groups')
                kind=condition.get('type')
                if kind=='group':
                    require(condition,('conditions',))
                    if not condition['conditions'] or any(k in condition for k in ('device_id','source_id','capability_id')):
                        raise JsonStructureError('Invalid Home condition group')
                    conditions(condition['conditions'],depth+1)
                elif kind=='time':
                    require(condition,('days','start','end'))
                    if not condition['days'] or any(k in condition for k in ('device_id','source_id','capability_id','conditions')):
                        raise JsonStructureError('Invalid Home time condition')
                elif 'conditions' in condition:
                    raise JsonStructureError('Home condition needs group type')
                elif 'source_id' in condition:
                    require(condition,('value',))
                    if 'device_id' in condition or 'capability_id' in condition:
                        raise JsonStructureError('Home condition must select one source')
                else:require(condition,('device_id','capability_id','value'))
        conditions(scenario['conditions'])
        if not scenario['actions']:raise JsonStructureError('Home scenario needs at least one action')
        for action in [*scenario['actions'],*scenario.get('else_actions',[])]:
            require(action,{'command':('device_id','capability_id','value'),'toggle':('device_id','capability_id'),
                'wol':('wol_target',),'alerts':('level','text'),'delay':('seconds',),
                'plugin':('name','arguments','targets')}[action['type']])
