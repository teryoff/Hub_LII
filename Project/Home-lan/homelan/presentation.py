"""Перевод отображаемых названий. Идентификаторы и значения протокола сохраняются."""
from copy import deepcopy
import re
from .models import switch_channel, label_channel

NAMES = {
    'contact':'Окно / дверь', 'state':'Питание', 'temperature':'Температура',
    'humidity':'Влажность', 'illuminance':'Освещённость', 'illuminance_interval':'Интервал освещённости',
    'battery':'Батарея', 'voltage':'Напряжение', 'linkquality':'Качество связи',
    'power_on_behavior':'Состояние после включения питания', 'backlight_mode':'Подсветка',
    'brightness':'Яркость', 'color_temp':'Цветовая температура', 'occupancy':'Движение',
    'water_leak':'Протечка', 'smoke':'Дым', 'action':'Нажатие', 'sensitivity':'Чувствительность',
    'color':'Цвет', 'color_xy':'Цвет', 'color_hs':'Цвет', 'x':'Координата X', 'y':'Координата Y',
    'hue':'Оттенок', 'saturation':'Насыщенность', 'effect':'Эффект', 'do_not_disturb':'Не беспокоить',
    'color_power_on_behavior':'Цвет после включения питания', 'color_mode':'Режим цвета',
    'color_temp_startup':'Цветовая температура при включении', 'transition':'Плавность перехода',
    'identify':'Найти устройство', 'power':'Мощность', 'energy':'Энергия', 'current':'Ток',
    'battery_low':'Низкий заряд батареи', 'tamper':'Вскрытие корпуса', 'device_temperature':'Температура устройства',
    'illuminance_lux':'Освещённость', 'measurement_poll_interval':'Интервал измерений',
    'switch_type':'Тип выключателя', 'operation_mode':'Режим работы', 'indicator_mode':'Индикатор',
    'child_lock':'Блокировка от детей', 'auto_off':'Автовыключение', 'countdown':'Обратный отсчёт',
    'temperature_calibration':'Коррекция температуры', 'humidity_calibration':'Коррекция влажности',
}
VALUES = {'ON':'Вкл', 'OFF':'Выкл', 'on':'Включено', 'off':'Выключено',
          'previous':'Предыдущее состояние', 'restore':'Восстановить',
          'low':'Низкая', 'medium':'Средняя', 'high':'Высокая',
          'single':'Одинарное нажатие', 'double':'Двойное нажатие',
          'hold':'Удержание', 'release':'Отпускание', 'toggle':'Переключить',
          'inverted':'Инвертировано', 'normal':'Обычный', 'auto':'Автоматически',
          'manual':'Вручную', 'both':'Оба', 'none':'Нет',
          'blink':'Мигание', 'breathe':'Пульсация', 'okay':'Подтверждение', 'channel_change':'Смена канала',
          'finish_effect':'Завершить эффект', 'stop_effect':'Остановить эффект', 'colorloop':'Смена цветов',
          'stop':'Остановить', 'start':'Запустить', 'xy':'Цвет', 'hs':'Оттенок и насыщенность',
          'color_temp':'Цветовая температура', 'default':'По умолчанию', 'memory':'Запомнить',
          'power_on':'При включении', 'power_off':'При выключении', 'always_on':'Всегда включено',
          'always_off':'Всегда выключено', 'momentary':'Без фиксации',
          'command':'Команда', 'event':'Событие', 'scene':'Сцена', 'low_battery':'Низкий заряд',
          'read':'Считать', 'write':'Применить'}
UNITS = {'minutes':'мин', 'minute':'мин', 'min':'мин',
         'seconds':'сек', 'second':'сек', 's':'сек', '%':'%', 'lx':'лк'}


def _channel_order(cap):
    # Порядок реестра не определяет канал. Сортируем по исходному каналу и свойству.
    parts = re.split(r'(\d+)', cap.get('endpoint', '') + '\0' + cap['property'])
    return tuple((1, int(part)) if part.isdigit() else (0, part.casefold()) for part in parts)


def localize_device(public, originals):
    result = deepcopy(public)
    original = next(d for d in originals if d['id'] == public['id'])
    result['battery_powered'] = original.get('metadata', {}).get('power_source') == 'Battery'
    battery = next((result['state'].get(c['id']) for c in original['capabilities']
                    if c['property'] == 'battery' and c['type'] == 'number'), None)
    result['battery_level'] = battery if type(battery) in (int, float) and 0 <= battery <= 100 else None
    states = sorted([c for c in original['capabilities'] if c['property'] == 'state' or c['property'].startswith('state_')], key=_channel_order)
    labels = {c['id']: 'Клавиша ' + str(i+1) for i, c in enumerate(states)} if len(states)>1 else {}
    for cap, raw in zip(result['capabilities'], original['capabilities']):
        prop = raw['property']
        base = 'state' if prop.startswith('state_') else prop
        if raw['type'] == 'color': base = 'color'
        if raw['type']=='color' and isinstance(result['state'].get(cap['id']),dict):
            from .colors import report_hex
            value=result['state'][cap['id']];mode=raw.get('binding',{}).get('color_mode','xy')
            result['state'][cap['id']]=report_hex(value,mode) or report_hex(value,'xy' if mode=='hs' else 'hs')
        cap['quick_control'] = switch_channel(raw)
        cap['label_editable'] = label_channel(raw)
        cap['compact_reading'] = base in {'temperature','humidity','contact','battery','illuminance','illuminance_lux','brightness','occupancy','water_leak','smoke','power','energy'} and not cap['quick_control']
        cap['name'] = labels.get(cap['id'], NAMES.get(base, raw.get('name') or prop))
        if cap['label_editable']:
            cap['default_name'] = cap['name']
            cap['custom_name'] = original.get('capability_labels', {}).get(cap['id'], '')
            cap['name'] = cap['custom_name'] or cap['default_name']
        cap['display_unit'] = UNITS.get(raw['unit'], raw['unit'])
        if raw['type'] == 'enum':cap['value_labels'] = [VALUES.get(str(v), str(v)) for v in raw['values']]
        if prop == 'contact':
            # В Z2M значение contact=false может соответствовать нормализованному true, то есть открытому контакту.
            on = raw.get('binding', {}).get('value_on', True)
            cap['boolean_labels'] = ['Открыто','Закрыто'] if on is True else ['Закрыто','Открыто']
        if raw['unit'] in {'minutes','minute','min','seconds','second','s'} and raw['type'] == 'number':
            cap['time_base_seconds'] = 60 if raw['unit'] in {'minutes','minute','min'} else 1
    interview = result['metadata'].get('interview_state')
    result['metadata']['interview_label'] = {
        'SUCCESSFUL':'Настроено', 'PENDING':'Ожидает настройки',
        'IN_PROGRESS':'Настраивается', 'FAILED':'Ошибка настройки'}.get(interview, interview)
    return result
