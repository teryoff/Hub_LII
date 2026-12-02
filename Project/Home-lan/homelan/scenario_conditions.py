"""Деревья И/ИЛИ с ограничениями и интервалы удержания по монотонным часам на свежих показаниях."""
from datetime import datetime, timedelta
from threading import RLock

from schemas.home_scenarios import leaves
from .scenario_store import version


def time_matches(condition, timestamp):
    now=datetime.fromtimestamp(timestamp)
    minute=now.strftime('%H:%M')
    start,end=condition['start'],condition['end']
    day=now.weekday()
    if start==end:return day in condition['days']
    if start<end:return day in condition['days'] and start<=minute<end
    if minute>=start:return day in condition['days']
    return (now-timedelta(days=1)).weekday() in condition['days'] and minute<end


def combine(results, mode):
    results=list(results)
    if not results:return True
    if mode=='any':
        if True in results:return True
        return None if None in results else False
    if False in results:return False
    return None if None in results else True


def held(conditions):
    return any(c.get('for_seconds',0) or c.get('type')=='group' and held(c['conditions']) for c in conditions)


class Conditions:
    def __init__(self,engine):
        self.engine=engine
        self.since={}
        self.lock=RLock()

    def evaluate(self,scenario):
        if not scenario['conditions']:return True
        with self.lock:return self._evaluate(scenario)

    def _evaluate(self,scenario,devices=None):
        from .scenarios import matches
        engine=self.engine
        if devices is None:devices={d['id']:d for d in engine.core.snapshot()['devices']}
        digest=version(scenario)
        def evaluate(condition,path):
            kind=condition.get('type')
            if kind=='group':
                value=combine((evaluate(c,(*path,i)) for i,c in enumerate(condition['conditions'])),condition.get('mode','all'))
            elif kind=='time':value=time_matches(condition,engine.core.clock())
            elif 'source_id' in condition:
                value=matches(engine.core.api_sources.value(condition['source_id']),condition['operator'],condition['value'])
            else:
                device=devices.get(condition['device_id'])
                value=False
                if device and device['availability']=='online' and device.get('state_fresh',{}).get(condition['capability_id']):
                    cap=next((c for c in device['capabilities'] if c['id']==condition['capability_id']),None)
                    value=matches(device['state'].get(condition['capability_id']),condition['operator'],condition['value'],cap)
            key=(scenario['id'],digest,path)
            if value is not True:
                self.since.pop(key,None)
                return value
            hold=condition.get('for_seconds',0)
            if not hold:return True
            started=self.since.setdefault(key,engine.timer())
            return True if engine.timer()-started>=hold else None
        return combine((evaluate(c,(i,)) for i,c in enumerate(scenario['conditions'])),scenario.get('conditions_mode','all'))

    def track(self,scenarios):
        tracked=[s for s in scenarios if s['enabled'] and held(s['conditions'])]
        if tracked:
            with self.lock:
                devices={d['id']:d for d in self.engine.core.snapshot()['devices']}
                for scenario in tracked:self._evaluate(scenario,devices)

    def changed(self,device_id,state,scenarios,availability='online'):
        # Не пропускаем переход в false и обратно в true между тактами движка.
        self._reset(scenarios,lambda c:c.get('device_id')==device_id and (availability!='online' or
                    c.get('capability_id') in state))

    def _reset(self,scenarios,predicate):
        affected=[s for s in scenarios if s['enabled'] and held(s['conditions']) and any(predicate(c) for c in leaves(s['conditions']))]
        if affected:
            # Повторно проверяем родительские условия. Ложное листовое условие не сбрасывает удержание группы ИЛИ,
            # если другой элемент всё ещё оставляет группу истинной.
            with self.lock:
                devices={d['id']:d for d in self.engine.core.snapshot()['devices']}
                for scenario in affected:self._evaluate(scenario,devices)

    def prune(self,scenarios):
        active={(s['id'],version(s)) for s in scenarios if s['enabled']}
        with self.lock:self.since={k:v for k,v in self.since.items() if k[:2] in active}

    def changed_api(self,source_id,value,scenarios):
        from .scenarios import matches
        self._reset(scenarios,lambda c:c.get('source_id')==source_id and
                    not matches(value,c.get('operator','eq'),c['value']))

    def invalidate(self,device_ids=None):
        if device_ids is None:
            with self.lock:self.since.clear()
        else:self._reset(self.engine.core.store.config()['scenarios'],lambda c:c.get('device_id') in device_ids)
