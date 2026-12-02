"""Явный UDP-поиск с ограничениями. Объявление устройства не даёт права на его регистрацию."""
import json
import socket
from ipaddress import IPv4Interface
from secrets import token_hex
from threading import Lock
from time import monotonic

from schemas.home import lan_address, valid_id
from home_ports import RETIRED_HTTP_PORTS
from .models import HomeError

_scan_lock=Lock()


def lan_interfaces():
    """Читаем только метаданные локальных интерфейсов. Импорт не сканирует диапазоны и не отправляет пакеты."""
    import psutil
    result=[]
    stats=psutil.net_if_stats()
    for name, addresses in psutil.net_if_addrs().items():
        if name not in stats or not stats[name].isup:continue
        for address in addresses:
            if address.family!=socket.AF_INET or not lan_address(address.address) or not address.netmask:continue
            try:network=IPv4Interface(address.address+'/'+address.netmask).network
            except ValueError:continue
            if network.prefixlen>30:continue # У VPN-соединения точка-точка нет широковещательной подсети.
            item=(address.address,str(network.broadcast_address))
            if item not in result:result.append(item)
    return result[:8]


def candidate(raw, source, nonce):
    try:
        if len(raw)>2048 or not lan_address(source):return None
        data=json.loads(raw)
        if data.get('protocol')!='homelan/1' or data.get('nonce')!=nonce:return None
        identity=data.get('device_id')
        if not isinstance(identity,str) or not valid_id(identity):return None
        port=data.get('port')
        if type(port) is not int or not 1<=port<=65535 or port in RETIRED_HTTP_PORTS:return None
        title=data.get('name',identity)
        if not isinstance(title,str) or not title.strip() or len(title)>120 or any(ord(c)<32 for c in title):return None
        return dict(device_id=identity,name=title,host=source,port=port)
    except (ValueError,TypeError,AttributeError):
        return None


def discover(port, *, cancelled=None, socket_factory=socket.socket, interface_provider=lan_interfaces, duration=3):
    # Одноадресный ответ на широковещательный запрос может не совпасть с правилом conntrack.
    # Запросы и ответы идут через настроенный порт поиска без временного входящего порта.
    # Поиски идут по очереди, чтобы каждый получил свои ответы.
    if not _scan_lock.acquire(blocking=False):
        raise HomeError('Поиск LAN-устройств уже выполняется. Дождитесь его завершения.','BUSY',409)
    try:
        return _discover(port,cancelled=cancelled,socket_factory=socket_factory,
                         interface_provider=interface_provider,duration=duration)
    finally:_scan_lock.release()


def _discover(port, *, cancelled, socket_factory, interface_provider, duration):
    nonce=token_hex(16)
    found={}
    sockets=[]
    destinations={}
    failed=False
    try:
        interfaces=interface_provider()
        if not interfaces:raise HomeError('Нет активного LAN-интерфейса IPv4. Добавьте устройство по IP.','LAN_DISCOVERY',502)
        request=json.dumps({'protocol':'homelan/1','discover':True,'nonce':nonce}).encode()
        for address,broadcast in interfaces[:8]:
            if cancelled and cancelled():break
            sock=None
            try:
                sock=socket_factory(socket.AF_INET,socket.SOCK_DGRAM)
                sock.setsockopt(socket.SOL_SOCKET,socket.SO_BROADCAST,1)
                sock.settimeout(.02)
                sock.bind((address,port))
                sock.sendto(request,(broadcast,port))
                sockets.append(sock)
                destinations[sock]=(broadcast,port)
            except OSError:
                failed=True
                if sock:sock.close()
        if not sockets and not (cancelled and cancelled()):
            raise HomeError('Не удалось отправить LAN-поиск. Проверьте интерфейсы/правила UDP или добавьте по IP.','LAN_DISCOVERY',502)
        deadline=monotonic()+duration
        retry_at=monotonic()+1
        retried=False
        while sockets and monotonic()<deadline and len(found)<32 and not (cancelled and cancelled()):
            if not retried and monotonic()>=retry_at:
                retried=True
                for sock in sockets:
                    try:sock.sendto(request,destinations[sock])
                    except OSError:failed=True
            for sock in list(sockets):
                if monotonic()>=deadline or len(found)>=32 or cancelled and cancelled():break
                try:raw,source=sock.recvfrom(2049)
                except socket.timeout:continue
                except OSError:
                    failed=True;sock.close();sockets.remove(sock);continue
                item=candidate(raw,source[0],nonce)
                if item:found[(item['device_id'],item['host'],item['port'])]=item
        if not sockets and failed:raise HomeError('LAN-поиск прерван сетевой ошибкой. Можно добавить устройство по IP.','LAN_DISCOVERY',502)
        return list(found.values())
    except OSError as error:
        raise HomeError('Обнаружение недоступно. Можно добавить устройство по IP.','LAN_DISCOVERY',502) from error
    finally:
        for sock in sockets:sock.close()
