"""Формат ресурсов NETLAN в wholan.json."""
from ipaddress import ip_address
import re
from urllib.parse import quote, urlsplit, urlunsplit

from .fields import Field, array, boolean, integer, obj, text


CHECK_TYPES = ('icmp', 'http', 'tcp', 'dns')
MAX_RESOURCES = 128
RESOURCE_DEFAULTS = {
    'port': None,
    'interval_seconds': 30,
    'timeout_seconds': 5,
    'latency_threshold_ms': 200,
    'loss_threshold_percent': 20,
    'enabled': True,
}


def valid_target_ip(address):
    address = getattr(address, 'ipv4_mapped', None) or address
    return not (address.is_unspecified or address.is_multicast
                or str(address) in {'255.255.255.255', '169.254.169.254', 'fd00:ec2::254'})


def target_address(value):
    if not value or len(value) > 2048 or any(ord(char) <= 32 or ord(char) == 127 for char in value):
        raise ValueError('Укажите URL, домен или IP без пробелов')
    if '\\' in value:
        raise ValueError('Недопустимый адрес')
    try:
        address = ip_address(value)
    except ValueError:
        address = None
    if address is not None:
        if '%' in value or not valid_target_ip(address):
            raise ValueError('Недопустимый IP-адрес')
        return str(address), '', None, '/'
    try:
        has_scheme = '://' in value
        url = urlsplit(value if has_scheme else '//' + value)
        if (has_scheme and url.scheme not in {'http', 'https'}
                or not url.hostname or url.username is not None or '#' in value
                or not has_scheme and (url.path or url.query)):
            raise ValueError()
        host = url.hostname.encode('idna').decode('ascii').lower()
        port = url.port
        if port == 0:
            raise ValueError()
        try:
            address = ip_address(host)
        except ValueError:
            labels = host.rstrip('.').split('.')
            if len(host.rstrip('.')) > 253 or not all(
                re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label) for label in labels
            ):
                raise ValueError() from None
        else:
            if '%' in host or not valid_target_ip(address):
                raise ValueError()
            host = str(address)
        path = quote(url.path or '/', safe="/%:@!$&'()*+,;=-._~")
        query = quote(url.query, safe="/?%:@!$&'()*+,;=-._~")
        return host, url.scheme, port, urlunsplit(('', '', path, query, ''))
    except (ValueError, UnicodeError):
        raise ValueError('Допустимы HTTP(S), домен или IP без логина и пароля') from None


def valid_address(value):
    try:
        target_address(value)
    except ValueError:
        return False
    return True


RESOURCE = obj({
    'id': text(required=True, predicate=lambda value: bool(re.fullmatch(r'[a-f0-9]{32}', value))),
    'name': text(required=True, nonempty=True, predicate=lambda value: len(value) <= 120),
    'address': text(required=True, predicate=valid_address),
    'checks': array(text(values=CHECK_TYPES), required=True, max_items=len(CHECK_TYPES),
                    predicate=bool, unique=lambda value: value),
    'port': Field((int, type(None)), default=RESOURCE_DEFAULTS['port'],
                  predicate=lambda value: value is None or 1 <= value <= 65535),
    'interval_seconds': integer(default=RESOURCE_DEFAULTS['interval_seconds'], minimum=5, maximum=86400),
    'timeout_seconds': Field((int, float), default=RESOURCE_DEFAULTS['timeout_seconds'], minimum=1, maximum=30),
    'latency_threshold_ms': Field((int, float, type(None)), default=RESOURCE_DEFAULTS['latency_threshold_ms'],
                                  predicate=lambda value: value is None or 0 < value <= 60000),
    'loss_threshold_percent': Field((int, float, type(None)), default=RESOURCE_DEFAULTS['loss_threshold_percent'],
                                    predicate=lambda value: value is None or 0 <= value <= 100),
    'enabled': boolean(default=RESOURCE_DEFAULTS['enabled']),
    'created_at': Field((int, float), required=True, minimum=0),
    'changed_at': Field((int, float), default=0, minimum=0),
})


def check_port(resource):
    host, scheme, embedded_port, _ = target_address(resource['address'])
    if 'tcp' in resource['checks'] and not (resource['port'] or embedded_port or scheme):
        raise ValueError('Для TCP укажите порт')
    if 'dns' in resource['checks']:
        try:
            ip_address(host)
        except ValueError:
            return
        raise ValueError('Для DNS укажите доменное имя')
