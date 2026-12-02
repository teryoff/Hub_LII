"""Локальный каталог иконок устройств. Поиск устройств сохраняет выбор пользователя."""
from pathlib import Path
from schemas.home import valid_device_icon
from .models import HomeError

ICON_FOLDER = Path(__file__).resolve().parents[1] / 'static/icons/icon'
DEFAULT_ICON = 'КОНТРОЛЛЕР УМНОГО ДОМА.png'


def available_device_icons():
    if not ICON_FOLDER.is_dir():
        return []
    return sorted((path.name for path in ICON_FOLDER.iterdir()
        if valid_device_icon(path.name) and path.stem.casefold() not in {'face404','fon404','mob404'}
        and path.is_file() and not path.is_symlink()), key=str.casefold)


def default_device_icon(icons):
    return DEFAULT_ICON if DEFAULT_ICON in icons else next(iter(icons), '')


def validate_selection(value, previous=''):
    if not isinstance(value, str) or len(value) > 255 or not valid_device_icon(value):
        raise HomeError('Некорректное имя иконки устройства')
    if value and value != previous and value not in available_device_icons():
        raise HomeError('Иконка отсутствует в папке HomeLAN')
    return value
