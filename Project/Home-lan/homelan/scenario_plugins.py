"""Исполняется только установленный доверенный код Python. Пути импорта, загрузка кода и eval из JSON не поддерживаются."""
from copy import deepcopy
from .models import HomeError
from .scenario_store import device_cap


class Plugins(dict):
    def register(self,name,handler):
        if not isinstance(name,str) or not name or len(name)>64 or not callable(handler) or name in self:
            raise ValueError('Invalid or duplicate installed scenario plugin')
        self[name]=handler

    def expand(self,action,snapshot,config):
        handler=self.get(action['name'])
        if not handler:raise HomeError('Расширение сценария не установлено')
        commands=handler(deepcopy(snapshot),deepcopy(action['arguments']))
        if not isinstance(commands,list) or len(commands)>16:raise HomeError('Некорректный результат расширения')
        result=[]
        for command in commands:
            if not isinstance(command,dict) or set(command)!={'device_id','capability_id','value'}:
                raise HomeError('Расширение может возвращать только команды устройствам')
            if command['device_id'] not in action['targets']:raise HomeError('Расширение вышло за разрешённые устройства')
            device_cap(config,command,write=True)
            result.append(dict(deepcopy(command),type='command'))
        return result
