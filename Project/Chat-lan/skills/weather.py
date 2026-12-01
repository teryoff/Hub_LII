"""Answer direct current-weather questions with Open-Meteo data for the named city."""
from datetime import datetime
import json
from math import isfinite
import re
from urllib.parse import urlencode

from . import web_search


QUESTION = re.compile(
    r'^\s*(?:(?:подскажи|скажи|узнай|проверь|найди|поищи)(?:\s+в интернете)?[,:\s]+)?'
    r'(?:какая\s+(?:сейчас\s+)?погода|погода)(?:\s+(?:сейчас|сегодня))?\s+во?\s+'
    r'(?:г\.\s*)?(?P<place>[^?!.]+?)(?:\s+(?:сейчас|сегодня))?\s*[?!.]*\s*$', re.IGNORECASE)
OTHER_PERIOD = re.compile(r'\b(?:вчера|позавчера|завтра|послезавтра|прогноз|неделю|градусов|дней)\b', re.IGNORECASE)
CODES = {0: 'ясно', 1: 'преимущественно ясно', 2: 'переменная облачность', 3: 'пасмурно',
         45: 'туман', 48: 'изморозь', 51: 'морось', 53: 'морось', 55: 'морось',
         56: 'ледяная морось', 57: 'ледяная морось', 61: 'дождь', 63: 'дождь', 65: 'сильный дождь',
         66: 'ледяной дождь', 67: 'ледяной дождь', 71: 'снег', 73: 'снег', 75: 'сильный снег',
         77: 'снежные зёрна', 80: 'ливень', 81: 'ливень', 82: 'сильный ливень',
         85: 'снежный заряд', 86: 'сильный снежный заряд', 95: 'гроза', 96: 'гроза с градом', 99: 'гроза с градом'}


def current_location(message):
    match = QUESTION.fullmatch(message)
    if match:
        place = ' '.join(match['place'].split())
        if 2 <= len(place) <= 80 and not OTHER_PERIOD.search(place):
            return place
    return None


def read_document(url):
    content = web_search.fetch(url)
    if len(content) > web_search.MAX_FEED_BYTES:
        raise ValueError('Oversized weather response')
    document = json.loads(content)
    if not isinstance(document, dict) or document.get('error'):
        raise ValueError('Invalid weather response')
    return document


def normalize(text):
    return str(text).strip().casefold().replace('ё', 'е')


def choose_place(location, stop):
    name, _, qualifier = location.partition(',')
    city = normalize(name)
    candidates = [city]
    if city.endswith('е') and len(city) > 3:
        candidates.extend([city[:-1], city[:-1] + 'а'])
    elif city.endswith('и') and len(city) > 3:
        candidates.append(city[:-1] + 'ь')

    for candidate in candidates:
        if stop.is_set():
            return None
        url = 'https://geocoding-api.open-meteo.com/v1/search?' + urlencode({'name': candidate, 'language': 'ru', 'count': 10})
        results = read_document(url).get('results', [])
        for item in results:
            place_names = {normalize(item.get(field, '')) for field in ('name', 'admin1', 'admin2', 'country')}
            if (normalize(item.get('name')) == candidate and str(item.get('feature_code', '')).startswith('PPL')
                    and (not qualifier or normalize(qualifier) in place_names)):
                return item
    return None


def numeric(value):
    if type(value) not in (int, float) or not isfinite(value):
        raise ValueError('Missing weather number')
    return f'{value:g}'.replace('.', ',')


def current_conditions(location, stop):
    place = choose_place(location, stop)
    if place is None:
        return 'Не нашёл этот населённый пункт. Укажи город и регион, если есть одноимённые места.'
    if stop.is_set():
        return ''
    url = 'https://api.open-meteo.com/v1/forecast?' + urlencode({
        'latitude': place['latitude'], 'longitude': place['longitude'], 'timezone': 'auto', 'wind_speed_unit': 'ms',
        'current': 'temperature_2m,apparent_temperature,weather_code,wind_speed_10m',
    })
    current = read_document(url)['current']
    time = datetime.fromisoformat(current['time']).strftime('%d.%m, %H:%M')
    city = place['name']
    if place.get('admin1') and place['admin1'] != city:
        city += ', ' + place['admin1']
    description = CODES.get(current.get('weather_code'))
    condition = f', {description}' if description else ''
    return (f'**{city}**, {time} по местному времени.\n\n'
            f'**{numeric(current["temperature_2m"])} °C**{condition}. '
            f'Ощущается как {numeric(current["apparent_temperature"])} °C. '
            f'Ветер {numeric(current["wind_speed_10m"])} м/с.\n\n[Данные Open-Meteo]({url})')
