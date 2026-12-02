"""Вычисление нод без побочных эффектов и отдельное состояние отсутствующих данных. eval и скрипты не используются."""
import json
import math
from copy import deepcopy
from .catalog import NODES, value_matches
from .storage import encode
from ..models import HomeError, same_value
from ..scenario_conditions import time_matches


def known(value): return {'status':'valid','value':deepcopy(value)}
def unknown(reason='Данных нет'): return {'status':'unknown','reason':reason}
def valid(value): return value.get('status')=='valid'


class Values:
    def __init__(self,engine,db,run,token):
        self.engine,self.db,self.run,self.token=engine,db,run,token
        self.graph=run['graph']
        self.nodes={n['id']:n for n in self.graph['nodes']}
        self.memo={}
        self.observations=None

    def input(self,node,port,fallback=None):
        edge=next((e for e in self.graph['edges'] if e['to']==node['id'] and e['in']==port and e['kind']!='control'),None)
        return self.output(edge['from'],edge['out']) if edge else known(fallback)

    def device(self,device_id):
        if self.observations is None:
            self.observations=self.run['devices'] if self.run['debug'] else {d['id']:d for d in self.engine.core.snapshot()['devices']}
        return self.observations.get(device_id)

    def variable(self,name,new=None,write=False):
        var=next(v for v in self.graph['variables'] if v['name']==name)
        key=('global:' if var['scope']=='global' else self.run['graph_id']+':')+name
        if write and not value_matches(var['type'],new): raise HomeError('Значение переменной имеет другой тип')
        if var['scope']=='run' or self.run['debug']:
            local=self.run['variables']
            if write: local[key]=deepcopy(new)
            return deepcopy(local.get(key,var['initial']))
        row=self.db.execute('SELECT type,value FROM variables WHERE key=?',(key,)).fetchone()
        if row and row['type']!=var['type']: raise HomeError('Тип сохранённой переменной изменился')
        if write:
            previous=json.loads(row['value']) if row else deepcopy(var['initial'])
            if var['scope']=='global' and not same_value(previous,new):
                self.engine.variable_event(self.db,self.run,self.token,name,var['type'],previous,new)
            self.db.execute('INSERT INTO variables(key,type,value) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                            (key,var['type'],encode(new)))
            return deepcopy(new)
        return json.loads(row['value']) if row else deepcopy(var['initial'])

    def output(self,node_id,port):
        if node_id in self.token['values']: return self.token['values'][node_id].get(port,unknown())
        if node_id in self.memo: return self.memo[node_id].get(port,unknown())
        node=self.nodes[node_id]
        if not NODES[node['type']]['pure']: return unknown('Этот узел ещё не выполнен')
        result=self.evaluate(node)
        self.memo[node_id]=result
        signature=encode(result)
        if self.token.setdefault('pure_trace',{}).get(node_id)!=signature:
            self.token['pure_trace'][node_id]=signature
            from .storage import Journal
            Journal.trace(self.db,self.run,node_id,'evaluated',{'values':result})
        return result.get(port,unknown())

    def evaluate(self,node):
        kind,p=node['type'],node['params']
        get=lambda key,default=None:self.input(node,key,p.get(key,default))
        if kind in {'text.join','text.template'}:
            from .text_nodes import compose
            return compose(kind,p,get)
        if kind.startswith('infolan.'):
            from .info_nodes import evaluate
            account=None
            if self.run['actor']!='home_automation':
                from common_config import load_named_config
                from account_auth import can_access_service
                account=load_named_config('hub_accounts')['users'].get(self.run['actor'])
                if not account or not can_access_service(account,'infolan'):
                    return {key:(known(False) if key=='available' else unknown('Нет доступа к InfoLAN')) for key in NODES[kind]['outputs']}
            if not hasattr(self,'info_data'):
                from info_telemetry import configuration
                self.info_data={} if self.run['debug'] else self.engine.info_snapshot()
                self.info_config=configuration()
            config=self.info_config
            if account is not None:
                from account_access_rules import info_client_allowed
                config={**config, 'clients': {host: row for host,row in config['clients'].items()
                                             if info_client_allowed(account,host)}}
            return evaluate(kind,p,self.run,data=self.info_data,config=config)
        if kind=='data.constant': return {'value':known(p['value'])}
        if kind=='variable.get': return {'value':known(self.variable(p['name']))}
        if kind=='data.aggregate':
            items=[get(f'value{index}') for index in range(1,p['count']+1)]
            missing=next((item for item in items if not valid(item)),None)
            if missing is not None:return {key:deepcopy(missing) for key in ('value','min','max','mean')}
            numbers=[item['value'] for item in items]
            if any(not value_matches('number',number) for number in numbers):
                raise HomeError('Для расчёта нужны числа')
            results={'min':min(numbers),'max':max(numbers),'mean':math.fsum(numbers)/len(numbers)}
            return {key:known(value) for key,value in {**results,'value':results[p['operation']]}.items()}
        if kind=='device.read':
            d=self.device(p['device_id']);cap=p['capability_id']
            fresh=bool(d and d['availability']=='online' and d.get('state_fresh',{}).get(cap))
            result=known(d['state'].get(cap)) if fresh else unknown('Нет свежего состояния устройства')
            if fresh: result.update(observed_at=d.get('field_times',{}).get(cap),source=p['device_id'])
            return {'value':result,'available':known(fresh)}
        if kind=='api.read':
            value=self.run.get('api',{}).get(p['source_id']) if self.run['debug'] else self.engine.core.api_sources.value(p['source_id'])
            return {'value':unknown() if value is None else known(value)}
        if kind=='time.window': return {'value':known(time_matches(p,self.run['now']))}
        if kind=='logic.known': return {'value':known(valid(get('value')))}
        if kind in {'logic.and','logic.or'}:
            a,b=get('a'),get('b')
            if any(valid(v) and type(v['value']) is not bool for v in (a,b)): raise HomeError('Логика требует ВКЛ/ВЫКЛ')
            dominant=False if kind=='logic.and' else True
            if any(valid(v) and v['value'] is dominant for v in (a,b)): return {'value':known(dominant)}
            if not all(valid(v) for v in (a,b)): return {'value':unknown()}
            if any(type(v['value']) is not bool for v in (a,b)): raise HomeError('Логика требует ВКЛ/ВЫКЛ')
            return {'value':known(not dominant)}
        if kind in {'logic.compare','data.math'}:
            a,b=get('a'),get('b')
            if not valid(a) or not valid(b): return {'value':unknown()}
            a,b=a['value'],b['value'];op=p['operator']
            if kind=='logic.compare':
                if op in {'eq','ne'}: result=same_value(a,b) if op=='eq' else not same_value(a,b)
                else:
                    if not value_matches('number',a) or not value_matches('number',b): raise HomeError('Сравнение больше/меньше требует чисел')
                    result={'gt':a>b,'gte':a>=b,'lt':a<b,'lte':a<=b}[op]
            else:
                if not value_matches('number',a) or not value_matches('number',b): raise HomeError('Вычисление требует чисел')
                if op=='div' and b==0: raise HomeError('Деление на ноль')
                result={'add':lambda:a+b,'sub':lambda:a-b,'mul':lambda:a*b,'div':lambda:a/b,'min':lambda:min(a,b),'max':lambda:max(a,b)}[op]()
                if not value_matches('number',result): raise HomeError('Число вне допустимого диапазона')
            return {'value':known(result)}
        value=get('event' if kind=='event.value' else 'value')
        if not valid(value): return {'value':value}
        raw=value['value']
        if kind=='logic.not':
            if type(raw) is not bool: raise HomeError('НЕ требует ВКЛ/ВЫКЛ')
            raw=not raw
        elif kind=='logic.range':
            if not value_matches('number',raw): raise HomeError('Диапазон требует числа')
            raw=p['min']<=raw<=p['max']
        elif kind=='event.value':
            for part in p['path'].split('.'):
                if not isinstance(raw,dict) or part not in raw: return {'value':unknown('В событии нет поля '+p['path'])}
                raw=raw[part]
        elif kind=='data.convert':
            target=p['value_type']
            try:
                if target=='number':
                    if type(raw) is bool: raise ValueError()
                    raw=float(raw)
                elif target=='string': raw=str(raw)
                elif target=='boolean':
                    if type(raw) is str and raw in {'true','false'}: raw=raw=='true'
                    elif type(raw) is not bool: raise ValueError()
                elif target in {'object','list'} and isinstance(raw,str): raw=json.loads(raw)
            except (ValueError,TypeError,OverflowError) as error: raise HomeError('Не удалось преобразовать значение') from error
            if not value_matches(target,raw): raise HomeError('Значение не соответствует выбранному типу')
        else: raise HomeError('Неизвестная операция данных')
        return {'value':known(raw)}
