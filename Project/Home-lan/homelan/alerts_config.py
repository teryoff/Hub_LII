"""Записи шунта сохраняются через общую транзакцию документов HomeLAN."""
from copy import deepcopy
import ipaddress
import re
from uuid import uuid4
from common_config import load_named_config, update_named_config, PROJECT_ROOT
from .models import HomeError

ARCHIVE = PROJECT_ROOT / 'Offline/homealerts/homealerts.tar.gz'
LEVELS = {'info','warning','danger','critical'}

def host(value):
    if not isinstance(value,str) or len(value)>253:
        raise HomeError('Укажите IP или домен VPS без протокола и пути')
    try:
        address=ipaddress.ip_address(value)
        if not address.is_global:raise HomeError('Нужен публичный адрес VPS')
        value=str(address)
    except ValueError:
        if not re.fullmatch(r'(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}',value):
            raise HomeError('Укажите публичный IP или домен VPS')
    return value.lower()

def notification(level,text):
    if level not in LEVELS or not isinstance(text,str) or not text.strip() or len(text)>1000 or any(not c.isprintable() and c!='\n' for c in text):
        raise HomeError('Выберите уровень и текст до 1000 символов')
    return text.strip()

def records():
    return load_named_config('homelan_secrets')['alerts']['servers']

def get(identity):
    row=next((s for s in records() if s['id']==identity),None)
    if not row:raise HomeError('VPS не найден','NOT_FOUND',404)
    return row

def public(row):
    return {k:deepcopy(row[k]) for k in ('id','name','host','port','enabled','installed','ssh_fingerprint')}|{'has_identity':bool(row['ca'])}

def save(data,identity=None):
    if not isinstance(data,dict) or set(data)-{'name','host','port','enabled'}:
        raise HomeError('Некорректные поля VPS')
    result={}
    def change(doc):
        rows=doc['alerts']['servers']
        row=next((r for r in rows if r['id']==identity),None) if identity else None
        if identity and not row:raise HomeError('VPS не найден','NOT_FOUND',404)
        if row is None:
            if len(rows)>=8:raise HomeError('Можно добавить до 8 VPS')
            row={'id':uuid4().hex,'name':'VPS','host':'','port':8443,'enabled':False,'installed':False,'ssh_fingerprint':''}
            from schemas.home_alerts import SERVER
            from schemas.fields import complete
            from pathlib import Path
            row=complete(row|{'host':host(data.get('host',''))},SERVER,Path('homelan_secrets.json'))
            rows.append(row)
        for key,value in data.items():
            if key=='name' and (not isinstance(value,str) or not value.strip() or len(value)>120 or not value.isprintable()):raise HomeError('Введите название до 120 символов')
            if key=='host':
                value=host(value)
                if row['installed'] and value!=row['host']:raise HomeError('Для нового адреса добавьте отдельный VPS')
            if key=='port' and (type(value) is not int or not 1<=value<=65535):raise HomeError('Некорректный порт')
            if key=='enabled' and type(value) is not bool:raise HomeError('Некорректное включение')
            row[key]=value
        if row['enabled'] and not row['installed']:raise HomeError('Сначала установите шунт')
        if any(other['id']!=row['id'] and (other['host'],other['port'])==(row['host'],row['port']) for other in rows):
            raise HomeError('Этот VPS и порт уже добавлены')
        result.update(row)
    update_named_config('homelan_secrets',change)
    return public(result)

def update(identity,changes):
    def change(doc):
        row=next((r for r in doc['alerts']['servers'] if r['id']==identity),None)
        if not row:raise HomeError('VPS удалён','NOT_FOUND',404)
        row.update(changes)
    update_named_config('homelan_secrets',change)

def remove(identity):
    def change(doc):
        rows=doc['alerts']['servers']
        if not any(r['id']==identity for r in rows):raise HomeError('VPS не найден','NOT_FOUND',404)
        rows[:]=[r for r in rows if r['id']!=identity]
    update_named_config('homelan_secrets',change)
