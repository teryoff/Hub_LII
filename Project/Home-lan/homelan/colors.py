"""Преобразование цвета с проверкой типов. Интерфейс и журнал используют HEX, Z2M получает полный цвет."""
import colorsys
import math
import re


def valid_hex(value):
    return isinstance(value, str) and bool(re.fullmatch(r'#[0-9a-fA-F]{6}', value))


def rgb_hex(red, green, blue):
    return '#' + ''.join(f'{round(max(0, min(1, v))*255):02x}' for v in (red, green, blue))


def report_hex(value, mode):
    if not isinstance(value, dict): return None
    keys = ('hue', 'saturation') if mode == 'hs' else ('x', 'y')
    try:
        if any(type(value.get(k)) not in (int, float) or not math.isfinite(value[k]) for k in keys): return None
    except OverflowError: return None
    if mode == 'hs':
        hue, saturation = value['hue'], value['saturation']
        if not 0 <= hue <= 360 or not 0 <= saturation <= 100: return None
        return rgb_hex(*colorsys.hsv_to_rgb(hue/360, saturation/100, 1))
    x, y = value['x'], value['y']
    if not 0 <= x <= 1 or not 0 < y <= 1 or x+y > 1.000001: return None
    # Обращаем матрицу Wide RGB D65 из Z2M ColorRGB.gammaCorrected().toXY().
    # Обычная матрица sRGB XYZ изменит даже белый и оранжевый цвета.
    # Яркость задаётся отдельно, поэтому нормализуем линейную интенсивность.
    X, Y, Z = x/y, 1, (1-x-y)/y
    linear = [max(0, 1.656492*X-.354851*Y-.255038*Z), max(0, -.707196*X+1.655397*Y+.036152*Z),
              max(0, .051713*X-.121364*Y+1.011530*Z)]
    maximum = max(linear)
    if not maximum: return None
    def gamma(v):
        v /= maximum
        return 12.92*v if v <= .0031308 else 1.055*v**(1/2.4)-.055
    return rgb_hex(*(gamma(v) for v in linear))


def same_color(left, right, mode=None):
    if not valid_hex(left) or not valid_hex(right): return False
    # XY и HS передают цветность. Z2M не применяет интенсивность из HEX
    # как независимую яркость. Сравниваем ожидаемый цвет в протоколе.
    rgb = [int(left[i:i+2],16)/255 for i in (1,3,5)]
    if mode == 'xy' and max(rgb) > 0:
        red, green, blue = [((v+.055)/1.055)**2.4 if v>.04045 else v/12.92 for v in rgb]
        X=.664511*red+.154324*green+.162028*blue
        Y=.283881*red+.668433*green+.047685*blue
        Z=.000088*red+.072310*green+.986039*blue
        left=report_hex({'x':X/(X+Y+Z),'y':Y/(X+Y+Z)},'xy')
    elif mode == 'hs' and max(rgb) > 0:
        left=rgb_hex(*(v/max(rgb) for v in rgb))
    # Допускаем только небольшую ошибку преобразования и округления. Другой цвет не подтверждаем.
    return all(abs(int(left[i:i+2], 16)-int(right[i:i+2], 16)) <= 8 for i in (1, 3, 5))


def color_features(item):
    features = item.get('features')
    if item.get('type') != 'composite' or not isinstance(features, list) or len(features) != 2: return None
    if any(not isinstance(f, dict) or f.get('type') != 'numeric' for f in features): return None
    keys = {f.get('property') for f in features if isinstance(f, dict) and f.get('type') == 'numeric'}
    if keys == {'x', 'y'}: return 'xy'
    if keys == {'hue', 'saturation'}: return 'hs'
    return None
