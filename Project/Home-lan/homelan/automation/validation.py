"""Компилируем графы с ограничениями и отклоняем неоднозначные или несовместимые связи."""
import re
from schemas.home_graphs import graph_shape
from .catalog import NODES, bound_interface, ports, validate_params, value_matches, capability, published_scenarios, group_devices
from ..models import HomeError, validate_value

DEFAULT_POLICY = dict(timeout=3600, max_steps=10000, max_parallel=8, cooldown=2)


def active_graph(graph):
    nodes = {node['id']: node for node in graph['nodes'] if not node.get('muted')}
    blocked = set()
    while True:
        control, inputs = {}, {}
        for edge in graph['edges']:
            source, target = edge['from'], edge['to']
            if source not in nodes or target not in nodes or source in blocked or target in blocked:
                continue
            if edge['kind'] == 'control':
                control.setdefault(source, []).append(target)
            else:
                inputs.setdefault(target, []).append(source)
        starts = [identity for identity in control if NODES.get(nodes[identity]['type'], {}).get('trigger')]
        active = set(starts)
        pending = list(starts)
        while pending:
            for target in control.get(pending.pop(), ()):
                if target not in active:
                    active.add(target)
                    pending.append(target)
        pending = list(active)
        while pending:
            for source in inputs.get(pending.pop(), ()):
                if source not in active and NODES.get(nodes[source]['type'], {}).get('pure'):
                    active.add(source)
                    pending.append(source)
        # Подключённый вход не должен самопроизвольно переключаться на запасное значение из настроек.
        missing = {edge['to'] for edge in graph['edges'] if edge['kind'] != 'control'
                   and edge['to'] in active and edge['from'] not in active}
        if not missing:
            return {**graph, 'nodes': [node for node in graph['nodes'] if node['id'] in active],
                    'edges': [edge for edge in graph['edges'] if edge['from'] in active and edge['to'] in active]}
        blocked.update(missing)


def inspect_graph(graph, config, *, runtime=False):
    try:
        graph_shape(graph)
    except (ValueError, KeyError, TypeError) as error:
        return None, [dict(node='', message=str(error))]
    active = active_graph(graph)
    return active, _issues(active, config, runtime=runtime)


def issues(graph, config):
    return inspect_graph(graph, config)[1]


def _issues(graph, config, *, require_connected=True, runtime=False):
    result = []
    variables = set()
    for var in graph['variables']:
        if (not isinstance(var,dict) or set(var)!={'name','type','scope','initial'}
                or not re.fullmatch(r'[^\W_][\w.:-]{0,127}',var['name'])
                or var['name'] in variables or var['type'] not in {'boolean','number','string','color','object','list'}
                or var['scope'] not in {'run','scenario','global'} or not value_matches(var['type'],var['initial'])):
            result.append(dict(node='',message='Проверьте объявления переменных'))
        else: variables.add(var['name'])
    policy = graph.get('policy', {})
    if not isinstance(policy,dict) or set(policy)-set(DEFAULT_POLICY):
        result.append(dict(node='',message='Некорректные ограничения сценария'))
    else:
        for key, low, high in [('timeout',1,86400),('max_steps',1,100000),('max_parallel',1,32),('cooldown',0,3600)]:
            value=policy.get(key,DEFAULT_POLICY[key])
            if type(value) is not int or not low<=value<=high:
                result.append(dict(node='',message='Некорректное ограничение '+key))
    nodes={n['id']:n for n in graph['nodes']}
    signatures={}
    for node in nodes.values():
        try:
            if node['type'] not in NODES: raise HomeError('Неизвестный тип узла')
            validate_params(node,graph,config,runtime=runtime)
            signatures[node['id']]=ports(node,graph,config,runtime=runtime)
        except (HomeError,ValueError,KeyError,TypeError) as error:
            result.append(dict(node=node['id'],message=str(error)))
    incoming=set()
    connections=set()
    adjacency={key:[] for key in nodes}
    for edge in graph['edges']:
        identity=(edge['from'],edge['out'],edge['to'],edge['in'],edge['kind'])
        if identity in connections:result.append(dict(node=edge['to'],message='Соединение продублировано'))
        connections.add(identity)
        source,target=signatures.get(edge['from']),signatures.get(edge['to'])
        if not source or not target: continue
        out_type=source['outputs'].get(edge['out']); in_type=target['inputs'].get(edge['in'])
        if not out_type or not in_type:
            result.append(dict(node=edge['to'],message='Порт не существует'));continue
        expected='control' if out_type=='control' else 'event' if out_type=='event' else 'data'
        if edge['kind']!=expected or (expected in {'control','event'} and in_type!=out_type) or (expected=='data' and in_type in {'control','event'}):
            result.append(dict(node=edge['to'],message='Несовместимые виды портов'));continue
        if edge['kind']=='data' and in_type!=out_type and 'any' not in {in_type,out_type}:
            result.append(dict(node=edge['to'],message='Несовместимые типы данных'))
        key=(edge['to'],edge['in'])
        if edge['kind']!='control' and key in incoming:
            result.append(dict(node=edge['to'],message='На входе данных допускается одна связь'))
        incoming.add(key)
        if not (edge['kind']=='control' and nodes[edge['to']]['type']=='flow.repeat' and edge['in']=='continue'):
            adjacency[edge['from']].append(edge['to'])
    colors={}
    def visit(key):
        if colors.get(key)==1: return False
        if colors.get(key)==2: return True
        colors[key]=1
        if not all(visit(child) for child in adjacency[key]): return False
        colors[key]=2
        return True
    if not all(visit(key) for key in nodes): result.append(dict(node='',message='Цикл разрешён только через вход «continue» ограниченного цикла'))
    triggers=[n for n in nodes.values() if NODES.get(n['type'],{}).get('trigger')]
    required={'flow.branch':['condition'],'flow.wait':['condition'],'logic.and':['a','b'],'logic.or':['a','b'],
              'logic.not':['value'],'logic.known':['value'],'logic.range':['value'],'data.convert':['value'],
              'logic.compare':['a'],'data.math':['a'],'event.value':['event'],
              'flow.switch':['value'],'flow.hysteresis':['value'],'flow.sequence':['value'],
              'data.delta':['value'],'event.filter':['event'],'signal.send':['value']}
    for node in nodes.values():
        if node['type']=='flow.repeat' and not any(e['to']==node['id'] and e['in']=='in' and e['kind']=='control' for e in graph['edges']):
            result.append(dict(node=node['id'],message='Подключите вход начала цикла'))
        keys=required.get(node['type'],[])
        if node['type']=='data.aggregate' and type(node['params'].get('count')) is int:
            keys=[f'value{index}' for index in range(1,min(16,node['params']['count'])+1)]
        if node['type'] in {'scenario.call', 'scenario.return'} and node['id'] in signatures:
            keys = [key for key in signatures[node['id']]['inputs'] if key.startswith(('arg:', 'ret:'))]
        for key in keys:
            if (node['id'],key) not in incoming: result.append(dict(node=node['id'],message='Не подключён вход '+key))
        try:
            if node['type']=='device.command' and (node['id'],'value') not in incoming:
                validate_value(capability(config,node)[1],node['params']['value'])
            if node['type']=='device.group' and (node['id'],'value') not in incoming:
                for device in group_devices(config,node['params']):
                    cap=next(cap for cap in device['capabilities'] if cap['id']==node['params']['capability_id'])
                    validate_value(cap,node['params']['value'])
            if node['type']=='variable.set' and (node['id'],'value') not in incoming:
                var=next(v for v in graph['variables'] if v['name']==node['params']['name'])
                if not value_matches(var['type'],node['params']['value']): raise HomeError('Неверный тип переменной')
        except (HomeError,KeyError,StopIteration) as error:
            result.append(dict(node=node['id'],message=str(error) or 'Проверьте значение'))
    if not require_connected:
        return result
    reachable=set(n['id'] for n in triggers)
    pending=list(reachable)
    while pending:
        key=pending.pop()
        for edge in graph['edges']:
            if edge['kind']=='control' and edge['from']==key and edge['to'] not in reachable:
                reachable.add(edge['to']);pending.append(edge['to'])
    for node in nodes.values():
        if not NODES.get(node['type'],{}).get('pure') and node['id'] not in reachable:
            result.append(dict(node=node['id'],message='Узел не связан с причиной запуска'))
    for node in triggers:
        if not any(e['from']==node['id'] and e['kind']=='control' for e in graph['edges']):
            result.append(dict(node=node['id'],message='Подключите действие к причине запуска'))
    return result


def validate(graph, config, *, runtime=False, bind_calls=False):
    active, errors=inspect_graph(graph,config,runtime=runtime)
    if errors: raise HomeError(errors[0]['message'],'INVALID_GRAPH',400)
    if bind_calls:
        active['nodes'] = [
            {**node, 'params': {**node['params'], 'interface': bound_interface(node, config, runtime)}}
            if node['type'] == 'scenario.call' else node for node in active['nodes']
        ]
        try:
            graph_shape(active)
        except ValueError as error:
            raise HomeError(str(error), 'INVALID_GRAPH', 400) from error
    return active


def node_issues(graph, config):
    graph_shape(graph)
    return _issues(graph, config, require_connected=False)


def set_scenarios_enabled(config, identities, enabled: bool | None, *, revision=None, source=None, dry_run=False):
    """Задаём указанное состояние. Когда enabled равен None, инвертируем состояние каждой опубликованной версии."""
    targets = published_scenarios(config, identities)
    if source in identities:
        raise HomeError('Выберите другие сценарии')
    if revision is not None and targets[0]['revision'] != revision:
        raise HomeError('Сценарий изменён в другом окне. Откройте его заново','CONFLICT',409)
    changes = []
    for row in targets:
        current = row['published']['enabled']
        desired = not current if enabled is None else enabled
        if desired == current:
            continue
        if desired:
            try:
                validate(row['published'], config, runtime=True)
            except HomeError as error:
                raise HomeError(f'{row["published"]["name"]}: {error}',error.code,error.status) from error
        changes.append((row, desired))
    if not dry_run:
        for row, desired in changes:
            row['published']['enabled'] = row['draft']['enabled'] = desired
    return [row['id'] for row, _ in changes]
