"""Общие определения API, которыми управляет администратор. Учётные данные не попадают в публичное состояние."""
from copy import deepcopy
from uuid import uuid4
from urllib.parse import urlsplit
from common_config import CONFIG_DIR, load_named_config, update_named_config
from config_errors import JsonStructureError
from schemas.fields import complete
from schemas.home import prepare
from schemas.home_scenarios import references
from schemas.home_api_sources import HEADERS
from .models import HomeError, find, validate_value


def source_value(config, item):
    source = find(config['api_sources'], item['source_id'])
    kind = 'boolean' if source['mode'] == 'http' else source['value_type']
    validate_value({'type': kind}, item['value'])
    if item.get('operator', 'eq') not in {'eq', 'ne'} and kind != 'number':
        raise HomeError('Сравнение больше/меньше доступно только для чисел API')


def save(core, data, identity=None):
    allowed = {'name','enabled','url','mode','parameter','value_type','poll_seconds','timeout_seconds','headers','clear_headers'}
    if not isinstance(data, dict) or data.keys()-allowed or not {'name','url','mode'} <= data.keys():
        raise HomeError('Некорректные поля источника API')
    if 'clear_headers' in data and type(data['clear_headers']) is not bool:
        raise HomeError('Некорректный сброс заголовков')
    headers = data.get('headers')
    if headers is not None:
        try: headers = complete(headers, HEADERS, CONFIG_DIR/'homelan_secrets.json')
        except JsonStructureError as error: raise HomeError('Проверьте имена и значения HTTP-заголовков') from error
        try:
            for key, value in headers.items(): key.encode('ascii'); value.encode('latin-1')
        except UnicodeError as error: raise HomeError('Заголовки HTTP должны быть совместимы с Latin-1') from error
    key = identity or uuid4().hex
    result = {}
    staged = headers is not None or data.get('clear_headers', False)
    def change(config):
        old = find(config['api_sources'], key) if identity else {}
        candidate = dict(deepcopy(old), **{k:v for k,v in data.items() if k not in {'headers','clear_headers'}}, id=key)
        if candidate['mode'] == 'http': candidate.update(value_type='boolean', parameter='')
        config['api_sources'] = [s for s in config['api_sources'] if s['id'] != key]+[candidate]
        try: normalized = prepare(config, CONFIG_DIR/'homelan.json')
        except JsonStructureError as error: raise HomeError('Проверьте URL, интервал и таймаут API') from error
        candidate = find(normalized['api_sources'], key)
        if old and not staged and load_named_config('homelan_secrets')['api_headers'].get(key):
            before, after = urlsplit(old['url']), urlsplit(candidate['url'])
            if (before.scheme, before.hostname, before.port) != (after.scheme, after.hostname, after.port):
                raise HomeError('При смене сервера очистите заголовки или задайте новые')
        if candidate['mode'] == 'json' and not candidate['parameter'].strip():
            raise HomeError('Укажите путь параметра JSON, например data.online')
        for scenario in normalized['scenarios']:
            items = references(scenario)
            for item in items:
                if item.get('source_id') == key: source_value(normalized, item)
        result.update(candidate)
        if staged:
            # Приостанавливаем запросы до изменения учётных данных в отдельном документе Common.
            find(config['api_sources'], key)['enabled'] = False
    update_named_config('homelan', change)
    if headers is not None or data.get('clear_headers'):
        def secret(doc):
            if data.get('clear_headers'): doc['api_headers'].pop(key, None)
            if headers: doc['api_headers'][key] = headers
        update_named_config('homelan_secrets', secret)
        def activate(config):
            current = find(config['api_sources'], key)
            expected = dict(result, enabled=False)
            if current != expected: raise HomeError('Источник изменился параллельно; проверьте его настройки', 'CONFLICT', 409)
            current['enabled'] = result['enabled']
        update_named_config('homelan', activate)
    return result


def delete(core, identity):
    def change(config):
        config['api_sources'].remove(find(config['api_sources'], identity))
        for scenario in config['scenarios']:
            if any(item.get('source_id') == identity for item in references(scenario)):
                scenario['enabled'] = False
    update_named_config('homelan', change)
    update_named_config('homelan_secrets', lambda doc: doc['api_headers'].pop(identity, None))
    core.store.update_runtime(lambda doc: doc['api_sources'].pop(identity, None))


def listing(core):
    config = core.store.config()
    headers = load_named_config('homelan_secrets')['api_headers']
    return {'error':core.api_sources.error,'sources':[dict(source, headers_set=bool(headers.get(source['id'])),
                            observation=core.api_sources.observation(source)) for source in config['api_sources']]}
