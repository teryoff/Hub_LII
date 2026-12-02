"""Авторизация HomeLAN HTTP v1. Ключи не передаются по HTTP на устройстве.

Перед каждой операцией устройство выдаёт краткоживущий одноразовый вызов.
Ответ привязан к запросу и новому случайному числу клиента. Прошивка должна атомарно погасить
вызов до исполнения и отфильтровать повторные идентификаторы команд.
"""
import hashlib
import hmac
from http.client import HTTPException
import json
import re
from secrets import token_hex
from time import monotonic
import urllib.error
import urllib.request

from schemas.home import lan_address
from home_ports import RETIRED_HTTP_PORTS
from ..models import HomeError

PREFIX = '/homelan/v1'
LIMIT = 65536


def key_valid(value):
    return isinstance(value,str) and bool(re.fullmatch(r'[0-9a-fA-F]{64}',value))


def encode(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf-8')


def signature(key, direction, method, path, challenge, nonce, body):
    message='\n'.join((direction,method,path,challenge,nonce,hashlib.sha256(body).hexdigest())).encode('ascii')
    return hmac.new(bytes.fromhex(key),message,hashlib.sha256).hexdigest()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None


class LANTransport:
    def __init__(self, opener=None):
        self.opener=opener or urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())

    def exchange(self, endpoint, key, action, payload=None, *, timeout=2):
        if not lan_address(endpoint.get('host','')) or type(endpoint.get('port')) is not int or not 1<=endpoint['port']<=65535:
            raise HomeError('Укажите локальный IPv4-адрес и порт устройства')
        if endpoint['port'] in RETIRED_HTTP_PORTS:
            raise HomeError('Прежний порт устройства больше не используется. Обновите прошивку/панель и укажите порт 667.')
        if not key_valid(key) or action not in {'describe','state','command'}:
            raise HomeError('Некорректный ключ или действие LAN')
        base=f"http://{endpoint['host']}:{endpoint['port']}{PREFIX}"
        opener=self.opener
        deadline=monotonic()+timeout*2
        def read(request):
            remaining=deadline-monotonic()
            if remaining<=0:raise TimeoutError('LAN deadline')
            with opener.open(request,timeout=min(timeout,remaining)) as response:
                if response.status!=200:
                    raise HomeError('Устройство отклонило запрос','LAN_UNAVAILABLE',502)
                data=b''
                while True:
                    if monotonic()>deadline:raise TimeoutError('LAN deadline')
                    chunk=response.read1(min(8192,LIMIT+1-len(data)))
                    data+=chunk
                    if len(data)>LIMIT:
                        raise HomeError('Слишком большой ответ устройства','LAN_PROTOCOL',502)
                    if not chunk:break
                return data,response.headers
        try:
            raw,_=read(urllib.request.Request(base+'/challenge'))
            challenge=json.loads(raw)['challenge']
            if not isinstance(challenge,str) or not re.fullmatch(r'[0-9a-f]{64}',challenge):
                raise ValueError('challenge')
            method='POST' if action=='command' else 'GET'
            path=PREFIX+'/'+action
            nonce=token_hex(32)
            body=encode(payload) if payload is not None else b''
            headers={'Content-Type':'application/json','X-Home-Challenge':challenge,'X-Home-Nonce':nonce,
                     'X-Home-Signature':signature(key,'request',method,path,challenge,nonce,body)}
            raw,response_headers=read(urllib.request.Request(base+'/'+action,
                data=body if payload is not None else None,headers=headers,method=method))
            expected=signature(key,'response',method,path,challenge,nonce,raw)
            if not hmac.compare_digest(expected,response_headers.get('X-Home-Signature','')):
                raise HomeError('Подпись устройства не совпала: проверьте ключ','LAN_AUTH',502)
            data=json.loads(raw)
            if not isinstance(data,dict):raise ValueError('object required')
            return data
        except HomeError:
            raise
        except (OSError,ValueError,KeyError,TypeError,HTTPException) as error:
            if isinstance(error,urllib.error.HTTPError):error.close()
            raise HomeError('Нет корректного ответа LAN-устройства','LAN_UNAVAILABLE',502) from error
