"""Сборка текста с ограничениями. Поддерживаются числовые подстановки без выражений."""
import json
import math
from string import Formatter
from ..models import HomeError


def template_parts(text,count):
    try:parts=list(Formatter().parse(text))
    except ValueError as error:raise HomeError('Проверьте скобки в шаблоне') from error
    for _,name,spec,conversion in parts:
        if name is not None and (not name.isascii() or not name.isdigit() or not 1<=int(name)<=count or spec or conversion):
            raise HomeError('В шаблоне допустимы только номера входов: {1}, {2} и далее')
    return parts


def stringify(value,decimals):
    if type(value) is bool:return 'Включено' if value else 'Выключено'
    if value is None:return ''
    if type(value) in (int,float):
        if not math.isfinite(value):raise HomeError('Некорректное число для текста')
        if type(value) is int:return str(value)
        return f'{value:.{decimals}f}'.rstrip('0').rstrip('.') if decimals else f'{value:.0f}'
    if isinstance(value,str):return value
    return json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(',',':'))


def compose(kind,params,get):
    from .values import known,unknown,valid
    count=params['count'];decimals=params['decimals']
    def part(index):
        fallback=params.get('parts',[])
        value=get('part'+str(index),fallback[index-1] if index<=len(fallback) else None)
        if not valid(value):return None,value
        if value['value'] is None and kind=='text.template':return None,unknown('Нет значения для входа '+str(index))
        return stringify(value['value'],decimals),None
    if kind=='text.join':
        values=[]
        for index in range(1,count+1):
            text,error=part(index)
            if error:return {'value':error}
            values.append(text)
        text=params['separator'].join(values)
    else:
        values=[]
        for literal,name,_,_ in template_parts(params['template'],count):
            values.append(literal)
            if name is not None:
                text,error=part(int(name))
                if error:return {'value':error}
                values.append(text)
        text=''.join(values)
    if len(text)>8192:raise HomeError('Результат текста длиннее 8192 символов')
    return {'value':known(text)}
