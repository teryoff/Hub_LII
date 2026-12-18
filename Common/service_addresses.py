"""Настроенные адреса для браузера. Внутренние порты сервисов не меняются."""
from ipaddress import ip_address
import re
from urllib.parse import urlsplit

SERVICE_IDS = frozenset({'animelan', 'filmlan', 'youtubelan', 'wholan',
    'drivelan', 'homelan', 'camlan', 'infolan', 'sharelan', 'zimlan',
    'notelan', 'ttlan', 'musiclan', 'boardlan', 'photolan', 'chatlan'})


def hostname(value):
    return value.lower().rstrip('.')


def valid_domains(value):
    if set(value) - (SERVICE_IDS | {'hub'}):
        return False
    hosts = set()
    for domains in value.values():
        if not isinstance(domains, list):
            return False
        for domain in domains:
            if not isinstance(domain, str):
                return False
            name = hostname(domain)
            if name in hosts or len(name) > 253 or '.' not in name or any(not re.fullmatch(
                    r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', part) for part in name.split('.')):
                return False
            try:
                ip_address(name)
            except ValueError:
                hosts.add(name)
            else:
                return False
    return True


def domain_mode(settings=None):
    from flask import has_request_context, request
    if not has_request_context():return False
    if settings is None:
        from common_config import load_named_config
        settings = load_named_config('settings')
    host = hostname(urlsplit(request.host_url).hostname or '')
    return any(host == hostname(name) for domains in settings['domains'].values() for name in domains)


def request_origin():
    from flask import request
    parsed = urlsplit(request.host_url)
    host = hostname(parsed.hostname or '')
    if ':' in host:host = '[' + host + ']'
    port = parsed.port
    if port is not None and port != (443 if parsed.scheme == 'https' else 80):host += ':' + str(port)
    return parsed.scheme + '://' + host


def service_url(service_id, path='', *, fallback_host=None, fallback_port=None, same_zone_only=False):
    from flask import has_request_context, request
    from common_config import get_service_port, load_named_config
    settings = load_named_config('settings')
    domains = settings['domains'].get(service_id, [])
    if domains and domain_mode(settings):
        current_host = hostname(urlsplit(request.host_url).hostname or '')
        zone = current_host.rsplit('.', 1)[-1]
        names = [hostname(name) for name in domains]
        matching = next((name for name in names if name.rsplit('.', 1)[-1] == zone), None)
        if matching or not same_zone_only:
            return 'http://' + (matching or names[0]) + path
    host = fallback_host or (urlsplit(request.host_url).hostname if has_request_context() else None)
    host = host or settings['network']['server'] or '127.0.0.1'
    host = '[' + host + ']' if ':' in host and not host.startswith('[') else host
    port = fallback_port if fallback_port is not None else (settings['hub']['port'] if service_id == 'hub' else get_service_port(service_id))
    scheme = request.scheme if has_request_context() else 'http'
    return f'{scheme}://{host}:{port}{path}'


def domain_login_origins(service_id, settings):
    domains = settings['domains']
    if not domains.get('hub'):
        return set()
    return {f'{scheme}://{hostname(name)}'
            for name in domains.get(service_id, []) for scheme in ('http', 'https')}


def uses_domain_login(service_id):
    from common_config import load_named_config
    return request_origin() in domain_login_origins(service_id, load_named_config('settings'))
