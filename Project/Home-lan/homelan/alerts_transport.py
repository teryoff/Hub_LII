"""Только исходящий mTLS. Перенаправления, команды, прокси окружения и тела ответов не обрабатываются."""
from contextlib import contextmanager
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
from time import monotonic
from tempfile import TemporaryDirectory
from threading import Event,Timer
from .models import HomeError

def connect(host,port,timeout=8):
    addresses=socket.getaddrinfo(host,port,type=socket.SOCK_STREAM)
    if not addresses or len(addresses)>32 or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
        raise HomeError('VPS разрешился в непубличный адрес')
    addresses.sort(key=lambda address:address[0]!=socket.AF_INET)
    last=None;deadline=monotonic()+timeout
    for family,kind,proto,_,address in addresses:
        if monotonic()>=deadline:break
        sock=socket.socket(family,kind,proto)
        try:
            sock.settimeout(max(.1,deadline-monotonic()));sock.connect(address);return sock
        except OSError as error:last=error;sock.close()
    raise HomeError('VPS недоступен') from last

@contextmanager
def connection(server,role):
    with TemporaryDirectory(prefix='homelan-mtls-') as directory:
        os.chmod(directory,0o700)
        root=Path(directory)
        for name,key in (('cert',role+'_cert'),('key',role+'_key')):
            fd=os.open(root/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'w') as f:f.write(server[key])
        context=ssl.create_default_context(cadata=server['ca'])
        context.minimum_version=ssl.TLSVersion.TLSv1_3
        context.load_cert_chain(root/'cert',root/'key')
        expired=Event()
        class Outbound(http.client.HTTPSConnection):
            def connect(self):
                raw=connect(server['host'],server['port'])
                try:
                    if expired.is_set():raise HomeError('Истекло время соединения с VPS')
                    self.sock=context.wrap_socket(raw,server_hostname=server['host'])
                    if expired.is_set():raise HomeError('Истекло время соединения с VPS')
                except BaseException:raw.close();raise
        client=Outbound(server['host'],server['port'],timeout=8)
        def abort():
            expired.set()
            if client.sock:
                try:client.sock.shutdown(socket.SHUT_RDWR)
                except OSError:pass
        timer=Timer(12,abort);timer.daemon=True;timer.start()
        try:
            yield client
            if expired.is_set():raise HomeError('Истекло время ответа VPS')
        finally:timer.cancel();client.close()

def request(server,method,path,payload=None,role='ingest'):
    body=json.dumps(payload,ensure_ascii=False,allow_nan=False).encode() if payload is not None else None
    if body is not None and len(body)>32768:raise HomeError('Уведомление слишком большое')
    try:
        with connection(server,role) as client:
            client.request(method,path,body=body,headers={'Connection':'close',**({'Content-Type':'application/json'} if body else {})})
            response=client.getresponse()
            if response.status!=204:
                raise HomeError('VPS отклонил запрос: HTTP '+str(response.status),'RELAY_HTTP',502)
            if method=='GET':
                value=response.getheader('X-HomeLAN-Version','')
                if not re.fullmatch(r'V_[0-9]{1,6}(?:_[0-9]{1,6}){1,3}',value):raise HomeError('VPS не сообщил корректную версию')
                return value
            return 'accepted'
    except ssl.SSLError:
        raise HomeError('Нет подтверждения VPS; проверьте соединение и сертификаты','RELAY_TLS') from None
    except (OSError,http.client.HTTPException,ValueError):
        raise HomeError('Нет подтверждения VPS; проверьте соединение и сертификаты','RELAY_UNAVAILABLE') from None
