"""Читаем определения InfoLAN через Common и отправляем пакеты локально без HTTP-запроса к сервису."""
from hashlib import sha256
import re
import socket
from common_config import load_named_config
from .discovery import lan_interfaces
from .models import HomeError


def targets():
    result={}
    for device in load_named_config('infolan')['wakelan']['devices']:
        mac=re.sub(r'[:-]','',device.get('mac','')).lower()
        if not re.fullmatch(r'[0-9a-f]{12}',mac) or mac=='000000000000' or int(mac[:2],16)&1:continue
        identity='wol_'+sha256(mac.encode()).hexdigest()[:24]
        result.setdefault(identity,dict(id=identity,name=device['name'][:120],mac=mac,ip=device.get('ip','')))
    return list(result.values())


def resolve(identity):
    item=next((item for item in targets() if item['id']==identity),None)
    if not item:raise HomeError('Устройство Wake-on-LAN удалено или MAC изменился','NOT_FOUND',404)
    return item


def send(identity, *, socket_factory=socket.socket, interface_provider=lan_interfaces):
    target=resolve(identity)
    packet=b'\xff'*6+bytes.fromhex(target['mac'])*16
    sent=False
    for address,broadcast in interface_provider()[:8]:
        try:
            with socket_factory(socket.AF_INET,socket.SOCK_DGRAM) as sock:
                sock.setsockopt(socket.SOL_SOCKET,socket.SO_BROADCAST,1)
                sock.settimeout(.2);sock.bind((address,0))
                sock.sendto(packet,(broadcast,9));sent=True
        except OSError:continue
    if not sent:raise HomeError('Не удалось отправить Wake-on-LAN: нет доступного LAN-интерфейса','WOL_SEND',502)
    return target['id'] # Отправка Magic Packet не подтверждает, что компьютер загрузился.
