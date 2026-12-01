"""One registry shared by graph validation, the editor and the interpreter."""
from copy import deepcopy
import math
from schemas.home_graphs import identifier
from ..models import HomeError, find, same_value
from .portal import PORTAL_TYPES, contract, validate_receiver, validate_rules


def field(label, kind='text', default='', **extra):
    return dict(label=label, kind=kind, default=default, **extra)


DEVICE = {'device_id': field('Устройство', 'device'), 'capability_id': field('Возможность', 'capability')}
VARIABLE = {'name': field('Переменная', 'variable')}
VALUE_TYPES = ['boolean', 'number', 'string', 'color', 'object', 'list']
DASHBOARD_PORTS = {'single': 'next', 'double': 'double', 'triple': 'triple', 'hold': 'hold'}
DASHBOARD_SCENARIOS = '$scenarios'
MAX_DASHBOARD_KEYS = 4
REPEATER_OUTPUTS = ('out1', 'out2', 'out3', 'out4', 'out5')


def dashboard_gestures(graph):
    triggers = {node['id'] for node in graph['nodes'] if node['type'] == 'trigger.dashboard'}
    wired = {edge['out'] for edge in graph['edges'] if edge['from'] in triggers and edge['kind'] == 'control'}
    return [gesture for gesture, port in DASHBOARD_PORTS.items() if port in wired]


def dashboard_key_port(mode, key, value):
    return f'key{key}' if mode=='press' else f'{"on" if value else "off"}{key}'


def dashboard_switches(graph, rooms):
    room_ids = {DASHBOARD_SCENARIOS, *(room['id'] for room in rooms)}
    wired = {}
    for edge in graph['edges']:
        if edge['kind']=='control':
            wired.setdefault(edge['from'],set()).add(edge['out'])
    result = []
    for node in graph['nodes']:
        if node['type']!='trigger.dashboard_switch' or node.get('muted'):
            continue
        params = node['params']
        if params['room_id'] not in room_ids:
            continue
        keys = [dict(number=key,wired=any(dashboard_key_port(params['mode'],key,value) in wired.get(node['id'],())
                                        for value in (True,False)))
                for key in range(1,params['count']+1)]
        for key, label in zip(keys, params.get('labels', [])):
            if label.strip():
                key['label'] = label.strip()
        if any(key['wired'] for key in keys):
            result.append(dict(id=node['id'],name=params['name'],room_id=params['room_id'],mode=params['mode'],keys=keys))
    return result


def definition(label, group, params=None, inputs=None, outputs=None, pure=False, trigger=False):
    incoming = {} if pure or trigger else {'in': 'control'}
    outgoing = {} if pure else {'next': 'control', 'error': 'control'}
    return dict(label=label, group=group, params=params or {},
                inputs={**incoming, **(inputs or {})}, outputs={**outgoing, **(outputs or {})}, pure=pure, trigger=trigger)


NODES = {
    'trigger.manual': definition('Ручной запуск', 'События', trigger=True, outputs={'event': 'event'}),
    'trigger.dashboard': definition('Кнопка на главной', 'События', trigger=True,
        outputs={'double': 'control', 'triple': 'control', 'hold': 'control', 'event': 'event'}),
    'trigger.dashboard_switch': definition('Выключатель на главной', 'События', {
        'name': field('Название карточки', default='Выключатель'),
        'room_id': field('Размещение','room',scenarios_tab=DASHBOARD_SCENARIOS),
        'count': field('Количество клавиш','select',1,choices=list(range(1,MAX_DASHBOARD_KEYS+1))),
        'mode': field('Режим клавиш','select','toggle',choices=['toggle','press']),
        'labels': field('Подписи клавиш','dashboard_key_labels',[],optional=True),
    }, trigger=True, outputs={'event':'event','value':'boolean'}),
    'trigger.device': definition('Событие устройства', 'События', {**DEVICE,
        'mode': field('Запуск', 'select', 'change', choices=['change', 'match', 'event']),
        'value': field('Совпадение', 'json', True)}, outputs={'event': 'event', 'value': 'capability'}, trigger=True),
    'trigger.availability': definition('Доступность устройства', 'События', {'device_id': DEVICE['device_id']}, outputs={'event': 'event', 'value': 'string'}, trigger=True),
    'trigger.interval': definition('Интервал', 'События', {'seconds': field('Каждые, секунд', 'number', 60, min=1, max=86400)}, trigger=True, outputs={'event': 'event'}),
    'trigger.daily': definition('Время суток', 'События', {'time': field('Время сервера, ЧЧ:ММ', default='08:00')}, trigger=True, outputs={'event': 'event'}),
    'trigger.external': definition('Внешнее событие', 'События', {'name': field('Имя события', default='event')}, trigger=True, outputs={'event': 'event', 'value': 'any'}),
    'trigger.signal': definition('Получить сигнал', 'Межсценарный портал', {
        'channel': field('Канал', 'signal_channel', 'home.signal'),
        'value_type': field('Тип данных', 'select', 'boolean', choices=PORTAL_TYPES),
        'sender': field('Отправитель', 'signal_sender'),
        'mode': field('Условия фильтра', 'select', 'all', choices=['all', 'any']),
        'rules': field('Фильтр данных', 'event_rules', []),
    }, trigger=True, outputs={'event': 'event', 'value': 'declared'}),
    'trigger.call': definition('Вход сценария', 'Межсценарный портал', {
        'name': field('Название точки запуска', default='Функция'),
        'arguments': field('Входные параметры', 'portal_contract', []),
        'returns': field('Выходные параметры', 'portal_contract', []),
    }, trigger=True, outputs={'event': 'event'}),
    'trigger.timer': definition('Именованный таймер', 'События', {'name': field('Имя таймера', default='timer')}, trigger=True, outputs={'event': 'event', 'value': 'any'}),
    'trigger.variable': definition('Триггер изменения переменной','События',{
        'name':field('Общая переменная','global_variable'),
    },trigger=True,outputs={'event':'event','value':'variable','previous':'variable'}),
    'trigger.api': definition('Изменение источника API', 'События', {'source_id': field('Источник API', 'source')}, trigger=True, outputs={'event': 'event', 'value': 'any'}),
    'trigger.camera': definition('Движение CamLAN', 'События', {'camera_id': field('Камера', 'camera')}, trigger=True, outputs={'event': 'event'}),
    'data.constant': definition('Значение', 'Данные', {'value_type': field('Тип', 'select', 'number', choices=VALUE_TYPES), 'value': field('Значение', 'json', 0)}, outputs={'value': 'declared'}, pure=True),
    'device.read': definition('Свойство устройства', 'Данные', DEVICE, outputs={'value': 'capability', 'available': 'boolean'}, pure=True),
    'api.read': definition('Значение API', 'Данные', {'source_id': field('Источник API', 'source')}, outputs={'value': 'any'}, pure=True),
    'event.value': definition('Поле события', 'Данные', {'path': field('Путь в событии', default='value')}, inputs={'event': 'event'}, outputs={'value': 'any'}, pure=True),
    'data.convert': definition('Преобразование', 'Данные', {'value_type': field('Тип', 'select', 'number', choices=VALUE_TYPES)}, inputs={'value': 'any'}, outputs={'value': 'declared'}, pure=True),
    'text.join': definition('Соединить текст','Текст',{
        'count':field('Частей','number',2,min=2,max=16),
        'separator':field('Разделитель','separator',''),
        'parts':field('Текст частей','text_parts',['','']),
        'decimals':field('Знаков после запятой','number',1,min=0,max=6),
    },outputs={'value':'string'},pure=True),
    'text.template': definition('Шаблон текста','Текст',{
        'count':field('Входов','number',2,min=1,max=16),
        'template':field('Шаблон: {1}, {2} и далее','multiline','ЦП: {1}% · ОЗУ: {2}%'),
        'decimals':field('Знаков после запятой','number',1,min=0,max=6),
    },outputs={'value':'string'},pure=True),
    'logic.compare': definition('Сравнение', 'Условия', {'operator': field('Сравнение', 'select', 'eq', choices=['eq','ne','gt','gte','lt','lte']), 'b': field('Правое значение', 'json', 0)}, inputs={'a':'any', 'b':'any'}, outputs={'value':'boolean'}, pure=True),
    'logic.range': definition('Диапазон', 'Условия', {'min': field('От', 'number', 0), 'max': field('До', 'number', 100)}, inputs={'value':'number'}, outputs={'value':'boolean'}, pure=True),
    'logic.and': definition('И', 'Условия', inputs={'a':'boolean','b':'boolean'}, outputs={'value':'boolean'}, pure=True),
    'logic.or': definition('ИЛИ', 'Условия', inputs={'a':'boolean','b':'boolean'}, outputs={'value':'boolean'}, pure=True),
    'logic.not': definition('НЕ', 'Условия', inputs={'value':'boolean'}, outputs={'value':'boolean'}, pure=True),
    'logic.known': definition('Данные получены', 'Условия', inputs={'value':'any'}, outputs={'value':'boolean'}, pure=True),
    'time.window': definition('Временное окно', 'Условия', {'start': field('Начало', default='22:00'), 'end': field('Конец', default='06:00'), 'days': field('Дни 0–6, понедельник–воскресенье', 'json', [0,1,2,3,4,5,6])}, outputs={'value':'boolean'}, pure=True),
    'data.math': definition('Вычисление', 'Данные', {'operator': field('Операция', 'select', 'add', choices=['add','sub','mul','div','min','max']), 'b': field('Второе число', 'number', 1)}, inputs={'a':'number','b':'number'}, outputs={'value':'number'}, pure=True),
    'random.number': definition('Случайное число','Данные',{
        'min':field('От','number',1),'max':field('До','number',10),
        'mode':field('Число','select','integer',choices=['integer','decimal']),
    },outputs={'value':'number'}),
    'random.chance': definition('Случайный шанс','Логика',{
        'percent':field('Вероятность, %','number',50,min=0,max=100),
    },outputs={'true':'control','false':'control','value':'boolean'}),
    'random.choice': definition('Случайный выбор','Логика',{
        'count':field('Веток','number',3,min=2,max=16),
    },outputs={'value':'number'}),
    'event.filter': definition('Фильтр событий','Условия',{
        'mode':field('Условия','select','all',choices=['all','any']),
        'rules':field('Параметры','event_rules',[{'path':'value','operator':'eq','value':True}]),
    },inputs={'event':'event'},outputs={'true':'control','false':'control','unknown':'control','event':'event','value':'boolean'}),
    'flow.throttle': definition('Ограничитель частоты','Логика',{
        'seconds':field('Не чаще одного сигнала за, с','number',5,min=0.1,max=86400),
    },inputs={'value':'any'},outputs={'value':'any','suppressed':'control','unknown':'control'}),
    'flow.sequence': definition('Детектор последовательности','Логика',{
        'value_type':field('Тип значения','select','string',choices=['string','number','boolean']),
        'steps':field('Последовательность','sequence_steps',['press','hold']),
        'seconds':field('Вся последовательность за, с','number',5,min=0.1,max=3600),
    },inputs={'value':'declared'},outputs={'matched':'control','pending':'control','reset':'control','unknown':'control','value':'number'}),
    'data.delta': definition('Изменение значения','Данные',{
        'threshold':field('Минимальное изменение','number',0,min=0),
    },inputs={'value':'number'},outputs={'unchanged':'control','initial':'control','unknown':'control',
        'value':'number','previous':'number','delta':'number','absolute':'number','changed':'boolean'}),
    'data.aggregate': definition('Минимум / Максимум / Среднее','Данные',{
        'count':field('Количество значений','number',2,min=2,max=16),
        'operation':field('Основной результат','select','mean',choices=['min','max','mean']),
    },outputs={'value':'number','min':'number','max':'number','mean':'number'},pure=True),
    'variable.get': definition('Читать переменную', 'Переменные', VARIABLE, outputs={'value':'variable'}, pure=True),
    'variable.set': definition('Записать переменную', 'Переменные', {**VARIABLE, 'value': field('Значение', 'json', 0)}, inputs={'value':'variable'}, outputs={'value':'variable'}),
    'variable.counter': definition('Счётчик', 'Переменные', {**VARIABLE, 'amount': field('Прибавить', 'number', 1)}, inputs={'amount':'number'}, outputs={'value':'number'}),
    'flow.branch': definition('Развилка', 'Логика', inputs={'condition':'boolean'}, outputs={'true':'control','false':'control','unknown':'control'}),
    'flow.switch': definition('Выбор ветки', 'Логика', {
        'value_type': field('Тип значения','select','string',choices=['string','number','boolean']),
        'cases': field('Варианты','switch_cases',[{'id':'case1','value':'Дома'},{'id':'case2','value':'Ушёл'},{'id':'case3','value':'Ночь'}]),
    }, inputs={'value':'declared'}, outputs={'default':'control','unknown':'control'}),
    'flow.hysteresis': definition('Гистерезис', 'Условия', {
        'low': field('Включить при ≤','number',20), 'high': field('Выключить при ≥','number',23),
        'initial': field('Начальное состояние','select','off',choices=['off','on']),
    }, inputs={'value':'number'}, outputs={'true':'control','false':'control','unchanged':'control','unknown':'control','value':'boolean'}),
    'flow.parallel': definition('Параллельные ветки', 'Логика'),
    'flow.repeater': definition('Повторитель', 'Логика', outputs=dict.fromkeys(REPEATER_OUTPUTS, 'control')),
    'flow.join': definition('Объединить ветки', 'Логика', {'mode': field('Дождаться', 'select', 'all', choices=['all','any'])}),
    'flow.repeat': definition('Ограниченный цикл', 'Логика', {'count': field('Повторений', 'number', 3, min=1, max=1000)}, inputs={'continue':'control'}, outputs={'body':'control','done':'control'}),
    'flow.delay': definition('Задержка', 'Логика', {'seconds': field('Секунд', 'number', 5, min=0, max=86400)}, inputs={'seconds':'number'}),
    'flow.debounce': definition('Антидребезг', 'Логика', {
        'seconds': field('Пауза после последнего сигнала, с','number',1,min=0.1,max=3600),
    }, inputs={'value':'any'}, outputs={'value':'any','suppressed':'control','unknown':'control'}),
    'flow.wait': definition('Дождаться условия', 'Логика', {'timeout': field('Тайм-аут, секунд', 'number', 60, min=1, max=86400), 'hold': field('Удерживать, секунд', 'number', 0, min=0, max=86400)}, inputs={'condition':'boolean'}, outputs={'timeout':'control','unknown':'control'}),
    'flow.event': definition('Дождаться события', 'Логика', {'name': field('Имя внешнего события', default='event'), 'timeout': field('Тайм-аут, секунд', 'number', 60, min=1, max=86400)}, outputs={'event':'event','value':'any','timeout':'control'}),
    'timer.set': definition('Запустить таймер', 'Логика', {'name': field('Имя таймера', default='timer'), 'seconds': field('Через, секунд', 'number', 60, min=0, max=86400), 'value': field('Данные', 'json', None)}, inputs={'seconds':'number','value':'any'}),
    'timer.cancel': definition('Отменить таймер', 'Логика', {'name': field('Имя таймера', default='timer')}),
    'device.command': definition('Команда устройству', 'Действия', {**DEVICE, 'value': field('Значение', 'json', True), 'timeout': field('Подтверждение, секунд', 'number', 5, min=3, max=30)}, inputs={'value':'capability'}, outputs={'result':'string','timeout':'control','unknown':'control'}),
    'device.toggle': definition('Переключить ВКЛ/ВЫКЛ', 'Действия', DEVICE, outputs={'result':'string','timeout':'control','unknown':'control'}),
    'scenario.set_enabled': definition('Управление сценариями', 'Действия', {
        'operation': field('Действие', 'select', 'enable', choices=['enable','disable','toggle']),
        'scenario_ids': field('Сценарии', 'scenarios', []),
    }),
    'scenario.call': definition('Запустить другой сценарий','Действия',{
        'scenario_id': field('Сценарий','scenario'),
        'entry_id': field('Точка запуска','scenario_entry'),
        'gesture': field('Нажатие','select','single',choices=list(DASHBOARD_PORTS)),
        'wait': field('Продолжить','select','completed',choices=['completed','started']),
        'timeout': field('Тайм-аут ожидания, с','number',300,min=1,max=86400),
        'value': field('Данные запуска','json',None),
    }, inputs={'value':'any'},outputs={'run_id':'string','result':'string','completed':'control','timeout':'control','unknown':'control','unavailable':'control'}),
    'scenario.return': definition('Вернуть результат', 'Межсценарный портал', {
        'entry_id': field('Вход сценария', 'function_entry'),
    }),
    'signal.send': definition('Отправить сигнал', 'Межсценарный портал', {
        'channel': field('Канал', 'signal_channel', 'home.signal'),
        'value_type': field('Тип данных', 'select', 'boolean', choices=PORTAL_TYPES),
        'delivery': field('Получатели', 'select', 'broadcast', choices=['one', 'broadcast']),
    }, inputs={'value': 'declared'}),
    'device.group': definition('Группа устройств','Действия',{
        'capability_id': field('Возможность','group_capability'),
        'device_ids': field('Устройства','device_group',[]),
        'value': field('Значение','json',False),
        'timeout': field('Подтверждение каждого устройства, с','number',5,min=3,max=30),
    },inputs={'value':'group_capability'},outputs={'result':'list','timeout':'control','unknown':'control'}),
    'device.snapshot': definition('Снимок состояний','Действия',{
        'name': field('Имя снимка (латиницей)', default='lights'),
        'mode': field('Действие','select','save',choices=['save','read','restore','restore_on']),
        'targets': field('Устройства и свойства','snapshot_targets',[]),
        'timeout': field('Подтверждение каждого устройства, с','number',5,min=3,max=30),
    },outputs={'states':'list','timeout':'control','unknown':'control'}),
    'action.wol': definition('Разбудить устройство', 'Действия', {'wol_target': field('Устройство WAKELAN','wake')}, outputs={'result':'string','unknown':'control'}),
    'action.alerts': definition('Отправить уведомление', 'Действия', {
        'server':field('VPS','relay','all',optional=True),
        'category':field('Категория (A–Z)','text','ALERT',optional=True),
        'level':field('Уровень','select','info',choices=['info','warning','danger','critical']),
        'text':field('Текст',default='Событие HomeLAN'),
    }, inputs={'text':'string'}, outputs={'result':'string','unknown':'control'}),
    'flow.stop': definition('Завершить ветку', 'Логика'),
    'flow.log': definition('Запись в журнал', 'Действия', {'text': field('Сообщение', default='Событие')}, inputs={'value':'any'}),
}

for _kind in ('flow.branch','flow.repeat','flow.repeater','flow.stop','flow.switch','flow.hysteresis','scenario.return',
              'trigger.dashboard_switch',
              'random.chance','random.choice','event.filter','flow.sequence'):
    NODES[_kind]['outputs'].pop('next',None)
NODES['flow.repeater']['outputs'].pop('error',None)
from .info_nodes import definitions as info_definitions
NODES.update(info_definitions(definition,field))
for _spec in NODES.values():
    _spec['param_order']=list(_spec['params'])
    if _spec['trigger']:
        _spec['outputs'].pop('error',None)


def defaults(kind):
    return {key: deepcopy(value['default']) for key, value in NODES[kind]['params'].items()}


def value_matches(kind, value):
    if kind == 'any': return True
    if kind == 'boolean': return type(value) is bool
    if kind == 'number': return type(value) in (int, float) and math.isfinite(value) and abs(value) <= 2**53
    if kind == 'object': return isinstance(value, dict)
    if kind == 'list': return isinstance(value, list)
    if kind == 'color':
        from ..colors import valid_hex
        return valid_hex(value)
    return isinstance(value, str)


def capability(config, node):
    device = find(config['devices'], node['params'].get('device_id'))
    return device, find(device['capabilities'], node['params'].get('capability_id'))


def published_scenarios(config, identities):
    if (not isinstance(identities,list) or not 1 <= len(identities) <= 64
            or not all(identifier(identity) for identity in identities)
            or len(set(identities)) != len(identities)):
        raise HomeError('Выберите от 1 до 64 разных сценариев')
    rows = [find(config['graphs'], identity) for identity in identities]
    if any(row['published'] is None for row in rows):
        raise HomeError('Сначала опубликуйте выбранные сценарии')
    return rows


def group_devices(config, params):
    identities = params['device_ids']
    if (not isinstance(identities,list) or not 1<=len(identities)<=64
            or not all(identifier(identity) for identity in identities) or len(set(identities))!=len(identities)):
        raise HomeError('Выберите от 1 до 64 разных устройств')
    devices = [find(config['devices'], identity) for identity in identities]
    for device in devices:
        cap=find(device['capabilities'],params['capability_id'])
        if not cap['writable'] or cap['event_only']:
            raise HomeError('Возможность недоступна для группового управления')
    return devices


def scenario_entry(config, params):
    row=published_scenarios(config,[params['scenario_id']])[0]
    entry=find(row['published']['nodes'],params['entry_id'])
    if entry['type'] not in {'trigger.manual','trigger.dashboard','trigger.call'}:
        raise HomeError('Выберите точку запуска сценария')
    port=DASHBOARD_PORTS[params['gesture']] if entry['type']=='trigger.dashboard' else 'next'
    if not any(edge['from']==entry['id'] and edge['out']==port and edge['kind']=='control' for edge in row['published']['edges']):
        raise HomeError('Выбранная точка запуска не подключена')
    return row,entry


def snapshot_targets(graph, node):
    params = node['params']
    source = node if params['mode'] == 'save' else next((
        item for item in graph['nodes'] if item['type'] == 'device.snapshot' and not item.get('muted')
        and item['params'].get('mode') == 'save' and item['params'].get('name') == params['name']
    ), None)
    if source is None:
        raise HomeError('Добавьте сохранение снимка с таким именем')
    targets = source['params'].get('targets')
    if (not isinstance(targets, list) or not 1 <= len(targets) <= 64
            or any(not isinstance(item, dict) or item.keys() != {'id', 'device_id', 'capability_id'}
                   or any(not identifier(value) for value in item.values()) or len(item['id']) > 64
                   for item in targets)
            or len({item['id'] for item in targets}) != len(targets)
            or len({(item['device_id'], item['capability_id']) for item in targets}) != len(targets)):
        raise HomeError('Выберите от 1 до 64 разных свойств')
    return targets


def function_entry(graph, identity):
    entry = find(graph['nodes'], identity)
    if entry['type'] != 'trigger.call':
        raise HomeError('Выберите вход сценария')
    return entry


def call_interface(entry):
    if entry['type'] != 'trigger.call':
        return None
    return {key: deepcopy(entry['params'][key]) for key in ('arguments', 'returns')}


def bound_interface(node, config, runtime):
    if runtime and 'interface' in node['params']:
        return node['params']['interface']
    try:
        _, entry = scenario_entry(config, node['params'])
    except HomeError:
        if not runtime:
            raise
        return None
    return call_interface(entry)


def portal_ports(node, graph, config, result, runtime):
    params = node['params']
    kind = node['type']
    if kind == 'trigger.call':
        result['outputs'].update({f'arg:{name}': value_type for name, value_type in contract(params['arguments']).items()})
    elif kind == 'scenario.return':
        entry = function_entry(graph, params['entry_id'])
        result['inputs'].update({f'ret:{name}': value_type for name, value_type in contract(entry['params']['returns']).items()})
    elif kind == 'scenario.call':
        interface = bound_interface(node, config, runtime)
        if interface is not None:
            result['inputs'].pop('value')
            result['inputs'].update({f'arg:{name}': value_type for name, value_type in contract(interface['arguments']).items()})
            if params['wait'] == 'completed':
                result['outputs'].update({f'ret:{name}': value_type for name, value_type in contract(interface['returns']).items()})
        if params['wait'] == 'started':
            result['outputs'].pop('completed')


def ports(node, graph, config, *, runtime=False):
    spec = NODES[node['type']]
    def resolve(kind):
        if kind == 'capability':
            _, cap = capability(config, node)
            return {'text':'string','enum': 'any' if any(type(v) is not str for v in cap.get('values', [])) else 'string','event':'any'}.get(cap['type'], cap['type'])
        if kind == 'declared': return node['params'].get('value_type', 'number')
        if kind == 'group_capability':
            device=group_devices(config,node['params'])[0]
            cap=find(device['capabilities'],node['params']['capability_id'])
            return {'text':'string','enum':'any'}.get(cap['type'],cap['type'])
        if kind == 'variable':
            return next((v['type'] for v in graph['variables'] if v['name'] == node['params'].get('name')), 'any')
        return kind
    result={side: {key:resolve(kind) for key,kind in spec[side].items()} for side in ('inputs','outputs')}
    if node['type']=='flow.switch':
        result['outputs'].update({case['id']:'control' for case in node['params']['cases']})
    if node['type']=='random.choice':
        result['outputs'].update({f'choice{index}':'control' for index in range(1,node['params']['count']+1)})
    if node['type']=='data.aggregate':
        result['inputs'].update({f'value{index}':'number' for index in range(1,node['params']['count']+1)})
    if node['type'] in {'text.join','text.template'}:
        result['inputs'].update({f'part{index}':'any' for index in range(1,node['params']['count']+1)})
    if node['type']=='device.snapshot':
        for target in snapshot_targets(graph, node):
            _, cap = capability(config, {'params':target})
            result['outputs']['state:'+target['id']] = {
                'text':'string',
                'enum':'any' if any(type(v) is not str for v in cap.get('values', [])) else 'string',
            }.get(cap['type'], cap['type'])
    if node['type']=='trigger.dashboard_switch':
        params=node['params']
        result['outputs'].update({dashboard_key_port(params['mode'],key,value):'control'
            for key in range(1,params['count']+1) for value in (True,False)})
    portal_ports(node, graph, config, result, runtime)
    return result


def validate_params(node, graph, config, *, runtime=False):
    spec, params = NODES[node['type']], node['params']
    internal = {'interface'} if runtime and node['type'] == 'scenario.call' else set()
    if set(params) - set(spec['params']) - internal: raise HomeError('Неизвестные параметры узла')
    for key, field in spec['params'].items():
        if key not in params:
            if field.get('optional'):
                continue
            raise HomeError('Заполните поле «'+field['label']+'»')
        value = params[key]
        if field['kind']=='number' and (not value_matches('number', value) or not field.get('min',-2**53) <= value <= field.get('max',2**53)):
            raise HomeError('Некорректное число «'+field['label']+'»')
        if field['kind']=='select' and value not in field['choices']: raise HomeError('Некорректный вариант')
        if field['kind'] in {'text','device','capability','source','camera','variable','wake','relay'} and (not isinstance(value,str) or not value.strip() or len(value)>(1000 if node['type']=='action.alerts' and key=='text' else 128)):
            raise HomeError('Заполните поле «'+field['label']+'»')
    kind = node['type']
    if kind in {'text.join','text.template'}:
        if type(params['count']) is not int or type(params['decimals']) is not int:
            raise HomeError('Количество входов и точность должны быть целыми числами')
        if kind=='text.join':
            if not isinstance(params['separator'],str) or len(params['separator'])>64:
                raise HomeError('Разделитель: до 64 символов')
            if not isinstance(params['parts'],list) or len(params['parts'])>16 or any(not isinstance(v,str) or len(v)>1000 for v in params['parts']):
                raise HomeError('Текст части: до 1000 символов, до 16 частей')
        else:
            if not isinstance(params['template'],str) or len(params['template'])>4000:
                raise HomeError('Шаблон: до 4000 символов')
            from .text_nodes import template_parts
            template_parts(params['template'],params['count'])
    if kind.startswith('infolan.'):
        for key in ('host','disk'):
            if key in params and (not isinstance(params[key],str) or not params[key].strip() or len(params[key])>256):
                raise HomeError('Выберите компьютер и нужный показатель InfoLAN')
        if 'gpu' in params and (not isinstance(params['gpu'],str) or not 1<=len(params['gpu'])<=2 or not params['gpu'].isascii()
                                or not params['gpu'].isdigit() or not 0<=int(params['gpu'])<16):
            raise HomeError('Выберите видеокарту InfoLAN')
    if kind=='trigger.dashboard_switch':
        room = params['room_id']
        if type(params['count']) is not int or (room != DASHBOARD_SCENARIOS and not identifier(room)):
            raise HomeError('Укажите размещение и количество клавиш')
        labels = params.get('labels', [])
        if not isinstance(labels, list) or len(labels) > MAX_DASHBOARD_KEYS or any(
            not isinstance(label, str) or len(label) > 64 for label in labels
        ):
            raise HomeError('Подпись клавиши должна быть строкой до 64 символов')
        if not runtime and room != DASHBOARD_SCENARIOS:
            find(config['rooms'],room)
    if kind=='scenario.set_enabled':
        published_scenarios(config,params['scenario_ids'])
    if kind=='scenario.call':
        if not runtime:
            scenario_entry(config,params)
        elif params.get('interface') is not None:
            interface = params['interface']
            if not isinstance(interface, dict) or interface.keys() != {'arguments', 'returns'}:
                raise HomeError('Некорректное объявление вызова')
            for declaration in interface.values():
                contract(declaration)
    if kind == 'trigger.call':
        contract(params['arguments'])
        contract(params['returns'])
    if kind == 'scenario.return':
        function_entry(graph, params['entry_id'])
    if kind in {'trigger.signal', 'signal.send'} and not identifier(params['channel']):
        raise HomeError('Укажите имя канала латиницей')
    if kind == 'trigger.signal':
        validate_receiver(params)
    if kind=='device.group':
        group_devices(config,params)
    if kind=='device.snapshot':
        if not identifier(params['name']):
            raise HomeError('Имя снимка должно быть латиницей')
        if params['mode'] == 'save' and sum(
            item['type'] == kind and not item.get('muted') and item['params'].get('mode') == 'save'
            and item['params'].get('name') == params['name'] for item in graph['nodes']
        ) > 1:
            raise HomeError('Для одного имени снимка нужна одна нода сохранения')
        for target in snapshot_targets(graph, node):
            _, cap = capability(config, {'params':target})
            if not cap['readable'] or not cap['writable'] or cap['event_only']:
                raise HomeError('Снимок требует доступного для чтения и управления свойства')
            if params['mode'] == 'restore_on' and cap['type'] != 'boolean':
                raise HomeError('Для восстановления только включённых нужны свойства ВКЛ/ВЫКЛ')
    if kind=='action.wol':
        from ..wake_on_lan import resolve
        resolve(params['wol_target'])
    if kind=='action.alerts':
        from ..alerts_config import notification
        notification(params['level'],params['text'])
        import re
        if not re.fullmatch(r'[A-Z]{1,8}',params.get('category','ALERT')):raise HomeError('Категория: 1–8 латинских заглавных букв')
    if kind in {'device.command','device.toggle','device.read','trigger.device'}:
        _, cap = capability(config,node)
        if kind=='device.read' and (not cap['readable'] or cap['event_only']): raise HomeError('Свойство недоступно для чтения')
        if kind in {'device.command','device.toggle'} and (not cap['writable'] or cap['event_only']): raise HomeError('Возможность недоступна для управления')
        if kind=='device.toggle' and (cap['type']!='boolean' or not cap['readable']): raise HomeError('Для переключения нужно читаемое ВКЛ/ВЫКЛ')
        if kind=='trigger.device' and ((params['mode']=='event') != cap['event_only']): raise HomeError('Выберите подходящий режим события')
    if kind in {'api.read','trigger.api'}: find(config['api_sources'],params['source_id'])
    if kind=='trigger.availability': find(config['devices'],params['device_id'])
    if kind=='trigger.camera':
        from camera_motion import camera_sources
        find(camera_sources(),params['camera_id'])
    if kind=='trigger.daily' or kind=='time.window':
        import re
        for key in (('time',) if kind=='trigger.daily' else ('start','end')):
            if not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]',params[key]): raise HomeError('Время должно быть ЧЧ:ММ')
        if kind=='time.window' and (not isinstance(params['days'],list) or not params['days'] or any(type(d) is not int or not 0<=d<=6 for d in params['days'])):
            raise HomeError('Укажите дни недели от 0 до 6')
    if kind.startswith('variable.') or kind=='trigger.variable':
        var = next((v for v in graph['variables'] if v['name']==params['name']),None)
        if not var: raise HomeError('Переменная не объявлена')
        if kind=='variable.counter' and var['type']!='number': raise HomeError('Счётчик требует числовую переменную')
        if kind=='trigger.variable' and var['scope']!='global':raise HomeError('Выберите переменную с хранением «Общее»')
    if kind=='flow.repeat' and type(params['count']) is not int: raise HomeError('Число повторений должно быть целым')
    if kind=='logic.range' and params['min']>params['max']: raise HomeError('Границы диапазона перепутаны')
    if kind=='data.constant' and not value_matches(params['value_type'],params['value']): raise HomeError('Значение не соответствует типу')
    if kind=='flow.hysteresis' and params['low']>=params['high']:
        raise HomeError('Нижний порог должен быть меньше верхнего')
    if kind=='random.number':
        if params['min']>params['max']:raise HomeError('Границы диапазона перепутаны')
        if params['mode']=='integer' and any(type(params[key]) is not int for key in ('min','max')):
            raise HomeError('Для целого числа укажите целые границы')
    if kind in {'random.choice','data.aggregate'} and type(params['count']) is not int:
        raise HomeError('Количество должно быть целым')
    if kind=='event.filter':
        validate_rules(params['rules'])
    if kind=='flow.sequence' and (not isinstance(params['steps'],list) or not 1<=len(params['steps'])<=16
            or any(not value_matches(params['value_type'],step) for step in params['steps'])):
        raise HomeError('Добавьте от 1 до 16 значений последовательности')
    if kind=='flow.switch':
        cases=params['cases']
        if not isinstance(cases,list) or not 1<=len(cases)<=16:
            raise HomeError('Добавьте от 1 до 16 вариантов')
        seen=set()
        for index,case in enumerate(cases):
            if (not isinstance(case,dict) or set(case)!={'id','value'}
                    or case['id'] not in {f'case{i}' for i in range(1,17)} or case['id'] in seen
                    or not value_matches(params['value_type'],case['value'])):
                raise HomeError('Проверьте варианты выбора ветки')
            if any(same_value(case['value'],previous['value']) for previous in cases[:index]):
                raise HomeError('Значения вариантов должны отличаться')
            seen.add(case['id'])
