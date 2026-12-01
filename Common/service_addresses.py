"""Configured browser-facing addresses; never changes internal service ports."""
from ipaddress import ip_address
import re
from urllib.parse import urlsplit

SERVICE_IDS = frozenset({'animelan', 'filmlan', 'youtubelan', 'wholan', 'logslan',
    'drivelan', 'homelan', 'camlan', 'infolan', 'sharelan', 'zimlan', 'lydkalan',
    'financelan', 'notelan', 'ttlan', 'musiclan', 'boardlan', 'photolan', 'chatlan'})


def hostname(value):
    return value.lower().rstrip('.')


def valid_domains(value):
    if set(value) - (SERVICE_IDS | {'hub'}):
        return False
    hosts = []
    for domain in value.values():
        if not isinstance(domain, str):return False
        if domain == '':continue
        name = hostname(domain)
        if len(name) > 253 or '.' not in name or any(not re.fullmatch(
                r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', part) for part in name.split('.')):
            return False
        try:ip_address(name)
        except ValueError:pass
        else:return False
        hosts.append(name)
    return len(hosts) == len(set(hosts))


def domain_mode(settings=None):
    from flask import has_request_context, request
    if not has_request_context():return False
    if settings is None:
        from common_config import load_named_config
        settings = load_named_config('settings')
    host = hostname(urlsplit(request.host_url).hostname or '')
    return host in {hostname(value) for value in settings.get('domains', {}).values() if value}


def request_origin():
    from flask import request
    parsed = urlsplit(request.host_url)
    host = hostname(parsed.hostname or '')
    if ':' in host:host = '[' + host + ']'
    port = parsed.port
    if port is not None and port != (443 if parsed.scheme == 'https' else 80):host += ':' + str(port)
    return parsed.scheme + '://' + host


def service_url(service_id, path='', *, fallback_host=None, fallback_port=None):
    from flask import has_request_context, request
    from common_config import get_service_port, load_named_config
    settings = load_named_config('settings')
    domain = settings.get('domains', {}).get(service_id, '')
    if domain and domain_mode(settings):
        return 'http://' + hostname(domain) + path
    host = fallback_host or (urlsplit(request.host_url).hostname if has_request_context() else None)
    host = host or settings['network']['server'] or '127.0.0.1'
    host = '[' + host + ']' if ':' in host and not host.startswith('[') else host
    port = fallback_port if fallback_port is not None else (settings['hub']['port'] if service_id == 'hub' else get_service_port(service_id))
    scheme = request.scheme if has_request_context() else 'http'
    return f'{scheme}://{host}:{port}{path}'


def uses_domain_login(service_id):
    from flask import request
    from common_config import load_named_config
    settings = load_named_config('settings')
    domains = settings.get('domains', {})
    return bool(domains.get('hub') and domains.get(service_id) and
                hostname(urlsplit(request.host_url).hostname or '') == hostname(domains[service_id]))
