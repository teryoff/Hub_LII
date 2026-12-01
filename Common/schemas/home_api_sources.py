"""Shared HTTP observations. Pure validation; no requests during config loading."""
import re
from urllib.parse import urlsplit
from .fields import Field, array, boolean, integer, mapping, obj, text


def http_url(value):
    try:
        url = urlsplit(value)
        return (url.scheme in {'http', 'https'} and bool(url.hostname) and not url.username
                and not url.password and not url.fragment and (url.port is None or 1 <= url.port <= 65535)
                and not any(c.isspace() or ord(c) < 32 or c == '\\' for c in value))
    except ValueError:
        return False


def header_name(value):
    return bool(re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]{1,128}", value)) and value.lower() not in {
        'host', 'content-length', 'transfer-encoding', 'connection', 'upgrade', 'proxy-authorization'}


HEADERS = mapping(text(max_items=4096, predicate=lambda v: all(ord(c) >= 32 and ord(c) != 127 for c in v)),
                  max_items=16, predicate=lambda v: all(header_name(k) for k in v))
SOURCE = obj({
    'id': text(required=True, predicate=lambda v: bool(re.fullmatch(r'[a-z0-9]{32}', v))),
    'name': text(required=True, nonempty=True, max_items=120),
    'enabled': boolean(default=True),
    'url': text(required=True, max_items=2048, predicate=http_url),
    'mode': text(required=True, values={'http', 'json'}),
    'parameter': text(default='', max_items=256, predicate=lambda v: not any(ord(c) < 32 for c in v)),
    'value_type': text(default='boolean', values={'boolean', 'number', 'text'}),
    'poll_seconds': integer(default=15, minimum=10, maximum=86400),
    'timeout_seconds': integer(default=5, minimum=1, maximum=30),
})
SOURCES = array(SOURCE, default=[], unique=lambda s: s['id'], max_items=64)
OBSERVATION = obj({
    'boot_id': text(required=True), 'version': text(required=True),
    'observed_at': Field((int, float), required=True, minimum=0),
    'valid': boolean(required=True), 'error': text(default='', max_items=256),
    'value': Field((str, bool, int, float)),
})
