"""Общие папки TT и личные настройки ленты. Проверка не читает медиафайлы."""
from config_defaults import SERVICE_DEFAULTS, TTLAN_USER_CONFIG_DEFAULT
from .fields import array, obj, text, with_defaults

ENTRIES = array(text(nonempty=True))
CONFIG = with_defaults(obj({'tiktok_folders': ENTRIES}), SERVICE_DEFAULTS['ttlan'])
PERSONAL = with_defaults(obj({'likes': ENTRIES, 'blacklist': ENTRIES}), TTLAN_USER_CONFIG_DEFAULT)
