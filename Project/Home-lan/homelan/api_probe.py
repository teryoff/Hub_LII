"""Один GET с ограничениями в дочернем процессе. Родитель следит за общим сроком DNS и HTTP."""
import json
import math
import sys


def parameter(document, path):
    parts = path[1:].split('/') if path.startswith('/') else path.split('.')
    for part in parts:
        if path.startswith('/'): part = part.replace('~1', '/').replace('~0', '~')
        document = document[int(part)] if isinstance(document, list) and part.isdecimal() else document[part]
    return document


def probe(source, headers):
    import requests
    try:
        with requests.Session() as session:
            session.trust_env = False
            with session.get(source['url'], headers=headers, timeout=source['timeout_seconds'],
                             allow_redirects=False, stream=True) as response:
                ok = 200 <= response.status_code < 300
                if source['mode'] == 'http':
                    return dict(valid=True, value=ok, error='' if ok else 'HTTP '+str(response.status_code))
                if not ok: return dict(valid=False, error='HTTP '+str(response.status_code))
                content = bytearray()
                for chunk in response.iter_content(8192):
                    content.extend(chunk)
                    if len(content) > 262144: return dict(valid=False, error='Ответ JSON больше 256 КБ')
                value = parameter(json.loads(content), source['parameter'])
                kind = source['value_type']
                valid = (kind == 'boolean' and type(value) is bool or kind == 'text' and type(value) is str and len(value) <= 1024
                         or kind == 'number' and type(value) in (int, float) and math.isfinite(value))
                if not valid: return dict(valid=False, error='Параметр JSON не соответствует выбранному типу')
                return dict(valid=True, value=value, error='')
    except requests.Timeout: error = 'Истёк таймаут запроса API'
    except requests.exceptions.SSLError: error = 'Не удалось проверить TLS-сертификат API'
    except requests.RequestException: error = 'Нет соединения с API'
    except (ValueError, TypeError, KeyError, IndexError, OverflowError): error = 'Не удалось прочитать параметр JSON'
    return dict(valid=source['mode'] == 'http', **({'value': False} if source['mode'] == 'http' else {}), error=error)


if __name__ == '__main__':
    # Секреты поступают через унаследованный дескриптор ввода, без аргументов командной строки и журналов.
    data = json.load(sys.stdin)
    result = probe(data['source'], data['headers'])
    print(json.dumps(result, ensure_ascii=True, allow_nan=False))
